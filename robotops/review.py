"""Read-only projections of locally generated reports for the episode inspector."""

import hashlib
import json
import math
import os
from pathlib import Path

import numpy as np

from . import jobs
from .inputs import clock_digest, image_digest
from .records import (
    AuditTotals,
    _digest,
    audit_running,
    check_html,
    checked_selection,
    read_selection,
    validate_record,
)
from .util import STATE, file_stamp, read


def reports_dir():
    return (
        Path(os.environ.get("ROBOTOPS_REPORTS", STATE / "reports"))
        .expanduser()
        .resolve()
    )


def _report_stamp(folder):
    return tuple(
        file_stamp(folder / name)
        for name in ("summary.json", "selection.json", "episodes", "index.html")
    )


def _report(folder, available, frame_offset=0, frame_limit=12, *, source_records=None):
    header = folder / "summary.json"
    selection_file = folder / "selection.json"
    busy = audit_running(folder)

    before = _report_stamp(folder)
    if not header.is_file():
        selection = read_selection(selection_file) if selection_file.is_file() else None
        if selection and selection["deep"] != (folder.name == "Deep"):
            raise ValueError("Invalid audit mode")
        busy = busy or audit_running(folder)
        if not busy and selection is None:
            return None
        return dict(
            deep=folder.name == "Deep",
            total=len(selection["ids"]) if selection else None,
            completed=0,
            rows=0,
            checks={},
            updated=None,
            issues=[],
            unreadable=0,
            without_digest=0,
            state="running" if busy else "incomplete",
            complete=False,
            consistent=False,
            revision=None,
            html_verified=False,
            html_changed=False,
        )
    summary = read(header)
    result = {k: summary[k] for k in ("completed", "total", "rows", "deep", "checks")}
    if (
        type(result["deep"]) is not bool
        or result["deep"] != (folder.name == "Deep")
        or any(
            type(result[k]) is not int or result[k] < 0
            for k in ("completed", "total", "rows")
        )
        or result["total"] < 1
        or result["completed"] > result["total"]
        or not isinstance(result["checks"], dict)
        or any(
            k not in ("WARN", "FAIL", "PASS", "SKIP") or type(v) is not int or v < 0
            for k, v in result["checks"].items()
        )
    ):
        raise ValueError("Invalid audit summary")
    presentation = summary.get("presentation_episodes")
    if presentation is not None and (
        type(presentation) is not int or not 0 <= presentation <= result["completed"]
    ):
        raise ValueError("Invalid presentation episode count")
    result["presentation_episodes"] = presentation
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
            key = validate_record(
                item, selected=modern, strict=modern or source_records is not None
            )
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
            if source_records is not None:
                source_records[key] = {
                    k: item.get(k)
                    for k in ("fingerprint", "input_fingerprint", "rules_fingerprint")
                }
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
    result.update(html_verified=False, html_changed=False)
    if not busy:
        try:
            result["html_verified"] = check_html(folder, summary)
        except (OSError, ValueError):
            result["html_changed"] = True
    if busy or audit_running(folder):
        state = "running"
    elif before != _report_stamp(folder):
        state = "changed"
    elif result["completed"] < result["total"]:
        state = "incomplete"
    elif not result["consistent"] or result["html_changed"]:
        state = "inconsistent"
    else:
        state = "complete"
    if state in ("running", "changed"):
        result.update(html_verified=False, html_changed=False)
    result.update(
        state=state,
        complete=state == "complete",
        revision=_digest({"summary": summary, "records": stats.records})
        if state == "complete"
        else None,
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


def _prediction_file(item, step):
    """Check only the displayed metadata, without hashing large tensor outputs."""
    folder = jobs.job(item["id"])
    name = f"step-{step:02}"
    if step < 0 or folder.is_symlink() or (folder / name).is_symlink():
        raise ValueError("Invalid job directory")

    def contents(path):
        if path.is_symlink() or not path.is_file():
            raise ValueError("Missing or linked prediction record")
        data = path.read_bytes()
        return json.loads(data), hashlib.sha256(data).hexdigest()

    rows, digest = contents(folder / name / "predictions.json")
    if not isinstance(rows, list) or not rows:
        raise ValueError("Invalid prediction list")
    sealed = False
    if "step_sha256" in item or "plan_sha256" in item:
        if step > item["step"] or step >= item["total"]:
            raise ValueError("Unexpected step")
        if step < item["step"]:
            folder = folder / "evidence"
            if folder.is_symlink():
                raise ValueError("Linked evidence directory")
            records, stamp = contents(folder / (name + ".json"))
            chain = item.get("step_sha256")
            if (
                not isinstance(chain, list)
                or len(chain) != item["step"]
                or chain[step] != stamp
                or not isinstance(records, dict)
                or records.get(name + "/predictions.json") != digest
            ):
                raise ValueError("Changed prediction record")
            sealed = True
    return rows, digest, sealed


def check_job_frame(ep, playback, *, job_id, step, prediction, result, frame):
    """Verify exactly the requested RGB frame and the selected time coordinates."""
    try:
        item = jobs.status(job_id)
        rows, digest, sealed = _prediction_file(item, step)
        if digest != result or not 0 <= prediction < len(rows):
            raise ValueError("Stale output")
        row = rows[prediction]
        info = _prediction(row)
        indices = info["frames"]
        if ep.src.id != info["episode"] or frame not in indices:
            raise ValueError("Changed selection")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError(
            "추론 기록이 변경됐거나 손상됐습니다. 실험 기록을 새로고침하세요."
        ) from exc
    hashes = row.get("images_sha256")
    camera = info["camera"]
    if not hashes and not sealed:
        return (
            "입력 해시가 없는 이전 기록입니다. 현재 원본과 같은지 확인할 수 없습니다."
        )
    if not isinstance(hashes, list) or len(hashes) != len(indices) or not camera:
        raise ValueError("추론 기록에 입력 정보가 부족합니다.")
    if (
        max(indices) >= len(ep)
        or ep.clock != row.get("clock")
        or clock_digest(ep, indices) != row.get("times_sha256")
    ):
        raise ValueError("추론에 사용한 시간축이 달라졌습니다. 원본 시연을 확인하세요.")
    try:
        image = playback.frame(ep, frame, camera)
    except (KeyError, IndexError, ValueError, OSError) as exc:
        raise ValueError("추론에 사용한 영상이나 카메라를 읽을 수 없습니다.") from exc
    if image_digest(image) != hashes[indices.index(frame)]:
        raise ValueError("추론 당시와 영상이 다릅니다. 원본 시연을 확인하세요.")
    if not sealed:
        return "완료된 단계의 검증 기록이 없습니다. 현재 저장된 입력과 비교했습니다."
    return None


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
            step = int(pred.parent.name.removeprefix("step-"))
            if pred.parent.name != f"step-{step:02}":
                raise ValueError("Noncanonical step path")
            rows, digest, sealed = _prediction_file(item, step)
            outputs = [
                dict(
                    **_prediction(p),
                    step=step,
                    prediction=i,
                    result=digest,
                    sealed=sealed,
                )
                for i, p in enumerate(rows)
            ]
            summary["outputs"].extend(outputs)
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
    sources=False,
):
    if type(sources) is not bool:
        raise ValueError("sources must be a boolean")
    for size, start in ((limit, offset), (frame_limit, frame_offset)):
        if (
            type(size) is not int
            or type(start) is not int
            or not 1 <= size <= 100
            or start < 0
        ):
            raise ValueError("Use limits of 1..100 and non-negative offsets")
    folder = reports_dir() / ("Deep" if deep else "Validation")
    records = {} if sources else None
    before = _report_stamp(folder) if sources else None
    report = _report(folder, rows, frame_offset, frame_limit, source_records=records)
    if report is None:
        raise ValueError(f"No saved report in {folder.name}. Run robotctl audit first.")
    items = report.pop("issues")
    if episode is not None:
        items = [r for r in items if r["id"] == episode]
        if not sources and episode not in rows and not items:
            raise ValueError("Unknown episode ID")
    if key is not None:
        items = [r for r in items if r["key"] == key]
    if sources:
        from .audit_inputs import compare_sources

        if not report["complete"]:
            raise ValueError(f"Cannot compare audit sources: {report['state']}")
        # Include episodes with no findings, even on a filtered or empty page.
        if episode is not None:
            if episode not in records:
                raise ValueError("No saved result for this episode")
            records = {episode: records[episode]}
        comparison = compare_sources(records, rows, deep)
        if audit_running(folder) or before != _report_stamp(folder):
            raise ValueError("Audit changed during source comparison")
        report["sources"] = comparison
        differences = {d["id"]: d["reason"] for d in comparison["differences"]}
        for item in items:
            item["source_status"] = differences.get(item["id"], "matched")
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
