"""Portable, self-contained review documents from validated audit records."""

import json
import os
import tempfile
from collections import Counter
from html import escape
from pathlib import Path
from string import Template

from .records import AuditTotals, frame_ranges, load_complete
from .report_ui import localized, template
from .report_ui import text as ui

TEMPLATE = Path(__file__).with_name("web") / "audit.html"
ISSUES = ("FAIL", "WARN")


def document(items, data, missing_hashes, *, issues_only=False, omit_notes=False):
    episodes = []
    for row in items:
        checks = [
            {k: c[k] for k in ("key", "status", "note", "count", "frames")}
            for c in row["checks"]
            if not issues_only or c["status"] in ISSUES
        ]
        if omit_notes:
            for check in checks:
                check["note"] = ""
        if checks:
            episodes.append(
                dict(
                    id=row["id"],
                    family=row["family"],
                    n=row["n"],
                    clock=row.get("clock"),
                    checks=checks,
                )
            )

    def order(row):
        counts = Counter(c["status"] for c in row["checks"])
        return (-counts["FAIL"], -counts["WARN"], row["family"], row["id"])

    return dict(
        format="robotops.audit-review.v1",
        audit={k: data[k] for k in ("deep", "completed", "total", "rows", "checks")}
        | dict(without_digest=missing_hashes, notes_included=not omit_notes),
        filters=dict(status="ISSUES" if issues_only else "ALL", family="", query=""),
        episodes=sorted(episodes, key=order),
    )


@localized
def render(items, data, missing_hashes, *, omit_notes=False):
    doc = document(items, data, missing_hashes, omit_notes=omit_notes)
    labels = ["ep", "n", "ep_fail", "ep_warn", "PASS", "SKIP"]
    titles = [
        ui("Recordings", "시연"),
        ui("Rows", "행"),
        ui("Recordings with failures", "실패 시연"),
        ui("Recordings with warnings", "경고 시연"),
        ui("Passed", "통과 항목"),
        ui("Skipped", "건너뜀"),
    ]
    groups = []
    for family, counts in sorted(data["families"].items()):
        cells = "".join(
            f'<td data-label="{title}">{counts.get(key, 0):,}</td>'
            for key, title in zip(labels, titles)
        )
        groups.append(f'<tr><th scope="row">{escape(family)}</th>{cells}</tr>')
    # Store text in inert JSON and never interpolate user strings into JavaScript.
    encoded = json.dumps(
        doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).replace("<", "\\u003c")
    warnings = []
    if omit_notes:
        warnings.append(
            ui(
                "Check notes were omitted from this copy.",
                "이 사본에서는 검사 설명을 제외했습니다.",
            )
        )
    if data["completed"] != data["total"]:
        warnings.append(
            ui(
                "Audit running · Showing completed recordings only.",
                "검사 진행 중 · 완료된 시연만 표시합니다.",
            )
        )
    if missing_hashes:
        warnings.append(
            f"{ui('Missing result hashes for', '결과 해시가 없는 시연')} {missing_hashes:,}{ui(' recordings. Their per-record changes cannot be verified.', '편은 개별 기록의 변경 여부를 확인할 수 없습니다.')}"
        )
    fallback = []
    for row in doc["episodes"]:
        for check in row["checks"]:
            if check["status"] in ISSUES:
                label = (
                    frame_ranges(check["frames"])
                    if check["frames"]
                    else ui("No row numbers", "행 번호 없음")
                )
                text = f"{row['id']} · {check['status']} · {check['key']} · {check['note']} · {label}"
                fallback.append(f"<li>{escape(text)}</li>")
    counts = Counter(data["checks"])
    frames = sum(c["count"] for r in doc["episodes"] for c in r["checks"])
    return Template(template(TEMPLATE.read_text(encoding="utf-8"))).substitute(
        mode=ui("Full decode", "전체 디코딩")
        if data["deep"]
        else ui("Basic audit", "기본 검사"),
        code="DEEP" if data["deep"] else "QUICK",
        total=f"{data['total']:,}",
        completed=f"{data['completed']:,}",
        rows=f"{data['rows']:,}",
        checks=f"{counts.total():,}",
        frames=f"{frames:,}",
        passed=f"{counts['PASS']:,}",
        skipped=f"{counts['SKIP']:,}",
        failed=f"{counts['FAIL']:,}",
        warn=f"{counts['WARN']:,}",
        warnings="".join(f'<p class="notice">{text}</p>' for text in warnings),
        presentation=f"{data['presentation_episodes']:,}",
        groups="".join(groups),
        labels="".join(f'<th scope="col">{title}</th>' for title in titles),
        fallback="".join(fallback)
        or f"<li>{ui('No issues to show', '표시할 문제 없음')}</li>",
        payload=encoded,
    )


def export(audit, destination, *, issues_only=False, omit_notes=False):
    source = Path(audit).resolve()
    output = Path(destination)
    suffix = output.suffix.lower()
    if suffix not in (".html", ".json") or (issues_only and suffix != ".json"):
        raise ValueError("Choose an .html or .json file. --issues-only requires .json")
    if output.resolve().is_relative_to(source):
        raise ValueError("Save the exported file outside the audit folder")
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"Choose a new output file: {output}")

    info, metadata, checks = load_complete(source)
    indexed = {
        name: dict(id=name, **meta, checks=[]) for name, meta in metadata.items()
    }
    for (name, _), check in checks.items():
        indexed[name]["checks"].append(check)
    items = list(indexed.values())
    stats = AuditTotals()
    for row in items:
        stats.add(row)
    data = dict(total=len(items), deep=info["deep"], **stats.fields())
    if suffix == ".html":
        content = render(items, data, info["without_digest"], omit_notes=omit_notes)
    else:
        doc = document(
            items,
            data,
            info["without_digest"],
            issues_only=issues_only,
            omit_notes=omit_notes,
        )
        content = json.dumps(doc, ensure_ascii=False, allow_nan=False, indent=2) + "\n"

    output.parent.mkdir(parents=True, exist_ok=True)
    # Install without a window in which a competing writer could be overwritten.
    with tempfile.NamedTemporaryFile(dir=output.parent) as temp:
        temp.write(content.encode("utf-8"))
        temp.flush()
        os.link(temp.name, output)
    return output
