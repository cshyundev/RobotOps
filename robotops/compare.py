"""Compare two complete saved audits by episode and check, without source data."""

from collections import Counter
from html import escape
from pathlib import Path

from .records import frame_ranges, load_complete

SEVERITY = {"PASS": 0, "WARN": 1, "FAIL": 2}
NAMES = {
    "regression": "심각도 상승",
    "improvement": "심각도 하락",
    "new_issue": "새로 확인한 문제",
    "unverified": "이전 문제 확인 불가",
    "changed_issue": "문제 세부 내용 변경",
    "coverage_lost": "검사 범위 감소",
    "coverage_gained": "검사 범위 증가",
    "not_run": "미실행 항목 변화",
    "persistent": "같은 경고·실패",
    "unchanged": "통과·건너뜀 유지",
}


REASONS = {
    **NAMES,
    "current_failures": "이후 검사에 실패가 남아 있음",
    "different_modes": "검사 모드가 다름",
    "different_axes": "시각 또는 프레임 번호 변경",
    "invalid_axes": "유효하지 않은 행 정보",
    "missing_axis_fingerprints": "행 지문 누락",
    "different_rules": "검사 규칙 변경",
    "missing_rule_fingerprints": "검사 규칙 지문 누락",
    "missing_digests": "결과 해시 누락",
    "different_episodes": "시연 목록 변경",
    "changed_metadata": "시연 분류·행 수·시간축 변경",
    "new_affected_frames": "추가된 문제 행이 있음",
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
        return "항목 없음"
    status = c["status"]
    text = f'<strong class="{status}">{status}</strong>'
    if status not in ("WARN", "FAIL"):
        return text
    text += " · " + escape(c["note"])
    if not c["frames"]:
        return text
    text += f"<br>문제 {c['count']:,}행"
    if delta is None:
        return (
            text
            + f"<br><small>행 대조 불가 · 대표 행 {frame_ranges(c['frames'][:8])}</small>"
        )
    diff = delta["cleared" if before else "added"]
    if diff:
        label = "해제" if before else "추가"
        color = "PASS" if before else "WARN"
        text += f'<br><strong class="{color}">{label} {len(diff):,}행</strong> · {frame_ranges(diff)}'
    if not before and delta["retained"]:
        text += (
            f"<br><small>유지 {delta['retained']:,}행 · 대표 행 {frame_ranges(c['frames'][:8])}</small>"
            if not diff
            else f"<br><small>유지 {delta['retained']:,}행</small>"
        )
    return text


def render_diff(report, out):
    a, b = report["before"], report["after"]

    def describe(info):
        return (
            "전체" if info["deep"] else "기본"
        ) + f" 검사 · {info['episodes']:,}편 · {info['rows']:,}행"

    body = [
        """<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>RobotOps · 검사 비교</title><style>
body{max-width:1060px;background:#10161a;color:#edf5f4;margin:40px auto;padding:0 4%;font:15px/1.65 -apple-system,sans-serif}b,.PASS{color:#76e3be}h1{letter-spacing:-1px}p,.SKIP,small{color:#afc2cd}article{background:#1b272d;padding:15px 20px;margin:18px 0;border-radius:12px}
.WARN{color:#ffcc82}.FAIL{color:#ff9f9f}summary{cursor:pointer;font-size:17px;font-weight:600}details{border-bottom:1px solid #30404a;padding:14px 0}table{width:100%;text-align:left;font-variant-numeric:tabular-nums;border-collapse:collapse}td,th{padding:9px 5px;overflow-wrap:anywhere}tr+tr{border-top:1px solid #30404a}td{width:33%}input{background:#1b272d;border:1px solid #384951;padding:10px;border-radius:6px;color:white;font:inherit;box-sizing:border-box;max-width:100%}section{overflow-x:auto}
a{color:#76e3be;white-space:nowrap}article,p{word-break:keep-all}label{display:inline-flex;align-items:center;margin:8px;gap:6px}input[type=checkbox]{width:18px;height:18px;accent-color:#76e3be}details table{table-layout:fixed}details td{vertical-align:top}details td:first-child{width:26%}details td:not(:first-child){width:37%}summary{overflow-wrap:anywhere}
@media(max-width:640px){body{margin-top:24px}h1{font-size:26px}details tr:first-child{display:none}details table,details tbody,details tr.row:not([hidden]),details td{display:block}details td:first-child,details td:not(:first-child){width:auto}details td:first-child{background:#1b272d;border-radius:6px;padding:10px}details td:not(:first-child):before{display:block;color:#afc2cd;font-size:12px}details td:nth-child(2):before{content:"이전"}details td:nth-child(3):before{content:"이후"}details tr+tr{padding:10px 0}}
</style><b>ROBOTOPS　/　AUDIT DIFF</b><h1>검사 결과 비교</h1>""",
        f"<p>{describe(a)}　→　{describe(b)}</p>",
    ]
    if a["deep"] != b["deep"]:
        body.append(
            '<article class="WARN">검사 모드가 다릅니다. 한쪽에서만 수행한 검사는 별도로 집계했습니다. 변경 원인을 데이터 품질로 단정할 수 없습니다.</article>'
        )
    if a["without_digest"] or b["without_digest"]:
        body.append(
            f"<p>결과 해시가 없어 내용 변경 여부를 대조할 수 없는 시연이 이전 {a['without_digest']}편, 이후 {b['without_digest']}편입니다.</p>"
        )
    reasons = report["gate_reasons"]
    if reasons:
        why = " · ".join(REASONS[x] for x in reasons)
        body.append(
            f'<article><strong class="WARN">자동 판정 중단</strong><br>{why}</article>'
        )
    else:
        body.append("<article><b>자동 판정 통과</b></article>")
    totals = report["frame_totals"]
    body.append(f"""<h2>문제 행 변화</h2><article>
<strong class="WARN">추가 {totals["added"]:,}</strong>　·　<b>해제 {totals["cleared"]:,}</b>　·　유지 {totals["retained"]:,}
<br>문제 행이 있는 검사 중 {totals["compared_checks"]:,}건 대조 · {totals["uncompared_checks"]:,}건 대조 불가　<a href="#items">세부 항목 보기</a></article>
<p>같은 시연에서 분류·행 수·시간축 종류가 일치하고 양쪽에서 수행한 검사끼리 0부터 시작하는 행 번호를 비교합니다. 같은 행도 검사별로 셉니다. 해제는 해당 검사에서 더 이상 표시되지 않은 행입니다. 촬영 시각의 일치나 실제 문제의 해결을 보장하지 않습니다.</p>""")
    groups = report["groups"]
    body.append(
        f"<article>심각도 상승 {groups['regression']:,}건　·　심각도 하락 {groups['improvement']:,}건　·　새로 확인한 문제 {groups['new_issue']:,}건　·　이전 문제 확인 불가 {groups['unverified']:,}건</article>"
    )
    body.append(
        "<p>같은 시연 ID와 검사 키를 짝지었습니다. PASS, WARN, FAIL 사이의 변화만 심각도에 포함합니다. 이전에 수행하지 않은 항목에서 나온 경고와 실패는 새로 확인한 문제로 표시합니다.</p><h2>상태별 건수</h2><table><tr><th>이전</th><th>이후</th><th>항목 수</th></tr>"
    )

    def text(v):
        return "항목 없음" if v == "MISSING" else v

    for row in report["transitions"]:
        body.append(
            f"<tr><td>{text(row['before'])}</td><td>{text(row['after'])}</td><td>{row['count']:,}</td></tr>"
        )
    body.append(
        '</table><h2 id="items">시연과 검사 항목</h2><input type="search" aria-label="검색" id="q" placeholder="시연 ID 또는 검사명"><label><input type="checkbox" id="added">문제 행이 추가된 검사만 보기</label><p id="count"></p>'
    )

    def group(label, items):
        if not items:
            return
        body.append(
            f"<details {'open' if len(items) <= 12 else ''}><summary>{label} · {len(items):,}</summary><section><table><tr><th>시연</th><th>이전</th><th>이후</th></tr>"
        )
        for name, left, right, added in items:
            body.append(
                f'<tr class="row" data-added="{int(added)}"><td>{name}</td><td>{left}</td><td>{right}</td></tr>'
            )
        body.append("</table></section></details>")

    def episode(item):
        return (
            escape(f"{item['family']} · {item['n']:,}행 · {item['clock']}")
            if item
            else "시연 없음"
        )

    group(
        "시연 구성이나 시간축 변경",
        [
            (escape(r["id"]), episode(r["before"]), episode(r["after"]), False)
            for r in report["episodes"]
        ],
    )
    for key, label in NAMES.items():
        group(
            label,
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
    body.append("""<script>
const q=document.getElementById('q');
const added=document.getElementById('added');
const groups=[...document.querySelectorAll('details')];
function filter(){
 let total=0;
 const query=q.value.trim().toLowerCase();
 for(const group of groups){
  let found=0;
  for(const row of group.querySelectorAll('.row')){
   row.hidden=(added.checked && row.dataset.added!=='1') || !row.cells[0].textContent.toLowerCase().includes(query);
   if(!row.hidden)found++;
  }
  total+=found;group.hidden=!found;
  group.open=(query||added.checked)?!!found:group.hasAttribute('data-start');
 }
 document.getElementById('count').textContent='표시할 세부 항목 '+total+'건 · 유지된 PASS와 SKIP은 위 통계에만 포함됩니다.';
}
groups.forEach(x=>{if(x.open)x.dataset.start='1'});q.oninput=filter;added.onchange=filter;filter();
</script></html>""")
    with Path(out).open("x", encoding="utf-8") as f:
        f.write("".join(body))
