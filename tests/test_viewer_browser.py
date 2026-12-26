"""Browser integration test with an isolated on-disk dataset and no model downloads."""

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
    env = {
        **os.environ,
        "PYTHONPATH": str(root),
        "ROBOTOPS_HOME": str(tmp_path / "state"),
        "ROBOTOPS_REPORTS": str(tmp_path / "reports"),
        "ROBOTOPS_WORKSPACE": str(tmp_path / "empty"),
        "ROBOTOPS_BENCH": str(tmp_path / "empty"),
    }
    for id in ("a", "b"):
        np.savez(
            tmp_path / f"{id}.npz",
            t=np.arange(10) / 30,
            rgb=np.zeros((10, 10, 10, 3), np.uint8),
            pos=np.arange(30).reshape(10, 3) * 0.001,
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
            page.click("#review")
            page.get_by_role("button", name="#6", exact=True).click()
            sync.expect(page.locator("#idx")).to_have_value("6")
            sync.expect(page.locator("#title")).to_have_text("b.npz")
            page.wait_for_url("**/#b?frame=6&cam=rgb", timeout=4000)
            page.reload()
            sync.expect(page.locator("#idx")).to_have_value("6")
            page.click("#near")
            page.locator(".similar button").click()
            sync.expect(page.locator("#idx")).to_have_value("1")
            sync.expect(page.locator("#title")).to_have_text("a.npz")
            page.click("#next")
            sync.expect(page.locator("#idx")).to_have_value("2")
            page.set_viewport_size({"width": 390, "height": 850})
            page.click("#jobs")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.keyboard.press("Escape")
            assert not errors
        finally:
            proc.terminate()
            proc.wait(timeout=6)
            browser.close()
