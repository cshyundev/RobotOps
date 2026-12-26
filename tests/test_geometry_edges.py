import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from robotops.geometry import fk, inverse, pose, project, robot


def urdf(file, axis="2 0 0", kind="prismatic", extra="", xyz="0 0 0"):
    file.write_text(f'''<robot name="fixture">
        <link name="root"/><link name="slide"/>
        <joint name="a" type="{kind}">
          <parent link="root"/><child link="slide"/>
          <origin xyz="{xyz}"/><axis xyz="{axis}"/>
        </joint>
        {extra}
        </robot>''')
    return file


def test_normalized_axis_and_updated_file(tmp_path):
    p = urdf(tmp_path / "slide.urdf")
    q = np.array([[0.2]])
    np.testing.assert_allclose(fk(p, q, ["a"])["slide"][0, :3, 3], [0.2, 0, 0])
    urdf(p, axis="0 1 0", xyz="1 0 0")
    np.testing.assert_allclose(fk(p, q, ["a"])["slide"][0, :3, 3], [1, 0.2, 0])


def test_revolute_axis_normalization(tmp_path):
    p = urdf(tmp_path / "joint.urdf", "0 0 3", "continuous")
    x = np.array([-0.23, 0.1, 1.7, 0.0])
    out = fk(p, x[:, None], ["a"])["slide"]
    np.testing.assert_allclose(
        out[:, :3, :3],
        np.stack([Rotation.from_euler("z", float(angle)).as_matrix() for angle in x]),
        atol=1e-11,
    )


@pytest.mark.parametrize("axis", ["0 0 0", "0 1", "nan 0 0", "a b c"])
def test_invalid_axis(tmp_path, axis):
    with pytest.raises(ValueError):
        robot(urdf(tmp_path / "x.urdf", axis=axis))


def test_fk_invalid_mapping(tmp_path):
    p = urdf(tmp_path / "joint.urdf")
    for q, names in [
        (np.zeros((1, 2)), ["a", "a"]),
        (np.zeros((1, 1)), ["b"]),
        (np.zeros((2, 2)), ["a"]),
        (np.array([[np.nan]]), ["a"]),
    ]:
        with pytest.raises(ValueError):
            fk(p, q, names)


def test_mimic_derived_from_leader(tmp_path):
    p = urdf(
        tmp_path / "mirror.urdf",
        axis="1 0 0",
        extra="""
     <link name="other"/>
     <joint name="b" type="prismatic"><parent link="root"/><child link="other"/>
     <axis xyz="1 0 0"/><mimic joint="a" multiplier="-1" offset="0.01"/></joint>""",
    )
    mirrored = fk(p, np.array([[0.02], [0.03]]), ["a"])
    np.testing.assert_allclose(mirrored["other"][:, 0, 3], [-0.01, -0.02])


def test_bad_topology(tmp_path):
    p = urdf(
        tmp_path / "repeat.urdf",
        extra="""<joint name="duplicate" type="fixed"><parent link="root"/><child link="slide"/></joint>""",
    )
    with pytest.raises(ValueError):
        robot(p)


def test_projection_batch():
    k = np.array(
        [[[2, 0, 3], [0, 3, 4], [0, 0, 1]], [[1, 0, 5], [0, 2, 2], [0, 0, 1]]], float
    )
    cloud = np.array([[[1, 2, 2], [3, 2, 0]], [[2, 3, 1], [1, 2, -1]]])
    uv = project(k, cloud)
    np.testing.assert_allclose(uv[:, 0], [[4, 7], [7, 8]])
    assert np.isnan(uv[:, 1]).all()
    np.testing.assert_allclose(project(k, cloud[:, 0]), uv[:, 0])


def test_pose_dimensions():
    with pytest.raises(ValueError):
        pose(np.ones(3), np.zeros(3))
    with pytest.raises(ValueError):
        inverse(np.eye(3))


def test_planar_chain_against_closed_form(tmp_path):
    p = tmp_path / "planar.urdf"
    p.write_text("""<robot name="xy"><link name="base"/><link name="arm"/><link name="elbow"/><link name="tip"/>
    <joint type="fixed" name="tool"><parent link="elbow"/><child link="tip"/><origin xyz="0.25 0 0"/></joint>
    <joint type="revolute" name="wrist"><parent link="arm"/><child link="elbow"/><axis xyz="0 0 1"/><origin xyz="0.4 0 0"/></joint>
    <joint type="revolute" name="shoulder"><parent link="base"/><child link="arm"/><axis xyz="0 0 1"/></joint>
    </robot>""")
    a, b = np.random.default_rng(23).uniform(-np.pi, np.pi, (2, 1024))
    pred = fk(p, np.column_stack([b, a]), ["wrist", "shoulder"])["tip"]
    expected = np.column_stack(
        [0.4 * np.cos(a) + 0.25 * np.cos(a + b), 0.4 * np.sin(a) + 0.25 * np.sin(a + b)]
    )
    np.testing.assert_allclose(pred[:, :2, 3], expected, atol=1e-12, rtol=0)
    np.testing.assert_allclose(
        pred @ inverse(pred), np.broadcast_to(np.eye(4), pred.shape), atol=1e-12
    )
