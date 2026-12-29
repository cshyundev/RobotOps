import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlsplit

import pytest

from robotops import assistant, util
from robotops.assistant import execute


@pytest.fixture
def prefs(tmp_path, monkeypatch):
    monkeypatch.setattr(util, "STATE", tmp_path / "state")
    monkeypatch.setenv("ROBOTOPS_HOME", str(util.STATE))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("ROBOTOPS_WORKSPACE", str(tmp_path / "empty"))

    def models(slug="model-a", level="high"):
        util.write(
            tmp_path / "models_cache.json",
            dict(
                models=[
                    dict(
                        slug=slug,
                        visibility="list",
                        model_messages="PRIVATE",
                        supported_reasoning_levels=[dict(effort=level)],
                    ),
                    dict(slug="secret", visibility="hide"),
                ]
            ),
        )

    models()
    for time, key in [(1, "previous"), (2, "new")]:
        util.write(
            tmp_path / f"cache/model-catalog/{time}.json",
            dict(
                fetchedAt=time,
                catalog=dict(
                    surface="cc",
                    config=dict(
                        models=[
                            dict(
                                id=key,
                                name=key,
                                thinking=dict(
                                    effort_options=[dict(id="max"), dict(id="high")]
                                ),
                                runtime=dict(effort_levels=["high"]),
                            )
                        ]
                    ),
                ),
            ),
        )
    return models


def test_reconcile(prefs, tmp_path):
    assert execute("list", dict(provider="claude"))["models"] == [
        dict(id="new", name="new", efforts=["high"])
    ]
    saved = dict(provider="codex", model="model-a", effort="high")
    assert execute("select", saved)["status"] == "ready"
    assert "PRIVATE" not in json.dumps(execute("list", {}))
    prefs(level="low")
    assert execute("list", {})["status"] == "missing-effort"
    prefs("model-b")
    assert execute("list", {})["status"] == "missing-model"
    with pytest.raises(ValueError):
        execute("select", saved)
    (tmp_path / "models_cache.json").unlink()
    state = execute("list", {})
    assert state["selection"] == saved and state["status"] == "unavailable"
    with pytest.raises(ValueError):
        execute("list", dict(provider="ollama", url="http://example.com"))
    execute("reset", {})
    assert execute("list", {})["selection"] is None


def test_ollama(prefs, monkeypatch):
    class Handler(BaseHTTPRequestHandler):
        def send(self, obj):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(obj).encode())

        def do_GET(self):
            assert self.path == "/api/tags"
            self.send(
                dict(
                    models=[
                        dict(name=k)
                        for k in ("named:v1", "boolean", "plain", "remote:cloud")
                    ]
                )
            )

        def do_POST(self):
            assert self.path == "/api/show"
            key = json.loads(self.rfile.read(int(self.headers["Content-Length"])))[
                "model"
            ]
            self.send(
                dict(
                    thinking=dict(
                        values={
                            "boolean": [True, False],
                            "plain": [False],
                            "named:v1": ["quick", "deep"],
                        }[key]
                    )
                )
            )

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        monkeypatch.setattr(assistant, "OLLAMA_PORT", server.server_port)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            assert len(execute("list", dict(provider="ollama"))["models"]) == 3
            for key, level in [
                ("boolean", "off"),
                ("named:v1", "deep"),
                ("plain", None),
            ]:
                assert (
                    execute("select", dict(provider="ollama", model=key, effort=level))[
                        "status"
                    ]
                    == "ready"
                )
            with pytest.raises(ValueError):
                execute("select", dict(provider="ollama", model="plain", effort="high"))
        finally:
            server.shutdown()
            worker.join()
    assert execute("list", {})["status"] == "unavailable"


def test_agent_picker(prefs):
    pw = pytest.importorskip("playwright.sync_api")
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "robotops.cli",
            "view",
            "--workspace",
            "--no-open",
            "--port",
            "0",
        ],
        stdout=subprocess.PIPE,
        text=True,
        env=os.environ.copy(),
    )
    try:
        url = proc.stdout.readline().strip()
        with pw.sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(5000)
            page.goto(url + "#datasets")
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            assert (
                page.request.post(
                    url.replace("/workspace", "/assistant/list"), data={}
                ).status
                == 403
            )
            assert (
                page.request.post(
                    url.replace("/workspace", "/assistant/list"),
                    headers={
                        "Origin": "http://" + urlsplit(url).netloc,
                        "X-RobotOps-Workspace": "1",
                        "X-RobotOps-Machine": "gpu",
                    },
                    data={},
                ).status
                == 403
            )
            page.click(".ws-top .agent-button")
            page.select_option("#agentModel", "model-a")
            page.select_option("#agentEffort", "high")
            page.click("#agentSave")
            page.wait_for_selector("dialog.agent-dialog", state="detached")
            assert execute("list", {})["status"] == "ready"
            prefs(level="low")
            page.click(".ws-top .agent-button")
            page.wait_for_selector(".agent-status.attention")
            assert page.is_disabled("#agentSave")
            page.select_option("#agentEffort", "low")
            prefs("new-model")
            page.click("#agentRefresh")
            page.wait_for_selector(".agent-status.attention")
            assert page.is_disabled("#agentSave")
            page.select_option("#agentModel", "new-model")
            page.click('[data-provider="claude"]')
            page.select_option("#agentModel", "new")
            page.select_option("#agentEffort", "high")
            page.click("#agentSave")
            page.wait_for_selector("dialog.agent-dialog", state="detached")
            assert execute("list", {})["selection"]["provider"] == "claude"
            assert not errors
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=8)
