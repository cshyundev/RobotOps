import json
import subprocess
import sys

import pytest

from robotops import (
    cli,
    folder_picker,
    machines,
    project_picker,
    tools,
    util,
    workspace,
)


@pytest.fixture
def run(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(util, "STATE", tmp_path / "state")
    monkeypatch.chdir(tmp_path)

    def command(*args):
        monkeypatch.setattr(sys, "argv", ["robotctl", "project", *map(str, args)])
        cli.dispatch()
        return json.loads(capsys.readouterr().out)

    return command


def test_resolve_nearest_relink_and_archive(tmp_path, run):
    folder = tmp_path / "human_ego"
    sub = folder / "SLAM"
    sub.mkdir(parents=True)
    assert run("resolve") == {"status": "unregistered"}
    outer = run("create", "--path", folder)
    assert outer["title"] == "Human Ego"
    assert run("context", "--path", sub)["project"] == outer["project"]
    inner = run("create", "--path", sub)
    assert run("resolve", "--path", sub)["project"] == inner["project"]
    assert not list(sub.iterdir())
    moved = sub.rename(folder / "new")
    sub.mkdir()
    assert run("resolve", "--path", sub)["status"] == "changed"
    run("relink", "--project", "SLAM", "--previous", sub, "--path", moved)
    run("rename", "--project", "SLAM", "--name", "Mapping")
    assert run("resolve", "--path", moved)["title"] == "Mapping"
    assert run("resolve", "--path", sub)["project"] == outer["project"]
    run("archive", "--project", "Mapping")
    assert run("list") == [outer]
    assert tools.workspace_query("project-list") == [
        outer,
        dict(inner, title="Mapping", archived=True),
    ]
    assert run("list", "--archived")[0]["project"] == inner["project"]
    assert run("resolve", "--path", moved)["status"] == "archived"
    assert machines.execute("browse", dict(kind="project"))["total"] == 1
    run("restore", "--project", "Mapping")
    run("attach", "--project", "Mapping", "--path", folder)
    assert run("resolve", "--path", folder)["status"] == "ambiguous"
    run("detach", "--project", "Mapping", "--path", folder)
    assert run("resolve", "--path", folder)["project"] == outer["project"]
    assert moved.is_dir()


def test_project_folder_picker_one_time_and_private(tmp_path, run, monkeypatch):
    selections = project_picker.Selections()
    call = selections.execute
    folder = tmp_path / "first_project"
    folder.mkdir()
    monkeypatch.setattr(folder_picker, "choose", lambda **kw: folder)
    for action in ("pick", "attach", "create", "detach", "folders"):
        with pytest.raises(ValueError):
            call(action, {"path": str(folder)})
    pick = call("pick", {})
    assert pick["title"] == "First Project" and run("list") == []
    create = dict(selection=pick["selection"], title="추적")
    with pytest.raises(ValueError):
        project_picker.Selections().execute("create", create)
    p = call("create", create)
    with pytest.raises(ValueError):
        call("create", create)
    project = dict(project=p["project"])
    (link,) = call("folders", project)
    assert link["path"] == str(folder)
    assert str(folder) not in json.dumps(workspace.execute("list", {}))
    assert str(folder) not in json.dumps(
        tools.workspace_query("project-context", project)
    )
    other = tools.workspace_edit("project", dict(title="Other"))
    with pytest.raises(ValueError):
        call("detach", dict(project=other["project"], folder=link["folder"]))
    pick = call("pick", {})
    folder.rename(tmp_path / "gone")
    folder.mkdir()
    with pytest.raises(ValueError, match="changed"):
        call("create", dict(selection=pick["selection"], title="Stale"))
    assert len(run("list")) == 2
    call("attach", dict(**project, previous=link["folder"]))
    with pytest.raises(ValueError):
        call("detach", dict(**project, folder=link["folder"]))
    assert run("context", "--path", folder)["title"] == "추적"


def test_worktree_and_legacy_project(tmp_path, run):
    src = tmp_path / "research"
    peer = tmp_path / "other"
    subprocess.run(["git", "init", "-q", src], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            src,
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.org",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "--allow-empty",
            "-qm",
            "initial",
        ],
        check=True,
    )
    subprocess.run(
        ["git", "-C", src, "worktree", "add", "-q", "--detach", peer], check=True
    )
    legacy = dict(project="legacy", title="Original", goal="keep", repositories=["old"])
    workspace.execute("project", legacy)
    from robotops import artifacts

    artifacts.execute(
        "repository", dict(project="legacy", repository="core", path=str(src))
    )
    assert run("resolve", "--path", peer)["project"] == "legacy"
    p = run("create", "--path", src)
    assert run("resolve", "--path", src)["project"] == p["project"]
    assert run("resolve", "--path", peer)["status"] == "ambiguous"
    run("rename", "--project", "Original", "--name", "Revised")
    assert workspace.execute("list", {})["project"][0] == dict(legacy, title="Revised")


def test_title_only_and_scoped_tools(run):
    p = run("create", "--name", "Walking")
    assert run("context", "--project", "Walking")["folders"] == []
    assert (
        tools.workspace_query("project-context", dict(project="walking"))["project"]
        == p["project"]
    )
    for request in [
        {"title": "Unsafe", "path": "."},
        {"title": "Unsafe", "project": "my_id"},
    ]:
        with pytest.raises(ValueError):
            tools.workspace_edit("project", request)
    with pytest.raises(ValueError):
        workspace.execute("project", dict(title="Name", path="."), web=True)
    p2 = tools.workspace_edit("project", dict(title="Walking"))
    assert p2["project"] != p["project"]
    with pytest.raises(ValueError, match="Several"):
        tools.workspace_query("project-context", dict(project="Walking"))
