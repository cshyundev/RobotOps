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
        assert wait_for(
            lambda: not child.is_running() or child.status() == psutil.STATUS_ZOMBIE, 3
        )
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
                lambda: not proc.is_running() or proc.status() == psutil.STATUS_ZOMBIE,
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
