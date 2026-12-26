from pathlib import Path

import numpy as np
import pytest

from robotops.data import Episode, Source, load
from robotops.signals import MARKER, export_signals


def sample(clock):
    labels = [dict(label="집기", start_ms=0, end_ms=250)]
    values = {
        k: np.arange(3)
        for k in (
            "timestamp",
            "t_s",
            "row_number",
            "__signal_1",
            MARKER,
            "x/y",
            "file",
            "allow_pickle",
            "a.npy",
        )
    }
    values["tcp"] = np.zeros((3, 3), dtype="f4")
    return Episode(
        Source("old", "Test", "old", Path("missing")),
        np.arange(3) * 0.125,
        clock,
        values,
        labels=labels,
        meta={"sidecar": "unsafe", "derived": "unsafe"},
    )


@pytest.mark.parametrize(
    "clock", ["recorded", "capture", "index", "derived", "nominal"]
)
def test_roundtrip(tmp_path, clock):
    e = sample(clock)
    out = tmp_path / "out"
    export_signals(e, out)
    s = load(Source("copy", "Local", "copy", out / "signals.npz"))
    np.testing.assert_array_equal(e.t, s.t)
    assert s.labels == e.labels and s.clock == clock and not s.cameras
    assert "tcp" in s.paths and s.arrays.keys() == e.arrays.keys()
    assert s.meta["sidecar"] == str(out / "metadata.json") and "derived" not in s.meta
    for k, v in e.arrays.items():
        np.testing.assert_array_equal(v, s.arrays[k], strict=True)
    with pytest.raises(FileExistsError):
        export_signals(e, out)


def test_mismatched_metadata(tmp_path):
    out = tmp_path / "out"
    export_signals(sample("recorded"), out)
    meta = out / "metadata.json"
    meta.write_text("{}")
    for _ in range(2):
        with pytest.raises(ValueError, match="metadata.json"):
            load(Source("copy", "Local", "copy", out / "signals.npz"))
        meta.unlink(missing_ok=True)


def test_export_error_leaves_no_partial_result(tmp_path):
    e = sample("capture")
    e.meta["x"] = float("nan")
    with pytest.raises(ValueError):
        export_signals(e, tmp_path / "out")
    assert not list(tmp_path.iterdir())
