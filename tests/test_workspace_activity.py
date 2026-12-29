"""Cross-process cancellation must leave source data and sibling releases intact."""

import json
import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest

from robotops import progress, release_storage, util, workspace


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setattr(util, "STATE", tmp_path / "state")
    monkeypatch.setenv("ROBOTOPS_HOME", str(util.STATE))
    path = tmp_path / "source.npz"
    np.savez(
        path,
        t=np.arange(50),
        reward=np.arange(50),
        left=np.zeros((50, 64, 64, 3), dtype=np.uint8),
    )
    workspace.execute("register", dict(dataset="raw", title="Raw", path=str(path)))
    for dataset in ("one", "two"):
        workspace.execute(
            "derive", dict(dataset=dataset, title=dataset, parents=["raw@r1"])
        )
    workspace.execute("materialize", dict(release="one@r1"))
    return path


def cli(action, **body):
    return json.loads(
        subprocess.check_output(
            [
                sys.executable,
                "-m",
                "robotops.cli",
                "workspace",
                action,
                "--json",
                json.dumps(body),
            ]
        )
    )


@pytest.mark.parametrize(
    "action", ["materialize", "release-export", "register", "derive", "verify"]
)
def test_cancel_from_cli(state, action, tmp_path, monkeypatch):
    source = util.sha(state)
    sibling = workspace.execute("release-info", dict(release="one@r1"))
    preserved = util.sha(sibling["path"])
    out = tmp_path / "example.zip"
    body = {
        "materialize": dict(release="two@r1"),
        "release-export": dict(release="two@r1", out=str(out)),
        "register": dict(dataset="other", title="Other", path=str(state)),
        "derive": dict(dataset="new", title="New", parents=["two@r1"]),
        "verify": dict(release="raw@r1"),
    }[action]
    reached, proceed = threading.Event(), threading.Event()
    original = progress.Task.update
    phase = "checksum" if action in {"materialize", "release-export"} else "hashing"

    def block(self, stage, **kw):
        original(self, stage, **kw)
        if stage == phase and not reached.is_set():
            reached.set()
            assert proceed.wait(15)

    monkeypatch.setattr(progress.Task, "update", block)
    with ThreadPoolExecutor(1) as pool:
        job = pool.submit(workspace.execute, action, body)
        try:
            assert reached.wait(10)
            running = cli("tasks", limit=1)["items"][0]
            assert running["action"] == action and running["cancellable"]
            assert running["phase"] == phase and running["total_bytes"] > 0
            assert str(state) not in json.dumps(running)
            # The catalog write transaction is still uncommitted here.
            assert len(workspace.execute("list", {})["release"]) == 3
            assert cli("cancel-task", id=running["id"])["status"] == "cancelling"
        finally:
            proceed.set()
        with pytest.raises(progress.Cancelled):
            job.result(timeout=10)
    info = workspace.execute("tasks", dict(id=running["id"]))["items"][0]
    assert info["status"] == "cancelled" and not info["cancellable"]
    assert len(workspace.execute("list", {})["release"]) == 3
    assert not out.exists()
    assert util.sha(state) == source and util.sha(sibling["path"]) == preserved
    assert len(list(tmp_path.rglob("*.zip"))) == 1
    assert workspace.execute("verify", dict(release="two@r1"))["status"] == "match"


def test_task_identity_survives_clock_adjustment(state, monkeypatch):
    from types import SimpleNamespace

    from robotops.activity import database

    # Emulate a long-lived viewer and a new CLI that disagree on wall time.
    original = progress.psutil.Process.create_time
    with monkeypatch.context() as patch:
        patch.setattr(progress.psutil.Process, "create_time", lambda p: original(p) + 2)
        task = progress.Task("verify", SimpleNamespace(release="raw@r1"))
        task.update("hashing", total_bytes=8)
    row = cli("tasks", id=task.id)["items"][0]
    assert row["cancellable"] and row["status"] == "running"
    assert "_owner" not in row
    assert cli("cancel-task", id=task.id)["status"] == "cancelling"
    with pytest.raises(progress.Cancelled):
        task.update("next")
    task.finish("cancelled")

    # A different owner must not be treated as live even at the same wall time.
    other = progress.Task("verify", SimpleNamespace(release="raw@r1"))
    with database() as db:
        db.execute(
            "UPDATE tasks SET details=json_set(details,'$._owner','other') WHERE id=?",
            (other.id,),
        )
    assert cli("tasks", id=other.id)["items"][0]["status"] == "interrupted"


def test_sealed_result_and_interrupted_owner(state, monkeypatch):
    from robotops.activity import database

    original = progress.Task.finish

    def finish(self, status, **kw):
        assert self.sealed
        with pytest.raises(ValueError, match="window closed"):
            workspace.execute("cancel-task", dict(id=self.id))
        original(self, status, **kw)

    monkeypatch.setattr(progress.Task, "finish", finish)
    workspace.execute("verify", dict(release="raw@r1"))
    task = cli("tasks", limit=1)["items"][0]
    assert task["verification"] == "match" and not task["cancellable"]
    with database() as db:
        db.execute("UPDATE tasks SET state='running',birth=0 WHERE id=?", (task["id"],))
    assert cli("tasks", id=task["id"])["items"][0]["status"] == "interrupted"
    with pytest.raises(ValueError):
        workspace.execute("cancel-task", dict(id="../../task"))


def test_cancel_from_browser_while_cli_exports(state, tmp_path, monkeypatch):
    pw = pytest.importorskip("playwright.sync_api")
    reached, proceed = threading.Event(), threading.Event()
    original = release_storage.checksum

    def hold(file):
        reached.set()
        assert proceed.wait(20)
        return original(file)

    monkeypatch.setattr(release_storage, "checksum", hold)
    env = dict(
        os.environ,
        ROBOTOPS_WORKSPACE=str(tmp_path / "empty"),
        ROBOTOPS_BENCH=str(tmp_path / "empty"),
    )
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
        env=env,
    )
    out = tmp_path / "copy.zip"
    try:
        url = proc.stdout.readline().strip()
        with pw.sync_playwright() as browser_api, ThreadPoolExecutor(1) as pool:
            browser = browser_api.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(5000)
            page.goto(url)
            page.wait_for_selector(".ws-item")
            job = pool.submit(
                workspace.execute,
                "release-export",
                dict(release="two@r1", out=str(out)),
            )
            try:
                assert reached.wait(8)
                page.click("#lifeAlerts")
                page.click('dialog a[href="#tasks"]')
                page.wait_for_selector(".task-row[data-status=running] progress")
                page.click('.ws-side a[href="#projects"]')
                page.wait_for_selector("#create")
                page.click("#taskLink")
                with page.expect_response("**/workspace/cancel-task"):
                    page.click(".task-row button")
            finally:
                proceed.set()
            with pytest.raises(progress.Cancelled):
                job.result(timeout=8)
            page.wait_for_selector(".task-row[data-status=cancelled]")
            assert page.locator(".ws-side a.chosen").count() == 0
            assert not out.exists()
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=10)
