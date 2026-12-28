"""Viewer calibration. Camera axes are right, down, forward. Distances are metres."""

import re
from functools import lru_cache
from pathlib import Path

import numpy as np

from .data import CAMERA_MATRICES
from .util import STATE, file_stamp, read

MODELS = {
    "pinhole": "pinhole",
    "fisheye": "fisheye",
    "wide-fisheye": "fisheye",
    "equidistant": "fisheye",
    "opencv_fisheye": "fisheye",
    "kb4": "fisheye",
    "fisheye_kb4": "fisheye",
    "360": "equirectangular",
    "equirectangular": "equirectangular",
}


def _size(source):
    if isinstance(source, np.ndarray):
        return [source.shape[2], source.shape[1]]
    if isinstance(source, Path) and source.is_dir():
        from PIL import Image

        with Image.open(source / "0.jpg") as im:
            return list(im.size)
    return _video_size(source, file_stamp(source))


@lru_cache(maxsize=64)
def _video_size(source, stamp):
    import av

    with av.open(str(source)) as movie:
        video = movie.streams.video[0]
        return [video.width, video.height]


def _series(raw, n, dim):
    """Send one matrix for a fixed lens/pose, or a row-aligned list with gaps."""
    v = np.asarray(raw)
    if v.dtype.kind not in "iuf" or v.shape not in ((dim, dim), (n, dim, dim)):
        raise ValueError(f"{dim}×{dim} 행렬 또는 시연 길이와 같은 행렬 목록 필요")
    a = v.astype(float).reshape(-1, dim, dim)
    ok = np.isfinite(a).all(axis=(1, 2))
    if dim == 3:
        ok &= (a[:, 0, 0] > 0) & (a[:, 1, 1] > 0)
        ok &= np.isclose(a[:, 1, 0], 0) & np.isclose(a[:, 2], [0, 0, 1]).all(1)
    else:
        ok &= np.isclose(a[:, 3], [0, 0, 0, 1], atol=1e-5).all(1)
        r = a[:, :3, :3]
        with np.errstate(invalid="ignore", over="ignore"):
            ok &= np.isclose(r.transpose(0, 2, 1) @ r, np.eye(3), atol=1e-3).all((1, 2))
            ok &= np.isclose(np.linalg.det(r), 1, atol=1e-3)
    if not ok.any():
        raise ValueError("유효한 K 없음" if dim == 3 else "유효한 카메라 자세 없음")
    if ok.all() and (len(a) == 1 or (a == a[0]).all()):
        return [a[0].ravel().tolist()]
    return [m.ravel().tolist() if good else None for m, good in zip(a, ok)]


def _lens(spec, source, n):
    model = MODELS.get(str(spec.get("model", "pinhole")).lower())
    if not model:
        raise ValueError("지원하지 않는 렌즈 모델")
    result = dict(model=model)
    if model != "equirectangular":
        result["K"] = _series(spec.get("K"), n, 3)
        w, h = _size(source)
        size = spec.get("size", [w, h])
        if (
            not isinstance(size, list)
            or len(size) != 2
            or not all(type(x) is int and x > 0 for x in size)
            or w <= 0
            or h <= 0
            or abs(size[0] * h / size[1] - w) > 1
        ):
            raise ValueError("K 기준 해상도와 영상 비율 불일치")
        result["size"] = size
    if model == "fisheye":
        w, h = result["size"]
        if any(k and not (0 < k[2] < w and 0 < k[5] < h) for k in result["K"]):
            raise ValueError("어안 주점은 영상 내부에 있어야 함")
        fov = spec.get("fov_deg", 180)
        if type(fov) not in (int, float) or not 0 < fov <= 360:
            raise ValueError("어안 fov_deg 범위는 0 초과 360 이하")
        k = np.asarray(spec.get("D", [0] * 4))
        if k.shape != (4,) or k.dtype.kind not in "iuf" or not np.isfinite(k).all():
            raise ValueError("D에는 어안 계수 4개 필요")
        # Check the derivative throughout the requested cone, including extrema.
        deriv = np.polynomial.Polynomial([1, *(k * [3.0, 5.0, 7.0, 9.0])])
        limit = np.deg2rad(fov / 2) ** 2
        samples = [0, limit] + [
            r.real for r in deriv.deriv().roots() if np.isreal(r) and 0 < r.real < limit
        ]
        if not np.isfinite(deriv(samples)).all() or deriv(samples).min() <= 0:
            raise ValueError("어안 투영이 단조 증가하지 않음 · D와 fov_deg 확인")
        result.update(D=k.tolist(), fov_deg=fov)
    elif "D" in spec or "fov_deg" in spec:
        raise ValueError("D와 fov_deg는 어안 모델 전용")
    if "T_world_camera" in spec:
        result["poses"] = _series(spec["T_world_camera"], n, 4)
    return result


def _overrides(e):
    if e.src.family == "Demo":
        return {}
    path = e.src.path.with_suffix(".cameras.json")
    if re.fullmatch(r"[\w.-]+", e.src.id):
        local = STATE / "cameras" / (e.src.id + ".json")
        if local.is_file():
            path = local
    if not path.is_file():
        return {}
    if path.stat().st_size > 32 * 2**20:
        raise ValueError("카메라 설정 파일이 32 MiB를 넘음")
    cfg = read(path)
    if not isinstance(cfg, dict) or not isinstance(cfg.get("cameras"), dict):
        raise ValueError("cameras 객체 필요")
    return cfg["cameras"]


def calibration(e):
    """Optional per-view settings. An unreadable calibration must not break RGB."""
    if hasattr(e, "window_calibration"):
        return e.window_calibration
    items, warnings = [], []
    if not e.cameras:
        return dict(items=items, warnings=warnings)
    try:
        overrides = {
            name: item.spec.calibration
            for name, item in getattr(e, "streams", {}).items()
            if item.spec.calibration is not None
        } | _overrides(e)
    except (OSError, ValueError, RecursionError):
        return dict(items=[], warnings=["카메라 설정 파일을 읽을 수 없음"])
    if overrides.keys() - e.cameras.keys():
        warnings.append("설정에 영상과 일치하지 않는 카메라 이름이 있음")
    native = {}
    if e.src.family == "Mobile UMI" and "info" in e.src.options:
        from .mobile_camera import mobile_specs

        try:
            native = mobile_specs(e, warnings)
        except (
            KeyError,
            TypeError,
            ValueError,
            OSError,
            AttributeError,
            RecursionError,
        ):
            warnings.append("Mobile UMI 카메라 보정 확인")
    fields = {**e.arrays, **e.meta.get("camera_static", {})}
    for name, source in e.cameras.items():
        spec = native.get(name, {})
        if len(e.cameras) == 1 and "K" in e.meta:
            spec["K"] = e.meta["K"]
            if name == "ego" and "camera" in e.arrays:
                spec["T_world_camera"] = e.arrays["camera"]
        for prefix in (["", "camera/"] if len(e.cameras) == 1 else []) + [name + "/"]:
            for key in CAMERA_MATRICES:
                if prefix + key in fields:
                    spec["K" if key == "intrinsic" else key] = fields[prefix + key]
        if "K" not in spec and name not in overrides:
            continue
        try:
            override = overrides.get(name, {})
            if not isinstance(override, dict) or override.keys() - {
                "K",
                "model",
                "size",
                "D",
                "fov_deg",
                "T_world_camera",
            }:
                raise ValueError("카메라 설정 키 확인")
            if (
                "model" in override
                and MODELS.get(str(override["model"]).lower()) != "fisheye"
            ):
                spec.pop("D", None)
            spec.update(override)
            item = _lens(spec, source, len(e))
            items.append(dict(name=name, **item))
        except (
            ValueError,
            OSError,
            TypeError,
            OverflowError,
            IndexError,
            RuntimeError,
            np.linalg.LinAlgError,
        ) as ex:
            note = str(ex) if type(ex) is ValueError else ""
            warnings.append(f"{name} · {note[:90] or '렌즈 설정 또는 영상 확인'}")
    return dict(items=items, warnings=warnings)
