"""Resolve verified inputs and map secondary samples onto one explicit timeline."""

import csv
import hashlib
import io
from copy import copy
from pathlib import Path

import numpy as np

from . import artifact_store as blobs
from .data import Episode, Source, capture_difference
from .workspace_inputs import digest, stamps

MAX_BYTES = 32 * 1024**2


def table(raw, suffix):
    text = raw.decode("utf-8-sig")
    if suffix == ".tum":
        values = np.loadtxt(io.StringIO(text), ndmin=2)
        if values.shape[1] != 8 or not len(values) or not np.isfinite(values).all():
            raise ValueError("Expected timestamp, XYZ and XYZW in TUM")
        return (
            values[:, 0],
            {"position": values[:, 1:4], "quaternion": values[:, 4:]},
            {"trajectory": values[:, 1:4]},
        )
    reader = csv.reader(io.StringIO(text), delimiter="," if suffix == ".csv" else "\t")
    names = next(reader, [])
    if (
        not 2 <= len(names) <= 128
        or len(set(names)) != len(names)
        or "time_s" not in names
        or any(not k.strip() or len(k) > 160 for k in names)
    ):
        raise ValueError(
            "Use numeric columns and a unique time_s header, or select Panel"
        )

    def numbers():
        for i, row in enumerate(reader):
            if not row:
                continue
            if len(row) != len(names) or i >= 500000:
                raise ValueError("Invalid table width or too many samples")
            yield from (float(x) if x.strip() else np.nan for x in row)

    a = np.fromiter(numbers(), dtype=float).reshape(-1, len(names))
    if not len(a) or np.isinf(a).any():
        raise ValueError("Empty table or infinite value")
    arrays = dict(zip(names, a.T, strict=True))
    return arrays.pop("time_s"), arrays, {}


def member(store, source):
    manifest = store.get("files", source.artifact)
    doc = store.get("artifact", source.artifact)
    if digest(manifest) != doc["digest"] or source.file not in manifest:
        raise ValueError("Unknown or changed artifact member")
    f = manifest[source.file]
    path = blobs.blob(f["sha256"])
    if f["size"] > MAX_BYTES or path.stat().st_size != f["size"]:
        raise ValueError("Expected an intact Viewer member up to 32 MiB")
    before = stamps([path])
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != f["sha256"]:
        raise ValueError("Artifact member digest mismatch")
    pin = dict(
        digest=doc["digest"],
        sha256=f["sha256"],
        project=doc["project"],
        run=doc.get("run"),
    )
    ext = Path(source.file).suffix.lower()
    ep = Episode(
        Source(source.artifact, "Result", doc["name"], path), np.zeros(1), "static"
    )
    if source.mode == "auto" and ext in (".csv", ".tsv", ".tum"):
        ep.t, ep.arrays, ep.paths = table(raw, ext)
        ep.clock = "seconds"
        clock(ep.t, ep.t[0].item())
    elif source.mode == "auto" and ext == ".ply":
        ep.meta["cloud"] = blobs.preview(store, source.artifact, source.file)["points"]
        if not ep.meta["cloud"]:
            raise ValueError("Empty point cloud")
        ep.meta["point_count"] = len(ep.meta["cloud"])
    else:
        if ext not in {
            ".jpg",
            ".jpeg",
            ".gif",
            ".webp",
            ".png",
            ".mp4",
            ".webm",
            ".txt",
            ".log",
            ".json",
            ".jsonl",
            ".csv",
            ".tsv",
            ".md",
            ".yaml",
            ".yml",
            ".tum",
            ".html",
            ".htm",
        }:
            raise ValueError(
                "Unsupported panel file. Use a registered report for executable HTML."
            )
        ep = None
    return ep, pin, [([path], before)]


def clock(t, origin):
    if t.ndim != 1 or not len(t):
        raise ValueError("Invalid time axis")
    x = (
        capture_difference(t, origin)
        if t.dtype.kind in "iu" and isinstance(origin, int)
        else t.astype(float) - origin
    )
    if not np.isfinite(x).all() or np.any(np.diff(x) <= 0):
        raise ValueError("Expected increasing, finite timestamps")
    return x


def mapping(primary, other, binding):
    if not binding.time:
        raise ValueError(f"Choose timestamp or elapsed time for {binding.alias}")
    origin = primary[0].item()
    target = clock(primary, origin)
    axis = (
        clock(other, other[0].item() if binding.time == "elapsed" else origin)
        + binding.offset_s
    )
    right = np.minimum(np.searchsorted(axis, target), len(axis) - 1)
    left = np.maximum(right - 1, 0)
    ix = np.where(abs(axis[left] - target) <= abs(axis[right] - target), left, right)
    missing = abs(axis[ix] - target) > binding.tolerance_s
    if missing.all():
        raise ValueError(f"No timestamps match for {binding.alias}")
    return ix, missing


def resolve(store, spec):
    pins = {}
    scopes = []
    items = []
    panels = {}
    for i, b in enumerate(spec.sources, 1):
        s = b.source
        if s.kind == "episode":
            ep, checks = store.open(s.release, s.episode, interactive=True)
            pins[b.alias] = dict(digest=store.get("release", s.release)["digest"])
            scopes.extend(checks)
        elif s.kind == "artifact":
            ep, pins[b.alias], checks = member(store, s)
            scopes.extend(checks)
        else:
            pins[b.alias] = dict(digest=store.read_report(s)["digest"])
            ep = None
        if ep is None:
            panels[f"file{i}"] = b.alias
        else:
            items.append((ep, b))
    # A recording supplies the native camera, robot, streams and playback clock.
    items.sort(key=lambda p: (p[1].source.kind != "episode", p[0].clock == "static"))
    if items:
        base, first = items[0]
        if first.offset_s:
            raise ValueError("The reference clock cannot have an offset")
        ref = first.alias
    else:
        base = Episode(
            Source("result", "Result", "Results", Path(".")), np.zeros(1), "static"
        )
        ref = None
    # Keep the pinned input object intact, including any lazy stream handlers.

    ep = copy(base)
    ep.view_cameras = {}
    ep.arrays = dict(base.arrays)
    ep.paths = dict(base.paths)
    ep.meta = dict(base.meta)
    # Retain source boundaries without duplicating the preview positions.
    chunks = []
    if ep.meta.get("cloud"):
        chunks.append(dict(name=ref, count=len(ep.meta["cloud"])))
    ep.meta["cloud_parts"] = chunks
    if items and first.source.kind == "artifact":
        ep.arrays = {f"{ref}/{k}": v for k, v in ep.arrays.items()}
        ep.paths = {f"{ref}/{k}": v for k, v in ep.paths.items()}
    matched = {}
    budget = 12_000_000
    for side, b in items[1:]:
        cloud = side.meta.get("cloud")
        if b.source.kind == "artifact" and (side.paths or cloud) and not b.world:
            raise ValueError(
                "Confirm a common coordinate frame and scale before overlaying 3D results"
            )
        if cloud and b.world:
            chunks.append(dict(name=b.alias, count=len(cloud)))
            ep.meta["cloud"] = [*(ep.meta.get("cloud") or []), *cloud]
            ep.meta["point_count"] = len(ep.meta["cloud"])
        if side.clock == "static":
            continue
        ix, missing = mapping(base.t, side.t, b)
        # Retain lazy video decoders. Calibration stays in the reference rig.
        rows = np.where(missing, -1, ix)
        for cam in side.cameras:
            name = f"{b.alias}/{cam}"
            if name in base.cameras or name in ep.view_cameras:
                raise ValueError("Choose a distinct camera alias")
            ep.view_cameras[name] = (side, cam, rows)
        matched[b.alias] = dict(samples=int((~missing).sum()), gaps=int(missing.sum()))

        def add(target, values):
            nonlocal budget
            for key, a in values.items():
                if (
                    not a.ndim
                    or len(a) != len(side)
                    or a.ndim > 3
                    or a[0].size > 128
                    or not a.size
                ):
                    continue
                name = f"{b.alias}/{key}"
                if name in target:
                    raise ValueError("Choose a distinct source alias")
                budget -= len(ix) * a[0].size
                if budget < 0:
                    raise ValueError("Too many aligned values")
                out = a[ix]
                if missing.any():
                    if a.dtype.kind in "iu" and (
                        np.any(a > 2**53 - 1) or np.any(a < -(2**53 - 1))
                    ):
                        raise ValueError(
                            "Cannot represent gaps in large integer channels"
                        )
                    out = out.astype(float)
                    out[missing] = np.nan
                target[name] = out

        add(ep.arrays, side.arrays)
        if b.world:
            add(ep.paths, side.paths)
    if any(stamps(roots) != snap for roots, snap in scopes):
        raise ValueError("Input changed while composing view")
    return ep, scopes, dict(reference=ref, pins=pins, matched=matched, panels=panels)
