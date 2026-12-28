"""Validate and sample typed streams on an explicit display clock."""

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import numpy as np
from PIL import Image

from . import data
from .primitive_io import GEOMETRY, RASTER, Manifest, Stream, attribute_file, read


def clock(base, axis, origin=None):
    values = read(base, axis)
    if (
        values.ndim != 1
        or not values.size
        or values.dtype.kind not in "iuf"
        or not np.isfinite(values).all()
    ):
        raise ValueError("Expected a finite time axis")
    scale = Decimal({"s": 1, "ms": 1000, "us": 10**6, "ns": 10**9}[axis.unit])
    if origin is None:
        origin = Decimal(str(values[0])) / scale
    times = np.fromiter(
        (float(Decimal(str(x)) / scale - origin) for x in values),
        float,
        count=len(values),
    )
    if not np.isfinite(times).all() or not np.all(np.diff(times) > 0):
        raise ValueError("Timestamps must increase strictly")
    return times, origin


def checked_indices(values, width, count):
    a = np.asarray(values)
    if (
        a.ndim != 2
        or a.shape[1] != width
        or not a.size
        or a.dtype.kind not in "iu"
        or a.min() < 0
        or a.max() >= count
    ):
        raise ValueError("Invalid topology")
    return a


def validate(s, a):
    k = s.type
    if not a.size or (k == "text" and a.dtype.kind not in "US"):
        raise ValueError("Empty or invalid stream")
    if k != "text" and (a.dtype.kind not in "biuf" or not np.isfinite(a).all()):
        raise ValueError("Expected finite numeric samples")
    if k in GEOMETRY and not s.static:
        raise ValueError("Geometry requires static=true")
    if s.static and (s.timeline or s.sync != "nearest"):
        raise ValueError("Static streams cannot have synchronization rules")
    if (
        s.sync == "linear"
        and k not in {"scalar", "vector", "matrix", "skeleton", "embedding"}
        or s.sync == "slerp"
        and k != "pose"
    ):
        raise ValueError("Incompatible interpolation")
    dims = {
        "scalar": (),
        "text": (),
        "vector": (None,),
        "embedding": (None,),
        "matrix": (None, None),
        "depth": (None, None),
        "mask": (None, None),
        "image": (None, None, 3),
        "flow": (None, None, 2),
        "pose": (7,),
        "skeleton": (None, 3),
        "bbox2d": (None, 4),
        "bbox3d": (None, 10),
        "point_cloud": (None, None),
        "mesh": (None, 3),
        "gaussians": (None, 14),
    }[k]
    shape = a.shape if s.static else a.shape[1:]
    if a.ndim != len(dims) + int(not s.static) or any(
        d and d != n for d, n in zip(dims, shape)
    ):
        raise ValueError(f"{s.name} requires sample shape {dims}")
    if k == "skeleton":
        checked_indices(s.edges, 2, shape[0])
    if k == "point_cloud" and (
        shape[1] not in (3, 6)
        or (shape[1] == 6 and ((a[:, 3:] < 0) | (a[:, 3:] > 255)).any())
    ):
        raise ValueError("Expected XYZ or XYZRGB (0..255)")
    if (
        k == "image"
        and (a.min() < 0 or a.max() > 255)
        or k == "mask"
        and (a.dtype.kind not in "bui" or a.min() < 0)
    ):
        raise ValueError("Invalid image range or mask IDs")
    if k == "bbox2d" and (not s.camera or np.any(a[..., 2:] <= a[..., :2])):
        raise ValueError("Expected camera and xyxy pixel bounds")
    if k in {"pose", "bbox3d", "gaussians"}:
        start = 3 if k == "pose" else 6
        if start == 6 and np.any(a[..., 3:6] <= 0):
            raise ValueError("Non-positive size")
        a = a.astype(np.float32 if k == "gaussians" else float, copy=True)
        q = a[..., start : start + 4]
        norm = np.linalg.norm(q, axis=-1, keepdims=True)
        if np.any(norm < 1e-10) or not np.isfinite(norm).all():
            raise ValueError("Invalid quaternion")
        q /= norm
        if k == "gaussians" and ((a[:, 10:] < 0) | (a[:, 10:] > 1)).any():
            raise ValueError("Expected unit RGBA")
    if s.labels is not None and (
        k not in {"skeleton", "bbox2d", "bbox3d"} or len(s.labels) != shape[0]
    ):
        raise ValueError("Expected one label per joint or box")
    return a


@dataclass
class Samples:
    spec: Stream
    data: np.ndarray
    lookup: np.ndarray
    faces: np.ndarray | None = None
    video: Path | None = None
    counts: np.ndarray | None = None

    def at(self, row):
        i = self.lookup[row]
        if i < 0:
            return None
        return self.data[i] if self.counts is None else self.data[i, : self.counts[i]]

    def describe(self):
        s = self.spec
        info = dict(
            name=s.name,
            type=s.type,
            unit=s.unit,
            shape=list(self.data.shape[1:]),
            dtype=str(self.data.dtype),
            sync="static" if s.static else s.sync,
            missing=int((self.lookup < 0).sum()),
        )
        if self.faces is not None:
            info["triangles"] = len(self.faces)
        return info

    def preview(self):
        s = self.spec
        info = self.describe()
        for key in ("edges", "camera", "labels"):
            if (v := getattr(s, key)) is not None:
                info[key] = v
        if self.video or not len(self.data):
            return info
        if s.type in RASTER:
            info["range"] = [float(self.data.min()), float(self.data.max())]
        elif s.type in GEOMETRY:
            values = self.data[0]
            info["extent"] = np.stack(
                [values[:, :3].min(axis=0), values[:, :3].max(axis=0)], axis=1
            ).tolist()
            if s.type == "mesh":
                faces = self.faces
                if len(faces) > 120000:
                    faces = faces[:: (len(faces) + 119999) // 120000]
                ix, remap = np.unique(faces.ravel(), return_inverse=True)
                values = values[ix]
                info["faces"] = remap.reshape(-1, 3).tolist()
            else:
                values = values[:: max(1, (len(values) + 99999) // 100000)]
            info["rows"] = [values.tolist()]
        elif self.data.size <= 2_000_000 or s.type in {
            "pose",
            "bbox2d",
            "bbox3d",
            "skeleton",
        }:
            info["rows"] = (
                self.data.tolist()
                if self.counts is None
                else [
                    row[:n].tolist()
                    for row, n in zip(self.data, self.counts, strict=True)
                ]
            )
            if not s.static:
                info["lookup"] = self.lookup.tolist()
        return info


def sample(base, s, t, origin):
    if s.type == "video":
        import av

        path = attribute_file(base, s)
        if path.suffix.lower() not in {".mov", ".mp4"}:
            raise ValueError("Expected an MP4 or MOV file")
        with av.open(str(path), format="mov") as f:
            stream = f.streams.video[0]
            count = stream.frames or sum(1 for _ in f.decode(video=0))
            if not count:
                raise ValueError("Empty video")
            x = clock(base, s.timeline, origin)[0] if s.timeline else t
            if count != len(x):
                raise ValueError("Expected one timestamp per video frame")
            proxy = np.broadcast_to(
                np.uint8(0), (count, stream.cctx.height, stream.cctx.width, 3)
            )
        return Samples(s, proxy, align(s, proxy, x, t)[1], video=path)
    if s.type in {"bbox2d", "bbox3d"} and not s.static and isinstance(s.values, list):
        # A detector may return zero or more boxes at each capture time.
        if not all(isinstance(row, list) for row in s.values):
            raise ValueError("Expected a list of boxes per row")
        rows = [
            validate(
                s.model_copy(
                    update=dict(static=True, timeline=None, sync="nearest", labels=None)
                ),
                np.asarray(row),
            )
            if row
            else None
            for row in s.values
        ]
        counts = np.array([len(v) for v in s.values], int)
        width = 4 if s.type == "bbox2d" else 10
        x = clock(base, s.timeline, origin)[0] if s.timeline else t
        if len(x) != len(rows) or (s.type == "bbox2d" and not s.camera):
            raise ValueError("Check box timestamps and camera")
        limit = int(counts.max())
        if s.labels is not None and len(s.labels) != limit:
            raise ValueError("Expected one label per box slot")
        if len(x) * limit * width > 10_000_000:
            raise ValueError("Split this box stream into smaller recordings")
        a = np.zeros((len(x), limit, width), float)
        for j, row in enumerate(rows):
            if row is not None:
                a[j, : len(row)] = row
        return Samples(s, a, align(s, a, x, t)[1], counts=counts)
    raw = read(base, s)
    faces = None
    if isinstance(raw, tuple):
        raw, faces = raw
    a = validate(s, raw)
    if s.type == "mesh":
        faces = checked_indices(read(base, s.faces) if s.faces else faces, 3, len(a))
    if s.type == "text":
        a = np.char.decode(a, "utf8") if a.dtype.kind == "S" else a
    if s.static:
        return Samples(s, a[None], np.zeros(len(t), int), faces)
    x = clock(base, s.timeline, origin)[0] if s.timeline else t
    if len(x) != len(a):
        raise ValueError(f"{s.name} sample/time count mismatch")
    a, ix = align(s, a, x, t)
    return Samples(s, a, ix)


def align(s, a, x, t):
    if not s.timeline:
        return a, np.arange(len(t))
    hi = np.searchsorted(x, t)
    lo = (hi - 1).clip(min=0)
    hi = hi.clip(max=len(x) - 1)
    if s.sync == "previous":
        ix = np.searchsorted(x, t, side="right") - 1
    elif s.sync == "exact":
        ix = np.where(x[hi] == t, hi, -1)
    elif s.sync == "nearest":
        ix = np.where(t - x[lo] <= x[hi] - t, lo, hi)
    else:
        # Never extrapolate a pose beyond the recorded time range.
        ix = np.where((t >= x[0]) & (t <= x[-1]), np.arange(len(t)), -1)
        u = (t.clip(x[0], x[-1]) - x[lo]) / np.where(hi == lo, 1, x[hi] - x[lo])
        v = a.astype(float)
        out = v[lo] + u.reshape((-1,) + (1,) * (a.ndim - 1)) * (v[hi] - v[lo])
        if s.sync == "slerp" and len(x) > 1:
            from scipy.spatial.transform import Rotation, Slerp

            out[:, 3:] = Slerp(x, Rotation.from_quat(v[:, 3:]))(
                t.clip(x[0], x[-1])
            ).as_quat()
        a = out
    return a, ix


def raster(kind, a):

    if kind == "image":
        return a.astype("uint8")
    if kind == "mask":
        return (
            (a.astype("uint64")[..., None] * np.array([113, 179, 233], dtype="uint64"))
            % 256
        ).astype("uint8")
    if kind == "flow":
        x, y = np.moveaxis(a.astype("f"), -1, 0)
        m = np.hypot(x, y)
        hue = np.mod(np.arctan2(y, x) / (2 * np.pi), 1)
        value = (m * (255 / max(float(m.max()), 1e-8))).clip(0, 255)
        hsv = np.stack([hue * 255, np.full_like(m, 255), value], axis=-1).astype(
            "uint8"
        )
        return np.asarray(
            Image.frombytes("HSV", hsv.shape[1::-1], hsv.tobytes()).convert("RGB")
        )
    valid = a > 0
    out = np.zeros((*a.shape, 3), "uint8")
    if valid.any():
        d = a[valid].astype(float)
        pixels = (255 * (d - d.min()) / max(float(np.ptp(d)), 1e-8)).astype("uint8")
        palette = np.array(
            [
                [30, 43, 102],
                [34, 122, 182],
                [31, 199, 177],
                [250, 211, 86],
                [244, 91, 47],
            ]
        )
        out[valid] = np.column_stack(
            [
                np.interp(pixels, np.linspace(0, 255, len(channel)), channel)
                for channel in palette.T
            ]
        )
    return out


class Recording(data.Episode):
    def frame(self, i, cam=None):
        if not 0 <= i < len(self):
            raise IndexError(i)
        item = self.streams[cam or next(iter(self.cameras))]
        a = item.at(i)
        if a is None:
            return Image.new("RGB", item.data.shape[2:0:-1])
        if item.video:
            return data.video_frame(item.video, int(item.lookup[i]))
        return Image.fromarray(raster(item.spec.type, a))

    def rgb_profile(self, cam):
        return 1, []


def load(src):
    from .loaders import manifest

    doc = Manifest.model_validate(manifest(src))
    timeline = doc.timeline or next(
        (s.timeline for s in doc.streams if s.timeline), None
    )
    t, origin = clock(src.path, timeline) if timeline else (np.array([0]), Decimal(0))
    e = Recording(src, t, "measured" if timeline else "index")
    e.streams = {}
    e.meta["origin_s"] = str(origin)
    for s in doc.streams:
        name = s.name
        if name in e.streams or name in ("constructor", "prototype", "__proto__"):
            raise ValueError("Duplicate or reserved stream name")
        item = sample(src.path, s, t, origin)
        e.streams[name] = item
        if s.type in RASTER:
            h, w = item.data.shape[1:3]
            # Shape proxy for calibration. Pixel conversion is deferred to frame().
            e.cameras[name] = np.broadcast_to(np.uint8(0), (len(t), h, w, 3))
        if (
            s.type in ("scalar", "vector", "pose", "matrix", "embedding")
            and item.data[0].size <= 128
            and not item.describe()["missing"]
        ):
            e.arrays[name] = item.data[item.lookup]
        if s.type == "pose":
            points = item.data[item.lookup, :3].copy()
            points[item.lookup < 0] = np.nan
            e.paths[name] = points
        if s.type == "point_cloud":
            e.meta["point_count"] = item.data.shape[1]
    for s in doc.streams:
        if s.type == "bbox2d" and s.camera not in e.cameras:
            raise ValueError("Box camera is not a raster stream")
    return e


def extract(e, q):
    if q.row >= len(e) or q.name not in getattr(e, "streams", {}):
        raise ValueError("Unknown stream or row")
    item = e.streams[q.name]
    if q.part == "faces" and item.faces is None:
        raise ValueError("Not a mesh")
    v = item.at(q.row) if q.part == "values" else item.faces
    result = dict(
        stream=item.describe(),
        origin_s=e.meta["origin_s"],
        t=e.t[q.row].item(),
        row=q.row,
        part=q.part,
        offset=q.offset,
        values=None,
    )
    if v is None:
        return result
    if item.video:
        v = np.asarray(e.frame(q.row, q.name))
    flat = np.asarray(v).reshape(-1)
    if q.offset and q.offset >= flat.size:
        raise ValueError("Offset out of bounds")
    result.update(total=flat.size, values=flat[q.offset : q.offset + q.limit].tolist())
    if q.reference is not None:
        if item.spec.type != "embedding" or q.reference >= len(e):
            raise ValueError("Expected a valid embedding reference")
        ref = item.at(q.reference)
        result["cosine"] = None
        if ref is not None:
            x, y = flat.astype(float), ref.astype(float)
            scale = np.linalg.norm(x) * np.linalg.norm(y)
            if scale:
                result["cosine"] = float(x @ y / scale)
    return result
