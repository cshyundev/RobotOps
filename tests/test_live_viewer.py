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
            broker.browser("poll", msg)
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


def test_live_controls(tmp_path, monkeypatch):
    import asyncio
    import base64
    import io
    import json
    import os
    import subprocess
    import sys

    import numpy as np
    from PIL import Image

    from robotops.workspace import execute as ws

    sync = pytest.importorskip("playwright.sync_api")
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    monkeypatch.setattr(util, "STATE", tmp_path / "state")
    monkeypatch.setenv("ROBOTOPS_HOME", str(util.STATE))
    for k in ("WORKSPACE", "BENCH", "REPORTS", "ARTIFACTS"):
        monkeypatch.setenv("ROBOTOPS_" + k, str(tmp_path / k))
    path = tmp_path / "recording.npz"
    np.savez(
        path,
        t=np.arange(12) / 8,
        grip=np.arange(24.0).reshape(12, 2),
        reward=np.arange(12.0),
        rgb=np.full((12, 64, 64, 3), 70, dtype=np.uint8),
        wrist=np.full((12, 64, 64, 3), 170, dtype=np.uint8),
    )
    original = util.sha(path)
    util.write(util.STATE / "sources.json", {"sample": str(path)})
    item = ws("register", dict(dataset="sample", title="Test", path=str(path)))
    sel = dict(release="sample@r1", episode=next(iter(item["episodes"])))
    command = [sys.executable, "-m", "robotops.cli"]
    proc = subprocess.Popen(
        [*command, "view", "--no-open", "--port", "0"],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        url = proc.stdout.readline().strip()
        with sync.sync_playwright() as pw:
            br = pw.chromium.launch(args=["--enable-unsafe-swiftshader"])
            page = br.new_page()
            errors = []
            page.on("pageerror", lambda ex: errors.append(str(ex)))
            page.set_default_timeout(6000)
            page.goto(url + "workspace#data/sample@r1/" + sel["episode"])

            def ready(target):
                for _ in range(200):
                    if target.evaluate("!!Live.binding()"):
                        return
                    target.wait_for_timeout(25)
                pytest.fail("No viewer registered: " + str(errors))

            ready(page)
            initial = live.execute("inspect")
            viewer = initial["viewer"]
            assert initial["frames"] == 12 and initial["source"].startswith("ws:")
            assert initial["signals"]["grip"] == 2
            tab = br.new_page()
            tab.goto(url + "#sample?frame=0")
            ready(tab)
            for panel in ("signal", "image"):
                tab.click(f"[data-panel={panel}] .view-actions")
                tab.get_by_role("button", name="Duplicate", exact=True).click()
            tab.reload()
            ready(tab)
            tab.wait_for_selector("#image2 .camera-pixels[data-frame]")
            assert tab.locator("[data-panel=signal2] canvas").count() == 1
            other = tab.evaluate("Live.binding().viewer")
            assert len(live.execute("list")["items"]) == 2 and other != viewer
            with pytest.raises(ValueError, match="Choose one"):
                live.execute("inspect")
            with pytest.raises(ValueError, match="expected_revision"):
                live.execute("seek", viewer, request=dict(frame=1))
            page.bring_to_front()
            page.click("#next")
            with pytest.raises(ValueError, match="conflict"):
                live.execute("seek", viewer, initial["revision"], dict(frame=3))
            info = live.execute("inspect", viewer)

            def send(action, **request):
                nonlocal info
                info = live.execute(action, viewer, info["revision"], request)
                return info

            with pytest.raises(ValueError, match="outside"):
                send("seek", frame=12)
            with pytest.raises(ValueError, match="axis"):
                send(
                    "patch",
                    tree="checks",
                    charts=dict(signal=dict(series=[dict(signal="grip", axis=2)])),
                )
            assert live.execute("inspect", viewer)["display"] == initial["display"]
            trace = dict(panel="signal", kind="trace", name="grip", axis=1, width=4)
            with pytest.raises(ValueError):
                send("patch", styles=[dict(trace, axis=3)])
            send("patch", styles=[trace])
            assert live.execute("inspect", viewer)["display"]["styles"] == [trace]
            assert live.execute("inspect", other)["display"]["styles"] == []
            send("undo")
            assert live.execute("inspect", viewer)["display"] == initial["display"]
            split = dict(direction="x", ratio=0.5)
            send(
                "patch",
                tree=dict(split, first="image8", second="signal15"),
                images=dict(image8="wrist"),
                charts=dict(signal15=dict(series=[dict(signal="grip", axis=1)])),
                ranges=dict(signal15=dict(first=2, last=9)),
            )
            page.wait_for_selector("#image8 .camera-pixels[data-frame]")
            assert page.evaluate(
                "document.querySelector('#image8 .camera-pixels').getContext('2d').getImageData(0,0,1,1).data[0]"
            ) == pytest.approx(170, abs=3)
            assert page.evaluate("Signals.ranges().signal15.first") == 2
            assert send("capture", panel="image8", width=320)["included"] == ["image8"]
            with pytest.raises(ValueError, match="Unknown image camera"):
                send("patch", images=dict(image8="missing"))
            send("undo")
            assert live.execute("inspect", viewer)["display"] == initial["display"]
            assert send("seek", time=0.5625)["frame"] == 4
            assert live.execute("inspect", other)["frame"] == 0
            send(
                "patch",
                camera="wrist",
                tree=dict(direction="x", ratio=0.49, first="image", second="signal"),
                charts=dict(
                    signal=dict(
                        series=[dict(signal="grip", axis=1), dict(signal="reward")]
                    )
                ),
                ranges=dict(signal=dict(first=2, last=9)),
            )
            assert page.evaluate("Signals.ranges().signal.last") == 9
            assert page.locator("#board .ws-pane").count() == 2
            assert page.locator("#saved").inner_text() == "Preview"
            assert page.locator("#camera").input_value() == "wrist"
            assert (
                live.execute("inspect", viewer)["display"]["charts"]["signal"][
                    "series"
                ][0]["axis"]
                == 1
            )

            async def mcp():
                async with stdio_client(
                    StdioServerParameters(
                        command=sys.executable,
                        args=[*command[1:], "mcp"],
                        env={
                            k: v
                            for k, v in os.environ.items()
                            if k.startswith("ROBOTOPS_")
                        },
                    )
                ) as (r, w):
                    async with ClientSession(r, w) as client:
                        await client.initialize()
                        out = await client.call_tool(
                            "viewer_control",
                            dict(
                                action="capture",
                                viewer=viewer,
                                expected_revision=info["revision"],
                                request=dict(panel="image", width=400),
                            ),
                        )
                        assert not out.isError, str(out)[:160]
                        meta, pixels = out.content
                        assert json.loads(meta.text)["frame"] == 4
                        image = Image.open(io.BytesIO(base64.b64decode(pixels.data)))
                        assert image.width == 400 and pixels.mimeType == "image/jpeg"
                        assert (
                            abs(image.getpixel((200, image.height // 2))[0] - 170) < 5
                        )

            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                pool.submit(asyncio.run, mcp()).result(timeout=20)
            out = tmp_path / "capture.jpg"
            out.write_bytes(b"original")
            failed = subprocess.run(
                [
                    *command,
                    "viewer",
                    "capture",
                    "--out",
                    str(out),
                    "--viewer",
                    viewer,
                    "--expected-revision",
                    str(info["revision"]),
                ],
                capture_output=True,
            )
            assert failed.returncode == 2 and b"File exists" in failed.stderr
            assert out.read_bytes() == b"original"
            send("play", start=3, end=5, loop=True, speed=1)
            page.wait_for_selector('#photos[data-frame="5"]')
            page.wait_for_selector('#photos[data-frame="3"]')
            assert 3 <= send("pause")["frame"] <= 5
            assert not send("playback", clear_range=True, loop=False).get("range")
            assert not ws("inspect", sel)["layouts"]
            send(
                "apply",
                sources=[dict(alias="trial", source=dict(kind="episode", **sel))],
                tree="signal",
            )
            assert info["source"].startswith("vs:") and not ws("view-list", {})["total"]
            assert send("undo")["source"] == initial["source"]
            assert page.locator("#camera").input_value() == "wrist"
            while info["undo"]:
                send("undo")
            assert live.execute("inspect", viewer)["display"] == initial["display"]
            assert not ws("inspect", sel)["layouts"]
            # The standalone target is independent and has no workspace draft authority.
            other_info = live.execute("inspect", other)
            assert not other_info["can_apply"]
            live.execute("patch", other, other_info["revision"], dict(tree="signal"))
            assert tab.locator("#board .ws-pane").count() == 1
            tab.click("#liveUndo")
            assert (
                live.execute("inspect", other)["display"]["tree"]
                == other_info["display"]["tree"]
            )
            page.goto(url + "workspace#projects")
            page.wait_for_selector(".ws-body")
            for _ in range(100):
                if len(live.discover()["items"]) == 1:
                    break
                page.wait_for_timeout(15)
            with pytest.raises(ValueError, match="expired"):
                live.execute("inspect", viewer)
            assert not errors
            br.close()
    finally:
        proc.terminate()
        proc.wait(timeout=6)
    assert util.sha(path) == original
