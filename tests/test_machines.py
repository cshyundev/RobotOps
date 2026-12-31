"""Machine safety boundaries and an opt-in, real OpenSSH loopback test."""

import asyncio
import http.client
import json
import os
import shlex
import socket
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from robotops import machine_api as api
from robotops import machine_schema, machines, ssh_transport, util, workspace
from robotops.machines import execute

TARGET = {"machine": "desk"}


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(util, "STATE", tmp_path / "client")
    for key, folder in dict(
        HOME="client",
        WORKSPACE="empty",
        BENCH="empty",
        ARTIFACTS="objects",
        REPORTS="reports",
    ).items():
        monkeypatch.setenv("ROBOTOPS_" + key, str(tmp_path / folder))
    yield tmp_path
    machines.close()


def test_registration_and_reads(isolated):
    assert execute("list", {}) == {"items": []}
    assert "serve" not in execute("schema", {})
    for args in (
        dict(machine="local", host="box"),
        dict(machine="bad/name", host="a"),
        dict(**TARGET, host="-v"),
        dict(**TARGET, host="a b"),
        dict(**TARGET, host="a", executable="a; echo"),
        dict(**TARGET, host="a", home="../x"),
    ):
        with pytest.raises(ValueError):
            execute("add", args)
    with pytest.raises(ValueError):
        execute("add", dict(**TARGET, host="box", executable="/bin/x"), web=True)
    assert not execute("add", dict(**TARGET, host="box"), web=True)["enabled"]
    with pytest.raises(ValueError, match="Duplicate"):
        execute("add", dict(**TARGET, host="box"))
    for action in ("serve", "query", "jobs", "logs", "submit"):
        with pytest.raises(ValueError, match="Unsupported machine action"):
            execute(action, {}, web=True)
    with pytest.raises(ValueError, match="Read operations"):
        execute("query", dict(**TARGET, group="workspace", action="draft"))
    with pytest.raises(ValueError, match="disconnected"):
        execute("status", TARGET)
    with pytest.raises(ValueError, match="No cached"):
        execute("cache", TARGET)
    assert api.node_id() == api.node_id()
    assert execute("status", dict(machine="local"))["disk"]["state"]["total"] > 0


@pytest.mark.parametrize(
    "step",
    [
        {"task": "command", "argv": ["date"]},
        {"task": "inspect", "path": "/"},
        {"task": "audit"},
        {"task": "infer", "id": "x", "models": ["unknown"]},
    ],
)
def test_reject_unsafe_jobs(step):
    with pytest.raises(ValueError):
        api.dispatch("submit", dict(spec={"steps": [step]}))


def test_peer_limits():
    for operation in (
        "artifact/import",
        "workspace/read-report",
        "machine/serve",
        "workspace/resolve",
        "worker",
        "jobs/command",
    ):
        with pytest.raises(ValueError):
            api.dispatch(operation, {})
    with pytest.raises(ValueError):
        api.dispatch(
            "workspace/register", dict(dataset="test", title="test", path="/tmp")
        )
    with pytest.raises(ValueError):
        api.dispatch("logs", dict(id="../unsafe"))
    with pytest.raises(ValueError):
        api.dispatch("jobs", dict(id="bad", summary=True))


def test_metrics(monkeypatch):
    monkeypatch.setattr(api.shutil, "which", lambda _: None)
    assert api.devices()["status"] == "unavailable"
    monkeypatch.setattr(api.shutil, "which", lambda _: "nvidia-smi")
    monkeypatch.setattr(
        api.subprocess,
        "run",
        lambda *a, **k: SimpleNamespace(
            stdout="0, RTX A6000, 94, 4096, 49140\n1, Test, N/A, 0, 8000"
        ),
    )
    a, b = api.devices()["items"]
    assert a["percent"] == 94 and a["total_mib"] == 49140 and b["percent"] is None
    monkeypatch.setattr(
        api.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout="bad data")
    )
    assert api.devices()["status"] == "unavailable"


def test_retry_only_reads(monkeypatch):
    attempts = []

    def fail(*args):
        attempts.append(args)
        raise ConnectionResetError

    monkeypatch.setattr(machines, "session", lambda _: SimpleNamespace(request=fail))
    for op, expected in [
        ("workspace/list", 2),
        ("artifact/search", 2),
        ("submit", 1),
        ("workspace/draft", 1),
        ("artifact/share", 1),
    ]:
        attempts.clear()
        with pytest.raises(ValueError, match="SSH transport"):
            machines.request("desk", op)
        assert len(attempts) == expected


def test_fail_closed(isolated, monkeypatch):
    execute("add", dict(**TARGET, host="box"))

    def broken(p):
        raise ValueError("bad host")

    monkeypatch.setattr(machines, "Tunnel", broken)
    with pytest.raises(ValueError, match="bad host"):
        execute("connect", TARGET)
    assert not machines.profile("desk")["enabled"]


@pytest.mark.parametrize("interrupt", [False, True])
def test_first_connect_is_atomic(isolated, monkeypatch, interrupt):
    execute("add", dict(**TARGET, host="box"))
    closed = []

    class Pending:
        owner = "a" * 32

        def __init__(self, p):
            assert not machines.profile("desk")["enabled"]

        def request(self, *args):
            if interrupt:
                execute("disconnect", TARGET)
                return dict(owner=self.owner)
            return dict(owner="b" * 32)

        def close(self):
            closed.append(True)

    monkeypatch.setattr(machines, "Tunnel", Pending)
    with pytest.raises(
        ValueError, match="settings changed" if interrupt else "identity mismatch"
    ):
        execute("connect", TARGET)
    assert closed == [True]
    assert not machines.profile("desk")["enabled"]
    assert machines.profile("desk")["owner"] is None
    with pytest.raises(ValueError, match="No cached inventory"):
        execute("cache", TARGET)


def test_protocol_mismatch(isolated, monkeypatch):
    real = subprocess.Popen

    def popen(args, **kwargs):
        assert "-oStrictHostKeyChecking=yes" in args
        return real(
            [sys.executable, "-c", 'print(\'{"version":"other","protocol":1}\')'],
            **kwargs,
        )

    monkeypatch.setattr(ssh_transport.subprocess, "Popen", popen)
    with pytest.raises(ValueError, match="Version mismatch"):
        machines.Tunnel(machine_schema.Profile(**TARGET, host="test").model_dump())


def test_headless_auth_and_eof(isolated):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "robotops.cli",
            "machine",
            "serve",
            "--json",
            json.dumps(dict(port=port)),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    try:
        token = "a" * 43
        proc.stdin.write(token.encode() + b"\n")
        proc.stdin.flush()
        hello = json.loads(proc.stdout.readline())
        assert "token" not in hello

        def call(path, expected, headers=None):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=4)
            try:
                c.request(
                    "POST" if path == "/rpc" else "GET",
                    path,
                    json.dumps(dict(op="status", request={})),
                    {"Content-Type": "application/json", **(headers or {})},
                )
                response = c.getresponse()
                assert response.status == expected
                return json.loads(response.read())
            finally:
                c.close()

        call("/rpc", 403)
        call("/catalog", 403, {"Authorization": "Bearer wrong"})
        headers = {"Authorization": "Bearer " + token}
        call("/workspace", 403, headers)
        assert call("/rpc", 200, headers)["version"] == hello["version"]
    finally:
        proc.stdin.close()
        proc.wait(timeout=6)


@pytest.mark.skipif(
    not os.getenv("ROBOTOPS_TEST_SSH_PYTHON"),
    reason="See docs/machines.md for the isolated SSH test environment",
)
def test_loopback_ssh(isolated):
    root = isolated.resolve()
    peer = root / "peer"
    lab = root / "ssh"
    launcher = root / "test robotctl"
    launcher.write_text(
        "#!/bin/sh\nexec " + shlex.quote(sys.executable) + ' -m robotops.cli "$@"\n'
    )
    launcher.chmod(0o700)
    env = dict(
        os.environ, ROBOTOPS_HOME=str(peer), ROBOTOPS_ARTIFACTS=str(peer / "artifacts")
    )

    def remote(*args):
        return subprocess.check_output(
            [str(launcher), *args], env=env, text=True, timeout=30
        )

    source = root / "clip.npz"
    np.savez(
        source,
        t=np.arange(6),
        reward=np.arange(6.0),
        left=np.zeros((6, 24, 32, 3), dtype=np.uint8),
        right=np.full((6, 24, 32, 3), 180, dtype=np.uint8),
    )
    remote("add", "clip", str(source))
    rel = json.loads(
        remote(
            "workspace",
            "register",
            "--json",
            json.dumps(dict(title="Remote", dataset="demo", catalog_ids=["clip"])),
        )
    )
    sel = dict(release=rel["release"], episode=next(iter(rel["episodes"])))
    workspace.execute("project", dict(project="p", title="Local"))
    server = subprocess.Popen(
        [
            os.environ["ROBOTOPS_TEST_SSH_PYTHON"],
            str(Path(__file__).with_name("ssh_lab.py")),
            str(lab),
            str(launcher),
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert server.stdout.readline().strip() == "ready"
        config = dict(
            host="gpu-test",
            home=str(peer),
            ssh_config=str(lab / "ssh_config"),
            executable=str(launcher),
        )
        execute("add", dict(**TARGET, **config))
        known = lab / "known_hosts"
        key = known.read_text()
        known.write_text("")
        with pytest.raises(ValueError, match="SSH startup"):
            execute("connect", TARGET)
        known.write_text(key)
        live = execute("connect", TARGET)
        assert live["release"][0]["episodes"] == 1
        assert execute("list", {})["items"][0]["connected"]
        assert execute("catalog", TARGET)[0]["id"] == "clip"
        assert (
            machines.request("desk", "workspace/verify", dict(release=sel["release"]))[
                "status"
            ]
            == "match"
        )
        latest = machines.request("desk", "workspace/tasks", dict(limit=1))["items"][0]
        assert latest["verification"] == "match" and not latest["cancellable"]
        assert workspace.execute("tasks", {})["items"] == []
        assert machines.request("desk", "workspace/sample", sel) == json.loads(
            remote("workspace", "sample", "--json", json.dumps(sel))
        )
        machines.request("desk", "workspace/project", dict(project="p", title="Remote"))
        machines.request(
            "desk",
            "workspace/draft",
            dict(
                **sel,
                previous=0,
                notes=[dict(type="caption", start=0, end=1, text="private caption")],
            ),
        )
        assert workspace.execute("list", {})["dataset"] == []

        def owner(action, **body):
            return machines.request("desk", "workspace/" + action, body)

        ref = owner(
            "derive",
            dataset="subset",
            title="Subset",
            parents=[sel["release"]],
            ttl="1d",
        )["release"]
        trace = owner("lineage", kind="release", id=ref)
        assert trace["upstream"]["items"][0]["id"] == sel["release"]
        remote(
            "workspace",
            "link",
            "--json",
            json.dumps(dict(project="p", release=sel["release"])),
        )
        remote(
            "workspace",
            "run",
            "--json",
            json.dumps(
                dict(
                    project="p",
                    run="scope-check",
                    experiment="Integrity",
                    inputs=[sel["release"]],
                    summary="checked",
                )
            ),
        )
        managed = owner("materialize", release=ref)
        assert (
            managed["bytes"] > 0
            and "path" not in managed
            and managed["machine"] == live["owner"]
        )
        assert owner("notifications")["unread"] == 1
        preview = owner("delete-plan", release=ref)
        owner("delete-release", release=ref, token=preview["token"], confirm=ref)
        assert owner("lineage", kind="release", id=ref)["center"]["deleted"]
        assert owner("verify", release=sel["release"])["status"] == "match"
        assert workspace.execute("release-list", {}) == []
        old = machines.session("desk")
        (lab / "drop").touch()
        old.process.wait(timeout=10)
        assert execute("status", TARGET)["cores"]
        assert machines.session("desk") is not old
        assert "private caption" not in json.dumps(execute("sync", TARGET))
        for name, scope in zip(
            ("Local", "Remote"),
            machines.aggregate("workspace", "list", {})["items"],
            strict=True,
        ):
            assert scope["project"][0]["title"] == name
        spec = dict(steps=[dict(task="audit", ids=["clip"])])
        asyncio.run(check_stdio(launcher, spec))
        # Same dataset and release ID as the peer, different owner and content.
        workspace.execute(
            "register", dict(dataset="demo", title="Local recording", path=str(source))
        )
        check_browser(launcher)
        assert (
            machines.request("desk", "workspace/inspect", sel)["layouts"][
                "Default view"
            ][-1]["camera"]
            == "left"
        )
        job = execute("submit", dict(**TARGET, spec=spec, queue_only=False))
        execute("disconnect", TARGET)
        assert execute("cache", TARGET)["owner"] == live["owner"]
        with pytest.raises(ValueError, match="disconnected"):
            execute("jobs", TARGET)
        execute("connect", TARGET)
        req = dict(**TARGET, request=dict(id=job["id"]))
        for _ in range(60):
            status = execute("jobs", req)["status"]
            if status not in ("queued", "running"):
                break
            time.sleep(0.2)
        assert status == "completed"
        assert "audit" in execute("logs", req)["text"]
        assert not (root / "client" / "jobs" / job["id"]).exists()
        from robotops.tools import data_operation

        plan = data_operation(
            "op-plan",
            dict(
                operation="derive",
                request=dict(
                    dataset="subset", title="Subset", parents=["demo@r1"], previous=1
                ),
            ),
            machine="desk",
        )
        task = data_operation(
            "op-submit",
            dict(plan=plan["plan"], confirm=plan["confirm"]),
            machine="desk",
        )
        execute("disconnect", TARGET)
        execute("connect", TARGET)
        for _ in range(80):
            item = data_operation("tasks", dict(id=task["id"]), machine="desk")[
                "items"
            ][0]
            if item["status"] == "completed":
                break
            time.sleep(0.1)
        assert item["release"] == "subset@r2", item
        prior_tasks = workspace.execute("tasks", {})
        plan = data_operation(
            "op-plan",
            dict(
                operation="compute", request=dict(sel, operator="flow", camera="left")
            ),
            machine="desk",
        )
        task = data_operation(
            "op-submit",
            dict(plan=plan["plan"], confirm=plan["confirm"]),
            machine="desk",
        )
        for _ in range(80):
            item = data_operation("tasks", dict(id=task["id"]), machine="desk")[
                "items"
            ][0]
            if item["status"] == "completed":
                break
            time.sleep(0.1)
        assert item["computed"] == 1, item
        result = machines.request(
            "desk", "workspace/derived-frame", dict(result=item["result"], frame=0)
        )
        assert result["shape"] == [24, 32, 2]
        assert workspace.execute("tasks", {}) == prior_tasks
        assert all(
            row["dataset"] != "subset"
            for row in workspace.execute("list", {})["dataset"]
        )
        t = machines.session("desk")
        subprocess.check_call(
            [str(launcher), "machine", "disconnect", "--json", json.dumps(TARGET)]
        )
        t.process.wait(timeout=8)
        (peer / "workspace").rename(peer / "original")
        with pytest.raises(ValueError, match="Different workspace identity"):
            execute("connect", TARGET)
        assert execute("cache", TARGET)["owner"] == live["owner"]
    finally:
        machines.close()
        (lab / "stop").touch()
        server.wait(timeout=10)


async def check_stdio(launcher, spec):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(
        command=str(launcher),
        args=["mcp"],
        env={k: v for k, v in os.environ.items() if k.startswith("ROBOTOPS_")},
    )
    async with stdio_client(params) as (reader, writer):
        async with ClientSession(reader, writer) as session:
            await session.initialize()
            combined = await session.call_tool(
                "machine_query",
                dict(action="browse", request=dict(kind="project", query="p")),
            )
            assert not combined.isError
            rows = json.loads(combined.content[0].text)["items"]
            assert [(r["machine"], r["id"]) for r in rows] == [
                ("local", "p"),
                ("desk", "p"),
            ]
            payload = dict(
                **TARGET,
                action="query",
                group="workspace",
                operation="verify",
                request=dict(release="demo@r1"),
            )
            check = await session.call_tool("machine_query", payload)
            assert (
                not check.isError
                and json.loads(check.content[0].text)["status"] == "match"
            )
            result = await session.call_tool(
                "machine_submit", dict(**TARGET, spec=spec)
            )
            assert not result.isError
            job = json.loads(result.content[0].text)
            assert job["queue_only"]
            read = await session.call_tool(
                "machine_query",
                dict(**TARGET, action="jobs", request=dict(id=job["id"])),
            )
            assert json.loads(read.content[0].text)["status"] == "queued"


def check_browser(launcher):
    from playwright.sync_api import expect, sync_playwright

    proc = subprocess.Popen(
        [str(launcher), "view", "--machine", "desk", "--no-open"],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        url = proc.stdout.readline().strip()
        assert url.endswith("/workspace?machine=desk")
        home = url.split("?")[0]
        with sync_playwright() as pw:
            browser = pw.chromium.launch(args=["--enable-unsafe-swiftshader"])
            page = browser.new_page()
            page.set_default_timeout(10000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            assert page.request.post(home + "/machine/submit", data={}).status == 403
            page.goto(url)
            with page.expect_response(
                lambda r: "/frames?" in r.url and "machine=desk" in r.url
            ) as batch:
                page.click('a[href="#data/demo@r1"]')
            assert batch.value.status == 200 and batch.value.body()[8:10] == b"\xff\xd8"
            expect(page.locator("#photos[data-frame] img[src]")).to_have_count(2)
            with page.expect_response(
                lambda r: "/frame?" in r.url and "machine=desk" in r.url
            ) as res:
                page.select_option("#camera", "left")
            expect(page.locator("#saved")).to_have_text("✓ Saved")
            assert res.value.status == 200 and res.value.body().startswith(b"\xff\xd8")
            assert not page.locator(
                "#clone,#viewLibrary,#viewSourcesOpen,#annotate,#addPanel"
            ).count()
            with page.expect_response("**/workspace/remember-view"):
                page.check("#loop")
            page.reload()
            expect(page.locator("#loop")).to_be_checked()
            expect(page.locator("#camera")).to_have_value("left")
            page.click('.ws-side a[href="#settings"]')
            page.click('.ws-top a[href="workspace#machines"]')
            page.fill("#machineSearch", "remote")
            # The run is searchable by its project title as well as its own name.
            expect(page.locator("#machineRows .ws-item")).to_have_count(3)
            expect(
                page.locator('#machineRows a[href$="/runs/scope-check"]')
            ).to_contain_text("Remote")
            expect(page.locator('#machineRows a[href$="#project/p"]')).to_have_count(1)
            expect(page.locator('#machineRows a[href$="#data/demo@r1"]')).to_have_count(
                1
            )
            page.fill("#machineSearch", "scope-check")
            page.click(
                '#machineRows a[href="workspace?machine=desk#project/p/runs/scope-check"]'
            )
            page.wait_for_selector(
                '#run-scope-check[open] .flow a[href="#lineage/demo@r1"]'
            )
            page.click('.ws-side a[href="#settings"]')
            page.click('.ws-top a[href="workspace#machines"]')
            page.wait_for_selector("#off1")
            expect(page.locator("#jobs1, #remoteSubmit")).to_have_count(0)
            expect(page.locator(".ws-side .chosen")).to_have_attribute(
                "href", "#settings"
            )
            page.click('.ws-side a[href="#projects"]')
            expect(page.locator("#directoryRows a")).to_have_count(2)
            expect(page.locator('a[href="#project/p"]')).to_contain_text("Local")
            peer = page.locator('a[href="workspace?machine=desk#project/p"]')
            expect(peer).to_contain_text("Remote")
            page.fill("#directoryQuery", "desk")
            expect(page.locator("#directoryRows a")).to_have_count(1)
            peer.click()
            page.wait_for_selector("#run-scope-check")
            assert "?machine=desk#project/p" in page.url
            page.click('.ws-side a[href="#datasets"]')
            expect(
                page.locator('#directoryRows a[href="#data/demo@r1"]')
            ).to_have_count(1)
            page.click('#directoryRows a[href="workspace#data/demo@r1"]')
            page.wait_for_selector("#board [data-panel]")
            expect(page.locator(".ws-top strong")).to_contain_text("Local recording")
            page.click('.ws-side a[href="#datasets"]')
            expect(
                page.locator(
                    '#directoryRows a[href="workspace?machine=desk#data/demo@r1"]'
                )
            ).to_have_count(1)
            page.select_option("#directoryMachine", "desk")
            page.wait_for_url("**?machine=desk#datasets?scope=desk")
            expect(page.locator("#directoryRows a")).to_have_count(1)
            expect(page.locator("#catalogAdd,#addFolder,#compose")).to_have_count(0)
            with page.expect_response("**/workspace/machine/sync") as response:
                page.click("#directorySync")
            assert set(response.value.json()) == {"machine", "owner", "synced"}
            page.click('.ws-side a[href="#projects"]')
            expect(page.locator("#create")).to_be_visible()
            page.select_option("#directoryMachine", "desk")
            page.wait_for_url("**?machine=desk#projects?scope=desk")
            page.click("#create")
            assert not page.locator("#pid,#repos,#chooseProjectFolder").count()
            page.fill("#name", "Scope test")
            page.click("#confirm")
            page.wait_for_url("**?machine=desk#project/*")
            peer_project = page.url.split("#project/")[1]
            assert peer_project
            page.wait_for_selector(f'.ws-tabs a[href="#project/{peer_project}/runs"]')
            assert not page.locator("#addRun").count()
            page.click('.ws-path a[href="#projects"]')
            page.wait_for_url("**?machine=desk#projects")
            expect(
                page.locator(f'#directoryRows a[href="#project/{peer_project}"]')
            ).to_have_count(1)
            assert peer_project not in {
                p["project"] for p in workspace.execute("list", {})["project"]
            }
            page.click('.ws-side a[href="#settings"]')
            page.click('.ws-top a[href="workspace#machines"]')
            page.click("#off1")
            expect(page.locator("#sync1")).to_have_text("Connect")
            expect(page.locator('#machineRows a[href*="machine=desk"]')).to_have_count(
                0
            )
            page.click('.ws-side a[href="#datasets"]')
            expect(
                page.locator('#directoryRows .offline[data-machine="desk"]')
            ).to_contain_text("Cached")
            assert page.locator('#directoryRows a[data-machine="desk"]').count() == 0
            assert page.locator('#directoryRows a[data-machine="local"]').count() == 1
            page.click(".directory-note a")
            page.click("#sync1")
            page.wait_for_selector("#off1")
            expect(page.locator("#jobs1, #remoteSubmit")).to_have_count(0)
            assert not errors
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=8)


def test_cached_artifacts_keep_producer_scope(monkeypatch):
    row = dict(
        project="p",
        projects=["p", "shared"],
        run="r",
        type="metrics",
        name="Scores",
        tags=["eval"],
    )
    monkeypatch.setattr(
        machines,
        "inventory_all",
        lambda: dict(
            items=[
                dict(
                    machine="desk",
                    owner="source",
                    cached=True,
                    synced="then",
                    artifact=[row],
                )
            ]
        ),
    )

    def search(**kwargs):
        return machines.aggregate("artifact", "search", kwargs)["items"]

    assert search(project="shared", query="scores")[0]["cached"]
    assert not search(project="shared", run="r")
    assert search(project="p", run="r", tag="eval")[0]["machine"] == "desk"
    with pytest.raises(ValueError, match="live"):
        search(repository="repo")


def test_browse_keeps_collisions_offline_and_scoped(isolated, monkeypatch):
    from robotops import tools

    source = isolated / "input.npz"
    np.savez(source, t=np.arange(4), reward=np.arange(4.0))
    workspace.execute("register", dict(dataset="trial", title="Same", path=str(source)))
    workspace.execute("project", dict(project="arm", title="Arm"))
    workspace.execute("link", dict(project="arm", release="trial@r1"))
    workspace.execute(
        "run",
        dict(
            project="arm",
            experiment="test",
            run="base",
            inputs=["trial@r1"],
            summary="private",
        ),
    )
    workspace.execute(
        "derive", dict(dataset="view", title="Review", parents=["trial@r1"])
    )
    owner = api.node_id()

    def seed(s):
        for name in ("desk", "spare", "bad"):
            s.write(
                "machine",
                name,
                dict(
                    machine=name,
                    owner="other",
                    generation=1,
                    enabled=name != "desk",
                    host="gpu",
                ),
            )
            if name == "spare":
                continue
            s.write(
                "machine_cache",
                name,
                dict(
                    owner="wrong" if name == "bad" else "other",
                    synced="2026-01-01T00:00:00+00:00",
                    dataset=[dict(dataset="trial", release="trial@r1", title="Same")],
                    release=[
                        dict(
                            dataset="trial",
                            release="trial@r1",
                            title="Same",
                            episodes=3,
                            parents={},
                        )
                    ],
                    project=[dict(project="arm", title="Arm")],
                    run=[],
                ),
            )

    workspace.transact(seed, True)

    def unexpected(*args, **kwargs):
        pytest.fail(
            "Discovery must not connect, sample the GPU or refresh the inventory"
        )

    monkeypatch.setattr(machines, "session", unexpected)
    monkeypatch.setattr(api, "metrics", unexpected)
    projects = execute("browse", dict(kind="project"), web=True)
    assert [(r["id"], r["machine"], r["runs"]) for r in projects["items"]] == [
        ("arm", "local", 1),
        ("arm", "desk", 0),
    ]
    assert "private" not in json.dumps(projects)
    assert projects["machines"][-1]["error"] == "Cached identity mismatch"
    assert projects["machines"][2]["synced"] is None
    sources = execute("browse", dict(kind="dataset", sources=True))
    assert sources["total"] == 2
    assert [r["owner"] for r in sources["items"]] == [owner, "other"]
    assert sources["items"][1]["cached"]
    assert not sources["machines"][1]["enabled"]
    assert (
        execute("browse", dict(kind="dataset", query="saME", offset=1, limit=1))[
            "items"
        ]
        == sources["items"][1:]
    )
    assert (
        tools.machine_query("browse", machine="desk", request=dict(kind="dataset"))[
            "items"
        ]
        == sources["items"][1:]
    )
    assert (
        execute("browse", dict(kind="dataset", query="review"))["items"][0]["release"]
        == "view@r1"
    )
    for invalid in (
        dict(machine="unknown"),
        dict(machine="../foo"),
        dict(limit=0),
        dict(sources=True),
    ):
        with pytest.raises(ValueError):
            execute("browse", dict(kind="project", **invalid))
    with pytest.raises(ValueError, match="Conflicting"):
        tools.machine_query(
            "browse", machine="desk", request=dict(kind="dataset", machine="local")
        )
