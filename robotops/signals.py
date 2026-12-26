"""A self-identifying numerical export. Metadata paths are provenance only."""

import hashlib
import json
import os
import zipfile
import zlib
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from .util import file_stamp, sha, write

MARKER = "__robotops_signals_v1__"
CLOCKS = {"index", "nominal", "derived", "capture", "recorded", "presentation"}


def _identity(arr):
    """Hash logical C-order bytes without copying a whole strided channel."""
    h = hashlib.sha256()
    if arr.flags.c_contiguous:
        h.update(arr)
    else:
        for block in np.nditer(
            arr,
            flags=["external_loop", "buffered", "zerosize_ok"],
            order="C",
            buffersize=131072,
        ):
            h.update(block.tobytes())
    return dict(dtype=arr.dtype.str, shape=list(arr.shape), sha256=h.hexdigest())


def check_unmarked(path):
    # Don't reinterpret an export with a lost marker as a plain numeric log.
    if path.name != "signals.npz":
        return
    side = path.with_name("metadata.json")
    if not side.is_file():
        return
    try:
        data = json.loads(side.read_bytes())
    except (OSError, ValueError):
        return
    if isinstance(data, dict) and str(data.get("format", "")).startswith(
        "robotops.signals/"
    ):
        raise ValueError("Missing RobotOps signals marker")


def _duration(value):
    if type(value) not in (int, float):
        raise ValueError("Invalid media duration")
    try:
        seconds = float(value)
    except OverflowError as exc:
        raise ValueError("Invalid media duration") from exc
    if not np.isfinite(seconds) or seconds <= 0:
        raise ValueError("Invalid media duration")
    return seconds


def _portable_meta(meta):
    """Keep numeric fields needed to interpret the recording, never source paths."""
    result = {}
    if "duration_s" in meta:
        result["duration_s"] = _duration(meta["duration_s"])
    if "K" in meta:
        intrinsic = np.asarray(meta["K"])
        if intrinsic.dtype.kind not in "iuf" or not np.isfinite(intrinsic).all():
            raise ValueError("Expected a numeric camera matrix")
        result["K"] = intrinsic.tolist()
    return result


def export_signals(e, out, *, portable=False, omit_labels=False):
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
                integrity={k: _identity(v) for k, v in arrays.items()},
                id=e.src.id,
                clock=e.clock,
                cameras=list(e.cameras) or e.meta.get("original_cameras", []),
                labels=[] if omit_labels else e.labels,
                meta=_portable_meta(e.meta) if portable else e.meta,
                **({} if portable else {"source": e.src.path}),
            ),
        )
        arrays[MARKER] = np.frombuffer(bytes.fromhex(sha(meta)), dtype=np.uint8)
        np.savez_compressed(root / "signals.npz", **arrays)
        if out.exists():
            raise FileExistsError(out)
        os.rename(root, out)


def restore_signals(src, z):
    return _decode_signals(src, z)[0]


def _decode_signals(src, z):
    from .data import Episode

    side = src.path.with_name("metadata.json")
    digest = z[MARKER]
    raw = side.read_bytes() if side.is_file() else None
    if (
        not isinstance(digest, np.ndarray)
        or digest.shape != (32,)
        or digest.dtype != np.uint8
        or raw is None
        or digest.tobytes() != hashlib.sha256(raw).digest()
    ):
        raise ValueError("Missing or mismatched RobotOps metadata.json")
    m = json.loads(raw)
    if (
        not isinstance(m, dict)
        or m.get("format") != "robotops.signals/1"
        or not isinstance(m.get("clock"), str)
        or m["clock"] not in CLOCKS
    ):
        raise ValueError("Unknown RobotOps signals format or clock")
    axis = m.get("axis")
    names = m.get("channels")
    if (
        axis != ("row_number" if m["clock"] == "index" else "t_s")
        or not isinstance(names, dict)
        or not all(isinstance(v, str) for v in names.values())
        or not isinstance(m.get("meta"), dict)
        or not isinstance(m.get("labels"), list)
        or not isinstance(m.get("cameras"), list)
        or not all(isinstance(camera, str) for camera in m["cameras"])
        or len(set(m["cameras"])) != len(m["cameras"])
        or not isinstance(m.get("id"), str)
        or len(z.files) != len(names) + 2
        or axis in names
        or MARKER in names
        or axis == MARKER
        or set(z.files) != {MARKER, axis, *names}
        or len(set(names.values())) != len(names)
    ):
        raise ValueError("Inconsistent signals manifest")
    t = z[axis]
    arrays = {name: z[key] for key, name in names.items()}
    if (
        not isinstance(t, np.ndarray)
        or t.ndim != 1
        or t.dtype.kind not in "iuf"
        or any(
            not isinstance(x, np.ndarray) or not x.ndim or x.dtype.kind not in "biuf"
            for x in arrays.values()
        )
    ):
        raise ValueError("Invalid signal data")
    # Legacy v1 exports only linked their sidecar. Never accept a partial table.
    if "integrity" in m:
        table = m["integrity"]
        if not isinstance(table, dict) or set(table) != {axis, *names}:
            raise ValueError("Incomplete signals integrity table")
        for key in table:
            arr = t if key == axis else arrays[names[key]]
            if table[key] != _identity(arr):
                raise ValueError(f"Signal integrity mismatch: {key!r}")
    # Never follow paths recorded by another computer, including old sidecars.
    meta = {
        "sidecar": str(side),
        "export_id": m["id"],
        "original_cameras": m["cameras"],
    }
    if "duration_s" in m["meta"]:
        meta["duration_s"] = _duration(m["meta"]["duration_s"])
    if "K" in m["meta"]:
        meta["K"] = m["meta"]["K"]
    return Episode(
        src, t, m["clock"], arrays, labels=m["labels"], meta=meta
    ), "integrity" in m


def verify_signals(path):
    """Check an exported pair directly. Do not register data or open source media."""
    from .checks import validate
    from .data import Source

    path = Path(path).expanduser()
    if path.is_dir():
        path = path / "signals.npz"
    if path.suffix.lower() != ".npz" or not path.is_file():
        raise ValueError("Expected a RobotOps export directory or signals.npz")
    side = path.with_name("metadata.json")
    before = (file_stamp(path), file_stamp(side))
    try:
        archive = np.load(path, allow_pickle=False)
        if not isinstance(archive, np.lib.npyio.NpzFile):
            raise ValueError("Expected a NumPy archive")
        with archive:
            if MARKER not in archive.files:
                raise ValueError("Missing RobotOps signals marker")
            e, verified = _decode_signals(
                Source("signals", "Local", path.name, path), archive
            )
    except (zipfile.BadZipFile, zlib.error, EOFError, OverflowError, TypeError) as exc:
        raise ValueError(f"Invalid RobotOps signals archive: {exc}") from exc
    checks = validate(e)
    if before != (file_stamp(path), file_stamp(side)):
        raise ValueError("Signals export changed during verification")
    return dict(
        consistent=True,
        metadata_verified=True,
        arrays_verified=verified,
        id=e.meta["export_id"],
        clock=e.clock,
        rows=len(e),
        channels=len(e.arrays),
        labels=len(e.labels),
        original_cameras=e.meta["original_cameras"],
        checks=dict(Counter(c["status"] for c in checks)),
        issues=[
            dict(
                key=c["key"],
                status=c["status"],
                count=c["count"],
                frames=c["frames"][:12],
            )
            for c in checks
            if c["status"] in ("FAIL", "WARN")
        ],
    )
