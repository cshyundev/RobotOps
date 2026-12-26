"""A self-identifying numerical export. Metadata paths are provenance only."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from .util import read, sha, write

MARKER = "__robotops_signals_v1__"
CLOCKS = {"index", "nominal", "derived", "capture", "recorded", "presentation"}


def export_signals(e, out):
    out = Path(out)
    if out.exists() or out.is_symlink():
        raise FileExistsError(out)
    if e.clock not in CLOCKS or e.t.ndim != 1 or e.t.dtype.kind not in "iuf":
        raise ValueError("Invalid time axis")
    axis = "row_number" if e.clock == "index" else "t_s"
    arrays = {axis: e.t}
    names = {}
    for i, (name, arr) in enumerate(e.arrays.items()):
        if not isinstance(name, str) or arr.dtype.kind not in "biuf" or not arr.ndim:
            raise ValueError(f"Unsupported channel {name!r}")
        key = name
        if (
            key in arrays
            or key in {MARKER, "file", "allow_pickle", ""}
            or any(c in key for c in "/\\\x00")
            or key.endswith(".npy")
        ):
            key = f"__signal_{i}"
            while key in arrays or key in e.arrays:
                key += "_"
        arrays[key] = arr
        names[key] = name
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as tmp:
        root = Path(tmp) / "export"
        root.mkdir()
        meta = root / "metadata.json"
        write(
            meta,
            dict(
                format="robotops.signals/1",
                axis=axis,
                channels=names,
                id=e.src.id,
                clock=e.clock,
                cameras=list(e.cameras),
                labels=e.labels,
                source=e.src.path,
                meta=e.meta,
            ),
        )
        arrays[MARKER] = np.frombuffer(bytes.fromhex(sha(meta)), dtype=np.uint8)
        np.savez_compressed(root / "signals.npz", **arrays)
        if out.exists():
            raise FileExistsError(out)
        os.rename(root, out)


def restore_signals(src, z):
    from .data import Episode

    side = src.path.with_name("metadata.json")
    digest = z[MARKER]
    if (
        digest.shape != (32,)
        or digest.dtype != np.uint8
        or not side.is_file()
        or digest.tobytes().hex() != sha(side)
    ):
        raise ValueError("Missing or mismatched RobotOps metadata.json")
    m = read(side)
    if m.get("format") != "robotops.signals/1" or m.get("clock") not in CLOCKS:
        raise ValueError("Unknown RobotOps signals format or clock")
    axis = m["axis"]
    names = m["channels"]
    if (
        axis in names
        or MARKER in names
        or axis == MARKER
        or set(z.files) != {MARKER, axis, *names}
        or len(set(names.values())) != len(names)
    ):
        raise ValueError("Inconsistent signals manifest")
    t = z[axis]
    arrays = {name: z[key] for key, name in names.items()}
    if (
        t.ndim != 1
        or t.dtype.kind not in "iuf"
        or any(not x.ndim or x.dtype.kind not in "biuf" for x in arrays.values())
    ):
        raise ValueError("Invalid signal data")
    # Never follow paths recorded by another computer, including old sidecars.
    meta = {
        "sidecar": str(side),
        "export_id": m["id"],
        "original_cameras": m["cameras"],
    }
    if "duration_s" in m["meta"]:
        duration = float(m["meta"]["duration_s"])
        if not np.isfinite(duration) or duration <= 0:
            raise ValueError("Invalid media duration")
        meta["duration_s"] = duration
    if "K" in m["meta"]:
        meta["K"] = m["meta"]["K"]
    return Episode(src, t, m["clock"], arrays, labels=m["labels"], meta=meta)
