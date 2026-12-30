import json
import os
import subprocess
import sys
from urllib.parse import urlsplit

import numpy as np
import pytest
from safetensors.numpy import save_file

from robotops import hub, local_settings
from robotops.util import read, write


def test_local_activation_contract(tmp_path, monkeypatch):
    import huggingface_hub

    monkeypatch.setattr(hub, "STATE", tmp_path)
    calls = []
    action = dict(
        task="depth", revision=hub.TESTED["depth"], mode="cache", confirm=True
    )
    folder = tmp_path / action["revision"]
    write(folder / "config.json", dict(model_type="depth_anything"))
    write(folder / "preprocessor_config.json", dict(image_processor_type="test"))
    save_file({"x": np.ones(2)}, folder / "model.safetensors")

    def fetch(repo, revision, local_files_only, **kwargs):
        calls.append((repo, revision, local_files_only))
        return folder

    monkeypatch.setattr(huggingface_hub, "snapshot_download", fetch)
    for bad in [
        {"task": "unknown"},
        {"revision": "main"},
        {"confirm": 1},
        {"confirm": False},
        {"mode": "url"},
        {"reviewed_license": "Apache-2.0"},
        {"path": "/tmp"},
        {"revision": "f" * 40},
    ]:
        with pytest.raises(ValueError):
            local_settings.execute("activate", action | bad)
    assert not calls and not (tmp_path / "models").exists()
    for mode in ("download", "cache"):
        local_settings.execute("activate", action | dict(mode=mode))
        assert calls[-1] == (hub.MODELS["depth"], action["revision"], mode == "cache")
    assert read(tmp_path / "models/depth.json") == dict(revision=action["revision"])
    for name in ["docs", "models", "connection", "hardware", "mcp", "verify", "run"]:
        with pytest.raises(ValueError):
            local_settings.execute(name, {"command": "worker"})
    with pytest.raises(ValueError):
        local_settings.execute("submit", {})


def test_settings_ui(tmp_path):
    sync = pytest.importorskip("playwright.sync_api")
    env = dict(
        os.environ,
        HF_HOME=str(tmp_path / "cache"),
        HF_HUB_CACHE=str(tmp_path / "cache/hub"),
        HF_HUB_OFFLINE="1",
        ROBOTOPS_PRIVATE_VALUE="no-export",
    )
    for key in ("HOME", "REPORTS", "WORKSPACE", "BENCH", "ARTIFACTS"):
        env["ROBOTOPS_" + key] = str(tmp_path / key)
    folder = (
        tmp_path
        / "cache/hub"
        / ("models--" + hub.MODELS["depth"].replace("/", "--"))
        / "snapshots"
        / hub.TESTED["depth"]
    )
    write(folder / "config.json", dict(model_type="depth_anything"))
    write(folder / "preprocessor_config.json", dict(image_processor_type="test"))
    save_file({"x": np.ones(2)}, folder / "model.safetensors")
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "robotops.cli",
            "view",
            "--workspace",
            "--port",
            "0",
            "--no-open",
        ],
        env=env,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        url = proc.stdout.readline().strip()
        with sync.sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(10000)
            headers = {
                "Origin": "http://" + urlsplit(url).netloc,
                "X-RobotOps-Workspace": "1",
            }
            for action in (
                "activate",
                "hardware",
                "verify",
                "docs",
                "models",
                "mcp",
                "connection",
            ):
                endpoint = url + "/local/" + action
                assert page.request.post(endpoint, data={}).status == 403
                assert (
                    page.request.post(
                        endpoint,
                        data={},
                        headers=headers | {"X-RobotOps-Machine": "desk"},
                    ).status
                    == 403
                )
            assert (
                page.request.post(url + "/local/run", data={}, headers=headers).status
                == 422
            )
            page.goto(url + "#datasets")
            page.wait_for_selector("#addFolder")
            assert not page.locator("#catalogAdd,#compose,#viewLibrary").count()
            assert not page.locator('#ownerActions a[href="./"]').count()
            page.click('.ws-side a[href="#settings"]')
            page.click('.ws-tabs a[href="#models"]')
            depth = page.locator('[data-model="depth"]')
            depth.locator("summary").click()
            depth.get_by_text("Download and use", exact=True).click()
            depth.get_by_text("Cancel", exact=True).click()
            pin = tmp_path / "HOME/models/depth.json"
            assert not pin.exists()
            depth.locator("input").fill("main")
            assert depth.get_by_text("Use cached model").is_disabled()
            depth.get_by_text("Tested revision", exact=True).click()
            depth.get_by_text("Use cached model").click()
            with page.expect_response("**/local/activate") as response:
                depth.get_by_text("Confirm activation").click()
            assert response.value.ok
            assert read(pin) == dict(revision=hub.TESTED["depth"])
            page.get_by_text("Verify weights").click()
            sync.expect(depth.locator("summary")).to_contain_text("SHA-256")
            page.click('.ws-tabs a[href="#docs"]')
            docs = page.locator("#commandDocs")
            docs.locator('[data-command="workspace_query"]').wait_for()
            assert not docs.locator("button, form, input[type=file]").count()
            docs.locator("input").fill("viewer_control")
            docs.locator('[data-command="viewer_control"] summary').click()
            sync.expect(
                docs.locator('[data-command="viewer_control"] pre')
            ).to_contain_text("expected_revision")
            docs.locator("input").fill("download")
            docs.locator('[data-command="download"] summary').click()
            sync.expect(docs.locator('[data-command="download"] pre')).to_contain_text(
                "--offline"
            )
            docs.get_by_text("MCP connection settings").click()
            config = docs.locator(":scope > details pre")
            sync.expect(config).to_contain_text("mcpServers")
            assert "no-export" not in config.inner_text()
            assert json.loads(config.inner_text())["mcpServers"]["robotops"]["env"][
                "ROBOTOPS_HOME"
            ] == str(tmp_path / "HOME")
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_register_from_desktop_folder(tmp_path, monkeypatch):
    import numpy as np

    from robotops import folder_picker, local_settings, util, workspace

    monkeypatch.setattr(util, "STATE", tmp_path / "state")
    monkeypatch.setenv("ROBOTOPS_HOME", str(util.STATE))
    folder = tmp_path / "실험 1"
    folder.mkdir()
    for i in range(2):
        np.savez(folder / f"{i}.npz", t=np.arange(8) / 2, grip=np.arange(8))
    original = {p.name: util.sha(p) for p in folder.iterdir()}
    monkeypatch.setattr(folder_picker, "_choose", lambda: None)
    assert local_settings.execute("folder", {}) is None
    with pytest.raises(ValueError):
        local_settings.execute("folder", dict(path=str(folder)))
    link = tmp_path / "linked"
    link.symlink_to(folder)
    monkeypatch.setattr(folder_picker, "_choose", lambda: link)
    with pytest.raises(ValueError):
        local_settings.execute("folder", {})
    monkeypatch.setattr(folder_picker, "_choose", lambda: folder)
    item = local_settings.execute("folder", {})
    assert item["title"] == folder.name and len(item["episodes"]) == 2
    assert (
        workspace.execute("verify", dict(release=item["release"]))["status"] == "match"
    )
    assert original == {p.name: util.sha(p) for p in folder.iterdir()}
