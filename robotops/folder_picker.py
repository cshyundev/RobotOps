"""Local folder registration via direct selection or a reviewed chat request."""

import re
import subprocess
import sys
import time
from hashlib import sha256
from pathlib import Path
from threading import Lock

from . import workspace

_picker = Lock()


def _choose(*, project=False):
    prompt = (
        "Choose a working folder to link to a RobotOps project"
        if project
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
    try:
        result = subprocess.run(command, capture_output=True, timeout=180, check=False)
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError(
            "Folder picker unavailable. Use the CLI on the source machine."
        ) from None
    if result.returncode:
        if b"(-128)" in result.stderr or (result.returncode == 1 and not result.stderr):
            return None
        raise ValueError("Could not open a folder on the local desktop.")
    value = result.stdout.decode().removesuffix("\n")
    if not value or any(ord(c) < 32 for c in value):
        raise ValueError("Select a single folder")
    return Path(value)


def _mentioned_folder(name: str, prompt: str) -> Path:
    """Only inspect a complete location in this user turn, never a model guess."""
    name = name.rstrip("/")
    if not name or not name.isprintable() or "\\" in name:
        raise ValueError("Specify the dataset folder")
    # Accept a basename in natural language, or an explicit location. Never
    # substitute a same-named dataset when a different path was supplied.
    home = Path.home()
    root = home / "Datasets"
    prefix = r"(?:~/Datasets/|Datasets/)?" if "/" not in name else ""
    match = re.search(
        r"""(?:^|[\s'"`(“‘])("""
        + prefix
        + re.escape(name)
        + r""")/?(?:을|를|으로|로|에서|에|이?라고)?(?=$|[\s'"`)”’]|[.,!?](?:\s|$))""",
        prompt,
    )
    if not match:
        raise ValueError("Specify the full folder name")
    text = match[1]
    if text.startswith(("~/", "Datasets/")):
        path = home / text.removeprefix("~/")
    elif text.startswith("/"):
        path = Path(text)
    elif "/" not in text:
        path = root / text
    else:
        raise ValueError("Use an absolute path")
    if (
        len(path.parts) < 3
        or path in (home, root, *home.parents)
        or any(part.startswith(".") for part in text.split("/"))
        or "//" in text
    ):
        raise ValueError("Choose a specific dataset folder")
    if path.resolve(strict=True) != path:
        raise ValueError("Use the original path")
    return path


def _selection(folder):
    if not folder.is_absolute() or folder.is_symlink() or not folder.is_dir():
        raise ValueError("Choose the original dataset folder")
    folder = folder.resolve(strict=True)
    if folder in (Path(folder.anchor), Path.home().resolve()):
        raise ValueError("Choose a specific dataset folder")
    slug = re.sub("[^A-Za-z0-9_-]+", "-", folder.name).strip("_-")[:51] or "data"
    suffix = sha256(bytes(folder)).hexdigest()[:10]
    return dict(dataset=f"{slug}-{suffix}", title=folder.name[:160], path=str(folder))


def choose(*, project=False):
    if not _picker.acquire(blocking=False):
        raise ValueError("A folder registration is already in progress")
    try:
        return _choose(project=True) if project else _choose()
    finally:
        _picker.release()


def register():
    folder = choose()
    return workspace.execute("register", _selection(folder)) if folder else None


def review(name, prompt):
    """Prepare a local review without opening a chooser or publishing data."""
    selected = _selection(_mentioned_folder(name, prompt))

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
