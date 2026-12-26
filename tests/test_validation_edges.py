from pathlib import Path

import numpy as np
import pytest

from robotops import Episode, validate
from robotops.checks import windows
from robotops.data import Source


def episode(**arrays):
    return Episode(
        Source("ex", "local", "example", Path("x.npz")),
        np.arange(3) * 0.1,
        "recorded",
        arrays,
    )


def result(e):
    return {c["key"]: c for c in validate(e)}


def test_unsigned_clock_and_frame_counter_wrap():
    e = episode(frame_index=np.asarray([254, 255, 0], dtype=np.uint8))
    e.t = np.asarray([250, 255, 2], dtype=np.uint8)
    r = result(e)
    assert r["clock"]["frames"] == [2]
    assert r["frame_index"]["frames"] == [2]


def test_vector_flags_report_rows():
    e = episode(
        hand_confidence=np.array([[1.0, 1.0], [1.0, 0.2], [0.1, 0.2]]),
        **{"valid.frame": np.array([[1, 1], [0, 0], [1, 1]])},
    )
    r = result(e)
    assert r["hand_confidence"]["frames"] == [1, 2]
    assert r["valid.frame"]["frames"] == [1]


def test_bad_rotation_nonfinite():
    pose = np.repeat(np.eye(4)[None], 3, axis=0)
    pose[1, 3, 1] = np.nan
    e = episode(
        pose=pose, quat=np.array([[1, 0, 0, 0], [np.nan, 0, 0, 0], [0, 0, 0, 1]])
    )
    r = result(e)
    assert r["SE3.pose"]["frames"] == [1] and r["quat.quat"]["frames"] == [1]


def test_annotation_nonfinite():
    e = episode()
    e.labels = [dict(start_ms=0, end_ms=np.nan)]
    assert result(e)["annotation.bounds"]["status"] == "FAIL"


def test_annotation_no_time():
    e = episode()
    e.clock = "index"
    e.labels = [dict(start_ms=0, end_ms=1)]
    assert result(e)["annotation.bounds"]["status"] == "SKIP"


def test_short_ambiguity_column():
    assert (
        result(episode(**{"qc.pose_ambiguous": np.ones(2)}))["rows"]["status"] == "FAIL"
    )


@pytest.mark.parametrize(
    "t,mask,h",
    [
        ([0.0, 1.0, 2.0], [True], 1.0),
        ([0.0, 1.0, 2.0], [True, True, False], np.nan),
        ([0.0, 1.0, np.inf], [True, True, False], 1.0),
        ([0.0, 1.0, 2.0], [True, True, np.nan], 1.0),
    ],
)
def test_invalid_windows(t, mask, h):
    with pytest.raises(ValueError):
        windows(np.array(t), mask, h)


def test_viewer_keeps_well_formed_labels():
    import json

    from robotops.viewer import payload

    e = episode()
    e.labels = [
        {"start_ms": 10, "end_ms": float("nan")},
        {"label": "ok", "start_ms": 10, "end_ms": 100},
        {},
    ]
    view = payload(e)
    json.dumps(view, allow_nan=False)
    assert len(view["labels"]) == 1 and view["labels"][0]["label"] == "ok"
    assert any(
        c["key"] == "annotation.bounds" and c["status"] == "FAIL"
        for c in view["checks"]
    )


def test_nanosecond_scale_windows():
    t = np.arange(4) * 1.0e-9
    assert windows(t, [1, 0, 1, 1], 1.0e-9).tolist() == [False, False, True]


def test_half_precision_rotation_and_quaternion_checks():
    rotations = np.repeat(np.eye(3, dtype=np.float16)[None], 3, axis=0)
    rotations[1, 2, 2] = -1
    quats = np.zeros((3, 4), dtype=np.float16)
    quats[:, 0] = 1
    quats[2, :] = 0
    r = result(episode(R=rotations, quat=quats))
    assert r["SO3.R"]["frames"] == [1]
    assert r["quat.quat"]["frames"] == [2]


def test_integer_rotation_and_minimum_signed_offset():
    m = np.repeat(np.eye(3, dtype=np.int8)[None], 3, axis=0)
    m[1] = [[1, 16, 0], [0, 1, 16], [0, 0, 1]]
    r = result(episode(R=m, camera_offset_ms=np.array([-128, 0, 21], dtype=np.int8)))
    assert r["SO3.R"]["frames"] == [1]
    assert r["camera_offset_ms"]["frames"] == [0, 2]


def test_high_precision_recorded_integer_times():
    e = episode()
    e.t = np.array([2**63 + 1, 2**63 + 2, 2**63 + 3], np.uint64)
    r = result(e)
    assert r["clock"]["status"] == "PASS"
    assert r["interval"]["status"] == "PASS"
    e.t[-1] = e.t[-2]
    assert result(e)["clock"]["frames"] == [2]


@pytest.mark.parametrize("counter", [[0.2, 1.2, 2.2], [-1, 0, 1], [False, True, True]])
def test_invalid_frame_numbers(counter):
    assert (
        0 in result(episode(frame_index=np.asarray(counter)))["frame_index"]["frames"]
    )


def test_wide_viewer_time_axis_and_integer_samples():
    import json

    from robotops.viewer import payload

    start = 2**63 + 4
    times = np.array([start, start + 1, start + 2], np.uint64)
    e = episode(
        frame_index=times, ordinary=np.arange(3), tiny=np.array([0.0, 39e-9, 1e-12])
    )
    e.t = times
    e.labels = [
        dict(start_ms=(start + 1) * 1000, end_ms=(start + 2) * 1000, label="move")
    ]
    view = payload(e)
    json.dumps(view, allow_nan=False)
    assert view["time_origin"] == str(start)
    assert view["t"] == [0, 1, 2]
    assert view["labels"] == [dict(start_ms=1000, end_ms=2000, label="move")]
    assert view["exact_integers"] == {"frame_index": [[str(int(x))] for x in times]}
    assert view["signals"]["tiny"][1][0] == 39e-9
    np.testing.assert_array_equal(e.t, times)
    assert result(e)["annotation.bounds"]["status"] == "PASS"
    e.labels[0]["end_ms"] = (start + 4) * 1000
    assert result(e)["annotation.bounds"]["frames"] == [1]


def test_viewer_clock_does_not_drop_subnanosecond_steps():
    from robotops.viewer import payload

    e = episode()
    e.t = np.array([0.0, 4e-10, 8e-10])
    assert payload(e)["t"] == e.t.tolist()
    e.t = np.array([1.1, 1.1 + 1e-10, 1.1 + 2e-10])
    assert payload(e)["t"] == e.t.tolist()
