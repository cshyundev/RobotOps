from pathlib import Path

import numpy as np
import pytest

from robotops.hub import Hub
from robotops.util import read, sha, write


@pytest.mark.parametrize("damage", ["truncated", "nan", "silent", "sidecar", "absent"])
def test_damage_recomputes(tmp_path, damage):
    h = Hub("cpu", tmp_path)
    ims = [
        np.random.default_rng(i).integers(0, 255, (25, 25, 3), np.uint8)
        for i in range(2)
    ]
    first = h.run("flow", ims)
    f = Path(h.last["file"])
    meta = f.with_suffix(".json")
    if damage == "truncated":
        f.write_bytes(b"cut")
    elif damage == "nan":
        np.save(f, np.full_like(first, np.nan))
        write(meta, {**read(meta), "sha256": sha(f)})
    elif damage == "silent":
        np.save(f, first + 1)
    elif damage == "sidecar":
        meta.write_bytes(b"not-json")
    elif damage == "absent":
        meta.unlink()
    np.testing.assert_array_equal(first, h.run("flow", ims))
    assert h.last["cache_recovered"] and not h.last["cache_hit"]
    np.testing.assert_array_equal(first, h.run("flow", ims))
    assert h.last["cache_hit"] and not h.last["cache_recovered"]


def test_box_checks(tmp_path):
    h = Hub("cpu", tmp_path)
    im = np.zeros((16, 16, 3), np.uint8)
    for box in (None, [0, 0, 16, 16], [-1, 0, 3, 3], [2, 2, 19, 4]):
        with pytest.raises(ValueError):
            h.run("segment", im, box=box)
    with pytest.raises(ValueError):
        h.run("track", [im, im[:4]])


def test_foreground_disks_invalidate_only_segmentation(tmp_path):
    h = Hub("cpu", tmp_path)
    im = np.random.default_rng(11).integers(0, 255, (32, 48, 3), np.uint8)
    box = [5, 4, 30, 24]
    for prompt in ([], [[1, 1, 2]], [[12, 12, 0]], [[12, 12, 1.1]], [[12, 12]]):
        with pytest.raises(ValueError):
            h.run("segment", im, box=box, foreground_disks=prompt)

    def run(x):
        result = h.run("segment", im, box=box, foreground_disks=[[x, 12, 3]])
        assert result[0, 12, x] and not result[0, 0, 0]
        assert h.last["foreground_pixels"] == [int(result.sum())]
        return h.last["digest"]

    a = run(12)
    assert not h.last["cache_hit"]
    assert run(12) == a and h.last["cache_hit"]
    assert run(18) != a and not h.last["cache_hit"]


@pytest.mark.parametrize("axis,sign", [(0, 1), (1, 1), (0, -1), (1, -1)])
def test_tracking_exits_frame_permanently(tmp_path, axis, sign):
    source = np.random.default_rng(123).integers(0, 255, (90, 116, 3), np.uint8)
    offsets = [0, 2, 4, 6, 8, 10, 12, 14, 12, 10, 8, 6, 4, 2, 0]
    images = [np.roll(source, sign * k, axis=axis) for k in offsets]
    h = Hub("cpu", tmp_path)
    tracks = h.run("track", images)
    x, y, flag = tracks.transpose(2, 0, 1)
    valid = flag.astype(bool)
    assert not (valid & ((x < 0) | (y < 0) | (x >= 116) | (y >= 90))).any()
    assert not np.any(np.diff(flag, axis=0) > 0)
    assert 0 < valid[-1].sum() < valid[0].sum()
    assert h.last["valid_points"] == valid.sum(axis=1).tolist()
    np.testing.assert_array_equal(tracks, h.run("track", images))
    assert h.last["cache_hit"]


def simulated_model(tmp_path, monkeypatch):
    from types import SimpleNamespace

    import robotops.hub as hub_module

    torch = pytest.importorskip("torch")
    monkeypatch.setattr(
        hub_module, "snapshot", lambda *args: tmp_path / "fixed_revision"
    )
    monkeypatch.setattr(hub_module, "snapshot_digest", lambda path: "1" * 64)
    engine = Hub("cpu", tmp_path / "cache")
    monkeypatch.setattr(engine, "_init", lambda *a: None)
    engine.processor = lambda images, **kw: {
        "pixel_values": torch.tensor([float(im.getpixel((0, 0))[0]) for im in images])
    }
    calls = []

    def model(pixel_values):
        n = len(pixel_values)
        calls.append(n)
        if n > 2:
            raise RuntimeError("out of memory (simulated)")
        return SimpleNamespace(
            predicted_depth=(pixel_values + n / 10).reshape(-1, 1, 1)
        )

    engine.model = model
    return engine, [np.full((6, 6, 3), i, np.uint8) for i in range(5)], calls


def test_batch_identity_and_oom_trace(tmp_path, monkeypatch):
    engine, images, calls = simulated_model(tmp_path, monkeypatch)
    singles = engine.run("depth", images, batch=1)
    paired = engine.run("depth", images, batch=2)
    assert not np.array_equal(singles, paired)
    assert not engine.last["cache_hit"]
    assert engine.last["batch_sizes"] == [2, 2, 1]
    calls.clear()
    split = engine.run("depth", images, batch=5)
    assert calls == [5, 2, 3, 1, 2]
    assert (
        engine.last["batch_sizes"] == [2, 1, 2] and engine.last["batch_requested"] == 5
    )
    np.testing.assert_allclose(split.ravel(), [0.2, 1.2, 2.1, 3.2, 4.2])
    calls.clear()
    np.testing.assert_array_equal(split, engine.run("depth", images, batch=8))
    assert not calls and engine.last["cache_hit"]
    assert engine.last["batch_requested"] == 8 and engine.last["batch_sizes"] == [
        2,
        1,
        2,
    ]
    assert engine.last["batch_split"]
    side = Path(engine.last["file"]).with_suffix(".json")
    write(side, dict(read(side), batch_sizes=[5, 1]))
    engine.run("depth", images, batch=5)
    assert calls and engine.last["cache_recovered"]


def test_non_oom_and_single_fail_once(tmp_path, monkeypatch):
    engine, images, calls = simulated_model(tmp_path, monkeypatch)
    for error, n in [("bad model config", 4), ("out of memory", 1)]:

        def fail(pixel_values):
            calls.append(len(pixel_values))
            raise RuntimeError(error)

        engine.model = fail
        calls.clear()
        with pytest.raises(RuntimeError, match=error):
            engine.run("depth", images[:n], batch=n)
        assert calls == [n]
        assert not list(engine.cache.rglob("*.npy"))


def test_model_identity_changes_in_same_revision(tmp_path, monkeypatch):
    engine, images, calls = simulated_model(tmp_path, monkeypatch)
    engine.run("depth", images)
    assert engine.last["model_sha256"] == "1" * 64
    first = engine.last["digest"]
    monkeypatch.setattr("robotops.hub.snapshot_digest", lambda path: "2" * 64)
    calls.clear()
    with pytest.raises(ValueError, match="changed since planning"):
        engine.run("depth", images, expected_model="1" * 64)
    assert not calls
    engine.run("depth", images)
    assert calls and not engine.last["cache_hit"] and engine.last["digest"] != first
    assert engine.last["model_sha256"] == "2" * 64


def test_resize_library_identity_is_part_of_disk_cache(tmp_path, monkeypatch):
    engine, images, calls = simulated_model(tmp_path, monkeypatch)
    runtime = {"torch": "1", "transformers": "2", "Pillow": "3"}
    monkeypatch.setattr("robotops.hub.neural_runtime", lambda: dict(runtime))
    engine.run("depth", images)
    first = engine.last["digest"]
    runtime["Pillow"] = "4"
    engine.run("depth", images)
    assert engine.last["runtime"] == runtime
    assert engine.last["digest"] != first and not engine.last["cache_hit"]
    runtime["Pillow"] = "3"
    engine.run("depth", images)
    assert engine.last["digest"] == first and engine.last["cache_hit"]


def test_pipelined_batches_and_oom_retry(tmp_path, monkeypatch):
    import threading

    engine, images, calls = simulated_model(tmp_path, monkeypatch)
    expected = engine.run("depth", images, batch=3)
    calls.clear()
    engine.device = "mps"
    import torch

    monkeypatch.setattr(torch.mps, "empty_cache", lambda: None)
    threads = set()
    original = engine.processor

    class Input:
        def __init__(self, cpu):
            self.cpu = cpu

        def to(self, device):
            assert device == "mps"
            return self.cpu

    def processor(**kw):
        threads.add(threading.get_ident())
        return {"pixel_values": Input(original(**kw)["pixel_values"])}

    engine.processor = processor
    actual = engine.run("depth", images, batch=3)
    assert len(threads) == 1 and threading.get_ident() not in threads
    assert calls == [3, 1, 2, 2]
    assert engine.last["batch_sizes"] == [1, 2, 2]
    np.testing.assert_array_equal(expected, actual)
