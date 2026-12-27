"""Walk every warning in a saved report, including later pages and a refreshed record."""

import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from robotops import report
from robotops.util import write


def test_issue_filter_and_paging(tmp_path):
    sync = pytest.importorskip("playwright.sync_api")
    path = tmp_path / "unit.npz"
    np.savez(
        path,
        t=np.arange(60) / 30,
        x=np.arange(60),
        rgb=np.zeros((60, 8, 8, 3), np.uint8),
    )
    write(tmp_path / "state/sources.json", {"demo": str(path)})
    folder = tmp_path / "reports/Validation"

    def save(first):
        frames = list(range(first, first + 50, 2))
        item = dict(
            id="demo",
            family="Local",
            n=60,
            clock="recorded",
            checks=[
                dict(
                    key="hand & arm",
                    note="신뢰도",
                    status="WARN",
                    frames=frames,
                    count=len(frames),
                ),
                dict(
                    key="reader.warning",
                    note="whole episode",
                    status="FAIL",
                    frames=[],
                    count=0,
                ),
            ],
        )
        item["result_sha256"] = report._digest(item)
        write(folder / "episodes/one.json", item)
        report.summary([item], folder, 1, False)

    save(1)
    write(tmp_path / "state/preferences.json", {"language": "ko"})
    env = {
        **os.environ,
        "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
        "ROBOTOPS_HOME": str(tmp_path / "state"),
        "ROBOTOPS_REPORTS": str(tmp_path / "reports"),
        "ROBOTOPS_BENCH": str(tmp_path / "empty"),
        "ROBOTOPS_WORKSPACE": str(tmp_path / "empty"),
    }
    with sync.sync_playwright() as p:
        if not Path(p.chromium.executable_path).is_file():
            pytest.skip("no local Chromium")
        browser = p.chromium.launch(headless=True, args=["--enable-unsafe-swiftshader"])
        proc = subprocess.Popen(
            [sys.executable, "-u", "-m", "robotops.cli", "view", "--no-open"],
            env=env,
            cwd=tmp_path,
            text=True,
            stdout=subprocess.PIPE,
        )
        try:
            page = browser.new_page(viewport=dict(width=390, height=850))
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.set_default_timeout(4000)
            base = proc.stdout.readline().strip()
            page.goto(base)
            page.click("#review")
            sync.expect(page.locator("#drawer .result:visible")).to_have_count(2)
            page.select_option("#issueStatus", "FAIL")
            sync.expect(page.locator("#drawer .result:visible")).to_have_count(1)
            page.fill("#issueQuery", "hand")
            sync.expect(page.locator("#drawer .result:visible")).to_have_count(0)
            page.select_option("#issueStatus", "WARN")
            row = page.locator("#drawer .result:visible")
            sync.expect(row).to_have_count(1)
            sync.expect(row.locator(".frameLinks button")).to_have_count(12)
            row.get_by_role("button", name="다음", exact=True).click()
            sync.expect(row.locator(".frameLinks button").first).to_have_text("#25")
            row.get_by_role("button", name="마지막", exact=True).click()
            sync.expect(row.locator(".frameLinks button")).to_have_text(["#49"])
            row.get_by_role("button", name="이전", exact=True).click()
            sync.expect(row.locator(".frameLinks button").last).to_have_text("#47")
            row.get_by_role("button", name="처음", exact=True).click()
            sync.expect(row.locator(".frameLinks button").first).to_have_text("#1")
            compare = page.get_by_role("button", name="원본 대조", exact=True)
            compare.click()
            sync.expect(page.locator(".auditSources")).to_contain_text("1편 대조 불가")
            sync.expect(page.locator("#issueQuery")).to_have_value("hand")
            save(2)
            with page.expect_response("**/audit-sources?*") as updated:
                compare.click()
            assert updated.value.status == 409
            sync.expect(page.locator(".auditSources")).to_contain_text("새로고침")
            sync.expect(page.locator(".auditDifferences")).to_be_empty()
            with page.expect_response("**/issue-frames?*") as response:
                row.get_by_role("button", name="다음", exact=True).click()
            assert response.value.status == 409
            sync.expect(row.locator(".chips")).to_contain_text("새로고침")
            sync.expect(row.locator(".frameLinks button")).to_have_count(0)
            page.click("#again")
            row = page.locator("#drawer .result").filter(has_text="hand & arm")
            row.get_by_role("button", name="마지막", exact=True).click()
            row.get_by_role("button", name="#50", exact=True).click()
            sync.expect(page.locator("#photos")).to_have_attribute("data-frame", "50")
            page.click("#review")
            sync.expect(
                row.get_by_role("button", name="#2", exact=True)
            ).to_be_visible()
            save(1)
            row.get_by_role("button", name="#2", exact=True).click()
            sync.expect(page.locator("#error")).to_contain_text("기록이 변경")
            sync.expect(page.locator("#photos img")).to_have_count(0)

            page.click("#review")
            row.get_by_role("button", name="마지막", exact=True).click()
            np.savez(
                path,
                t=np.arange(5) / 30,
                x=np.arange(5),
                rgb=np.zeros((5, 8, 8, 3), np.uint8),
            )
            row.get_by_role("button", name="#49", exact=True).click()
            sync.expect(page.locator("#error")).to_contain_text("행 범위")
            sync.expect(page.locator("#photos img")).to_have_count(0)
            page.click("#review")
            row.get_by_role("button", name="#1", exact=True).click()
            sync.expect(page.locator("#photos")).to_have_attribute("data-frame", "1")
            sync.expect(page.locator("#error")).to_contain_text("다시 검사")
            for link in [
                "frame=-1",
                "frame=1.5",
                "frame=999",
                "frame=NaN",
                "frame=",
                "frame=1&cam=absent",
            ]:
                page.goto(base + "#demo?" + link)
                page.reload()
                sync.expect(page.locator("#error")).to_contain_text(
                    "행 범위" if "cam=" not in link else "카메라"
                )
                sync.expect(page.locator("#photos img")).to_have_count(0)
            assert not errors
        finally:
            proc.terminate()
            proc.wait(6)
            browser.close()
