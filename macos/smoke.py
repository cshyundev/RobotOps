"""Exercise a built app on a logged-in Mac, using only the bundled runtime."""

import argparse
import json
import os
import plistlib
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit


def check(app):
    contents = app / "Contents"
    bundled = contents / "Resources/runtime/bin/python3.12"
    version = plistlib.loads((contents / "Info.plist").read_bytes())[
        "CFBundleShortVersionString"
    ]
    subprocess.run(["codesign", "--verify", "--deep", "--strict", app], check=True)
    with tempfile.TemporaryDirectory(prefix="RobotOps test ") as scratch:
        root = Path(scratch)
        env = dict(os.environ, PATH="/usr/bin:/bin")
        for key in ("HOME", "REPORTS", "WORKSPACE", "BENCH", "ARTIFACTS"):
            env["ROBOTOPS_" + key] = str(root / key)
        # Exercise direct CLI use without the Swift launcher's environment.
        env.pop("PYTHONDONTWRITEBYTECODE", None)
        cli = [bundled, "-I", "-B", "-m", "robotops.cli"]
        options = dict(env=env, cwd=root, text=True, timeout=90)
        if (
            subprocess.check_output([*cli, "--version"], **options).strip()
            != "RobotOps " + version
        ):
            raise RuntimeError("App and backend versions differ")
        check_result = json.loads(
            subprocess.check_output([*cli, "selftest"], **options)
        )
        if not check_result.get("ok"):
            raise RuntimeError("Bundled CLI selftest failed")
        subprocess.run(["codesign", "--verify", "--deep", "--strict", app], check=True)
        print(f"PASS {version} nested CLI preserved signature")
        project = root / "QA recording"
        subprocess.run(
            [*cli, "selftest", "--export-project", project], check=True, **options
        )
        subprocess.run(
            [
                *cli,
                "workspace",
                "register",
                "--json",
                json.dumps(
                    dict(
                        dataset="puck",
                        title="Puck",
                        path=str(project / "puck.npz"),
                    )
                ),
            ],
            check=True,
            **options,
        )
        output = subprocess.check_output(
            [contents / "MacOS/RobotOps", "--smoke-test"], **options
        )
        lines = [
            line.split() for line in output.splitlines() if line.startswith("PASS ")
        ]
        if [line[1] for line in lines] != ["workspace"]:
            raise RuntimeError("Workspace navigation or settings check failed")
        for _, mode, url in lines:
            endpoint = urlsplit(url)
            if endpoint.hostname != "127.0.0.1" or not endpoint.port:
                raise RuntimeError("Invalid loopback endpoint")
            deadline = time.monotonic() + 5
            while True:
                try:
                    with socket.create_connection(
                        (endpoint.hostname, endpoint.port), timeout=1
                    ):
                        pass
                except ConnectionRefusedError:
                    break
                except ConnectionResetError:
                    # A connection can race shutdown. Still require a refusal.
                    pass
                if time.monotonic() > deadline:
                    raise RuntimeError(f"Orphaned server on port {endpoint.port}")
                time.sleep(0.1)
            print(f"PASS {version} {mode} rendered and stopped")
    subprocess.run(["codesign", "--verify", "--deep", "--strict", app], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    check(parser.parse_args().app.resolve(strict=True))
