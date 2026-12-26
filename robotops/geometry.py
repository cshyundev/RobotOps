"""SI units. T_parent_child maps a point in child into parent. xyzw."""

import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation


def pose(rotation, xyz):
    r = np.asarray(rotation)
    t = np.broadcast_to(
        np.eye(4), (*np.broadcast_shapes(r.shape[:-2], np.shape(xyz)[:-1]), 4, 4)
    ).copy()
    t[..., :3, :3] = r
    t[..., :3, 3] = xyz
    return t


def inverse(T):
    r = np.swapaxes(T[..., :3, :3], -2, -1)
    return pose(r, -(r @ T[..., :3, 3, None])[..., 0])


def project(K, xyz):
    uv = np.asarray(xyz) @ np.asarray(K).T
    return np.divide(
        uv[..., :2],
        uv[..., 2:],
        out=np.full(uv.shape[:-1] + (2,), np.nan),
        where=uv[..., 2:] > 0,
    )


def origin(node):
    o = node.find("origin")
    if o is None:
        return np.eye(4)
    return pose(
        Rotation.from_euler(
            "xyz", np.fromstring(o.get("rpy", "0 0 0"), sep=" ")
        ).as_matrix(),
        np.fromstring(o.get("xyz", "0 0 0"), sep=" "),
    )


@lru_cache(maxsize=8)
def robot(path):
    xml = ET.parse(path).getroot()
    links = {x.get("name") for x in xml.findall("link")}
    edges = []
    for j in xml.findall("joint"):
        a = j.find("axis")
        limit = j.find("limit")
        edges.append(
            dict(
                name=j.get("name"),
                kind=j.get("type"),
                parent=j.find("parent").get("link"),
                child=j.find("child").get("link"),
                T=origin(j),
                axis=np.fromstring(a.get("xyz") if a is not None else "1 0 0", sep=" "),
                limits={}
                if limit is None
                else {k: float(v) for k, v in limit.attrib.items()},
            )
        )
    (root,) = links - {j["child"] for j in edges}
    return root, edges


def fk(path, angles, names):
    root, edges = robot(path)
    links = {root: np.broadcast_to(np.eye(4), (len(angles), 4, 4))}
    idx = {str(k): i for i, k in enumerate(names)}
    todo = edges.copy()
    while todo:
        start = len(todo)
        for j in todo.copy():
            if j["parent"] not in links:
                continue
            t = links[j["parent"]] @ j["T"]
            if j["kind"] != "fixed":
                v = angles[:, idx[j["name"]], None] * j["axis"]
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


@lru_cache(maxsize=5)
def mesh_data(path):
    import trimesh

    base = Path(path).resolve().parent
    res = []
    for link in ET.parse(path).getroot().findall("link"):
        for vis in link.findall("visual"):
            m = vis.find("geometry/mesh")
            if m is None:
                continue
            p = (base / m.get("filename").removeprefix("package://")).resolve()
            if not p.is_relative_to(base) or not p.is_file():
                continue
            obj = trimesh.load(p, force="mesh", process=False, skip_materials=True)
            obj.merge_vertices(merge_tex=True, merge_norm=True)
            if len(obj.faces) > 3500:
                obj = obj.simplify_quadric_decimation(face_count=3500)
            obj.apply_scale(np.fromstring(m.get("scale", "1 1 1"), sep=" "))
            obj.apply_transform(origin(vis))
            res.append(
                dict(
                    link=link.get("name"),
                    v=obj.vertices.round(5).ravel().tolist(),
                    f=obj.faces.ravel().tolist(),
                )
            )
    return res
