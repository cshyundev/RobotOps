"""Compare two complete saved audits by episode and check, without source data."""

from collections import Counter
from html import escape
from pathlib import Path

from .records import frame_ranges, load_complete
from .report_ui import localized
from .report_ui import text as ui

SEVERITY = {"PASS": 0, "WARN": 1, "FAIL": 2}
NAMES = {
    "regression": ("More severe", "심각도 상승"),
    "improvement": ("Less severe", "심각도 하락"),
    "new_issue": ("New issue", "새로 확인한 문제"),
    "unverified": ("Prior issue unverified", "이전 문제 확인 불가"),
    "changed_issue": ("Issue details changed", "문제 세부 내용 변경"),
    "coverage_lost": ("Coverage lost", "검사 범위 감소"),
    "coverage_gained": ("Coverage gained", "검사 범위 증가"),
    "not_run": ("Changes in skipped checks", "미실행 항목 변화"),
    "persistent": ("Persistent warning or failure", "같은 경고·실패"),
    "unchanged": ("Unchanged pass or skip", "통과·건너뜀 유지"),
}


REASONS = {
    **NAMES,
    "current_failures": (
        "Failures remain in the later audit",
        "이후 검사에 실패가 남아 있음",
    ),
    "different_modes": ("Audit modes differ", "검사 모드가 다름"),
    "different_axes": (
        "Timestamps or frame indices changed",
        "시각 또는 프레임 번호 변경",
    ),
    "invalid_axes": ("Invalid row information", "유효하지 않은 행 정보"),
    "missing_axis_fingerprints": ("Missing row fingerprints", "행 지문 누락"),
    "different_rules": ("Validation rules changed", "검사 규칙 변경"),
    "missing_rule_fingerprints": ("Missing rule fingerprints", "검사 규칙 지문 누락"),
    "missing_digests": ("Missing result hashes", "결과 해시 누락"),
    "different_episodes": ("Recording list changed", "시연 목록 변경"),
    "changed_metadata": (
        "Recording type, row count or clock changed",
        "시연 분류·행 수·시간축 변경",
    ),
    "new_affected_frames": ("Additional flagged rows", "추가된 문제 행이 있음"),
}


def _classify(a, b):
    old = a["status"] if a else None
    new = b["status"] if b else None
    if old == new:
        if old in ("FAIL", "WARN"):
            return "persistent" if a == b else "changed_issue"
        return "unchanged"
    if old not in SEVERITY:
        if new in ("FAIL", "WARN"):
            return "new_issue"
        return "coverage_gained" if new == "PASS" else "not_run"
    if new not in SEVERITY:
        return "coverage_lost" if old == "PASS" else "unverified"
    return "regression" if SEVERITY[old] < SEVERITY[new] else "improvement"


def _frame_delta(old, new, x, y):
    """Compare recorded row indices only, never align by position in a list of hits."""
    if (
        not old
        or old != new
        or not old["clock"]
        or not x
        or not y
        or x["status"] not in SEVERITY
        or y["status"] not in SEVERITY
    ):
        return None
    left, right = set(x["frames"]), set(y["frames"])
    return dict(
        added=sorted(right - left),
        cleared=sorted(left - right),
        retained=len(left & right),
    )


def _match(old, new, key):
    if key == "axis_sha256" and any(
        not k["clock"] or k.get("axis_sha256", True) is None for k in (old, new)
    ):
        return "invalid"
    if not old.get(key) or not new.get(key):
        return "missing"
    return "same" if old[key] == new[key] else "different"


def _alignment(left, right, strict):
    counts = dict(
        axis=dict(same=0, different=0, missing=0, invalid=0),
        rules=dict(same=0, different=0, missing=0),
    )
    details = []
    blocked = set()
    for name in sorted(left.keys() & right.keys()):
        old, new = left[name], right[name]
        axis = _match(old, new, "axis_sha256")
        rules = _match(old, new, "rules_fingerprint")
        counts["axis"][axis] += 1
        counts["rules"][rules] += 1
        if axis != "same" or rules != "same":
            details.append(dict(id=name, axis=axis, rules=rules))
        if axis in ("different", "invalid") or (strict and axis == "missing"):
            blocked.add(name)
    return counts, details, blocked


def _metadata(records):
    return {
        name: {k: row[k] for k in ("family", "n", "clock")}
        for name, row in records.items()
    }


def compare(before, after, *, strict=False):
    left, previous, a = load_complete(before, with_fingerprints=True)
    right, current, b = load_complete(after, with_fingerprints=True)
    alignment, details, blocked = _alignment(previous, current, strict)
    old, new = _metadata(previous), _metadata(current)
    groups = Counter()
    transitions = Counter()
    changed = []
    frame_totals = dict(
        added=0, cleared=0, retained=0, compared_checks=0, uncompared_checks=0
    )
    meta = [
        dict(id=k, before=old.get(k), after=new.get(k))
        for k in sorted(old.keys() | new.keys())
        if old.get(k) != new.get(k)
    ]
    for k in sorted(a.keys() | b.keys()):
        x, y = a.get(k), b.get(k)
        kind = _classify(x, y)
        groups[kind] += 1
        transitions[
            (x or {}).get("status", "MISSING"), (y or {}).get("status", "MISSING")
        ] += 1
        if kind != "unchanged":
            delta = None
            if (x and x["frames"]) or (y and y["frames"]):
                if k[0] not in blocked:
                    delta = _frame_delta(old.get(k[0]), new.get(k[0]), x, y)
                if delta is None:
                    frame_totals["uncompared_checks"] += 1
                else:
                    frame_totals["compared_checks"] += 1
                    frame_totals["added"] += len(delta["added"])
                    frame_totals["cleared"] += len(delta["cleared"])
                    frame_totals["retained"] += delta["retained"]
            changed.append(
                dict(id=k[0], key=k[1], kind=kind, before=x, after=y, frame_delta=delta)
            )
    reasons = []
    if right["checks"].get("FAIL"):
        reasons.append("current_failures")
    if left["deep"] != right["deep"]:
        reasons.append("different_modes")
    if left["without_digest"] or right["without_digest"]:
        reasons.append("missing_digests")
    if old.keys() != new.keys():
        reasons.append("different_episodes")
    if meta:
        reasons.append("changed_metadata")
    if alignment["axis"]["different"]:
        reasons.append("different_axes")
    if alignment["axis"]["invalid"]:
        reasons.append("invalid_axes")
    if strict:
        if alignment["axis"]["missing"]:
            reasons.append("missing_axis_fingerprints")
        if alignment["rules"]["missing"]:
            reasons.append("missing_rule_fingerprints")
        if alignment["rules"]["different"]:
            reasons.append("different_rules")
    for kind in (
        "regression",
        "new_issue",
        "unverified",
        "coverage_lost",
        "changed_issue",
    ):
        if groups[kind]:
            reasons.append(kind)
    if frame_totals["added"]:
        reasons.append("new_affected_frames")
    return dict(
        frame_totals=frame_totals,
        strict=strict,
        alignment=alignment,
        alignment_details=details,
        before=left,
        after=right,
        compared=groups.total(),
        groups={k: groups[k] for k in NAMES},
        transitions=[
            dict(before=x, after=y, count=count)
            for (x, y), count in sorted(transitions.items())
        ],
        gate_reasons=reasons,
        episodes=meta,
        changes=changed,
    )


def _detail(c, delta, before):
    if not c:
        return ui("Missing", "항목 없음")
    status = c["status"]
    text = f'<strong class="{status}">{status}</strong>'
    if status not in ("WARN", "FAIL"):
        return text
    text += " · " + escape(c["note"])
    if not c["frames"]:
        return text
    text += f"<br>{ui('Flagged', '문제')} {c['count']:,}{ui(' rows', '행')}"
    if delta is None:
        return (
            text
            + f"<br><small>{ui('Rows incomparable · Sample rows', '행 대조 불가 · 대표 행')} {frame_ranges(c['frames'][:8])}</small>"
        )
    diff = delta["cleared" if before else "added"]
    if diff:
        label = ui("Cleared", "해제") if before else ui("Added", "추가")
        color = "PASS" if before else "WARN"
        text += f'<br><strong class="{color}">{label} {len(diff):,}{ui(" rows", "행")}</strong> · {frame_ranges(diff)}'
    if not before and delta["retained"]:
        text += (
            f"<br><small>{ui('Retained', '유지')} {delta['retained']:,}{ui(' rows · Sample rows', '행 · 대표 행')} {frame_ranges(c['frames'][:8])}</small>"
            if not diff
            else f"<br><small>{ui('Retained', '유지')} {delta['retained']:,}{ui(' rows', '행')}</small>"
        )
    return text


@localized
def render_diff(report, out):
    a, b = report["before"], report["after"]

    def describe(info):
        return (
            (ui("Full", "전체") if info["deep"] else ui("Basic", "기본"))
            + f" {ui(' audit ·', '검사 ·')} {info['episodes']:,}{ui(' recordings ·', '편 ·')} {info['rows']:,}{ui(' rows', '행')}"
        )

    body = [
        f"""<!doctype html><html lang="{ui("en", "ko")}"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{ui("RobotOps · Audit comparison", "RobotOps · 검사 비교")}</title><style>
body{{max-width:1060px;background:#10161a;color:#edf5f4;margin:40px auto;padding:0 4%;font:15px/1.65 -apple-system,sans-serif}}b,.PASS{{color:#76e3be}}h1{{letter-spacing:-1px}}p,.SKIP,small{{color:#afc2cd}}article{{background:#1b272d;padding:15px 20px;margin:18px 0;border-radius:12px}}
.WARN{{color:#ffcc82}}.FAIL{{color:#ff9f9f}}summary{{cursor:pointer;font-size:17px;font-weight:600}}details{{border-bottom:1px solid #30404a;padding:14px 0}}table{{width:100%;text-align:left;font-variant-numeric:tabular-nums;border-collapse:collapse}}td,th{{padding:9px 5px;overflow-wrap:anywhere}}tr+tr{{border-top:1px solid #30404a}}td{{width:33%}}input{{background:#1b272d;border:1px solid #384951;padding:10px;border-radius:6px;color:white;font:inherit;box-sizing:border-box;max-width:100%}}section{{overflow-x:auto}}
a{{color:#76e3be;white-space:nowrap}}article,p{{word-break:keep-all}}label{{display:inline-flex;align-items:center;margin:8px;gap:6px}}input[type=checkbox]{{width:18px;height:18px;accent-color:#76e3be}}details table{{table-layout:fixed}}details td{{vertical-align:top}}details td:first-child{{width:26%}}details td:not(:first-child){{width:37%}}summary{{overflow-wrap:anywhere}}
button{{cursor:pointer;background:#24363e;color:#edf5f4;border:1px solid #58727d;border-radius:6px;padding:10px 14px;font:inherit}}button:hover{{background:#304b56}}.filters{{display:flex;align-items:center;flex-wrap:wrap;gap:8px}}.filters input[type=search]{{flex:1 1 175px;min-width:0}}.filters label{{margin:0}}.filters button{{white-space:nowrap}}.mode{{font-size:14px;color:#afc2cd}}.mode strong{{color:#edf5f4}}.stats{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(300px,100%),1fr));gap:12px}}.stats article{{margin:0}}.stats strong{{display:block}}.stats span{{white-space:nowrap;display:inline-block;margin-right:10px}}
@media(max-width:640px){{body{{margin-top:24px}}h1{{font-size:26px}}details tr:first-child{{display:none}}details table,details tbody,details tr.row:not([hidden]),details td{{display:block}}details td:first-child,details td:not(:first-child){{width:auto}}details td:first-child{{background:#1b272d;border-radius:6px;padding:10px}}details td:not(:first-child):before{{display:block;color:#afc2cd;font-size:12px}}details td:nth-child(2):before{{content:attr(data-heading)}}details td:nth-child(3):before{{content:attr(data-heading)}}details tr+tr{{padding:10px 0}}}}
</style><b>ROBOTOPS　/　AUDIT DIFF</b><h1>{ui("Compare audits", "검사 결과 비교")}</h1>""",
        f"<p>{describe(a)}　→　{describe(b)}</p>",
    ]
    if a["deep"] != b["deep"]:
        body.append(
            f'<article class="WARN">{ui("Audit modes differ. Checks run on only one side are counted separately. Differences cannot be attributed solely to data quality.", "검사 모드가 다릅니다. 한쪽에서만 수행한 검사는 별도로 집계했습니다. 변경 원인을 데이터 품질로 단정할 수 없습니다.")}</article>'
        )
    if a["without_digest"] or b["without_digest"]:
        body.append(
            f"<p>{ui('Missing result hashes prevent verifying recording changes. Before ·', '결과 해시가 없어 내용 변경 여부를 대조할 수 없는 시연이 이전')} {a['without_digest']}{ui(' recordings, after ·', '편, 이후')} {b['without_digest']}{ui(' recordings.', '편입니다.')}</p>"
        )
    strict = report["strict"]
    mode = ui("Strict gate", "엄격 판정") if strict else ui("Default gate", "기본 판정")
    body.append(
        f'<p class="mode">{ui("Gate policy", "판정 기준")}　<strong>{mode}</strong></p>'
    )
    reasons = report["gate_reasons"]
    if reasons:
        why = " · ".join(ui(*REASONS[x]) for x in reasons)
        body.append(
            f'<article><strong class="WARN">{ui("Gate blocked", "자동 판정 중단")}</strong><br>{why}</article>'
        )
    else:
        body.append(f"<article><b>{ui('Gate passed', '자동 판정 통과')}</b></article>")
    labels = {
        "same": ui("Match", "일치"),
        "different": ui("Changed", "변경"),
        "invalid": ui("Invalid", "유효하지 않음"),
        "missing": ui("Missing evidence", "기록 없음"),
    }
    alignment = report["alignment"]
    common = sum(alignment["axis"].values())
    body.append(
        f'<h2>{ui("Shared recordings", "공통 시연")} {common:,}{ui(" · Comparison conditions", "편의 비교 조건")}</h2><div class="stats">'
    )
    for key, heading in (
        ("axis", ui("Timestamps and frame indices", "시각·프레임 번호")),
        ("rules", ui("Validation rules", "검사 규칙")),
    ):
        body.append(f"<article><strong>{heading}</strong>")
        for state, n in alignment[key].items():
            if n or state == "same":
                shade = "PASS" if state == "same" else "WARN"
                body.append(
                    f'<span class="{shade}">{labels[state]} {n:,}{ui(" recording" if n == 1 else " recordings", "편")}</span>'
                )
        body.append("</article>")
    body.append("</div>")
    if alignment["axis"]["different"] or alignment["axis"]["invalid"]:
        body.append(
            f'<p class="WARN">{ui("Recordings with mismatched or invalid timestamps or frame indices are excluded from row comparison.", "시각이나 프레임 번호가 달라졌거나 유효하지 않은 시연은 문제 행 대조에서 제외했습니다.")}</p>'
        )
    if alignment["axis"]["missing"]:
        rule = (
            ui(
                "Strict mode excludes recordings without row fingerprints.",
                "엄격 판정에서는 행 지문이 빠진 시연을 문제 행 대조에서 제외합니다.",
            )
            if strict
            else ui(
                "Default mode matches by row number when type, row count and clock type agree. Actual timing and frame indices remain unverified.",
                "기본 판정에서는 시연 분류·행 수·시간축 종류가 같으면 행 번호로 대조합니다. 실제 시각과 프레임 번호의 일치 여부는 확인할 수 없습니다.",
            )
        )
        body.append(
            f'<p class="WARN">{ui("Some records lack row fingerprints.", "행 지문이 없는 기록이 있습니다.")} {rule}</p>'
        )
    if alignment["rules"]["different"] or alignment["rules"]["missing"]:
        body.append(
            f"<p>{ui('Rule differences can affect results where rules cannot be verified. Strict mode blocks these cases.', '검사 규칙의 일치가 확인되지 않은 시연은 규칙 변경으로 결과가 달라질 수 있습니다. 엄격 판정에서는 통과하지 않습니다.')}</p>"
        )
    totals = report["frame_totals"]
    body.append(f"""<h2>{ui("Flagged row changes", "문제 행 변화")}</h2><article>
<strong class="WARN">{ui("Added", "추가")} {totals["added"]:,}</strong>　·　<b>{ui("Cleared", "해제")} {totals["cleared"]:,}</b>　{ui("· Retained", "·\u3000유지")} {totals["retained"]:,}
<br>{ui("Checks with flagged rows ·", "문제 행이 있는 검사 중")} {totals["compared_checks"]:,}{ui(" compared ·", "건 대조 ·")} {totals["uncompared_checks"]:,}{ui(" incomparable", "건 대조 불가")}　<a href="#items">{ui("Show details", "세부 항목 보기")}</a></article>
<p>{ui("Comparison uses zero-based rows for checks run on both sides with matching type, row count and clock. Fingerprints include timestamps and explicit frame indices. Automatically assigned indices cannot confirm image alignment. Each check counts separately. Cleared means the check no longer flags a row. It does not confirm matching capture times or resolution of the underlying issue.", "시연 분류·행 수·시간축 종류가 같고 양쪽에서 실행한 검사끼리 0부터 시작하는 행 번호를 비교합니다. 행 지문에는 시간축 값과 명시된 프레임 번호가 들어갑니다. 시각 없이 자동으로 붙인 행 번호는 영상의 일치 여부를 알려주지 않습니다. 같은 행도 검사별로 셉니다. 해제는 해당 검사에서 더 이상 표시되지 않은 행입니다. 촬영 시각의 일치나 실제 문제의 해결을 보장하지 않습니다.")}</p>""")
    groups = report["groups"]
    body.append(
        f"<article>{ui('More severe', '심각도 상승')} {groups['regression']:,}{ui(' · Less severe', '건\u3000·\u3000심각도 하락')} {groups['improvement']:,}{ui(' · New issues', '건\u3000·\u3000새로 확인한 문제')} {groups['new_issue']:,}{ui(' · Unverified prior issues', '건\u3000·\u3000이전 문제 확인 불가')} {groups['unverified']:,}{ui(' items', '건')}</article>"
    )
    body.append(
        f"<p>{ui('Checks match by recording ID and key. Severity compares PASS, WARN and FAIL. Warnings and failures in previously unrun checks count as new issues.', '같은 시연 ID와 검사 키를 짝지었습니다. PASS, WARN, FAIL 사이의 변화만 심각도에 포함합니다. 이전에 수행하지 않은 항목에서 나온 경고와 실패는 새로 확인한 문제로 표시합니다.')}</p><h2>{ui('Counts by status', '상태별 건수')}</h2><table><tr><th>{ui('Previous', '이전')}</th><th>{ui('After', '이후')}</th><th>{ui('Count', '항목 수')}</th></tr>"
    )

    def text(v):
        return ui("Missing", "항목 없음") if v == "MISSING" else v

    for row in report["transitions"]:
        body.append(
            f"<tr><td>{text(row['before'])}</td><td>{text(row['after'])}</td><td>{row['count']:,}</td></tr>"
        )
    body.append(
        f'</table><h2 id="items">{ui("Recordings and checks", "시연과 검사 항목")}</h2><div class="filters"><input type="search" aria-label="{ui("Search", "검색")}" id="q" placeholder="{ui("Recording ID or check name", "시연 ID 또는 검사명")}"><button type="button" id="reset">{ui("Reset", "초기화")}</button><label><input type="checkbox" id="added">{ui("Only checks with new flagged rows", "문제 행이 추가된 검사만 보기")}</label></div><p id="count" role="status"></p>'
    )

    def group(label, items, headers=(ui("Previous", "이전"), ui("After", "이후"))):
        if not items:
            return
        body.append(
            f"<details {'open' if len(items) <= 12 else ''}><summary>{label} · {len(items):,}</summary><section><table><tr><th>{ui('Recordings', '시연')}</th><th>{headers[0]}</th><th>{headers[1]}</th></tr>"
        )
        for name, left, right, added in items:
            body.append(
                f'<tr class="row" data-added="{int(added)}"><td>{name}</td><td data-heading="{headers[0]}">{left}</td><td data-heading="{headers[1]}">{right}</td></tr>'
            )
        body.append("</table></section></details>")

    def episode(item):
        return (
            escape(
                f"{item['family']} · {item['n']:,}{ui(' rows ·', '행 ·')} {item['clock']}"
            )
            if item
            else ui("Recording unavailable", "시연 없음")
        )

    group(
        ui("Recording composition or time base changed", "시연 구성이나 시간축 변경"),
        [
            (escape(r["id"]), episode(r["before"]), episode(r["after"]), False)
            for r in report["episodes"]
        ],
    )
    group(
        ui("Review row data and validation rules", "행 정보·검사 규칙 확인 필요"),
        [
            (escape(r["id"]), labels[r["axis"]], labels[r["rules"]], False)
            for r in report["alignment_details"]
        ],
        (
            ui("Timestamps and frame indices", "시각·프레임 번호"),
            ui("Validation rules", "검사 규칙"),
        ),
    )
    for key, label in NAMES.items():
        group(
            ui(*label),
            [
                (
                    escape(r["id"]) + "<br><small>" + escape(r["key"]) + "</small>",
                    _detail(r["before"], r["frame_delta"], True),
                    _detail(r["after"], r["frame_delta"], False),
                    bool(r["frame_delta"] and r["frame_delta"]["added"]),
                )
                for r in report["changes"]
                if r["kind"] == key
            ],
        )
    from ._comparison_script import SCRIPT

    body.extend(["<script>", SCRIPT, "</script></html>"])
    with Path(out).open("x", encoding="utf-8") as f:
        f.write("".join(body))
