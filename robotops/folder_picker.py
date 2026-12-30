"""Register a folder chosen directly on the controller's graphical desktop."""

import re
import subprocess
import sys
import time
from hashlib import sha256
from pathlib import Path
from threading import Lock

from . import workspace

_picker = Lock()


def _choose(initial=None, *, review=False):
    prompt = (
        "Allow RobotOps to inspect this folder for registration? Counts and size go to Codex. Registration requires approval."
        if review
        else "Select a dataset folder to register and index in RobotOps"
    )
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
    if initial:
        if sys.platform == "darwin":
            command = [
                command[0],
                "-e",
                "on run argv\nreturn POSIX path of (choose folder with prompt (item 1 of argv) default location (POSIX file (item 2 of argv) as alias))\nend run",
                prompt,
                str(initial),
            ]
        else:
            command.append("--filename=" + str(initial) + "/")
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


def _selection(hint=None):
    if not _picker.acquire(blocking=False):
        raise ValueError("A folder registration is already in progress")
    try:
        if hint is None:
            folder = _choose()
        else:
            root = Path.home() / "Datasets"
            initial = None
            if root.is_dir() and root.resolve() == root:
                initial = root
                if hint and not hint.startswith(".") and Path(hint).name == hint:
                    child = root / hint
                    if not child.is_symlink() and child.is_dir():
                        initial = child
            folder = _choose(initial, review=True)
        if folder is None:
            return None
        if not folder.is_absolute() or folder.is_symlink() or not folder.is_dir():
            raise ValueError("Choose the original dataset folder")
        folder = folder.resolve(strict=True)
        if folder in (Path(folder.anchor), Path.home().resolve()):
            raise ValueError("Choose a specific dataset folder")
        slug = re.sub("[^A-Za-z0-9_-]+", "-", folder.name).strip("_-")[:51] or "data"
        suffix = sha256(bytes(folder)).hexdigest()[:10]
        return dict(
            dataset=f"{slug}-{suffix}", title=folder.name[:160], path=str(folder)
        )
    finally:
        _picker.release()


def register():
    selected = _selection()
    return workspace.execute("register", selected) if selected else None


def review(hint):
    """The OS chooser is the grant. A suggested basename alone grants nothing."""
    selected = _selection(hint)
    if not selected:
        return None

    def existing(store):
        for source in store.all("source"):
            if source.get("path") == selected["path"]:
                return store.get("dataset", source["dataset"])["release"]

    if ref := workspace.transact(existing, seal=False):
        return dict(existing=ref)
    plan = workspace.execute("op-plan", dict(operation="register", request=selected))
    return plan


class Reviews:
    """Keep local path plans private to this viewer instance and out of model calls."""

    def __init__(self):
        self.plans = {}
        self.lock = Lock()

    def offer(self, plan):
        with self.lock:
            self.plans = {
                k: v for k, v in self.plans.items() if v["expires"] > time.time()
            }
            if len(self.plans) >= 128:
                raise ValueError("Too many pending reviews")
            self.plans[plan["plan"]] = plan
        return {key: plan[key] for key in ("plan", "request", "estimate")}

    def submit(self, body):
        from .workspace_schema import CancelTask

        key = CancelTask.model_validate(body).id
        with self.lock:
            plan = self.plans.get(key)
            if not plan or plan["expires"] <= time.time():
                raise ValueError("Folder review expired. Request it again.")
        # The owner atomically claims this exact plan, deduplicates retries
        # and checks the source fingerprint again before publishing.
        return workspace.execute("op-submit", dict(plan=key, confirm=plan["confirm"]))
