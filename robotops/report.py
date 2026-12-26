"""Idempotent scans with input fingerprints, atomic episode results and HTML."""

import hashlib
import json
import os
from collections import Counter, defaultdict
from html import escape
from pathlib import Path

from .checks import validate
from .data import catalog, load
from .util import file_stamp, read, sha, write


def summary(items, path, expected, deep):
    totals = Counter()
    groups = defaultdict(Counter)
    details = []
    for item in items:
        counts = Counter(c["status"] for c in item["checks"])
        totals.update(counts)
        g = groups[item["family"]]
        g["ep"] += 1
        g["n"] += item["n"]
        g.update(counts)
        g["ep_fail"] += int(bool(counts["FAIL"]))
        g["ep_warn"] += int(bool(counts["WARN"]))
        issues = [c for c in item["checks"] if c["status"] in ("WARN", "FAIL")]
        lines = "".join(
            '<li><b class="%s">%s</b> %s · %s %s</li>'
            % (
                c["status"],
                c["status"],
                escape(c["key"]),
                escape(c["note"]),
                escape(str(c.get("frames", [])[:12])),
            )
            for c in issues
        )
        details.append(
            (
                counts["FAIL"],
                counts["WARN"],
                f'<details><summary>{escape(item["id"])}　{item["n"]:,} rows　 <b class="FAIL">{counts["FAIL"]} FAIL</b>　<b class="WARN">{counts["WARN"]} WARN</b>　{counts["SKIP"]} SKIP</summary><ul>{lines or "실행한 검사 중 경고 없음"}</ul></details>',
            )
        )
    data = dict(
        total=expected,
        presentation_episodes=sum(
            item.get("clock") == "presentation" for item in items
        ),
        completed=len(items),
        deep=deep,
        rows=sum(i["n"] for i in items),
        checks=dict(totals),
        families={f: dict(g) for f, g in groups.items()},
    )
    write(path / "summary.json", data)
    table = "".join(
        "<tr><td>"
        + escape(f)
        + "</td>"
        + "".join(
            f"<td>{g[k]:,}</td>"
            for k in ["ep", "n", "ep_fail", "ep_warn", "PASS", "SKIP"]
        )
        + "</tr>"
        for f, g in groups.items()
    )
    body = (
        f"""<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
 <title>RobotOps · Validation</title><style>
 body{{max-width:1050px;margin:5vh auto;padding:0 3vw;background:#111719;color:#e2eceb;font:15px/1.65 -apple-system,sans-serif}}small{{font:bold 12px monospace;color:#64dfb8;letter-spacing:2px}}h1{{font-size:32px;letter-spacing:-1px}}p{{color:#a9bcc1}}table{{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}}td,th{{text-align:right;padding:12px;border-bottom:1px solid #344048}}td:first-child,th:first-child{{text-align:left}}th{{color:#83dbc5}}details{{padding:8px;border-bottom:1px solid #2a3438}}summary{{cursor:pointer;overflow-wrap:anywhere}}.WARN{{color:#ffc579}}.FAIL{{color:#fc978e}}section{{overflow:auto}}input{{padding:12px;background:#1f282a;color:white;border:1px solid #4b5c60;border-radius:5px}}</style>
 <small>ROBOTOPS　 /　 {"DEEP" if deep else "QUICK"} AUDIT</small><h1>데이터 검증　{len(items)} / {expected}편</h1>
 <p>총 {data["rows"]:,}행　 ·　검사 {totals.total():,}건　 ·　실패 {totals["FAIL"]}건　 ·　경고 {totals["WARN"]}건</p>
 <section><table><tr><th>데이터셋</th><th>시연</th><th>행</th><th>실패 시연</th><th>경고 시연</th><th>통과 항목</th><th>건너뜀</th></tr>{table}</table></section>
 <p>실패와 경고는 한 시연에 함께 나타날 수 있습니다. 항목 수는 프레임 수와 다릅니다. 영상은 {"전체 디코딩과 제공된 참조 해시 비교를 시도했습니다" if deep else "메타데이터 중심으로 검사했습니다"}. 경고는 검토 후보이며 작업 성공 여부와 충돌은 판정하지 않습니다.</p>
 <p>영상 표시 시각으로 검사한 시연 {data["presentation_episodes"]}편 · 표시 간격이 달라져도 촬영 장치의 결함을 의미하지는 않습니다.</p>
 <h2>에피소드별 결과</h2><input placeholder="ID 검색" oninput="document.querySelectorAll('details').forEach(d=>d.hidden=!d.textContent.toLowerCase().includes(this.value.toLowerCase()))"><p>클릭하면 경고와 실패 항목별 첫 12개 행 번호가 표시됩니다. 번호는 0부터 시작합니다.</p>"""
        + "".join(x[2] for x in sorted(details, reverse=True))
        + "</html>"
    )
    tmp = path / "index.tmp"
    tmp.write_text(body)
    os.replace(tmp, path / "index.html")
    return data


def fingerprint(e, deep):
    files = {e.src.path, *[v for v in e.cameras.values() if isinstance(v, Path)]}
    files.update(
        x
        for x in (
            e.robot.get("path"),
            e.src.options.get("info"),
            e.src.options.get("annotation"),
            e.meta.get("derived"),
            e.meta.get("sidecar"),
        )
        if x
    )
    stamps = []
    for x in sorted(map(Path, files)):
        if x.is_dir():
            xs = [x, *sorted(x.rglob("*"))]
        else:
            xs = [x]
        stamps.extend(file_stamp(f) for f in xs)
    return hashlib.sha256(
        repr(
            (
                e.src.options,
                stamps,
                deep,
                [
                    sha(Path(__file__).with_name(k + ".py"))
                    for k in ["checks", "data", "geometry", "signals"]
                ],
            )
        ).encode()
    ).hexdigest()


def audit(path, ids=None, deep=False, resume=False):
    import fcntl

    path = Path(path).resolve()
    path.mkdir(parents=True, exist_ok=True)
    with (path / ".audit.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as ex:
            raise RuntimeError(f"Audit already running in {path}") from ex
        return _audit(path, ids, deep, resume)


def _digest(row):
    canonical = json.dumps(
        {k: v for k, v in row.items() if k != "result_sha256"},
        sort_keys=True,
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def read_selection(path):
    stored = read(path)
    if (
        not isinstance(stored, dict)
        or type(stored.get("deep")) is not bool
        or not isinstance(stored.get("ids"), list)
        or not stored["ids"]
        or not all(isinstance(k, str) and k for k in stored["ids"])
        or len(set(stored["ids"])) != len(stored["ids"])
        or ("result_sha256" in stored and stored["result_sha256"] != _digest(stored))
    ):
        raise ValueError("Invalid selection.json")
    return stored


def _episode_result(src, id, deep, dest, resume):
    cached = {}
    if resume and dest.exists():
        try:
            row = read(dest)
            if (
                isinstance(row, dict)
                and row.get("id") == id
                and row.get("family") == src.family
                and isinstance(row.get("checks"), list)
                and row["checks"]
                and row.get("result_sha256") == _digest(row)
            ):
                cached = row
        except ValueError:
            pass
    try:
        e = load(src)
        key = fingerprint(e, deep)
        if cached.get("fingerprint") == key:
            return cached
        item = dict(
            id=id,
            family=src.family,
            n=len(e),
            clock=e.clock,
            checks=validate(e, deep),
            fingerprint=key,
        )
    except Exception as ex:
        item = dict(
            id=id,
            family=src.family,
            n=0,
            checks=[
                dict(key="reader", status="FAIL", note=str(ex), frames=[], count=0)
            ],
        )
    # A storage error must not replace a good record with a reader failure.
    item["result_sha256"] = _digest(item)
    write(dest, item)
    return item


def _audit(path, ids, deep, resume):
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    has_summary = (path / "summary.json").exists()
    if has_summary and not resume:
        raise FileExistsError("Use a new output directory or --resume")
    selection_path = path / "selection.json"
    existing = set((path / "episodes").glob("*.json"))
    stored = read_selection(selection_path) if selection_path.exists() else None
    if stored is None and (has_summary or existing):
        raise ValueError(
            "Missing selection.json. Preserve the report and use a new output directory."
        )
    if stored and resume and ids is None:
        ids = stored["ids"]
    rows = catalog()
    ids = list(rows) if ids is None else list(ids)
    if not ids or len(set(ids)) != len(ids):
        raise ValueError("Select at least one unique episode")
    missing = [k for k in ids if k not in rows]
    if missing:
        raise ValueError(f"Unavailable episodes: {missing[:5]}")
    if stored and (stored["ids"] != ids or stored["deep"] is not deep):
        raise ValueError(
            "Different selection or check mode. Use a separate output directory."
        )
    paths = {
        id: path / "episodes" / (hashlib.sha256(id.encode()).hexdigest()[:20] + ".json")
        for id in ids
    }
    if not existing.issubset(paths.values()):
        raise ValueError(
            "Unexpected audit records for this selection. Use a new output directory."
        )
    if stored is None or "result_sha256" not in stored:
        selection = {"ids": ids, "deep": deep}
        selection["result_sha256"] = _digest(selection)
        write(selection_path, selection)
    items = []
    for i, id in enumerate(ids):
        item = _episode_result(rows[id], id, deep, paths[id], resume)
        items.append(item)
        print(
            f"{i + 1}/{len(ids)} {id} "
            + ",".join(
                c["key"] for c in item["checks"] if c["status"] in ("WARN", "FAIL")
            ),
            flush=True,
        )
        if deep or i % 20 == 0:
            summary(items, path, len(ids), deep)
    return summary(items, path, len(ids), deep)
