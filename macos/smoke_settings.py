"""Check the signed app's offline reference, CLI and MCP using disposable state."""

import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument("--models", action="store_true", help="Verify local weights")
    args = parser.parse_args()
    app = args.app.resolve(strict=True)
    verify = ["codesign", "--verify", "--deep", "--strict", app]
    subprocess.run(verify, check=True)
    with tempfile.TemporaryDirectory(prefix="RobotOps QA ") as scratch:
        root = Path(scratch).resolve()
        env = dict(
            os.environ,
            HF_HUB_OFFLINE="1",
            TRANSFORMERS_OFFLINE="1",
            PATH="/usr/bin:/bin",
        )
        for key in ("HOME", "REPORTS", "WORKSPACE", "BENCH", "ARTIFACTS"):
            env["ROBOTOPS_" + key] = str(root / key)
        python = app / "Contents/Resources/runtime/bin/python3.12"

        def read(*args):
            return json.loads(
                subprocess.check_output(
                    [python, "-I", "-B", *args],
                    cwd=root,
                    env=env,
                    timeout=120,
                    text=True,
                )
            )

        def settings(action):
            return read(
                "-c",
                "import json,sys; from robotops.local_settings import execute; print(json.dumps(execute(sys.argv[1],{})))",
                action,
            )

        cli = ["-m", "robotops.cli"]
        docs = settings("docs")
        commands = read(*cli, "commands")
        if docs["version"] != commands["version"] or [
            c["name"] for c in docs["commands"]
        ] != [c["name"] for c in commands["commands"]]:
            raise RuntimeError("CLI and Docs differ")
        connection = settings("connection")["mcpServers"]["robotops"]
        if (
            not python.samefile(connection["command"])
            or connection["env"]["ROBOTOPS_HOME"] != env["ROBOTOPS_HOME"]
        ):
            raise RuntimeError("Incorrect MCP connection")
        names = {t["name"] for t in settings("mcp")}
        probe = subprocess.check_output(
            [connection["command"], *connection["args"], "--probe"],
            env={**env, **connection["env"]},
            cwd=root,
            timeout=60,
            text=True,
        )
        if names != set(json.loads(probe)["tools"]):
            raise RuntimeError("MCP and Docs differ")
        inventory = settings("models")
        if inventory["missing"] or inventory != read(*cli, "models", "--json"):
            raise RuntimeError("Model inventory mismatch")
        if args.models and not all(row["valid"] for row in settings("verify").values()):
            raise RuntimeError("A local model could not be verified")
        print(
            "PASS Settings",
            len(docs["commands"]),
            "commands,",
            len(names),
            "MCP tools,",
            len(inventory["models"]),
            "models",
        )
    subprocess.run(verify, check=True)


if __name__ == "__main__":
    main()
