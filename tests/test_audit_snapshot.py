"""Single read-only progress snapshots for shell callers and interrupted scans."""

import fcntl
import json
import sys

import numpy as np
import pytest

from robotops import cli, data, night, report
from robotops.util import read, write


@pytest.fixture
def snapshot(tmp_path, monkeypatch, capsys):
    src = tmp_path / "sample.npz"
    out = tmp_path / "report"

    def save(deep, fail=False):
        t = np.array([1, 1 if fail else 2, 3])
        np.savez(src, timestamp=t)
        monkeypatch.setattr(
            report, "catalog", lambda: {"x": data.Source("x", "Local", "x", src)}
        )
        report.audit(out, deep=deep)
        src.unlink()

    def forbidden(*args, **kwargs):
        pytest.fail("No launch, process scan or original data allowed")

    def call(code):
        for module, name in (
            (night.subprocess, "Popen"),
            (night.webbrowser, "open"),
            (night, "running"),
            (cli, "catalog"),
            (report, "load"),
        ):
            monkeypatch.setattr(module, name, forbidden)

        def files():
            return {
                p: (p.read_bytes(), p.stat().st_mtime_ns)
                for p in tmp_path.rglob("*")
                if p.is_file()
            }

        before = files()
        capsys.readouterr()
        monkeypatch.setattr(sys, "argv", ["robotctl", "watch", str(out), "--once"])
        with pytest.raises(SystemExit) as exc:
            cli.main()
        stdout, stderr = capsys.readouterr()
        assert exc.value.code == code, stderr
        assert files() == before
        return json.loads(stdout) if stdout else None

    return out, save, call


@pytest.mark.parametrize("deep", [False, True])
@pytest.mark.parametrize("fail", [False, True])
def test_verified_result_without_sources(snapshot, deep, fail):
    folder, save, call = snapshot
    save(deep, fail)
    result = call(2 if fail else 0)
    assert result["state"] == "complete" and result["deep"] == deep
    assert result["completed"] == result["total"] == 1
    assert result["verified"] and result["html_verified"]
    assert bool(result["checks"].get("FAIL")) == fail
    assert result["rows"] == 3
    (folder / "index.html").unlink()
    assert call(2) is None


def test_busy_or_stopped_does_not_restart(snapshot):
    folder, save, call = snapshot
    save(True)
    header = folder / "summary.json"
    with (folder / ".audit.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        result = call(3)
        assert result["state"] == "running"
        assert not result["verified"] and result["completed"] == 1
    write(header, dict(read(header), completed=0, rows=0, checks={}))
    result = call(3)
    assert result["state"] == "incomplete" and result["completed"] == 0
    header.unlink()
    assert call(3) == result
    (folder / "selection.json").unlink()
    assert call(2) is None
    with (folder / ".audit.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = call(3)
        assert state["state"] == "running"
        assert state["total"] is None and state["deep"] is None


@pytest.mark.parametrize(
    "field,value",
    [
        ("deep", 1),
        ("total", 2),
        ("completed", False),
        ("completed", 2),
        ("checks", {"WARN": 1.5}),
        ("checks", {"SKIP": True}),
        ("checks", {"OTHER": 1}),
        ("checks", {"FAIL": -1}),
        ("rows", "0"),
        ("rows", -1),
        ("selection_sha256", "bad"),
    ],
)
def test_malformed_checkpoint_rejected(snapshot, field, value):
    folder, save, call = snapshot
    save(False)
    header = folder / "summary.json"
    current = dict(read(header), completed=0, rows=0, checks={})
    current[field] = value
    write(header, current)
    assert call(2) is None


def test_no_folder_no_side_effects(snapshot):
    folder, _, call = snapshot
    assert call(2) is None
    assert not folder.exists()


@pytest.mark.parametrize("mode", ["watch", "basic", "deep"])
def test_keyboard_interrupt_explains_how_to_continue(
    tmp_path, monkeypatch, capsys, mode
):
    import shlex

    def stop(*args, **kwargs):
        raise KeyboardInterrupt

    folder = tmp_path / "demo run's 1"
    folder.mkdir()
    (folder / "selection.json").write_text("{}")
    command = "watch" if mode == "watch" else "audit"
    flags = ["--deep"] if mode == "deep" else []
    args = ["robotctl", command, str(folder), *flags]
    monkeypatch.setattr(sys, "argv", args)
    monkeypatch.setattr(report, "audit", stop)
    monkeypatch.setattr(night, "watch", stop)
    with pytest.raises(SystemExit) as err:
        cli.main()
    assert err.value.code == 130
    out = capsys.readouterr()
    assert "Traceback" not in out.err and not out.out
    if mode == "watch":
        assert "--once" in out.err and "separate" in out.err
    else:
        assert shlex.join([*args, "--resume"]) in out.err


@pytest.mark.parametrize("fail", [False, True])
def test_audit_stdout_summary_only(tmp_path, monkeypatch, capsys, fail):
    src = tmp_path / "one.npz"
    np.savez(src, timestamp=[0.0, 0.0 if fail else 1.0, 2.0])
    monkeypatch.setattr(
        report,
        "catalog",
        lambda: {"trial": data.Source("trial", "Local", "trial", src)},
    )
    folder = tmp_path / "folder"
    args = ["robotctl", "audit", str(folder), "--json"]
    for flags in ([], ["--resume"]):
        monkeypatch.setattr(sys, "argv", args + flags)
        if fail:
            with pytest.raises(SystemExit) as err:
                cli.main()
            assert err.value.code == 2
        else:
            cli.main()
        out = capsys.readouterr()
        assert json.loads(out.out) == read(folder / "summary.json")
        assert "1/1 trial" in out.err
    monkeypatch.setattr(sys, "argv", args)
    with pytest.raises(SystemExit) as err:
        cli.main()
    assert err.value.code == 2 and capsys.readouterr().out == ""
