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
    sources.append(
        dict(alias="summary", source=dict(kind="report", project="test", report="one"))
    )
    ws(
        "view-save",
        dict(view="motion", title="Compare", previous=0, spec=dict(sources=sources)),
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
            page.goto(url + "#datasets")
            page.click("#viewLibrary")
            page.click('#savedViews a[href="#viewer/motion/1"]')
            page.wait_for_selector('#board [data-panel="scene"] canvas')
            page.wait_for_selector('#board [data-panel="signal"]')
            page.frame_locator("#board iframe").get_by_text(
                "Registered evidence"
            ).wait_for()
            assert (
                page.locator('#board [data-panel="file4"] pre').inner_text() == "Hello"
            )
            page.click("#saveView")
            page.click("#confirm")
            page.wait_for_url("**#viewer/motion/2")
            page.wait_for_selector("#viewBindings")
            page.click("#viewBindings")
            page.click("#dismiss")
            aid = sources[1]["source"]["artifact"]
            page.goto(url + "#artifact/" + aid)
            page.select_option("#filePick", "score.csv")
            page.click("#artifactViewer")
            page.wait_for_selector('#board [data-panel="signal"]')
            page.click("#viewBindings")
            page.select_option("#viewKind", "episode")
            page.click("#addSource")
            page.locator(".view-binding select").first.select_option("timestamp")
            page.click("#confirm")
            page.wait_for_selector('#workspaceTools small:has-text("source2")')
            page.click("#saveView")
            page.fill("#viewTitle", "Joined")
            page.fill("#viewId", "joined")
            page.click("#confirm")
            page.wait_for_url("**#viewer/joined/1")
            page.wait_for_selector('#board [data-panel="signal"]')
            assert len(ws("view-get", dict(view="joined"))["spec"]["sources"]) == 2
            assert not errors
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=8)
