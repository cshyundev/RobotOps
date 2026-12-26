"""Read-only projections of locally generated reports for the episode inspector."""

import os
from pathlib import Path

import numpy as np

from .records import AuditTotals, _digest, checked_selection, validate_record
from .util import STATE, read


def reports_dir():
    return (
        Path(os.environ.get("ROBOTOPS_REPORTS", STATE / "reports"))
        .expanduser()
        .resolve()
    )


def _report(folder, available, frame_offset=0, frame_limit=12):
    header = folder / "summary.json"
    if not header.is_file():
        return None
    summary = read(header)
    result = {k: summary[k] for k in ("completed", "total", "rows", "deep", "checks")}
    if (
        type(result["deep"]) is not bool
        or result["deep"] != (folder.name == "Deep")
        or any(
            type(result[k]) is not int or result[k] < 0
            for k in ("completed", "total", "rows")
        )
        or result["completed"] > result["total"]
        or not isinstance(result["checks"], dict)
        or any(
            k not in ("WARN", "FAIL", "PASS", "SKIP") or type(v) is not int or v < 0
            for k, v in result["checks"].items()
        )
    ):
        raise ValueError("Invalid audit summary")
    result["presentation_episodes"] = summary.get("presentation_episodes")
    result["updated"] = header.stat().st_mtime
    result["issues"] = []
    result["unreadable"] = 0
    stats = AuditTotals()
    seen = set()
    selection_ok = True
    try:
        selection = checked_selection(folder, summary)
    except (ValueError, OSError):
        selection_ok = False
        selection = None
    result["without_digest"] = 0
    for file in sorted((folder / "episodes").glob("*.json")):
        try:
            item = read(file)
            modern = selection is not None or not selection_ok
            key = validate_record(item, selected=modern, strict=modern)
            if key in seen:
                raise ValueError("Duplicate audit episode")
            pending = []
            revision = item.get("result_sha256")
            stop = frame_offset + frame_limit
            for c in item["checks"]:
                if c["status"] not in ("WARN", "FAIL"):
                    continue
                if revision is None:
                    revision = _digest(item)
                pending.append(
                    dict(
                        id=key,
                        available=key in available,
                        title=available[key].title if key in available else key,
                        status=c["status"],
                        key=c["key"],
                        note=c["note"],
                        count=c["count"],
                        frames=c["frames"][frame_offset:stop],
                        frame_offset=frame_offset,
                        next_frame_offset=stop if stop < c["count"] else None,
                        revision=revision,
                        source={
                            name: item[name]
                            for name in ("family", "clock", "n", "fingerprint")
                            if name in item
                        },
                    )
                )
            stats.add(item)
            result["without_digest"] += int("result_sha256" not in item)
            result["issues"].extend(pending)
            seen.add(key)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            result["unreadable"] += 1
    result["consistent"] = (
        not result["unreadable"]
        and selection_ok
        and (selection is None or seen <= selection)
        and stats.matches(summary)
    )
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
    recent = []
    for file in (STATE / "jobs").glob("*/state.json"):
        try:
            item = read(file)
            if item["id"] != file.parent.name or not isinstance(item["created"], str):
                raise ValueError("Invalid job record")
            recent.append((file.parent, item))
        except (OSError, ValueError, KeyError, TypeError):
            result["errors"].append("작업 기록 읽기 실패 · " + file.parent.name)
    for folder, item in sorted(
        recent, key=lambda pair: pair[1]["created"], reverse=True
    )[:30]:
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
        for pred in sorted(folder.glob("step-*/predictions.json")):
            try:
                outputs = []
                for p in read(pred):
                    if (
                        not isinstance(p, dict)
                        or not isinstance(p.get("episode"), str)
                        or not isinstance(p.get("frames"), list)
                        or not p["frames"]
                        or any(type(k) is not int or k < 0 for k in p["frames"])
                    ):
                        raise ValueError("Invalid prediction inputs")
                    outputs.append(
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
                summary["outputs"].extend(outputs)
            except (OSError, ValueError, KeyError, TypeError):
                result["errors"].append(
                    "추론 기록 읽기 실패 · " + folder.name + " / " + pred.parent.name
                )
        result["jobs"].append(summary)
    return result


def issues(
    rows,
    deep=False,
    episode=None,
    limit=40,
    offset=0,
    *,
    key=None,
    frame_offset=0,
    frame_limit=12,
):
    for size, start in ((limit, offset), (frame_limit, frame_offset)):
        if (
            type(size) is not int
            or type(start) is not int
            or not 1 <= size <= 100
            or start < 0
        ):
            raise ValueError("Use limits of 1..100 and non-negative offsets")
    folder = reports_dir() / ("Deep" if deep else "Validation")
    report = _report(folder, rows, frame_offset, frame_limit)
    if report is None:
        raise ValueError(f"No saved report in {folder.name}. Run robotctl audit first.")
    items = report.pop("issues")
    if episode is not None:
        items = [r for r in items if r["id"] == episode]
        if episode not in rows and not items:
            raise ValueError("Unknown episode ID")
    if key is not None:
        items = [r for r in items if r["key"] == key]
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

    from .search import _hash, source_stamp

    manifest = read(folder / "frames.json")
    digest = manifest.pop("digest", None)
    if digest is not None and digest != _hash(manifest):
        raise ValueError("색인 목록이 손상되었습니다. 다시 생성하세요.")

    def current(key):
        if "source_stamps" not in manifest:
            return
        stamps = manifest["source_stamps"]
        if not isinstance(stamps, dict) or stamps.get(key) != source_stamp(rows[key]):
            raise ValueError(
                f"검색 원본 변경 · {key} · robotctl index로 색인을 갱신하세요."
            )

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
    current(id)
    _, j = min(valid)
    scores = matrix @ matrix[j]
    results = []
    used = {id}
    for pos in np.argsort(-scores):
        r = index[pos]
        key = r["id"]
        if key not in rows or key in used:
            continue
        current(key)
        results.append(dict(**r, similarity=round(float(scores[pos]), 5)))
        used.add(key)
        if len(results) == limit:
            break
    return {"reference": index[j], "results": results}
