import json
import os
import sys

import numpy as np
import pytest

from robotops import cli, util
from robotops.workspace import execute, transact


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(util, "STATE", tmp_path / "state")
    root = tmp_path / "input"
    root.mkdir()
    np.savez(root / "trial.npz", t=np.arange(4), reward=np.arange(4.0))
    (root / "annotation.txt").write_text("pick")
    first = execute("register", dict(dataset="cup", title="Cup", path=str(root)))
    return root, next(iter(first["episodes"]))


def test_immutable_chain_and_same_stat_change(ws):
    root, eid = ws
    sel = dict(release="cup@r1", episode=eid)
    note = dict(type="subtask", start=1, end=2, text="Grasp")
    execute("draft", dict(**sel, previous=0, notes=[note]))
    q = dict(dataset="train", title="training", parents=["cup@r1"], drafts={eid: 1})
    execute("derive", q)
    execute("derive", dict(dataset="public", title="views", parents=["train@r1"]))
    assert execute("inspect", sel)["draft"] == dict(revision=2, notes=None)
    assert execute("search", dict(release="public@r1", query="gras"))["total"] == 1
    assert execute("search", dict(release="cup@r1"))["total"] == 0
    f = root / "annotation.txt"
    st = f.stat()
    f.write_text("push")
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))
    diff = execute("verify", dict(release="public@r1"))
    assert diff["status"] == "mismatch" and diff["changes"][0]["path"] == str(f)
    with pytest.raises(ValueError, match="mismatch"):
        execute("inspect", dict(release="public@r1", episode=eid))
    assert execute("refresh", dict(dataset="cup", previous=1))["release"] == "cup@r2"
    (root / "other.txt").write_text("a")
    assert execute("verify", dict(release="cup@r2"))["changes"][0]["before"] is None
    f.unlink()
    assert any(
        c["after"] is None for c in execute("verify", dict(release="cup@r2"))["changes"]
    )
    root.rename(root.with_name("offline"))
    assert execute("verify", dict(release="public@r1"))["status"] == "unknown"
    assert execute("manifest", dict(release="cup@r1"))["total"] == 2


def test_release_and_project_boundaries(ws, tmp_path):
    root, eid = ws
    ex = execute
    for p in ["a", "b"]:
        ex("project", dict(project=p, title=p))
        ex("link", dict(project=p, release="cup@r1"))
    run = dict(
        project="a", experiment="motion", run="r1", inputs=["cup@r1"], summary="one"
    )
    ex("run", run)
    page = tmp_path / "index.html"
    page.write_text("<b>out</b>")
    report = dict(
        project="a",
        report="one",
        title="Test",
        method="test",
        path=str(page),
        runs=["r1"],
    )
    ex("report", report)
    with pytest.raises(ValueError):
        ex("report", dict(report, project="b"))
    page.unlink()
    assert "out" in ex("read-report", dict(project="a", report="one"))["html"]
    (root / "annotation.txt").write_text("move")
    ex("refresh", dict(dataset="cup", previous=1))
    ex("link", dict(project="a", release="cup@r2", previous="cup@r1"))
    index = ex("list", {})
    assert [x["release"] for x in index["link"]] == ["cup@r2", "cup@r1"]
    assert index["run"][0]["inputs"] == ["cup@r1"]
    with pytest.raises(ValueError):
        ex("run", dict(run, run="r2"))


def test_strict_scoped_editing_and_cli(ws, monkeypatch, capsys):
    root, eid = ws
    sel = dict(release="cup@r1", episode=eid)
    with pytest.raises(ValueError):
        execute(
            "draft",
            dict(
                **sel,
                previous=0,
                notes=[dict(type="caption", start=0, end=4, text="oops")],
            ),
        )
    lay = dict(**sel, name="A", previous=0, tree="notes")
    execute("layout", lay)
    with pytest.raises(ValueError):
        execute("layout", lay)
    with pytest.raises(ValueError):
        execute(
            "layout",
            dict(
                lay, tree=dict(direction="x", ratio=0.6, first="image", second="image")
            ),
        )
    execute("layout", dict(lay, previous=1, tree="checks"))
    assert execute("restore", dict(**sel, name="A", revision=1))["tree"] == "notes"
    assert execute("inspect", sel)["layouts"]["A"][1]["tree"] == "checks"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "robotctl",
            "workspace",
            "sample",
            "--json",
            json.dumps(dict(**sel, start=2, channels=["reward"])),
        ],
    )
    cli.main()
    assert json.loads(capsys.readouterr().out)["channels"]["reward"] == [2.0]
    assert sorted(x.name for x in root.iterdir()) == ["annotation.txt", "trial.npz"]
    with pytest.raises(ValueError):
        execute("register", dict(dataset="r", title="r", path=str(root)), web=True)
    (root / "loop").symlink_to(root)
    assert execute("verify", dict(release="cup@r1"))["status"] == "unknown"


def test_compose_and_rollback(ws, tmp_path):
    root, eid = ws
    csv = tmp_path / "speed.csv"
    csv.write_text("time_s,reward\\n1,4\\n2,9\\n".replace("\\n", "\n"))
    second = execute("register", dict(dataset="other", title="speed", path=str(csv)))
    eid2 = next(iter(second["episodes"]))
    execute("draft", dict(release="cup@r1", episode=eid, previous=0, notes=[]))
    req = dict(dataset="mix", parents=["cup@r1", "other@r1"], title="Mix")
    with pytest.raises(ValueError):
        execute("derive", dict(req, drafts={eid: 1, eid2: 2}))
    response = execute("derive", dict(req, drafts={eid: 1}))
    assert set(response["episodes"]) == {eid, eid2}
    assert execute("sample", dict(release="mix@r1", episode=eid2, count=2))["channels"][
        "reward"
    ] == [4, 9]
    scoped = execute(
        "derive",
        dict(dataset="single", parents=["mix@r1"], title="One", episodes=[eid2]),
    )
    assert set(scoped["episodes"]) == {eid2}


def test_scene(tmp_path, monkeypatch):
    monkeypatch.setattr(util, "STATE", tmp_path / "state")
    folder = tmp_path / "scene"
    folder.mkdir()
    (folder / "trajectory.tum").write_text("1 0 0 0 0 0 0 1\n2 1 2 3 0 0 0 1\n")
    (folder / "map.ply").write_text(
        "ply\nformat ascii 1.0\nelement vertex 2\nproperty float x\nproperty float y\nproperty float z\nend_header\n1 2 3\n4 5 6\n"
    )
    r = execute("register", dict(dataset="vio", title="scene", path=str(folder)))
    e, _ = transact(lambda s: s.open("vio@r1", next(iter(r["episodes"]))))
    assert e.meta["point_count"] == 2 and e.paths["Camera"][1].tolist() == [1, 2, 3]


def test_samples_preference_and_revisions(tmp_path, monkeypatch):
    monkeypatch.setattr(util, "STATE", tmp_path / "state")
    csv = tmp_path / "a.csv"
    csv.write_text("time_s,reward\n1.2846166666666667,1.5438922378591855\n2,nan\n")
    src = execute("register", dict(dataset="a", title="trial", path=str(csv)))
    eid = next(iter(src["episodes"]))
    sel = dict(release="a@r1", episode=eid)
    sample = execute("sample", dict(**sel, count=2))
    assert sample["t"][0] == 1.2846166666666667
    assert sample["channels"]["reward"] == [1.5438922378591855, None]
    for name in ["inspect", "draft"]:
        execute(
            "layout", dict(**sel, tree="signal", signal="reward", name=name, previous=0)
        )
    execute("select", dict(**sel, name="inspect"))
    assert execute("list", {})["recent"][sel["release"]]["name"] == "inspect"
    with pytest.raises(ValueError):
        execute("select", dict(**sel, name="unknown"))
    for i in [1, 2]:
        execute(
            "draft",
            dict(
                **sel,
                notes=[dict(type="caption", start=1, end=1, text=f"v{i}")],
                previous=0,
            ),
        )
        r = execute(
            "derive",
            dict(
                dataset="combined",
                title="combined",
                parents=[sel["release"]],
                previous=i - 1,
                drafts={eid: 1},
            ),
        )
        sel["release"] = r["release"]
    for i in [1, 2]:
        assert (
            execute("search", dict(release=f"combined@r{i}"))["items"][0]["text"]
            == f"v{i}"
        )


def test_source_labels_use_half_open_native_clock(monkeypatch, tmp_path):
    from robotops import data, workspace_inputs

    src = data.Source("s", "G1", "G1", tmp_path / "traj.parquet")
    ep = data.Episode(src, np.array([0.0, 0.1, 0.2, 0.3]), "measured")
    ep.labels = [
        dict(start_ms=100, end_ms=300, label="take"),
        dict(start_ms=0, end_ms=100, label="view", type="caption"),
    ]
    monkeypatch.setattr(data, "load", lambda _: ep)
    rows = workspace_inputs.source_notes(src)
    assert [(n["type"], n["start"], n["end"]) for n in rows] == [
        ("subtask", 1, 2),
        ("caption", 0, 0),
    ]


def test_chart_layout_contract(ws):
    _, eid = ws
    form = dict(
        release="cup@r1", episode=eid, name="Overlay", previous=0, tree="signal"
    )
    trace = dict(signal="reward", axis=0)
    for invalid in [
        [],
        [trace, trace],
        [dict(trace, hidden=True)],
        [dict(trace, axis=1)],
        [dict(signal="missing")],
    ]:
        with pytest.raises(ValueError):
            execute("layout", dict(form, charts={"signal": dict(series=invalid)}))
    item = execute("layout", dict(form, charts={"signal": dict(series=[trace])}))
    assert item["signal"] == "reward" and item["revision"] == 1
    assert item["charts"]["signal"]["scale"] == "shared"


def test_dynamic_layout_round_trip_and_invalid_ids(ws):
    from robotops.workspace_schema import Chart

    _, eid = ws
    form = dict(release="cup@r1", episode=eid, name="Analysis")
    original = execute("layout", dict(form, previous=0, tree="signal"))
    tree = "signal"
    for index in range(2, 14):
        tree = dict(direction="x", ratio=0.5, first=tree, second=f"signal{index}")
    charts = {"signal13": dict(series=[dict(signal="reward")])}
    saved = execute("layout", dict(form, previous=1, tree=tree, charts=charts))
    assert (
        saved["tree"] == tree
        and saved["charts"]["signal13"]["series"][0]["signal"] == "reward"
    )
    assert execute("restore", dict(form, revision=1)) == original
    for bad in [
        "signal0",
        "signal1",
        "scene01",
        "scene-1",
        "image2.foo",
        "__proto__",
        "signal2\n",
    ]:
        with pytest.raises(ValueError):
            execute("layout", dict(form, previous=2, tree=bad))
    with pytest.raises(ValueError, match="Unknown image camera"):
        execute(
            "layout",
            dict(form, previous=2, tree="image8", images={"image8": "missing"}),
        )
    assert (
        len(Chart(series=[dict(signal="joint", axis=n) for n in range(19)]).series)
        == 19
    )


def test_warm_interactive_reads_preserve_strict_verification(ws, monkeypatch):
    from robotops import data

    root, eid = ws
    sel = dict(release="cup@r1", episode=eid)
    hashed = []
    loaded = []
    sha, load = util.sha, data.load

    def count(path):
        hashed.append(str(path))
        return sha(path)

    def read(src):
        loaded.append(src.id)
        return load(src)

    monkeypatch.setattr(util, "sha", count)
    monkeypatch.setattr(data, "load", read)
    execute("sample", sel)
    assert len(hashed) == 2
    hashed.clear()
    execute("sample", sel)
    layout = dict(**sel, name="trace", tree="signal", signal="reward")
    execute("layout", dict(layout, previous=0))
    loaded.clear()
    execute("layout", dict(layout, previous=1))
    assert not hashed and not loaded
    with pytest.raises(ValueError, match="Invalid signal"):
        execute("layout", dict(layout, previous=2, axis=1))
    execute("verify", dict(release=sel["release"]))
    assert len(hashed) == 2
    hashed.clear()
    execute(
        "derive", dict(dataset="another", title="Another", parents=[sel["release"]])
    )
    assert len(hashed) == 2
    hashed.clear()
    path = root / "annotation.txt"
    orig = path.stat()
    path.write_text("push")
    os.utime(path, ns=(orig.st_atime_ns, orig.st_mtime_ns))
    with pytest.raises(ValueError, match="mismatch"):
        execute("layout", dict(layout, previous=2))
    assert hashed == [str(path)]
    with pytest.raises(ValueError, match="mismatch"):
        execute("sample", sel)


def test_nested_source_cache_notices_membership_and_links(ws):
    root, eid = ws
    q = dict(release="cup@r1", episode=eid)
    execute("sample", q)
    nested = root / "new"
    nested.mkdir()
    file = nested / "member"
    file.write_text("new")
    with pytest.raises(ValueError, match="mismatch"):
        execute("sample", q)
    file.unlink()
    file.symlink_to(root / "trial.npz")
    with pytest.raises(ValueError, match="unknown"):
        execute("sample", q)


def test_owner_resume_is_separate_from_layout_and_source(ws, monkeypatch, tmp_path):
    _, eid = ws
    sel = dict(release="cup@r1", episode=eid)
    digest = execute("manifest", dict(release="cup@r1"))["digest"]
    state = dict(
        **sel,
        digest=digest,
        row=2,
        zoom=1.5,
        ranges={"signal": {"first": 1, "last": 3}},
    )
    before = execute("inspect", sel)
    execute("remember-view", {"viewer": state})
    assert execute("viewer-state", sel)["viewer"]["row"] == 2
    for change in (
        dict(zoom=8),
        dict(digest="a" * 64),
        dict(episode="invalid"),
        dict(yaw=float("nan")),
        dict(ranges={"signal": {"first": 2, "last": 1}}),
    ):
        with pytest.raises(ValueError):
            execute("remember-view", {"viewer": state | change})
    execute("project", dict(project="review", title="Review"))
    execute("remember-view", dict(project="review"))
    resumed = execute("viewer-state", {})
    assert resumed["last"] == "project" and resumed["viewer"]["row"] == 2
    assert execute("inspect", sel) == before
    monkeypatch.setattr(util, "STATE", tmp_path / "other")
    assert execute("viewer-state", {})["last"] is None


def test_recorded_lineage_is_versioned_and_project_scoped(ws, tmp_path, monkeypatch):
    from robotops import artifacts, tools

    monkeypatch.setenv("ROBOTOPS_ARTIFACTS", str(tmp_path / "assets"))
    for project in ("active", "other", "unused"):
        execute("project", dict(project=project, title=project))
        execute("link", dict(project=project, release="cup@r1"))
        if project != "unused":
            execute(
                "run",
                dict(
                    project=project,
                    run="try",
                    experiment="test",
                    summary="ok",
                    inputs=["cup@r1"],
                ),
            )
    file = tmp_path / "test.html"
    file.write_text("test")
    execute(
        "report",
        dict(
            project="active",
            report="one",
            runs=["try", "try"],
            path=str(file),
            title="QA",
            method="m",
        ),
    )
    a = artifacts.execute(
        "import",
        dict(
            project="active", run="try", name="scores", type="metrics", path=str(file)
        ),
    )["artifact"]
    artifacts.execute("share", dict(artifact=a, project="unused"))
    execute("derive", dict(dataset="derived", title="Cups", parents=["cup@r1"]))
    (ws[0] / "annotation.txt").write_text("move")
    execute("refresh", dict(dataset="cup", previous=1))
    execute("link", dict(project="active", release="cup@r2", previous="cup@r1"))
    ws[0].rename(tmp_path / "offline")

    def query(kind, id, **options):
        return execute("lineage", dict(kind=kind, id=id, **options), web=True)

    run = query("run", "try", project="active")
    assert query("run", "try", project="other")["downstream"]["total"] == 0
    assert [r["id"] for r in run["upstream"]["items"]] == ["cup@r1"]
    assert [r["id"] for r in run["downstream"]["items"]] == [a, "one"]
    assert query("report", "one", project="active")["upstream"]["items"] == [
        run["center"]
    ]
    assert query("artifact", a)["downstream"]["total"] == 0
    assert query("artifact", a)["upstream"]["items"][0] == run["center"]
    assert query("release", "cup@r2")["downstream"]["total"] == 0
    old = tools.workspace_query("lineage", dict(kind="release", id="cup@r1"))
    assert old["downstream"]["total"] == 4
    assert (
        query("release", "cup@r1", after=1, limit=2)["downstream"]["items"]
        == old["downstream"]["items"][1:3]
    )
    assert query("release", "derived@r1")["upstream"]["items"] == [old["center"]]
    for bad in [
        dict(kind="release", id="cup"),
        dict(kind="run", id="try"),
        dict(kind="release", id="cup@r1", project="active"),
        dict(kind="artifact", id=a, limit=101),
    ]:
        with pytest.raises(ValueError):
            query(**bad)
