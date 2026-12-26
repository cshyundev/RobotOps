"""Read-only projections of locally generated reports for the episode inspector."""

import math
import os
from pathlib import Path

import numpy as np

from . import jobs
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


def overview(rows, *, include_jobs=True):
    result = {"jobs": [], "reports": {}, "errors": []}
    for folder in ("Validation", "Deep"):
        try:
            report = _report(reports_dir() / folder, rows)
            if report:
                result["reports"][folder] = report
        except (OSError, ValueError, KeyError, TypeError) as err:
            result["errors"].append(f"{folder} · {err}")
    if include_jobs:
        history = job_history()
        result["jobs"] = [j for j in history["jobs"] if j["status"] != "unreadable"]
        result["errors"].extend(history["errors"])
        for j in history["jobs"]:
            if j["status"] == "unreadable":
                result["errors"].append("작업 기록 읽기 실패 · " + j["id"])
    return result


def _prediction(item):
    if not isinstance(item, dict):
        raise ValueError("Invalid prediction")
    frames, counts = item.get("frames"), item.get("foreground_pixels")
    if (
        any(
            not isinstance(item.get(k), str) or not item[k]
            for k in ("episode", "task", "device")
        )
        or (item.get("camera") is not None and not isinstance(item["camera"], str))
        or not isinstance(frames, list)
        or not frames
        or any(type(k) is not int or k < 0 for k in frames)
        or (
            counts is not None
            and (
                not isinstance(counts, list)
                or len(counts) != len(frames)
                or any(type(k) is not int or k < 0 for k in counts)
            )
        )
    ):
        raise ValueError("Invalid prediction inputs")
    return dict(
        episode=item["episode"],
        camera=item.get("camera"),
        frames=frames,
        task=item["task"],
        device=item["device"],
        cache_hit=item.get("cache_hit") is True,
        foreground_pixels=counts,
    )


def _job_card(item, errors):
    key = item["id"]
    if item["status"] == "unreadable":
        return dict(id=key, status="unreadable", outputs=[])
    summary = {
        key: item.get(key)
        for key in ("id", "created", "title", "status", "step", "total")
    }
    rss = item.get("rss_mb")
    summary["rss_mb"] = (
        rss if type(rss) is int or (type(rss) is float and math.isfinite(rss)) else None
    )
    summary["error"] = item.get("error") if isinstance(item.get("error"), str) else None
    summary["outputs"] = []
    for pred in sorted(jobs.job(key).glob("step-*/predictions.json")):
        try:
            if pred.is_symlink() or pred.parent.is_symlink() or not pred.is_file():
                raise ValueError("Missing or linked predictions")
            rows = read(pred)
            if not isinstance(rows, list) or not rows:
                raise ValueError("Invalid prediction list")
            summary["outputs"].extend([_prediction(p) for p in rows])
        except (OSError, ValueError, KeyError, TypeError):
            errors.append("추론 기록 읽기 실패 · " + key + " / " + pred.parent.name)
    return summary


def job_history(*, state=None, query="", offset=0):
    """Read one page of outputs. Counts always describe the same state snapshot."""
    size = 30
    if type(offset) is not int or offset < 0 or offset % size:
        raise ValueError("Use a nonnegative multiple of 30 for offset")
    rows = jobs.list_jobs()
    stats = jobs.queue_summary(rows)
    waiting = set(stats.pop("waiting_for_models"))
    query = query.strip().casefold()
    selected = jobs.select_jobs(rows, state=state)
    if query:
        selected = [
            j
            for j in selected
            if any(query in j.get(k, "").casefold() for k in ("id", "title"))
        ]
    # Stable sort keeps the newest submissions first within each group.
    priority = {"running": 0, "queued": 1}
    selected.sort(key=lambda item: priority.get(item["status"], 2))
    offset = min(offset, max(0, (len(selected) - 1) // size * size))
    errors, cards = [], []
    for item in selected[offset : offset + size]:
        card = _job_card(item, errors)
        card["waiting_for_models"] = item["id"] in waiting
        cards.append(card)
    return dict(
        **stats,
        matched=len(selected),
        offset=offset,
        limit=size,
        jobs=cards,
        errors=errors,
    )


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


def neighbors(rows, id, frame, limit=8, *, revision_for=None):
    if (
        type(limit) is not int
        or type(frame) is not int
        or not 1 <= limit <= 50
        or frame < 0
    ):
        raise ValueError("Use a limit of 1..50 and non-negative frame number")
    if id not in rows:
        raise ValueError("알 수 없는 에피소드")
    folder = reports_dir() / "Search"
    from .search import source_stamp
    from .search_records import load_search

    manifest, matrix, ids = load_search(folder)
    warnings = []
    if "matrix_sha256" not in manifest:
        warnings.append(
            "이전 색인에 파일 해시가 없습니다. 특징 배열과 목록의 조합을 확인할 수 없습니다."
        )
    if "source_stamps" not in manifest:
        warnings.append("이전 색인에 원본 지문이 없어 현재 시연과 대조할 수 없습니다.")
    if manifest.get("errors"):
        warnings.append(
            f"일부만 색인됨 · {len(ids)}편 포함, {len(manifest['errors'])}편 제외"
        )

    def current(row):
        key = row["id"]
        src = rows[key]
        # Capture the version first so a later edit cannot be stamped as current.
        result = dict(row, revision=revision_for(src)) if revision_for else row
        if "source_stamps" in manifest and manifest["source_stamps"][
            key
        ] != source_stamp(src):
            raise ValueError(
                f"검색 원본 변경 · {key} · robotctl index로 색인을 갱신하세요."
            )
        return result

    index = manifest["rows"]
    valid = [
        (abs(int(row["frame"]) - frame), i)
        for i, row in enumerate(index)
        if row["id"] == id
    ]
    if not valid:
        raise ValueError("선택한 에피소드의 색인이 없습니다.")
    _, j = min(valid)
    reference = current(index[j])
    scores = np.clip(matrix @ matrix[j], -1.0, 1.0)
    results = []
    used = {id}
    for pos in np.argsort(-scores, kind="stable"):
        r = index[pos]
        key = r["id"]
        if key not in rows or key in used:
            continue
        results.append(dict(current(r), similarity=round(float(scores[pos]), 5)))
        used.add(key)
        if len(results) == limit:
            break
    if not results:
        warnings.append("현재 등록된 다른 시연의 대표 프레임이 없습니다.")
    return {"reference": reference, "results": results, "warnings": warnings}
