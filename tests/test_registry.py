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
