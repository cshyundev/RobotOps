"""Check bootstrap selection without resolving packages or touching user's state."""

import os
import shutil
import subprocess
from pathlib import Path


def test_portable_launcher(tmp_path):
    root = tmp_path / "project with spaces"
    root.mkdir()
    script = root / "robotctl"
    shutil.copy2(Path(__file__).resolve().parents[1] / "robotctl", script)
    (root / "uv.lock").write_text("lock one")
    (root / "pyproject.toml").write_text("metadata")
    link = tmp_path / "run"
    link.symlink_to("project with spaces/robotctl")
    uv = tmp_path / "uv"
    uv.write_text("""#!/bin/sh
set -eu
printf '%s\\n' "$*" >> "$LOG"
mkdir -p "$UV_PROJECT_ENVIRONMENT/bin"
printf '#!/bin/sh\\nprintf "%%s\\\\n" "$PWD" "$@"\\n' > "$UV_PROJECT_ENVIRONMENT/bin/python"
chmod +x "$UV_PROJECT_ENVIRONMENT/bin/python"
ln -sf python "$UV_PROJECT_ENVIRONMENT/bin/robotctl"
""")
    uv.chmod(0o755)
    log = tmp_path / "calls"
    env = dict(
        os.environ,
        HOME=str(tmp_path),
        PATH=str(tmp_path) + ":" + os.environ["PATH"],
        LOG=str(log),
        ROBOTOPS_MODELS="auto",
    )

    def run(cmd):
        r = subprocess.run(
            [str(link), cmd, "arg with spaces"],
            cwd=tmp_path,
            env=env,
            text=True,
            capture_output=True,
            check=True,
        )
        assert r.stdout.splitlines() == [
            str(tmp_path.resolve()),
            "-m",
            "robotops.cli",
            cmd,
            "arg with spaces",
        ]
        return log.read_text().splitlines()

    assert "--extra" not in run("demo")[0]
    assert len(run("view")) == 1
    assert "--extra models" in run("submit")[-1]
    assert len(run("catalog")) == 2
    (root / "uv.lock").write_text("lock two")
    assert len(run("catalog")) == 3
    env["ROBOTOPS_MODELS"] = "0"
    assert len(run("plan")) == 3
