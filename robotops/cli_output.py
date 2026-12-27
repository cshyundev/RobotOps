"""Shared terminal output and re-entry commands."""

import json
import shlex
import sys
from pathlib import Path


def command(*args):
    # The source launcher preserves cwd. It may not be on the user's PATH.
    if Path(sys.argv[0]).name == "cli.py":
        launcher = Path(__file__).resolve().parents[1] / "robotctl"
        if launcher.is_file():
            return shlex.join([str(launcher), *args])
        return shlex.join([sys.executable, "-m", "robotops.cli", *args])
    return shlex.join([sys.argv[0], *args])


def show(x):
    print(json.dumps(x, ensure_ascii=False, default=str, indent=2))
