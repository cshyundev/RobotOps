"""SI units. T_parent_child maps a point in child into parent. xyzw."""

import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation

from .util import file_stamp


def pose(rotation, xyz):
    r = np.asarray(rotation)
    if r.shape[-2:] != (3, 3) or np.shape(xyz)[-1:] != (3,):
        raise ValueError("Expected rotation (...,3,3) and translation (...,3)")
    t = np.broadcast_to(
        np.eye(4), (*np.broadcast_shapes(r.shape[:-2], np.shape(xyz)[:-1]), 4, 4)
    ).copy()
    t[..., :3, :3] = r
    t[..., :3, 3] = xyz
    return t


def inverse(T):
    T = np.asarray(T)
    if T.shape[-2:] != (4, 4):
        raise ValueError("Expected homogeneous transform (...,4,4)")
    r = np.swapaxes(T[..., :3, :3], -2, -1)
    return pose(r, -(r @ T[..., :3, 3, None])[..., 0])


def project(K, xyz):
    """Project matched points (...,3) or per-camera clouds (...,N,3)."""
    K = np.asarray(K, dtype=float)
    points = np.asarray(xyz, dtype=float)
    if K.shape[-2:] != (3, 3) or points.shape[-1:] != (3,):
        raise ValueError("Expected intrinsics (...,3,3) and points (...,3)")
    if points.ndim >= K.ndim:
        K = K[..., None, :, :]
    with np.errstate(invalid="ignore"):
        uv = (K @ points[..., None])[..., 0]
    return np.divide(
        uv[..., :2],
        uv[..., 2:],
        out=np.full(uv.shape[:-1] + (2,), np.nan),
        where=(uv[..., 2:] > 0) & np.isfinite(uv).all(-1, keepdims=True),
    )


def vector(text):
    v = np.array(text.split(), float)
    if v.shape != (3,) or not np.isfinite(v).all():
        raise ValueError("URDF vector must contain three finite numbers")
    return v


def origin(node):
    o = node.find("origin")
    if o is None:
        return np.eye(4)
    return pose(
        Rotation.from_euler("xyz", vector(o.get("rpy", "0 0 0"))).as_matrix(),
        vector(o.get("xyz", "0 0 0")),
    )


def robot(path):
    return _robot(Path(path).read_bytes())


@lru_cache(maxsize=8)
def _robot(data):
    xml = ET.fromstring(data)
    nodes = xml.findall("link")
    links = {x.get("name") for x in nodes}
    if len(links) != len(nodes) or not all(links):
        raise ValueError("Missing or duplicate link name")
    edges = []
    seen = set()
    children = set()
    for j in xml.findall("joint"):
        name = j.get("name")
        kind = j.get("type")
        if not name or name in seen:
            raise ValueError("Missing or duplicate joint name")
        seen.add(name)
        if kind not in ("fixed", "revolute", "continuous", "prismatic"):
            raise ValueError(f"Unsupported joint type {kind}")
        if j.find("parent") is None or j.find("child") is None:
            raise ValueError(f"Missing link in joint {name}")
        parent = j.find("parent").get("link")
        child = j.find("child").get("link")
        if (
            parent not in links
            or child not in links
            or child in children
            or child == parent
        ):
            raise ValueError(f"Invalid link in joint {name}")
        children.add(child)
        a = j.find("axis")
        axis = vector(a.get("xyz", "1 0 0") if a is not None else "1 0 0")
        if kind != "fixed":
            length = np.linalg.norm(axis)
            if not np.isfinite(length) or length <= 1e-12:
                raise ValueError(f"Invalid axis in joint {name}")
            axis = axis / length
        limit = j.find("limit")
        limits = {} if limit is None else {k: float(v) for k, v in limit.attrib.items()}
        if not all(np.isfinite(list(limits.values()))) or limits.get(
            "lower", -np.inf
        ) > limits.get("upper", np.inf):
            raise ValueError(f"Invalid limits in joint {name}")
        mimic = j.find("mimic")
        follow = None
        if mimic is not None:
            follow = (
                mimic.get("joint"),
                float(mimic.get("multiplier", 1)),
                float(mimic.get("offset", 0)),
            )
            if not np.isfinite(follow[1:]).all():
                raise ValueError("Invalid mimic parameters")
        edges.append(
            dict(
                name=name,
                kind=kind,
                parent=parent,
                child=child,
                T=origin(j),
                axis=axis,
                limits=limits,
                mimic=follow,
            )
        )
    roots = links - children
    if len(roots) != 1:
        raise ValueError("URDF must have one root")
    root = next(iter(roots))
    reachable = {root}
    while len(reachable) < len(links):
        size = len(reachable)
        reachable.update(j["child"] for j in edges if j["parent"] in reachable)
        if size == len(reachable):
            raise ValueError("Disconnected URDF links or cycle")
    movable = {j["name"]: j for j in edges if j["kind"] != "fixed"}
    for entry in movable.values():
        chain = set()
        while entry["mimic"]:
            chain.add(entry["name"])
            ref = entry["mimic"][0]
            if ref not in movable or ref in chain:
                raise ValueError("Invalid mimic reference")
            entry = movable[ref]
    return root, edges


def fk(path, angles, names):
    root, edges = robot(path)
    names = list(map(str, names))
    angles = np.asarray(angles, dtype=float)
    if (
        angles.ndim != 2
        or angles.shape[1] != len(names)
        or len(set(names)) != len(names)
        or not np.isfinite(angles).all()
    ):
        raise ValueError("One finite column per distinct joint name required")
    links = {root: np.broadcast_to(np.eye(4), (len(angles), 4, 4))}
    columns = {k: angles[:, i] for i, k in enumerate(names)}
    joints = {j["name"]: j for j in edges}

    def column(name):
        if name not in columns:
            mimic = joints[name]["mimic"]
            if not mimic:
                raise ValueError(f"Missing joint {name}")
            leader, multiplier, offset = mimic
            columns[name] = column(leader) * multiplier + offset
        return columns[name]

    todo = edges.copy()
    while todo:
        start = len(todo)
        for j in todo.copy():
            if j["parent"] not in links:
                continue
            t = links[j["parent"]] @ j["T"]
            if j["kind"] != "fixed":
                v = column(j["name"])[:, None] * j["axis"]
                if j["kind"] == "prismatic":
                    t = t @ pose(np.eye(3), v)
                elif j["kind"] in ("revolute", "continuous"):
                    t = t @ pose(Rotation.from_rotvec(v).as_matrix(), [0, 0, 0])
                else:
                    raise ValueError(j["kind"])
            links[j["child"]] = t
            todo.remove(j)
        if len(todo) == start:
            raise ValueError("Invalid URDF tree")
    return links


def _mesh_path(base, mesh):
    filename = mesh.get("filename", "").removeprefix("package://")
    if not filename:
        return None
    path = (base / filename).resolve()
    return path if path.is_relative_to(base) else None


def visuals(path):
    path = Path(path).resolve()
    xml = path.read_bytes()
    signatures = []
    for mesh in ET.fromstring(xml).findall("link/visual/geometry/mesh"):
        try:
            file = _mesh_path(path.parent, mesh)
            if file is not None:
                signatures.append(file_stamp(file))
        except (OSError, RuntimeError, ValueError):
            # Resolve other parts even if one path cannot be inspected or cached.
            return _meshes.__wrapped__(path, xml, ())
    return _meshes(path, xml, tuple(signatures))


def mesh_data(path):
    return visuals(path)["parts"]


def _dimension(shape, key):
    value = float(shape.get(key, "nan"))
    if not np.isfinite(value) or value <= 0:
        raise ValueError("Expected a positive visual dimension")
    return value


def _visual_shape(shape, base):
    import trimesh

    if shape.tag == "box":
        size = vector(shape.get("size", ""))
        if np.any(size <= 0):
            raise ValueError("Expected positive box dimensions")
        return trimesh.creation.box(extents=size)
    if shape.tag == "sphere":
        return trimesh.creation.icosphere(
            subdivisions=2, radius=_dimension(shape, "radius")
        )
    if shape.tag == "cylinder":
        return trimesh.creation.cylinder(
            radius=_dimension(shape, "radius"),
            height=_dimension(shape, "length"),
            sections=32,
        )
    if shape.tag != "mesh":
        raise ValueError("Unsupported visual shape")
    path = _mesh_path(base, shape)
    if path is None or not path.is_file():
        raise ValueError("Missing mesh file")
    obj = trimesh.load(path, force="mesh", process=False, skip_materials=True)
    if not len(obj.faces) or not np.isfinite(obj.vertices).all():
        raise ValueError("Invalid mesh")
    obj.merge_vertices(merge_tex=True, merge_norm=True)
    if len(obj.faces) > 3500:
        obj = obj.simplify_quadric_decimation(face_count=3500)
    scale = vector(shape.get("scale", "1 1 1"))
    if np.any(scale == 0):
        raise ValueError("Zero mesh scale")
    obj.apply_scale(scale)
    return obj


@lru_cache(maxsize=5)
def _meshes(path, xml, signatures):
    parts = []
    warnings = []
    for link in ET.fromstring(xml).findall("link"):
        name = link.get("name")
        for i, vis in enumerate(link.findall("visual")):
            try:
                shapes = vis.findall("geometry/*")
                if len(shapes) != 1:
                    raise ValueError("Expected one shape")
                obj = _visual_shape(shapes[0], path.parent)
                obj.apply_transform(origin(vis))
                if (
                    not np.isfinite(obj.vertices).all()
                    or not len(obj.faces)
                    or obj.faces.min() < 0
                    or obj.faces.max() >= len(obj.vertices)
                ):
                    raise ValueError("Invalid vertices or faces")
                parts.append(
                    dict(
                        link=name,
                        v=obj.vertices.round(5).ravel().tolist(),
                        f=obj.faces.ravel().tolist(),
                    )
                )
            except Exception as ex:
                warnings.append(
                    f"{name} · 형상 {i + 1} 표시 불가 ({type(ex).__name__})"
                )
    return dict(parts=parts, warnings=warnings)
