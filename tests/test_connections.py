import asyncio
import os
import sys
from pathlib import Path

import pytest

from robotops import jobs
from robotops.lineage import bridge
from robotops.research import inspect


def test_mcp(tmp_path, monkeypatch):
    import json

    import numpy as np

    from robotops.util import write

    monkeypatch.setenv("ROBOTOPS_REPORTS", str(tmp_path))
    monkeypatch.setenv("ROBOTOPS_HOME", str(tmp_path))
    monkeypatch.setenv("ROBOTOPS_WORKSPACE", str(tmp_path / "empty"))
    monkeypatch.setenv("ROBOTOPS_BENCH", str(tmp_path / "empty"))
    for key in ("one", "two"):
        np.savez(
            tmp_path / f"{key}.npz",
            t=np.arange(3),
            left=np.zeros((3, 24, 32, 3), np.uint8),
            right=np.random.default_rng(4).integers(
                0, 256, (3, 24, 32, 3), dtype=np.uint8
            ),
        )
    write(
        tmp_path / "sources.json",
        {k: str(tmp_path / f"{k}.npz") for k in ("one", "two")},
    )
    write(
        tmp_path / "Validation/summary.json",
        dict(completed=1, total=1, rows=3, deep=False, checks={"WARN": 1}),
    )
    write(
        tmp_path / "Validation/episodes/test.json",
        dict(
            id="one",
            checks=[
                dict(status="WARN", key="example", count=1, note="example", frames=[2])
            ],
        ),
    )
    write(
        tmp_path / "Search/frames.json",
        dict(rows=[dict(id=k, frame=1) for k in ("one", "two")]),
    )
    np.save(tmp_path / "Search/embeddings.npy", np.eye(2))
    from robotops import util, workspace

    monkeypatch.setattr(util, "STATE", tmp_path)
    item = workspace.execute(
        "register", dict(dataset="one", title="One", path=str(tmp_path / "one.npz"))
    )
    workspace.execute("project", dict(project="qa", title="QA"))
    sel = dict(release="one@r1", episode=next(iter(item["episodes"])))
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def query():
        async with stdio_client(
            StdioServerParameters(
                command=sys.executable,
                args=["-m", "robotops.cli", "mcp"],
                env={k: v for k, v in os.environ.items() if k.startswith("ROBOTOPS_")},
            )
        ) as (r, w):
            async with ClientSession(r, w) as sess:
                await sess.initialize()
                assert {t.name for t in (await sess.list_tools()).tools} == {
                    "list_episodes",
                    "check_episode",
                    "jobs_status",
                    "enqueue_inference",
                    "find_similar",
                    "list_issues",
                    "artifact_query",
                    "artifact_stage",
                    "workspace_query",
                    "workspace_edit",
                    "machine_query",
                    "machine_submit",
                }
                for name in ("list", "inventory"):
                    assert not (
                        await sess.call_tool("machine_query", dict(action=name))
                    ).isError
                assert (
                    await sess.call_tool(
                        "machine_query", dict(action="connect", machine="gpu")
                    )
                ).isError
                assert (
                    await sess.call_tool(
                        "machine_submit", dict(machine="unknown", spec={})
                    )
                ).isError
                reserve = await sess.call_tool(
                    "artifact_stage",
                    dict(action="begin", request=dict(project="qa", name="review")),
                )
                assert not reserve.isError
                stage = json.loads(reserve.content[0].text)
                (Path(stage["path"]) / "sample.txt").write_text("sample")
                item = dict(artifact=stage["artifact"])
                done = await sess.call_tool(
                    "artifact_stage", dict(action="commit", request=item)
                )
                assert not done.isError
                for action in ("inspect", "lineage", "verify"):
                    got = await sess.call_tool(
                        "artifact_query", dict(action=action, request=item)
                    )
                    assert not got.isError, got
                assert (
                    await sess.call_tool(
                        "artifact_stage", dict(action="import", request={})
                    )
                ).isError
                for action, body in [
                    ("schema", {}),
                    ("list", {}),
                    ("verify", {"release": "one@r1"}),
                    ("inspect", sel),
                    ("sample", sel),
                ]:
                    result = await sess.call_tool(
                        "workspace_query", dict(action=action, request=body)
                    )
                    assert not result.isError, result
                for action, fields in [
                    ("layout", dict(name="Review", tree="image")),
                    ("draft", dict(notes=[])),
                ]:
                    payload = dict(
                        action=action, request=dict(**sel, previous=0, **fields)
                    )
                    assert not (await sess.call_tool("workspace_edit", payload)).isError
                    assert (await sess.call_tool("workspace_edit", payload)).isError
                assert (
                    await sess.call_tool(
                        "workspace_query", dict(action="resolve", request=sel)
                    )
                ).isError
                assert (
                    await sess.call_tool(
                        "workspace_edit", dict(action="report", request={})
                    )
                ).isError
                similar = await sess.call_tool(
                    "find_similar", dict(episode_id="one", frame=1)
                )
                assert not similar.isError and "two" in similar.content[0].text
                issue = await sess.call_tool("list_issues", {"episode_id": "one"})
                assert not issue.isError and "WARN" in issue.content[0].text
                assert (
                    await sess.call_tool(
                        "find_similar", dict(episode_id="one", frame=-1)
                    )
                ).isError
                assert not (await sess.call_tool("jobs_status", {})).isError
                assert not (
                    await sess.call_tool("check_episode", {"episode_id": "two"})
                ).isError
                assert (
                    await sess.call_tool(
                        "enqueue_inference",
                        {"episode_id": "missing", "model": "embedding", "frames": [0]},
                    )
                ).isError
                assert not (tmp_path / "jobs").exists()
                x = await sess.call_tool("list_episodes", {"query": "one"})
                assert not x.isError
                assert (await sess.call_tool("list_episodes", {"offset": -1})).isError
                for selectors in (
                    dict(offset=-1),
                    dict(state="invalid"),
                    dict(job_id="absent"),
                ):
                    assert (await sess.call_tool("jobs_status", selectors)).isError
                request = dict(
                    episode_id="one", model="flow", frames=[0, 2], camera="right"
                )
                for change in (
                    dict(camera="missing"),
                    dict(frames=[True, 2]),
                    dict(frames=[0, 0]),
                    dict(frames=[0, 3]),
                ):
                    response = await sess.call_tool(
                        "enqueue_inference", {**request, **change}
                    )
                    assert response.isError
                assert not (tmp_path / "jobs").exists()
                response = await sess.call_tool("enqueue_inference", request)
                assert not response.isError
                job_id = response.content[0].text
                folder = tmp_path / "jobs" / job_id
                assert (
                    json.loads((folder / "job.json").read_text())["steps"][0]["camera"]
                    == "right"
                )
                async with asyncio.timeout(20):
                    while True:
                        response = await sess.call_tool(
                            "jobs_status", dict(job_id=job_id)
                        )
                        assert not response.isError and len(response.content) == 1
                        item = json.loads(response.content[0].text)
                        assert item["id"] == job_id
                        if item["status"] not in ("queued", "running"):
                            break
                        await asyncio.sleep(0.1)
                assert item["status"] == "completed"
                assert (
                    len(
                        (
                            await sess.call_tool("jobs_status", dict(state="completed"))
                        ).content
                    )
                    == 1
                )
                assert not (
                    await sess.call_tool("jobs_status", dict(offset=10))
                ).content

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


def test_receipt_rejects_changed_outputs_before_contact(tmp_path, monkeypatch):
    sdk = Path.home() / "workspace/robot-release"
    if not sdk.is_dir():
        pytest.skip("No local SDK")
    monkeypatch.syspath_prepend(str(sdk / "src"))
    from robot_release import lineage

    monkeypatch.setattr(
        lineage, "Lineage", lambda **kw: pytest.fail("must reject locally")
    )
    monkeypatch.setattr(jobs, "ROOT", tmp_path / "jobs")
    id = jobs.submit(
        dict(
            steps=[
                dict(
                    task="command",
                    argv=[sys.executable, "-c", "open('out','w').write('valid')"],
                )
            ]
        ),
        False,
    )
    jobs.worker()
    folder = jobs.job(id)
    url = "http://127.0.0.1:1"
    from concurrent.futures import ThreadPoolExecutor

    from robotops.util import read, write

    with ThreadPoolExecutor(4) as pool:
        records = list(pool.map(lambda _: bridge(folder, url), range(8)))
    assert all(item == records[0] for item in records)
    with pytest.raises(ValueError, match="Registry mismatch"):
        bridge(folder, url + "/other", True)
    for name in ("receipt", "refs"):
        f = folder / "lineage" / (name + ".json")
        original = read(f)
        write(f, dict(original, title="modified") if name == "receipt" else [])
        with pytest.raises(ValueError, match="differ"):
            bridge(folder, url, True)
        write(f, original)
    (folder / "step-00/out").write_text("stale")
    with pytest.raises(ValueError, match="step-00/out"):
        bridge(folder, url, True)
