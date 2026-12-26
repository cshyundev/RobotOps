"""Verify completed audits and observe interrupted scans without double-running them."""

import fcntl
import json
import sys

import numpy as np
import pytest

from robotops import cli, data, night, report
from robotops.util import read, write


@pytest.fixture
def saved(tmp_path, monkeypatch):
    p = tmp_path / "unit.npz"
    np.savez(p, t=np.arange(3), rgb=np.zeros((3, 2, 2, 3), np.uint8))
    monkeypatch.setattr(
        report, "catalog", lambda: {"unit": data.Source("unit", "Local", "unit", p)}
    )
    out = tmp_path / "result"
    report.audit(out, deep=True)
    return out


def forbidden(*args, **kw):
    pytest.fail("watch must not start a new scan")


@pytest.mark.parametrize(
    "damage", ["missing", "mismatch", "wrong_mode", "malformed", "null", "empty"]
)
def test_watch_cannot_report_success_for_bad_folder(saved, monkeypatch, damage):
    monkeypatch.setattr(night.subprocess, "Popen", forbidden)
    monkeypatch.setattr(night.webbrowser, "open", forbidden)
    header = saved / "summary.json"
    if damage == "missing":
        next((saved / "episodes").glob("*.json")).unlink()
    if damage == "mismatch":
        write(header, dict(read(header), rows=999))
    if damage == "wrong_mode":
        write(header, dict(read(header), deep=False))
    if damage == "malformed":
        write(header, [])
    if damage == "null":
        write(header, None)
    if damage == "empty":
        saved = saved / "no-folder"
    with pytest.raises(ValueError):
        night.watch(saved, True)


def test_watch_waits_for_worker_lock_even_with_old_summary(saved, monkeypatch):
    monkeypatch.setattr(night.subprocess, "Popen", forbidden)
    with (saved / ".audit.lock").open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        waited = []

        def update(_):
            assert not waited
            waited.append(True)
            fcntl.flock(f, fcntl.LOCK_UN)

        monkeypatch.setattr(night.time, "sleep", update)
        assert night.watch(saved) == 0
        assert waited


def test_watch_resumes_selection_once(saved, monkeypatch):
    header = saved / "summary.json"
    original = read(header)
    write(header, dict(original, completed=0, rows=0, checks={}))
    calls = []

    def launch(cmd, **kw):
        assert not calls
        from types import SimpleNamespace

        calls.append(cmd)
        assert len(kw["pass_fds"]) == 1
        write(header, original)
        return SimpleNamespace(poll=lambda: 0)

    monkeypatch.setattr(night.subprocess, "Popen", launch)
    monkeypatch.setattr(night.time, "sleep", lambda _: None)
    assert night.watch(saved) == 0
    assert len(calls) == 1 and calls[0][-3:] == [str(saved), "--deep", "--resume"]


def test_verify_saved_audit_without_original_files(saved, monkeypatch, capsys):
    (saved.parent / "unit.npz").unlink()
    capsys.readouterr()
    monkeypatch.setattr(sys, "argv", ["robotctl", "verify", "--audit", str(saved)])
    cli.main()
    result = json.loads(capsys.readouterr().out)
    assert result["consistent"] and not result["without_digest"]
    assert result["episodes"] == 1 and result["rows"] == 3
    with (saved / ".audit.lock").open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        with pytest.raises(SystemExit) as err:
            cli.main()
        assert err.value.code == 2 and "running" in capsys.readouterr().err
    for flag in [["--inputs"], ["--folder", str(saved)], ["id"]]:
        monkeypatch.setattr(
            sys, "argv", ["robotctl", "verify", "--audit", str(saved), *flag]
        )
        with pytest.raises(SystemExit) as err:
            cli.main()
        assert err.value.code == 2


def test_watch_no_open(saved, monkeypatch):
    monkeypatch.setattr(night.webbrowser, "open", forbidden)
    monkeypatch.setattr(sys, "argv", ["robotctl", "watch", str(saved), "--no-open"])
    with pytest.raises(SystemExit) as err:
        cli.main()
    assert err.value.code == 0


def test_watch_skips_launch_when_another_observer_is_starting(saved, monkeypatch):
    header = saved / "summary.json"
    original = read(header)
    header.unlink()
    slept = []
    monkeypatch.setattr(night.subprocess, "Popen", forbidden)
    with (saved / ".watch.lock").open("a") as lease:
        fcntl.flock(lease, fcntl.LOCK_EX)

        def complete(_):
            assert not slept
            slept.append(True)
            write(header, original)
            fcntl.flock(lease, fcntl.LOCK_UN)

        monkeypatch.setattr(night.time, "sleep", complete)
        assert night.watch(saved) == 0
    assert slept


def test_watch_rechecks_summary_before_launch(saved, monkeypatch):
    header = saved / "summary.json"
    original = read(header)
    header.unlink()

    def finish(out):
        if not header.exists():
            write(header, original)
        return None

    monkeypatch.setattr(night, "running", finish)
    monkeypatch.setattr(night.subprocess, "Popen", forbidden)
    monkeypatch.setattr(night.time, "sleep", lambda _: None)
    assert night.watch(saved) == 0


def test_watch_reports_child_exit_once(saved, monkeypatch):
    from types import SimpleNamespace

    (saved / "summary.json").unlink()
    launches = []

    def launch(cmd, **kw):
        launches.append(cmd)
        assert len(launches) == 1
        return SimpleNamespace(poll=lambda: 2)

    monkeypatch.setattr(night.subprocess, "Popen", launch)
    monkeypatch.setattr(night.time, "sleep", lambda _: None)
    with pytest.raises(RuntimeError, match="audit.log"):
        night.watch(saved)
    assert launches
