"""Static, offline visual evidence for inference jobs."""

import base64
import io
import os
import tempfile
from contextlib import closing
from html import escape
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from .arrays import finite, samples
from .data import load
from .inputs import clock_digest, image_digest
from .playback import Playback
from .report_ui import localized
from .report_ui import text as ui
from .util import read, sha


def png(im):
    f = io.BytesIO()
    im.thumbnail((370, 275))
    im.save(f, format="PNG")
    return (
        f'<img alt="{ui("Inference output", "추론 결과")}" src="data:image/png;base64,'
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


def predictions(folder):
    meta = read(folder / "predictions.json")
    if not isinstance(meta, list) or not meta or not isinstance(meta[0], dict):
        raise ValueError("Invalid inference manifest")
    m = meta[0]
    idx = m.get("frames")
    if (
        not isinstance(idx, list)
        or not idx
        or any(type(i) is not int or i < 0 for i in idx)
    ):
        raise ValueError("Invalid input frame list")
    if m.get("images_sha256") is not None and len(m["images_sha256"]) != len(idx):
        raise ValueError("Incomplete input checksums")
    results = {}
    ranks = dict(depth=3, flow=4, track=3, segment=3, embedding=2, siglip=2)
    for row in meta:
        if not isinstance(row, dict) or any(
            row.get(k) != m.get(k)
            for k in (
                "episode",
                "camera",
                "frames",
                "images_sha256",
                "clock",
                "times_sha256",
            )
        ):
            raise ValueError("Mismatched inference inputs")
        task = row.get("task")
        if task not in ranks or task in results:
            raise ValueError("Unexpected inference task")
        file = folder / (task + ".npy")
        if file.is_symlink() or not file.is_file() or sha(file) != row.get("sha256"):
            raise ValueError(f"Missing or changed prediction: {task}")
        x = np.load(file, mmap_mode="r", allow_pickle=False)
        if (
            list(x.shape) != row.get("shape")
            or x.ndim != ranks[task]
            or not x.size
            or len(x) != len(idx) - (task == "flow")
            or (task == "flow" and x.shape[-1] != 2)
            or (task == "track" and x.shape[-1] != 3)
            or x.dtype.kind not in "biuf"
            or not finite(x)
        ):
            raise ValueError(f"Invalid prediction shape or values: {task}")
        if task == "track":
            flags = x[:, :, 2]
            if not np.all((flags == 0) | (flags == 1)) or np.any(
                flags[1:] > flags[:-1]
            ):
                raise ValueError("Invalid track visibility flags")
            if (
                "valid_points" in row
                and row["valid_points"] != flags.astype(bool).sum(axis=1).tolist()
            ):
                raise ValueError("Inconsistent track count")
        if task == "segment":
            if x.dtype.kind != "b" and any(
                not np.all((part == 0) | (part == 1)) for part in samples(x)
            ):
                raise ValueError("Expected binary segmentation masks")
            counts = [int(np.count_nonzero(part)) for part in samples(x)]
            if row.get("foreground_pixels", counts) != counts:
                raise ValueError("Inconsistent segmentation pixel count")
            row["foreground_pixels"] = counts
        results[task] = x
    return m, meta, results


def motion(image, flow):
    vis = image.copy()
    if flow.shape[:2] != (image.height, image.width):
        raise ValueError("Optical flow dimensions differ from input")
    draw = ImageDraw.Draw(vis)
    grid = max(6, min(image.size) // 12)
    weight = max(1, grid // 12)
    for y in range(grid // 2, image.height, grid):
        for x in range(grid // 2, image.width, grid):
            dx, dy = flow[y, x]
            if np.hypot(dx, dy) < 0.35:
                continue
            end = (x + float(dx), y + float(dy))
            draw.line([(x, y), end], fill="#112327", width=weight * 3)
            draw.line([(x, y), end], fill="#60ffe1", width=weight)
            draw.ellipse(
                (
                    end[0] - weight * 2,
                    end[1] - weight * 2,
                    end[0] + weight * 2,
                    end[1] + weight * 2,
                ),
                fill="#ffbc64",
            )
    return vis


def similarities(name, features, idx):
    vectors = np.asarray(features[:16], dtype=np.float64)
    norm = np.linalg.norm(vectors, axis=1)
    valid = norm > 0
    vectors = vectors / np.where(valid, norm, 1)[:, None]
    scores = np.clip(vectors @ vectors.T, -1, 1)
    html = [
        f'<div><h3>{name}</h3><section><table class="matrix"><tr><th>{ui(" rows", "행")}</th>'
    ]
    html.extend(f"<th>{i}</th>" for i in idx[:16])
    html.append("</tr>")
    for j, i in enumerate(idx[:16]):
        html.append(f"<tr><th>{i}</th>")
        for k, score in enumerate(scores[j]):
            if not (valid[k] and valid[j]):
                html.append("<td>—</td>")
                continue
            color = "52,174,150" if score >= 0 else "197,83,75"
            alpha = 0.08 + 0.58 * abs(float(score)) ** 4
            html.append(
                f'<td style="background:rgba({color},{alpha:.3f})">{score:.3f}</td>'
            )
        html.append("</tr>")
    html.append("</table></section></div>")
    return "".join(html)


@localized
def render(folder, out, images=None):
    with closing(Playback()) as cursor:
        return _render(folder, out, images, cursor)


def _render(folder, out, images, cursor):
    folder = Path(folder)
    m, meta, results = predictions(folder)
    ep = load(m["episode"])
    idx = m["frames"]
    if any(i >= len(ep) for i in idx) or m["camera"] not in ep.cameras:
        raise ValueError("Original input not available")
    if "times_sha256" in m and (
        m.get("clock") != ep.clock or m["times_sha256"] != clock_digest(ep, idx)
    ):
        raise ValueError("Original input time axis changed")
    html = [
        f"""<!doctype html><html lang="{ui("en", "ko")}"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>RobotOps · Inference</title>
 <style>body{{margin:44px auto;padding:0 20px;max-width:1160px;font:15px/1.6 -apple-system,sans-serif;color:#eef3f7;background:#0f151a}}b{{color:#7de8be;letter-spacing:1px}}section{{overflow:auto}}table{{border-collapse:collapse;width:100%;text-align:left}}td,th{{padding:10px;border-bottom:1px solid #343e49}}img{{width:100%;min-width:135px;max-width:230px;border-radius:10px}}p{{color:#b4c4d0}}code{{color:#90eed8}}.maps{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,460px),1fr));gap:22px}}.maps>div{{min-width:0}}.matrix{{font:13px ui-monospace,monospace;text-align:center;border-spacing:3px;border-collapse:separate}}.matrix td,.matrix th{{border:none;padding:10px 6px;border-radius:4px}}h2{{margin-top:32px}}small{{color:#96b3bd;white-space:nowrap;display:block}}td{{font-variant-numeric:tabular-nums}}th{{color:#beccd2;white-space:nowrap}}
 h1,p{{overflow-wrap:anywhere}}h1{{font-size:clamp(22px,4vw,30px);line-height:1.28}}
 @media(max-width:820px){{
 body{{margin:24px auto;padding:0 16px}}
 .shots,.shots tbody{{display:block;width:100%}}.shots tr:first-child{{display:none}}
 .shots tr{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(210px,100%),1fr));gap:12px 16px;border-top:1px solid #425057;padding:16px 0}}
 .shots td{{display:block;border:0;padding:0;min-width:0}}.shots td:first-child{{grid-column:1/-1;color:#7de8be;font:bold 14px monospace}}
 .shots td:first-child:before{{content:"FRAME　"}}.shots td[data-label]:before{{content:attr(data-label);display:block;font-size:13px;font-weight:600;color:#beccd2;margin-bottom:6px}}
 .shots img{{display:block;min-width:0;max-width:370px;height:auto}}.shots small{{white-space:normal;display:block;margin-top:4px}}
 }}</style>
 <b>ROBOTOPS　 /　 INFERENCE</b>""",
        f"<h1>{escape(ep.src.title)} · {escape(m['camera'])}</h1>",
        f"<p>{ui('Recordings', '시연')} {escape(ep.src.id)}　·　{len(idx)}{ui(' inputs ·', '개 입력\u3000·')}　{len(meta)}{ui(' analyses · Result hashes verified', '개 분석\u3000·\u3000결과 파일 해시 확인 완료')}</p>",
    ]
    if not m.get("images_sha256"):
        html.append(
            f"<p>{ui('This run has no input image hashes. Changes to the original images cannot be verified.', '이전 실행에 입력 이미지 해시가 없어 원본이 바뀌었는지 확인할 수 없습니다.')}</p>"
        )
    if "depth" in results:
        html.append(
            f"<p>{ui('Relative depth uses the 2nd–98th percentiles across displayed rows. Values do not measure distance in meters.', '상대 깊이는 표시한 행의 2~98 백분위로 색을 맞췄습니다. 미터 단위 거리로 해석할 수 없습니다.')}</p>"
        )
    if "flow" in results:
        html.append(
            f"<p>{ui('Flow shows pixel motion to the next input. Orange tips mark endpoints of mint vectors. Motions below 0.35 px are omitted.', '광류는 다음 입력 행까지의 픽셀 이동입니다. 민트색 선의 주황색 끝점이 도착 위치입니다. 0.35픽셀 미만은 생략했습니다.')}</p>"
        )
    if "track" in results:
        visible = np.ones(results["track"].shape[1], dtype=bool)
        html.append(
            f"<p>{ui('Only first-frame corners tracked continuously and still in view are shown. Lost points are never reused.', '첫 프레임의 모서리 중 현재까지 추적에 성공하고 화면 안에 남은 점을 표시합니다. 한 번 잃은 점은 다시 사용하지 않습니다.')}</p>"
        )
    if "segment" in results:
        segment = next(r for r in meta if r["task"] == "segment")
        disks = segment.get("foreground_disks")
        empty = [
            frame
            for frame, count in zip(idx, segment["foreground_pixels"], strict=True)
            if not count
        ]
        if empty:
            rows = ", ".join(map(str, empty[:12])) + (" …" if len(empty) > 12 else "")
            html.append(
                f'<p style="color:#ffc87c">{ui("Empty masks", "빈 마스크")} {len(empty)} / {len(idx)} · {rows}{ui(". Check the boxes and foreground points at those rows.", "행의 사각형과 전경점을 확인하세요.")}</p>'
            )
        method = (
            ui(
                "Orange disks pin manually selected foreground points per frame.",
                "프레임별로 수동 지정한 주황색 원 안쪽을 전경으로 고정했습니다.",
            )
            if disks
            else ui("Only the rectangle was used.", "사각형만 사용했습니다.")
        )
        html.append(
            f"<p>{ui('GrabCut segments within the selected rectangle.', 'GrabCut은 지정한 사각형 안에서 분할합니다.')} {method} {ui('Mint indicates the estimated mask.', '민트색은 추정 마스크입니다.')}</p>"
        )
    cols = {
        "image": ui("Original", "원본"),
        "depth": ui("Relative depth", "상대 깊이"),
        "track": ui("Tracked points", "추적점"),
        "segment": ui("GrabCut mask", "GrabCut 마스크"),
        "flow": ui("Flow to next input", "광류 · 다음 입력까지"),
    }
    cols = {k: v for k, v in cols.items() if k in results or k == "image"}
    html.append(
        '<section><table class="shots"><tr><th>Frame</th>'
        + "".join("<th>" + v + "</th>" for v in cols.values())
        + "</tr>"
    )
    if "depth" in results:
        lo, hi = np.percentile(results["depth"][:16], [2, 98])
    if images is not None and len(images) != len(idx):
        raise ValueError("Incomplete input images")
    for j, i in enumerate(idx):
        if j >= 16 and not m.get("images_sha256"):
            break
        im = cursor.frame(ep, i, m["camera"]) if images is None else images[j]
        if m.get("images_sha256") and image_digest(im) != m["images_sha256"][j]:
            raise ValueError(f"Input frame {i} has changed")
        if "segment" in results and results["segment"].shape[1:] != (
            im.height,
            im.width,
        ):
            raise ValueError("Segmentation dimensions differ from input")
        if j >= 16:
            continue
        html.append(
            f"<tr><td>{i}</td><td data-label='{ui('Original', '원본')}'>{png(im.copy())}</td>"
        )
        if "depth" in results:
            html.append(
                f"<td data-label='{ui('Relative depth', '상대 깊이')}'>"
                + png(depth_image(results["depth"][j], lo, hi).resize(im.size))
                + "</td>"
            )
        if "track" in results:
            vis = im.copy()
            draw = ImageDraw.Draw(vis)
            tracks = results["track"][j]
            xs, ys, flags = tracks.T
            visible &= (
                (flags > 0) & (xs >= 0) & (ys >= 0) & (xs < im.width) & (ys < im.height)
            )
            hidden = int(flags.sum() - visible.sum())
            for (x, y, _), ok in zip(tracks, visible, strict=True):
                if ok:
                    draw.ellipse(
                        (x - 2, y - 2, x + 2, y + 2), fill="#6effa7", outline="#123b38"
                    )
            note = f"{ui('Valid tracks', '유효 추적점')} {int(visible.sum())} / {len(visible)}"
            if hidden:
                note += f" {ui('· Outside frame', '· 경계 이탈')} {hidden}{ui(' excluded', '개 제외')}"
            html.append(
                f"<td data-label='{ui('Tracked points', '추적점')}'>{png(vis)}<small>{note}</small></td>"
            )
        if "segment" in results:
            mask = results["segment"][j].astype(bool)
            overlay = np.array(im)
            overlay[mask] = overlay[mask] * 0.35 + np.array([35, 255, 170]) * 0.65
            overlay = Image.fromarray(overlay)
            if disks:
                x, y, r = disks[j]
                ImageDraw.Draw(overlay).ellipse(
                    (x - r, y - r, x + r, y + r), outline="#ff9c28", width=1
                )
            count = int(mask.sum())
            note = (
                f"{count:,} px · {100 * mask.mean():.2f}%"
                if count
                else ui("Empty mask · Check input", "빈 마스크 · 입력 확인")
            )
            html.append(
                f"<td data-label='{ui('GrabCut mask', 'GrabCut 마스크')}'>{png(overlay)}<small>{note}</small></td>"
            )
        if "flow" in results:
            if j < len(idx) - 1:
                flow = results["flow"][j]
                median = float(np.median(np.linalg.norm(flow, axis=-1)))
                html.append(
                    f"<td data-label='{ui('Flow to next input', '광류 · 다음 입력까지')}'>{png(motion(im, flow))}<small>{i} → {idx[j + 1]}　{ui('Median', '중앙값')} {median:.2f}px</small></td>"
                )
            else:
                html.append(
                    f"<td data-label='{ui('Optical flow', '광류')}'>{ui('Last input', '마지막 입력')}</td>"
                )
        html.append("</tr>")
    html.append("</table></section>")
    if "embedding" in results or "siglip" in results:
        html.append(
            f'<h2>{ui("Frame cosine similarity", "프레임 간 코사인 유사도")}</h2><p>{ui("Values closer to 1 indicate more similar image features. Score distributions vary across models.", "각 모델에서 두 이미지의 특징을 비교한 값입니다. 1에 가까울수록 특징이 비슷합니다. 모델마다 점수 분포가 다릅니다.")}</p><div class="maps">'
        )
        for k, title in (("embedding", "DINOv2"), ("siglip", "SigLIP")):
            if k in results:
                html.append(similarities(title, results[k], idx))
        html.append("</div>")
    html.append(
        f"<h2>{ui('Execution details', '실행 기록')}</h2><section><table><tr><th>Task</th><th>Device</th><th>Shape</th><th>Revision</th><th>Cache hit</th><th>{ui('Requested / actual batch', '요청 / 실제 배치')}</th></tr>"
    )
    for row in meta:
        schedule = row.get("batch_sizes")
        batch_note = "—"
        if schedule:
            if (
                not isinstance(schedule, list)
                or not all(type(n) is int and n > 0 for n in schedule)
                or sum(schedule) != len(idx)
            ):
                raise ValueError("Invalid inference batches")
            batch_note = (
                str(row.get("batch_requested", "?"))
                + " / "
                + ", ".join(map(str, schedule))
            )
            if row.get("batch_split"):
                batch_note += (
                    f" {ui('· Split due to memory limits', '· 메모리 부족으로 분할')}"
                )
        html.append(
            "<tr>"
            + "".join(
                "<td>" + escape(str(row[k])) + "</td>"
                for k in ["task", "device", "shape", "revision", "cache_hit"]
            )
            + "<td>"
            + escape(batch_note)
            + "</td></tr>"
        )
    html.append(
        f"</table></section><p>{ui('Showing up to 16 frames. Full values are in the job NPY files.', '첫 16개 프레임까지 표시합니다. 전체 수치는 같은 작업의 NPY 파일에 저장됩니다.')}</p></html>"
    )
    out = Path(out)
    with tempfile.NamedTemporaryFile(
        dir=out.parent, delete=False, mode="w", encoding="utf-8"
    ) as f:
        f.write("".join(html))
    os.replace(f.name, out)
