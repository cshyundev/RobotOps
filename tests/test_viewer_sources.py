"""Source visibility, recovery and empty states in the standalone viewer."""

import hashlib
import os
import subprocess
import sys
from pathlib import Path

import httpx
import numpy as np
import pytest

from robotops.util import write


def test_empty_partial_and_recovered_catalog(tmp_path):
    sync = pytest.importorskip("playwright.sync_api")
    state = tmp_path / "state"
    write(state / "preferences.json", {"language": "ko"})
    env = dict(
        os.environ,
        PYTHONPATH=str(Path(__file__).resolve().parents[1]),
        ROBOTOPS_HOME=str(state),
        ROBOTOPS_WORKSPACE=str(tmp_path),
        ROBOTOPS_BENCH=str(tmp_path),
        ROBOTOPS_REPORTS=str(tmp_path / "reports"),
    )
    with sync.sync_playwright() as pw:
        if not Path(pw.chromium.executable_path).is_file():
            pytest.skip("no local Chromium")
        browser = pw.chromium.launch(
            headless=True, args=["--enable-unsafe-swiftshader"]
        )
        proc = subprocess.Popen(
            [sys.executable, "-u", "-m", "robotops.cli", "view", "--no-open"],
            env=env,
            cwd=tmp_path,
            stdout=subprocess.PIPE,
            text=True,
        )
        try:
            url = proc.stdout.readline().strip()
            page = browser.new_page(viewport=dict(width=320, height=800))
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(url)
            sync.expect(page.locator("#recovery")).to_be_visible(timeout=1500)
            sync.expect(page.locator("#recovery")).to_contain_text("robotctl add")
            sync.expect(page.locator("#near")).to_be_disabled()
            sync.expect(page.locator("#save")).to_be_disabled()
            good = tmp_path / "good.npz"
            lost = tmp_path / "lost.npz"
            np.savez(good, t=np.arange(3), x=np.arange(3))
            write(state / "sources.json", {"good": str(good), "offline": str(lost)})
            page.locator("#reloadCatalog").click()
            sync.expect(page.locator("#title")).to_have_text("good.npz")
            sync.expect(page.locator("#recovery")).to_be_hidden()
            page.locator("#sourceInfo summary").click()
            sync.expect(page.locator("#sourceInfo")).to_contain_text("offline")
            sync.expect(page.locator("#sourceInfo")).to_contain_text("robotctl sources")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            with httpx.Client(base_url=url, trust_env=False) as client:
                bare = client.get("catalog").json()
                detailed = client.get("catalog?details=1").json()
                assert bare == detailed["episodes"]
                assert detailed["sources"] == [
                    dict(name="offline", status="unavailable", episodes=0)
                ]
                assert str(tmp_path) not in str(detailed)
            page.fill("#filter", "unknown")
            page.click("#clearFilters")
            sync.expect(page.locator('#list [title="good"]')).to_have_count(1)
            np.savez(lost, t=np.arange(2))
            page.reload()
            sync.expect(page.locator('#list [title="offline"]')).to_have_count(1)
            sync.expect(page.locator("#sourceInfo")).to_be_hidden()
            group = tmp_path / "group"
            group.mkdir()
            np.savez(group / "new.npz", t=np.arange(2))
            np.savez(group / "ok.npz", t=np.arange(2))
            key = "set-f" + hashlib.sha256(b"new.npz").hexdigest()[:14]
            write(
                state / "sources.json",
                {
                    "set": {
                        "path": str(group),
                        "files": {"private-name.npz": "set-0", "ok.npz": "set-1"},
                    },
                    key: str(good),
                    "old": {"path": str(lost), "files": {}},
                },
            )
            page.reload()
            summary = page.locator("#sourceInfo")
            sync.expect(summary).to_be_visible()
            if not summary.evaluate("x=>x.open"):
                page.locator("#sourceInfo summary").click()
            sync.expect(summary).to_contain_text("ID 충돌 1건")
            sync.expect(summary).to_contain_text("등록 파일 누락 1건")
            sync.expect(summary).to_contain_text("일반 폴더 → 단일 데이터")
            with httpx.Client(base_url=url, trust_env=False) as client:
                notes = client.get("catalog?details=1").json()["sources"]
            assert notes[0]["conflicts"] == 1 and notes[0]["missing"] == 1
            assert notes[1]["expected_kind"] == "folder" and notes[1]["kind"] == "file"
            assert "private-name.npz" not in str(notes) and str(tmp_path) not in str(
                notes
            )
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            (state / "sources.json").write_text("{")
            page.reload()
            sync.expect(page.locator("#recovery")).to_be_visible()
            sync.expect(page.locator("#title")).to_contain_text("목록")
            sync.expect(page.locator("#recovery code")).to_have_text("robotctl sources")
            sync.expect(page.locator("#near")).to_be_disabled()
            assert not errors, errors
        finally:
            proc.terminate()
            proc.wait(timeout=10)
            browser.close()
