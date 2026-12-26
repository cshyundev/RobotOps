"""Static, offline visual evidence for inference jobs."""

import base64
import io
from html import escape
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from .data import load
from .util import read


def png(im):
    f = io.BytesIO()
    im.thumbnail((370, 275))
    im.save(f, format="PNG")
    return (
        '<img alt="추론 결과" src="data:image/png;base64,'
        + base64.b64encode(f.getvalue()).decode()
        + '">'
    )


def depth_image(z, low, high):
    v = np.clip((z - low) / max(high - low, 1e-9), 0, 1)
    stops = np.array(
        [[21, 26, 68], [54, 85, 148], [25, 162, 155], [178, 218, 100], [255, 222, 135]]
    )
    rgb = np.stack(
        [np.interp(v, np.linspace(0, 1, len(stops)), c) for c in stops.T], -1
    )
    return Image.fromarray(rgb.astype("uint8"))


def render(folder, out):
    folder = Path(folder)
    meta = read(folder / "predictions.json")
    m = meta[0]
    ep = load(m["episode"])
    idx = m["frames"]
    results = {
        row["task"]: np.load(folder / (row["task"] + ".npy"), mmap_mode="r")
        for row in meta
    }
    html = [
        """<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>RobotOps · Inference</title>
 <style>body{margin:44px auto;padding:0 20px;max-width:1160px;font:15px/1.6 -apple-system,sans-serif;color:#eef3f7;background:#0f151a}b{color:#7de8be;letter-spacing:1px}section{overflow:auto}table{border-collapse:collapse;width:100%;text-align:left}td,th{padding:10px;border-bottom:1px solid #343e49}img{width:100%;min-width:135px;max-width:230px;border-radius:10px}p{color:#b4c4d0}code{color:#90eed8}</style>
 <b>ROBOTOPS　 /　 INFERENCE</b>""",
        f"<h1>{escape(ep.src.title)} · {escape(m['camera'])}</h1>",
        "<p>같은 시점의 원본과 추론 결과를 비교합니다. 상대 깊이는 전체 표본의 2~98 백분위로 색을 맞췄습니다. 미터 단위의 거리로 해석할 수 없습니다. 추적점은 첫 프레임에서 찾은 모서리이며 분할은 지정한 사각형을 기준으로 수행합니다.</p>",
    ]
    cols = {
        "image": "원본",
        "depth": "상대 깊이",
        "track": "추적점",
        "segment": "GrabCut 마스크",
    }
    cols = {k: v for k, v in cols.items() if k in results or k == "image"}
    html.append(
        "<section><table><tr><th>Frame</th>"
        + "".join("<th>" + v + "</th>" for v in cols.values())
        + "</tr>"
    )
    if "depth" in results:
        lo, hi = np.percentile(results["depth"], [2, 98])
    for j, i in enumerate(idx[:16]):
        im = ep.frame(i, m["camera"])
        html.append(f"<tr><td>{i}</td><td>{png(im.copy())}</td>")
        if "depth" in results:
            html.append(
                "<td>"
                + png(depth_image(results["depth"][j], lo, hi).resize(im.size))
                + "</td>"
            )
        if "track" in results:
            vis = im.copy()
            draw = ImageDraw.Draw(vis)
            for x, y, ok in results["track"][j]:
                if ok:
                    draw.ellipse(
                        (x - 2, y - 2, x + 2, y + 2), fill="#6effa7", outline="#123b38"
                    )
            html.append("<td>" + png(vis) + "</td>")
        if "segment" in results:
            html.append(
                "<td>"
                + png(Image.fromarray((results["segment"][j] * 255).astype("uint8")))
                + "</td>"
            )
        html.append("</tr>")
    html.append(
        "</table></section><h2>실행 기록</h2><section><table><tr><th>Task</th><th>Device</th><th>Shape</th><th>Revision</th><th>Cache hit</th></tr>"
    )
    for row in meta:
        html.append(
            "<tr>"
            + "".join(
                "<td>" + escape(str(row[k])) + "</td>"
                for k in ["task", "device", "shape", "revision", "cache_hit"]
            )
            + "</tr>"
        )
    html.append(
        "</table></section><p>첫 16개 프레임까지 표시합니다. 전체 수치는 같은 작업의 NPY 파일에 저장됩니다.</p></html>"
    )
    Path(out).write_text("".join(html))
