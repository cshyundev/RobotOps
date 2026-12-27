"""Mobile UMI's calibrated KB4 rig, in the sample's RDF world."""

import re

import numpy as np

from .geometry import pose
from .util import read


def interpolate(track, capture):
    """Interpolate 10 Hz camera-to-world samples on the capture clock only."""
    from scipy.spatial.transform import Rotation, Slerp

    t = np.asarray(track["capture_ts_ns"])
    capture = np.asarray(capture)
    if (
        len(t) < 2
        or t.dtype.kind not in "iu"
        or capture.dtype.kind not in "iu"
        or capture.ndim != 1
        or not np.all(t[1:] > t[:-1])
    ):
        raise ValueError("head timeline")
    # Subtract in integer space before converting to seconds.
    seconds = (t.astype(np.int64) - int(t[0])) * 1e-9
    target = (capture.astype(np.int64) - int(t[0])) * 1e-9
    xyz = np.column_stack([track[k] for k in "xyz"])
    q = np.column_stack([track[k] for k in ("qx", "qy", "qz", "qw")])
    ok = (
        np.asarray(track["valid"], dtype=bool)
        & np.isfinite(xyz).all(1)
        & np.isclose(np.linalg.norm(q, axis=1), 1, atol=0.001)
    )
    if ok.sum() < 2:
        raise ValueError("head poses")
    lo = np.searchsorted(seconds, target, side="right") - 1
    hi = np.minimum(np.searchsorted(seconds, target), len(t) - 1)
    keep = (
        (target >= seconds[0])
        & (target <= seconds[-1])
        & ok[lo]
        & ok[hi]
        & ((seconds[hi] - seconds[lo]) <= 0.15)
    )
    out = np.full((len(capture), 4, 4), np.nan)
    if keep.any():
        xyz = np.column_stack(
            [np.interp(target[keep], seconds[ok], axis[ok]) for axis in xyz.T]
        )
        rot = Slerp(seconds[ok], Rotation.from_quat(q[ok]))(target[keep])
        out[keep] = pose(rot.as_matrix(), xyz)
    return out


def mobile_specs(e, warnings):
    """Read each lens independently. Never use a gripper pose as a camera pose."""
    import pyarrow.parquet as pq

    root = e.src.options["info"].parent.parent
    sync = root / "calibration/sync.json"
    if not sync.is_file():
        return {}
    devices = read(sync)["cameras"]
    specs = {}
    head = None
    try:
        track = pq.read_table(root / "trajectories/head.parquet")
        head = {
            k: track[k].to_numpy()
            for k in ("capture_ts_ns", "x", "y", "z", "qx", "qy", "qz", "qw", "valid")
        }
    except (ValueError, OSError, KeyError):
        warnings.append("머리 궤적 없음 · 카메라 기준만 지원")
    for name, device, eye, ts in [
        ("head_main", "head", "cam_left", 0),
        ("head_main_stereo_right", "head", "cam_right", 1),
        ("left_hand_up", "left_hand", "cam", None),
        ("right_hand_up", "right_hand", "cam", None),
    ]:
        if name not in e.cameras:
            continue
        try:
            path = devices[device]["calibration"]
            if not re.fullmatch(
                r"calibration/(Stereo|Mono)_\d+/calibration\.json", path
            ):
                raise ValueError("camera path")
            cfg = read(root / path)
            lens = cfg["cameras"][eye]
            if lens["model"] != "fisheye_kb4" or lens["coefficient_order"] != [
                "k1",
                "k2",
                "k3",
                "k4",
            ]:
                raise ValueError("lens")
            spec = specs[name] = dict(
                model="fisheye",
                K=lens["K"],
                D=lens["coefficients"],
                size=lens["image_size"],
            )
            if ts is not None and head is not None:
                if cfg["reference_camera"] != "cam_left":
                    raise ValueError("reference")
                rel = cfg["extrinsics_camera_to_rig"][eye]
                rig = interpolate(head, e.arrays[f"capture_ts_ns.cam{ts}"])
                spec["T_world_camera"] = rig @ pose(rel["R"], rel["t_m"])
        except (KeyError, TypeError, ValueError, IndexError, OSError, OverflowError):
            warnings.append(name + " · Mobile UMI 보정 또는 자세 확인")
    return specs
