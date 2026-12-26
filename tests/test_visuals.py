"""URDF visual dimensions, model refresh and partial-geometry diagnostics."""

import os

import numpy as np
import pytest

from robotops import geometry


def fixture(path, geometries):
    links = []
    for i, shape in enumerate(geometries):
        links.append(
            f'<link name="part{i}"><visual><origin xyz="2 3 4" rpy="0 0 1.5707963267948966"/><geometry>{shape}</geometry></visual></link>'
        )
    path.write_text('<robot name="rig">' + "".join(links) + "</robot>")
    return path


def bounds(part):
    vertices = np.asarray(part["v"]).reshape(-1, 3)
    faces = np.asarray(part["f"]).reshape(-1, 3)
    assert faces.size and faces.min() >= 0 and faces.max() < len(vertices)
    return vertices.min(axis=0), vertices.max(axis=0)


def test_same_size_replaced_mesh_must_refresh(tmp_path):
    path = fixture(
        tmp_path / "scene.urdf", ['<mesh filename="body.obj" scale="2 1 1"/>']
    )
    file = tmp_path / "body.obj"
    file.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
    original = file.stat()
    first = geometry.mesh_data(path)[0]
    replacement = tmp_path / "new.obj"
    replacement.write_text(file.read_text().replace("v 1", "v 3"))
    os.utime(replacement, ns=(original.st_atime_ns, original.st_mtime_ns))
    replacement.replace(file)
    second = geometry.mesh_data(path)[0]
    np.testing.assert_allclose(bounds(first)[1], [2, 5, 4])
    np.testing.assert_allclose(bounds(second)[1], [2, 9, 4])


def test_visual_shapes_follow_link_origin(tmp_path):
    path = fixture(
        tmp_path / "shapes.urdf",
        [
            '<box size="2 4 6"/>',
            '<cylinder radius="2" length="3"/>',
            '<sphere radius="1.5"/>',
        ],
    )
    parts = geometry.mesh_data(path)
    assert len(parts) == 3
    for i, half in enumerate(([2, 1, 3], [2, 2, 1.5], [1.5, 1.5, 1.5])):
        assert parts[i]["link"] == f"part{i}"
        center = np.array([2, 3, 4])
        low, high = bounds(parts[i])
        np.testing.assert_allclose(low, center - half)
        np.testing.assert_allclose(high, center + half)


@pytest.mark.parametrize(
    "invalid",
    [
        '<box size="0 1 2"/>',
        '<sphere radius="nan"/>',
        '<cylinder radius="1" length="-2"/>',
        '<capsule radius=".4"/>',
        "<mesh/>",
        '<mesh filename="missing.obj"/>',
        '<mesh filename="broken.obj"/>',
    ],
)
def test_invalid_visual_does_not_hide_other_parts(tmp_path, invalid):
    path = fixture(tmp_path / "mixed.urdf", [invalid, '<box size="2 1 3"/>'])
    (tmp_path / "broken.obj").write_text("bad geometry")
    view = geometry.visuals(path)
    assert [part["link"] for part in view["parts"]] == ["part1"]
    assert len(view["warnings"]) == 1 and "part0" in view["warnings"][0]


def test_collision_shapes_are_not_drawn_as_visuals(tmp_path):
    path = tmp_path / "collision_only.urdf"
    path.write_text(
        '<robot name="rig"><link name="base"><collision><geometry><sphere radius="1"/></geometry></collision></link></robot>'
    )
    assert not geometry.mesh_data(path)


def test_visual_file_below_non_directory(tmp_path):
    (tmp_path / "model").write_text("file, not a directory")
    path = fixture(
        tmp_path / "mixed.urdf",
        ['<mesh filename="model/body.obj"/>', '<sphere radius="1"/>'],
    )
    view = geometry.visuals(path)
    assert [part["link"] for part in view["parts"]] == ["part1"]
    assert len(view["warnings"]) == 1
