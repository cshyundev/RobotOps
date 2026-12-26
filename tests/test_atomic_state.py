import os
from pathlib import Path

import pytest

from robotops import jobs, util


@pytest.mark.parametrize("mode", ["serialization", "replace"])
def test_failed_state_write_is_clean(tmp_path, monkeypatch, mode):
    output = tmp_path / "settings.json"
    util.write(output, dict(value=5))
    if mode == "replace":

        def fail(*args):
            raise OSError("disk full")

        monkeypatch.setattr(os, "replace", fail)
    with pytest.raises((OSError, ValueError)):
        util.write(output, dict(value=float("nan") if mode == "serialization" else 6))
    assert util.read(output) == dict(value=5)
    assert list(tmp_path.iterdir()) == [output]


def test_snapshot_failure_never_publishes_incomplete_job(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "ROOT", tmp_path / "jobs")
    monkeypatch.setattr(jobs, "plan", lambda spec, **kw: (spec, []))

    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr(jobs.shutil, "copyfile", fail)
    with pytest.raises(OSError, match="disk full"):
        jobs.submit({"steps": []}, launch=False)
    assert jobs.list_jobs() == []
    assert not list(jobs.ROOT.glob("*"))


def test_job_snapshot_becomes_visible_only_when_ready(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "ROOT", tmp_path / "jobs")
    monkeypatch.setattr(jobs, "plan", lambda spec, **kw: (spec, []))

    def watch(path, value):
        util.write(path, value)
        if Path(path).name == "state.json":
            assert not jobs.list_jobs()

    monkeypatch.setattr(jobs, "write", watch)
    ident = jobs.submit({"steps": []}, launch=False)
    assert [row["id"] for row in jobs.list_jobs()] == [ident]
