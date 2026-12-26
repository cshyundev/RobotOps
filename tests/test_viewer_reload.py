import io
import os
import subprocess
import sys
from pathlib import Path

import httpx
import numpy as np
from PIL import Image

from robotops.util import write


def test_live_changes_are_not_mixed_with_previous_frames(tmp_path):
    state = tmp_path / "state"
    env = dict(
        os.environ,
        PYTHONPATH=str(Path(__file__).resolve().parents[1]),
        ROBOTOPS_HOME=str(state),
        ROBOTOPS_WORKSPACE=str(tmp_path / "none"),
        ROBOTOPS_BENCH=str(tmp_path / "none"),
    )

    def clip(name, v):
        path = tmp_path / name
        np.savez(
            path,
            t=np.arange(3),
            x=np.full(3, v),
            rgb=np.full((3, 12, 12, 3), v, np.uint8),
        )
        return path

    path = clip("original.npz", 0)
    write(state / "sources.json", {"item": str(path)})
    p = subprocess.Popen(
        [sys.executable, "-u", "-m", "robotops.cli", "view", "--no-open"],
        cwd=tmp_path,
        env=env,
        text=True,
        stdout=subprocess.PIPE,
    )
    try:
        base = p.stdout.readline().strip()
        with httpx.Client(base_url=base, trust_env=False) as c:

            def meta():
                return c.get("episode?id=item").raise_for_status().json()

            def image():
                response = c.get("frame?id=item&cam=rgb&i=0").raise_for_status()
                return Image.open(io.BytesIO(response.content)).getpixel((0, 0))

            assert image() == (0, 0, 0)
            old = meta()
            st = path.stat()
            clip(path.name, 110)
            os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
            assert meta()["signals"]["x"][0] == [110]
            assert image() == (110, 110, 110)
            assert (
                c.get("frame?id=item&cam=rgb&i=0&rev=" + old["revision"]).status_code
                == 409
            )
            rev = meta()["revision"]
            clip(path.name, 150)
            assert c.get("frame?id=item&cam=rgb&i=1&rev=" + rev).status_code == 409
            assert (
                c.get(
                    "region?id=item&cam=rgb&i=1&rev=" + rev,
                    headers={"X-RobotOps-Preview": "1"},
                ).status_code
                == 409
            )
            moved = clip("new.npz", 230)
            write(state / "sources.json", {"item": str(moved), "extra": str(path)})
            assert {row["id"] for row in c.get("catalog").json()} == {"item", "extra"}
            assert meta()["title"] == "new.npz"
            assert image() == (230, 230, 230)
            write(state / "sources.json", {})
            assert not c.get("catalog").json()
            assert c.get("frame?id=item&cam=rgb&i=0").status_code != 200
    finally:
        p.terminate()
        p.wait(timeout=4)
