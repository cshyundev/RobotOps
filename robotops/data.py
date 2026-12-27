"""Read-only source adapters. A view indexes rows within a single episode."""

import csv
import os
import re
import threading
import warnings
import zipfile
import zlib
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image

from . import geometry as geo
from .util import file_stamp, read

W = Path(os.getenv("ROBOTOPS_WORKSPACE", Path.home() / "workspace"))
U = W / "umi"
STUDY = U / "studies/umi_data"
ROBOTS = U / "upstream/robots"
BENCH = Path(os.getenv("ROBOTOPS_BENCH", Path.home() / "Dataset/SubtaskBench"))


@dataclass
class Source:
    id: str
    family: str
    title: str
    path: Path
    options: dict = field(default_factory=dict)


def _check_rgb_shape(v):
    if (
        v.ndim != 4
        or v.shape[-1] != 3
        or not all(v.shape[1:3])
        or v.dtype.kind not in "biuf"
    ):
        raise ValueError(
            "Expected numeric RGB frames of shape N×H×W×3 with positive width and height"
        )


@dataclass
class Episode:
    src: Source
    t: np.ndarray
    clock: str
    arrays: dict = field(default_factory=dict)
    cameras: dict = field(default_factory=dict)
    paths: dict = field(default_factory=dict)
    labels: list = field(default_factory=list)
    robot: dict = field(default_factory=dict)
    meta: dict = field(default_factory=dict)

    _rgb_scale: dict = field(
        default_factory=dict, init=False, repr=False, compare=False
    )

    def rgb_profile(self, cam):
        """Use one scale for the whole camera, excluding damaged frames."""
        v = self.cameras[cam]
        _check_rgb_shape(v)
        if v.dtype == np.uint8:
            return 1, []
        low = v.min(axis=(1, 2, 3))
        high = v.max(axis=(1, 2, 3))
        good = (low >= 0) & (high <= 255)
        unit = v.dtype.kind == "b" or (v.dtype.kind == "f" and np.all(high[good] <= 1))
        scale = 255 if unit else 1
        self._rgb_scale[cam] = (id(v), scale)
        return scale, np.flatnonzero(~good).tolist()

    def __len__(self):
        return len(self.t)

    def frame(self, i, cam=None):
        if not 0 <= i < len(self):
            raise IndexError(i)
        cam = cam or next(iter(self.cameras))
        v = self.cameras[cam]
        if isinstance(v, np.ndarray):
            _check_rgb_shape(v)
            frame = v[i]
            if frame.dtype == np.uint8:
                return Image.fromarray(frame)
            source, scale = self._rgb_scale.get(cam, (None, None))
            if source != id(v):
                scale, _ = self.rgb_profile(cam)
            if not (frame.min() >= 0 and frame.max() <= 255 / scale):
                raise ValueError(f"Invalid RGB values in camera {cam!r}, row {i}")
            if frame.dtype.kind == "f":
                frame = np.rint(frame.astype(np.float64, copy=False) * scale)
            elif frame.dtype.kind == "b":
                frame = frame.astype(np.uint8) * scale
            return Image.fromarray(frame.astype(np.uint8, copy=False))
        if v.is_dir():
            file = (
                self.meta["keyframes"][i]
                if cam == "keyframes" and "keyframes" in self.meta
                else v / f"{i}.jpg"
            )
            with Image.open(file) as im:
                return im.convert("RGB")
        return video_frame(v, i + self.meta.get("offsets", {}).get(cam, 0))

    def attach(self, path, q, names, tcp):
        if not path.exists():
            return
        self.robot = dict(path=path, q=q, names=list(map(str, names)), tcp=tcp)
        if not np.isfinite(q).all():
            return
        links = geo.fk(path, q, names)
        self.robot["links"] = links
        self.paths["FK · " + tcp] = links[tcp][:, :3, 3]
        limits = {j["name"]: j["limits"].get("velocity", 0) for j in geo.robot(path)[1]}
        vmax = np.array([limits.get(k, 0) for k in names])
        active = vmax > 0
        if active.any() and (np.diff(self.t) > 0).all():
            r = (
                np.abs(np.diff(q[:, active], axis=0))
                / np.diff(self.t)[:, None]
                / vmax[active]
            )
            self.arrays["speed_limit_ratio"] = np.r_[0, r.max(axis=1)]


# Serialize concurrent requests for the same uncached video without keeping decoder
# instances open. The index stores only packet timestamps, never decoded images.
_INDEX_LOCKS = tuple(threading.Lock() for _ in range(16))


@lru_cache(maxsize=12)
def _presentation_times(path, stamp):
    import av

    with av.open(str(path)) as f:
        s = f.streams.video[0]
        if not 0 < s.frames <= 1_000_000 or not s.time_base:
            return None
        pts = np.empty(s.frames, dtype=np.int64)
        n = 0
        for packet in f.demux(s):
            if not packet.size or packet.is_discard:
                continue
            if packet.pts is None or n >= len(pts):
                return None
            pts[n] = packet.pts
            n += 1
        if n != len(pts):
            return None
        # B frames make packet order different from presentation order.
        pts.sort()
        if np.any(pts[1:] <= pts[:-1]):
            return None
        pts.flags.writeable = False
        return pts


def video_frame(path, i):
    import av

    if i < 0:
        raise IndexError(i)
    path = Path(path).resolve()
    if i > 12:
        try:
            with _INDEX_LOCKS[hash(path) % len(_INDEX_LOCKS)]:
                times = _presentation_times(path, file_stamp(path))
            if times is not None and i < len(times):
                target = int(times[i])
                with av.open(str(path)) as f:
                    s = f.streams.video[0]
                    f.seek(target, stream=s, backward=True)
                    for frame in f.decode(s):
                        if frame.pts == target:
                            return frame.to_image()
                        if frame.pts is None or frame.pts > target:
                            break
        except av.error.FFmpegError:
            # Some containers decode correctly from the beginning but cannot seek.
            pass
    with av.open(str(path)) as f:
        for k, frame in enumerate(f.decode(video=0)):
            if k == i:
                return frame.to_image()
    raise IndexError(i)


def _timestamp(value):
    if value.dtype.kind not in "iuf" or not (
        value.ndim == 1 or (value.ndim == 2 and value.shape[1] == 1)
    ):
        raise ValueError("timestamp must be a numeric vector (N or N×1)")
    return value.reshape(-1)


def _annotations(e, side):
    meta = read(side)
    if not isinstance(meta, dict):
        raise ValueError(f"{side.name} must contain a JSON object")
    e.meta["sidecar"] = str(side)
    e.labels = meta.get("segments", [])
    if not isinstance(e.labels, list):
        raise ValueError("segments must be a JSON array")
    if "timestamp" in meta:
        t = meta["timestamp"]
        if not isinstance(t, list) or not all(type(x) in (int, float) for x in t):
            raise ValueError("timestamp must be a flat numeric JSON array")
        e.t = _timestamp(np.asarray(t))
        e.clock = "recorded"
    fields = meta.get("signals", {})
    if not isinstance(fields, dict):
        raise ValueError("signals must be a JSON object")
    for key, values in fields.items():
        try:
            arr = np.asarray(values)
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError(f"Invalid signal {key!r}: {error}") from error
        if not arr.ndim or arr.dtype.kind not in "biuf":
            raise ValueError(f"Expected numeric array for signal {key!r}")
        e.arrays[key] = arr


def _numeric_channel(key, array):
    if key == "timestamp" and (not array.ndim or array.dtype.kind not in "iuf"):
        raise ValueError("Expected a numeric timestamp vector")
    if key == "frame_index" and (not array.ndim or array.dtype.kind not in "biuf"):
        raise ValueError("Expected a numeric frame_index vector")
    return array.ndim and array.dtype.kind in "biuf"


def _add_numeric(arrays, key, value):
    if _numeric_channel(key, value):
        if key == "timestamp":
            _timestamp(value)
        arrays[key] = value


def _stored_numeric(arrays, key, dataset):
    if _numeric_channel(key, dataset):
        _add_numeric(arrays, key, dataset[:])


def _npz(src, arrays):
    from .signals import MARKER, check_unmarked, restore_signals

    try:
        z = np.load(src.path, allow_pickle=False)
        if not isinstance(z, np.lib.npyio.NpzFile):
            raise ValueError("expected a NumPy archive")
        with z:
            if len(set(z.files)) != len(z.files):
                raise ValueError("duplicate member names")
            if MARKER in z.files:
                return restore_signals(src, z)
            check_unmarked(src.path)
            for key in z.files:
                value = z[key]
                if not isinstance(value, np.ndarray):
                    raise ValueError(f"expected an array for {key!r}")
                _add_numeric(arrays, key, value)
    except (zipfile.BadZipFile, zlib.error, EOFError, ValueError) as error:
        raise ValueError(f"Invalid NPZ {src.path.name}: {error}") from error


def _parquet_array(name, column):
    """Read numeric Arrow leaves without a lossy conversion through Python lists."""
    import pyarrow as pa
    import pyarrow.compute as pc

    def sequence(t):
        return (
            pa.types.is_list(t)
            or pa.types.is_large_list(t)
            or pa.types.is_fixed_size_list(t)
        )

    leaf = column.type
    while sequence(leaf):
        leaf = leaf.value_type
    if not (
        pa.types.is_integer(leaf)
        or pa.types.is_floating(leaf)
        or pa.types.is_boolean(leaf)
    ):
        if name in ("timestamp", "frame_index"):
            raise ValueError(f"Expected numeric Parquet column {name!r}")
        return None

    shape = [len(column)]
    stride = 1
    while True:
        if column.null_count:
            pos = pc.index(pc.is_null(column), True).as_py()
            raise ValueError(
                f"Invalid Parquet column {name!r}: null at row {pos // stride}"
            )
        if not sequence(column.type):
            return column.to_numpy(zero_copy_only=False).reshape(shape)
        sizes = pc.list_value_length(column)
        width = sizes[0].as_py() if len(sizes) else getattr(column.type, "list_size", 0)
        if len(sizes):
            pos = pc.index(pc.not_equal(sizes, width), True).as_py()
            if pos >= 0:
                raise ValueError(
                    f"Invalid Parquet column {name!r}: inconsistent shape at row {pos // stride}"
                )
        stride *= width
        shape.append(width)
        column = pc.list_flatten(column)


def table(p, ep=None):
    import pyarrow.parquet as pq

    tab = pq.read_table(
        p, filters=[("episode_index", "=", int(ep))] if ep is not None else None
    )
    out = {}
    for k, column in zip(tab.column_names, tab.columns, strict=True):
        a = _parquet_array(k, column)
        if a is not None:
            _add_numeric(out, k, a)
    if not out:
        raise ValueError("No numeric Parquet columns")
    return out


def lerobot(root, prefix="local", family="LeRobot"):
    import pyarrow.parquet as pq

    info = read(root / "meta/info.json")
    rows = []
    cameras = [k for k, v in info["features"].items() if v.get("dtype") == "video"]

    def camera_name(key):
        name = key.split(".")[-1]
        return key if sum(k.split(".")[-1] == name for k in cameras) > 1 else name

    for p in sorted(root.glob("meta/episodes/*/*.parquet")):
        for r in pq.read_table(p).to_pylist():
            i = r["episode_index"]
            file = (
                root
                / f"data/chunk-{r['data/chunk_index']:03}/file-{r['data/file_index']:03}.parquet"
            )
            if not file.exists():
                continue
            videos = {}
            offsets = {}
            for k in cameras:
                key = f"videos/{k}/"
                if key + "file_index" not in r:
                    continue
                name = camera_name(k)
                videos[name] = (
                    root
                    / f"videos/{k}/chunk-{r[key + 'chunk_index']:03}/file-{r[key + 'file_index']:03}.mp4"
                )
                offsets[name] = round(r[key + "from_timestamp"] * info["fps"])
            rows.append(
                Source(
                    f"{prefix}-{i}",
                    family,
                    " · ".join(r.get("tasks") or [str(i)])[:95],
                    file,
                    dict(
                        ep=i,
                        info=root / "meta/info.json",
                        videos=videos,
                        offsets=offsets,
                        length=r["length"],
                        shared=True,
                        expected_cameras=[camera_name(k) for k in cameras],
                    ),
                )
            )
    if rows:
        return rows
    meta = root / "meta/episodes.jsonl"
    items = (
        {
            r["episode_index"]: r
            for r in map(__import__("json").loads, meta.read_text().splitlines())
        }
        if meta.exists()
        else {}
    )
    for p in sorted(root.glob("data/chunk-*/episode_*.parquet")):
        i = int(p.stem.split("_")[-1])
        r = items.get(i, {})
        videos = {
            camera_name(k): root
            / "videos"
            / p.parent.name
            / k
            / p.with_suffix(".mp4").name
            for k, v in info["features"].items()
            if v.get("dtype") == "video"
        }
        rows.append(
            Source(
                f"{prefix}-{i}",
                family,
                f"EP {i:03} · " + str((r.get("tasks") or ["Replay"])[0]),
                p,
                dict(
                    ep=i,
                    info=root / "meta/info.json",
                    videos=videos,
                    length=r.get("length"),
                    phases=r,
                ),
            )
        )
    return rows


def discover(p, prefix="custom"):
    p = Path(p).expanduser().resolve()
    if (p / "meta/info.json").is_file():
        return lerobot(p, prefix)
    if p.is_dir() and p.suffix.lower() != ".zarr":
        files = sorted(
            x
            for x in p.iterdir()
            if not x.name.startswith(".")
            and (
                (x.suffix.lower() == ".zarr" and x.is_dir())
                or (
                    x.suffix.lower() in (".npz", ".h5", ".hdf5", ".mp4", ".parquet")
                    and x.is_file()
                )
            )
        )
        containers = {x.stem for x in files if x.suffix.lower() != ".mp4"}
        return [
            Source(f"{prefix}-{i}", "Local", x.name, x)
            for i, x in enumerate(files)
            if x.suffix.lower() != ".mp4" or x.stem not in containers
        ]
    if not p.exists():
        raise FileNotFoundError(p)
    if p.suffix.lower() == ".zarr" and not p.is_dir():
        raise ValueError("Expected a Zarr directory")
    if not p.is_file() and not p.is_dir():
        raise ValueError(f"Expected a regular dataset file or directory: {p}")
    if p.suffix.lower() not in (".npz", ".zarr", ".h5", ".hdf5", ".mp4", ".parquet"):
        raise ValueError(f"Unsupported dataset format: {p.suffix}")
    return [Source(prefix, "Local", p.name, p)]


def _append_group(rows, items, name, path, diagnostics, problems=None, counts=None):
    """Prevent a later row or directory from silently replacing an earlier ID."""
    problems = list(problems or ())
    counts = counts if counts is not None else Counter(s.id for s in items)
    duplicates = sorted(k for k, v in counts.items() if v > 1)
    if duplicates:
        problems.append(
            f"Duplicate IDs ({len(duplicates)}): {', '.join(duplicates[:4])}"
        )
    good = [s for s in items if counts[s.id] == 1]
    rows.extend(good)
    if not problems:
        return
    error = "; ".join(problems[:5])
    if len(problems) > 5:
        error += f" (+{len(problems) - 5})"
    if diagnostics is None:
        warnings.warn(f"{path.name}: {error}", stacklevel=2)
    else:
        diagnostics.append(
            dict(
                name=name,
                path=str(path),
                builtin=True,
                episodes=len(good),
                status="partial" if good else "unavailable",
                error=error,
            )
        )


def _bench_row(row):
    if not all(
        isinstance(row.get(k), str) and row[k].strip()
        for k in ("id", "video", "annotation")
    ):
        raise ValueError("Missing id, video or annotation")
    if not row["video"].lower().endswith(".mp4"):
        raise ValueError("Expected MP4 video")
    fps = float(row["fps"])
    frames = int(row["frames"])
    if not np.isfinite(fps) or fps <= 0 or frames <= 0:
        raise ValueError("Expected positive FPS and frames")
    digest = (row.get("sha256") or "").strip().lower()
    if digest and not re.fullmatch("[a-f0-9]{64}", digest):
        raise ValueError("Invalid SHA-256")
    return Source(
        "bench-" + row["id"],
        "SubtaskBench",
        (row.get("topic_ko") or "SubtaskBench") + " · " + row["id"],
        BENCH / row["video"],
        dict(
            annotation=BENCH / row["annotation"], fps=fps, length=frames, sha256=digest
        ),
    )


def _bench(rows, diagnostics):
    path = BENCH / "manifest.csv"
    if not path.exists():
        return
    items = []
    problems = []
    counts = Counter()
    try:
        with path.open(encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f, strict=True)
            fields = reader.fieldnames or []
            if len(set(fields)) != len(fields) or not {
                "id",
                "video",
                "annotation",
                "fps",
                "frames",
            }.issubset(fields):
                raise ValueError("Missing or duplicate columns")
            for row in reader:
                if row.get("id"):
                    counts["bench-" + row["id"]] += 1
                try:
                    if None in row:
                        raise ValueError("Unexpected columns")
                    items.append(_bench_row(row))
                except (KeyError, ValueError, TypeError, OverflowError) as ex:
                    problems.append(f"row {reader.line_num}: {ex}")
    except (csv.Error, OSError, ValueError) as ex:
        # An unreadable tail could contain a second copy of an earlier ID.
        items.clear()
        problems.insert(0, str(ex))
    if not items and not problems:
        problems.append("Empty manifest")
    _append_group(rows, items, "bench", path, diagnostics, problems, counts)


def catalog(*, custom=None, diagnostics=None):
    rows = []
    for i in [252, 39]:
        p = U / f"data/cup_ep{i:03}.npz"
        if p.exists():
            rows.append(
                Source(f"cup-{i}", "UMI", f"Cup transfer · {i:03}", p, dict(ep=i))
            )
    for root, name, family in [
        (STUDY / "raw/mobile/mumi_pantry_unpack", "mobile", "Mobile UMI"),
        (STUDY / "raw/g1", "g1", "G1"),
    ]:
        if root.exists():
            from .registry import coverage

            detail = dict(
                name=name,
                path=str(root),
                builtin=True,
                episodes=0,
                status="unavailable",
            )
            try:
                found = lerobot(root, name, family)
                if not found:
                    raise ValueError("No local LeRobot data shards found")
                if len({s.id for s in found}) != len(found):
                    raise ValueError("Duplicate LeRobot episode IDs")
                detail.update(episodes=len(found), status="ok")
                coverage(detail, found)
                rows.extend(found)
            except (
                ValueError,
                KeyError,
                IndexError,
                AttributeError,
                OSError,
                TypeError,
                OverflowError,
            ) as ex:
                detail.update(status="unavailable", error=str(ex))
            if diagnostics is not None:
                diagnostics.append(detail)
    p = STUDY / "derived/dex.npz"
    if p.exists():
        rows.append(Source("dex-44", "DexUMI", "Egg carton · 044", p))
    for ext, key, family in [("hdf5", "ego", "EgoDex"), ("parquet", "aloha", "ALOHA")]:
        root = W / "human_ego/raw"
        items = []
        for p in sorted(root.rglob("*." + ext)):
            if p.name.startswith(".") or not p.is_file():
                continue
            items.append(
                Source(
                    f"{key}-{p.parent.name}-{p.stem}",
                    family,
                    p.parent.name.replace("_", " ") + f" · {p.stem}",
                    p,
                )
            )
        _append_group(rows, items, key, root, diagnostics)
    _bench(rows, diagnostics)
    from .registry import registered_rows

    groups, detail = registered_rows((s.id for s in rows), custom)
    if diagnostics is not None:
        diagnostics.extend(detail)
    rows.extend(groups)
    return {s.id: s for s in rows}


class Dataset:
    def __init__(self, rows):
        self.rows = rows

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, i):
        return load(self.rows[i])


def load_dataset(path):
    return Dataset(discover(path))


def load(src):
    if isinstance(src, str):
        choices = catalog()
        if src not in choices:
            import difflib

            nearby = difflib.get_close_matches(src, list(choices), n=3, cutoff=0.4)
            raise ValueError(
                f"Unknown episode {src}. Try robotctl catalog. " + ", ".join(nearby)
            )
        src = choices[src]
    p = src.path
    o = src.options
    fam = src.family
    ext = p.suffix.lower()

    def nominal(n, rate):
        return Episode(src, np.arange(n) / rate, "nominal")

    if fam in {"Table", "Scene"}:
        from . import workspace_inputs

        return (
            workspace_inputs.scene(src)
            if fam == "Scene"
            else workspace_inputs.table(src)
        )
    if fam == "UMI":
        with np.load(p, allow_pickle=False) as d:
            rgb = d["camera0_rgb"]
            a = {k: d[k] for k in d if k != "camera0_rgb"}
        e = nominal(len(rgb), 60000 / 1001)
        e.cameras["wrist"] = rgb
        e.arrays = a
        for k in ("source_episode", "episode_ends"):
            if k in a:
                e.meta[k] = a.pop(k).tolist()
        result = U / ("reports/cup_%03d/robots/panda.npz" % o["ep"])
        if result.exists():
            with np.load(result) as d:
                e.t = d["t"]
                e.clock = "derived"
                e.arrays.update(q_ik=d["q_ik"], R=d["R"], xyz=d["xyz"])
                e.paths["Target"] = d["xyz"]
                e.attach(
                    ROBOTS / "panda/panda.urdf",
                    d["q_ik"],
                    d["joints"],
                    "panda_grasptarget",
                )
            e.meta["derived"] = str(result)
        else:
            e.paths["TCP"] = a["robot0_eef_pos"]
        return e
    if fam == "DexUMI":
        with np.load(p) as z:
            a = dict(z)
        e = Episode(
            src, np.arange(len(a["pose"])), "index", a, {"wrist": p.with_suffix("")}
        )
        e.paths["pose"] = a["pose"][:, :3]
        return e
    if ext == ".mp4":
        import av

        with av.open(str(p)) as f:
            v = f.streams.video[0]
            n = v.frames or sum(1 for _ in f.decode(v))
            fps = float(v.average_rate or o.get("fps", 0))
            time_base = float(v.time_base or 0)
            duration = float(v.duration or 0) * time_base
            variable = (
                not v.average_rate
                or v.average_rate != v.base_rate
                or v.average_rate != v.guessed_rate
            )
        e = nominal(n, fps) if fps else Episode(src, np.arange(n), "index")
        e.cameras["video"] = p
        side = o.get("annotation", p.with_suffix(".json"))
        if side.exists():
            _annotations(e, side)
        # Local standalone MP4s use the packet clock when available. For bulk
        # manifest scans only demux when rate estimates disagree.
        if e.clock != "recorded" and time_base and n and (variable or fam == "Local"):
            try:
                key = p.resolve()
                with _INDEX_LOCKS[hash(key) % len(_INDEX_LOCKS)]:
                    pts = _presentation_times(key, file_stamp(key))
                if pts is not None and len(pts) == n:
                    e.t = (pts - pts[0]) * time_base
                    e.clock = "presentation"
                    if duration > e.t[-1]:
                        e.meta["duration_s"] = duration
            except av.error.FFmpegError:
                pass
        return e
    if ext == ".parquet":
        a = table(p, o.get("ep"))
        if fam == "Local" and not any(o.get(k) for k in ("info", "videos", "offsets")):
            return _local_episode(src, a)
        n = len(next(iter(a.values())))
        e = Episode(
            src,
            _timestamp(a["timestamp"]) if "timestamp" in a else np.arange(n),
            "recorded" if "timestamp" in a else "index",
            a,
            dict(o.get("videos", {})),
        )
        e.meta.update(offsets=o.get("offsets", {}))
        if fam == "ALOHA":
            e.cameras["top"] = p.with_suffix(".mp4")
            e.meta["sidecar"] = str(p.parent / "info.json")
        elif fam == "Local" and p.with_suffix(".mp4").exists():
            e.cameras["video"] = p.with_suffix(".mp4")
        if fam == "Mobile UMI":
            t = a["capture_ts_ns.cam0"]
            e.t = capture_difference(t, t[0]) * 1e-9
            e.clock = "capture"
            s = a["observation.state"]
            e.paths = {"Right": s[:, :3], "Left": s[:, 10:13]}
            a["right_width_mm"] = s[:, 9]
            a["left_width_mm"] = s[:, 19]
            a["clock_delta_ms"] = (a["timestamp"] - e.t) * 1000
            for k in (2, 3):
                a[f"camera_{k}_offset_ms"] = (
                    capture_difference(a[f"capture_ts_ns.cam{k}"], t) * 1e-6
                )
            for k, j in [("right_R", 3), ("left_R", 13)]:
                x, y = s[:, j : j + 3], s[:, j + 3 : j + 6]
                a[k] = np.stack([x, y, np.cross(x, y)], axis=1)
        if fam == "G1":
            names = read(o["info"])["features"]["observation.state"]["names"]
            path = ROBOTS / "g1/g1_29dof.urdf"
            if path.exists():
                joints = [j["name"] for j in geo.robot(path)[1] if j["kind"] != "fixed"]
                e.attach(
                    path,
                    a["observation.state"][:, [names.index(k) for k in joints]],
                    joints,
                    "right_rubber_hand",
                )
            if e.robot.get("links"):
                e.paths["Left"] = e.robot["links"]["left_rubber_hand"][:, :3, 3]
            r = o.get("phases", {})
            b = [0, *r.get("phase_boundaries_s", []), e.t[-1] + 0.02]
            e.labels = [
                dict(start_ms=x * 1000, end_ms=y * 1000, label=label)
                for x, y, label in zip(b, b[1:], r.get("tasks", []))
            ]
        return e
    a = {}
    if ext in (".h5", ".hdf5"):
        import h5py

        with h5py.File(p) as f:
            if fam == "EgoDex" or all(
                key in f
                for key in (
                    "transforms/leftHand",
                    "transforms/rightHand",
                    "transforms/camera",
                    "camera/intrinsic",
                )
            ):
                for k in ("camera", "leftHand", "rightHand"):
                    a[k] = f["transforms/" + k][:]
                for k in ("leftHand", "rightHand"):
                    if "confidences/" + k in f:
                        a[k + "_confidence"] = f["confidences/" + k][:]
                e = nominal(len(a["camera"]), 30)
                e.arrays = a
                e.cameras["ego"] = p.with_suffix(".mp4")
                e.paths = {
                    k: a[k][:, :3, 3] for k in ("leftHand", "rightHand", "camera")
                }
                e.meta["K"] = f["camera/intrinsic"][:].tolist()
                return e

            def visit(k, x):
                if isinstance(x, h5py.Dataset):
                    _stored_numeric(a, k, x)

            f.visititems(visit)
    elif ext == ".npz":
        restored = _npz(src, a)
        if restored is not None:
            return _paths(restored)
    elif ext == ".zarr":
        import zarr

        root = zarr.open_group(str(p), mode="r")

        def visit(k, x):
            if isinstance(x, zarr.Array):
                _stored_numeric(a, k, x)

        root.visititems(visit)
    else:
        raise ValueError(ext)
    return _local_episode(src, a)


CAMERA_MATRICES = {"K": 3, "intrinsic": 3, "T_world_camera": 4}


def _take_static_calibration(arrays, cameras):
    """Keep static camera matrices out of numeric time series and row counts."""
    fixed = {}
    for name in cameras:
        for key, dim in CAMERA_MATRICES.items():
            keys = [name + "/" + key]
            if len(cameras) == 1:
                keys.extend(["camera/" + key, key])
            for k in keys:
                if k in arrays and arrays[k].shape == (dim, dim):
                    fixed[k] = arrays.pop(k).tolist()
    return fixed


def _local_episode(src, a):
    """Use the same local time-axis and embedded RGB conventions across containers."""
    p = src.path
    c = {}
    for k, v in list(a.items()):
        if k != "frame_index" and v.ndim == 4 and v.shape[-1] == 3:
            c[k] = a.pop(k)
    if p.with_suffix(".mp4").exists():
        name = "video"
        while name in c:
            name += ".mp4"
        c[name] = p.with_suffix(".mp4")
    static = _take_static_calibration(a, c)
    t = next(
        (
            _timestamp(a[k])
            for k in ("timestamp", "t", "t_s", "time")
            if k in a and (a[k].ndim == 1 or a[k].shape[1:] == (1,))
        ),
        None,
    )
    if t is None:
        from collections import Counter

        lengths = Counter(
            len(x) for x in [*a.values(), *c.values()] if isinstance(x, np.ndarray)
        )
        if not lengths:
            raise ValueError("No numeric rows")
        t = np.arange(lengths.most_common(1)[0][0])
        clock = "index"
    else:
        clock = "recorded"
    ep = Episode(src, t, clock, a, c)
    if static:
        ep.meta["camera_static"] = static
    return _paths(ep)


def capture_difference(samples, origin):
    """Preserve signed nanosecond differences before converting epoch values to float."""
    samples, origin = np.asarray(samples), np.asarray(origin)
    if samples.dtype.kind in "iu" and origin.dtype.kind in "iu":
        return np.asarray(
            samples.astype(object) - origin.astype(object), dtype=np.float64
        )
    return samples.astype(np.float64) - origin.astype(np.float64)


def _paths(e):
    for k, v in e.arrays.items():
        if v.shape == (len(e), 3) and re.search("xyz|pos|tcp", k):
            e.paths[k] = v
    return e
