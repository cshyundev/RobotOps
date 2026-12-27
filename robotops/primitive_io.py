"""Readers for the versioned primitive manifest. No executable deserialization."""

import json
from pathlib import Path
from typing import Annotated, Literal

import numpy as np
import yaml
from pydantic import Field, model_validator

from .workspace_schema import Request

Name = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$")]
Kind = Literal[
    "scalar",
    "vector",
    "text",
    "image",
    "video",
    "matrix",
    "pose",
    "skeleton",
    "depth",
    "mask",
    "flow",
    "embedding",
    "bbox2d",
    "bbox3d",
    "point_cloud",
    "mesh",
    "gaussians",
]
GEOMETRY = {"point_cloud", "mesh", "gaussians"}
RASTER = {"image", "video", "depth", "mask", "flow"}


class Array(Request):
    values: list | int | float | str | None = None
    file: str | None = None
    key: str | None = None

    @model_validator(mode="after")
    def one_input(self):
        if self.values is not None:
            if self.file is not None or self.key is not None:
                raise ValueError("Choose values or a file/key")
        elif not (self.file or self.key):
            raise ValueError("Missing array input")
        return self


class Timeline(Array):
    unit: Literal["s", "ms", "us", "ns"] = "s"


class Stream(Array):
    name: Name
    type: Kind
    static: bool = False
    timeline: Timeline | None = None
    sync: Literal["nearest", "previous", "linear", "slerp", "exact"] = "nearest"
    camera: Name | None = None
    edges: list[list[int]] | None = None
    faces: Array | None = None
    labels: list[str] | None = None
    unit: str = Field(default="", max_length=48)
    calibration: dict | None = None

    @model_validator(mode="after")
    def related_fields(self):
        if self.type == "video" and (
            not self.file or self.key or self.static or self.sync in {"slerp", "linear"}
        ):
            raise ValueError("Video requires a file and discrete frame selection")
        if self.calibration is not None and self.type not in RASTER:
            raise ValueError("Calibration requires an image stream")
        if (
            self.edges is not None
            and self.type != "skeleton"
            or self.faces is not None
            and self.type != "mesh"
            or self.camera is not None
            and self.type != "bbox2d"
        ):
            raise ValueError("Unexpected geometry attributes")
        return self


class Manifest(Request):
    version: Literal[1]
    timeline: Timeline | None = None
    streams: list[Stream] = Field(min_length=1, max_length=128)


def parse(path):
    if path.stat().st_size > 16 << 20:
        raise ValueError("Manifest exceeds 16 MiB")
    try:
        raw = path.read_text()
        if path.suffix == ".json":
            return json.loads(raw)
        if any(isinstance(t, yaml.tokens.AliasToken) for t in yaml.scan(raw)):
            raise ValueError("YAML aliases are not allowed")
        return yaml.safe_load(raw)
    except (yaml.YAMLError, RecursionError) as ex:
        raise ValueError("Invalid manifest") from ex


def attribute_file(base, ref):
    if ref.file is None or ref.file == ".":
        if not base.is_file():
            raise ValueError("Supply a file for a directory source")
        return base
    if not base.is_dir():
        raise ValueError("For relative files register the enclosing directory")
    relative = Path(ref.file)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("Expected a file inside the dataset")
    path = base / relative
    if path.resolve(strict=True) != path or not path.is_file():
        raise ValueError("Expected a regular file inside the dataset")
    return path


def hdf(path, key):
    import h5py

    with h5py.File(path, "r") as f:
        obj = f
        for part in key.strip("/").split("/"):
            if not isinstance(obj, h5py.Group) or not isinstance(
                obj.get(part, getlink=True), h5py.HardLink
            ):
                raise ValueError("Expected an internal HDF5 path")
            obj = obj[part]
        if not isinstance(obj, h5py.Dataset) or obj.is_virtual or obj.external:
            raise ValueError("Expected a self-contained HDF5 dataset")
        if obj.dtype.kind not in "iufbS":
            raise ValueError("Expected a numeric or fixed string dataset")
        return obj[()]


def read(base, ref):
    if ref.values is not None:
        return np.asarray(ref.values)
    path = attribute_file(base, ref)
    ext = path.suffix.lower()
    if ref.key:
        if ext == ".npz":
            with np.load(path, allow_pickle=False) as f:
                return f[ref.key]
        if ext in {".h5", ".hdf5"}:
            return np.asarray(hdf(path, ref.key))
    elif ext == ".npy":
        return np.load(path, allow_pickle=False, mmap_mode="r")
    elif ext in {".png", ".jpg", ".jpeg"}:
        from PIL import Image

        with Image.open(path) as im:
            return np.asarray(im)
    elif ext in {".csv", ".txt"}:
        return np.loadtxt(path, delimiter="," if ext == ".csv" else None, ndmin=2)
    elif ext in {".obj", ".stl", ".ply", ".splat"} and isinstance(ref, Stream):
        if ref.type == "gaussians":
            return splats(path)
        if ref.type in {"mesh", "point_cloud"} and ext != ".splat":
            import trimesh

            # Never resolve OBJ material libraries or texture paths.
            with path.open("rb") as f:
                geo = trimesh.load(
                    f,
                    file_type=ext[1:],
                    process=False,
                    skip_materials=True,
                    force="mesh" if ref.type == "mesh" else None,
                )
            if ref.type == "mesh":
                if not hasattr(geo, "faces"):
                    raise ValueError("Expected triangle faces")
                return np.asarray(geo.vertices), np.asarray(geo.faces)
            if getattr(geo.visual, "kind", None) == "vertex":
                return np.column_stack([geo.vertices, geo.visual.vertex_colors[:, :3]])
            return np.asarray(geo.vertices)
    raise ValueError(f"Unsupported file/key for {ext}")


def splats(path):
    """Return xyz, physical scales, xyzw, sRGB and alpha (unit range)."""
    if path.suffix.lower() == ".splat":
        if path.stat().st_size % 32:
            raise ValueError("Invalid .splat length")
        rows = np.fromfile(
            path, dtype=[("p", "<f4", 6), ("c", "u1", 4), ("q", "u1", 4)]
        )
        return np.column_stack(
            [
                rows["p"],
                (rows["q"][:, [1, 2, 3, 0]].astype("f") - 128) / 128,
                rows["c"] / np.float32(255),
            ]
        )
    with path.open("rb") as f:
        fields = []
        count = fmt = None
        for _ in range(1024):
            line = f.readline(1024).decode("ascii").strip().split()
            if line == ["end_header"]:
                break
            if line[:1] == ["format"]:
                fmt = line[1:2]
            if line[:2] == ["element", "vertex"] and len(line) == 3:
                count = int(line[2])
            elif line[:1] == ["element"]:
                raise ValueError("Expected a vertex-only Gaussian PLY")
            if line[:1] == ["property"]:
                if len(line) != 3 or line[1] not in ("float", "float32"):
                    raise ValueError("Expected float properties")
                fields.append(line[2])
        else:
            raise ValueError("Missing PLY header")
        if not count or count < 0 or not fields or len(set(fields)) != len(fields):
            raise ValueError("Invalid Gaussian vertex table")
        if fmt == ["ascii"]:
            a = np.loadtxt(f, dtype="f", ndmin=2)
        elif fmt == ["binary_little_endian"]:
            if path.stat().st_size - f.tell() != 4 * count * len(fields):
                raise ValueError("Gaussian PLY size mismatch")
            a = np.memmap(
                path, mode="r", dtype="<f4", offset=f.tell(), shape=(count, len(fields))
            )
        else:
            raise ValueError("Unsupported PLY encoding")
    if a.shape != (count, len(fields)):
        raise ValueError("Gaussian PLY count mismatch")

    def take(*names):
        return a[:, [fields.index(k) for k in names]]

    return np.column_stack(
        [
            take("x", "y", "z"),
            np.exp(take("scale_0", "scale_1", "scale_2")),
            take("rot_1", "rot_2", "rot_3", "rot_0"),
            np.clip(
                0.5 + 0.28209479177387814 * take("f_dc_0", "f_dc_1", "f_dc_2"), 0, 1
            ),
            1 / (1 + np.exp(-np.clip(take("opacity"), -80, 80))),
        ]
    )
