"""Equivalent standalone datasets should give the same clocks and cameras."""

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from robotops import load_dataset, validate
from robotops.data import Source, load
from robotops.report import _row_axis
from robotops.signals import export_signals


def parquet(path, **fields):
    columns = {}
    for name, values in fields.items():
        kind = pa.from_numpy_dtype(values.dtype)
        for size in reversed(values.shape[1:]):
            kind = pa.list_(kind, size)
        columns[name] = pa.array(values.tolist(), kind)
    pq.write_table(pa.table(columns), path, row_group_size=2)


@pytest.mark.parametrize("key", ["timestamp", "t", "t_s", "time", None])
@pytest.mark.parametrize("column", [True, False])
def test_same_local_axes_and_camera_as_npz(tmp_path, key, column):
    n = 5
    rgb = np.arange(n * 2 * 4 * 3, dtype=np.uint8).reshape(n, 2, 4, 3)
    fields = dict(rgb=rgb, frame_index=np.arange(n), confidence=np.ones(n))
    if key:
        t = np.arange(n, dtype=np.uint64) + 2**61
        fields[key] = t[:, None] if column else t
    raw = tmp_path / "a.npz"
    np.savez(raw, **fields)
    other = tmp_path / "b.parquet"
    parquet(other, **fields)
    a, b = (load_dataset(p)[0] for p in (raw, other))
    assert list(b.cameras) == ["rgb"]
    assert set(b.arrays) == set(a.arrays)
    assert b.clock == a.clock == ("recorded" if key else "index")
    np.testing.assert_array_equal(a.t, b.t, strict=True)
    np.testing.assert_array_equal(np.asarray(b.frame(2)), rgb[2])
    assert _row_axis(a, validate(a)) == _row_axis(b, validate(b))
    assert validate(a) == validate(b)
    exported = tmp_path / "export"
    export_signals(b, exported)
    restored = load_dataset(exported / "signals.npz")[0]
    assert "rgb" not in restored.arrays
    np.testing.assert_array_equal(restored.t, a.t, strict=True)


def test_local_parquet_mixed_cameras_and_alias_priority(tmp_path):
    p = tmp_path / "video.parquet"
    movie = p.with_suffix(".mp4")
    movie.touch()
    video = np.zeros((3, 2, 2, 3), np.uint8)
    parquet(p, video=video, time=np.arange(3), t=np.arange(3) + 1, t_s=np.arange(3) + 2)
    e = load_dataset(p)[0]
    assert e.clock == "recorded"
    np.testing.assert_array_equal(e.t, np.arange(3) + 1)
    np.testing.assert_array_equal(e.cameras["video"], video)
    assert e.cameras["video.mp4"] == movie


def test_aliases_only_apply_to_plain_files(tmp_path):
    p = tmp_path / "ep.parquet"
    parquet(p, t=np.arange(4) + 20, time=np.arange(4))
    e = load(Source("other", "LeRobot", "episode", p))
    assert e.clock == "index"
    np.testing.assert_array_equal(e.t, np.arange(4))


@pytest.mark.parametrize("ext", ["npz", "parquet"])
@pytest.mark.parametrize("shape", [(6,), (6, 1), (6, 1, 1), (6, 1, 1, 1), (6, 2)])
def test_frame_index_shape_and_axis_agree(tmp_path, ext, shape):
    p = tmp_path / f"data.{ext}"
    fields = dict(
        timestamp=np.arange(6),
        frame_index=np.zeros(shape, dtype=np.int32)
        + np.arange(6).reshape((6,) + (1,) * (len(shape) - 1)),
    )
    (np.savez if ext == "npz" else parquet)(p, **fields)
    e = load_dataset(p)[0]
    checks = validate(e)
    row = next(c for c in checks if c["key"] == "frame_index")
    expected = shape in ((6,), (6, 1))
    assert row["status"] == ("PASS" if expected else "FAIL")
    assert (_row_axis(e, checks) is not None) == expected
