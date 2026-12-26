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
