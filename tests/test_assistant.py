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
    monkeypatch.setenv("ROBOTOPS_BENCH", str(tmp_path / "empty"))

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
            page.wait_for_selector("#agentPrompt")
            assert not page.locator("#agentScope,#agentPlan,.proposal-options").count()
            assert not page.is_visible("#agentModel")
            assert page.locator(
                ".ws-top .agent-button, #lifeAlerts"
            ).all_inner_texts() == ["", ""]
            page.click(".chat-options summary")
            with page.expect_response("**/assistant/select"):
                page.select_option("#agentEffort", "high")
            page.keyboard.press("Escape")
            page.keyboard.press("Escape")
            assert execute("list", {})["status"] == "ready"
            page.click(".ws-top .agent-button")
            page.wait_for_selector(".chat-options summary:has-text('high')")
            assert not page.is_visible("#agentModel")
            page.keyboard.press("Escape")
            prefs(level="low")
            page.click(".ws-top .agent-button")
            page.wait_for_selector(".agent-status.attention")
            with page.expect_response("**/assistant/select"):
                page.select_option("#agentEffort", "low")
            prefs("new-model")
            page.click("#agentRefresh")
            page.wait_for_selector(".agent-status.attention")
            with page.expect_response("**/assistant/select"):
                page.select_option("#agentModel", "new-model")
            with page.expect_response("**/assistant/select"):
                page.select_option("#agentProvider", "claude")
            with page.expect_response("**/assistant/select"):
                page.select_option("#agentEffort", "high")
            assert execute("list", {})["selection"]["provider"] == "claude"
            assert not errors
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=8)


def test_proposal_cli_boundaries(prefs, tmp_path, monkeypatch):
    from robotops import agent_planner

    monkeypatch.setenv("OPENAI_API_KEY", "placeholder")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "placeholder")
    programs = []
    for vendor, model in (("codex", "model-a"), ("claude", "new")):
        fake = tmp_path / vendor
        fake.write_text(
            f"#!{sys.executable}\n"
            + """
import json, os,sys
args=sys.argv[1:]
assert "--effort" in args and "high" in args
assert not os.getenv("OPENAI_API_KEY") and not os.getenv("ANTHROPIC_API_KEY")
assert not os.listdir(".")
assert "PRIVATE" not in sys.stdin.read()
assert "--tools" in args or "read-only" in args
print(json.dumps({"dataset":"hands","title":"Hands","catalog_ids":["clip"]}))
"""
        )
        fake.chmod(0o700)
        programs.append(str(fake))
        monkeypatch.setattr(agent_planner, "_program", lambda name: programs[-1])
        body = dict(
            prompt="Register clip",
            scope="register",
            inputs=["clip"],
            selection=dict(provider=vendor, model=model, effort="high"),
        )
        assert execute("propose", body)["request"]["dataset"] == "hands"
        with pytest.raises(ValueError, match="approved"):
            execute("propose", body | dict(inputs=["other"]))
        with pytest.raises(ValueError, match="model"):
            execute(
                "propose", body | dict(selection=dict(provider=vendor, model="missing"))
            )
    monkeypatch.setattr(
        agent_planner, "_local", lambda *_: b'{"path":"/tmp","dataset":"x","title":"X"}'
    )
    with pytest.raises(ValueError, match="Invalid"):
        execute("propose", body)
    assert not (util.STATE / "workspace/catalog.sqlite").exists()


def test_ollama_proposal(prefs, monkeypatch):
    class Handler(BaseHTTPRequestHandler):
        def send(self, obj):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(obj).encode())

        def do_GET(self):
            self.send(dict(models=[dict(name="local")]))

        def do_POST(self):
            doc = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path == "/api/show":
                self.send({"thinking": {"values": [True, False]}})
                return
            assert self.path == "/api/chat" and not doc["think"] and not doc["stream"]
            assert "secrets" not in doc["messages"][0]["content"]
            assert doc["messages"][0]["images"][0].startswith("/9j/")
            self.send(dict(message=dict(content='{"seek":{"frame":3}}')))

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        monkeypatch.setattr(assistant, "OLLAMA_PORT", server.server_port)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            body = dict(
                selection=dict(provider="ollama", model="local", effort="off"),
                scope="viewer",
                viewer=dict(frames=5),
                prompt="Show row 3",
                attachments=[_picture()],
            )
            assert execute("propose", body)["request"] == dict(seek=dict(frame=3))
            with pytest.raises(ValueError, match="context"):
                execute("propose", body | dict(viewer=dict(secrets="secret")))
        finally:
            server.shutdown()
            worker.join()


def test_agent_review_and_run(prefs, tmp_path, monkeypatch):
    import numpy as np

    from robotops.workspace import execute as ws

    pw = pytest.importorskip("playwright.sync_api")
    folder = tmp_path / "Trial"
    folder.mkdir()
    src = folder / "clip.npz"
    np.savez(
        src,
        t=np.arange(12) / 4,
        grip=np.arange(12.0),
        reward=np.arange(12.0),
        rgb=np.random.default_rng(1).integers(0, 256, (12, 48, 64, 3), dtype=np.uint8),
    )
    util.write(util.STATE / "sources.json", dict(clip=str(src)))
    executable = tmp_path / "codex"
    executable.write_text(
        f"#!{sys.executable}\n"
        + """
import sys,json
assert sys.argv[1]=="app-server"
def read():return json.loads(input())
def send(**data):print(json.dumps(data),flush=True)
assert read()["method"]=="initialize"
send(id=1,result={})
assert read()["method"]=="initialized"
config=read()["params"]
assert config["ephemeral"] and config["isolatedDynamicTools"] and not config["environments"]
assert {t["name"] for t in config["dynamicTools"]}=={"search","register_folder","open_recording"}
send(id=2,result={"thread":{"id":"test"},"isolatedDynamicTools":True})
prompt=read()["params"]["input"][0]["text"]
send(id=3,result={"turn":{"id":"one"}})
def search(kind):
    send(method="item/tool/call",id="t"+kind,params=dict(threadId="test",turnId="one",tool="search",arguments=dict(kind=kind)))
    return json.loads(read()["result"]["contentItems"][0]["text"])
result={"dataset":"raw","title":"Raw","catalog_ids":["clip"]}
if "register folder" in prompt.split("User request: ")[-1]:
    name=json.loads(prompt.split("User request: ")[-1]).removeprefix("register folder ")
    send(method="item/tool/call",id="folder",params=dict(threadId="test",turnId="one",tool="register_folder",arguments=dict(name=name)))
    assert json.loads(read()["result"]["contentItems"][0]["text"])=={"handled_locally":True}
    result={"answer":"Ready"}
if "use clip" in prompt.split("User request: ")[-1]:
    assert "camera notes" in prompt
    assert search("recording")["items"][0]["id"]=="clip"
if "trim video" in prompt.split("User request: ")[-1]:
    assert search("dataset")["total"]==1
    assert search("release")["items"][0]["id"]=="raw@r1"
    result={"dataset":"short","title":"Short","parents":["raw@r1"],"window":{"start_s":0,"end_s":2}}
if "overlay" in prompt:
    result={"seek":{"frame":5},"patch":{"tree":"signal","charts":{"signal":{"series":[{"signal":"grip"},{"signal":"reward"}]}}}}
last=prompt.split("User request: ")[-1]
if "describe it" in last:result={"answer":"Look at the RGB stream.","diagram":"recording"}
if "motion here" in last:result={"clarify":"Which output?","choices":["Optical flow","Tracking"]}
if "Optical flow" in last and "motion here" in prompt:result={"compute":{"operator":"flow","camera":"rgb","start":1}}
if "current subset" in last:result={"derive":{"dataset":"shorter","title":"Subset"}}
send(method="item/completed",params=dict(turnId="one",item=dict(type="agentMessage",text=json.dumps(result))))
send(method="turn/completed",params=dict(turn=dict(id="one",status="completed")))
"""
    )
    executable.chmod(0o700)
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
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
    )
    try:
        url = proc.stdout.readline().strip()
        with pw.sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(7000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url + "#datasets")

            def propose(scope, prompt):
                page.click(".ws-top .agent-button")
                page.wait_for_selector(".chat-options summary:has-text('model-a')")
                assert not page.locator("#agentScope,.proposal-options").count()
                if scope == "register":
                    page.set_input_files(
                        "#chatFiles",
                        dict(
                            name="test.txt",
                            mimeType="text/plain",
                            buffer=b"camera notes",
                        ),
                    )
                    page.wait_for_selector(".chat-files button")
                page.fill("#agentPrompt", prompt)
                page.click("#agentGenerate")
                if scope == "derive":
                    page.click(".agent-choices button:first-child")
                page.wait_for_selector("#agentApprove")

            propose("folder", f"register folder {folder}")
            assert page.locator("#agentApprove").inner_text() == "Register dataset"
            assert str(folder) in page.locator(".plan-summary").inner_text()
            assert not ws("list", {})["dataset"]
            page.get_by_role("button", name="Edit request").click()
            page.wait_for_selector("#agentPrompt")
            page.keyboard.press("Escape")

            for count, action, prompt in [
                (1, "register", "use clip"),
                (2, "derive", "trim video"),
            ]:
                propose(action, prompt)
                assert len(ws("list", {})["release"]) == count - 1
                page.click("#agentApprove")
                page.wait_for_selector("#agentRequest a")
                for _ in range(150):
                    if len(ws("list", {})["release"]) == count:
                        break
                    page.wait_for_timeout(40)
                assert len(ws("list", {})["release"]) == count
                page.keyboard.press("Escape")
            pending = []
            page.route("**/live/poll", pending.append, times=1)
            with page.expect_request("**/live/poll"):
                page.goto(url + "#data/short@r1")
            page.wait_for_selector("#board .ws-pane")
            page.click(".ws-top .agent-button")
            assert page.is_disabled("#agentGenerate")
            pending.pop().continue_()
            page.wait_for_selector(".chat-options summary:has-text('model-a')")
            page.fill("#agentPrompt", "overlay both signals, show frame 5")
            page.click("#agentGenerate")
            page.wait_for_selector("#agentApprove")
            assert page.evaluate("i") == 0
            page.click("#agentApprove")
            page.wait_for_selector("#liveUndo")
            assert page.evaluate("i") == 5
            assert page.evaluate("Signals.settings().signal.series.length") == 2
            page.click("#liveUndo")
            assert page.evaluate("i") == 0
            assert page.is_visible("#agentPrompt")
            assert (
                page.locator(".ws-top .agent-button").get_attribute("aria-expanded")
                == "true"
            )
            assert not page.locator("dialog[open]").count()
            assert page.evaluate("""()=>{
              const view=document.querySelector(".ws").getBoundingClientRect(), panel=document.querySelector("#agentPanel").getBoundingClientRect();
              return view.right<=panel.left+1 && panel.right===innerWidth && panel.height===innerHeight;
            }""")
            page.set_viewport_size({"width": 820, "height": 760})
            assert page.evaluate("""()=>{
              const view=document.querySelector(".ws").getBoundingClientRect(), panel=document.querySelector("#agentPanel").getBoundingClientRect();
              return view.bottom<=panel.top+1 && panel.bottom===innerHeight;
            }""")
            page.set_viewport_size({"width": 1280, "height": 800})
            page.fill("#agentPrompt", "keep")
            page.keyboard.press("Space")
            page.keyboard.press("ArrowRight")
            assert page.evaluate("i===0 && !anim")
            page.click(".ws-top .agent-button")
            assert page.is_hidden("#agentPanel")
            page.click(".ws-top .agent-button")
            assert page.input_value("#agentPrompt") == "keep "
            page.click("[data-panel=signal] .panel-title")
            assert page.is_visible("#displayPanel") and page.is_hidden("#agentPanel")
            page.click(".ws-top .agent-button")
            assert (
                page.is_hidden("#displayPanel")
                and page.input_value("#agentPrompt") == "keep "
            )
            page.click("#next")
            assert page.evaluate("i") == 1
            page.fill("#agentPrompt", "describe it")
            page.click("#agentGenerate")
            page.wait_for_selector(".agent-graph")
            page.fill("#agentPrompt", "motion here")
            page.click("#agentGenerate")
            page.click(".agent-choices button:first-child")
            page.wait_for_selector("#agentGenerate:enabled", state="attached")
            page.wait_for_selector("#agentApprove")
            assert not [t for t in ws("tasks", {})["items"] if t["action"] == "compute"]
            page.click("#agentApprove")
            page.wait_for_selector(".agent-preview[src]", timeout=20000)
            page.click("#agentRequest .agent-actions button.agent-save")
            page.wait_for_selector('#derivedImage[data-frame="1"]')
            assert page.evaluate("""async()=>{
              const args={width:900,panel:'image'}, check=()=>{};
              const result=await Capture.take(args,check);
              const img=document.getElementById("derivedImage");
              img.dataset.frame='0';
              const absent=await Capture.take(args,check);
              img.dataset.frame='1';
              return result.jpeg!==absent.jpeg
            }""")
            page.click("#liveUndo")
            page.wait_for_selector("#derivedImage", state="detached")
            assert page.is_visible("#agentPrompt")
            page.fill("#agentPrompt", "current subset")
            page.click("#agentGenerate")
            page.click(".agent-choices button:first-child")
            page.wait_for_selector("#agentApprove")
            assert (
                "short@r1" in page.locator("#agentRequest .plan-summary").inner_text()
            )
            page.goto(url + "#datasets")
            page.wait_for_selector("#agentRequest", state="detached")
            assert page.is_hidden("#agentPanel")
            assert len(ws("list", {})["release"]) == 2
            assert not errors
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=6)


def test_typed_followups_and_scope(prefs):
    from robotops import agent_planner as planner

    turn = planner.Proposal(
        selection=dict(provider="codex", model="model-a"),
        scope="viewer",
        prompt="Left",
        history=[dict(role="assistant", text="Which camera?")],
        viewer=dict(
            operators=["depth"],
            cameras=["left"],
            components=dict(cloud=["mapB"]),
            frame=5,
            can_derive=True,
        ),
    )
    assert "Which camera?" in planner._prompt(turn)
    parse = planner._validate
    assert "mapB" in planner._prompt(turn)
    edit = parse(
        turn,
        b'{"patch":{"styles":[{"panel":"scene2","kind":"cloud","name":"mapB","size":8}]}}',
    )
    assert edit["request"]["patch"]["styles"][0]["size"] == 8
    with pytest.raises(ValueError):
        parse(
            turn,
            b'{"patch":{"styles":[{"panel":"scene2","kind":"cloud","name":"mapB","up":"y"}]}}',
        )
    proposal = parse(turn, b'{"compute":{"operator":"depth","camera":"left"}}')
    assert proposal["request"]["start"] == 5
    assert (
        parse(turn, b'{"derive":{"dataset":"d","title":"D","format":"zip"}}')["format"]
        == "zip"
    )
    for invalid in (
        b'{"compute":{"operator":"flow","camera":"left"}}',
        b'{"compute":{"operator":"depth","camera":"right"}}',
        b'{"derive":{"dataset":"d","title":"D","parents":["other@r1"]}}',
        b'{"answer":"done","compute":{}}',
        b'{"clarify":"yes?","confirm":"key"}',
        b'{"layer":"overlay"}',
    ):
        with pytest.raises(ValueError):
            parse(turn, invalid)


def _picture():
    import base64
    import io

    from PIL import Image

    output = io.BytesIO()
    Image.new("RGB", (12, 17)).save(output, "PNG")
    return dict(
        name="../../x.png",
        kind="image",
        data=base64.b64encode(output.getvalue()).decode(),
    )


def test_chat_boundaries(prefs, monkeypatch):
    from robotops import agent_planner

    body = dict(
        scope="auto",
        selection=dict(provider="codex", model="model-a"),
        prompt="explain",
        candidates=dict(recordings=[], releases=[]),
    )

    def propose(doc, **changes):
        monkeypatch.setattr(
            agent_planner, "_local", lambda *_: json.dumps(doc).encode()
        )
        return execute("propose", body | changes)

    answer = dict(answer="hello")
    assert propose(answer) == answer
    candidates = dict(
        recordings=[dict(id="clip", title="Recording")],
        releases=[dict(id="raw@r1", title="Raw", can_zip=False)],
    )
    for invalid in [
        dict(dataset="foo", title="Test", catalog_ids=["raw@r1"]),
        dict(release="raw@r1"),
        dict(release="missing@r1"),
        dict(dataset="foo", title="Test", parents=["missing@r1"]),
        dict(path="~/private"),
        {},
        [],
    ]:
        with pytest.raises(ValueError):
            propose(invalid, candidates=candidates)
    for attachment in [
        _picture() | dict(data="nonsense"),
        dict(kind="text", name="notes", data="x" * 24001),
        dict(path="/etc/hosts"),
    ]:
        with pytest.raises(ValueError):
            propose(answer, attachments=[attachment])
    draft = dict(derive=dict(dataset="child", title="Training", use_draft=True))
    context = dict(scope="viewer", viewer=dict(can_derive=True), candidates=None)
    with pytest.raises(ValueError):
        propose(draft, **context)
    context["viewer"]["has_draft"] = True
    assert propose(draft, **context)["request"]["use_draft"]


@pytest.mark.parametrize("vendor,model", [("codex", "model-a"), ("claude", "new")])
def test_chat_images(prefs, monkeypatch, tmp_path, vendor, model):
    from robotops import agent_planner

    program = tmp_path / vendor
    program.write_text(
        f"#!{sys.executable}\n"
        + """
import json,sys,pathlib
args=sys.argv
msg=sys.stdin.read()
assert "camera notes" in msg
if "--image" in args:
    file=pathlib.Path(args[args.index("--image")+1])
    assert file.parent.resolve()==pathlib.Path.cwd().resolve()
    assert file.name=="attachment-0.jpg" and file.read_bytes().hex().startswith("ffd8")
    print('{"answer":"codex"}')
else:
    assert args[args.index("--input-format")+1]=="stream-json"
    content=json.loads(msg)["message"]["content"]
    assert content[0]["source"]["data"].startswith("/9j/") and content[1]["type"]=="text"
    print(json.dumps({"type":"system","content":"ignore"}))
    print(json.dumps({"type":"result","result":json.dumps({"answer":"claude"})}))
"""
    )
    program.chmod(0o700)
    monkeypatch.setattr(agent_planner, "_program", lambda name: str(program))
    result = execute(
        "propose",
        dict(
            selection=dict(provider=vendor, model=model),
            scope="auto",
            candidates=dict(recordings=[], releases=[]),
            prompt="explain",
            attachments=[
                _picture(),
                dict(kind="text", name="test.md", data="camera notes"),
            ],
        ),
    )
    assert result == dict(answer=vendor)
