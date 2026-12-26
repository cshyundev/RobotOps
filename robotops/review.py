"""Read-only projections of locally generated reports for the episode inspector."""

import os
from pathlib import Path

import numpy as np

from .util import STATE, read


def reports_dir():
    return (
        Path(os.environ.get("ROBOTOPS_REPORTS", STATE / "reports"))
        .expanduser()
        .resolve()
    )


def _report(folder, available):
    header = folder / "summary.json"
    if not header.is_file():
        return None
    summary = read(header)
    result = {k: summary[k] for k in ("completed", "total", "rows", "deep", "checks")}
    result["presentation_episodes"] = summary.get("presentation_episodes")
    result["updated"] = header.stat().st_mtime
    result["issues"] = []
    result["unreadable"] = 0
    for file in sorted((folder / "episodes").glob("*.json")):
        try:
            item = read(file)
            key = item["id"]
            for c in item["checks"]:
                if c["status"] not in ("WARN", "FAIL"):
                    continue
                result["issues"].append(
                    dict(
                        id=key,
                        available=key in available,
                        title=available[key].title if key in available else key,
                        status=c["status"],
                        key=c["key"],
                        note=c["note"],
                        count=c["count"],
                        frames=c.get("frames", [])[:12],
                    )
                )
        except (OSError, ValueError, KeyError, TypeError):
            result["unreadable"] += 1
    result["issues"].sort(
        key=lambda x: (x["status"] != "FAIL", x["key"] == "annotation.bounds", x["id"])
    )
    return result


def overview(rows):
    result = {"jobs": [], "reports": {}, "errors": []}
    for folder in ("Validation", "Deep"):
        try:
            report = _report(reports_dir() / folder, rows)
            if report:
                result["reports"][folder] = report
        except (OSError, ValueError, KeyError, TypeError) as err:
            result["errors"].append(f"{folder} · {err}")
    for file in (STATE / "jobs").glob("*/state.json"):
        try:
            item = read(file)
            summary = {
                key: item.get(key)
                for key in (
                    "id",
                    "created",
                    "title",
                    "status",
                    "step",
                    "total",
                    "rss_mb",
                    "error",
                )
            }
            summary["outputs"] = []
            for pred in sorted(file.parent.glob("step-*/predictions.json")):
                for p in read(pred):
                    summary["outputs"].append(
                        {
                            k: p.get(k)
                            for k in (
                                "episode",
                                "camera",
                                "frames",
                                "task",
                                "device",
                                "cache_hit",
                                "foreground_pixels",
                            )
                        }
                    )
            result["jobs"].append(summary)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            result["errors"].append("작업 기록 읽기 실패 · " + file.parent.name)
    result["jobs"] = sorted(
        result["jobs"], key=lambda x: x.get("created") or "", reverse=True
    )[:30]
    return result


def issues(rows, deep=False, episode=None, limit=40, offset=0):
    if not 1 <= limit <= 100 or offset < 0:
        raise ValueError("Use a limit of 1..100 and non-negative offset")
    folder = reports_dir() / ("Deep" if deep else "Validation")
    report = _report(folder, rows)
    if report is None:
        raise ValueError(f"No saved report in {folder.name}. Run robotctl audit first.")
    items = report.pop("issues")
    if episode is not None:
        items = [r for r in items if r["id"] == episode]
        if episode not in rows and not items:
            raise ValueError("Unknown episode ID")
    return dict(report=report, count=len(items), items=items[offset : offset + limit])


def neighbors(rows, id, frame, limit=8):
    if not 1 <= limit <= 50 or frame < 0:
        raise ValueError("Use a limit of 1..50 and non-negative frame number")
    if id not in rows:
        raise ValueError("알 수 없는 에피소드")
    folder = reports_dir() / "Search"
    if not (folder / "frames.json").is_file():
        raise ValueError("검색 색인 없음 · robotctl index로 Search 폴더를 생성하세요.")
    import hashlib
    import io

    from .search import _hash

    manifest = read(folder / "frames.json")
    digest = manifest.pop("digest", None)
    if digest is not None and digest != _hash(manifest):
        raise ValueError("색인 목록이 손상되었습니다. 다시 생성하세요.")
    index = manifest["rows"]
    data = (folder / "embeddings.npy").read_bytes()
    if (
        manifest.get("matrix_sha256")
        and hashlib.sha256(data).hexdigest() != manifest["matrix_sha256"]
    ):
        raise ValueError(
            "색인과 특징 배열이 일치하지 않습니다. 갱신 후 다시 시도하세요."
        )
    matrix = np.load(io.BytesIO(data), allow_pickle=False)
    if matrix.ndim != 2 or len(index) != len(matrix) or not np.isfinite(matrix).all():
        raise ValueError("색인 갱신 중 · 잠시 후 다시 시도하세요.")
    valid = [
        (abs(int(row["frame"]) - frame), i)
        for i, row in enumerate(index)
        if row["id"] == id
    ]
    if not valid:
        raise ValueError("선택한 에피소드의 색인이 없습니다.")
    _, j = min(valid)
    scores = matrix @ matrix[j]
    results = []
    used = {id}
    for pos in np.argsort(-scores):
        r = index[pos]
        key = r["id"]
        if key not in rows or key in used:
            continue
        results.append(dict(**r, similarity=round(float(scores[pos]), 5)))
        used.add(key)
        if len(results) == limit:
            break
    return {"reference": index[j], "results": results}
