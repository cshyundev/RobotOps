"""Reviewable, owner-local requests for background dataset work."""

import fcntl
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import activity, lifecycle, progress, release_storage, util, workspace
from .workspace_inputs import boundary, digest, encode, recordings, stamps
from .workspace_schema import ACTIONS, Compute, OperationPlan, Tasks

CONTRACTS = {**ACTIONS, "compute": Compute}

EXPIRY = 1800
DEFAULT_LIMIT = 1024**3
MAX_PENDING = 8


def _normalize(plan, web):
    op = plan.operation
    q = CONTRACTS[op].model_validate(plan.request)
    if op not in ("materialize", "compute") and plan.max_output_bytes is not None:
        raise ValueError("Only materialization and compute accept output budgets")
    if op == "register":
        if q.loader is not None or (web and q.path is not None):
            raise ValueError(
                "Use catalog IDs. Paths require the local CLI and custom loaders require workspace register."
            )
        if q.path:
            q.path = str(Path(q.path).expanduser().absolute())
    if op == "derive":
        if len(set(q.parents)) != len(q.parents) or len(set(q.episodes)) != len(
            q.episodes
        ):
            raise ValueError("Duplicate input")
        if q.window and q.window.start_s >= q.window.end_s:
            raise ValueError("Select an increasing time range")
        if q.ttl is None:
            q.ttl = (
                str(workspace.transact(lifecycle.defaults, seal=False)["agent_days"])
                + "d"
            )
        if lifecycle.status(lifecycle.retention(q.ttl)) == "expired":
            raise ValueError("Choose a future expiry")
    return q


def _estimate(store, op, q, limit):
    if op == "compute":
        from .operators import estimate

        return estimate(store, q, limit)
    files = {}
    volumes = set()
    parents = {}
    selected = {}
    specs = {}
    archive = op == "materialize"
    free = None
    if not archive:
        current = store.get("dataset", q.dataset, {})
        if op == "register" and current:
            raise ValueError("Dataset already exists. Inspect it before refresh.")
        if op == "derive" and (
            store.get("source", q.dataset, {})
            or current.get("version", 0) != q.previous
        ):
            raise ValueError("Choose a derived ID and the current previous revision")
    if op == "register":
        specs[q.dataset] = workspace.registration_spec(q)
    else:
        refs = [q.release] if archive else q.parents
        for ref in refs:
            body = store.release(ref)
            parents[ref] = store.get("release", ref)["digest"]
            for root, source in store.roots(ref):
                specs[root] = source["spec"]
            for eid in body["episodes"]:
                if not archive and q.episodes and eid not in q.episodes:
                    continue
                if eid in selected:
                    raise ValueError("Duplicate episode across inputs")
                selected[eid] = ref
        if not selected or (not archive and set(q.episodes) - selected.keys()):
            raise ValueError("Invalid episode selection")
        if archive:
            life = store.get("life", q.release, {})
            if not life or not body.get("parents"):
                raise ValueError("Choose a derived release")
            if life.get("managed"):
                raise ValueError("Release is already materialized")
            base = Path(life["location"]["root"]).parent
            free = shutil.disk_usage(base).free
            if free < limit + 64 * 1024**2:
                raise ValueError(
                    "Insufficient free space for the ZIP budget and reserve"
                )
        else:
            if (
                set(q.drafts) & set(q.annotation_artifacts)
                or (q.drafts.keys() | q.annotation_artifacts.keys()) - selected.keys()
            ):
                raise ValueError("Choose one annotation source per selected episode")
            for eid, version in q.drafts.items():
                draft = store.get("draft", selected[eid] + "/" + eid)
                if draft["revision"] != version or draft["notes"] is None:
                    raise ValueError("Draft changed")
            for key in [*q.artifacts, *q.annotation_artifacts.values()]:
                store.get("artifact", key)
    for spec in specs.values():
        rows = list(recordings(spec))
        if not rows or len(rows) != len({r.id for r in rows}):
            raise ValueError("Expected distinct supported recordings")
        if op == "register":
            selected = {r.id: None for r in rows}
        group = stamps(boundary(spec, rows))
        if not group:
            raise ValueError("Missing source files")
        files.update(group)
        volumes.update(
            stamp[4]
            for path, stamp in group.items()
            if not Path(path).is_relative_to(util.STATE)
        )
    if op != "register" and len(volumes) > 1:
        raise ValueError("Combine only sources on one filesystem")
    target = q.release if archive else f"{q.dataset}@r{getattr(q, 'previous', 0) + 1}"
    estimate = dict(
        target=target,
        episodes=len(selected),
        files=len(files),
        source_bytes=sum(s[2] for s in files.values()),
        storage="zip" if archive else "references",
        compute="decode-and-compress"
        if archive
        else "hash-and-read"
        if op == "register" or q.window or q.annotation_artifacts
        else "hash",
        max_output_bytes=limit,
        free_bytes=free,
        parents=parents,
        consumes_drafts=len(q.drafts) if op == "derive" else 0,
    )
    fingerprint = digest([estimate | {"free_bytes": None}, specs, files, selected])
    return estimate, files, fingerprint


def _init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS operation_plans(
        id TEXT PRIMARY KEY, expires REAL, confirm TEXT, spec TEXT, fingerprint TEXT, submitted INTEGER DEFAULT 0)""")
    db.execute("DELETE FROM operation_plans WHERE expires < ?", (time.time(),))


def plan(body, *, web):
    q = _normalize(body, web)
    limit = (
        (body.max_output_bytes or DEFAULT_LIMIT)
        if body.operation in ("materialize", "compute")
        else None
    )
    spec = dict(
        operation=body.operation,
        request=q.model_dump(exclude_none=True),
        max_output_bytes=limit,
    )
    if len(encode(spec).encode()) > 256 * 1024:
        raise ValueError("Split the request into smaller groups")
    estimate, _, fingerprint = workspace.transact(
        lambda s: _estimate(s, body.operation, q, limit), seal=False
    )
    key = secrets.token_hex(16)
    expires = time.time() + EXPIRY
    confirm = digest([key, spec, fingerprint])
    with activity.database() as db:
        _init(db)
        db.execute(
            "INSERT INTO operation_plans VALUES(?,?,?,?,?,0)",
            (key, expires, confirm, encode(spec), fingerprint),
        )
        db.execute(
            "DELETE FROM operation_plans WHERE id IN (SELECT id FROM operation_plans WHERE submitted=0 ORDER BY expires DESC LIMIT -1 OFFSET 128)"
        )
    return dict(
        plan=key,
        confirm=confirm,
        expires=expires,
        operation=body.operation,
        request=spec["request"],
        estimate=estimate,
    )


def _launch(key):
    env = dict(
        os.environ,
        ROBOTOPS_HOME=str(util.STATE),
        OPENBLAS_NUM_THREADS="1",
        OMP_NUM_THREADS="1",
        MKL_NUM_THREADS="1",
        VECLIB_MAXIMUM_THREADS="1",
        NUMEXPR_NUM_THREADS="1",
    )
    env.pop("ROBOTOPS_REGISTRY_TOKEN", None)
    flags = ["-I"] if sys.flags.isolated else ["-P"]
    env["PYTHONPATH"] = str(Path(__file__).resolve().parent.parent)
    child = subprocess.Popen(
        [sys.executable, *flags, "-B", "-m", "robotops.data_ops", key],
        env=env,
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    threading.Thread(target=child.wait, daemon=True).start()
    with child.stdout as pipe:
        if pipe.readline(64).strip() != key.encode():
            raise ValueError(
                f"Worker did not acknowledge. Inspect tasks for {key} before replanning."
            )


def submit(q, *, web):
    with activity.database() as db:
        _init(db)
        row = db.execute(
            "SELECT confirm,spec,submitted FROM operation_plans WHERE id=?", (q.plan,)
        ).fetchone()
        if not row or row[0] != q.confirm:
            raise ValueError("Unknown, expired or incorrect plan. Review a new plan.")
        body = OperationPlan.model_validate_json(row[1])
        if web and body.request.get("path") is not None:
            raise ValueError("Path plans require the local CLI")
        if row[2]:
            return dict(id=q.plan, reused=True)
        progress._init(db)
        progress._live(db)
        if (
            db.execute(
                "SELECT COUNT(*) FROM tasks WHERE state IN (?,?,?)", progress.ACTIVE
            ).fetchone()[0]
            >= MAX_PENDING
        ):
            raise ValueError("Workspace busy. Check tasks and submit later.")
        db.execute("UPDATE operation_plans SET submitted=1 WHERE id=?", (q.plan,))
    try:
        _launch(q.plan)
    except OSError:
        # A failed exec produced no worker. Allow the same approval to be retried.
        with activity.database() as db:
            db.execute(
                "UPDATE operation_plans SET submitted=0 WHERE id=? AND NOT EXISTS(SELECT 1 FROM tasks WHERE id=?)",
                (q.plan, q.plan),
            )
        raise
    return dict(id=q.plan, reused=False)


def execute(action, q, *, web):
    return plan(q, web=web) if action == "op-plan" else submit(q, web=web)


def _materialize(reader, ref):
    """Encode under a WAL read snapshot, holding the write lock only to attach the receipt."""
    loc = reader.get("life", ref)["location"]
    pinned = reader.get("release", ref)["digest"]

    def publish(receipt):
        def commit(store):
            life = store.get("life", ref)
            if (
                life["location"] != loc
                or life.get("managed")
                or store.get("release", ref)["digest"] != pinned
            ):
                raise ValueError("Release storage changed during encoding")
            store.verified(ref)
            with release_storage.directory(store, loc) as fd:
                if release_storage.identity(os.fstat(fd)) != receipt["directory"]:
                    raise ValueError("Storage directory changed during encoding")
                st = os.stat(receipt["id"] + ".zip", dir_fd=fd, follow_symlinks=False)
                if not release_storage.signature(st).items() <= receipt.items():
                    raise ValueError("ZIP changed before publication")
            store.write("life", ref, life | {"managed": receipt}, update=True)
            lifecycle.touch(store, ref)

        workspace.transact(commit, True)

    receipt = release_storage.pack(reader, ref, loc, publish)
    return dict(release=ref, bytes=receipt["bytes"], sha256=receipt["sha256"])


def _perform(task, body, q, expected):
    # One agent data worker per owner. Never wake the general jobs queue.
    with (util.STATE / "workspace" / "agent-data.lock").open("a") as lock:
        while True:
            task.update("waiting")
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                time.sleep(0.2)
        task.update("checking")
        op = body.operation
        if op == "compute":
            from .operators import run

            task.max_output_bytes = body.max_output_bytes
            return run(task, q, expected)
        _, files, actual = workspace.transact(
            lambda s: _estimate(s, op, q, body.max_output_bytes), seal=False
        )
        if actual != expected:
            raise progress.InputsChanged("Inputs changed since planning. Plan again.")
        # Hash outside the catalog write transaction. Reuse only exact file identities
        # during this one task, including repeated parent checks in clip and archive.
        values = progress.hash_files(files, util.sha)
        task.hashes = {stamp: values[path] for path, stamp in files.items()}
        task.max_output_bytes = body.max_output_bytes
        task.update("publishing")
        if op == "materialize":
            return workspace.transact(
                lambda reader: _materialize(reader, q.release), seal=False
            )
        return workspace._dispatch(op, q, True)


def worker(key):
    with activity.database() as db:
        raw, expected = db.execute(
            "SELECT spec,fingerprint FROM operation_plans WHERE id=? AND submitted=1",
            (key,),
        ).fetchone()
    body = OperationPlan.model_validate_json(raw)
    q = CONTRACTS[body.operation].model_validate(body.request)
    task = progress.Task(body.operation, q, task_id=key)
    print(key, flush=True)
    try:
        os.nice(5)
    except OSError:
        pass
    progress.run_task(task, lambda: _perform(task, body, q, expected))


if __name__ == "__main__":
    worker(Tasks(id=sys.argv[1]).id)
