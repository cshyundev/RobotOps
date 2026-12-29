"""Keep observable payloads separate from model accounting, including on retries."""

import asyncio
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from io import StringIO

import pytest

from robotops import (
    cli,
    usage_capture,
    usage_providers,
    util,
)
from robotops import usage_store as store


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    for key in list(os.environ):
        if key.startswith("ROBOTOPS_AI_") or key in (
            "CODEX_THREAD_ID",
            "CLAUDECODE",
            "ROBOTOPS_UI",
            "ROBOTOPS_USAGE",
        ):
            monkeypatch.delenv(key)
    home = tmp_path / "owner"
    monkeypatch.setattr(util, "STATE", home)
    monkeypatch.setenv("ROBOTOPS_HOME", str(home))
    monkeypatch.setenv("ROBOTOPS_WORKSPACE", str(tmp_path / "nothing"))
    monkeypatch.setenv("ROBOTOPS_BENCH", str(tmp_path / "nothing"))
    monkeypatch.setenv("TIKTOKEN_CACHE_DIR", str(tmp_path / "empty"))
    return home


def events(fmt, rows, *extra):
    parser, _ = cli.command_parser()
    a = parser.parse_args(["usage", "import", "--file", "-", "--format", fmt, *extra])
    return usage_providers.ingest(
        StringIO("".join(json.dumps(r) + "\n" for r in rows)), a
    )


def run(*args, check=True):
    return subprocess.run(
        [sys.executable, "-m", "robotops.cli", *args],
        check=check,
        capture_output=True,
        text=True,
    )


def test_counter_adapters_and_replay():
    examples = [
        (
            "openai",
            dict(
                id="a",
                model="gpt-5",
                usage=dict(
                    input_tokens=100,
                    output_tokens=45,
                    input_tokens_details=dict(cached_tokens=60),
                    output_tokens_details=dict(reasoning_tokens=20),
                    total_tokens=145,
                ),
            ),
        ),
        (
            "openai",
            dict(
                id="b",
                model="gpt-4o",
                usage=dict(
                    prompt_tokens=100,
                    completion_tokens=45,
                    prompt_tokens_details=dict(cached_tokens=60),
                ),
            ),
        ),
        (
            "anthropic",
            dict(
                id="a",
                model="claude",
                usage=dict(
                    input_tokens=20,
                    cache_creation_input_tokens=20,
                    cache_read_input_tokens=60,
                    output_tokens=45,
                ),
            ),
        ),
        (
            "claude-code",
            dict(
                request_id="r",
                model="claude",
                input_tokens=20,
                cache_creation_tokens=20,
                cache_read_tokens=60,
                output_tokens=45,
            ),
        ),
        (
            "gemini",
            dict(
                responseId="g",
                modelVersion="gemini",
                usageMetadata=dict(
                    promptTokenCount=90,
                    cachedContentTokenCount=60,
                    toolUsePromptTokenCount=10,
                    candidatesTokenCount=15,
                    thoughtsTokenCount=30,
                    totalTokenCount=145,
                ),
            ),
        ),
        (
            "normalized",
            dict(
                provider="custom",
                event_id="a",
                model="small",
                input_tokens=100,
                cache_read=60,
                output_tokens=45,
            ),
        ),
    ]
    for fmt, row in examples:
        assert events(fmt, [row])["inserted"] == 1
        assert events(fmt, [row])["duplicates"] == 1
    tot = store.read("usage-summary", {})["totals"]
    assert tot["model_tokens"] == 6 * 145 and tot["cache_read"] == 360
    assert tot["cache_write"] == 40 and tot["cache_write_events"] == 2
    assert tot["reasoning"] == 50 and tot["reasoning_events"] == 2
    assert tot["response_tokens"] is None and tot["tool_calls"] == 0
    assert (
        store.read("usage-summary", {"provider": "anthropic"})["totals"]["input_tokens"]
        == 200
    )
    assert (
        store.read("usage-summary", {"model": "claude"})["totals"]["output_tokens"]
        == 90
    )
    other = dict(examples[-1][1], output_tokens=1)
    with pytest.raises(ValueError, match="Conflicting"):
        events("normalized", [dict(other, event_id="new"), other])
    assert store.read("usage-summary", {})["totals"]["events"] == 6


def test_codex_final_turns_only_and_private_fields():
    body = dict(
        type="turn.completed",
        usage=dict(
            input_tokens=90,
            cached_input_tokens=80,
            output_tokens=31,
            reasoning_output_tokens=11,
        ),
    )
    batch = [
        dict(type="thread.started", thread_id="sensitive-session"),
        dict(type="item.completed", item=dict(message="PRIVATE_BODY")),
        body,
        body,
    ]
    assert events("codex", batch, "--model", "gpt-5")["inserted"] == 2
    assert events("codex", batch, "--model", "gpt-5")["duplicates"] == 2
    report = store.read("usage-summary", dict(session="sensitive-session"))
    assert report["totals"]["model_tokens"] == 242
    page = store.read("usage-history", dict(limit=1))
    older = store.read("usage-history", dict(before=page["before"]))
    assert len(older["items"]) == 1 and older["before"] is None
    assert "event_key" not in page["items"][0]
    db = store.root() / "ledger.sqlite"
    assert db.stat().st_mode & 0o077 == 0
    assert b"PRIVATE_BODY" not in db.read_bytes()
    assert b"sensitive-session" not in db.read_bytes()


@pytest.mark.parametrize(
    "patch",
    [
        dict(input_tokens=True),
        dict(input_tokens=-1),
        dict(output_tokens=1.2),
        dict(total_tokens=111),
        dict(cache_read=96, cache_write=8),
        dict(reasoning=12),
        dict(model="/private/data"),
        dict(event_id=""),
        dict(provider="sk-sensitive"),
    ],
)
def test_reject_invalid_and_atomic(patch):
    good = dict(event_id="x", provider="p", input_tokens=100, output_tokens=10)
    with pytest.raises(ValueError, match="Invalid normalized"):
        events("normalized", [good, good | patch])
    assert store.read("usage-summary", {})["totals"]["events"] == 0


def test_capture_privacy_switches_and_repeats(monkeypatch):
    monkeypatch.setenv("ROBOTOPS_AI_SESSION", "session_secret")
    body = json.dumps(
        {"project": "qa", "title": "DO_NOT_STORE", "repositories": ["/private/example"]}
    )
    run("workspace", "project", "--json", body)
    assert run("workspace", "project", "--json", body, check=False).returncode != 0
    output = run("workspace", "list").stdout
    assert "DO_NOT_STORE" in output
    assert run("workspace", "list").stdout == output
    summary = json.loads(run("usage", "summary").stdout)["totals"]
    assert summary["tool_calls"] == 4 and summary["failures"] == 1
    assert summary["repeated_requests"] == 2 and summary["repeated_responses"] == 1
    rows = json.loads(run("usage", "history", "--limit", "2").stdout)["items"]
    assert rows[0]["client"] == "unknown"
    assert rows[0]["response_bytes"] == len(output.encode())
    assert rows[0]["encoding"] == "utf8_div3_v1"
    raw = (store.root() / "ledger.sqlite").read_bytes()
    assert all(
        x not in raw
        for x in (
            b"DO_NOT_STORE",
            b"session_secret",
            b"/private/example",
            b"repositories",
        )
    )
    assert store.read("usage-summary", dict(project="qa"))["totals"]["events"] == 2
    run("usage", "configure", "--tracking", "off")
    assert run("workspace", "list").stdout == output
    run("usage", "configure", "--tracking", "on")
    monkeypatch.setenv("ROBOTOPS_UI", "1")
    run("workspace", "list")
    assert store.read("usage-summary", {})["totals"]["events"] == 4
    assert (
        json.loads(run("usage", "prune", "--before", "2099-01-01").stdout)["deleted"]
        is False
    )
    assert (
        json.loads(run("usage", "prune", "--before", "2099-01-01", "--confirm").stdout)[
            "events"
        ]
        == 4
    )
    assert store.read("usage-summary", {})["totals"]["events"] == 0


def test_concurrent_writes_and_missing_encoder(monkeypatch):
    monkeypatch.setenv("ROBOTOPS_AI_ENCODING", "o200k_base")
    monkeypatch.setenv("ROBOTOPS_AI_MODEL", "alpha")
    monkeypatch.setenv("ROBOTOPS_AI_PROVIDER", "vendor")
    usage_capture.tokenizer.cache_clear()

    def write(i):
        with usage_capture.observation("cli", "workspace.list", {"row": i}) as item:
            item.count("example")

    with ThreadPoolExecutor(max_workers=6) as workers:
        list(workers.map(write, range(36)))
    report = store.read("usage-summary", dict(provider="vendor", model="alpha"))
    assert report["totals"]["tool_calls"] == 36
    assert report["totals"]["response_tokens"] == 36 * 3


def test_unavailable_ledger_cannot_break_command(isolated):
    isolated.mkdir()
    (isolated / "usage").write_text("occupied")
    assert json.loads(run("workspace", "list").stdout)["dataset"] == []


def test_mcp_real_transport(monkeypatch):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    monkeypatch.setenv("ROBOTOPS_AI_CLIENT", "copilot")

    async def check():
        p = StdioServerParameters(
            command=sys.executable,
            args=["-m", "robotops.cli", "mcp"],
            env={k: v for k, v in os.environ.items() if k.startswith("ROBOTOPS_")},
        )
        async with stdio_client(p) as (r, w), ClientSession(r, w) as session:
            await session.initialize()
            first = await session.call_tool("workspace_query", dict(action="list"))
            assert not first.isError
            bad = await session.call_tool(
                "workspace_query",
                dict(action="verify", request={"release": "unknown@r1"}),
            )
            assert bad.isError
            report = await session.call_tool(
                "workspace_query", dict(action="usage-summary")
            )
            assert not report.isError
            assert json.loads(report.content[0].text)["totals"]["tool_calls"] == 2
            rows = store.read("usage-history", {})["items"]
            assert rows[0]["status"] == "error" and rows[1]["client"] == "copilot"
            assert rows[1]["operation"] == "workspace_query.list"
            assert rows[1]["response_bytes"] == len(first.content[0].text.encode())

    asyncio.run(check())


def test_usage_browser():
    pw = pytest.importorskip("playwright.sync_api")
    events(
        "normalized",
        [
            dict(
                event_id="test",
                provider="local",
                model="m1",
                input_tokens=95,
                output_tokens=21,
                cache_read=30,
            )
        ],
    )
    run("workspace", "list")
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
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        url = proc.stdout.readline().strip()
        with pw.sync_playwright() as api:
            browser = api.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(6000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url)
            page.click('.ws-side a[href="#settings"]')
            page.wait_for_selector('.ws-side a.chosen[href="#settings"]')
            page.click('a[href="#usage"]')
            page.locator(".usage-history summary", has_text="workspace.list").wait_for()
            page.select_option('[aria-label="Record type"]', "model")
            page.locator(".usage-history summary", has_text="local / m1").click()
            assert page.locator(".usage-stats strong").all_text_contents() == [
                "1",
                "95",
                "21",
                "116",
            ]
            page.select_option('[aria-label="Group by"]', "provider")
            page.locator(".usage-bar span", has_text="local").wait_for()
            page.click('.ws-side a[href="#datasets"]')
            assert not errors
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=8)
    assert store.read("usage-summary", {})["totals"]["events"] == 2


def test_provider_model_scope_and_remote_usage_read():
    for provider in ("hosted", "local"):
        events(
            "normalized",
            [
                dict(
                    event_id="shared",
                    provider=provider,
                    model="org/model",
                    input_tokens=3,
                    output_tokens=1,
                )
            ],
        )
    result = store.read("usage-summary", dict(group_by="provider_model"))
    assert [item["bucket"] for item in result["items"]] == [
        "hosted / org/model",
        "local / org/model",
    ]
    assert result["totals"]["model_tokens"] == 8
    run(
        "machine",
        "query",
        "--json",
        '{"machine":"absent","group":"workspace","action":"usage-summary"}',
        check=False,
    )
    assert store.read("usage-summary", {})["totals"]["tool_calls"] == 0
    run("machine", "status", "--json", '{"machine":"absent"}', check=False)
    assert store.read("usage-history", {})["items"][0]["machine"] == "absent"


def test_private_preferences_first(isolated):
    run("usage", "configure", "--tracking", "off")
    assert (isolated / "usage").stat().st_mode & 0o077 == 0
    run("workspace", "list")
    assert not (isolated / "usage" / "ledger.sqlite").exists()
