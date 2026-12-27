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
    assert len(calls) == 1 and calls[0][-5:] == [
        str(saved),
        "--deep",
        "--resume",
        "--selection-sha256",
        read(saved / "selection.json")["result_sha256"],
    ]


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


@pytest.mark.parametrize("fault", ["missing", "wrong", "directory", "token", "symlink"])
def test_bad_html_does_not_pass_or_launch(saved, monkeypatch, fault, capsys):
    from robotops.audit_view import export

    page = saved / "index.html"
    original = page.read_bytes()
    header = saved / "summary.json"
    if fault == "missing":
        page.unlink()
    elif fault == "wrong":
        page.write_bytes(original.replace(b"unit", b"edit"))
    elif fault == "directory":
        page.unlink()
        page.mkdir()
    elif fault == "symlink":
        copy = saved.parent / "copy"
        page.rename(copy)
        page.symlink_to(copy)
    else:
        write(header, dict(read(header), html_sha256=None))
    monkeypatch.setattr(night.webbrowser, "open", forbidden)
    monkeypatch.setattr(night.subprocess, "Popen", forbidden)
    with pytest.raises(ValueError, match="html"):
        night.watch(saved, launch=True)
    monkeypatch.setattr(sys, "argv", ["robotctl", "verify", "--audit", str(saved)])
    with pytest.raises(SystemExit) as err:
        cli.main()
    assert err.value.code == 2 and "html" in capsys.readouterr().err
    (saved.parent / "unit.npz").unlink()
    recovered = saved.parent / "restored.html"
    export(saved, recovered)
    assert recovered.read_bytes() == original


def test_html_digest_and_legacy_without_page(saved, monkeypatch, capsys):
    from robotops.util import sha

    page = saved / "index.html"
    header = saved / "summary.json"
    data = read(header)
    assert data.pop("html_sha256") == sha(page)
    monkeypatch.setattr(sys, "argv", ["robotctl", "verify", "--audit", str(saved)])
    capsys.readouterr()
    cli.main()
    assert json.loads(capsys.readouterr().out)["html_verified"] is True
    write(header, data)
    page.unlink()
    cli.main()
    assert json.loads(capsys.readouterr().out)["html_verified"] is False
    assert night.watch(saved) == 0


def test_html_change_during_read_fails_verification(saved, monkeypatch):
    from robotops import records

    original = records.sha

    def swap(path):
        digest = original(path)
        path.write_text("stale")
        return digest

    monkeypatch.setattr(records, "sha", swap)
    with pytest.raises(ValueError, match="html"):
        records.load_complete(saved, verify_html=True)


def test_watch_avoids_opening_a_stale_checkpoint(saved, monkeypatch):
    header = saved / "summary.json"
    page = saved / "index.html"
    original, body = read(header), page.read_bytes()
    page.write_text("stale")
    write(header, dict(original, completed=0, rows=0, checks={}))
    opened = []

    def finish(_):
        assert not opened
        page.write_bytes(body)
        write(header, original)

    monkeypatch.setattr(night, "running", lambda _: page.read_bytes() != body)
    monkeypatch.setattr(night.webbrowser, "open", opened.append)
    monkeypatch.setattr(night.time, "sleep", finish)
    monkeypatch.setattr(night.subprocess, "Popen", forbidden)
    assert night.watch(saved, True) == 0
    assert opened == [page.as_uri()]


def test_watch_identifies_missing_source_before_launch(saved, monkeypatch):
    (saved / "summary.json").unlink()
    monkeypatch.setattr(report, "catalog", lambda: {})
    monkeypatch.setattr(night.subprocess, "Popen", forbidden)
    monkeypatch.setattr(night, "running", lambda out: None)
    with pytest.raises(ValueError, match="Unavailable episodes.*unit"):
        night.watch(saved)
    assert not (saved / "audit.log").exists()


def test_watch_rechecks_after_catalog_lookup(saved, monkeypatch):
    header = saved / "summary.json"
    original = read(header)
    header.unlink()
    cat = report.catalog

    def finish():
        write(header, original)
        return cat()

    monkeypatch.setattr(report, "catalog", finish)
    monkeypatch.setattr(night.subprocess, "Popen", forbidden)
    assert night._resume_once(saved, None) is None


@pytest.mark.parametrize("change", ["replace", "delete", "mode", "wrong-token"])
def test_pinned_resume_never_expands_selection(tmp_path, monkeypatch, change):
    folder = tmp_path / "before-summary"
    selection = folder / "selection.json"
    initial = dict(ids=["one", "two"], deep=True)
    write(selection, initial)
    token = report._digest(initial)
    if change == "replace":
        write(selection, dict(initial, ids=["two", "one"]))
    elif change == "delete":
        selection.unlink()
    elif change == "mode":
        write(selection, dict(initial, deep=False))
    else:
        token = "1" * 64
    monkeypatch.setattr(report, "catalog", forbidden)
    monkeypatch.setattr(report, "load", forbidden)
    with pytest.raises(ValueError, match="selection.json"):
        report.audit(folder, resume=True, deep=True, selection_sha256=token)
    assert not (folder / "episodes").exists()


def test_cli_pinned_resume_and_interrupt(saved, monkeypatch, capsys):
    token = read(saved / "selection.json")["result_sha256"]
    call = ["robotctl", "audit", str(saved), "--deep"]
    monkeypatch.setattr(sys, "argv", [*call, "--selection-sha256", token])
    with pytest.raises(SystemExit) as exit:
        cli.main()
    assert exit.value.code == 2 and "requires --resume" in capsys.readouterr().err
    pinned = [*call, "--resume", "--selection-sha256", token]
    monkeypatch.setattr(sys, "argv", pinned)
    monkeypatch.setattr(report, "load", forbidden)
    cli.main()
    assert "1/1 unit" in capsys.readouterr().out
    assert read(saved / "summary.json")["completed"] == 1

    def interrupt(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(report, "audit", interrupt)
    monkeypatch.setattr(sys, "argv", call)
    with pytest.raises(SystemExit) as exit:
        cli.main()
    assert (
        exit.value.code == 130
        and "--selection-sha256 " + token in capsys.readouterr().err
    )


def test_watch_finished_failed_check_is_not_a_crash(saved, monkeypatch, capsys):
    np.savez(saved.parent / "unit.npz", timestamp=[0.0, 0.0, 1.0])
    report.audit(saved, deep=True, resume=True)
    monkeypatch.setattr(night.subprocess, "Popen", forbidden)
    monkeypatch.setattr(night, "running", lambda out: None)
    assert night.watch(saved) == 2
    out = capsys.readouterr().out
    assert "Full decode finished" in out and "FAIL" in out
    assert night.snapshot(saved)["verified"]
