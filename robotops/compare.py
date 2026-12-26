"""Compare two complete saved audits by episode and check, without source data."""

from collections import Counter
from html import escape
from pathlib import Path

from .report import _digest
from .util import read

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


def _load(path):
    path = Path(path)
    header = read(path / "summary.json")
    if (
        not isinstance(header, dict)
        or type(header.get("deep")) is not bool
        or type(header.get("total")) is not int
        or header["total"] < 1
        or type(header.get("completed")) is not int
        or type(header.get("rows")) is not int
        or not isinstance(header.get("checks"), dict)
        or any(type(v) is not int for v in header["checks"].values())
        or header.get("completed") != header["total"]
    ):
        raise ValueError(f"Expected a complete audit: {path}")
    selection = path / "selection.json"
    items = {}
    checks = {}
    missing_hashes = 0
    for file in sorted((path / "episodes").glob("*.json")):
        item = read(file)
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("id"), str)
            or not item["id"]
            or item["id"] in items
            or not isinstance(item.get("family"), str)
            or (item.get("clock") is not None and not isinstance(item["clock"], str))
            or type(item.get("n")) is not int
            or item["n"] < 0
            or not isinstance(item.get("checks"), list)
            or not item["checks"]
        ):
            raise ValueError(f"Invalid or duplicate episode: {file}")
        if "result_sha256" in item:
            if item["result_sha256"] != _digest(item):
                raise ValueError(f"Changed audit record: {item['id']}")
        else:
            if selection.exists() and item.get("fingerprint"):
                raise ValueError(f"Missing result digest: {item['id']}")
            missing_hashes += 1
        name = item["id"]
        items[name] = {k: item.get(k) for k in ("family", "n", "clock")}
        for c in item["checks"]:
            if (
                not isinstance(c, dict)
                or not isinstance(c.get("key"), str)
                or not c["key"]
                or (name, c["key"]) in checks
                or c.get("status") not in ("PASS", "SKIP", "WARN", "FAIL")
                or type(c.get("count")) is not int
                or c["count"] < 0
                or not isinstance(c.get("frames"), list)
                or not all(type(i) is int and i >= 0 for i in c["frames"])
                or not isinstance(c.get("note"), str)
            ):
                raise ValueError(f"Invalid or duplicate check: {name}")
            checks[name, c["key"]] = c
    if selection.exists():
        chosen = read(selection)
        if (
            not isinstance(chosen, dict)
            or chosen.get("deep") is not header["deep"]
            or not isinstance(chosen.get("ids"), list)
            or not all(isinstance(k, str) for k in chosen["ids"])
            or sorted(chosen["ids"]) != sorted(items)
        ):
            raise ValueError(f"Selection mismatch: {path}")
    counts = Counter(c["status"] for c in checks.values())
    if (
        len(items) != header["total"]
        or sum(v["n"] for v in items.values()) != header.get("rows")
        or dict(counts) != header.get("checks")
    ):
        raise ValueError(f"Summary does not match episodes: {path}")
    info = dict(
        deep=header["deep"],
        episodes=len(items),
        rows=header["rows"],
        checks=dict(counts),
        without_digest=missing_hashes,
    )
    return info, items, checks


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


def compare(before, after):
    left, old, a = _load(before)
    right, new, b = _load(after)
    groups = Counter()
    transitions = Counter()
    changed = []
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
            changed.append(dict(id=k[0], key=k[1], kind=kind, before=x, after=y))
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
    for kind in (
        "regression",
        "new_issue",
        "unverified",
        "coverage_lost",
        "changed_issue",
    ):
        if groups[kind]:
            reasons.append(kind)
    return dict(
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


def _detail(c):
    if not c:
        return "항목 없음"
    status = c["status"]
    text = f'<strong class="{status}">{status}</strong>'
    if status not in ("WARN", "FAIL"):
        return text
    first = ", ".join(map(str, c["frames"][:8]))
    return text + " · " + escape(c["note"]) + (f"<br>대표 행 {first}" if first else "")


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
        '</table><h2>시연과 검사 항목</h2><input aria-label="검색" id="q" placeholder="시연 ID 또는 검사명"><p id="count"></p>'
    )

    def group(label, items):
        if not items:
            return
        body.append(
            f"<details {'open' if len(items) <= 12 else ''}><summary>{label} · {len(items):,}</summary><section><table><tr><th>시연</th><th>이전</th><th>이후</th></tr>"
        )
        for name, left, right in items:
            body.append(
                f'<tr class="row"><td>{name}</td><td>{left}</td><td>{right}</td></tr>'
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
            (escape(r["id"]), episode(r["before"]), episode(r["after"]))
            for r in report["episodes"]
        ],
    )
    for key, label in NAMES.items():
        group(
            label,
            [
                (
                    escape(r["id"]) + "<br><small>" + escape(r["key"]) + "</small>",
                    _detail(r["before"]),
                    _detail(r["after"]),
                )
                for r in report["changes"]
                if r["kind"] == key
            ],
        )
    body.append("""<script>
const q=document.getElementById('q');
const groups=[...document.querySelectorAll('details')];
function filter(){
 let total=0;
 for(const group of groups){
  let found=0;
  for(const row of group.querySelectorAll('.row')){
   row.hidden=!row.cells[0].textContent.toLowerCase().includes(q.value.trim().toLowerCase());
   if(!row.hidden)found++;
  }
  total+=found;group.hidden=!found;
  group.open=q.value?!!found:group.hasAttribute('data-start');
 }
 document.getElementById('count').textContent='표시할 세부 항목 '+total+'건 · 유지된 PASS와 SKIP은 위 통계에만 포함됩니다.';
}
groups.forEach(x=>{if(x.open)x.dataset.start='1'});q.oninput=filter;filter();
</script></html>""")
    with Path(out).open("x", encoding="utf-8") as f:
        f.write("".join(body))
