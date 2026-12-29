"""No browser or SSH client can enqueue a command on the viewer socket."""

import concurrent.futures
import secrets
import time

import pytest

from robotops import live_viewer as live
from robotops import util
from robotops.live_protocol import Command


def test_bindings(tmp_path, monkeypatch):
    monkeypatch.setattr(util, "STATE", tmp_path)
    broker = live.Broker()
    msg = dict(
        tab=secrets.token_hex(16),
        state=dict(source="trial", machine="local", focused=True, revision=1),
    )
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        try:
            poll = pool.submit(broker.browser, "poll", msg)
            for _ in range(100):
                if live.discover()["items"]:
                    break
                time.sleep(0.01)
            (item,) = live.discover()["items"]
            assert "trial" == item["source"]
            viewer = item["viewer"]
            assert (live.directory().stat().st_mode & 0o777) == 0o700
            call = pool.submit(live.execute, "seek", viewer, 1, dict(frame=2))
            packet = poll.result(timeout=4)
            assert packet["request"] == dict(frame=2)
            with pytest.raises(ValueError, match="busy"):
                live.execute("inspect", viewer)
            with pytest.raises(ValueError, match="Expired"):
                broker.browser("ack", dict(**msg, id=secrets.token_hex(16)))
            broker.browser("ack", dict(**msg, id=packet["id"], result=dict(revision=2)))
            assert call.result() == dict(viewer=viewer, revision=2)
            with pytest.raises(ValueError, match="Expired"):
                broker.browser("ack", dict(**msg, id=packet["id"]))
            broker.browser("leave", dict(tab=msg["tab"]))
            with pytest.raises(ValueError, match="expired"):
                live.execute("inspect", viewer)
        finally:
            broker.close()
    assert live.discover() == dict(items=[])


@pytest.mark.parametrize(
    "action,body",
    [
        ("seek", dict(frame=True)),
        ("seek", dict(frame=1, time=2)),
        ("seek", dict(time=float("nan"))),
        ("play", dict(speed=3)),
        ("playback", dict(start=5, end=2)),
        ("patch", dict(script="foo")),
        ("patch", dict(layers=dict(hand=dict(color="red")))),
        (
            "apply",
            dict(sources=[dict(alias="bad", source=dict(kind="path", path="x"))]),
        ),
        ("capture", dict(out="x")),
        ("capture", dict(width=10000)),
        ("undo", dict(viewer="other")),
    ],
)
def test_typed_only(action, body):
    with pytest.raises(ValueError):
        Command(
            action=action,
            viewer="a" * 16 + "." + "b" * 32,
            expected_revision=3,
            request=body,
        ).payload()
    with pytest.raises(ValueError):
        Command(action=action).payload()
