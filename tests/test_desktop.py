import os
import subprocess
import sys

import httpx
import pytest


@pytest.mark.parametrize("args", [["library"], ["open", "file.npz"]])
def test_desktop_rejects_standalone_modes(args):
    result = subprocess.run(
        [sys.executable, "-B", "-m", "robotops.desktop", *args],
        input="",
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode != 0
    assert "Expected workspace" in result.stdout


def test_desktop_starts_workspace_and_stops_with_parent(tmp_path):
    state = tmp_path / "state"
    proc = subprocess.Popen(
        [sys.executable, "-B", "-m", "robotops.desktop", "workspace"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        env=dict(
            os.environ,
            ROBOTOPS_HOME=str(state),
            ROBOTOPS_WORKSPACE=str(tmp_path / "empty"),
            ROBOTOPS_BENCH=str(tmp_path / "empty"),
        ),
    )
    try:
        url = proc.stdout.readline().strip()
        assert url.startswith("http://127.0.0.1:")
        with httpx.Client(base_url=url, trust_env=False) as client:
            response = client.get("/workspace")
            assert response.status_code == 200 and "workspace.js" in response.text
        assert not (state / "sources.json").exists()
        proc.stdin.close()
        proc.wait(timeout=8)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
