"""Single-host durable queue. Commands are local trusted YAML, never sent by web or MCP."""

import datetime
import fcntl
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

import psutil
import yaml

from . import evidence
from .planning import config, missing_model_packages, plan, requires_models
from .util import STATE, read, sha, write

ROOT = STATE / "jobs"
JOB_STATES = ("queued", "running", "failed", "completed", "cancelled", "interrupted")


def now():
    return datetime.datetime.now(datetime.UTC).isoformat()


def job(id):
    if not re.fullmatch("[0-9a-f]{16}", id):
        raise ValueError("Invalid job id")
    return ROOT / id


def list_jobs():
    result = []
    for file in ROOT.glob("*/state.json"):
        id = file.parent.name
        try:
            item = status(id)
        except (ValueError, KeyError, TypeError, OSError) as ex:
            item = {"id": id, "status": "unreadable", "error": str(ex)}
        result.append(item)
    return sorted(
        result, key=lambda item: (item.get("created", ""), item["id"]), reverse=True
    )


def select_jobs(rows, *, state=None, offset=0, limit=None):
    if (
        type(offset) is not int
        or offset < 0
        or (limit is not None and (type(limit) is not int or limit < 1))
    ):
        raise ValueError("Use a non-negative offset and positive limit")
    if state is not None:
        if state not in (*JOB_STATES, "unreadable"):
            raise ValueError("Unknown job state")
        rows = [row for row in rows if row["status"] == state]
    return rows[offset : None if limit is None else offset + limit]


def queue_summary(rows=None):
    if rows is None:
        rows = list_jobs()
    missing = missing_model_packages()
    waiting = [
        row["id"]
        for row in reversed(rows)
        if missing and row["status"] == "queued" and _needs_runtime(row)
    ]
    return dict(
        total=len(rows),
        states=dict(Counter(row["status"] for row in rows)),
        missing_model_packages=missing,
        waiting_for_models=waiting,
    )


def log_tail(id, *, lines=None):
    """Read a bounded suffix of a possibly still growing or non-UTF-8 log."""
    if lines is not None and (type(lines) is not int or not 1 <= lines <= 10000):
        raise ValueError("Use --lines 1..10000")
    path = job(id) / "run.log"
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError(f"Expected a regular run.log for {id}")
    if not path.exists():
        item = status(id)
        msg = f"{id} · {item['status']} · 기록된 로그가 없습니다."
        if item.get("error"):
            msg += f" {item['error']}"
        return msg, False
    # Four bytes per Unicode character plus space for a split code point.
    budget = 65536 if lines is None else 1024 * 1024
    with path.open("rb") as f:
        size = f.seek(0, os.SEEK_END)
        start = max(0, size - budget)
        f.seek(start)
        raw = f.read(min(size, budget))
    if start:
        for _ in range(3):
            if not raw or raw[0] & 0xC0 != 0x80:
                break
            raw = raw[1:]
    text = (
        raw.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
    )
    if lines is None:
        return text[-16000:], False
    tail = text.removesuffix("\n").rsplit("\n", lines)
    clipped = bool(start and len(tail) <= lines)
    return "\n".join(tail[-lines:]) + ("\n" if text.endswith("\n") else ""), clipped


def status(id):
    return _read_state(job(id), id)


def wait(id, timeout=300, *, progress=None):
    """Observe one job without acquiring a worker lock or changing its lifecycle."""
    if type(timeout) not in (float, int) or not math.isfinite(timeout) or timeout < 0:
        raise ValueError("Use a non-negative finite --timeout in seconds")
    end = time.monotonic() + timeout
    last = None
    while True:
        item = status(id)
        key = (item["status"], item["step"], item["total"])
        if progress and key != last:
            progress(*key)
            last = key
        if item["status"] not in ("queued", "running"):
            return item
        remaining = end - time.monotonic()
        if remaining <= 0:
            return item
        time.sleep(min(0.25, remaining))


def _read_state(folder, expected=None):
    path = folder / "state.json"
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Missing or linked state in {folder.name}")
    item = read(path)
    if (
        not isinstance(item, dict)
        or not isinstance(item.get("id"), str)
        or not re.fullmatch("[0-9a-f]{16}", item["id"])
        or (expected is not None and item["id"] != expected)
        or not isinstance(item.get("created"), str)
        or any(k in item and not isinstance(item[k], str) for k in ("started", "title"))
        or type(item.get("step")) is not int
        or type(item.get("total")) is not int
        or item["total"] < 1
        or not 0 <= item["step"] <= item["total"]
        or not isinstance(item.get("status"), str)
        or item.get("status") not in JOB_STATES
        or (item["status"] == "completed" and item["step"] != item["total"])
    ):
        raise ValueError(f"Invalid job state in {folder.name}")
    return item


@contextmanager
def _transition(id):
    with (job(id) / ".transition").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield status(id)


def submit(spec, launch=True, parent=None):
    spec, description = plan(spec, verify_assets=True)
    id = uuid.uuid4().hex[:16]
    ROOT.mkdir(parents=True, exist_ok=True)
    # Keep state.json below the worker's scan depth until all files are ready.
    with tempfile.TemporaryDirectory(dir=ROOT, prefix=".submit-") as staging:
        folder = Path(staging) / id
        folder.mkdir()
        write(folder / "job.json", spec)
        write(folder / "plan.json", description)
        pkg = Path(__file__).parent
        for p in evidence.source_files(pkg, current=True):
            dest = folder / "source" / evidence.source_name(pkg, p)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p, dest)
        write(
            folder / "state.json",
            dict(
                id=id,
                parent=parent,
                title=spec.get("title") or id,
                created=now(),
                status="queued",
                spec_sha256=sha(folder / "job.json"),
                plan_sha256=sha(folder / "plan.json"),
                source_sha256=evidence.sources(folder / "source"),
                step_sha256=[],
                step=0,
                total=len(spec["steps"]),
            ),
        )
        folder.rename(job(id))
    if launch:
        wake()
    return id


def _env():
    env = dict(os.environ, ROBOTOPS_HOME=str(ROOT.parent.resolve()))
    env.pop("ROBOTOPS_REGISTRY_TOKEN", None)
    for key in ("ROBOTOPS_WORKSPACE", "ROBOTOPS_BENCH"):
        if env.get(key):
            env[key] = str(Path(env[key]).expanduser().resolve())
    return env


def wake():
    with open(os.devnull, "wb") as sink:
        subprocess.Popen(
            [sys.executable, "-m", "robotops.cli", "worker"],
            start_new_session=True,
            env=_env(),
            stdout=sink,
            stderr=sink,
            stdin=subprocess.DEVNULL,
        )


def _verify(
    folder, state, *, inputs=False, sources=False, models=False, packaged=False
):
    if state["status"] != "completed":
        raise ValueError("Verification requires a completed job")
    spec, files = evidence.check(folder, state, detached=packaged)
    if packaged:
        evidence.check_package(folder, state, files)
    summary = dict(id=state["id"], verified=True, steps=state["step"], files=len(files))
    if inputs or sources or models:
        plan = evidence.checked_plan(folder, state)
    if sources:
        from .inputs import verify_audits

        summary["sources"] = verify_audits(folder, spec, plan)
        summary["artifacts_verified"] = True
        summary["verified"] = not summary["sources"]["differences"]
    if models:
        from .weights import job_models

        summary["models"] = job_models(spec, plan)
        summary["artifacts_verified"] = True
        summary["verified"] = (
            summary["verified"] and not summary["models"]["differences"]
        )
    if inputs:
        from .inputs import verify_current

        summary["input_frames"] = verify_current(spec, plan)
    return summary, files


def verify(id, *, inputs=False, sources=False, models=False):
    with _transition(id) as state:
        return _verify(job(id), state, inputs=inputs, sources=sources, models=models)[0]


def verify_folder(path, *, inputs=False, sources=False, models=False):
    """Read a delivered job or a raw ID directory without locking or importing it."""
    folder = Path(path).expanduser()
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError("Expected a job directory")
    marker = folder / "robotops-job.json"
    packaged = marker.exists() or marker.is_symlink()
    state = _read_state(folder, None if packaged else folder.name)
    summary, _ = _verify(
        folder, state, inputs=inputs, sources=sources, models=models, packaged=packaged
    )
    return summary


def _destination(out):
    out = Path(out).expanduser()
    if out.resolve().is_relative_to(ROOT.resolve()):
        raise ValueError("Choose a destination outside the queue")
    if out.exists() or out.is_symlink():
        raise FileExistsError(out)
    return out


def export_preview(id, index, out):
    """Render only recorded inference results, without touching queue contents."""
    from .preview import render

    out = _destination(out)
    folder = job(id)
    state = status(id)
    if type(index) is not int or not 0 <= index < state["step"]:
        raise ValueError("Choose a completed inference step")
    spec, _ = evidence.check(folder, state)
    if spec["steps"][index]["task"] != "infer":
        raise ValueError("Choose a completed inference step")
    out.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".preview-") as tmp:
        pending = Path(tmp) / "preview.html"
        render(folder / f"step-{index:02}", pending)
        os.link(pending, out)
    return out


def export_job(id, out):
    """Stage on the destination volume. Publish only after independent verification."""
    folder = job(id)
    out = _destination(out)
    with _transition(id) as state:
        _, results = _verify(folder, state)
        files = evidence.delivery_files(folder, state, results)
        out.parent.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(dir=out.parent, prefix=".export-") as tmp:
            dest = Path(tmp) / "delivery"
            dest.mkdir()
            for j in range(state["total"]):
                (dest / f"step-{j:02}").mkdir()
            for name in sorted(files):
                f = folder / name
                target = dest / name
                if not f.is_file() or f.is_symlink():
                    raise ValueError(f"Expected a regular file: {name}")
                target.parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(f, target)
            from .job_page import render

            render(dest, state)
            write(
                dest / "robotops-job.json",
                dict(
                    format="robotops.job/1",
                    id=id,
                    state_sha256=sha(folder / "state.json"),
                    index_sha256=sha(dest / "index.html"),
                ),
            )
            summary = verify_folder(dest)
            if out.exists() or out.is_symlink():
                raise FileExistsError(out)
            dest.rename(out)
        return dict(**summary, folder=str(out))


def retry(id, *, launch=True):
    return submit(evidence.specification(job(id), status(id)), parent=id, launch=launch)


def resume(id, *, launch=True):
    with _transition(id) as s:
        if s["status"] not in ("failed", "interrupted", "cancelled"):
            raise ValueError("Resume requires a stopped job")
        evidence.check(job(id), s, runnable=True)
        s.update(status="queued", resumed=now())
        for key in ("ended", "error", "heartbeat", "rss_mb", "gpu", "gpu_error"):
            s.pop(key, None)
        folder = job(id)
        (folder / "cancel").unlink(missing_ok=True)
        write(folder / "state.json", s)
    if launch:
        wake()


def cancel(id):
    with _transition(id) as s:
        if s["status"] == "queued":
            s.update(status="cancelled", ended=now())
            write(job(id) / "state.json", s)
        elif s["status"] == "running":
            (job(id) / "cancel").touch()
        elif s["status"] != "cancelled":
            raise ValueError("Cancel requires a queued or running job")


def _sample_gpu(state, tool):
    # Optional telemetry should not determine whether a step succeeds.
    state.pop("gpu", None)
    state.pop("gpu_error", None)
    try:
        result = subprocess.run(
            [tool, "--query-gpu=memory.used,utilization.gpu", "--format=csv,noheader"],
            timeout=1,
            capture_output=True,
            text=True,
            errors="replace",
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        state["gpu_error"] = str(exc)[:250]
        return
    if result.returncode:
        state["gpu_error"] = (
            result.stderr.strip()[:250] or f"nvidia-smi exited {result.returncode}"
        )
    else:
        state["gpu"] = result.stdout.strip()


def execute(id, lock_fd):
    folder = job(id)
    state = folder / "state.json"
    with _transition(id) as s:
        if s["status"] != "queued":
            return
        s.setdefault("started", now())
        s.pop("error", None)
        s.pop("ended", None)
        s.update(status="running", pid=os.getpid())
        write(state, s)
    try:
        spec, _ = evidence.check(folder, s, runnable=True)
        spec = config(spec)
        for j, step in enumerate(spec["steps"]):
            if j < s["step"]:
                continue
            if (folder / "cancel").exists():
                raise InterruptedError()
            out = folder / f"step-{j:02}"
            if out.is_symlink():
                raise ValueError(f"Linked step: {out}")
            # Only audit has its own verified, episode-level resume protocol.
            # Keep all other partial attempts outside the new step's evidence.
            if out.exists() and step["task"] != "audit":
                if not out.is_dir() or not s.get("resumed"):
                    raise ValueError(f"Unexpected step output: {out}")
                saved = folder / f"partial-{j:02}-{uuid.uuid4().hex}"
                out.rename(saved)
                with (folder / "run.log").open("a") as log:
                    print(now(), "Saved incomplete attempt", saved.name, file=log)
            out.mkdir(exist_ok=True)
            if step["task"] == "command":
                cmd = step["argv"]
            else:
                cmd = [sys.executable, "-m", "robotops.cli", "_step", s["id"], str(j)]
            with open(folder / "run.log", "a") as log:
                print(now(), j, step["task"], file=log, flush=True)
                p = subprocess.Popen(
                    [
                        sys.executable,
                        "-I",
                        # Isolated mode ignores PYTHONDONTWRITEBYTECODE.
                        # Keep the bundled stdlib inside the signed app immutable.
                        "-B",
                        "-S",
                        str(Path(__file__).with_name("supervise.py").resolve()),
                        *cmd,
                    ],
                    cwd=out,
                    pass_fds=(lock_fd,),
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=log,
                    start_new_session=True,
                    env={
                        **_env(),
                        "PYTHONUNBUFFERED": "1",
                        "ROBOTOPS_OUTPUT": str(out),
                    },
                )
                begin = time.monotonic()
                next_sample = begin
                gpu_tool = shutil.which("nvidia-smi")
                try:
                    child = int(p.stdout.readline().strip() or 0)
                    while p.poll() is None:
                        if (folder / "cancel").exists():
                            raise InterruptedError()
                        if time.monotonic() - begin > float(
                            step.get("timeout_s", 86400)
                        ):
                            raise TimeoutError("Step timeout")
                        if not child or time.monotonic() < next_sample:
                            time.sleep(0.05)
                            continue
                        next_sample = time.monotonic() + 1
                        try:
                            proc = psutil.Process(child)
                            s.update(
                                child=child,
                                rss_mb=round(proc.memory_info().rss / 2**20),
                                heartbeat=now(),
                            )
                            if gpu_tool:
                                _sample_gpu(s, gpu_tool)
                        except psutil.Error:
                            pass
                        else:
                            write(state, s)
                        time.sleep(0.1)
                finally:
                    p.stdin.close()
                    p.stdout.close()
                    p.wait()
                if (folder / "cancel").exists():
                    raise InterruptedError()
                if p.returncode:
                    raise RuntimeError(f"step {j} returned {p.returncode}, see run.log")
            s.pop("child", None)
            evidence.record(folder, s, j)
            s.update(step=j + 1)
            write(state, s)
        evidence.check(folder, dict(s, status="completed"))
        s.update(status="completed")
    except InterruptedError:
        s.update(status="cancelled")
    except Exception as ex:
        s.update(status="failed", error=str(ex))
    finally:
        s.update(ended=now())
        s.pop("child", None)
        s.pop("pid", None)
        # A cancellation can arrive while hashing a large final output.
        with _transition(id):
            if s["status"] == "completed" and (folder / "cancel").exists():
                s.update(status="cancelled")
            write(state, s)


def _needs_runtime(state):
    try:
        spec = evidence.specification(job(state["id"]), state)
        return requires_models(spec, state["step"])
    except (OSError, ValueError, KeyError, TypeError):
        # Let execute() record the integrity error instead of hiding a broken job.
        return False


def waiting_for_models(id):
    if not missing_model_packages():
        return False
    current = status(id)
    return current["status"] == "queued" and _needs_runtime(current)


def _interrupt(id):
    """Only the exclusive queue lock holder can declare a running job abandoned."""
    with _transition(id) as item:
        if item["status"] == "running":
            item.pop("child", None)
            item.pop("pid", None)
            item.update(status="interrupted", ended=now())
            write(job(id) / "state.json", item)
        return item


def run_one(id):
    """Process only one queued ID, or recover its stale running state without replay."""
    status(id)  # Reject missing or invalid IDs before opening the queue lock.
    with (ROOT / "lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return None
        item = status(id)
        if item["status"] == "running":
            return _interrupt(id)
        if item["status"] != "queued":
            raise ValueError(f"{id} is {item['status']}. Expected a queued job.")
        if missing_model_packages() and _needs_runtime(item):
            return item
        execute(id, lock.fileno())
        return status(id)


def worker():
    """Drain eligible work and return IDs still queued for a model-capable worker."""
    ROOT.mkdir(exist_ok=True, parents=True)
    with (ROOT / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for s in list_jobs():
            if s["status"] == "running":
                _interrupt(s["id"])
        base_only = bool(missing_model_packages())
        deferred = set()
        while True:
            todo = sorted(
                (s for s in list_jobs() if s["status"] == "queued"),
                key=lambda x: x["created"],
            )
            for state in todo:
                key = state["id"]
                if base_only and (key in deferred or _needs_runtime(state)):
                    deferred.add(key)
                    continue
                execute(key, lock.fileno())
                break
            else:
                # Each pass uses a fresh queue so cancellations drop out.
                return [state["id"] for state in todo]


def step(id, j):
    state = status(id)
    cfg = evidence.specification(job(id), state)["steps"][j]
    path = job(id) / f"step-{j:02}"
    if cfg["task"] == "audit":
        from .report import audit

        result = audit(path, cfg.get("ids"), cfg.get("deep", False), True)
    elif cfg["task"] == "infer":
        plan = evidence.checked_plan(job(id), state)
        if plan is None or "inputs" not in plan[j]:
            raise ValueError("Missing input plan. Use retry to create a new job.")
        result = infer(
            cfg,
            path,
            expected=plan[j]["inputs"],
            expected_models=plan[j].get("model_sha256"),
        )
    elif cfg["task"] == "inspect":
        from .research import export

        export(cfg["path"], path / "research.json", path / "research.html")
        result = dict(index="research.json", report="research.html")
    else:
        raise ValueError(cfg["task"])
    print(result)
    if cfg["task"] == "audit" and result["checks"].get("FAIL"):
        raise ValueError(f"Audit found failures, see {path / 'index.html'}")


def infer(cfg, path, *, expected=None, expected_models=None):
    from .data import load
    from .frames import FrameStore
    from .inputs import capture, compare

    cfg = dict(cfg)
    e = load(cfg["id"])
    idx = cfg.get("frames", [0])
    if not idx or len(idx) > 512:
        raise ValueError("1..512 frames per inference step")

    camera = cfg.get("camera") or next(iter(e.cameras))
    with FrameStore(path) as images:
        images.read(e, idx, camera)
        observed, _ = capture(e, camera, idx, images=images)
        if expected is not None:
            compare(expected, observed, cfg)
        del e
        return _run_inference(cfg, path, images, idx, camera, observed, expected_models)


def _run_inference(cfg, path, images, idx, camera, observed, expected_models):
    import numpy as np

    from .arrays import samples
    from .hub import Hub
    from .motion import write_results
    from .preview import render

    hub = Hub(cfg.get("device", "auto"))
    r = []
    for task in cfg["models"]:
        arr = hub.run(
            task,
            images,
            batch=int(cfg.get("batch", 4)),
            box=cfg.get("box"),
            foreground_disks=cfg.get("foreground_disks"),
            revision=cfg.get("revisions", {}).get(task),
            mmap_output=True,
            expected_model=(expected_models or {}).get(task),
        )
        file = path / (task + ".npy")
        if isinstance(arr, np.memmap):
            with file.open("wb") as target:
                write_results(target, samples(arr), len(arr))
        else:
            np.save(file, arr)
        del arr
        row = dict(
            hub.last,
            file=file.name,
            episode=cfg["id"],
            camera=camera,
            rgb_bytes=images.nbytes,
            rgb_spilled=images.spilled,
            frames=idx,
            sha256=sha(file),
            **observed,
        )
        if hub.last["device"] == "mps":
            import torch

            row.update(
                mps_driver_mb=round(torch.mps.driver_allocated_memory() / 2**20, 1)
            )
        r.append(row)
        write(path / "predictions.json", r)
        print(row, flush=True)
    hub.unload()
    render(path, path / "preview.html", images=images)
    return r


class _JobLoader(yaml.SafeLoader):
    def compose_mapping_node(self, anchor):
        # Check explicit keys before SafeLoader expands YAML merge defaults.
        node = super().compose_mapping_node(anchor)
        seen = {}
        for key, _ in node.value:
            if not isinstance(key, yaml.ScalarNode):
                continue
            location = f"{key.start_mark.line + 1}:{key.start_mark.column + 1}"
            if key.value in seen:
                raise ValueError(
                    f"Duplicate job key {key.value!r} at {seen[key.value]} and {location}"
                )
            seen[key.value] = location
        return node


def _unique_pairs(pairs):
    values = {}
    for key, value in pairs:
        if key in values:
            raise ValueError(f"Duplicate job key {key!r} in JSON")
        values[key] = value
    return values


def load_yaml(path, *, base_dir=None):
    text = Path(path).read_text(encoding="utf-8-sig")
    try:
        # Preserve JSON exponents and escaped Unicode pairs emitted by clients.
        document = json.loads(text, object_pairs_hook=_unique_pairs)
    except json.JSONDecodeError:
        document = yaml.load(text, Loader=_JobLoader)
    spec = config(document)
    for step in spec["steps"]:
        if step["task"] == "inspect":
            step["path"] = str(
                (
                    (
                        Path(base_dir).expanduser().resolve()
                        if base_dir
                        else Path(path).resolve().parent
                    )
                    / Path(step["path"]).expanduser()
                ).resolve()
            )
    return spec
