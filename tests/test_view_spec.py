import json
from pathlib import Path

import numpy as np
import pytest

from robotops import util
from robotops.artifacts import execute as artifact
from robotops.workspace import execute as ws
from robotops.workspace_http import Pinned


@pytest.fixture
def sources(tmp_path, monkeypatch):
    monkeypatch.setattr(util, "STATE", tmp_path / "state")
    monkeypatch.setenv("ROBOTOPS_ARTIFACTS", str(tmp_path / "objects"))
    path = tmp_path / "trial.npz"
    np.savez(path, t=np.arange(4.0), reward=np.arange(4.0))
    meta = ws("register", dict(dataset="trial", title="Trial", path=str(path)))
    ws("project", dict(project="test", title="Test"))
    stage = artifact("begin", dict(project="test", name="Slam", retention="temporary"))
    folder = Path(stage["path"])
    (folder / "trajectory.tum").write_text("10 1 2 3 0 0 0 1\n12 2 3 4 0 0 0 1\n")
    (folder / "score.csv").write_text("time_s,score\n0,1\n1.05,2\n2.1,3\n")
    (folder / "info.txt").write_text("Hello")
    artifact("commit", dict(artifact=stage["artifact"]))
    return [
        dict(
            alias="input",
            source=dict(
                kind="episode", release="trial@r1", episode=next(iter(meta["episodes"]))
            ),
        ),
        *[
            dict(
                alias=alias,
                source=dict(kind="artifact", artifact=stage["artifact"], file=name),
                **options,
            )
            for alias, name, options in [
                ("slam", "trajectory.tum", dict(world=True, time="elapsed")),
                ("model", "score.csv", dict(time="timestamp", tolerance_s=0.06)),
                ("notes", "info.txt", {}),
            ]
        ],
    ]


def test_component_style_scope(sources):
    path = dict(panel="scene", kind="path", name="slam/trajectory", width=2)
    spec = dict(
        sources=sources,
        tree=dict(direction="x", ratio=0.5, first="scene", second="scene2"),
        styles=[
            path,
            dict(path, panel="scene2", width=5),
            dict(panel="scene2", kind="world", up="y"),
            dict(panel="signal", kind="trace", name="model/score", color="#102030"),
        ],
    )
    ws("view-save", dict(view="dual", title="Dual", previous=0, spec=spec))
    result = ws("view-get", dict(view="dual"))["spec"]["styles"]
    assert [(s["panel"], s["width"]) for s in result[:2]] == [
        ("scene", 2),
        ("scene2", 5),
    ]
    for invalid in [
        path,
        dict(path, panel="signal"),
        dict(path, name="missing"),
        dict(path, width=11),
        dict(path, grid=True),
        dict(path, color="red"),
        dict(panel="signal", kind="trace", name="model/score", axis=1),
    ]:
        with pytest.raises(ValueError):
            ws("view-check", dict(spec, styles=[path, invalid]))


def test_overlay(sources, tmp_path):
    spec = dict(
        sources=sources,
        charts=dict(signal=dict(series=[dict(signal="model/score")])),
        tree=dict(direction="x", ratio=0.3, first="scene", second="file4"),
    )
    meta = ws("view-check", spec)
    assert meta["matched"]["slam"] == dict(samples=2, gaps=2)
    assert ws("view-list", {})["total"] == 0
    draft = ws("view-preview", spec)
    cache = Pinned()
    ep, rev = cache.episode(draft["id"], None, True)
    assert np.allclose(ep.arrays["model/score"], [1, 2, np.nan, np.nan], equal_nan=True)
    assert np.isnan(ep.paths["slam/trajectory"][1]).all()
    assert ep.paths["slam/trajectory"][2].tolist() == [2, 3, 4]
    assert ep.view_info["panels"] == {"file4": "notes"}
    req = dict(spec=spec, view="comparison", title="Compare", previous=0)
    from robotops.tools import workspace_edit, workspace_query

    assert workspace_query("view-check", spec) == meta
    saved = workspace_edit("view-save", req)
    assert ws("view-list", {})["items"][0]["revision"] == 1
    assert ws("view-get", dict(view="comparison")) == saved
    with pytest.raises(ValueError, match="conflict"):
        ws("view-save", req)
    ws("view-save", dict(req, previous=1))
    assert ws("view-get", dict(view="comparison", revision=1)) == saved
    assert cache.episode("vs:comparison:1", None, True)[1] == rev
    assert not artifact("gc", {})["candidates"]
    assert ws("delete-plan", dict(release="trial@r1"))["views"] == ["comparison"]
    (tmp_path / "trial.npz").write_bytes(b"edited")
    with pytest.raises(Exception, match="changed|변경"):
        cache.episode(draft["id"], rev, False)
    with pytest.raises(ValueError, match="mismatch"):
        ws("view-check", spec)


def test_artifact_only(sources):
    for src in sources[1:]:
        req = ws("view-preview", dict(sources=[src]))
        e, _ = Pinned().episode(req["id"], None, True)
        from robotops.viewer import payload

        assert json.dumps(payload(e), allow_nan=False)
    src = sources[1]["source"]
    folder = artifact("resolve", dict(artifact=src["artifact"]))["paths"]
    Path(folder[src["file"]]).chmod(0o600)
    Path(folder[src["file"]]).write_bytes(b"changed")
    with pytest.raises(ValueError):
        ws("view-check", dict(sources=sources))


def test_invalid(sources):
    for change in [
        dict(world=False),
        dict(time=None),
        dict(offset_s=100),
        dict(alias="input"),
    ]:
        with pytest.raises(ValueError):
            ws("view-check", dict(sources=[sources[0], dict(sources[1], **change)]))
    for patch in [
        dict(camera="absent"),
        dict(tree="file1"),
        dict(tree="notes"),
        dict(charts={"signal": {"series": [dict(signal="missing")]}}),
    ]:
        with pytest.raises(ValueError):
            ws("view-check", dict(sources=sources, **patch))
    for name in ("../../etc", "missing"):
        with pytest.raises(ValueError):
            ws(
                "view-check",
                dict(
                    sources=[
                        dict(sources[1], source=dict(sources[1]["source"], file=name))
                    ]
                ),
            )


def test_result_viewer(sources, tmp_path, monkeypatch):
    import os
    import subprocess
    import sys

    playwright = pytest.importorskip("playwright.sync_api")
    monkeypatch.setenv("ROBOTOPS_HOME", str(util.STATE))
    monkeypatch.setenv("ROBOTOPS_WORKSPACE", str(tmp_path / "empty"))
    doc = tmp_path / "report.html"
    doc.write_text("<b>Registered evidence</b>")
    ws("link", dict(project="test", release="trial@r1"))
    ws(
        "run",
        dict(
            project="test",
            run="sample",
            experiment="Sample",
            summary="Review",
            inputs=["trial@r1"],
        ),
    )
    ws(
        "report",
        dict(
            project="test",
            report="one",
            path=str(doc),
            title="Review",
            runs=["sample"],
            method="Test",
        ),
    )
    report = dict(
        alias="summary", source=dict(kind="report", project="test", report="one")
    )
    notes = sources[-1]
    # Legacy report ahead of the file should not change which content is saved.
    sources.insert(-1, report)
    ws(
        "view-save",
        dict(view="motion", title="Compare", previous=0, spec=dict(sources=sources)),
    )
    ws(
        "view-save",
        dict(
            view="files",
            title="Files",
            previous=0,
            spec=dict(
                sources=[
                    notes,
                    dict(
                        alias="score", source=dict(**sources[2]["source"], mode="panel")
                    ),
                ]
            ),
        ),
    )
    ws(
        "view-save",
        dict(view="old", title="Summary", previous=0, spec=dict(sources=[report])),
    )
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "robotops.cli",
            "view",
            "--workspace",
            "--no-open",
            "--port",
            "0",
        ],
        stdout=subprocess.PIPE,
        text=True,
        env=os.environ.copy(),
    )
    try:
        url = proc.stdout.readline().strip()
        with playwright.sync_playwright() as pw:
            browser = pw.chromium.launch(args=["--enable-unsafe-swiftshader"])
            page = browser.new_page(viewport={"width": 1440, "height": 920})
            page.set_default_timeout(6000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url + "#data/trial@r1")
            page.wait_for_selector("#board .ws-pane")
            removed = "#viewLibrary,#viewBindings,#viewSourcesOpen,#saveView,#addPanel,#clone,#annotate"
            assert not page.locator(removed).count()
            page.goto(url + "#viewer/motion/1")
            page.wait_for_selector('#board [data-panel="scene"] canvas')
            page.wait_for_selector('#board [data-panel="signal"]')
            assert not page.locator("#board iframe, #board [data-panel=file4]").count()
            assert page.locator(".deck").is_visible()
            assert (
                page.locator('#board [data-panel="file5"] pre').inner_text() == "Hello"
            )
            assert not page.locator(removed).count()
            for src, new in (
                ("scene", "scene2"),
                ("scene2", "scene3"),
                ("signal", "signal2"),
                ("signal2", "signal3"),
                ("signal3", "signal4"),
            ):
                page.click(f'[data-panel="{src}"] .view-actions')
                page.get_by_role("button", name="Duplicate", exact=True).click()
                page.wait_for_selector(f'[data-panel="{new}"] canvas')
            assert (
                page.evaluate(
                    "new Set([...document.querySelectorAll('.scene-screen')].map(v=>sceneCameras.get(v))).size"
                )
                == 2
            )
            assert page.evaluate(
                "document.querySelector('#scene3 canvas').getContext('2d')!==null"
            )
            page.click('[data-panel="scene3"] .view-actions')
            page.get_by_role("button", name="Close view", exact=True).click()
            assert not page.locator("#scene3").count()
            assert page.locator('[data-panel="scene2"]').count() == 1
            page.reload()
            page.wait_for_selector('[data-panel="signal4"] canvas')
            assert not page.locator("#scene3").count()
            assert ws("view-get", dict(view="motion"))["spec"]["tree"] is None
            assert len(ws("view-get", dict(view="motion"))["spec"]["sources"]) == 5
            page.goto(url + "#viewer/files/1")
            page.wait_for_selector('#board [data-panel="file2"] table')
            assert not page.locator("#addPanel").count()
            assert not page.locator(removed).count()
            page.goto(url + "#viewer/old/1")
            page.wait_for_url("**#project/test/reports/one")
            page.frame_locator('iframe[title="Report"]').get_by_text(
                "Registered evidence"
            ).wait_for()
            aid = sources[1]["source"]["artifact"]
            page.goto(url + "#artifact/" + aid)
            page.select_option("#filePick", "info.txt")
            page.click("#artifactViewer")
            page.wait_for_selector('#board [data-panel="file1"]')
            assert page.locator(".deck").is_hidden()
            assert page.locator('.ws-side a.chosen[href="#projects"]').count()
            assert not page.locator("#addPanel").count()
            page.click('.ws-path a[href*="/artifacts/"]')
            page.select_option("#filePick", "score.csv")
            page.click("#artifactViewer")
            page.wait_for_selector('#board [data-panel="signal"]')
            assert page.locator(".deck").is_visible()
            assert not page.locator(removed).count()
            assert not errors
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=8)


def test_secondary_camera(sources, tmp_path):
    from io import BytesIO

    from PIL import Image

    from robotops.frame_cache import PreviewCache
    from robotops.playback import Playback

    other = tmp_path / "other.npz"
    np.savez(
        other,
        t=np.array([10.0, 12.0]),
        left=np.stack([np.full((20, 20, 3), v, dtype=np.uint8) for v in [0, 200]]),
    )
    meta = ws("register", dict(dataset="other", title="Secondary", path=str(other)))
    sel = dict(
        alias="other",
        source=dict(
            kind="episode", release="other@r1", episode=next(iter(meta["episodes"]))
        ),
        time="elapsed",
    )
    spec = dict(sources=[sources[0], sel], camera="other/left")
    preview = ws("view-preview", spec)
    ep, rev = Pinned().episode(preview["id"], None, True)
    assert ws("view-check", spec)["cameras"] == ["other/left"]
    playback = Playback()
    try:
        cache = PreviewCache(playback)

        def read(i):
            raw, _ = cache.read(
                ep, preview["id"], rev, i, ["other/left"], False, lambda: None
            )
            return Image.open(BytesIO(raw))

        assert read(2).getpixel((0, 0))[0] == 200
        assert read(1).size == (480, 270)
    finally:
        playback.close()


def test_cli_entry(sources, tmp_path, monkeypatch):
    import sys

    from robotops import cli, viewer

    spec = dict(sources=sources)
    path = tmp_path / "view.json"
    path.write_text(json.dumps(spec))
    ws("view-save", dict(view="motion", title="Motion", previous=0, spec=spec))
    seen = []
    monkeypatch.setattr(
        viewer, "serve", lambda *args, view, **kwargs: seen.append(view)
    )
    for args in [["--saved", "motion", "--revision", "1"], ["--spec", str(path)]]:
        monkeypatch.setattr(sys, "argv", ["robotctl", "view", *args])
        cli.main()
    assert [v.revision for v in seen] == [1, 0]
    assert ws("view-list", {})["total"] == 1
