"""Typed streams, loader identities and the read-only viewer boundary."""

import json
from types import SimpleNamespace

import h5py
import numpy as np
import pytest

from robotops import agent_setup, loaders, util, viewer
from robotops.workspace import execute, transact


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(util, "STATE", tmp_path / "state")
    monkeypatch.setenv("ROBOTOPS_HOME", str(util.STATE))
    for key in ("WORKSPACE", "BENCH", "REPORTS"):
        monkeypatch.setenv("ROBOTOPS_" + key, str(tmp_path / "empty"))


def publish(path, **kwargs):
    dataset = kwargs.pop("dataset", "test")
    result = execute(
        "register", dict(dataset=dataset, title="Test", path=str(path), **kwargs)
    )
    return dict(release=result["release"], episode=next(iter(result["episodes"])))


def recording(sel):
    return transact(lambda s: s.open(sel["release"], sel["episode"])[0])


def document():
    origin = 1780000000000000000
    timeline = dict(unit="ns", values=[origin, origin + 2])
    return dict(
        version=1,
        timeline=dict(unit="ns", values=[origin, origin + 1, origin + 2]),
        streams=[
            dict(
                name="rgb",
                type="image",
                file="im.npy",
                static=True,
                calibration=dict(
                    K=[[120, 0, 80], [0, 120, 60], [0, 0, 1]],
                    T_world_camera=np.eye(4).tolist(),
                ),
            ),
            dict(
                name="depth",
                type="depth",
                static=True,
                values=[[1, 2, 0], [4, 5, 6]],
                unit="m",
            ),
            dict(name="mask", type="mask", static=True, values=[[0, 1], [1, 2]]),
            dict(
                name="flow",
                type="flow",
                static=True,
                values=[[[1, 0], [0, 1]], [[0, 0], [1, 1]]],
            ),
            dict(
                name="caption",
                type="text",
                values=["start", "끝"],
                timeline=timeline,
                sync="previous",
            ),
            dict(
                name="joints",
                type="skeleton",
                values=[[-0.2, -0.2, 1.2], [0, 0, 1], [0.1, 0.2, 1.1]],
                edges=[[0, 1], [1, 2]],
                static=True,
            ),
            dict(
                name="track",
                type="pose",
                values=[[0, 0, 1, 0, 0, 0, 1], [0.2, 0, 1, 0, 0, 1, 0]],
                sync="slerp",
                timeline=timeline,
            ),
            dict(
                name="motion", type="vector", values=[[0, 0], [1, 1]], timeline=timeline
            ),
            dict(
                name="weight",
                type="scalar",
                values=[4, 6],
                timeline=timeline,
                sync="exact",
            ),
            dict(
                name="matrix",
                type="matrix",
                values=[[[1, 2], [3, 4]], [[5, 6], [7, 8]]],
                timeline=timeline,
                sync="linear",
            ),
            dict(name="feat", type="embedding", values=[[1, 0], [0, 1], [-1, 0]]),
            dict(
                name="window",
                type="bbox2d",
                values=[[25, 20, 120, 99]],
                camera="rgb",
                labels=["target"],
                static=True,
            ),
            dict(
                name="cuboid",
                type="bbox3d",
                values=[[0, 0, 1, 0.3, 0.4, 0.2, 0, 0, 0, 1]],
                static=True,
            ),
            dict(
                name="floor",
                type="mesh",
                values=[[-0.3, -0.3, 0.5], [0.3, -0.3, 0.5], [0, 0.3, 0.5]],
                faces=dict(values=[[0, 1, 2]]),
                static=True,
            ),
            dict(
                name="map",
                type="point_cloud",
                values=[[0, 0, 0.2, 255, 0, 0], [0.3, 0.5, 0.7, 0, 180, 90]],
                static=True,
            ),
            dict(
                name="splat",
                type="gaussians",
                values=[[0, 0, 0.7, 0.15, 0.04, 0.03, 0, 0, 0, 1, 0.9, 0.1, 0.2, 0.8]],
                static=True,
            ),
        ],
    )


def fixture(path):
    path.mkdir()
    np.save(path / "im.npy", np.full((120, 160, 3), 38, np.uint8))
    util.write(path / "streams.json", document())
    return publish(path)


def test_typed_samples(tmp_path):
    sel = fixture(tmp_path / "set")
    e = recording(sel)

    def sample(name, **kw):
        return execute("primitive", dict(**sel, name=name, row=1, **kw))

    assert len(execute("inspect", sel)["streams"]) == 16
    assert e.t.tolist() == [0, 1e-9, 2e-9]
    assert sample("caption")["values"] == ["start"]
    assert sample("matrix", offset=1, limit=2)["values"] == [4.0, 5.0]
    assert sample("track")["values"] == pytest.approx(
        [0.1, 0, 1, 0, 0, 2**-0.5, 2**-0.5]
    )
    assert sample("motion")["values"] == [0, 0]
    assert sample("feat", reference=2)["cosine"] == 0
    assert sample("weight")["values"] is None
    assert sample("floor", part="faces")["values"] == [0, 1, 2]
    assert sample("window")["values"] == [25, 20, 120, 99]
    for name in ("mask", "depth", "flow"):
        rgb = np.asarray(e.frame(1, name))
        assert rgb.shape[-1] == 3 and rgb.max() > rgb.min()
    p = viewer.payload(e)
    assert p["calibration"]["items"][0]["name"] == "rgb"
    assert next(s for s in p["streams"] if s["name"] == "floor")["faces"] == [[0, 1, 2]]
    json.dumps(p, allow_nan=False)
    execute("layout", dict(**sel, name="Typed", tree="streams", previous=0))


def test_adapter_pin_and_chain(tmp_path):
    source = tmp_path / "raw.h5"
    with h5py.File(source, "w") as f:
        f["data"] = [[1, 2], [3, 4]]
    config = tmp_path / "adapter.yaml"
    config.write_text(
        "version: 1\ntimeline: {values: [1,2]}\nstreams:\n- {type: vector, key: data, name: state}\n"
    )
    key = "arm@1.2.3"
    first = loaders.install(key, config)
    assert loaders.install(key, config) == first
    sel = publish(source, loader=key)
    assert execute("sample", {**sel, "count": 2})["channels"] == {
        "state": [[1, 2], [3, 4]]
    }
    config.write_text(config.read_text().replace("state", "action"))
    with pytest.raises(ValueError, match="registered"):
        loaders.install(key, config)
    second = "arm@1.2.4"
    loaders.install(second, config)
    execute("refresh", dict(dataset="test", previous=1, loader=second))
    assert execute("verify", dict(release="test@r1"))["status"] == "match"
    execute("derive", dict(dataset="combined", title="Combined", parents=["test@r1"]))
    (loaders.folder(key) / "adapter.yaml").write_text("changed")
    for release in ("test@r1", "combined@r1"):
        assert execute("verify", dict(release=release))["status"] != "match"
    assert execute("verify", dict(release="test@r2"))["status"] == "match"
    with pytest.raises(ValueError):
        recording(sel)
    with pytest.raises(ValueError):
        execute("refresh", dict(dataset="test", previous=2, loader=second), web=True)


def test_no_python_during_queries(tmp_path, monkeypatch):
    source = tmp_path / "capture"
    source.write_text("41")
    script = tmp_path / "load.py"
    script.write_text(
        "import sys,json,pathlib\nx=int(pathlib.Path(sys.argv[1]).read_text())\nprint(json.dumps(dict(version=1,streams=[dict(name='a',type='scalar',values=x,static=True)])))"
    )
    key = "custom@1.0.0"
    loaders.install(key, script)
    with pytest.raises(ValueError, match="allow-python"):
        loaders.prepare(key, source, False)
    with pytest.raises(ValueError, match="prepare"):
        publish(source, loader=key)
    loaders.prepare(key, source, True)
    monkeypatch.setattr(
        loaders.subprocess, "run", lambda *a, **kw: pytest.fail("unexpected execution")
    )
    sel = publish(source, loader=key)
    assert execute("primitive", dict(**sel, name="a"), web=True)["values"] == [41]
    source.write_text("42")
    assert execute("verify", dict(release="test@r1"))["status"] == "mismatch"
    with pytest.raises(ValueError, match="prepare"):
        execute("refresh", dict(dataset="test", previous=1))


@pytest.mark.parametrize(
    "stream",
    [
        dict(type="image", file="../secret.npy"),
        dict(type="mesh", values=[[0, 0, 0]], faces=dict(values=[[0, 1, 0]])),
        dict(type="skeleton", values=[[0, 0, 0]], edges=[[0, 2]]),
        dict(type="point_cloud", values=[[[1, 2, 3]]], static=False),
        dict(type="pose", values=[1] * 3 + [0] * 4),
        dict(type="bbox2d", values=[[1, 2, 1, 4]], camera="cam"),
        dict(type="bbox3d", values=[[1, 2, 3, 0, 1, 2, 0, 0, 0, 1]]),
        dict(type="mask", values=[[-1]]),
        dict(
            type="embedding",
            values=[[1], [2]],
            static=False,
            timeline=dict(values=[1, 1]),
        ),
    ],
)
def test_reject_invalid(tmp_path, stream):
    p = tmp_path / "data"
    util.write(
        p / "streams.json",
        dict(version=1, streams=[{"name": "x", "static": True, **stream}]),
    )
    with pytest.raises(ValueError):
        publish(p)
    assert not execute("list", {})["release"]


def test_agent_init(tmp_path):
    a = SimpleNamespace(root=tmp_path, client="all", action="init", dry_run=True)
    notes = tmp_path / "CLAUDE.md"
    notes.write_text("Keep me")
    agent_setup.execute(a)
    assert notes.read_text() == "Keep me"
    a.dry_run = False
    assert len(agent_setup.execute(a)["files"]) == 4
    assert notes.read_text().startswith("Keep me")
    assert set(agent_setup.execute(a)["files"].values()) == {"current"}
    notes.unlink()
    notes.symlink_to(tmp_path / "AGENTS.md")
    with pytest.raises(ValueError):
        agent_setup.execute(a)


def test_video_mapped_to_independent_clock(tmp_path):
    import av

    from robotops.playback import Playback

    path = tmp_path / "video"
    path.mkdir()
    with av.open(str(path / "cam.mp4"), "w") as out:
        track = out.add_stream("mpeg4", rate=5)
        track.cctx.width = track.cctx.height = 32
        track.cctx.pix_fmt = "yuv420p"
        for value in (30, 170):
            frame = av.VideoFrame.from_ndarray(
                np.full((32, 32, 3), value, "uint8"), format="rgb24"
            )
            for packet in track.encode(frame):
                out.mux(packet)
        for packet in track.encode():
            out.mux(packet)
    util.write(
        path / "streams.json",
        dict(
            version=1,
            timeline=dict(values=[0, 0.1, 0.2]),
            streams=[
                dict(
                    name="rgb",
                    type="video",
                    file="cam.mp4",
                    timeline=dict(values=[0, 0.2]),
                    sync="previous",
                )
            ],
        ),
    )
    sel = publish(path)
    e = recording(sel)
    assert e.streams["rgb"].lookup.tolist() == [0, 0, 1]
    player = Playback()
    try:
        assert np.asarray(player.frame(e, 1, "rgb")).mean() < 40
        assert np.asarray(player.frame(e, 2, "rgb")).mean() > 150
        assert execute("primitive", dict(**sel, name="rgb", row=2))["values"][0] > 150
        clip = execute(
            "derive",
            dict(
                dataset="trim",
                title="Trim",
                parents=[sel["release"]],
                window=dict(start_s=0.2, end_s=1),
            ),
        )
        clipped = recording(dict(sel, release=clip["release"]))
        assert (
            len(clipped) == 1
            and np.asarray(player.frame(clipped, 0, "rgb")).mean() > 150
        )
        assert execute("materialize", dict(release=clip["release"]))["bytes"] > 0
    finally:
        player.close()


def test_binary_gaussians(tmp_path):
    names = "x y z scale_0 scale_1 scale_2 rot_0 rot_1 rot_2 rot_3 f_dc_0 f_dc_1 f_dc_2 opacity".split()
    header = (
        "ply\nformat binary_little_endian 1.0\nelement vertex 1\n"
        + "".join("property float " + x + "\n" for x in names)
        + "end_header\n"
    )
    path = tmp_path / "a.ply"
    path.write_bytes(
        header.encode()
        + np.array([1, 2, 3, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0], "<f4").tobytes()
    )
    s = publish(path)
    assert execute("primitive", dict(**s, name="gaussians"))["values"] == [
        1,
        2,
        3,
        1,
        1,
        1,
        0,
        0,
        0,
        1,
        0.5,
        0.5,
        0.5,
        0.5,
    ]
    path = tmp_path / "a.splat"
    path.write_bytes(
        np.array([0, 1, 2, 1, 1, 1], "<f4").tobytes()
        + bytes([255, 0, 0, 255, 255, 128, 128, 128])
    )
    assert execute(
        "primitive", dict(**publish(path, dataset="other"), name="gaussians")
    )["values"][-8:] == [0, 0, 0, 1, 1, 0, 0, 1]


def test_files_and_paths(tmp_path):
    p = tmp_path / "triangle.obj"
    p.write_text("v 0 0 0\nv 0 0 1\nv 0 1 0\nf 1 2 3\n")
    assert execute("inspect", publish(p))["streams"][0]["triangles"] == 1
    root = tmp_path / "hdf"
    root.mkdir()
    with h5py.File(root / "d.h5", "w") as f:
        f["x"] = h5py.ExternalLink("../elsewhere.h5", "x")
    util.write(
        root / "streams.json",
        dict(version=1, streams=[dict(name="x", type="scalar", file="d.h5", key="x")]),
    )
    with pytest.raises(ValueError, match="internal"):
        publish(root, dataset="external")


def test_primitives_browser(tmp_path):
    import subprocess
    import sys

    pw = pytest.importorskip("playwright.sync_api")
    fixture(tmp_path / "primitives")
    proc = subprocess.Popen(
        [sys.executable, "-m", "robotops.cli", "view", "--workspace", "--no-open"],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        url = proc.stdout.readline().strip()
        with pw.sync_playwright() as api:
            browser = api.chromium.launch(args=["--enable-unsafe-swiftshader"])
            page = browser.new_page(viewport=dict(width=1440, height=900))
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on(
                "console",
                lambda e: errors.append(e.text) if e.type == "error" else None,
            )
            page.set_default_timeout(9000)
            page.goto(url + "#data/test@r1")
            page.wait_for_selector('#photos[data-frame="0"]')
            page.wait_for_selector(".streams canvas")
            assert (
                page.evaluate(
                    'getComputedStyle(photos.find(p=>p.name==="mask").im).imageRendering'
                )
                == "pixelated"
            )
            assert (
                page.evaluate("world.getObjectByName('3DGS').geometry.instanceCount")
                == 1
            )
            assert page.evaluate(
                "gl.info.render.triangles>=3 && gl.info.render.points>=5 && !gl.getContext().getError()"
            )
            assert page.evaluate(
                "photos[0].canvas.getContext('2d').getImageData(25,22,1,1).data[3]>0"
            )
            assert (
                page.evaluate(
                    "Streams.segments(e.streams.find(s=>s.type==='bbox3d'),0).length"
                )
                == 12
            )
            page.uncheck("#overlayOn")
            assert page.evaluate("photos.every(p=>p.canvas.hidden)")
            # Keep the overlay off across navigation and a fresh context.
            page.select_option(".streams select", label="feat · embedding")
            page.evaluate("setFrame(1)")
            page.wait_for_function(
                "document.querySelector('.streams strong')?.textContent.includes('0.000000')"
            )
            page.select_option(".streams select", label="caption · text")
            page.evaluate("setFrame(2)")
            page.wait_for_function(
                "document.querySelector('.streams p')?.textContent==='끝'"
            )
            page.select_option(".streams select", label="mask · mask")
            page.evaluate("""()=>{
              document.querySelector(".streams button").click();
              document.dispatchEvent(new Event("workspace-row"));
            }""")
            page.wait_for_selector(".streams pre")
            page.evaluate('document.dispatchEvent(new Event("workspace-row"))')
            assert "1   2" in page.locator(".streams pre").inner_text()
            # Returning to a 3D recording reuses the same renderer, but not
            # the old scene, data buffers, or layout event handlers.
            page.evaluate("window.priorRenderer = gl")
            for _ in range(2):
                page.click('.ws-side a[href="#datasets"].chosen')
                page.wait_for_selector(".ws-item")
                assert page.evaluate("gl.info.memory.geometries") == 0
                page.click('.ws-item[href="#data/test@r1"]')
                page.wait_for_selector('#board #photos[data-frame="2"]')
                assert page.locator("#noteTrack").count() == 1
                assert page.evaluate(
                    "gl === window.priorRenderer && !gl.getContext().getError()"
                )
                assert (
                    page.evaluate(
                        "world.getObjectByName('3DGS').geometry.instanceCount"
                    )
                    == 1
                )
            # A new browser context has no previous origin storage.
            with page.expect_response("**/workspace/remember-view"):
                page.evaluate("""()=>{yaw=1.15;pitch=-0.6;zoom=2.5;render();
                    document.dispatchEvent(new Event("viewport-change"))}""")
            page.wait_for_timeout(350)
            page.close()
            fresh = browser.new_page()
            fresh.set_default_timeout(7000)
            fresh.goto(url)
            fresh.wait_for_selector('#board #photos[data-frame="2"]')
            assert not fresh.is_checked("#overlayOn")
            assert fresh.evaluate("[yaw,pitch,zoom]") == [1.15, -0.6, 2.5]
            fresh.goto(url + "#data/test@r1?row=0")
            fresh.wait_for_selector('#board #photos[data-frame="0"]')
            assert not errors
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_variable_detections(tmp_path):
    source = tmp_path / "boxes.robotops.json"
    box = [1, 2, 3, 1, 2, 3, 0, 0, 0, 1]
    util.write(
        source,
        dict(
            version=1,
            timeline=dict(values=[0, 1, 2]),
            streams=[dict(name="box", type="bbox3d", values=[[box], [], [box, box]])],
        ),
    )
    sel = publish(source)
    assert execute("primitive", dict(**sel, name="box", row=1))["values"] == []
    assert execute("primitive", dict(**sel, name="box", row=2))["values"] == box * 2
    assert viewer.payload(recording(sel))["streams"][0]["rows"][1] == []
