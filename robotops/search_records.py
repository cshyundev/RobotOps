"""Read one visual index without loading episode media or an inference model."""

import hashlib
import io
import math
import re
from pathlib import Path

import numpy as np

from .util import read, sha


def _key(x):
    return isinstance(x, str) and bool(x.strip())


def _digest(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)


def _samples(manifest):
    rows = manifest.get("rows")
    if not isinstance(rows, list) or not rows:
        raise ValueError("검색 색인에 대표 프레임이 없습니다.")
    keys = set()
    for i, row in enumerate(rows):
        if (
            not isinstance(row, dict)
            or not _key(row.get("id"))
            or type(row.get("frame")) is not int
            or row["frame"] < 0
            or "similarity" in row
            or ("cam" in row and not _key(row["cam"]))
            or any(
                k in row and not isinstance(row[k], str) for k in ("title", "family")
            )
        ):
            raise ValueError(f"잘못된 검색 프레임 정보 · rows[{i}]")
        key = row["id"], row.get("cam"), row["frame"]
        if key in keys:
            raise ValueError(f"중복 검색 프레임 · rows[{i}]")
        keys.add(key)
    ids = {row["id"] for row in rows}
    failures = manifest.get("errors", [])
    if not isinstance(failures, list) or not all(
        isinstance(r, dict) and _key(r.get("id")) and isinstance(r.get("error"), str)
        for r in failures
    ):
        raise ValueError("잘못된 색인 실패 기록")
    skipped = {x["id"] for x in failures}
    if skipped & ids or len(skipped) != len(failures):
        raise ValueError("중복된 시연의 색인 실패 기록")
    for key, count in (
        ("sampled_episodes", len(ids)),
        ("source_count", len(ids) + len(skipped)),
    ):
        if key in manifest and (
            type(manifest[key]) is not int or manifest[key] != count
        ):
            raise ValueError(f"검색 색인 개수 불일치 · {key}")
    if "source_stamps" in manifest:
        stamps = manifest["source_stamps"]
        if (
            not isinstance(stamps, dict)
            or set(stamps) != ids
            or not all(map(_digest, stamps.values()))
        ):
            raise ValueError("색인과 원본 지문 목록이 일치하지 않습니다.")
    return ids


def _matrix(data, count):
    # Check the payload size before allocating anything based on a file header.
    stream = io.BytesIO(data)
    try:
        version = np.lib.format.read_magic(stream)
        readers = {
            (1, 0): np.lib.format.read_array_header_1_0,
            (2, 0): np.lib.format.read_array_header_2_0,
        }
        if version not in readers:
            raise ValueError("Expected an NPY array")
        shape, fortran, dtype = readers[version](stream)
    except (EOFError, TypeError, ValueError, OverflowError, SyntaxError) as exc:
        raise ValueError("검색 특징 배열의 NPY 헤더를 읽을 수 없습니다.") from exc
    if (
        len(shape) != 2
        or shape[0] != count
        or shape[1] < 1
        or dtype.kind not in "iuf"
        or math.prod(shape) * dtype.itemsize != len(data) - stream.tell()
    ):
        raise ValueError("검색 특징 배열의 모양, 자료형 또는 파일 크기가 잘못됐습니다.")
    matrix = np.frombuffer(data, dtype=dtype, offset=stream.tell())
    return matrix.reshape(shape, order="F" if fortran else "C")


def normalized(matrix, *, checked=False):
    if (
        matrix.ndim != 2
        or not matrix.size
        or matrix.dtype.kind not in "iuf"
        or not np.isfinite(matrix).all()
    ):
        raise ValueError("검색 특징은 유한한 실수여야 합니다.")
    if checked:
        # Current writers store unit vectors. Do not silently repair corrupt files.
        with np.errstate(over="ignore"):
            norms = np.linalg.norm(matrix, axis=1)
        if not np.allclose(norms, 1, atol=1e-5, rtol=0):
            raise ValueError("검색 특징 배열에 단위 벡터가 아닌 행이 있습니다.")
        return matrix
    if matrix.dtype == np.float32:
        # Keep normal model outputs bit-identical to previously built indexes.
        with np.errstate(over="ignore", under="ignore"):
            norm = np.linalg.norm(matrix, axis=1, keepdims=True)
        if np.isfinite(norm).all() and (norm >= 1.0e-10).all():
            return matrix / norm
    # Old exports may be unnormalized. Scale before squaring to avoid overflow.
    x = matrix.astype(np.float64)
    peak = np.max(np.abs(x), axis=1, keepdims=True)
    if not np.isfinite(peak).all() or (peak == 0).any():
        raise ValueError("검색 특징 배열에 사용할 수 없는 벡터가 있습니다.")
    x /= peak
    x /= np.linalg.norm(x, axis=1, keepdims=True)
    return x.astype(np.float32) if matrix.dtype.itemsize <= 4 else x


def load_search(folder):
    from .search import _hash

    folder = Path(folder).expanduser()
    file = folder / "frames.json"
    if not file.is_file():
        raise ValueError("검색 색인 없음 · robotctl index로 Search 폴더를 생성하세요.")
    manifest = read(file)
    if not isinstance(manifest, dict):
        raise ValueError("잘못된 검색 색인 형식")
    checked = any(
        k in manifest
        for k in ("digest", "matrix_sha256", "source_stamps", "html_sha256")
    )
    if checked:
        required = {"revision", "device", "source_count", "sampled_episodes", "errors"}
        if not required.issubset(manifest) or not all(
            _key(manifest[k]) for k in ("revision", "device")
        ):
            raise ValueError("검색 색인의 모델 또는 집계 정보가 없습니다.")
        if "runtime" in manifest:
            runtime = manifest["runtime"]
            if not isinstance(runtime, dict) or not all(
                _key(runtime.get(key)) for key in ("torch", "transformers", "Pillow")
            ):
                raise ValueError("잘못된 검색 환경 정보")
        saved = manifest.pop("digest", None)
        if (
            not _digest(saved)
            or saved != _hash(manifest)
            or ("model_sha256" in manifest and not _digest(manifest["model_sha256"]))
            or not _digest(manifest.get("matrix_sha256"))
        ):
            raise ValueError("색인 목록이 손상되었습니다. 다시 생성하세요.")
    ids = _samples(manifest)
    try:
        data = (folder / "embeddings.npy").read_bytes()
    except OSError as exc:
        raise ValueError("검색 특징 배열 embeddings.npy를 읽을 수 없습니다.") from exc
    if checked and hashlib.sha256(data).hexdigest() != manifest["matrix_sha256"]:
        raise ValueError(
            "색인과 특징 배열이 일치하지 않습니다. 갱신 후 다시 시도하세요."
        )
    matrix = normalized(_matrix(data, len(manifest["rows"])), checked=checked)
    return manifest, matrix, ids


def _compare(ids, stamps, catalog):
    from .search import source_stamp

    differences = []
    for key in sorted(ids):
        if key not in stamps:
            reason = "no_fingerprint"
        elif key not in catalog:
            reason = "unavailable"
        else:
            try:
                if source_stamp(catalog[key]) == stamps[key]:
                    continue
                reason = "changed_source"
            except OSError:
                reason = "unavailable"
        differences.append(dict(id=key, reason=reason))
    return dict(matched=len(ids) - len(differences), differences=differences)


def verify_search(folder, catalog=None, *, models=False):
    info, matrix, ids = load_search(folder)
    html = Path(folder).expanduser() / "index.html"
    if "html_sha256" in info and (
        not html.is_file() or sha(html) != info["html_sha256"]
    ):
        raise ValueError("검색 HTML이 없거나 변경됐습니다.")
    errors = info.get("errors", [])
    result = dict(
        consistent=True,
        checksums="matrix_sha256" in info,
        html_verified="html_sha256" in info,
        complete=not errors if "source_count" in info else None,
        frames=len(matrix),
        dimensions=matrix.shape[1],
        episodes=len(ids),
        source_count=info.get("source_count"),
        revision=info.get("revision"),
        device=info.get("device"),
        errors=errors,
    )
    if "runtime" in info:
        result["runtime"] = info["runtime"]
    if "model_sha256" in info:
        result["model_sha256"] = info["model_sha256"]
    if models:
        from .weights import compare_models

        result["models"] = compare_models(
            [
                dict(
                    task="embedding",
                    revision=info.get("revision"),
                    expected=info.get("model_sha256"),
                )
            ]
        )
    if catalog is not None:
        result["sources"] = _compare(ids, info.get("source_stamps", {}), catalog)
    return result
