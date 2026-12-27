"""Checks return evidence, frame rows and applicability. No inferred task success."""

import numpy as np

from .geometry import robot
from .util import read, sha


def windows(t, mask, horizon):
    t = np.asarray(t, dtype=float)
    mask = np.asarray(mask)
    if (
        not np.isfinite(horizon)
        or horizon <= 0
        or t.ndim != 1
        or not np.isfinite(t).all()
        or not (t[1:] > t[:-1]).all()
    ):
        raise ValueError("finite positive horizon and increasing finite times required")
    if mask.shape != t.shape or not np.isin(mask, [0, 1]).all():
        raise ValueError("one binary validity value per timestamp required")
    # Permit a one-ULP difference at a boundary, but never a zero-duration window.
    target = np.maximum(np.nextafter(t + horizon, -np.inf), np.nextafter(t, np.inf))
    end = np.searchsorted(t, target)
    end = end[end < len(t)]
    invalid = np.r_[0, np.cumsum(~np.asarray(mask, bool))]
    return invalid[end + 1] == invalid[: len(end)]


def wide_integer(a):
    # JavaScript numbers only represent every integer through 2**53 - 1.
    return (
        a.dtype.kind in "iu"
        and a.dtype.itemsize == 8
        and (int(a.max()) >= 2**53 or int(a.min()) <= -(2**53))
    )


def label_spans(labels, origin_ms=0):
    spans = np.empty((len(labels), 2), float)
    broken = []
    for i, entry in enumerate(labels):
        try:
            for j, k in enumerate(("start_ms", "end_ms")):
                value = entry[k]
                if isinstance(value, bool) or not isinstance(
                    value, (int, float, np.integer, np.floating)
                ):
                    raise ValueError(k)
                if isinstance(value, np.integer):
                    value = int(value)
                spans[i, j] = value - origin_ms
                if not np.isfinite(spans[i, j]):
                    raise ValueError(k)
        except (TypeError, KeyError, ValueError, IndexError, OverflowError):
            broken.append(i)
            spans[i] = np.nan
    return spans, broken


def _decode_pts(container, stream, offset, n, shared):
    """Return decoded length and PTS violations in the selected episode's coordinates."""
    decoded = 0
    previous = None
    bad = []
    for frame in container.decode(stream):
        row = decoded - offset
        decoded += 1
        if 0 <= row < n:
            if frame.pts is None or (previous is not None and frame.pts <= previous):
                bad.append(row)
            previous = frame.pts
        if shared and decoded >= offset + n:
            break
    return decoded, bad


def _jpeg_errors(e, name, folder, deep):
    missing = []
    unreadable = []
    for i in range(len(e)):
        if not (folder / f"{i}.jpg").is_file():
            missing.append(i)
        elif deep:
            try:
                e.frame(i, name)
            except Exception:
                unreadable.append(i)
    note = f"JPEG 시퀀스 · 누락 {len(missing)}개"
    if deep:
        note += f" · 읽기 실패 {len(unreadable)}개"
    return note, missing + unreadable


def validate(e, deep=False, checks=()):
    rows = []
    a = e.arrays
    n = len(e)
    t = e.t
    o = e.src.options

    def add(key, status, note, frames=()):
        ii = np.unique(np.asarray(frames, int))
        rows.append(
            dict(key=key, status=status, note=note, count=len(ii), frames=ii.tolist())
        )

    def test(key, bad, note, level="FAIL", offset=0):
        bad = np.asarray(bad, dtype=bool)
        if bad.ndim > 1:
            bad = bad.any(axis=tuple(range(1, bad.ndim)))
        ii = np.flatnonzero(bad) + offset
        add(key, level if len(ii) else "PASS", note, ii)

    def skip(key, note):
        add(key, "SKIP", note)

    if not n:
        add("rows", "FAIL", "빈 에피소드")
        return rows
    if t.ndim != 1 or t.dtype.kind not in "iuf":
        add("clock", "FAIL", "시각은 1차원 숫자 배열이어야 합니다")
        return rows
    bad = [k for k, x in a.items() if x.ndim == 0 or len(x) != n or not x.size]
    if o.get("length") is not None and n != o["length"]:
        bad += ["metadata"]
    add("rows", "FAIL" if bad else "PASS", ", ".join(bad) or f"{n:,} rows")
    a = {k: x for k, x in a.items() if x.ndim and len(x) == n and x.size}
    nonfinite = np.zeros(n, bool)
    for k, x in a.items():
        if len(x) == n:
            nonfinite |= ~np.isfinite(x).reshape(n, -1).all(1)
    if a:
        test("finite", nonfinite | ~np.isfinite(t), "수치 채널과 시각의 유한값")
    else:
        skip("finite", "검사할 수치 채널 없음")
    if not np.isfinite(t).all():
        test("timestamp.finite", ~np.isfinite(t), "비정상 시각")
    if e.src.path.suffix == ".parquet" and (o.get("info") or e.meta.get("sidecar")):
        schema = read(o.get("info") or e.meta["sidecar"])["features"]
        errors = []
        for k, field in schema.items():
            dtype = field.get("dtype", "")
            if not dtype.startswith(("bool", "float", "int", "uint")):
                continue
            if k not in a:
                errors.append(k + " missing")
                continue
            shape = list(a[k].shape[1:]) or [1]
            if field.get("shape") and shape != field["shape"]:
                errors.append(k + " shape")
        add(
            "schema.shape",
            "FAIL" if errors else "PASS",
            ", ".join(errors) or "숫자 필드와 메타데이터 차원 일치",
        )
        if "episode_index" in a and o.get("ep") is not None:
            test("episode.index", a["episode_index"] != o["ep"], "에피소드 ID")
    if "frame_index" in a:
        fi = a["frame_index"]
        if fi.shape not in ((n,), (n, 1)):
            add(
                "frame_index",
                "FAIL",
                "행마다 프레임 번호 하나가 필요합니다 (N 또는 N×1)",
            )
        else:
            fi = fi.reshape(n)
            wrong = (fi < 0) | ~np.isfinite(fi)
            if fi.dtype.kind == "b":
                wrong[:] = True
            elif fi.dtype.kind == "f":
                wrong |= np.trunc(fi) != fi
            with np.errstate(invalid="ignore", over="ignore"):
                wrong[1:] |= (fi[1:] <= fi[:-1]) | (np.diff(fi) != 1)
            test("frame_index", wrong, "0 이상의 연속 정수 프레임 번호")
    if e.clock in ("index", "nominal") or n < 2:
        skip("clock", "원본 타임스탬프 없음")
    else:
        with np.errstate(invalid="ignore", over="ignore"):
            # Subtract wide integer timestamps exactly before converting to seconds.
            if t.dtype.kind in "iu" and t.dtype.itemsize == 8:
                dt = np.diff(t.astype(object)).astype(float)
            else:
                dt = np.diff(t.astype(float, copy=False))
        test("clock", ~np.isfinite(dt) | (dt <= 0), e.clock + " · 증가 순서", offset=1)
        if e.src.family == "Scene":
            skip("interval", "불규칙하게 선택한 키프레임")
        elif np.isfinite(dt).all() and np.all(dt > 0):
            med = np.median(dt)
            test(
                "interval",
                np.abs(dt / med - 1) > 0.25,
                ("영상 표시 시각 · " if e.clock == "presentation" else "")
                + f"간격 중앙값 {med * 1000:.2f} ms 대비 ±25%",
                "WARN",
                1,
            )
        if e.clock in ("derived", "presentation"):
            skip("capture.jitter", "촬영 원시각 미제공")
    if o.get("annotation") and not e.meta.get("sidecar"):
        add("annotation.file", "FAIL", "목록에 지정된 구간 정보 파일을 읽지 못했습니다")
    if o.get("sha256") and deep:
        add(
            "file.sha256",
            "PASS" if sha(e.src.path) == o["sha256"] else "FAIL",
            "manifest SHA-256",
        )
    else:
        skip("file.sha256", "참조 해시 필요 · 전체 검사는 --deep")
    expected = o.get("expected_cameras", [])
    for name in sorted(set(expected) - set(e.cameras)):
        add("video." + name, "FAIL", "선언된 카메라의 영상 메타데이터 누락")
    for name, v in e.cameras.items():
        key = "video." + name
        try:
            offset = e.meta.get("offsets", {}).get(name, 0)
            if (
                isinstance(offset, bool)
                or not isinstance(offset, (int, np.integer))
                or offset < 0
            ):
                add(key, "FAIL", "영상 시작 행은 0 이상의 정수여야 합니다")
                continue
            offset = int(offset)
            shared = bool(o.get("shared"))
            if offset and (not shared or isinstance(v, np.ndarray) or v.is_dir()):
                add(key, "FAIL", "영상 시작 행은 공유 동영상에만 적용됩니다")
                continue
            if isinstance(v, np.ndarray):
                size = len(v)
                scale, invalid_rgb = e.rgb_profile(name)
                if invalid_rgb:
                    local = [i for i in invalid_rgb if i < n]
                    extra = len(invalid_rgb) - len(local)
                    note = f"{size} frames · 유한한 RGB 값 0~255 필요"
                    if extra:
                        note += f" · 시연 밖 오류 {extra}행"
                    local.extend(range(size, n))
                    add(key, "FAIL", note, local)
                    continue
                note = "RGB 0~1 → 0~255" if scale == 255 else "RGB 0~255"
            elif name == "keyframes" and "keyframes" in e.meta:
                size = len(e.meta["keyframes"])
                note = "Timestamped frames"
            elif v.is_dir():
                note, bad_images = _jpeg_errors(e, name, v, deep)
                add(key, "FAIL" if bad_images else "PASS", note, bad_images)
                continue
            else:
                import av

                with av.open(str(v)) as f:
                    s = f.streams.video[0]
                    s.cctx.thread_type = "AUTO"
                    s.cctx.thread_count = 4
                    size = s.frames
                    note = "메타데이터"
                    if deep or not size:
                        size, badpts = _decode_pts(f, s, offset, n, shared)
                        note = "전체"
                        if size <= offset:
                            skip("pts." + name, "해당 시연에서 읽은 프레임 없음")
                        else:
                            add(
                                "pts." + name,
                                "WARN" if badpts else "PASS",
                                "시연 내 PTS 누락·증가 순서",
                                badpts,
                            )
                        if shared:
                            observed = max(0, size - offset)
                            add(
                                key,
                                "PASS" if observed == n else "FAIL",
                                f"공유 영상 · 시작 {offset}행 · {observed}/{n}행 판독",
                                range(observed, n),
                            )
                            continue
            ok = size >= n + offset if shared else size == n
            add(
                key,
                "PASS" if ok else "FAIL",
                f"{size} frames · {note}",
                range(max(0, size - offset), n),
            )
        except Exception as ex:
            add(key, "FAIL", str(ex)[:180])
    if not e.cameras and not expected:
        skip("video", "연결된 영상 없음")
    for name, x in a.items():
        if name.endswith("_offset_ms"):
            test(
                name,
                np.abs(x.astype(float, copy=False)) > 20,
                f"20 ms 초과 · 중앙값 {np.median(x):.2f} ms",
                "WARN",
            )
        if name.endswith("_confidence"):
            test(name, x < 0.7, "신뢰도 < 0.70", "WARN")
        if name == "qc.pose_ambiguous":
            test(name, x.reshape(n, -1).any(1), "원본 자세 모호 표시", "WARN")
        if name == "valid.frame":
            test(name, ~x.astype(bool), "원본 프레임 유효성", "WARN")
        if x.shape in [(n, 3, 3), (n, 4, 4)]:
            r = x[:, :3, :3].astype(float, copy=False)
            with np.errstate(invalid="ignore", over="ignore"):
                err = np.maximum(
                    np.abs(np.linalg.det(r) - 1),
                    np.max(np.abs(r.swapaxes(-1, -2) @ r - np.eye(3)), axis=(1, 2)),
                )
            test(
                "SO3." + name,
                ~np.isfinite(err) | (err > 1e-4),
                "직교성과 행렬식 · 허용 오차 1e-4",
            )
            if x.shape[-1] == 4:
                test(
                    "SE3." + name,
                    ~np.isfinite(x[:, 3]).all(1)
                    | (np.max(abs(x[:, 3] - [0, 0, 0, 1]), axis=1) > 1e-5),
                    "동차 좌표 마지막 행",
                )
        if x.shape == (n, 4) and ("quat" in name.lower() or "xyzw" in name.lower()):
            test(
                "quat." + name,
                ~np.isfinite(x).all(1)
                | (abs(np.linalg.norm(x.astype(float, copy=False), axis=1) - 1) > 1e-3),
                "단위 쿼터니언",
            )
    if e.src.family == "EgoDex" and "leftHand_confidence" not in a:
        skip("confidence", "손 추적 신뢰도 없음")
    if e.src.family == "Table" and "arm_speed_limit_ratio" in a:
        test(
            "joint.speed",
            a["arm_speed_limit_ratio"] > 1 + 1e-6,
            "기록된 한계 속도 비율 1 초과",
            "WARN",
        )
    for name, p in e.paths.items():
        if e.src.family == "Scene":
            skip("jump." + name, "공간 단위 및 적절한 이동 한계 미지정")
        elif len(p) == n:
            test(
                "jump." + name,
                np.linalg.norm(np.diff(p.astype(float), axis=0), axis=-1) > 0.08,
                "행 간 8 cm 초과 후보 · m 단위 가정",
                "WARN",
                1,
            )
    if e.labels:
        origin = int(t[0]) if wide_integer(t) else 0
        spans, broken = label_spans(e.labels, origin * 1000)
        if broken:
            add(
                "annotation.bounds",
                "FAIL",
                f"시작·종료 시각 누락 또는 비정상 값 · 구간 번호 {broken[:12]}",
            )
        elif (
            e.clock == "index" or not np.isfinite(t).all() or not (t[1:] > t[:-1]).all()
        ):
            skip("annotation.bounds", "비교할 수 있는 초 단위 시각이 필요합니다")
        else:
            start, end = spans.T
            axis = (t.astype(object) - origin).astype(float) if origin else t
            upper = (axis[-1] + (np.median(np.diff(axis)) if n > 1 else 0)) * 1000
            if e.clock == "presentation" and e.meta.get("duration_s"):
                upper = (e.meta["duration_s"] - origin) * 1000
            invalid = (start < 0) | (end <= start) | (end > upper + 1)
            add(
                "annotation.bounds",
                "WARN" if invalid.any() else "PASS",
                f"{len(spans)}개 중 범위 밖 {invalid.sum()}개",
                np.minimum(n - 1, np.searchsorted(axis, start[invalid] / 1000)),
            )
    if e.robot:
        r = e.robot
        lim = {j["name"]: j["limits"] for j in robot(r["path"])[1]}
        q = r["q"]
        lower = [lim[k].get("lower", -np.inf) for k in r["names"]]
        upper = [lim[k].get("upper", np.inf) for k in r["names"]]
        test(
            "joint.position",
            ((q < np.asarray(lower) - 1e-6) | (q > np.asarray(upper) + 1e-6)).any(1),
            "URDF 관절 범위",
        )
        if "speed_limit_ratio" in a:
            x = a["speed_limit_ratio"]
            test(
                "joint.speed",
                x > 1 + 1e-6,
                f"평균 속도 / URDF 한도 · 최대 {x.max():.2f}×",
                "WARN",
            )
        else:
            skip("joint.speed", "유효한 간격과 속도 한도 필요")
    else:
        skip("joint", "관절명과 URDF 연결 필요")
    if "Target" in e.paths and e.robot.get("links"):
        tcp = e.robot["links"][e.robot["tcp"]]
        mm = np.linalg.norm(tcp[:, :3, 3] - a["xyz"], axis=1) * 1000
        deg = np.degrees(
            np.arccos(
                np.clip(
                    (np.einsum("nij,nij->n", tcp[:, :3, :3], a["R"]) - 1) / 2, -1, 1
                )
            )
        )
        bad = (mm > 5) | (deg > 3) | ~np.isfinite(mm + deg)
        test(
            "FK.target",
            bad,
            f"5 mm / 3° · 최대 {mm.max():.1f} mm, {deg.max():.1f}°",
            "WARN",
        )
        if np.isfinite(t).all() and (t[1:] > t[:-1]).all():
            for h in (0.4, 0.8, 1.6):
                valid = windows(t, ~bad, h)
                if len(valid):
                    test(
                        f"FK.window.{h}",
                        ~valid,
                        f"{h}s · {valid.sum()}/{len(valid)} 구간 통과",
                        "WARN",
                    )
                else:
                    skip(f"FK.window.{h}", "길이 부족")
    else:
        skip("FK.target", "같은 기준계의 TCP 목표와 관절 궤적 필요")
    skip("collision", "환경 및 접촉 모델 미검증")
    for check in checks:
        rows.extend(check(e))
    return rows
