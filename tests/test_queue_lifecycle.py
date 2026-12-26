"""Queue crash tests use only a temporary registry and processes spawned here."""

import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import psutil
import pytest

from robotops import jobs, registry
from robotops.util import write


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "ROOT", tmp_path / "jobs")
    monkeypatch.setattr(registry, "STATE", tmp_path)
    monkeypatch.setattr(jobs, "wake", lambda: None)
    monkeypatch.setenv("ROBOTOPS_HOME", str(tmp_path))
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[1]))
    monkeypatch.setenv("ROBOTOPS_WORKSPACE", str(tmp_path / "empty"))
    monkeypatch.setenv("ROBOTOPS_BENCH", str(tmp_path / "empty"))
    return tmp_path


def command(code, **extra):
    return dict(task="command", argv=[sys.executable, "-c", code], **extra)


def wait_for(predicate, timeout=6):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.04)
    return False


def exited(proc):
    try:
        return not proc.is_running() or proc.status() == psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        # The supervisor may reap the child between the two observations.
        return True


def test_crash_releases_command(isolated):
    marker = isolated / "started"
    code = f"import os,time;open({str(marker)!r},'w').write(str(os.getpid()));time.sleep(12)"
    id = jobs.submit(dict(steps=[command(code)]))
    p = subprocess.Popen([sys.executable, "-m", "robotops.cli", "worker"], cwd=isolated)
    child = None
    try:
        assert wait_for(lambda: marker.exists() and marker.stat().st_size)
        child = psutil.Process(int(marker.read_text()))
        p.kill()
        p.wait(timeout=3)
        assert wait_for(lambda: exited(child), 3)
        jobs.worker()
        state = jobs.status(id)
        assert (
            state["status"] == "interrupted"
            and "child" not in state
            and "pid" not in state
        )
    finally:
        if p.poll() is None:
            p.terminate()
            p.wait(timeout=3)
        if child and child.is_running():
            try:
                child.kill()
            except psutil.NoSuchProcess:
                pass


def test_audit_failure_stops_queue_step(isolated):
    f = isolated / "bad.npz"
    np.savez(f, t=np.array([0.0, 0.0, 1.0]))
    write(isolated / "sources.json", {"broken": str(f)})
    marker = isolated / "later"
    id = jobs.submit(
        dict(
            steps=[
                dict(task="audit", ids=["broken"]),
                command(f"open({str(marker)!r},'w').close()"),
            ]
        )
    )
    jobs.worker()
    assert jobs.status(id)["status"] == "failed"
    assert jobs.status(id)["step"] == 0 and not marker.exists()
    assert (jobs.job(id) / "step-00/summary.json").is_file()


def test_bad_state_does_not_block_queue(isolated):
    title = jobs.ROOT / "01234567890abcde"
    title.mkdir(parents=True)
    (title / "state.json").write_text("{")
    valid = jobs.submit(dict(steps=[command("pass")]))
    jobs.worker()
    assert jobs.status(valid)["status"] == "completed"
    assert any(r["status"] == "unreadable" for r in jobs.list_jobs())


def test_command_timeout(isolated):
    id = jobs.submit(dict(steps=[command("import time;time.sleep(9)", timeout_s=0.25)]))
    jobs.worker()
    assert (
        jobs.status(id)["status"] == "failed"
        and "timeout" in jobs.status(id)["error"].lower()
    )


def test_parallel_submissions_once(isolated):
    out = isolated / "record"

    def submit(i):
        return jobs.submit(
            dict(steps=[command(f"open({str(out)!r},'a').write('{i}')")])
        )

    with ThreadPoolExecutor(4) as pool:
        ids = list(pool.map(submit, range(4)))
        list(pool.map(lambda _: jobs.worker(), range(3)))
    assert sorted(out.read_text()) == list("0123")
    assert all(jobs.status(id)["status"] == "completed" for id in ids)


def test_cancel_queued_and_single_resume(isolated):
    marker = isolated / "count"
    job_id = jobs.submit(dict(steps=[command(f"open({str(marker)!r},'a').write('x')")]))
    jobs.cancel(job_id)
    assert jobs.status(job_id)["status"] == "cancelled"
    jobs.worker()
    assert not marker.exists()

    def attempt(_):
        try:
            jobs.resume(job_id)
            return True
        except ValueError:
            return False

    with ThreadPoolExecutor(4) as pool:
        assert sum(pool.map(attempt, range(4))) == 1
    jobs.worker()
    assert jobs.status(job_id)["status"] == "completed" and marker.read_text() == "x"
    with pytest.raises(ValueError):
        jobs.cancel(job_id)


def test_cancel_active_with_descendant(isolated):
    marker = isolated / "descendant"
    grandchild = f"import time,os;open({str(marker)!r},'w').write(str(os.getpid()));time.sleep(15)"
    script = f"import subprocess,sys,time;subprocess.Popen([sys.executable,'-c',{grandchild!r}]); time.sleep(15)"
    job_id = jobs.submit(dict(steps=[command(script)]))
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(jobs.worker)
        try:
            assert wait_for(lambda: marker.exists() and marker.stat().st_size)
            proc = psutil.Process(int(marker.read_text()))
            jobs.cancel(job_id)
            future.result(timeout=6)
            assert jobs.status(job_id)["status"] == "cancelled"
            assert wait_for(
                lambda: exited(proc),
                2,
            )
        finally:
            if not future.done():
                (jobs.job(job_id) / "cancel").touch()


def test_missing_program_is_reported(isolated):
    job_id = jobs.submit(
        dict(steps=[dict(task="command", argv=[str(isolated / "missing")])])
    )
    jobs.worker()
    assert jobs.status(job_id)["status"] == "failed"
    assert "missing" in (jobs.job(job_id) / "run.log").read_text()


def test_spec_edit_after_submit_stops_work(isolated):
    marker = isolated / "marker"
    job_id = jobs.submit(dict(steps=[command("pass")]))
    write(
        jobs.job(job_id) / "job.json",
        dict(steps=[command(f"open({str(marker)!r},'w').close()")]),
    )
    jobs.worker()
    assert not marker.exists()
    assert jobs.status(job_id)["status"] == "failed"


@pytest.mark.parametrize("change", ["edit", "delete", "add", "replace_dir", "symlink"])
def test_resume_checks_saved_outputs_before_skipping(isolated, change):
    allow = isolated / "allow"
    marker = isolated / "downstream"
    id = jobs.submit(
        dict(
            steps=[
                command("open('result','w').write('abc')"),
                command(
                    f"open({str(allow)!r}).close();open({str(marker)!r},'w').close()"
                ),
            ]
        )
    )
    jobs.worker()
    assert jobs.status(id)["step"] == 1
    allow.touch()
    path = jobs.job(id) / "step-00/result"
    if change == "edit":
        path.write_text("xyz")
    elif change == "delete":
        path.unlink()
    elif change == "add":
        path.with_name("more").touch()
    elif change == "replace_dir":
        path.parent.rename(path.parent.with_name("old"))
    else:
        path.unlink()
        path.symlink_to(allow)
    with pytest.raises(ValueError, match="step-00"):
        jobs.resume(id)
    assert not marker.exists() and jobs.status(id)["status"] == "failed"


def test_source_removal_blocks_job(isolated):
    id = jobs.submit(dict(steps=[command("pass")]))
    (jobs.job(id) / "source/jobs.py").unlink()
    jobs.worker()
    assert jobs.status(id)["status"] == "failed"


def test_later_step_cannot_rewrite_results(isolated):
    id = jobs.submit(
        dict(
            steps=[
                command("open('x','w').write('a')"),
                command("open('../step-00/x','w').write('b')"),
            ]
        )
    )
    jobs.worker()
    assert jobs.status(id)["status"] == "failed"
    assert "step-00/x" in jobs.status(id)["error"]


def test_verify_and_retry(isolated):
    id = jobs.submit(dict(steps=[command("open('f','w').write('ok')")]))
    jobs.worker()
    folder = jobs.job(id)
    assert jobs.verify(id) == dict(id=id, verified=True, steps=1, files=1)
    (folder / "evidence/step-00.json").write_text("{}")
    with pytest.raises(ValueError, match="evidence"):
        jobs.verify(id)
    new = jobs.retry(id)
    assert jobs.status(new)["parent"] == id
    (folder / "job.json").write_text("{}")
    with pytest.raises(ValueError, match="specification"):
        jobs.retry(id)


def test_edit_after_resume_before_execution(isolated):
    ok = isolated / "ok"
    id = jobs.submit(
        dict(
            steps=[
                command("open('f','w').write('before')"),
                command(f"open({str(ok)!r}).close()"),
            ]
        )
    )
    jobs.worker()
    ok.touch()
    jobs.resume(id)
    (jobs.job(id) / "step-00/f").write_text("after")
    jobs.worker()
    assert jobs.status(id)["status"] == "failed"
    assert "step-00/f" in jobs.status(id)["error"]


def test_resume_keeps_partial_attempt_out_of_completed_results(isolated):
    gate = isolated / "ready"
    code = f"""
from pathlib import Path
if not Path({str(gate)!r}).exists():
    Path("draft").write_text("incomplete")
    raise SystemExit(10)
Path("final").write_text("complete")
"""
    id = jobs.submit(
        dict(steps=[command("open('first','w').write('done')"), command(code)])
    )
    jobs.worker()
    folder = jobs.job(id)
    assert jobs.status(id)["status"] == "failed"
    first = (folder / "step-00/first").stat().st_mtime_ns
    for _ in range(2):
        jobs.resume(id)
        jobs.worker()
        assert jobs.status(id)["status"] == "failed"
    gate.touch()
    jobs.resume(id)
    jobs.worker()
    assert jobs.status(id)["status"] == "completed"
    assert jobs.verify(id)["files"] == 2
    assert not (folder / "step-01/draft").exists()
    assert (folder / "step-01/final").read_text() == "complete"
    assert (folder / "step-00/first").stat().st_mtime_ns == first
    saved = list(folder.glob("partial-01-*/draft"))
    assert len(saved) == 3
    assert all(path.read_text() == "incomplete" for path in saved)


def test_failed_audit_resumes_at_episode_granularity(isolated):
    ok = isolated / "ok.npz"
    bad = isolated / "bad.npz"
    np.savez(ok, t=np.arange(3))
    np.savez(bad, t=np.zeros(3))
    write(isolated / "sources.json", {"ok": str(ok), "bad": str(bad)})
    id = jobs.submit(dict(steps=[dict(task="audit", ids=["ok", "bad"])]))
    jobs.worker()
    assert jobs.status(id)["status"] == "failed"
    folder = jobs.job(id)
    episodes = folder / "step-00/episodes"
    stamps = {p.name: p.stat().st_mtime_ns for p in episodes.glob("*.json")}
    assert len(stamps) == 2
    np.savez(bad, t=np.arange(4))
    jobs.resume(id)
    jobs.worker()
    assert jobs.verify(id)["verified"]
    assert (
        sum(p.stat().st_mtime_ns == stamps[p.name] for p in episodes.glob("*.json"))
        == 1
    )
    assert not list(folder.glob("partial-*"))


def test_supervisor_cleans_background_writers_before_recording(isolated):
    code = """
import subprocess,sys
subprocess.Popen([sys.executable,"-c","import time; time.sleep(0.65); open('late','w').close()"])
open("ok","w").close()
"""
    id = jobs.submit(dict(steps=[command(code)]))
    jobs.worker()
    assert jobs.status(id)["status"] == "completed"
    time.sleep(0.85)
    assert not (jobs.job(id) / "step-00/late").exists()
    assert jobs.verify(id)["files"] == 1


def test_cancel_during_final_result_check_is_not_lost(isolated, monkeypatch):
    ident = jobs.submit(dict(steps=[command("open('one','a').write('once')")]))
    original = jobs.evidence.check

    def check(folder, state, **kw):
        result = original(folder, state, **kw)
        if state["status"] == "completed":
            jobs.cancel(ident)
        return result

    monkeypatch.setattr(jobs.evidence, "check", check)
    jobs.worker()
    assert jobs.status(ident)["status"] == "cancelled"
    assert jobs.status(ident)["step"] == 1
    monkeypatch.setattr(jobs.evidence, "check", original)
    jobs.resume(ident)
    jobs.worker()
    assert jobs.verify(ident)["files"] == 1
    assert (jobs.job(ident) / "step-00/one").read_text() == "once"


@pytest.mark.parametrize("problem", ["permission", "nonzero", "timeout"])
def test_broken_gpu_monitor_does_not_fail_cpu_job(isolated, monkeypatch, problem):
    ident = jobs.submit(dict(steps=[command("import time; time.sleep(0.3)")]))

    def probe(argv, **kw):
        assert argv[0] == "/fake/nvidia-smi"
        if problem == "permission":
            raise PermissionError("denied")
        if problem == "timeout":
            raise subprocess.TimeoutExpired(argv, kw["timeout"])
        return subprocess.CompletedProcess(argv, 7, "stale reading", "no driver")

    monkeypatch.setattr(jobs.shutil, "which", lambda name: "/fake/nvidia-smi")
    monkeypatch.setattr(jobs.subprocess, "run", probe)
    jobs.worker()
    state = jobs.status(ident)
    assert state["status"] == "completed"
    assert state["gpu_error"]
    assert "gpu" not in state


def test_selected_worker_avoids_unrelated_queue_state(isolated):
    import fcntl

    waiting, stale, chosen = [
        jobs.submit(dict(steps=[command("pass")]), launch=False) for _ in range(3)
    ]
    for key in (stale, chosen):
        item = dict(jobs.status(key), status="running", pid=123, child=456)
        write(jobs.job(key) / "state.json", item)
    with (jobs.ROOT / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        assert jobs.run_one(chosen) is None
        assert jobs.status(chosen)["status"] == "running"
    stopped = jobs.run_one(chosen)
    assert stopped["status"] == "interrupted"
    assert "pid" not in stopped and "child" not in stopped
    assert not (jobs.job(chosen) / "step-00").exists()
    jobs.resume(chosen, launch=False)
    assert jobs.run_one(chosen)["status"] == "completed"
    with pytest.raises(ValueError, match="completed"):
        jobs.run_one(chosen)
    assert jobs.status(stale)["status"] == "running"
    assert jobs.status(waiting)["status"] == "queued"
