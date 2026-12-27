"""Exercise the same OpenCV worker used in installed jobs."""

import io
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from robotops import frames
from robotops.data import Episode, Source
from robotops.hub import Hub
from robotops.motion import frames as rgb_frames
from robotops.motion import write_results


def episode():
    return Episode(
        Source("clip", "Local", "clip", Path("clip.npz")),
        np.arange(5.0),
        "index",
        cameras={
            "rgb": np.random.default_rng(170).integers(
                0, 256, (5, 36, 48, 3), dtype=np.uint8
            )
        },
    )


@pytest.mark.parametrize("limit", [0, 36 * 48 * 3 * 2, 36 * 48 * 3 * 5])
def test_input_order_and_cleanup(tmp_path, monkeypatch, limit):
    ep = episode()
    monkeypatch.setattr(frames, "RGB_MEMORY_LIMIT", limit)
    order = [3, 1, 4, 1, 0]
    with frames.FrameStore(tmp_path) as store:
        store.read(ep, order, "rgb")
        assert store.nbytes == 36 * 48 * 3 * 5
        assert store.spilled == (limit < store.nbytes)
        for i, im in zip(order, store, strict=True):
            assert im.tobytes() == ep.frame(i, "rgb").tobytes()
        assert [im.tobytes() for im in store[::-2]] == [
            ep.frame(i).tobytes() for i in order[::-2]
        ]
        assert store[-1].tobytes() == ep.frame(0).tobytes()
        if store.spilled:
            handle = store._file
    if store.spilled:
        assert handle.closed
    assert not list(tmp_path.iterdir())


def test_close_on_error(tmp_path, monkeypatch):
    monkeypatch.setattr(frames, "RGB_MEMORY_LIMIT", 0)
    with pytest.raises(IndexError):
        with frames.FrameStore(tmp_path) as store:
            store.read(episode(), [2, 50], "rgb")
    assert store._file.closed
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("task", ["flow", "track", "segment"])
def test_disk_and_memory_same_predictions(tmp_path, monkeypatch, task):
    ep = episode()
    hub = Hub("cpu", tmp_path)
    kw = (
        dict(box=[2, 3, 34, 27], foreground_disks=[[16, 16, 4]] * 5)
        if task == "segment"
        else {}
    )
    monkeypatch.setattr(frames, "RGB_MEMORY_LIMIT", 0)
    with frames.FrameStore(tmp_path) as store:
        store.read(ep, range(5), "rgb")
        result = hub.run(task, store, mmap_output=True, **kw)
        assert isinstance(result, np.memmap) and not hub.last["cache_hit"]
        info = hub.last
        second = hub.run(task, [ep.frame(i) for i in range(5)], **kw)
        assert info["digest"] == hub.last["digest"] and hub.last["cache_hit"]
        assert not isinstance(second, np.memmap)
        np.testing.assert_array_equal(second, result)
        if task == "flow":
            for j in range(4):
                pair = hub.run(task, store[j : j + 2])
                np.testing.assert_array_equal(result[j], pair[0])
        if task == "segment":
            assert result[:, 16, 16].all()


def test_invalid_worker_does_not_publish(tmp_path):
    hub = Hub("cpu", tmp_path)
    with pytest.raises(RuntimeError, match="No corners"):
        hub.run("track", [Image.new("RGB", (32, 32))] * 10)
    assert all(p.suffix == ".lock" for p in (tmp_path / "track").iterdir())


def test_short_or_inconsistent_stream():
    with pytest.raises(ValueError, match="Incomplete RGB"):
        list(rgb_frames(io.BytesIO(b"x" * 11), 2, 2, 1))
    with pytest.raises(ValueError, match="count"):
        write_results(io.BytesIO(), [np.zeros((2, 2))], 2)
    with pytest.raises(ValueError, match="Inconsistent"):
        write_results(io.BytesIO(), [np.ones((2, 2)), np.ones((2, 3))], 2)
    with pytest.raises(ValueError, match="Non-finite"):
        write_results(io.BytesIO(), [np.array([np.nan])], 1)


def test_large_array_scans_each_row_without_losing_tail(tmp_path):
    from robotops.arrays import finite, samples

    path = tmp_path / "large.npy"
    data = np.lib.format.open_memmap(
        path, mode="w+", dtype="float32", shape=(10, 1024, 1024)
    )
    for i in range(len(data)):
        data[i] = i
    data.flush()
    x = np.load(path, mmap_mode="r")
    assert finite(x)
    assert [part[0, 0] for part in samples(x)] == list(range(10))
    data[-1, -1, -1] = np.inf
    data.flush()
    assert not finite(x)


def test_spill_identity_and_truncation(tmp_path, monkeypatch):
    from robotops.inputs import capture

    monkeypatch.setattr(frames, "RGB_MEMORY_LIMIT", 0)
    ep = episode()
    order = [3, 1, 4, 1, 0]
    expected = capture(ep, "rgb", order)
    with frames.FrameStore(tmp_path) as store:
        store.read(ep, order, "rgb")
        assert capture(ep, "rgb", order, images=store) == expected
        store._file.truncate(store.nbytes - 1)
        with pytest.raises(ValueError, match="Truncated"):
            capture(ep, "rgb", order, images=store)
