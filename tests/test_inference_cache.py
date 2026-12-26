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
