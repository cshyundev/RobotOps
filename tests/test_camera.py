import json

import numpy as np
import pytest

from robotops import camera
from robotops.checks import validate
from robotops.data import Episode, Source, load
from robotops.mobile_camera import interpolate
from robotops.util import write
from robotops.viewer import payload

K = np.array([[24, 0, 32], [0, 24, 16], [0, 0, 1]])
RGB = np.zeros((5, 32, 64, 3), np.uint8)


@pytest.fixture
def episode(tmp_path, monkeypatch):
    monkeypatch.setattr(camera, "STATE", tmp_path / "home")
    s = Source("sample", "Local", "sample", tmp_path / "sample.npz")
    return Episode(s, np.arange(5.0), "recorded", cameras=dict(rgb=RGB))


def configure(e, **spec):
    write(e.src.path.with_suffix(".cameras.json"), dict(cameras=dict(rgb=spec)))
    return camera.calibration(e)


def test_static_calibrations_are_not_signal_rows(episode):
    np.savez(episode.src.path, rgb=RGB, K=K, T_world_camera=np.eye(4))
    e = load(episode.src)
    assert len(e) == 5 and not e.arrays
    assert next(c for c in validate(e) if c["key"] == "rows")["status"] == "PASS"
    lens = payload(e)["calibration"]["items"][0]
    assert lens["model"] == "pinhole" and lens["size"] == [64, 32]
    assert lens["K"] == [K.ravel().tolist()] and lens["poses"] == [
        np.eye(4).ravel().tolist()
    ]


def test_ego_pose_and_changing_K(episode):
    episode.cameras = {"ego": RGB}
    episode.meta["K"] = np.tile(K.astype(float), (5, 1, 1))
    episode.meta["K"][1, 0, 0] = np.nan
    a = episode.arrays["camera"] = np.tile(np.eye(4), (5, 1, 1))
    a[:, 0, 3] = np.arange(5)
    a[2, 1, 1] = -1
    c = camera.calibration(episode)
    json.dumps(c, allow_nan=False)
    (item,) = c["items"]
    assert item["K"][1] is None and item["poses"][2] is None
    assert item["poses"][3][3] == 3


def test_no_invented_camera_or_extrinsics(episode):
    assert not camera.calibration(episode)["items"]
    episode.meta["K"] = K
    assert "poses" not in camera.calibration(episode)["items"][0]
    episode.cameras["rgb2"] = RGB
    assert not camera.calibration(episode)["items"]
    episode.arrays["rgb2/K"] = K
    (item,) = camera.calibration(episode)["items"]
    assert item["name"] == "rgb2"


def test_override_precedence_and_360_without_K(episode):
    assert configure(episode, model="360")["items"] == [
        dict(name="rgb", model="equirectangular")
    ]
    write(
        camera.STATE / "cameras/sample.json",
        dict(cameras=dict(rgb=dict(model="wide-fisheye", K=K.tolist(), fov_deg=210))),
    )
    lens = camera.calibration(episode)["items"][0]
    assert (
        lens["model"] == "fisheye" and lens["fov_deg"] == 210 and lens["D"] == [0] * 4
    )


@pytest.mark.parametrize(
    "spec",
    [
        dict(K=[1, 2]),
        dict(size=[640, 480]),
        dict(K=np.zeros((3, 3)).tolist()),
        dict(model="fish"),
        dict(D=[0, 0, 0, 0]),
        dict(model="fisheye", D=[0, 0]),
        dict(model="fisheye", D=[-1, 0, 0, 0]),
        dict(model="fisheye", fov_deg=361),
        dict(T_world_camera=np.diag([1, 1, -1, 1]).tolist()),
        dict(T_world_camera=np.eye(3).tolist()),
        dict(T_world_camera=np.tile(np.eye(4), (3, 1, 1)).tolist()),
        dict(extrinsic=np.eye(4).tolist()),
    ],
)
def test_bad_metadata_preserves_viewer(episode, spec):
    c = configure(episode, **{"K": K.tolist(), **spec})
    assert c["warnings"] and not c["items"]
    assert payload(episode)["cameras"] == ["rgb"]


def test_broken_file_and_unmapped_camera(episode):
    file = episode.src.path.with_suffix(".cameras.json")
    file.write_text("{")
    assert camera.calibration(episode)["warnings"]
    write(file, dict(cameras=dict(wrong=dict(model="360"))))
    assert camera.calibration(episode)["warnings"]


def test_mobile_timeline_gaps_and_rotation():
    origin = 1780000000000000000
    t = origin + np.array([0, 100, 200, 300, 510]) * 10**6
    d = dict(
        capture_ts_ns=t,
        x=np.arange(5),
        y=np.zeros(5),
        z=np.zeros(5),
        qx=np.zeros(5),
        qy=np.zeros(5),
        qz=np.array([0, 1, 0, 0, 0]),
        qw=np.array([1, 0, 1, 1, 1]),
        valid=[True, True, False, True, True],
    )
    out = interpolate(
        d, origin + np.array([-1, 0, 50, 150, 200, 250, 300, 400, 510, 511]) * 10**6
    )
    assert np.isfinite(out).all((1, 2)).tolist() == [
        False,
        True,
        True,
        False,
        False,
        False,
        True,
        False,
        True,
        False,
    ]
    np.testing.assert_allclose(
        out[2, :2, :], [[0, -1, 0, 0.5], [1, 0, 0, 0]], atol=1e-8
    )
    with pytest.raises(ValueError):
        interpolate({**d, "capture_ts_ns": t[::-1]}, t)


def test_mobile_extrinsics_and_missing_wrist_pose(episode, tmp_path):
    import pyarrow as pa
    import pyarrow.parquet as pq

    episode.src.family = "Mobile UMI"
    episode.src.options["info"] = tmp_path / "meta/info.json"
    names = ["head_main", "head_main_stereo_right", "left_hand_up"]
    episode.cameras = dict.fromkeys(names, RGB)
    (tmp_path / "trajectories").mkdir()
    t = np.arange(5) * 100000000
    pq.write_table(
        pa.table(
            dict(
                capture_ts_ns=t,
                x=np.arange(5),
                y=np.zeros(5),
                z=np.zeros(5),
                qx=np.zeros(5),
                qy=np.zeros(5),
                qz=np.zeros(5),
                qw=np.ones(5),
                valid=[True] * 5,
            )
        ),
        tmp_path / "trajectories/head.parquet",
    )
    episode.arrays = {"capture_ts_ns.cam0": t, "capture_ts_ns.cam1": t + 10000000}
    stereo = "calibration/Stereo_32/calibration.json"
    mono = "calibration/Mono_123/calibration.json"
    write(
        tmp_path / "calibration/sync.json",
        dict(
            cameras=dict(
                head=dict(calibration=stereo), left_hand=dict(calibration=mono)
            )
        ),
    )
    lens = dict(
        model="fisheye_kb4",
        K=K.tolist(),
        coefficients=[0] * 4,
        image_size=[64, 32],
        coefficient_order=["k1", "k2", "k3", "k4"],
    )
    left = dict(R=np.eye(3).tolist(), t_m=[0, 0, 0])
    write(
        tmp_path / stereo,
        dict(
            reference_camera="cam_left",
            cameras=dict(cam_left=lens, cam_right=lens),
            extrinsics_camera_to_rig=dict(
                cam_left=left, cam_right={**left, "t_m": [0.06, 0, 0]}
            ),
        ),
    )
    write(tmp_path / mono, dict(cameras=dict(cam=lens)))
    c = camera.calibration(episode)
    assert not c["warnings"]
    a, b, w = c["items"]
    assert a["poses"][2][3] == 2 and b["poses"][2][3] == pytest.approx(2.16)
    assert b["poses"][-1] is None and "poses" not in w


def test_hand_rig_connectivity_and_missing_rows(episode):
    import h5py

    from robotops.viewer import hand_rigs

    episode.src.path = episode.src.path.with_suffix(".hdf5")
    episode.cameras = {"ego": RGB}
    T = np.tile(np.eye(4), (5, 1, 1))
    episode.arrays["camera"] = T
    episode.paths["leftHand"] = T[:, :3, 3]
    with h5py.File(episode.src.path, "w") as f:
        f["transforms/leftIndexFingerKnuckle"] = T
        T[3, 1, 3] = np.nan
        f["transforms/leftIndexFingerTip"] = T
        f["transforms/leftLittleFingerKnuckle"] = T[:-1]
    (rig,) = hand_rigs(episode)
    assert rig["edges"] == [
        ["leftHand", "leftIndexFingerKnuckle"],
        ["leftIndexFingerKnuckle", "leftIndexFingerTip"],
    ]
    assert rig["points"]["leftIndexFingerTip"][3] == [0, None, 0]
    json.dumps(rig, allow_nan=False)


def test_robot_edges_use_link_frames(episode, tmp_path):
    from robotops.viewer import robot_edges

    urdf = tmp_path / "robot.urdf"
    urdf.write_text(
        '<robot name="r"><link name="base"/><link name="arm"/><link name="tool"/><joint name="a" type="revolute"><parent link="base"/><child link="arm"/></joint><joint name="tcp" type="fixed"><parent link="arm"/><child link="tool"/></joint></robot>'
    )
    episode.robot = dict(path=urdf, links=dict.fromkeys(["base", "arm", "tool"]))
    assert robot_edges(episode) == [["base", "arm"], ["arm", "tool"]]
