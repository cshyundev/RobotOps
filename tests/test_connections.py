import asyncio
import sys
from pathlib import Path

import pytest

from robotops import jobs
from robotops.lineage import bridge
from robotops.research import inspect


def test_mcp():
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def query():
        async with stdio_client(
            StdioServerParameters(
                command=sys.executable, args=["-m", "robotops.cli", "mcp"]
            )
        ) as (r, w):
            async with ClientSession(r, w) as sess:
                await sess.initialize()
                assert len((await sess.list_tools()).tools) == 4
                x = await sess.call_tool("list_episodes", {"query": "cup-252"})
                assert not x.isError

    asyncio.run(query())


def test_research(tmp_path):
    (tmp_path / "one.py").write_text("def hello(): pass")
    (tmp_path / "two.md").write_text(
        "# Data\n Action Dataset \nhttps://arxiv.org/abs/1234"
    )
    r = inspect(tmp_path)
    assert r["files"][0]["definitions"][0]["name"] == "hello"
    assert r["files"][1]["terms"]["dataset"] == [1]


def test_lineage(tmp_path, monkeypatch):
    sdk = Path.home() / "workspace/robot-release"
    if not sdk.is_dir():
        pytest.skip("No local SDK")
    monkeypatch.syspath_prepend(str(sdk))
    monkeypatch.syspath_prepend(str(sdk / "src"))
    from examples.demo import demo_registry
    from robot_release.lineage import Lineage

    monkeypatch.setattr(jobs, "ROOT", tmp_path / "jobs")
    id = jobs.submit(
        dict(
            steps=[
                dict(
                    task="command",
                    argv=[sys.executable, "-c", "open('test.txt','w').write('hello')"],
                )
            ]
        ),
        False,
    )
    jobs.worker()
    with demo_registry(tmp_path) as (url, *_):
        x = bridge(jobs.job(id), url, True)
        y = bridge(jobs.job(id), url, True)
        assert x["published"] and y["response"]["replayed"]
        assert Lineage(registry=url).get_job(job_id=id)
