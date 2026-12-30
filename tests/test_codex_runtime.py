"""Exercise the isolated host boundary without calling a paid provider."""

import io
import json
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from robotops import (
    agent_planner,
    chat_tools,
    codex_runtime,
    folder_picker,
    util,
    workspace,
)


@pytest.fixture
def chat(tmp_path, monkeypatch):
    monkeypatch.setattr(util, "STATE", tmp_path / "state")
    monkeypatch.setenv("ROBOTOPS_HOME", str(util.STATE))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("ROBOTOPS_WORKSPACE", str(tmp_path / "empty"))
    tools = chat_tools.Tools(lambda event: None, folder_picker.Reviews())
    tools.q = agent_planner.Proposal.model_validate(
        dict(
            selection=dict(provider="codex", model="example"),
            scope="auto",
            prompt="Register Datasets/Trial",
            candidates=dict(recordings=[], releases=[]),
        )
    )
    return tools


def test_isolation_before_context(chat, monkeypatch):
    child = SimpleNamespace(stdin=io.BytesIO(), stdout=None)
    packets = [dict(id=1, result={}), dict(id=2, result=dict(thread=dict(id="x")))]
    monkeypatch.setattr(codex_runtime, "_messages", lambda *_: iter(packets))
    with pytest.raises(ValueError, match="isolated"):
        codex_runtime._exchange(child, chat.q.selection, "do not send", [], chat, 1)
    assert b"do not send" not in child.stdin.getvalue()
    packets[1]["result"]["isolatedDynamicTools"] = True
    packets.extend(
        [
            dict(id=3, result=dict(turn=dict(id="a"))),
            dict(
                id=4,
                method="item/tool/call",
                params=dict(
                    threadId="wrong",
                    turnId="a",
                    tool="search",
                    arguments=dict(kind="dataset"),
                ),
            ),
        ]
    )
    with pytest.raises(ValueError, match="Unexpected"):
        codex_runtime._exchange(child, chat.q.selection, "ok", [], chat, 1)
    assert chat.calls == 0


def test_scoped_tools(chat):
    for name, body in [
        ("op-submit", {}),
        ("shell", {}),
        ("search", dict(kind="dataset", path="/tmp")),
        ("register_folder", dict(path="/tmp")),
    ]:
        with pytest.raises(ValueError):
            chat.call(name, body)
    answer = json.loads(chat.call("open_recording", dict(release="unknown@r1")))
    assert answer["error"] and not chat.target
    with pytest.raises(ValueError):
        chat.finish(b'{"release":"unknown@r1"}')
    for i in range(24):
        workspace.execute("project", dict(project=f"p{i}", title=f"Project {i}"))
    page = json.loads(chat.call("search", dict(kind="project", offset=20)))
    assert page["total"] == 24 and len(page["items"]) == 4
    assert all("owner" not in row for row in page["items"])


def test_folder_grant_and_registration(chat, monkeypatch):
    folder = Path.home() / "Datasets" / "Trial"
    folder.mkdir(parents=True)
    np.savez(folder / "sample.npz", t=np.arange(8) / 2, grip=np.arange(8))

    def select(initial, review):
        assert review and initial == folder
        return initial

    monkeypatch.setattr(folder_picker, "_choose", select)
    output = json.loads(chat.call("register_folder", dict(name="Trial")))
    assert output.keys() == {"episodes", "files", "source_bytes"}
    assert output["episodes"] == 1
    assert not workspace.execute("list", {})["dataset"]
    offer = chat.finish(b'{"answer":"done"}')["folder"]
    assert "confirm" not in offer
    approval = dict(id=offer["plan"])
    with pytest.raises(ValueError):
        folder_picker.Reviews().submit(approval)
    with pytest.raises(ValueError):
        chat.reviews.submit(approval | dict(path="/tmp"))
    with pytest.raises(ValueError):
        workspace.execute(
            "op-submit",
            dict(plan=offer["plan"], confirm=chat.folder["confirm"]),
            web=True,
        )
    task = chat.reviews.submit(approval)
    assert chat.reviews.submit(approval)["reused"]
    for _ in range(160):
        items = workspace.execute("tasks", dict(id=task["id"]))["items"]
        if items and items[0]["status"] == "completed":
            break
        time.sleep(0.05)
    assert items[0]["status"] == "completed"
    ref = items[0]["release"]
    assert workspace.execute("verify", dict(release=ref))["status"] == "match"
    assert folder_picker.review("Trial") == dict(existing=ref)
    assert json.loads(chat.call("search", dict(kind="dataset")))["total"] == 1
    assert json.loads(chat.call("open_recording", dict(release=ref)))["selected"] == 1
    assert chat.target["release"] == ref


def test_no_grant_from_hint(chat, monkeypatch):
    root = Path.home() / "Datasets"
    root.mkdir()
    (root / "Trial").symlink_to(root.parent)

    def cancel(initial, review):
        assert initial == root and review
        return None

    monkeypatch.setattr(folder_picker, "_choose", cancel)
    assert json.loads(chat.call("register_folder", dict(name="Trial")))["cancelled"]
    assert chat.finish(b"{}") == dict(cancelled=True)
    assert not chat.reviews.plans
    with pytest.raises(ValueError):
        chat.call("register_folder", dict(name="Trial"))
