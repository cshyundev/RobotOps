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
