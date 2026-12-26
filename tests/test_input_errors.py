import zipfile

import h5py
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import zarr

from robotops import load_dataset, validate


@pytest.fixture(params=["npz", "h5", "zarr", "parquet"])
def timestamp_log(tmp_path, request):
    def save(t):
        path = tmp_path / ("example." + request.param)
        fields = dict(timestamp=t, grip=np.arange(3))
        if request.param == "npz":
            np.savez(path, **fields)
        elif request.param == "h5":
            with h5py.File(path, "w") as f:
                for k, arr in fields.items():
                    f[k] = arr
        elif request.param == "zarr":
            group = zarr.open_group(str(path), mode="w")
            for k, arr in fields.items():
                group[k] = arr
        else:
            pq.write_table(pa.table({k: v.tolist() for k, v in fields.items()}), path)
        return load_dataset(path)[0]

    return save


def test_column_timestamp_is_not_lost(timestamp_log):
    e = timestamp_log(np.array([[0.0], [0.2], [0.1]]))
    assert e.clock == "recorded" and e.t.shape == (3,)
    assert e.arrays["timestamp"].shape == (3, 1)
    assert next(row for row in validate(e) if row["key"] == "clock")["frames"] == [2]


@pytest.mark.parametrize(
    "t", [np.zeros((3, 2)), np.array([True, False, True]), np.array([b"a", b"b", b"c"])]
)
def test_invalid_timestamp_never_falls_back_to_index(timestamp_log, t):
    with pytest.raises(ValueError, match="timestamp"):
        timestamp_log(t)


@pytest.mark.parametrize(
    "case", ["truncated", "not_an_archive", "duplicate", "non_array"]
)
def test_invalid_npz(tmp_path, case):
    path = tmp_path / "file.npz"
    np.savez(path, grip=np.arange(3))
    if case == "truncated":
        path.write_bytes(path.read_bytes()[:-10])
    if case == "not_an_archive":
        with path.open("wb") as f:
            np.save(f, np.arange(3))
    if case == "duplicate":
        with zipfile.ZipFile(path, "a") as z, pytest.warns(UserWarning):
            z.writestr("grip.npy", z.read("grip.npy"))
    if case == "non_array":
        with zipfile.ZipFile(path, "a") as z:
            z.writestr("other.npy", b"not a numpy array")
    with pytest.raises(ValueError, match="NPZ"):
        load_dataset(path)[0]


def test_partial_hand_data_does_not_select_egodex(tmp_path):
    p = tmp_path / "pose.h5"
    with h5py.File(p, "w") as f:
        f["transforms/leftHand"] = np.repeat(np.eye(4)[None], 3, axis=0)
        f["timestamp"] = np.arange(3) * 0.02
    e = load_dataset(p)[0]
    assert e.clock == "recorded" and "transforms/leftHand" in e.arrays and not e.cameras


def test_mp4_pair_does_not_replace_embedded_camera(tmp_path):
    p = tmp_path / "scene.npz"
    np.savez(p, video=np.zeros((3, 4, 6, 3), np.uint8))
    p.with_suffix(".mp4").touch()
    e = load_dataset(p)[0]
    assert e.frame(1, "video").size == (6, 4)
    assert e.cameras["video.mp4"] == p.with_suffix(".mp4")
