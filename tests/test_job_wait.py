"""Waiting observes one job and never owns or cancels it."""

import json
import sys
from types import SimpleNamespace

import pytest

from robotops import cli, jobs
from robotops.util import write


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "ROOT", tmp_path)

    def forbidden(*args, **kwargs):
        pytest.fail("Wait is read-only")

    for name in ("cancel", "worker", "wake", "_transition", "list_jobs"):
        monkeypatch.setattr(jobs, name, forbidden)
    key = "4a" * 8
    path = jobs.job(key) / "state.json"
    row = dict(id=key, title="test", created="now", status="queued", step=0, total=2)

    def store(**kw):
        row.update(kw)
        write(path, row)
        return row.copy()

    store()
    return SimpleNamespace(key=key, file=path, store=store)


@pytest.mark.parametrize("seconds", [False, -1, float("inf"), float("nan"), "1"])
def test_bad_timeout(state, seconds):
    with pytest.raises(ValueError, match="timeout"):
        jobs.wait(state.key, seconds)


def test_wait_deadline(state, monkeypatch):
    sleeps = []

    def advance(delay):
        sleeps.append(delay)
        assert len(sleeps) < 4

    monkeypatch.setattr(
        jobs, "time", SimpleNamespace(monotonic=lambda: sum(sleeps), sleep=advance)
    )
    assert jobs.wait(state.key, 0.6)["status"] == "queued"
    assert sleeps == pytest.approx([0.25, 0.25, 0.1])


def test_wait_tracks_state_without_duplicate_progress(state, monkeypatch):
    events = []
    updates = iter(
        [
            dict(status="running"),
            dict(heartbeat="new"),
            dict(step=1),
            dict(step=2, status="completed"),
        ]
    )
    monkeypatch.setattr(
        jobs,
        "time",
        SimpleNamespace(
            monotonic=lambda: 0, sleep=lambda _: state.store(**next(updates))
        ),
    )
    result = jobs.wait(state.key, 3, progress=lambda *args: events.append(args))
    assert result["step"] == 2 and result["status"] == "completed"
    assert events == [
        ("queued", 0, 2),
        ("running", 0, 2),
        ("running", 1, 2),
        ("completed", 2, 2),
    ]


@pytest.mark.parametrize(
    "status,code",
    [
        ("queued", 3),
        ("running", 3),
        ("cancelled", 2),
        ("failed", 2),
        ("interrupted", 2),
        ("completed", 0),
    ],
)
def test_wait_cli(state, monkeypatch, capsys, status, code):
    row = state.store(status=status, step=2 if status == "completed" else 0)
    stamp = state.file.stat().st_mtime_ns
    monkeypatch.setattr(
        sys, "argv", ["robotctl", "wait", state.key, "--timeout", "0", "--progress"]
    )
    if code:
        with pytest.raises(SystemExit) as exc:
            cli.main()
        assert exc.value.code == code
    else:
        cli.main()
    out = capsys.readouterr()
    assert row == json.loads(out.out) and status in out.err
    assert ("timeout" in out.err.lower()) == (code == 3)
    assert state.file.stat().st_mtime_ns == stamp


@pytest.mark.parametrize("step,total", [(1, 2), (0, 0)])
def test_cannot_succeed_with_incomplete_steps(state, step, total):
    state.store(status="completed", step=step, total=total)
    with pytest.raises(ValueError, match="Invalid job"):
        jobs.wait(state.key, 0)


def test_interrupt_only_stops_waiting(state, monkeypatch, capsys):
    before = state.file.read_bytes()

    def interrupt(_):
        raise KeyboardInterrupt

    monkeypatch.setattr(
        jobs, "time", SimpleNamespace(monotonic=lambda: 0, sleep=interrupt)
    )
    monkeypatch.setattr(sys, "argv", ["robotctl", "wait", state.key])
    with pytest.raises(SystemExit) as ex:
        cli.main()
    out = capsys.readouterr()
    assert ex.value.code == 130 and not out.out and "status " + state.key in out.err
    assert state.file.read_bytes() == before
