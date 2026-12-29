import fcntl
import time

import numpy as np
import pytest

from robotops import registry, util
from robotops.tools import data_operation
from robotops.workspace import execute as ws


@pytest.fixture
def recording(tmp_path, monkeypatch):
    monkeypatch.setattr(util, "STATE", tmp_path / "state")
    monkeypatch.setenv("ROBOTOPS_HOME", str(util.STATE))
    monkeypatch.setattr(registry, "STATE", util.STATE)
    for k in ["WORKSPACE", "BENCH", "REPORTS", "ARTIFACTS"]:
        monkeypatch.setenv("ROBOTOPS_" + k, str(tmp_path / k))
    path = tmp_path / "sample.npz"
    np.savez(
        path,
        t=np.arange(12) / 4,
        reward=np.arange(12.0),
        rgb=np.zeros((12, 24, 24, 3), dtype=np.uint8),
    )
    util.write(util.STATE / "sources.json", {"clip": str(path)})
    return path


def proposal(operation, request, **kw):
    return data_operation("op-plan", dict(operation=operation, request=request, **kw))


def submit(p):
    body = dict(plan=p["plan"], confirm=p["confirm"])
    result = data_operation("op-submit", body)
    assert not result["reused"]
    assert data_operation("op-submit", body) == dict(id=result["id"], reused=True)
    return result["id"]


def wait(key, expected="completed"):
    for _ in range(220):
        t = data_operation("tasks", dict(id=key))["items"][0]
        if t["status"] not in ("running", "finalizing", "cancelling"):
            assert t["status"] == expected, t
            return t
        time.sleep(0.05)
    pytest.fail(str(t))


def test_background_dataset_and_archive(recording):
    before = util.sha(recording)
    p = proposal("register", dict(dataset="raw", title="Raw", catalog_ids=["clip"]))
    assert p["estimate"]["source_bytes"] == recording.stat().st_size
    assert not ws("list", {})["release"]
    with pytest.raises(ValueError, match="incorrect"):
        ws("op-submit", dict(plan=p["plan"], confirm="0" * 64))
    assert wait(submit(p))["release"] == "raw@r1"
    p = proposal(
        "derive",
        dict(
            dataset="subset",
            title="Subset",
            parents=["raw@r1"],
            window=dict(start_s=0.5, end_s=2.5),
        ),
    )
    assert p["request"]["ttl"] == "7d"
    assert p["estimate"]["storage"] == "references"
    ref = wait(submit(p))["release"]
    assert ws("verify", dict(release=ref))["status"] == "match"
    assert list(ws("manifest", dict(release=ref))["episodes"].values())[0]["rows"] == [
        2,
        10,
    ]
    info = ws("release-info", dict(release=ref))
    assert not info["bytes"]
    p = proposal("materialize", dict(release=ref), max_output_bytes=120)
    assert wait(submit(p), "failed")["error"] == "OutputBudgetExceeded"
    assert not ws("release-info", dict(release=ref))["bytes"]
    assert not list(recording.parent.glob(".robotops-releases-*/*.zip"))
    p = proposal("materialize", dict(release=ref), max_output_bytes=1024**2)
    assert 0 < wait(submit(p))["bytes"] < 1024**2
    assert util.sha(recording) == before
    assert len(ws("list", {})["release"]) == 2


def test_changed_and_cancelled(recording):
    body = dict(dataset="raw", title="Raw", catalog_ids=["clip"])
    p = proposal("register", body)
    recording.touch()
    assert wait(submit(p), "failed")["error"] == "InputsChanged"
    p = proposal("register", body)
    with (util.STATE / "workspace" / "agent-data.lock").open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        key = submit(p)
        data_operation("cancel-task", dict(id=key))
        wait(key, "cancelled")
    assert not ws("list", {})["release"]


def test_local_only_path(recording):
    body = dict(dataset="raw", title="Raw", path=str(recording))
    with pytest.raises(ValueError, match="local CLI"):
        proposal("register", body)
    p = ws("op-plan", dict(operation="register", request=body))
    confirm = dict(plan=p["plan"], confirm=p["confirm"])
    with pytest.raises(ValueError, match="local CLI"):
        data_operation("op-submit", confirm)
    wait(ws("op-submit", confirm)["id"])
    assert ws("verify", dict(release="raw@r1"))["status"] == "match"


def test_encoder_allows_concurrent_edits(recording, monkeypatch):
    from robotops import data_ops, release_data, workspace

    ws("register", dict(dataset="raw", title="Raw", path=str(recording)))
    ref = ws("derive", dict(dataset="short", title="Short", parents=["raw@r1"]))[
        "release"
    ]
    real = release_data.archive

    def encode(*args):
        ws("project", dict(project="concurrent", title="Concurrent"))
        real(*args)

    monkeypatch.setattr(release_data, "archive", encode)
    result = workspace.transact(lambda s: data_ops._materialize(s, ref))
    assert result["bytes"] > 0
    assert ws("list", {})["project"][0]["project"] == "concurrent"
    assert ws("release-info", dict(release=ref))["bytes"] == result["bytes"]


def test_publish_race_drops_only_unpublished_output(recording, monkeypatch):
    from robotops import data_ops, release_data, workspace

    ws("register", dict(dataset="raw", title="Raw", path=str(recording)))
    ref = ws("derive", dict(dataset="short", title="Short", parents=["raw@r1"]))[
        "release"
    ]
    real = release_data.archive

    def encode(*args):
        real(*args)
        monkeypatch.setattr(release_data, "archive", real)
        ws("materialize", dict(release=ref))

    monkeypatch.setattr(release_data, "archive", encode)
    with pytest.raises(ValueError, match="storage changed"):
        workspace.transact(lambda s: data_ops._materialize(s, ref))
    prior = ws("release-info", dict(release=ref))
    assert prior["bytes"] > 0
    assert ws("materialize", dict(release=ref))["sha256"] == prior["sha256"]
    assert len(list(recording.parent.glob(".robotops-releases-*/*.zip"))) == 1
