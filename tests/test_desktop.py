import os
import subprocess
import sys

import httpx
import numpy as np
import pytest

from robotops import desktop


def test_library_uses_live_catalog():
    assert desktop.selection("library") is None
    assert desktop.selection("workspace") is None
    with pytest.raises(ValueError, match="Unknown desktop"):
        desktop.selection("demo")


def test_desktop_opens_only_selected_data(tmp_path):
    with pytest.raises(ValueError, match="No supported"):
        desktop.selection("open", tmp_path)
    clip = tmp_path / "a 녹화.npz"
    np.savez(clip, t=np.arange(3), pos=np.zeros((3, 3)))
    other = tmp_path / "b.npz"
    np.savez(other, t=np.arange(4))
    left = desktop.selection("open", clip)
    right = desktop.selection("open", other)
    assert not left.keys() & right.keys()
    assert len(desktop.selection("open", tmp_path)) == 2
    state = tmp_path / "state"
    proc = subprocess.Popen(
        [sys.executable, "-B", "-m", "robotops.desktop", "open", str(clip)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        env=dict(os.environ, ROBOTOPS_HOME=str(state)),
    )
    try:
        url = proc.stdout.readline().strip()
        assert url.startswith("http://127.0.0.1:")
        with httpx.Client(base_url=url, trust_env=False) as client:
            assert [r["id"] for r in client.get("/catalog").json()] == list(left)
            assert client.get("/episode", params={"id": next(iter(left))}).json()[
                "t"
            ] == [0, 1, 2]
        assert not (state / "sources.json").exists()
        proc.stdin.close()
        proc.wait(timeout=8)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
