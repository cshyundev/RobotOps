import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pytest

from robotops import catalog, registry


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(registry, "STATE", tmp_path / "state")
    import robotops.data as data

    for attr in ["W", "U", "STUDY", "BENCH"]:
        monkeypatch.setattr(data, attr, tmp_path / "no_data")
    folder = tmp_path / "demo"
    folder.mkdir()
    np.savez(folder / "b.npz", t=np.arange(3), xyz=np.zeros((3, 3)))
    return folder


def test_add_reorder_relocate_remove(isolated):
    registry.change("demo", isolated)
    np.savez(isolated / "a.npz", t=np.arange(4))
    new = catalog()
    assert new["demo-0"].title == "b.npz" and len(new) == 2
    target = isolated.rename(isolated.with_name("renamed"))
    info = []
    assert not catalog(diagnostics=info) and info[0]["status"] == "unavailable"
    registry.change("demo", target, replace=True)
    assert list(catalog()) == list(new)
    assert registry.change("demo")["files_deleted"] == 0 and (target / "b.npz").exists()
    assert not catalog()


def test_missing_source_isolated(isolated):
    registry.change("one", isolated / "b.npz")
    registry.change("group", isolated)
    np.savez(isolated / "z.npz", t=np.arange(4))
    (isolated / "b.npz").unlink()
    info = []
    result = catalog(diagnostics=info)
    assert [x["status"] for x in info] == ["unavailable", "partial"]
    assert len(result) == 1 and "group-0" not in result
    registry.change("one", isolated / "z.npz", replace=True)
    assert catalog()["one"].title == "z.npz"


def test_registration_collision(isolated):
    registry.change("group", isolated)
    with pytest.raises(ValueError):
        registry.change("group-0", isolated / "b.npz")
    assert len(catalog()) == 1
    unknown = isolated / "file.txt"
    unknown.touch()
    with pytest.raises(ValueError):
        registry.change("bad", unknown)


def test_simultaneous(isolated):
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda i: registry.change(f"s{i}", isolated / "b.npz"), range(8)))
    assert len(catalog()) == 8


def test_cli_external_workdir(isolated):
    root = Path(__file__).resolve().parents[1]
    env = {
        **os.environ,
        "ROBOTOPS_HOME": str(isolated / "state"),
        "ROBOTOPS_BENCH": str(isolated / "missing"),
        "ROBOTOPS_WORKSPACE": str(isolated / "missing"),
        "PYTHONPATH": str(root),
    }

    def call(*args, ok=True):
        result = subprocess.run(
            [sys.executable, "-m", "robotops.cli", *args],
            cwd=isolated,
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )
        assert (result.returncode == 0) == ok, result
        assert "Traceback" not in result.stderr
        return json.loads(result.stdout) if ok else result.stderr

    assert call("add", "x", "b.npz") == ["x"]
    assert call("sources")[0]["status"] == "ok"
    assert call("catalog")[0]["id"] == "x"
    assert "unknown episode" in call("check", "typo", ok=False).lower()
    assert not any(q["status"] == "FAIL" for q in call("check", "x"))
    assert call("remove", "x")["files_deleted"] == 0


def test_disappeared_episode_id_remains_reserved(isolated):
    registered = registry.change("cap", isolated)
    original = (registry.STATE / "sources.json").read_bytes()
    (isolated / "b.npz").rename(isolated / "replacement.npz")
    with pytest.raises(ValueError, match="Duplicate"):
        registry.change(registered[0], isolated / "replacement.npz")
    assert (registry.STATE / "sources.json").read_bytes() == original
    (isolated / "replacement.npz").rename(isolated / "b.npz")
    assert list(catalog()) == registered


def test_registration_plan_preserves_files_and_explains_changes(isolated):
    result = registry.change("cap", isolated, dry_run=True)
    assert result["ids"] == ["cap-0"] and result["added"] == ["cap-0"]
    assert not registry.STATE.exists()
    registry.change("cap", isolated)
    original = (registry.STATE / "sources.json").read_bytes()
    new = isolated.rename(isolated.with_name("new"))
    np.savez(new / "a.npz", t=np.arange(2))
    plan = registry.change("cap", new, replace=True, dry_run=True)
    assert plan["previous_status"] == "unavailable"
    assert plan["kept"] == ["cap-0"] and plan["added"] == [plan["ids"][0]]
    assert (registry.STATE / "sources.json").read_bytes() == original
    assert registry.change("cap", new, replace=True) == plan["ids"]
    remove = registry.change("cap", dry_run=True)
    assert set(remove["removed"]) == set(plan["ids"]) and remove["files_deleted"] == 0
    assert set(catalog()) == set(plan["ids"])


def test_skip_artifacts_and_nonfiles(isolated):
    (isolated / "._data.npz").write_text("metadata")
    (isolated / "temp.mp4").mkdir()
    (isolated / "orphan.h5").symlink_to("missing")
    (isolated / "fake.zarr").touch()
    (isolated / "data.zarr").mkdir()
    registry.change("demo", isolated)
    assert sorted(s.title for s in catalog().values()) == ["b.npz", "data.zarr"]


def test_duplicate_or_linked_sources_never_overwritten(isolated):
    registry.STATE.mkdir()
    cfg = registry.STATE / "sources.json"
    cfg.write_text('{"dup":"one","dup":"two"}')
    with pytest.raises(ValueError, match="Duplicate"):
        registry.change("demo", isolated)
    assert cfg.read_text() == '{"dup":"one","dup":"two"}'
    cfg.unlink()
    real = isolated / "registry.json"
    real.write_text("{}")
    cfg.symlink_to(real)
    assert not registry.registrations()
    with pytest.raises(ValueError, match="link"):
        registry.change("demo", isolated)
    assert cfg.is_symlink() and real.read_text() == "{}"


def test_invalid_pins_do_not_break_other_sources(isolated):
    path = str(isolated)
    diagnostics = []
    rows = catalog(
        custom={
            "bad": {"path": path, "files": {"b.npz": 123}},
            "good": str(isolated / "b.npz"),
        },
        diagnostics=diagnostics,
    )
    assert list(rows) == ["good"]
    assert diagnostics[0]["status"] == "unavailable"


@pytest.mark.parametrize("legacy", [True, False])
def test_missing_single_file_keeps_prior_alias(isolated, legacy):
    registry.STATE.mkdir()
    lost = str(isolated.parent / "offline.npz")
    cfg = {"demo-0": lost if legacy else {"path": lost}}
    (registry.STATE / "sources.json").write_text(json.dumps(cfg))
    with pytest.raises(ValueError, match="Duplicate"):
        registry.change("demo", isolated)
    assert registry.change("demo-0", dry_run=True)["removed"] == ["demo-0"]


def test_dry_run_and_commit_reject_same_collision(isolated):
    registry.change("demo", isolated)
    with pytest.raises(ValueError, match="Duplicate"):
        registry.change("demo-0", isolated / "b.npz", dry_run=True)


@pytest.mark.parametrize("group_first", [False, True])
@pytest.mark.parametrize("offline", [False, True])
def test_pinned_id_beats_newly_discovered_file(isolated, group_first, offline):
    import hashlib

    external = isolated.parent / "external.npz"
    np.savez(external, timestamp=np.arange(5))
    key = "lab-f" + hashlib.sha256(b"later.npz").hexdigest()[:14]
    pairs = [("lab", isolated), (key, external)]
    for name, folder in pairs if group_first else reversed(pairs):
        registry.change(name, folder)

    if offline:
        external = external.rename(isolated.parent / "moved.npz")
    np.savez(isolated / "later.npz", timestamp=np.arange(10))
    cfg = registry.STATE / "sources.json"
    original = cfg.read_bytes()
    details = []
    rows = catalog(diagnostics=details)
    assert rows["lab-0"].path.name == "b.npz"
    if offline:
        assert key not in rows
    else:
        assert rows[key].path == external
    group = next(d for d in details if d["name"] == "lab")
    assert group["status"] == "partial" and group["episodes"] == 1
    assert group["conflicts"] == [key]
    assert registry.change("lab", dry_run=True)["removed"] == ["lab-0"]
    plan = registry.change(key, external, replace=True, dry_run=True)
    assert plan["kept"] == [key]
    assert cfg.read_bytes() == original
    registry.change(key, external, replace=True)
    assert catalog()[key].path == external
    assert registry.change(key, dry_run=True)["reassigned"] == [key]
    registry.change(key)
    assert catalog()[key].path.name == "later.npz"


def test_two_pinned_claims_cannot_silently_choose_by_json_order(isolated):
    for names in (("one", "two"), ("two", "one")):
        cfg = {k: dict(path=str(isolated), files={"b.npz": "alias"}) for k in names}
        details = []
        assert not catalog(custom=cfg, diagnostics=details)
        assert all(
            d.get("conflicts") == ["alias"] and d["status"] == "unavailable"
            for d in details
        )


def test_ambiguous_builtin_keeps_sibling_visible(isolated):
    np.savez(isolated / "other.npz", t=np.arange(3))
    cfg = {
        "group": dict(
            path=str(isolated), files={"b.npz": "built-in", "other.npz": "good"}
        )
    }
    rows, details = registry.registered_rows(["built-in"], cfg)
    assert [x.id for x in rows] == ["good"]
    assert details[0]["conflicts"] == ["built-in"]


def test_disappeared_owner_preserved_when_new_id_is_only_available_row(isolated):
    import hashlib

    key = "demo-f" + hashlib.sha256(b"b.npz").hexdigest()[:14]
    cfg = {"demo": str(isolated), key: str(isolated.parent / "absent.npz")}
    details = []
    assert not catalog(custom=cfg, diagnostics=details)
    assert details[0]["episodes"] == 0 and details[0]["status"] == "unavailable"
    assert details[0]["conflicts"] == [key]


def test_missing_shard_conflict_is_an_issue_even_for_expected_subset(
    isolated, monkeypatch
):
    import pyarrow as pa
    import pyarrow.parquet as pq

    from robotops import doctor

    root = isolated.parent / "lerobot"
    meta = root / "meta"
    meta.mkdir(parents=True)
    (meta / "info.json").write_text(json.dumps(dict(features={}, total_episodes=4)))
    chunk = root / "data/chunk-000"
    chunk.mkdir(parents=True)
    for i in range(2):
        pq.write_table(
            pa.table({"timestamp": [0.0, 0.1]}), chunk / f"episode_{i:06}.parquet"
        )
        if not i:
            registry.change("lab", root)
            registry.change("lab-1", isolated / "b.npz")
    monkeypatch.setattr(doctor, "STATE", registry.STATE)
    result = doctor.doctor()
    assert "lab: Conflicting IDs: lab-1" in result["issues"]
    assert not result["ok"]
    group = next(s for s in result["sources"] if s["name"] == "lab")
    assert group["episodes"] == 1 and group["not_local"] == 2 and group["declared"] == 4
    assert group["conflicts"] == ["lab-1"]


def test_do_not_register_over_invalid_alias_map(isolated):
    registry.STATE.mkdir()
    cfg = registry.STATE / "sources.json"
    cfg.write_text(
        json.dumps({"broken": {"path": str(isolated), "files": {"b.npz": 4}}})
    )
    original = cfg.read_bytes()
    for preview in True, False:
        with pytest.raises(ValueError):
            registry.change("new", isolated, dry_run=preview)
    assert registry.change("broken", dry_run=True)["previous_status"] == "unavailable"
    assert cfg.read_bytes() == original


@pytest.mark.parametrize(
    "before,after",
    [
        ("file", "folder"),
        ("folder", "file"),
        ("file", "lerobot"),
        ("lerobot", "file"),
        ("lerobot", "folder"),
        ("folder", "lerobot"),
    ],
)
def test_changed_layout_needs_an_explicit_relocation(isolated, before, after):
    from robotops.util import write

    target = isolated.parent / "changed.npz"

    def make(kind):
        if kind == "file":
            np.savez(target, t=np.arange(3))
        elif kind == "folder":
            target.mkdir()
            np.savez(target / "child.npz", t=np.arange(4))
        else:
            write(target / "meta/info.json", dict(features={}, total_episodes=1))
            p = target / "data/chunk-000/episode_000000.parquet"
            p.parent.mkdir(parents=True)
            p.touch()

    make(before)
    registry.change("x", target)
    registry.change("other", isolated)
    old = target.rename(isolated.parent / "old.npz")
    make(after)
    cfg = registry.STATE / "sources.json"
    original = cfg.read_bytes()
    diagnostics = []
    assert list(catalog(diagnostics=diagnostics)) == ["other-0"]
    assert (
        diagnostics[0]["status"] == "unavailable"
        and "relocate" in diagnostics[0]["error"]
    )
    preview = registry.change("x", target, replace=True, dry_run=True)
    assert preview["previous_kind"] == before and preview["kind"] == after
    assert cfg.read_bytes() == original
    assert registry.change("x", target, replace=True) == preview["ids"]
    assert len(catalog()) == 2
    assert old.exists()


def test_legacy_relocate_keeps_hashed_names_and_persists_layout(isolated):
    from robotops.util import write

    write(registry.STATE / "sources.json", {"old": str(isolated)})
    original = list(catalog())
    new = isolated.rename(isolated.parent / "archive")
    assert registry.change("old", new, replace=True) == original
    assert registry.registrations()["old"]["files"] == {}
    assert list(catalog()) == original
