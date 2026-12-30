"""Register a folder chosen directly on the controller's graphical desktop."""

import re
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from threading import Lock

from . import workspace

_picker = Lock()


def _choose():
    prompt = "Select a dataset folder to register and index in RobotOps"
    if sys.platform == "darwin":
        command = [
            "/usr/bin/osascript",
            "-e",
            f'POSIX path of (choose folder with prompt "{prompt}")',
        ]
    else:
        command = [
            "/usr/bin/zenity",
            "--file-selection",
            "--directory",
            "--title",
            prompt,
        ]
    try:
        result = subprocess.run(command, capture_output=True, timeout=180, check=False)
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError(
            "Folder picker unavailable. Use workspace register on the source machine."
        ) from None
    if result.returncode:
        if b"(-128)" in result.stderr or (result.returncode == 1 and not result.stderr):
            return None
        raise ValueError("Could not open a folder on the local desktop.")
    value = result.stdout.decode().removesuffix("\n")
    if not value or any(ord(c) < 32 for c in value):
        raise ValueError("Select a single dataset folder")
    return Path(value)


def register():
    if not _picker.acquire(blocking=False):
        raise ValueError("A folder registration is already in progress")
    try:
        folder = _choose()
        if folder is None:
            return None
        if not folder.is_absolute() or folder.is_symlink() or not folder.is_dir():
            raise ValueError("Choose the original dataset folder")
        folder = folder.resolve(strict=True)
        if folder in (Path(folder.anchor), Path.home().resolve()):
            raise ValueError("Choose a specific dataset folder")
        slug = re.sub("[^A-Za-z0-9_-]+", "-", folder.name).strip("_-")[:51] or "data"
        suffix = sha256(bytes(folder)).hexdigest()[:10]
        return workspace.execute(
            "register",
            dict(dataset=f"{slug}-{suffix}", title=folder.name[:160], path=str(folder)),
        )
    finally:
        _picker.release()
