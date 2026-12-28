"""Release source boundaries, stable content fingerprints and local scene adapters."""

import csv
import hashlib
import json
import os
import re
import stat
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path

import numpy as np

from . import data, progress, util
from .audit_inputs import dependencies


def encode(obj):
    return json.dumps(
        obj,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
        allow_nan=False,
    )


def digest(obj):
    return hashlib.sha256(encode(obj).encode()).hexdigest()


def recordings(spec):
    if spec.get("catalog_ids"):
        choices = data.catalog(diagnostics=[])
        return [choices[name] for name in spec["catalog_ids"]]
    p = Path(spec["path"])
    if spec.get("loader_pin"):
        return [
            data.Source(
                spec["dataset"],
                "Primitives",
                p.name,
                p,
                dict(loader=spec["loader_pin"]),
            )
        ]
    if p.is_dir() and (p / "trajectory.tum").is_file():
        p = p / "trajectory.tum"
    ext = p.suffix.lower()
    if ext in {".csv", ".tum", ".ply"}:
        return [
            data.Source(
                spec["dataset"], "Scene" if ext != ".csv" else "Table", p.name, p
            )
        ]
    return data.discover(p, spec["dataset"])


def boundary(spec, rows):
    roots = set()
    if spec.get("path"):
        roots.add(Path(spec["path"]))
    for src in rows:
        if src.family == "Primitives":
            from . import loaders

            deps = loaders.dependencies(src.options["loader"])
        else:
            deps = dependencies(src)
        roots.update(deps)
        for dep in deps:
            if dep.suffix == ".urdf" and dep.is_file():
                from .geometry import ET, _mesh_path

                for mesh in ET.fromstring(dep.read_bytes()).findall(
                    "link/visual/geometry/mesh"
                ):
                    path = _mesh_path(dep.parent, mesh)
                    if path is not None:
                        roots.add(path)
        roots.add(src.path.with_suffix(".cameras.json"))
        if re.fullmatch(r"[\w.-]+", src.id):
            roots.add(util.STATE / "cameras" / (src.id + ".json"))
        if src.family == "Table":
            roots.add(src.path.with_suffix(""))
        if src.family == "Scene" and src.path.suffix.lower() == ".tum":
            roots.update([src.path.parent / "map.ply", src.path.parent / "keyframes"])
    return sorted(roots)


def stamps(roots):
    """Complete membership and file identities, even on playback cache hits."""
    files = {}
    visited = set()

    def visit(path, info):
        if stat.S_ISDIR(info.st_mode):
            visited.add(path)
            with os.scandir(path) as entries:
                for entry in entries:
                    visit(entry.path, entry.stat(follow_symlinks=False))
        elif stat.S_ISREG(info.st_mode):
            files[path] = util.stamp_from_stat(path, info)
        else:
            raise ValueError(f"Links and special files cannot be pinned: {path}")

    # A registered folder often contains several other explicit dependencies.
    for root in sorted(roots):
        key = str(root)
        if key in visited or key in files:
            continue
        try:
            info = root.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode):
            raise ValueError(f"Symbolic link: {root}")
        if root.resolve() != root.absolute():
            raise ValueError(f"Indirect input path: {root}")
        if util.STATE.is_relative_to(root):
            raise ValueError("The dataset cannot contain ROBOTOPS_HOME")
        visit(key, info)
    return files


@lru_cache(maxsize=32768)
def _interactive_hash(stamp):
    """Only reuse a digest for the same path, volume, inode, size and change times."""
    path = stamp[0]
    value = util.sha(path)
    if util.file_stamp(Path(path)) != stamp:
        raise ValueError("Source changed while hashing")
    return value


def scan(spec, *, interactive=False):
    rows = recordings(spec)
    if not rows or len({s.id for s in rows}) != len(rows):
        raise ValueError("Expected distinct supported recordings")
    roots = boundary(spec, rows)
    before = stamps(roots)
    if not before:
        raise ValueError("No source files")
    files = (
        {p: _interactive_hash(stamp) for p, stamp in before.items()}
        if interactive
        else progress.hash_files(before, util.sha)
    )
    episodes = {}
    for src in rows:
        if not src.path.exists():
            raise FileNotFoundError(src.path)
        eid = (
            "ep_"
            + digest([spec["dataset"], str(src.path), src.family, src.options])[:24]
        )
        if eid in episodes:
            raise ValueError("Duplicate source episode")
        episodes[eid] = dict(
            title=src.title,
            source=src.id,
            family=src.family,
            identity=digest(asdict(src)),
        )
    if before != stamps(roots) or rows != recordings(spec):
        raise ValueError("Source changed while scanning. Retry with a stable source.")
    return dict(files=files, episodes=episodes), before


def source_notes(src):
    """Map native half-open times to inclusive episode rows, retaining source bytes."""
    if src.family == "Primitives":
        return []
    if src.family != "G1" and not (
        src.path.suffix.lower() == ".mp4"
        and src.options.get("annotation", src.path.with_suffix(".json")).is_file()
    ):
        return []
    from .checks import label_spans, wide_integer
    from .data import capture_difference
    from .workspace_schema import Note

    ep = data.load(src)
    if not len(ep) or ep.clock == "index" or not ep.labels:
        return []
    origin = int(ep.t[0]) if wide_integer(ep.t) else 0
    times = (capture_difference(ep.t, origin) if origin else ep.t.astype(float)) * 1000
    if not np.isfinite(times).all() or not np.all(np.diff(times) > 0):
        return []
    spans, invalid = label_spans(ep.labels, origin * 1000)
    notes = []
    for i, entry in enumerate(ep.labels):
        if i in invalid:
            continue
        a, b = map(int, np.searchsorted(times, spans[i]))
        label = entry.get("label")
        if a < b and isinstance(label, str) and label.strip():
            notes.append(
                Note(
                    start=a,
                    end=b - 1,
                    text=label,
                    type="caption" if entry.get("type") == "caption" else "subtask",
                    author="source",
                ).model_dump()
            )
    return notes


def table(src):
    with src.path.open(encoding="utf-8-sig", newline="") as f:
        it = csv.reader(f)
        names = next(it, [])
        if not all(names) or not names or len(set(names)) != len(names):
            raise ValueError("Expected unique signal headers")
        values = np.array(list(it), dtype=float)
    if values.ndim != 2 or values.shape[1] != len(names):
        raise ValueError("Expected numeric CSV rows")
    signals = dict(zip(names, values.T, strict=True))
    axis = signals.pop("time_s", None)
    e = data.Episode(
        src,
        np.arange(len(values)) if axis is None else axis,
        "index" if axis is None else "measured",
        signals,
    )
    folder = src.path.with_suffix("")
    if folder.is_dir():
        if "frame" in signals and not np.array_equal(
            signals["frame"], np.arange(len(e))
        ):
            raise ValueError(
                "Numbered JPEG directories require consecutive zero-based frame rows"
            )
        e.cameras["wrist"] = folder
    return e


def scene(src):
    p = src.path
    if p.suffix.lower() == ".tum":
        rows = np.loadtxt(p, ndmin=2)
        if rows.shape[1] != 8 or not np.isfinite(rows).all():
            raise ValueError("TUM requires t xyz qxyzw")
        e = data.Episode(
            src,
            rows[:, 0],
            "measured",
            dict(xyz=rows[:, 1:4], xyzw=rows[:, 4:]),
            paths={"Camera": rows[:, 1:4]},
        )
        folder = p.parent / "keyframes"
        if folder.is_dir():
            by_time = {}
            for image in folder.iterdir():
                if image.suffix.lower() in {".png", ".jpg", ".jpeg"}:
                    stamp = float(image.stem)
                    if stamp in by_time:
                        raise ValueError("Duplicate keyframe timestamp")
                    by_time[stamp] = image
            if by_time:
                if any(t not in by_time for t in e.t):
                    raise ValueError("Missing timestamped keyframe")
                e.cameras["keyframes"] = folder
                e.meta["keyframes"] = [by_time[t] for t in e.t]
        p = p.parent / "map.ply"
    else:
        e = data.Episode(src, np.array([0]), "index")
    if p.is_file():
        import trimesh

        points = np.asarray(trimesh.load(p, process=False).vertices)
        if points.ndim != 2 or points.shape[1] != 3 or not len(points):
            raise ValueError("No PLY vertices")
        points = points[np.isfinite(points).all(axis=1)]
        if not len(points):
            raise ValueError("No finite PLY vertices")
        e.meta["point_count"] = len(points)
        e.meta["cloud"] = points[:: max(1, (len(points) + 99999) // 100000)].tolist()
    return e
