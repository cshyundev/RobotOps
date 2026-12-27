import json
import subprocess
from pathlib import Path

import pytest

from robotops import util
from robotops.artifacts import execute as artifact
from robotops.workspace import execute as ws


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(util, "STATE", tmp_path / "state")
    monkeypatch.setenv("ROBOTOPS_ARTIFACTS", str(tmp_path / "external"))
    for name in ("one", "two"):
        ws("project", dict(project=name, title=name))
    return dict(
        project="one",
        name="model",
        type="model",
        tags=["vision"],
        metadata={"loss": 0.02},
    )


def test_stage_dedupe_and_reuse(project, tmp_path):
    stage = artifact("begin", project)
    src = Path(stage["path"])
    (src / "weights").write_bytes(b"test")
    sel = dict(artifact=stage["artifact"])
    a = artifact("commit", sel)
    assert a["version"] == 1 and not a["staging_retained"] and not src.exists()
    with pytest.raises(ValueError):
        artifact("commit", sel)
    other = tmp_path / "weights"
    other.write_bytes(b"test")
    b = artifact("import", dict(**project, path=str(other), retention="cache"))
    assert b["digest"] == a["digest"] and b["version"] == 2
    assert artifact("usage", {}) == dict(
        artifacts=2, objects=1, logical_bytes=8, unique_bytes=4, deduplicated_bytes=4
    )
    assert artifact("gc", {})["reclaimable_bytes"] == 0
    assert artifact("gc", {})["candidates"] == [b["artifact"]]
    assert other.read_bytes() == b"test"
    other.write_bytes(b"edit")
    assert artifact("verify", sel)["status"] == "match"
    out = tmp_path / "copy"
    q = dict(**sel, path=str(out))
    artifact("materialize", q)
    (out / "weights").write_bytes(b"work")
    with pytest.raises(ValueError):
        artifact("materialize", q)
    assert Path(artifact("resolve", sel)["paths"]["weights"]).read_bytes() == b"test"
    artifact("share", dict(project="two", **sel))
    assert (
        artifact("search", dict(project="two", tag="vision", query="loss"))["total"]
        == 1
    )
    artifact("retain", dict(artifact=b["artifact"], retention="pinned"))
    assert not artifact("gc", {})["candidates"]


def test_lineage_and_damage(project, tmp_path):
    data = tmp_path / "data.csv"
    data.write_text("time_s,reward\n0,1\n1,2\n")
    r = ws("register", dict(dataset="test", title="Source", path=str(data)))
    eid = next(iter(r["episodes"]))
    f = tmp_path / "labels.json"
    f.write_text(json.dumps([dict(type="caption", text="cup", start=1, end=1)]))
    a = artifact(
        "import", dict(project, type="annotation", path=str(f), retention="cache")
    )
    key = a["artifact"]
    sel = dict(artifact=key)
    ws(
        "derive",
        dict(
            dataset="derived",
            title="New",
            parents=["test@r1"],
            annotation_artifacts={eid: key},
        ),
    )
    assert ws("search", dict(release="derived@r1"))["items"][0]["text"] == "cup"
    ws("link", dict(project="two", release="derived@r1"))
    assert artifact("search", dict(project="two"))["total"] == 1
    ws(
        "run",
        dict(
            project="two",
            run="r",
            experiment="a",
            inputs=["derived@r1"],
            artifacts=[key],
            summary="test",
        ),
    )
    b = artifact("import", dict(project="two", run="r", name="metric", path=str(data)))
    links = artifact("lineage", sel)
    assert links["children"] == [b["artifact"]] and links["consumers"][0]["run"] == "r"
    assert links["releases"] == ["derived@r1"]
    assert key in artifact("gc", {})["protected"]
    p = Path(artifact("resolve", sel)["paths"]["labels.json"])
    p.chmod(0o600)
    p.write_bytes(b"X" * p.stat().st_size)
    assert artifact("verify", sel)["status"] == "mismatch"
    assert ws("verify", dict(release="derived@r1"))["status"] == "mismatch"
    assert ws("verify", dict(release="test@r1"))["status"] == "match"
    for func, body in [
        ("resolve", sel),
        ("preview", dict(**sel, file="labels.json")),
        ("import", dict(**project, path=str(f))),
    ]:
        with pytest.raises(ValueError):
            artifact(func, body)


def test_contracts_and_paths(project, tmp_path):
    p = tmp_path / "results"
    p.mkdir()
    (p / "a.txt").write_text("test")
    (p / "link").symlink_to(p / "a.txt")
    with pytest.raises(ValueError):
        artifact("import", dict(**project, path=str(p)))
    for action in (
        "import",
        "scan",
        "resolve",
        "materialize",
        "begin",
        "commit",
        "repository",
    ):
        with pytest.raises(ValueError):
            artifact(action, {}, web=True)
    for key in ("../a", "/tmp", "a/b"):
        with pytest.raises(ValueError):
            artifact("commit", dict(artifact=key))
    with pytest.raises(ValueError):
        artifact("gc", dict(dry_run=False))
    with pytest.raises(ValueError):
        artifact("begin", dict(project, run="fake"))
    assert artifact("usage", {})["artifacts"] == 0


def test_projects_repos_and_scan(project, tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()

    def git(*args):
        subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True)

    git("init")
    output = repo / "results"
    output.mkdir()
    code = output / "tracked.json"
    code.write_text("{}")
    git("add", ".")
    git(
        "-c",
        "user.email=test@example.org",
        "-c",
        "user.name=QA",
        "commit",
        "-m",
        "test",
    )
    for name in ("one", "two"):
        artifact("repository", dict(project=name, repository="code", path=str(repo)))
    assert len(artifact("repositories", {})["links"]) == 2
    first = artifact("snapshot", dict(repository="code"))
    assert not first["dirty"]
    f = output / "trial.csv"
    f.write_text("x\n1")
    code.write_text('{"value":2}')
    (output / "bad").symlink_to(f)
    before = {str(x): util.file_stamp(x) for x in repo.rglob("*") if x.is_file()}
    report = artifact("scan", dict(roots=[str(repo)]))
    assert before == {
        str(x): util.file_stamp(x) for x in repo.rglob("*") if x.is_file()
    }
    assert report["candidates"][0]["examples"] == ["results/trial.csv"]
    assert artifact("usage", {})["objects"] == 0
    snap = artifact("snapshot", dict(repository="code"))
    assert snap["dirty"] and snap["tracked_diff_sha256"] != first["tracked_diff_sha256"]
    a = artifact("import", dict(**project, path=str(f)))
    req = dict(
        project="two",
        experiment="review",
        run="test",
        artifacts=[a["artifact"]],
        snapshots=[snap["snapshot"]],
        summary="test",
    )
    ws("run", req)
    result = artifact(
        "import", dict(project="two", name="results", run="test", path=str(f))
    )
    assert (
        artifact("search", dict(repository="code"))["items"][0]["artifact"]
        == result["artifact"]
    )
    assert result["repositories"]["code"] == snap
