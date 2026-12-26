"""A base worker must not consume jobs requiring optional model packages."""

import sys
from pathlib import Path

import numpy as np
import pytest

from robotops import cli, hub, jobs, registry
from robotops.bootstrap import needs_models
from robotops.util import read, write


@pytest.fixture
def base(tmp_path, monkeypatch):
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setenv("ROBOTOPS_HOME", str(tmp_path))
    monkeypatch.setenv("ROBOTOPS_WORKSPACE", str(tmp_path / "empty"))
    monkeypatch.setenv("ROBOTOPS_BENCH", str(tmp_path / "empty"))
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[1]))
    monkeypatch.setattr(registry, "STATE", tmp_path)
    monkeypatch.setattr(jobs, "ROOT", tmp_path / "jobs")
    monkeypatch.setattr(jobs, "wake", lambda: None)
    monkeypatch.setattr(
        jobs, "missing_model_packages", lambda: ["torch"], raising=False
    )
    monkeypatch.setattr(hub, "snapshot", lambda *args: Path("a" * 40))
    src = tmp_path / "demo.npz"
    np.savez(src, timestamp=np.arange(3), rgb=np.zeros((3, 24, 24, 3), np.uint8))
    write(tmp_path / "sources.json", {"demo": str(src)})
    return tmp_path


def neural():
    return dict(task="infer", models=["embedding"], id="demo", frames=[0])


def audit():
    return dict(task="audit", ids=["demo"])


def enqueue(*steps):
    return jobs.submit({"steps": list(steps)}, launch=False)


def files(key):
    folder = jobs.job(key)
    return {
        p.relative_to(folder): (p.stat().st_mtime_ns, p.read_bytes())
        for p in folder.rglob("*")
        if p.is_file()
    }


def test_skip_whole_mixed_job_and_keep_other_jobs_moving(base, monkeypatch, capsys):
    first = enqueue(audit(), neural())
    cpu = enqueue(audit())
    second = enqueue(neural())
    before = {k: files(k) for k in (first, second)}
    monkeypatch.setattr(sys, "argv", ["robotctl", "worker"])
    with pytest.raises(SystemExit) as err:
        cli.main()
    out = capsys.readouterr()
    assert err.value.code == 3 and "models" in out.err
    assert first in out.err and second in out.err
    assert jobs.status(cpu)["status"] == "completed"
    for key in before:
        assert files(key) == before[key]
        assert jobs.status(key)["status"] == "queued"
        assert not list(jobs.job(key).glob("step-*"))
    assert jobs.worker() == [first, second]
    jobs.cancel(first)
    assert jobs.worker() == [second]
    assert jobs.status(first)["status"] == "cancelled"


def test_ready_worker_can_pick_up_original_id(base, monkeypatch):
    key = enqueue(neural())
    assert jobs.worker() == [key]
    monkeypatch.setattr(jobs, "missing_model_packages", lambda: [])
    observed = []

    def execute(job_id, fd):
        observed.append(job_id)
        jobs.cancel(job_id)

    monkeypatch.setattr(jobs, "execute", execute)
    jobs.worker()
    assert observed == [key]


def test_tampered_spec_is_not_mistaken_for_unavailable_packages(base):
    damaged = enqueue(neural())
    write(jobs.job(damaged) / "job.json", {"steps": [neural(), neural()]})
    pending = enqueue(neural())
    assert jobs.worker() == [pending]
    assert jobs.status(damaged)["status"] == "failed"
    assert "specification changed" in jobs.status(damaged)["error"]


def test_remaining_steps_determine_resume_not_retry(base, monkeypatch):
    key = enqueue(neural(), audit())
    folder = jobs.job(key)
    write(folder / "state.json", dict(read(folder / "state.json"), step=1))
    assert not needs_models("worker", [])
    assert not needs_models("resume", [key])
    assert needs_models("retry", [key])
    # Only inspect scheduling here. A fabricated checkpoint has no evidence.
    observed = []

    def execute(job_id, fd):
        observed.append(job_id)
        jobs.cancel(job_id)

    monkeypatch.setattr(jobs, "execute", execute)
    jobs.worker()
    assert observed == [key]


def test_worker_rechecks_for_cancellation(base, monkeypatch):
    first = enqueue(neural())
    second = enqueue(audit())

    def execute(job_id, fd):
        assert job_id == second
        jobs.cancel(first)
        jobs.cancel(second)

    monkeypatch.setattr(jobs, "execute", execute)
    assert not jobs.worker()


def test_auto_submit_explains_missing_runtime(base, monkeypatch, capsys):
    spec = base / "spec.json"
    write(spec, {"steps": [neural()]})
    monkeypatch.setattr(sys, "argv", ["robotctl", "submit", str(spec)])
    cli.main()
    out = capsys.readouterr()
    job_id = out.out.strip()
    assert jobs.status(job_id)["status"] == "queued"
    assert job_id in out.err and "models" in out.err
