import json
import os
import subprocess
import sys
from pathlib import Path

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


def test_desktop_project_lifecycle(tmp_path, run):
    """Use the real loopback transport and replace only the OS folder dialog."""
    from urllib.parse import urlsplit

    playwright = pytest.importorskip("playwright.sync_api")
    folder = tmp_path / "robot_vision"
    extra = tmp_path / "other"
    moved = tmp_path / "new"
    for path in (folder, extra, moved):
        path.mkdir()
    script = """
import sys
from pathlib import Path
from robotops import folder_picker, viewer
choices = iter(Path(arg) for arg in sys.argv[1:])
folder_picker._choose = lambda *,project: next(choices) if project else None
viewer.serve(port=0, launch=False, workspace=True)
"""
    env = dict(
        os.environ,
        ROBOTOPS_HOME=str(util.STATE),
        ROBOTOPS_WORKSPACE=str(tmp_path / "empty"),
        ROBOTOPS_BENCH=str(tmp_path / "empty"),
        ROBOTOPS_REPORTS=str(tmp_path / "reports"),
    )
    env["PYTHONPATH"] = str(Path(workspace.__file__).resolve().parents[1])
    server = subprocess.Popen(
        [sys.executable, "-c", script, folder, extra, moved],
        text=True,
        stdout=subprocess.PIPE,
        env=env,
    )
    try:
        url = server.stdout.readline().strip()
        assert url.endswith("/workspace")
        with playwright.sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(5000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url + "#projects")
            headers = {
                "Origin": "http://" + urlsplit(url).netloc,
                "X-RobotOps-Workspace": "1",
            }
            endpoint = url + "/local/project-pick"
            assert (
                page.request.post(
                    endpoint, headers=headers, data=dict(path=str(folder))
                ).status
                == 422
            )
            assert (
                page.request.post(
                    endpoint,
                    headers={**headers, "X-RobotOps-Machine": "remote"},
                    data={},
                ).status
                == 403
            )
            click = page.click
            expect = playwright.expect
            click("#create")
            click("#chooseProjectFolder")
            expect(page.locator("#name")).to_have_value("Robot Vision")
            assert not run("list")
            page.fill("#name", "Vision Lab")
            page.press("#name", "Enter")
            click("#projectSettings")
            key = run("context", "--path", folder)["project"]
            click("#attachFolder")
            expect(page.locator(".project-folders")).to_contain_text(str(extra))
            click("#moveFolder1")
            expect(page.locator(".project-folders")).to_contain_text(str(moved))
            click("#unlinkFolder1")
            click("#confirm")
            expect(page.locator("#renameProject")).to_be_visible()
            assert run("context", "--project", "Vision Lab")["folders"] == [str(folder)]
            click("#renameProject")
            page.fill("#name", "Tracking")
            click("#confirm")
            expect(page.locator(".ws-path strong")).to_have_text("Tracking")
            click("#projectSettings")
            click("#archiveProject")
            click("#confirm")
            expect(page.locator("#toggleArchived")).to_be_visible()
            assert not run("list")
            click("#toggleArchived")
            click("#directoryRows a")
            click("#projectSettings")
            click("#archiveProject")
            expect(page.locator(".ws-dialog")).not_to_be_visible()
            assert run("list") == [dict(title="Tracking", project=key, archived=False)]
            click('.ws-path a[href="#projects"]')
            expect(page.locator("#directoryRows")).to_contain_text("Tracking")
            assert key not in page.locator(".ws-body").inner_text()
            assert not errors
            browser.close()
    finally:
        server.terminate()
        server.wait(timeout=10)
    for path in (folder, extra, moved):
        assert not list(path.iterdir())
