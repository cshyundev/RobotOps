"""Session boundary checks against a disposable workstation, without a GPU."""

import os
import subprocess
import sys

import httpx
import pytest


@pytest.fixture
def viewer(tmp_path):
    env = dict(os.environ)
    for key in ("HOME", "WORKSPACE", "ARTIFACTS", "REPORTS", "BENCH"):
        env["ROBOTOPS_" + key] = str(tmp_path / key)
    process = subprocess.Popen(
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
        env=env,
    )
    try:
        with httpx.Client(trust_env=False, timeout=5) as client:
            url = httpx.URL(process.stdout.readline().strip())
            assert url.path.startswith("/s/") and url.path.endswith("/workspace")
            origin = str(url.copy_with(path="/")).rstrip("/")
            yield client, str(url), origin
    finally:
        process.terminate()
        process.wait(timeout=6)


def test_private_viewer_entry(viewer):
    client, url, origin = viewer
    r = client.get(url)
    assert r.status_code == 200
    assert r.headers["referrer-policy"] == "no-referrer"
    assert r.headers["cache-control"] == "no-store"
    assert client.get(origin + "/workspace").status_code == 403
    assert client.get(origin + "/catalog").status_code == 403
    assert client.get(url, headers={"Host": "example.invalid"}).status_code == 403
    assert client.get(url, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    other = url.replace("/s/", "/s/expired-")
    assert client.get(other).status_code == 403


def test_machine_actions_require_session_and_origin(viewer):
    client, url, origin = viewer
    headers = {"Origin": origin, "X-RobotOps-Workspace": "1"}
    path = "/machine/list"
    assert (
        client.post(origin + "/workspace" + path, headers=headers, json={}).status_code
        == 403
    )
    assert client.post(url + path, headers=headers, json={}).json() == {"items": []}
    assert (
        client.post(
            url + path, headers={**headers, "Origin": "null"}, json={}
        ).status_code
        == 403
    )
    assert client.post(url + path, headers=headers, json=[]).status_code == 422
    assert client.post(url + path, headers=headers, content="{}").status_code == 403
    assert (
        client.post(
            url + path, headers=headers, json={"extra": "x" * 4194304}
        ).status_code
        == 413
    )
    assert (
        client.post(url + "/machine/serve", headers=headers, json={}).status_code == 422
    )
    for route, machine in [("/list", ""), (path, "gpu")]:
        assert (
            client.post(
                url + route, headers={**headers, "X-RobotOps-Machine": machine}, json={}
            ).status_code
            == 403
        )


def test_live_browser_boundary(viewer):
    client, url, origin = viewer
    base = url.removesuffix("workspace") + "live/"
    headers = {"Origin": origin, "X-RobotOps-Workspace": "1"}
    payload = {"tab": "a" * 32}
    assert client.post(base + "leave", json=payload, headers=headers).status_code == 200
    for more in [
        {"Origin": "null"},
        {"X-RobotOps-Workspace": "0"},
        {"X-RobotOps-Machine": "peer"},
    ]:
        assert (
            client.post(
                base + "leave", json=payload, headers=headers | more
            ).status_code
            == 403
        )
    assert client.post(base + "seek", json=payload, headers=headers).status_code == 403
    assert (
        client.post(
            base + "poll", json=payload | {"action": "play"}, headers=headers
        ).status_code
        == 422
    )
