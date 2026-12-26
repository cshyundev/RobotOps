import fcntl
from pathlib import Path

import numpy as np
import pytest

from robotops import review, search
from robotops.data import Source
from robotops.util import read


@pytest.fixture
def scene(tmp_path, monkeypatch):
    monkeypatch.setenv("ROBOTOPS_REPORTS", str(tmp_path))
    monkeypatch.setattr(search, "STATE", tmp_path / "state", raising=False)
    monkeypatch.setattr(search, "snapshot", lambda *a: Path("local"), raising=False)
    rows = {}
    for i, k in enumerate(("a", "b", "c")):
        f = tmp_path / (k + ".npz")
        np.savez(f, t=np.arange(4), rgb=np.full((4, 8, 8, 3), i, np.uint8))
        rows[k] = Source(k, "Local", k, f)
    monkeypatch.setattr(search, "catalog", lambda: rows)
    calls = []

    class Mock:
        def __init__(self, device):
            self.device = "cpu"

        def run(self, task, ims, **kw):
            calls.append(len(ims))
            self.last = dict(device="cpu", revision="local")
            return np.array([[1.0, im.getpixel((0, 0))[0]] for im in ims])

        def unload(self):
            pass

    monkeypatch.setattr(search, "Hub", Mock)
    return tmp_path / "Search", rows, calls


def test_incremental(scene):
    folder, rows, calls = scene
    info = search.search_index(folder, 2)
    assert info["frames"] == 6
    search.search_index(folder, 2)
    assert len(calls) == 3
    np.savez(rows["b"].path, t=np.arange(5), rgb=np.zeros((5, 8, 8, 3), np.uint8))
    assert search.search_index(folder, 2)["reused"] == 2
    assert len(calls) == 4
    assert search.search_index(folder, 1)["reused"] == 0
    assert search.search_index(folder, 1, force=True)["reused"] == 0
    assert len(calls) == 10


def test_keep_good_index_on_failure(scene):
    folder, rows, _ = scene
    search.search_index(folder)
    original = {
        k: (folder / k).read_bytes()
        for k in ("index.html", "frames.json", "embeddings.npy")
    }
    rows["b"].path.unlink()
    with pytest.raises(RuntimeError):
        search.search_index(folder)
    assert all((folder / k).read_bytes() == v for k, v in original.items())
    assert search.search_index(folder, allow_partial=True)["episodes"] == 2
    assert read(folder / "frames.json")["errors"][0]["id"] == "b"


def test_detect_matrix_swap(scene):
    folder, rows, _ = scene
    search.search_index(folder, 1)
    np.save(folder / "embeddings.npy", np.eye(3))
    with pytest.raises(ValueError):
        review.neighbors(rows, "a", 1)


def test_index_lock_and_explicit_subset(scene):
    folder, rows, _ = scene
    folder.mkdir()
    with (folder / ".index.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with pytest.raises(RuntimeError):
            search.search_index(folder)
    with pytest.raises(ValueError):
        search.search_index(folder, ids=["nonexistent"])
    assert search.search_index(folder, ids=["b", "c"])["episodes"] == 2
    assert [x["id"] for x in review.neighbors(rows, "b", 1)["results"]] == ["c"]


def test_corrupted_checkpoint_recomputes_only_one(scene, tmp_path):
    folder, rows, calls = scene
    search.search_index(folder, 1)
    next((tmp_path / "state/search-cache").glob("*.json")).write_bytes(b"{")
    assert search.search_index(folder, 1)["reused"] == 2
    assert len(calls) == 4
    manifest = read(folder / "frames.json")
    from robotops.util import write

    manifest["rows"].reverse()
    write(folder / "frames.json", manifest)
    with pytest.raises(ValueError):
        review.neighbors(rows, "a", 0)
