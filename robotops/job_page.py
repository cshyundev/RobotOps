"""Generate a self-contained, script-free entry point for a completed job copy."""

from datetime import UTC, datetime
from html import escape

from .report_ui import localized
from .report_ui import text as ui
from .util import read

_STYLE = """
*{box-sizing:border-box}
body{margin:0;background:#111719;color:#eaf1f0;font:16px/1.6 -apple-system,BlinkMacSystemFont,sans-serif;overflow-wrap:anywhere}
main{max-width:920px;margin:auto;padding:46px 5vw}
header,article,footer{border-bottom:1px solid #354544;padding:0 0 24px}
header>span,article>span{color:#7ce1bf;letter-spacing:.12em;font:bold 13px monospace}
h1{font-size:clamp(25px,4.5vw,39px);line-height:1.25;margin:20px 0 12px}
p{color:#adc0c1;margin:6px 0}
h2{font-size:19px;margin:0}
article{display:grid;grid-template-columns:3ch 1fr;gap:16px;padding-top:25px}
article>span{padding-top:7px}
a{color:#89e7cb;text-underline-offset:4px}
a:hover,a:focus-visible{color:white}
nav{display:flex;gap:12px 24px;flex-wrap:wrap;margin-top:14px}
footer{padding:25px 0 0;border:0;font-size:14px}
code span{white-space:nowrap}
code{display:block;padding:12px;background:#20302f;border-radius:6px;color:#e5f6ec}
@media(max-width:500px){main{padding-top:28px}article{gap:10px}body{font-size:15px}}
"""


def _details(folder, step):
    task = step["task"]
    if task == "infer":
        title = f"{step['id']} · {step.get('camera', '')}"
        desc = (
            f"{ui('Inputs', '입력')} {len(step.get('frames', [0]))}{ui(' rows /', '행\u3000/')}　"
            + ", ".join(step["models"])
        )
        return (
            title,
            desc,
            {
                "preview.html": ui("Preview", "미리보기"),
                "predictions.json": ui("Predictions", "분석 기록"),
            },
        )
    if task == "audit":
        summary = read(folder / "summary.json")
        checks = summary["checks"]
        title = (
            ui("Full video audit", "전체 디코딩 검사")
            if summary["deep"]
            else ui("Basic audit", "기본 검사")
        )
        desc = f"{summary['completed']:,}{ui(' recordings ·', '편 ·')} {summary['rows']:,}{ui(' rows / Warnings', '행\u3000/\u3000경고')} {checks.get('WARN', 0):,}{ui(' · Failures', '건 · 실패')} {checks.get('FAIL', 0):,}{ui(' · Skipped', '건 · 건너뜀')} {checks.get('SKIP', 0):,}{ui(' items', '건')}"
        return (
            title,
            desc,
            {
                "index.html": ui("Audit report", "검사 보고서"),
                "summary.json": ui("Summary JSON", "집계 JSON"),
            },
        )
    if task == "inspect":
        return (
            ui("Research", "자료 조사"),
            ui("Saved research results", "저장한 조사 결과"),
            {
                "research.html": ui("Search index", "색인 검색"),
                "research.json": ui("Research records", "조사 기록"),
            },
        )
    return (
        ui("Local command", "로컬 명령"),
        ui(
            "See the step folder for command outputs.",
            "명령이 남긴 파일은 해당 단계 폴더에서 확인하세요.",
        ),
        {},
    )


def _timestamp(value):
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is not None:
            short = dt.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
            return f'<time datetime="{escape(value)}">{short}</time>'
    except (ValueError, OverflowError):
        pass
    return escape(value)


@localized
def render(folder, state):
    spec = read(folder / "job.json")
    title = escape(state.get("title") or state["id"])
    html = [
        f"""<!doctype html><html lang="{ui("en", "ko")}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} · RobotOps</title><style>{_STYLE}</style></head><body><main>
<header><span>{ui("ROBOTOPS\u3000 /\u3000 Job results", "ROBOTOPS\u3000 /\u3000 작업 결과")}</span><h1>{title}</h1>
<p>{state["id"]}　·　{state["total"]}{ui(" steps completed", "단계 완료")}</p>
<p>{ui("Started", "작업 시작")}　{_timestamp(state.get("started") or state["created"])}</p></header>"""
    ]
    for j, step in enumerate(spec["steps"]):
        name = f"step-{j:02}"
        heading, note, links = _details(folder / name, step)
        nav = "".join(
            f'<a href="{name}/{file}">{label} ↗</a>'
            for file, label in links.items()
            if (folder / name / file).is_file()
        )
        html.append(f"""<article><span>{j:02}</span><div><h2>{escape(heading)}</h2>
<p>{escape(note)}</p><nav>{nav}<a href="evidence/{name}.json">{ui("Files and hashes", "파일 목록과 해시")}</a></nav></div></article>""")
    tasks = {step["task"] for step in spec["steps"]}
    options = []
    if "audit" in tasks:
        options.append("--sources")
    if "infer" in tasks and state.get("plan_sha256"):
        options.append("--inputs")
    local = ""
    if options:
        local = f"""<p>{ui("Run the command below on the machine with registered inputs. Audits verify file information and rules. Inference verifies selected images and timestamps.", "원본이 등록된 컴퓨터에서 현재 입력과 대조할 때는 아래 명령을 사용합니다. 검사 단계는 파일 정보와 검사 코드, 추론 단계는 선택한 영상과 시각을 확인합니다.")}</p>
<code>robotctl verify --folder . <span>{" ".join(options)}</span></code>"""
    if state.get("plan_sha256") and any(
        row.get("model_sha256") for row in read(folder / "plan.json")
    ):
        local += f"""<p>{ui("Compare settings and weights against the same local revision. No model is run or downloaded.", "추론 당시의 설정과 가중치를 로컬에 저장된 같은 리비전의 파일과 대조합니다. 다운로드하거나 모델을 실행하지 않습니다.")}</p>
<code>robotctl verify --folder . --models</code>"""
    html.append(f"""<footer><strong>{ui("Verify this copy", "복사본 검증")}</strong>
<p>{ui("Run this command from the copied folder to verify outputs without source data or models.", "파일을 옮긴 뒤 이 폴더에서 아래 명령을 실행하면 저장된 결과를 확인할 수 있습니다. 원본 데이터나 모델은 필요하지 않습니다.")}</p>
<code>robotctl verify --folder .</code>
{local}
<nav><a href="job.json">{ui("Job recipe", "작업 설정")}</a><a href="state.json">{ui("Job status", "실행 상태")}</a></nav>
</footer></main></body></html>""")
    (folder / "index.html").write_text("".join(html), encoding="utf-8")
