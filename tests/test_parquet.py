import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from robotops import load_dataset, validate
from robotops.data import table
from robotops.signals import export_signals


def scene(tmp_path, **fields):
    path = tmp_path / "trajectory.parquet"
    pq.write_table(
        pa.table({"timestamp": [0.0, 0.1, 0.2], **fields}), path, row_group_size=1
    )
    return path


@pytest.mark.parametrize(
    "key,values,bad",
    [
        ("valid.frame", [True, False, None], 2),
        ("score_confidence", [0.5, None, 0.8], 1),
        ("frame_index", [0, 1, None], 2),
        ("timestamp", [None, 0.1, 0.2], 0),
        ("arm", [[1, 2], None, [3, 4]], 1),
        ("arm", [[1, 2], [3, 4], [5, None]], 2),
        ("arm", [[[1, 2], [1, 2]], [[1, 2], [None, 4]], [[5, 6], [7, 8]]], 1),
        ("score", pa.nulls(3, pa.float32()), 0),
        ("vec", [[1.0, 2.0], [0.0], [1.0, 3.0]], 1),
        ("vec", [[[1], [2]], [[1], [2]], [[2], [3, 4]]], 2),
    ],
)
def test_bad_numeric_column_names_field_and_first_affected_row(
    tmp_path, key, values, bad
):
    path = scene(tmp_path, **{key: values})
    with pytest.raises(ValueError, match=rf"{key}.*row {bad}"):
        load_dataset(path)[0]


@pytest.mark.parametrize("values", [["a", "b", "c"], pa.nulls(3)])
def test_reserved_parquet_frame_index_must_be_numeric(tmp_path, values):
    with pytest.raises(ValueError, match="frame_index"):
        load_dataset(scene(tmp_path, frame_index=values))[0]


def test_nested_arrays_and_large_unsigned_indices_round_trip(tmp_path):
    expected = {
        "frame_index": np.array([2**63 - 1, 2**63, 2**63 + 1], dtype=np.uint64),
        "score": np.arange(3, dtype=np.float32),
        "state": np.arange(12, dtype=np.float32).reshape(3, 2, 2),
        "action": np.arange(6, dtype=np.int16).reshape(3, 2),
        "valid.frame": np.array([True, False, True]),
    }
    path = scene(
        tmp_path,
        **{
            **{k: v for k, v in expected.items() if v.ndim == 1},
            "state": pa.array(
                expected["state"].tolist(), pa.list_(pa.list_(pa.float32(), 2))
            ),
            "action": pa.array(expected["action"].tolist(), pa.large_list(pa.int16())),
            "instructions": ["open", None, "close"],
            "tags": [["one"], [], ["a", "b"]],
        },
    )
    e = load_dataset(path)[0]
    assert set(e.arrays) == {"timestamp", *expected}
    checks = {r["key"]: r for r in validate(e)}
    assert checks["frame_index"]["status"] == "PASS"
    assert checks["valid.frame"]["frames"] == [1]
    out = tmp_path / "exported"
    export_signals(e, out)
    restored = load_dataset(out / "signals.npz")[0]
    for k, v in expected.items():
        np.testing.assert_array_equal(e.arrays[k], v, strict=True)
        np.testing.assert_array_equal(restored.arrays[k], v, strict=True)


def test_episode_filter_precedes_shape_and_null_checks(tmp_path):
    path = scene(
        tmp_path, episode_index=[0, 1, 1], arm=[[None], [1.0, 2.0], [3.0, 4.0]]
    )
    assert table(path, ep=1)["arm"].shape == (2, 2)
    with pytest.raises(ValueError, match=r"arm.*row 0"):
        table(path, ep=0)


def test_nonfinite_is_reported_by_finite_check(tmp_path):
    path = scene(tmp_path, score=pa.array([0.3, float("nan"), 0.5], type=pa.float32()))
    checks = {r["key"]: r for r in validate(load_dataset(path)[0])}
    assert checks["finite"]["frames"] == [1]
