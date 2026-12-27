"""Browser integration test with an isolated on-disk dataset and no model downloads."""

import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from robotops.util import write


def test_real_browser(tmp_path):
    sync = pytest.importorskip("playwright.sync_api")
    root = Path(__file__).resolve().parents[1]
    write(tmp_path / "state/preferences.json", {"language": "ko"})
    env = {
        **os.environ,
        "PYTHONPATH": str(root),
        "ROBOTOPS_HOME": str(tmp_path / "state"),
        "ROBOTOPS_REPORTS": str(tmp_path / "reports"),
        "ROBOTOPS_WORKSPACE": str(tmp_path / "empty"),
        "ROBOTOPS_BENCH": str(tmp_path / "empty"),
    }
    for id in ("a", "b"):
        pos = np.arange(30).reshape(10, 3) * 0.001
        pos[4, 2] = np.nan
        np.savez(
            tmp_path / f"{id}.npz",
            t=np.arange(10) / 30,
            **({"right": np.ones((10, 10, 10, 3), np.uint8)} if id == "b" else {}),
            rgb=np.zeros((10, 10, 10, 3), np.uint8),
            pos=pos,
            absent=np.full(10, np.nan),
        )
    write(
        tmp_path / "state/sources.json",
        {k: str(tmp_path / f"{k}.npz") for k in ("a", "b")},
    )
    report = tmp_path / "reports/Validation"
    write(
        report / "summary.json",
        dict(completed=2, total=2, rows=20, deep=False, checks=dict(WARN=1)),
    )
    write(
        report / "episodes/one.json",
        dict(
            id="b",
            checks=[dict(key="point", status="WARN", count=1, frames=[6], note="test")],
        ),
    )
    write(
        tmp_path / "reports/Search/frames.json",
        dict(
            rows=[
                dict(id=k, title=k, family="Local", cam="rgb", frame=f)
                for k, f in [("a", 1), ("b", 7)]
            ]
        ),
    )
    np.save(tmp_path / "reports/Search/embeddings.npy", np.eye(2))
    with sync.sync_playwright() as p:
        if not Path(p.chromium.executable_path).is_file():
            pytest.skip("no local Chromium")
        browser = p.chromium.launch(headless=True, args=["--enable-unsafe-swiftshader"])
        proc = subprocess.Popen(
            [sys.executable, "-u", "-m", "robotops.cli", "view", "--no-open"],
            cwd=tmp_path,
            env=env,
            text=True,
            stdout=subprocess.PIPE,
        )
        try:
            base = proc.stdout.readline().strip()
            assert base.startswith("http://127.0.0.1:")
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda x: errors.append(str(x)))
            page.set_default_timeout(8000)
            page.goto(base)
            sync.expect(page.locator("#title")).to_have_text("a.npz")
            sync.expect(page.locator("#photos[data-frame]")).to_have_count(1)
            page.select_option("#channel", "absent")
            assert "Infinity" not in page.locator("#readout").inner_text()
            page.select_option("#channel", "pos")
            page.select_option("#dim", "2")
            page.evaluate("setFrame(4)")
            sync.expect(page.locator("#value")).to_have_text("—")
            assert page.evaluate("dots.length===1 && !dots[0][0].visible")
            assert page.evaluate(
                "scene.children.filter(m=>m.isLineSegments && !m.isGridHelper && m.type!=='GridHelper').some(m=>m.geometry.attributes.position.count===14)"
            )
            page.evaluate("setFrame(5)")
            assert page.evaluate("dots[0][0].visible")
            check_graph_cache(page)
            check_docking(page, sync)
            held = []
            page.route("**/episode?id=b*", lambda route: held.append(route), times=1)
            page.click("#review")
            page.get_by_role("button", name="#6", exact=True).click()
            for _ in range(60):
                if held:
                    break
                page.wait_for_timeout(20)
            assert held
            assert page.locator("#photos img").count() == 0
            assert page.locator("#photos").get_attribute("data-frame") is None
            assert not page.locator("#idx").input_value()
            held.pop().continue_()
            sync.expect(page.locator("#idx")).to_have_value("6")
            sync.expect(page.locator("#title")).to_have_text("b.npz")
            page.wait_for_url("**/#b?frame=6&cam=*", timeout=4000)
            page.reload()
            sync.expect(page.locator("#idx")).to_have_value("6")
            page.click("#near")
            card = page.locator(".similar button")
            sync.expect(card.locator("img")).to_have_js_property("complete", True)
            assert "&rev=" in card.locator("img").get_attribute("src")
            os.utime(tmp_path / "a.npz", None)
            card.click()
            sync.expect(page.locator("#error")).to_contain_text("변경")
            sync.expect(page.locator("#photos img")).to_have_count(0)
            page.locator('button[title="b"]').click()
            sync.expect(page.locator("#title")).to_have_text("b.npz")
            page.click("#near")
            page.locator(".similar button").click()
            sync.expect(page.locator("#idx")).to_have_value("1")
            sync.expect(page.locator("#title")).to_have_text("a.npz")
            page.click("#next")
            sync.expect(page.locator("#idx")).to_have_value("2")
            page.set_viewport_size({"width": 390, "height": 850})
            check_region(page, tmp_path, sync, base)

            check_history(page, tmp_path, sync)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.keyboard.press("Escape")
            # A malformed or removed link must leave the picker usable.
            page.goto(base + "#deleted?frame=5")
            page.reload()
            sync.expect(page.locator("#error")).to_contain_text("등록되지")
            page.locator('button[title="b"]').click()
            sync.expect(page.locator("#photos[data-frame]")).to_have_count(1)
            assert page.locator("#photos img").count() == 2
            # Hold the second camera while the first succeeds, then scrub again.
            pending = []
            page.route("**/frame?*cam=right&i=4", lambda route: pending.append(route))
            page.evaluate("setFrame(4)")
            for _ in range(80):
                if pending:
                    break
                page.wait_for_timeout(25)
            assert pending
            assert all(
                not s.endswith("  4")
                for s in page.locator("#photos span").all_text_contents()
            )
            page.evaluate("setFrame(5)")
            # A stalled earlier camera must not block the latest row.
            sync.expect(page.locator("#photos")).to_have_attribute(
                "data-frame", "5", timeout=1800
            )
            pending.pop().continue_()
            sync.expect(page.locator("#photos")).to_have_attribute("data-frame", "5")
            assert all(
                s.endswith("  5")
                for s in page.locator("#photos span").all_text_contents()
            )
            page.route("**/frame?*cam=right&i=7", lambda route: route.abort(), times=1)
            page.evaluate("setFrame(7)")
            sync.expect(page.locator("#cameraStatus")).to_have_text("1개 읽기 실패")
            assert page.locator("#photos img[src]").count() == 1
            page.click("#retryFrame")
            sync.expect(page.locator("#cameraStatus")).to_have_text("")
            sync.expect(page.locator("#retryFrame")).to_be_hidden()
            assert page.locator("#photos img[src]").count() == 2
            assert page.locator("#idx").input_value() == "7"
            page.select_option("#camera", "rgb")
            sync.expect(page.locator("#photos")).to_have_attribute("data-frame", "7")
            assert page.locator("#photos img").count() == 1
            page.click("#play")
            sync.expect(page.locator("#photos")).to_have_attribute("data-frame", "9")
            # A refresh must switch the plot and the image to the same new input.
            np.savez(
                tmp_path / "b.npz",
                t=np.arange(10) / 10,
                rgb=np.full((10, 10, 10, 3), 200, np.uint8),
                **{f"cam{k}": np.full((10, 8, 8, 3), k, np.uint8) for k in range(5)},
                updated=np.arange(10),
                frame_index=np.arange(10, dtype=np.uint64) + 2**63,
                tiny=np.full(10, 39e-9),
            )
            page.evaluate("stop(); setFrame(8)")
            sync.expect(page.locator("#cameraStatus")).to_have_text("1개 읽기 실패")
            page.reload()
            sync.expect(page.locator("#photos")).to_have_attribute("data-frame", "8")
            page.select_option("#channel", "updated")
            assert page.evaluate("e.signals.updated[i][0]") == 8
            page.select_option("#channel", "frame_index")
            assert page.inner_text("#value") == str(2**63 + 8)
            assert str(2**63 + 9) in page.inner_text("#readout")
            assert page.evaluate("plots[8]-plots[7]") == 1
            page.click("[data-panel=signal] .compare")
            page.fill(".trace-picker input[type=search]", "tiny")
            page.locator(".trace-list input").check()
            page.click(".trace-picker .apply")
            legend = page.locator(".ws-pane .trace-legend")
            sync.expect(legend).to_contain_text("축별 범위")
            sync.expect(legend).to_contain_text(str(2**63 + 8))
            assert page.evaluate("plots[8]-plots[7]") == 1
            page.reload()
            sync.expect(page.locator("#photos")).to_have_attribute("data-frame", "8")
            sync.expect(legend).to_contain_text(str(2**63 + 8))
            page.click("[data-panel=signal] .compare")
            page.locator(".trace-picker .trace-actions input").check()
            sync.expect(page.locator(".trace-list input")).to_have_count(2)
            page.locator(".trace-list label").filter(has_text="tiny").click()
            sync.expect(page.locator(".trace-list input")).to_have_count(1)
            page.click(".trace-picker .apply")
            sync.expect(legend).to_be_hidden()
            page.select_option("#channel", "tiny")
            assert float(page.inner_text("#value")) == 39e-9
            assert (
                page.locator("#photos img").evaluate("""img => {
                const ctx=document.createElement('canvas').getContext('2d');
                ctx.drawImage(img,0,0);
                return ctx.getImageData(0,0,1,1).data[0];
            }""")
                == 200
            )
            page.select_option("#camera", "*")
            sync.expect(page.locator("#photos img[src]")).to_have_count(6)
            for width in (320, 1440):
                page.set_viewport_size({"width": width, "height": 850})
                assert page.locator("#photos img").evaluate_all("""imgs=>{
                    const panel=document.getElementById('photos').getBoundingClientRect();
                    return imgs.every(im=>{
                        const r=im.getBoundingClientRect();
                        return r.width>80&&r.height>80&&r.top>=panel.top-1&&r.bottom<=panel.bottom+1
                    })
                }""")
            page.select_option("#camera", "cam4")
            sync.expect(page.locator("#photos img[src]")).to_have_count(1)
            assert page.locator("#photos img").get_attribute("alt") == "cam4 · 8"
            assert not errors
        finally:
            proc.terminate()
            proc.wait(timeout=6)
            browser.close()


def check_region(page, tmp_path, sync, base):
    from robotops.planning import config

    url = base + "region?id=a&cam=rgb&i=2"
    assert page.request.get(url).status == 403
    assert (
        page.request.get(
            url + "&box=0,0,10,10", headers={"X-RobotOps-Preview": "1"}
        ).status
        == 422
    )
    page.route("**/region?*", lambda r: r.abort(), times=1)
    page.click("#region")
    sync.expect(page.locator("#roiStatus")).to_contain_text("원본 읽기 실패")
    page.click("#roiRetry")
    sync.expect(page.locator("#roiStatus")).to_contain_text("10 × 10 px")
    page.evaluate(
        "document.getElementById('roiClose').click();document.getElementById('region').click()"
    )
    sync.expect(page.locator("#roiStatus")).to_contain_text("10 × 10 px")
    canvas = page.locator("#roiCanvas")
    rect = canvas.bounding_box()

    def pixel(x, y):
        return [
            rect["x"] + rect["width"] * (x + 0.5) / 10,
            rect["y"] + rect["height"] * (y + 0.5) / 10,
        ]

    page.mouse.move(*pixel(8, 8))
    page.mouse.down()
    page.mouse.move(*pixel(1, 1), steps=5)
    page.mouse.up()
    assert canvas.bounding_box() == rect
    page.mouse.click(*pixel(5, 5))
    page.keyboard.press("ArrowRight")
    page.click("#roiRun")
    sync.expect(page.locator("#roiStatus")).to_contain_text("민트색")
    with page.expect_download() as download:
        page.click("#roiSave")
    f = tmp_path / "segment.json"
    download.value.save_as(f)
    step = config(json.loads(f.read_text()))["steps"][0]
    assert step == dict(
        id="a",
        camera="rgb",
        task="infer",
        frames=[2],
        models=["segment"],
        box=[1, 1, 8, 8],
        foreground_disks=[[5, 5, 1]],
        device="cpu",
    )
    page.click("#roiClear")
    page.click("#roiRun")
    sync.expect(page.locator("#roiStatus")).to_contain_text("빈 마스크")
    page.click("#roiReset")
    assert page.locator("#roiSave").is_disabled()
    page.mouse.move(*pixel(1, 1))
    page.mouse.down()
    page.mouse.move(*pixel(8, 8))
    page.mouse.up()
    os.utime(tmp_path / "a.npz", None)
    page.click("#roiRun")
    sync.expect(page.locator("#roiStatus")).to_contain_text("변경")
    assert page.locator("#roiSave").is_disabled()
    assert page.locator("#roiRun").is_disabled()
    assert not (tmp_path / "state/jobs").exists()
    assert not (tmp_path / "state/inference").exists()
    page.keyboard.press("Escape")
    sync.expect(page.locator("#idx")).to_have_value("2")


def check_graph_cache(page):
    # Count line segments instead of relying on a machine-specific timing limit.
    result = page.evaluate("""() => {
        const context=CanvasRenderingContext2D.prototype,original=context.lineTo;
        const chart=document.getElementById("plot"),dim=document.getElementById("dim");
        const snapshot=()=>chart.toDataURL();
        const before=snapshot(), savedWidth=chart.style.width;
        let lines=0;
        context.lineTo=function(...args){lines++;return original.apply(this,args)};
        try{
            setFrame(2);
            const moved=snapshot()!==before;
            setFrame(5);
            const restored=snapshot()===before;
            const reused=lines===0;
            lines=0;
            dim.value='0';dim.dispatchEvent(new Event('change'));
            const changed=lines>0&&snapshot()!==before;
            lines=0;
            chart.style.width='173px';graph();
            const resized=lines>0&&chart.width===346;
            chart.style.width=savedWidth;
            dim.value='2';dim.dispatchEvent(new Event('change'));
            return {moved,restored,reused,changed,resized,redrawn:snapshot()===before}
        } finally {
            context.lineTo=original;
        }
    }""")
    assert all(result.values()), result


def check_history(page, tmp_path, sync):
    for i in range(34):
        key = f"{i:016x}"
        write(
            tmp_path / "state/jobs" / key / "state.json",
            dict(
                id=key,
                title="한글" + "a" * 150 if i == 33 else f"실험 {i}",
                created=f"2026-12-27T05:{i:02}:00+09:00",
                status="running" if i == 0 else "completed",
                step=0 if i == 0 else 1,
                total=1,
            ),
        )
    page.click("#jobs")
    box = page.locator("#drawerBody")
    sync.expect(box).to_contain_text("0000000000000000")
    assert box.evaluate("e=>e.scrollWidth<=e.clientWidth+1")
    page.select_option("#jobState", "completed")
    sync.expect(box).to_contain_text("1–30 / 33")
    page.get_by_role("button", name="다음 작업").click()
    sync.expect(box).to_contain_text("31–33 / 33")
    page.click("#again")
    sync.expect(box).to_contain_text("31–33 / 33")
    query = page.locator("#jobQuery")
    query.fill("실험 0")
    query.press("Enter")
    sync.expect(box).to_contain_text("검색 결과가 없습니다.")
    page.click("#jobReset")
    sync.expect(box).to_contain_text("1–30 / 34")


def check_docking(page, sync):
    def pane(key):
        return page.locator(f'[data-panel="{key}"]')

    assert page.title() == "RobotOps · Viewer"
    assert page.evaluate(
        "document.querySelector('#board').scrollHeight <= document.querySelector('#board').clientHeight+1"
    )
    pane("checks").get_by_title("패널 닫기").click()
    sync.expect(pane("checks")).to_have_count(0)
    page.click("#addPanel")
    page.select_option("#newPanel", "checks")
    page.select_option("#anchor", "image")
    page.select_option("#dir", "left")
    page.click("#confirm")
    assert pane("checks").bounding_box()["x"] < pane("image").bounding_box()["x"]
    pane("image").locator(".ws-handle").drag_to(pane("signal"))
    assert pane("image").bounding_box()["y"] > pane("signal").bounding_box()["y"]
    pane("image").get_by_title("패널 확대").click()
    sync.expect(page.locator(".ws-pane")).to_have_count(1)
    pane("image").get_by_title("배치로 돌아가기").click()
    page.reload()
    page.wait_for_selector('#photos[data-frame="5"]')
    assert pane("image").bounding_box()["y"] > pane("signal").bounding_box()["y"]
    page.click("#resetLayout")
    assert pane("image").bounding_box()["y"] < pane("signal").bounding_box()["y"]
