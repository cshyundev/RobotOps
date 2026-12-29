"""Lifecycle regressions use only private source copies and temporary state."""

import hashlib
import io
import json
import os
from datetime import timedelta
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pytest
from PIL import Image

from robotops import jobs, lifecycle, release_storage, util
from robotops.workspace import execute, transact
from robotops.workspace_http import Pinned


@pytest.fixture
def source(tmp_path, monkeypatch):
    monkeypatch.setattr(util, "STATE", tmp_path / "state")
    root = tmp_path / "source"
    root.mkdir()
    np.savez(
        root / "trial.npz",
        t=np.arange(9),
        reward=np.arange(9.0) * 10,
        left=np.broadcast_to(
            np.arange(9, dtype=np.uint8)[:, None, None, None], (9, 4, 4, 3)
        ),
    )
    raw = execute("register", dict(dataset="raw", title="Raw", path=str(root)))
    return next(iter(raw["episodes"]))


def create(name="train", parents=None, **kwargs):
    return execute(
        "derive",
        dict(dataset=name, title=name, parents=parents or ["raw@r1"], **kwargs),
    )


def call(op, ref="train@r1", **kwargs):
    return execute(op, dict(release=ref, **kwargs))


def remove(ref="train@r1", token=None):
    return call(
        "delete-release",
        ref,
        confirm=ref,
        token=token or call("delete-plan", ref)["token"],
    )


def test_retention_and_history(source, tmp_path, monkeypatch):
    instant = lifecycle.now()
    monkeypatch.setattr(lifecycle, "now", lambda: instant)
    create(ttl="7d")
    before = call("release-info")
    assert before["status"] == "active" and before["bytes"] == 0
    instant += timedelta(days=5)
    call("inspect", episode=source)
    call("verify")
    assert call("release-info")["last_used"] is None
    alerts = execute("notifications", {})
    assert alerts["unread"] == 1 and alerts["items"][0]["kind"] == "soon"
    assert not execute("mark-read", dict(ids=[alerts["items"][0]["id"]]))["unread"]
    instant += timedelta(days=3)
    assert execute("notifications", {})["unread"] == 1
    assert execute("cleanup", {})["items"][0]["release"] == "train@r1"
    token = call("delete-plan")["token"]
    call("sample", episode=source)
    assert call("release-info")["status"] == "active"
    with pytest.raises(ValueError, match="plan changed"):
        remove(token=token)
    call("retention", operation="pin")
    assert call("delete-plan")["blocked"]
    call("retention", operation="set", ttl="2020-02-29")
    assert call("release-info")["status"] == "expired"
    call("retention", operation="extend", days=30)
    assert call("release-info")["status"] == "active"
    assert call("release-info")["digest"] == before["digest"]
    assert call("delete-plan", "raw@r1")["blocked"]
    viewer = Pinned()
    ident = "workspace:train@r1:" + source
    viewer.episode(ident, None, True)
    remove()
    with pytest.raises(Exception, match="deleted"):
        viewer.episode(ident, None, False)
    assert not execute("cleanup", {})["items"]
    assert execute("release-list", dict(deleted=True))[0]["digest"] == before["digest"]
    assert [d["dataset"] for d in execute("list", {})["dataset"]] == ["raw"]
    new = call("recreate", previous=1)
    assert new["release"] == "train@r2" and new["digest"] == before["digest"]
    with pytest.raises(ValueError, match="Deleted"):
        call("verify")


def test_nested_clips_archive_and_safe_removal(source, tmp_path):
    raw = tmp_path / "source" / "trial.npz"
    digest = util.sha(raw)
    call(
        "draft",
        "raw@r1",
        episode=source,
        previous=0,
        notes=[dict(start=1, end=4, type="caption", text="QA")],
    )
    create(window=dict(start_s=2, end_s=7), drafts={source: 1})
    create("nested", ["train@r1"], window=dict(start_s=1, end_s=4))
    assert call("delete-plan")["blocked"]
    assert call("sample", "nested@r1", episode=source, count=4)["t"] == [3, 4, 5]
    assert call("search", "nested@r1")["items"][0]["end"] == 1
    sibling = Path(call("materialize")["path"])
    original = util.sha(sibling)
    ref = "nested@r1"
    archive = Path(call("materialize", ref)["path"])
    assert archive != sibling and archive.parent.parent == tmp_path
    foreign = archive.parent / "other"
    foreign.write_bytes(b"never delete")
    out = tmp_path / "copy.zip"
    call("release-export", ref, out=str(out))
    with ZipFile(out) as z:
        assert "owner.json" not in z.namelist()
        entry = json.loads(z.read("manifest.json"))["episodes"][source]
        assert np.load(io.BytesIO(z.read(entry["arrays"]["reward"]))).tolist() == [
            30,
            40,
            50,
        ]
        assert Image.open(io.BytesIO(z.read(entry["cameras"]["left"][0]))).getpixel(
            (0, 0)
        ) == (3, 3, 3)
    copy = util.sha(out)
    for path in (raw, out, archive.parent / "bad.zip", raw.parent / "bad.zip"):
        with pytest.raises((OSError, ValueError)):
            call("release-export", ref, out=str(path))
    assert remove(ref)["removed_bytes"] > 0
    assert not archive.exists() and foreign.read_bytes() == b"never delete"
    assert (digest, original, copy) == tuple(map(util.sha, [raw, sibling, out]))
    assert call("verify")["status"] == "match"
    assert call("verify", "raw@r1")["status"] == "match"


@pytest.mark.parametrize(
    "attack",
    [
        "hardlink",
        "symlink",
        "directory",
        "same-stat",
        "swap",
        "foreign-root",
        "replacement",
        "missing",
    ],
)
def test_delete_refuses_substitution(source, tmp_path, attack):
    create()
    create("other")
    path = Path(call("materialize")["path"])
    sibling = Path(call("materialize", "other@r1")["path"])
    raw = tmp_path / "source" / "trial.npz"
    token = call("delete-plan")["token"]
    backup = tmp_path / "backup"
    if attack == "hardlink":
        os.link(path, backup)
    elif attack == "same-stat":
        st = path.stat()
        with path.open("r+b") as f:
            f.write(b"X")
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    elif attack == "foreign-root":
        path.parent.rename(backup)
        path.parent.symlink_to(backup, target_is_directory=True)
    else:
        path.rename(backup)
        if attack == "symlink":
            path.symlink_to(raw)
        if attack == "directory":
            path.mkdir()
        if attack == "replacement":
            path.write_bytes(backup.read_bytes())
        if attack == "swap":
            sibling.rename(path)
            sibling = path

    def snapshot():
        return {
            str(p): hashlib.sha256(p.read_bytes()).digest()
            for p in (raw, path, sibling, backup)
            if p.is_file()
        }

    before = snapshot()
    with pytest.raises((OSError, ValueError)):
        remove(token=token)
    assert snapshot() == before and call("verify")["status"] == "match"


def test_project_run_block_and_stale_confirmation(source, monkeypatch):
    create()
    execute("project", dict(project="p", title="P"))
    call("link", project="p")
    monkeypatch.setattr(jobs, "status", lambda job: dict(status="queued"))
    execute(
        "run",
        dict(
            run="a",
            experiment="e",
            project="p",
            inputs=["train@r1"],
            job="1" * 16,
            summary="qa",
        ),
    )
    assert call("delete-plan")["blocked"]
    monkeypatch.setattr(jobs, "status", lambda job: dict(status="failed"))
    plan = call("delete-plan")
    assert plan["projects"] == ["p"]
    with pytest.raises(ValueError, match="exact"):
        call("delete-release", confirm="raw@r1", token=plan["token"])
    remove(token=plan["token"])
    index = execute("list", {})
    assert (
        not index["link"] and index["run"][0]["manifests"]["train@r1"] == plan["digest"]
    )


def test_failed_unlink_requires_manual_retry(source, monkeypatch):
    create()
    path = Path(call("materialize")["path"])
    with monkeypatch.context() as m:

        def fail(*args, **kw):
            raise PermissionError("read-only")

        m.setattr(release_storage.os, "unlink", fail)
        with pytest.raises(PermissionError):
            remove()
    assert call("release-info")["pending"] and path.exists()
    assert execute("notifications", {})["items"][0]["kind"] == "pending"
    assert not remove()["pending"] and not path.exists()


def test_legacy_and_scope(source, tmp_path, monkeypatch):
    create()
    transact(lambda s: s.db.execute("DELETE FROM records WHERE kind='life'"), True)
    assert call("release-info")["status"] == "pinned"
    assert call("delete-plan")["blocked"]
    assert "storage" not in execute("release-info", dict(release="train@r1"), web=True)
    with pytest.raises(ValueError):
        execute(
            "release-export",
            dict(release="train@r1", out=str(tmp_path / "x")),
            web=True,
        )
    with pytest.raises(ValueError):
        create("bad", window=dict(start_s=8, end_s=2))
    with pytest.raises(ValueError):
        create("cross", ["ssh:raw@r1"])
    # Simulate a mounted dataset without requiring mounting privileges.
    old = Path.stat

    def other(p, *a, **kw):
        st = old(p, *a, **kw)
        if p == tmp_path / "source":
            fields = list(st)
            fields[2] += 1
            return os.stat_result(fields)
        return st

    monkeypatch.setattr(Path, "stat", other)
    with pytest.raises(ValueError, match="same machine"):
        transact(lambda s: release_storage.placement(s, ["raw@r1"]))


def test_clip_dynamic_sidecar_and_labels(tmp_path, monkeypatch):
    from robotops.camera import calibration

    monkeypatch.setattr(util, "STATE", tmp_path / "state")
    p = tmp_path / "recording"
    p.mkdir()
    poses = np.repeat(np.eye(4)[None], 4, axis=0)
    poses[:, 0, 3] = np.arange(4)
    np.save(p / "rgb.npy", np.zeros((4, 2, 2, 3), dtype=np.uint8))
    util.write(
        p / "streams.json",
        dict(
            version=1,
            timeline=dict(values=[0, 1, 2, 3]),
            streams=[
                dict(
                    type="image",
                    name="rgb",
                    file="rgb.npy",
                    calibration=dict(model="360", T_world_camera=poses.tolist()),
                ),
                dict(
                    type="text",
                    name="caption",
                    values=["outside", "first", "second", "end"],
                ),
            ],
        ),
    )
    row = execute("register", dict(dataset="raw", title="Raw", path=str(p)))
    eid = next(iter(row["episodes"]))
    create(window=dict(start_s=1, end_s=3))
    ep = transact(lambda s: s.open("train@r1", eid)[0])
    assert ep.streams["caption"].preview()["rows"] == ["first", "second"]
    assert [v[3] for v in calibration(ep)["items"][0]["poses"]] == [1, 2]
    with ZipFile(call("materialize")["path"]) as z:
        assert b"outside" not in b"".join(z.read(name) for name in z.namelist())


def test_browse_uses_visible_release_after_delete(source):
    from robotops import machines

    create()
    create(previous=1)

    def heads():
        result = machines.execute("browse", dict(kind="dataset"))
        return [r["release"] for r in result["items"]]

    assert heads() == ["raw@r1", "train@r2"]
    remove("train@r2")
    assert heads() == ["raw@r1", "train@r1"]
    remove()
    assert heads() == ["raw@r1"]


def test_stale_input_after_delete(source, tmp_path):
    create()
    remove()
    (tmp_path / "source" / "trial.npz").write_bytes(b"changed")
    with pytest.raises(ValueError, match="mismatch"):
        call("recreate", previous=1)
    assert call("release-info")["status"] == "deleted"


def test_policy_and_alerts(source, tmp_path, monkeypatch):
    execute("set-defaults", dict(days=17, agent_days=3))
    create()
    assert call("release-info")["days"] == 17
    from types import SimpleNamespace

    monkeypatch.setattr(
        lifecycle.shutil, "disk_usage", lambda path: SimpleNamespace(total=100, free=1)
    )
    assert execute("notifications", {})["items"][0]["kind"] == "low-space"
    with pytest.raises(ValueError, match="Insufficient"):
        call("materialize")
    assert not list(tmp_path.rglob("*.zip"))
