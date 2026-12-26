"""Explicit download with verified digest and user-selected SSH dispatch."""

import os
import re
import subprocess
import uuid
from pathlib import Path

import httpx

from .jobs import load_yaml
from .util import STATE, sha


def fetch(url, digest, out):
    if not re.fullmatch("[0-9a-f]{64}", digest) or not url.startswith("https://"):
        raise ValueError("Expected HTTPS and lowercase SHA256")
    if out.exists():
        if sha(out) == digest:
            return
        raise FileExistsError(out)
    out.parent.mkdir(exist_ok=True, parents=True)
    tmp = out.with_name(out.name + "." + uuid.uuid4().hex + ".part")
    try:
        with (
            httpx.stream("GET", url, follow_redirects=True, timeout=45) as r,
            tmp.open("xb") as f,
        ):
            r.raise_for_status()
            if r.url.scheme != "https":
                raise ValueError("Insecure redirect")
            for b in r.iter_bytes():
                f.write(b)
        if sha(tmp) != digest:
            raise ValueError("Checksum mismatch")
        os.link(tmp, out)
    finally:
        tmp.unlink(missing_ok=True)


def remote(host, file):
    if not re.fullmatch(r"[A-Za-z0-9][a-zA-Z0-9_.@-]*", host):
        raise ValueError("Use an SSH config alias")
    spec = load_yaml(file)
    if any(step["task"] not in ("audit", "infer") for step in spec["steps"]):
        raise ValueError("Remote supports audit and infer jobs")
    root = Path(__file__).resolve().parent.parent
    folder = "robotops-runs/" + uuid.uuid4().hex
    dst = STATE / "remote" / folder.split("/")[-1]
    dst.mkdir(exist_ok=True, parents=True)
    ssh = ["ssh", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes", host]
    rsh = "ssh -oBatchMode=yes -oStrictHostKeyChecking=yes"

    def call(*args):
        subprocess.run(args, check=True)

    call(*ssh, "mkdir -p " + folder)
    call(
        "rsync",
        "-a",
        "-e",
        rsh,
        "--exclude=__pycache__",
        str(root / "robotops"),
        str(root / "pyproject.toml"),
        str(root / "uv.lock"),
        host + ":" + folder + "/",
    )
    call(
        "rsync",
        "-a",
        "-e",
        rsh,
        str(file.resolve()),
        host + ":" + folder + "/config.yaml",
    )
    try:
        call(
            *ssh,
            "cd "
            + folder
            + " && export ROBOTOPS_HOME=$PWD/state && uv sync --frozen --extra models && .venv/bin/robotctl submit config.yaml --queue-only && .venv/bin/robotctl worker && .venv/bin/robotctl status",
        )
    finally:
        call(
            "rsync",
            "-a",
            "-e",
            rsh,
            host + ":" + folder + "/state/jobs/",
            str(dst) + "/",
        )
    from .util import read

    states = [read(x) for x in dst.glob("*/state.json")]
    if len(states) != 1 or states[0]["status"] != "completed":
        raise RuntimeError(str(dst))
    print(dst)
