"""Exercise the live local server, original viewer and shared CLI state."""

import json
import os
import subprocess
import sys
from urllib.parse import urlsplit

import numpy as np
import pytest


def test_workspace_browser(tmp_path, monkeypatch):
    from robotops import artifacts, jobs, util
    from robotops.workspace import execute

    playwright = pytest.importorskip("playwright.sync_api")
    monkeypatch.setattr(util, "STATE", tmp_path / "state")
    monkeypatch.setenv("ROBOTOPS_HOME", str(util.STATE))
    for key in ("WORKSPACE", "BENCH", "REPORTS"):
        monkeypatch.setenv("ROBOTOPS_" + key, str(tmp_path / "empty"))
    util.write(util.STATE / "preferences.json", {"language": "ko"})
    src = tmp_path / "test.npz"
    np.savez(
        src,
        t=np.arange(5),
        reward=np.arange(5.0),
        grip=np.arange(10.0).reshape(5, 2),
        left=np.zeros((5, 360, 640, 3), dtype=np.uint8),
        right=np.full((5, 360, 640, 3), 100, dtype=np.uint8),
    )
    monkeypatch.setattr(jobs, "ROOT", util.STATE / "jobs")
    key = jobs.submit(
        dict(
            steps=[
                dict(
                    task="command",
                    argv=[sys.executable, "-c", "open('score','w').write('0.985')"],
                )
            ]
        ),
        launch=False,
    )
    assert jobs.run_one(key)["status"] == "completed"
    item = execute("register", dict(dataset="trial", title="Test", path=str(src)))
    sel = dict(release="trial@r1", episode=next(iter(item["episodes"])))
    proc = subprocess.Popen(
        [sys.executable, "-m", "robotops.cli", "view", "--workspace", "--no-open"],
        stdout=subprocess.PIPE,
        env=os.environ.copy(),
        text=True,
    )
    try:
        url = proc.stdout.readline().strip()
        assert url.endswith("/workspace")
        with playwright.sync_playwright() as pw:
            browser = pw.chromium.launch(args=["--enable-unsafe-swiftshader"])
            page = browser.new_page(viewport=dict(width=1440, height=900))
            page.set_default_timeout(6500)
            problems = []
            page.on("pageerror", lambda e: problems.append(str(e)))
            assert page.request.post(url + "/list", data={}).status == 403
            headers = {
                "Origin": "http://" + urlsplit(url).netloc,
                "X-RobotOps-Workspace": "1",
            }
            for action in ("register", "report", "resolve"):
                assert (
                    page.request.post(
                        url + "/" + action,
                        headers=headers,
                        data=dict(dataset="x", title="test", path=str(src)),
                    ).status
                    == 422
                )
            local = url.removesuffix("workspace") + "preferences"
            for patch, auth, status in [
                ({"language": "en"}, {}, 403),
                ({"grid": False}, dict(headers, Origin="null"), 403),
                ({"grid": False}, {**headers, "X-RobotOps-Machine": "remote"}, 403),
                ({"text": "changed"}, headers, 422),
                ({"line": "bad"}, headers, 422),
            ]:
                assert (
                    page.request.post(local, headers=auth, data=patch).status == status
                )
            page.goto(url)
            path = page.locator(".ws-path")
            current = path.locator('[aria-current="page"]')
            sidebar = page.locator(".ws-side")
            playwright.expect(
                sidebar.locator('a.chosen[href="#datasets"]')
            ).to_be_visible()
            playwright.expect(sidebar.locator('a[href^="#data/"]')).to_have_count(0)
            playwright.expect(sidebar).not_to_contain_text("공용 데이터셋")
            assert sidebar.locator("a").count() == 3
            assert not sidebar.locator('a[href*="#machines"]').count()
            assert page.locator("#taskLink").is_hidden()
            page.click('.ws-side a[href="#settings"]')
            page.click('.ws-top a[href="#appearance"]')
            page.wait_for_selector("#appearance #pref-language")
            playwright.expect(current).to_have_text("화면 설정")
            playwright.expect(path.locator('a[href="#settings"]')).to_be_visible()
            page.keyboard.press("Escape")
            assert page.locator("#appearance #pref-language").is_visible()
            page.click('.ws-top a[href="#storage"]')
            page.wait_for_selector("#lifeSettings")
            assert page.locator("#displayPanel").is_hidden()
            page.click('.ws-side a[href="#datasets"]')
            page.wait_for_selector("#directoryRows a")
            assert page.locator(".ws-top .display-toggle").count() == 0
            # Leave while a slow episode is still in flight. Its completion
            # must not replace the destination or reload the document.
            page.evaluate("window.navigationProbe = 1")
            held = []
            page.route("**/episode?*", lambda route: held.append(route), times=1)
            with page.expect_request("**/episode?*"):
                page.click('.ws-item[href="#data/trial@r1"]')
            page.click('.ws-side a.chosen[href="#datasets"]')
            page.wait_for_selector(".ws-item")
            held[0].continue_()
            assert page.evaluate("window.navigationProbe") == 1
            page.click('.ws-item[href="#data/trial@r1"]')
            page.wait_for_selector('#board [data-panel="image"]')
            assert not page.locator(
                '#board [data-panel="notes"], #board [data-panel="scene"]'
            ).count()
            assert page.locator("#episodePick").is_hidden()
            assert not page.locator("#publish").count()
            page.click("#annotate")
            page.fill("#words", "temporary")
            page.click("#confirm")
            page.click("#edit0")
            page.click("#deleteNote")
            page.wait_for_selector("#discardEmpty")
            assert not page.locator('#board [data-panel="notes"]').count()
            page.click("#discardEmpty")
            page.click("#confirm")
            page.wait_for_selector("#discardEmpty", state="detached")
            assert execute("inspect", sel)["draft"]["notes"] is None
            # Playback previews and precise seeks use separate cache entries.
            page.wait_for_selector('#photos[data-frame="0"]')
            with page.expect_request("**/frames?*preview=1*") as batch:
                page.click("#play")
            assert batch.value.url.count("&cam=") == 2
            page.wait_for_selector('#photos[data-frame="1"]')
            assert page.evaluate("photos.every(p => p.im.naturalWidth === 576)")
            with page.expect_request("**/frames?*preview=0*"):
                page.click("#play")
            playwright.expect(page.locator("#photos img").first).to_have_js_property(
                "naturalWidth", 640
            )
            assert page.evaluate(
                "photos.every(p => p.frame === i && p.im.naturalWidth === 640)"
            )
            page.evaluate("setFrame(0)")
            page.wait_for_selector('#photos[data-frame="0"]')
            page.locator("#signalPanel .plot-range").click()
            bounds = page.locator("dialog[open] input[type=number]")
            bounds.first.fill("1")
            bounds.last.fill("3")
            page.locator("dialog[open] form button").first.click()
            page.check("#loop")
            page.select_option("#speed", "2")
            page.click('.ws-side a.chosen[href="#datasets"]')
            page.wait_for_selector(".ws-item")
            page.click('.ws-item[href="#data/trial@r1"]')
            playwright.expect(page.locator("#signalPanel .plot-range")).to_have_text(
                "1–3"
            )
            assert page.is_checked("#loop")
            assert page.locator("#speed").input_value() == "2"
            page.click("#clone")
            page.fill("#viewName", "QA")
            page.click("#confirm")

            def saved(n):
                playwright.expect(page.locator("#past")).to_have_text("이력 v" + str(n))

            saved(1)
            page.click('[data-panel="signal"] [title="패널 닫기"]')
            saved(2)
            page.click("#addPanel")
            assert page.locator("#dir option").count() == 4
            choices = page.locator("#newPanel option").evaluate_all(
                "opts=>opts.map(o=>o.value)"
            )
            assert set(choices).isdisjoint({"notes", "streams", "scene"})
            page.select_option("#newPanel", "signal")
            page.select_option("#anchor", "image")
            page.select_option("#dir", "y")
            page.click("#confirm")
            saved(3)
            page.drag_and_drop(
                '[data-panel="image"] .ws-handle', '[data-panel="signal"]'
            )
            saved(4)
            box = page.locator(".ws-grip").first.bounding_box()
            x, y = box["x"] + 2, box["y"] + 2
            page.mouse.move(x, y)
            page.mouse.down()
            page.mouse.move(x + 45, y + 45, steps=4)
            page.mouse.up()
            saved(5)
            page.click("#past")
            page.click("#restore1")
            saved(6)
            page.reload()
            saved(6)
            page.click("[data-panel=signal] .compare")
            page.fill(".trace-picker input[type=search]", "grip")
            playwright.expect(page.locator(".trace-list input")).to_have_count(2)
            page.locator(".trace-list input").nth(1).check()
            page.select_option(".trace-picker select", "independent")
            page.click(".trace-picker .apply")
            saved(7)
            legend = page.locator("[data-panel=signal] .trace-legend")
            playwright.expect(legend).to_contain_text("축별 범위")
            legend.locator("button").first.click()
            saved(8)
            page.click("#addPanel")
            page.select_option("#newPanel", "signal2")
            page.select_option("#anchor", "signal")
            page.click("#confirm")
            saved(9)
            # Navigation waits for both the current write and a coalesced edit.
            writes = []
            page.route(
                "**/workspace/layout", lambda route: writes.append(route), times=1
            )
            with page.expect_request("**/workspace/layout"):
                page.select_option("[data-panel=signal2] .channel", "grip")
            page.select_option("[data-panel=signal2] .dim", "1")
            page.click('.ws-side a.chosen[href="#datasets"]')
            writes[0].continue_()
            page.click('.ws-item[href="#data/trial@r1"]')
            saved(11)
            page.reload()
            saved(11)
            playwright.expect(legend.locator("button").first).to_have_attribute(
                "aria-pressed", "false"
            )
            playwright.expect(legend).to_contain_text("grip [1]")
            playwright.expect(page.locator("[data-panel=signal2] .dim")).to_have_value(
                "1"
            )
            assert execute("inspect", sel)["layouts"]["QA"][-1]["charts"]["signal"][
                "series"
            ][0]["hidden"]
            page.click("#past")
            page.click("#restore6")
            saved(12)
            playwright.expect(page.locator("[data-panel=signal2]")).to_have_count(0)
            playwright.expect(legend).to_be_hidden()
            for kind in ["caption", "subtask"]:
                page.click("#annotate" if kind == "caption" else "#addNote")
                page.select_option("#nt", kind)
                page.fill("#begin", "1")
                page.fill("#last", "3")
                page.fill("#words", kind + " <test> Camera 설정")
                page.click("#confirm")
                page.wait_for_selector(".ws-entry." + kind)
            saved(13)
            page.wait_for_selector(".ws-caption:text('caption <test>')")
            original = execute("inspect", sel)
            page.click(".ws-top .display-toggle")
            for lang in ("en", "ko"):
                page.select_option("#pref-language", lang)
                page.wait_for_selector(f'html[lang="{lang}"] #jump1')
                page.wait_for_selector("#displayPanel")
                assert "Camera 설정" in page.locator("#jump1").inner_text()
                assert page.locator("#pref-language").input_value() == lang
                assert page.locator("#past").inner_text() == (
                    "History v13" if lang == "en" else "이력 v13"
                )
                after = execute("inspect", sel)
                assert after["draft"] == original["draft"]
                assert after["layouts"] == original["layouts"]
            page.keyboard.press("Escape")
            assert page.locator("#publish, #derive, #compose").count() == 0
            execute(
                "derive",
                dict(
                    dataset="train",
                    title="Training",
                    parents=["trial@r1"],
                    drafts={sel["episode"]: original["draft"]["revision"]},
                ),
            )
            page.goto(url + "#data/train@r1")
            page.wait_for_url("**#data/train@r1")
            page.wait_for_selector("#jump1")
            assert execute("search", dict(release="train@r1"))["total"] == 2
            assert execute("inspect", sel)["draft"]["notes"] is None
            page.click('.ws-top a[href^="#lineage/"]')
            page.get_by_text("✓ 원본 일치").wait_for()
            path.locator('a[href^="#data/train@r1/"]').click()
            playwright.expect(current).to_have_text("Training")
            path.locator('a[href="#datasets"]').click()
            page.wait_for_selector("#directoryRows")
            page.go_back()
            playwright.expect(current).to_have_text("Training")
            page.click('a[href="#projects"]')
            page.click("#create")
            page.fill("#pid", "review")
            page.fill("#name", "Review")
            page.click("#confirm")
            page.wait_for_url("**#project/review")
            assert not page.locator("#link, #addRun").count()
            page.click('.ws-tabs a[href="#project/review/inputs"]')
            page.click("#link")
            page.select_option("#pick", "train@r1")
            page.click("#confirm")
            page.wait_for_selector(".ws-item")
            page.click('.ws-tabs a[href="#project/review/runs"]')
            page.click("#addRun")
            page.fill("#study", "signals")
            page.fill("#runJob", key)
            page.fill("#run", "first")
            page.fill("#summary", "Reviewed")
            page.click("#confirm")
            page.locator("summary").filter(has_text="signals").wait_for()
            staged = artifacts.execute(
                "begin",
                dict(project="review", run="first", name="Score", type="metrics"),
            )
            from pathlib import Path

            (Path(staged["path"]) / "scores.csv").write_text("trial,score\n1,0.985")
            artifacts.execute("commit", dict(artifact=staged["artifact"]))
            assert (
                page.request.post(
                    url + "/artifact/import", headers=headers, data={}
                ).status
                == 422
            )
            page.reload()
            page.click(".run-evidence summary")
            playwright.expect(current).to_have_text("first")
            page.click(".run-evidence details summary")
            page.click("#receipt-first")
            page.get_by_text("등록 시점의 영수증과 일치", exact=False).wait_for()
            page.click("#dismiss")
            assert not page.locator('[id^="runView-"]').count()
            page.click(".run-evidence .flow a.artifact")
            playwright.expect(page.locator("#assetPreview")).to_contain_text("0.985")
            playwright.expect(current).to_contain_text("Score")
            path.locator('a[href="#project/review/artifacts"]').click()
            page.wait_for_selector(".asset-row")
            page.go_back()
            page.wait_for_selector("#assetPreview table")
            assert page.locator("#checkAsset").is_hidden()
            page.locator("details:has(#checkAsset) summary").click()
            page.click("#checkAsset")
            playwright.expect(page.locator("#assetStatus")).to_contain_text(
                "전체 파일 일치"
            )
            page.click('.ws-side a[href="#projects"]')
            page.click('.ws-content a[href="#artifacts"]')
            page.fill("#artifactQuery", "unknown")
            playwright.expect(page.locator("#assetCount")).to_have_text("결과 0개")
            page.fill("#artifactQuery", "Score")
            page.click("#results .asset-row")
            page.click('.ws-box a[href="#project/review/runs/first"]')
            page.wait_for_selector(".run-evidence[open] .flow a.artifact")
            page.click('.ws-top a[href="#project/review/home"]')
            page.wait_for_selector(".run-evidence")
            execute("project", dict(project="compare", title="Compare"))
            page.click(".ws-content > .asset-row")
            page.wait_for_selector("#checkAsset", state="attached")
            assert not page.locator("#shareAsset").count()
            assert page.locator("#fileSha").is_hidden()
            assert page.locator("#filePick").is_hidden()
            assert staged["artifact"] not in page.locator(".flow").inner_text()
            artifacts.execute(
                "share", dict(artifact=staged["artifact"], project="compare")
            )
            page.goto(url + "#project/compare/artifacts/" + staged["artifact"])
            page.wait_for_selector("#checkAsset", state="attached")
            page.click('.ws-box a[href="#project/review/runs/first"]')
            page.wait_for_selector("#run-first")
            page.click('.ws-top a[href="#project/review/home"]')
            page.wait_for_selector(".run-evidence")
            report = tmp_path / "qa.html"
            report.write_text("""<b>QA result</b><script>
                try{parent.document.body.innerText='unexpected'}catch(e){document.body.append(' isolated')}
                </script>""")
            execute(
                "report",
                dict(
                    project="review",
                    report="qa",
                    title="Results",
                    runs=["first"],
                    method="QA",
                    path=str(report),
                ),
            )
            page.reload()
            page.locator(".report-card").wait_for()
            assert (
                page.locator(".ws-content > a").first.get_attribute("href")
                == "#project/review/reports/qa"
            )
            assert page.locator(".run-summary").inner_text() == "Reviewed"
            assert not page.locator("iframe").count()
            page.get_by_text("Results", exact=True).click()
            playwright.expect(
                page.frame_locator('iframe[title="Report"]').locator("body")
            ).to_contain_text("isolated")
            assert not page.locator(
                '#reportViewer, .report-view a[href^="#data/"], .ws-body .deck'
            ).count()
            playwright.expect(current).to_have_text("Results")
            playwright.expect(path.locator("a")).to_have_count(3)
            path.locator('a[href="#project/review/reports"]').click()
            page.wait_for_selector(".report-card")
            page.go_back()
            page.click('.flow a[href="#project/review/runs/first"]')
            page.click('.run-evidence[open] .flow a[href="#lineage/train@r1"]')
            page.click('.flow a[href="#project/review/runs/first"]')
            page.click('.run-evidence[open] .flow a[href="#project/review/reports/qa"]')
            page.wait_for_selector('iframe[title="Report"]')
            page.go_back()
            page.wait_for_selector("#run-first[open] .flow a.artifact")
            assert not problems, problems
            # Review an independent sibling, retaining the pinned project input.
            original = util.sha(src)
            execute(
                "derive",
                dict(
                    dataset="scratch", title="Scratch", parents=["trial@r1"], ttl="1d"
                ),
            )
            page.goto(url + "#releases")
            page.locator("#lifeAlerts.life-unread").click()
            page.locator("#confirm").click()
            page.wait_for_selector("dialog[open]", state="hidden")
            assert execute("notifications", {})["unread"] == 0
            page.locator(".life-entry", has_text="Scratch").locator("button").click()
            page.click("#lifePack")
            page.wait_for_selector("dialog[open]", state="hidden")
            page.locator(".life-entry", has_text="Scratch").locator("button").click()
            item = execute("release-info", dict(release="scratch@r1"))
            assert item["bytes"] > 0 and "storage" in item
            page.click("#lifeExpire")
            page.click('a[href="#cleanup"]')
            page.click("#manage0")
            page.click("#lifeDelete")
            page.fill("#lifeConfirm", "train@r1")
            assert page.locator("#confirm").is_disabled()
            page.fill("#lifeConfirm", "scratch@r1")
            page.click("#confirm")
            page.wait_for_url(url + "#history")
            page.wait_for_selector(".life-entry")
            assert not page.locator("#manage0,#compose,#lifeSettings").count()
            assert not os.path.exists(item["path"]) and util.sha(src) == original
            assert execute("verify", dict(release="train@r1"))["status"] == "match"
            page.goto(url + "#project/review")
            assert not problems, problems
            src.write_bytes(b"changed")
            page.click('.ws-item[href="#data/train@r1"]')
            page.get_by_text("리니지에서 원본 확인").wait_for()
            out = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "robotops.cli",
                    "workspace",
                    "verify",
                    "--json",
                    json.dumps(dict(release="train@r1")),
                ],
                text=True,
                capture_output=True,
            )
            assert (
                out.returncode == 3 and json.loads(out.stdout)["status"] == "mismatch"
            )
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=8)
