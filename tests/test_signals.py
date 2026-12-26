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


def rewrite(path, change):
    with np.load(path, allow_pickle=False) as z:
        arrays = dict(z)
    change(arrays)
    np.savez(path, **arrays)


@pytest.mark.parametrize("case", ["value", "dtype", "shape", "time", "marker"])
def test_silent_rewrite_is_detected(tmp_path, case):
    folder = tmp_path / "out"
    export_signals(sample("nominal"), folder)
    path = folder / "signals.npz"

    def change(a):
        if case == "value":
            a["tcp"][2, 1] = -0.0
        elif case == "dtype":
            a["tcp"] = a["tcp"].view("i4")
        elif case == "shape":
            a["tcp"] = a["tcp"].reshape(3, 1, 3)
        elif case == "time":
            a["t_s"][1] += 0.001
        else:
            del a[MARKER]

    rewrite(path, change)
    with pytest.raises(ValueError, match="marker" if case == "marker" else "integrity"):
        load(Source("copy", "Local", "copy", path))


def test_legacy_export_without_array_digests(tmp_path):
    from robotops.util import sha, write

    side = tmp_path / "metadata.json"
    write(
        side,
        dict(
            format="robotops.signals/1",
            axis="row_number",
            clock="index",
            id="old",
            channels={"q": "q"},
            cameras=[],
            meta={},
            labels=[],
        ),
    )
    path = tmp_path / "signals.npz"
    np.savez(
        path,
        row_number=np.arange(2),
        q=np.array([1, 2]),
        **{MARKER: np.frombuffer(bytes.fromhex(sha(side)), dtype=np.uint8)},
    )
    copy = load(Source("copy", "Local", "copy", path))
    np.testing.assert_array_equal(copy.arrays["q"], [1, 2])
    assert copy.clock == "index"


def test_digests_are_independent_of_strides_and_zip_compression(tmp_path):
    e = sample("capture")
    e.arrays.update(
        big_endian=np.arange(18, dtype=">u4").reshape(3, 6)[:, ::2],
        column_major=np.asfortranarray(np.arange(9).reshape(3, 3)),
        bools=np.array([False, True, False]),
        empty=np.empty((3, 0)),
        nonfinite=np.array([np.nan, np.inf, -np.inf]),
    )
    folder = tmp_path / "out"
    export_signals(e, folder)
    path = folder / "signals.npz"
    rewrite(path, lambda a: a.update(column_major=a["column_major"].copy(order="C")))
    copy = load(Source("copy", "Local", "copy", path))
    for key, arr in e.arrays.items():
        np.testing.assert_array_equal(copy.arrays[key], arr, strict=True)


def test_unrelated_metadata_is_not_a_robotops_export(tmp_path):
    path = tmp_path / "signals.npz"
    np.savez(path, grip=np.arange(3))
    (tmp_path / "metadata.json").write_text('{"format":"another"}')
    assert len(load(Source("copy", "Local", "copy", path))) == 3


@pytest.mark.parametrize("change", ["incomplete", "invalid", "clock"])
def test_inconsistent_manifest(tmp_path, change):
    from robotops.util import read, sha, write

    folder = tmp_path / "out"
    export_signals(sample("capture"), folder)
    side = folder / "metadata.json"
    m = read(side)
    if change == "incomplete":
        del m["integrity"]["tcp"]
    elif change == "invalid":
        m["integrity"] = None
    else:
        m["clock"] = "index"
    write(side, m)
    path = folder / "signals.npz"
    rewrite(
        path,
        lambda a: a.update(
            {MARKER: np.frombuffer(bytes.fromhex(sha(side)), dtype=np.uint8)}
        ),
    )
    with pytest.raises(ValueError, match="manifest|integrity"):
        load(Source("copy", "Local", "copy", path))
