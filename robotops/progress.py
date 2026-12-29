"""Observable workspace operations with cooperative cancellation.

A request may run inline or in an owner-local worker. The separate activity
database stays responsive while the catalog transaction holds its write lock.
"""

import hashlib
import json
import os
import time
from contextvars import ContextVar
from uuid import uuid4

import psutil

from .activity import database

TRACKED = frozenset(
    {
        "register",
        "refresh",
        "verify",
        "derive",
        "recreate",
        "materialize",
        "release-export",
        "export-copy",
    }
)
ACTIVE = ("running", "cancelling", "finalizing")
current = ContextVar("workspace_task", default=None)


class InputsChanged(ValueError):
    pass


class OutputBudgetExceeded(ValueError):
    pass


class Cancelled(RuntimeError):
    pass


def _init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS tasks(
        id TEXT PRIMARY KEY, action TEXT, target TEXT, started REAL,
        pid INTEGER, birth REAL, state TEXT, updated REAL, details TEXT)""")


def _live(db):
    for key, pid, birth, owner in db.execute(
        "SELECT id,pid,birth,json_extract(details,'$._owner') FROM tasks WHERE state IN (?,?,?)",
        ACTIVE,
    ).fetchall():
        try:
            proc = psutil.Process(pid)
            # psutil's Process hash uses PID and a stable start time on macOS
            # and Linux. Wall-clock create_time can differ across processes
            # after clock corrections. Only older rows need the legacy check.
            same = (
                hash(proc) == owner
                if owner is not None
                else proc.create_time() == birth
            )
            if same and proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE:
                continue
        except psutil.NoSuchProcess:
            pass
        except psutil.AccessDenied:
            continue
        db.execute(
            "UPDATE tasks SET state='interrupted', updated=? WHERE id=? AND state IN (?,?,?)",
            (time.time(), key, *ACTIVE),
        )


def query(q):
    with database() as db:
        _init(db)
        _live(db)
        cols = "SELECT id, action, target, state, started, updated, json_remove(details,'$._owner') FROM tasks"
        if q.id:
            rows = db.execute(cols + " WHERE id=?", (q.id,)).fetchall()
            if not rows:
                raise ValueError("Unknown task")
        else:
            rows = db.execute(
                cols + " ORDER BY state IN (?,?,?) DESC, started DESC LIMIT ?",
                (*ACTIVE, q.limit),
            ).fetchall()
        return dict(
            items=[
                dict(
                    id=key,
                    action=action,
                    target=target,
                    status=state,
                    started=start,
                    updated=updated,
                    cancellable=state == "running",
                    **json.loads(details),
                )
                for key, action, target, state, start, updated, details in rows
            ]
        )


def cancel(q):
    with database() as db:
        _init(db)
        _live(db)
        result = db.execute(
            "UPDATE tasks SET state='cancelling',updated=? WHERE id=? AND state='running'",
            (time.time(), q.id),
        )
        if result.rowcount != 1:
            raise ValueError(
                "Unknown task or cancellation window closed. Check workspace tasks."
            )
    return dict(id=q.id, status="cancelling")


class Task:
    def __init__(self, action, request, *, task_id=None):
        self.id = task_id or uuid4().hex
        self.action = action
        self.next = 0
        self.sealed = False
        self.hashes = None
        self.max_output_bytes = None
        self.details = dict(phase="preparing")
        self.target = getattr(request, "release", None) or request.dataset
        proc = psutil.Process()
        self.owner = hash(proc)
        now = time.time()
        with database() as db:
            _init(db)
            db.execute(
                "DELETE FROM tasks WHERE id IN (SELECT id FROM tasks WHERE state NOT IN (?,?,?) ORDER BY started DESC LIMIT -1 OFFSET 39)",
                ACTIVE,
            )
            db.execute(
                "INSERT INTO tasks VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    self.id,
                    action,
                    self.target,
                    now,
                    os.getpid(),
                    proc.create_time(),
                    "running",
                    now,
                    json.dumps(dict(self.details, _owner=self.owner)),
                ),
            )

    def update(self, phase, *, seal=False, **counts):
        if self.sealed:
            return
        if self.details["phase"] != phase:
            self.details = {"phase": phase}
            self.next = 0
        self.details.update(counts)
        if not seal and time.monotonic() < self.next:
            return
        with database() as db:
            changed = db.execute(
                "UPDATE tasks SET state=?, updated=?, details=? WHERE id=? AND state='running'",
                (
                    "finalizing" if seal else "running",
                    time.time(),
                    json.dumps(dict(self.details, _owner=self.owner)),
                    self.id,
                ),
            )
            if changed.rowcount != 1:
                raise Cancelled("Workspace task cancelled")
        self.sealed = seal
        self.next = time.monotonic() + 0.15

    def finish(self, status, **result):
        with database() as db:
            db.execute(
                "UPDATE tasks SET state=?,updated=?,details=? WHERE id=?",
                (status, time.time(), json.dumps(self.details | result), self.id),
            )


def report(phase, **counts):
    if task := current.get():
        task.update(phase, **counts)


def seal():
    # Atomically refuse any subsequent cancel before committing the catalog
    # or returning a finished file from the guarded exclusive-create scope.
    if task := current.get():
        task.update(task.details["phase"], seal=True)


def hash_files(files, read):
    task = current.get()
    if not task:
        return {p: read(p) for p in files}
    if task.hashes is not None:
        if task.action == "register" and len(files) != len(task.hashes):
            raise InputsChanged("Source membership changed")
        try:
            return {p: task.hashes[stamp] for p, stamp in files.items()}
        except KeyError as exc:
            raise InputsChanged("Input changed since planning. Plan again.") from exc
    result = {}
    done = 0
    total = sum(x[2] for x in files.values())
    task.update("hashing", files=0, total_files=len(files), bytes=0, total_bytes=total)
    for p, stamp in files.items():
        result[p] = read(p)
        done += stamp[2]
        task.update("hashing", files=len(result), bytes=done)
    return result


def digest(f):
    task = current.get()
    if not task or task.details["phase"] != "hashing":
        return hashlib.file_digest(f, "sha256").hexdigest()
    base = task.details["bytes"]
    h = hashlib.sha256()
    while chunk := f.read(2**20):
        h.update(chunk)
        task.update("hashing", bytes=base + f.tell())
    return h.hexdigest()


def run(action, q, fn):
    task = Task(action, q)
    return run_task(task, fn)


def run_task(task, fn):
    token = current.set(task)
    try:
        result = fn()
    except Cancelled:
        task.finish("cancelled")
        raise
    except BaseException as err:
        task.finish("failed", error=type(err).__name__)
        raise
    else:
        summary = {
            k: result[k]
            for k in (
                "release",
                "name",
                "bytes",
                "sha256",
                "result",
                "reused",
                "computed",
                "samples",
                "new_bytes",
            )
            if k in result
        }
        if task.action == "verify":
            summary["verification"] = result["status"]
        task.finish("completed", **summary)
        return result
    finally:
        current.reset(token)
