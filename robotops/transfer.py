"""Explicit download with verified digest and user-selected SSH dispatch."""

import os
import re
import shlex
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

import httpx
import yaml

from .jobs import load_yaml
from .ssh_transport import ssh_args, validate_host
from .util import STATE, read, sha


def _https(url):
    try:
        parsed = httpx.URL(url)
    except httpx.InvalidURL as ex:
        raise ValueError("Invalid download URL") from ex
    if parsed.scheme != "https" or not parsed.host or parsed.userinfo:
        raise ValueError("Use an HTTPS URL without embedded credentials")
    return parsed


def fetch(url, digest, out):
    current = _https(url)
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("Expected lowercase SHA256")
    if out.exists():
        if sha(out) == digest:
            return
        raise FileExistsError(out)
    out.parent.mkdir(exist_ok=True, parents=True)
    tmp = out.with_name(out.name + "." + uuid.uuid4().hex + ".part")
    try:
        for _ in range(6):
            with httpx.stream(
                "GET", str(current), follow_redirects=False, timeout=45
            ) as r:
                if r.has_redirect_location:
                    current = _https(current.join(r.headers["location"]))
                    continue
                r.raise_for_status()
                _https(r.url)
                with tmp.open("xb") as f:
                    for b in r.iter_bytes():
                        f.write(b)
                break
        else:
            raise ValueError("Too many redirects")
        if sha(tmp) != digest:
            raise ValueError("Checksum mismatch")
        os.link(tmp, out)
    except (httpx.HTTPError, httpx.InvalidURL) as ex:
        status = (
            ex.response.status_code
            if isinstance(ex, httpx.HTTPStatusError)
            else type(ex).__name__
        )
        raise RuntimeError(f"Download failed ({status})") from ex
    finally:
        tmp.unlink(missing_ok=True)


def _sources(root):
    if not (root / "uv.lock").is_file() or not (root / "pyproject.toml").is_file():
        raise ValueError("Remote dispatch requires a source checkout with uv.lock")
    from .evidence import NOTICES

    package = root / "robotops"
    required = (*NOTICES, "video/backend.py", "video/pyproject.toml")
    paths = [
        root / "pyproject.toml",
        root / "uv.lock",
        *(root / name for name in required),
        *package.glob("*.py"),
        *(package / "web").glob("*"),
    ]
    files = sorted(
        p.relative_to(root)
        for p in paths
        if not p.is_symlink()
        and p.is_file()
        and not p.name.startswith(".")
        and (
            p.name in NOTICES
            or p.suffix in {".py", ".toml", ".lock", ".css", ".js", ".html", ".txt"}
        )
        and p.resolve().is_relative_to(root)
    )
    if any(Path(name) not in files for name in required):
        raise ValueError(
            "Missing RobotOps notices or video build files for remote dispatch"
        )
    return files


def remote(host, file, *, dry_run=False):
    validate_host(host)
    spec = load_yaml(file)
    if any(step["task"] not in ("audit", "infer") for step in spec["steps"]):
        raise ValueError("Remote supports audit and infer jobs")
    root = Path(__file__).resolve().parent.parent
    paths = _sources(root)
    if dry_run:
        return dict(
            host=host,
            files=[str(p) for p in paths] + ["config.yaml"],
            steps=spec["steps"],
            connected=False,
        )
    folder = "robotops-runs/" + uuid.uuid4().hex
    dst = STATE / "remote" / folder.split("/")[-1]
    dst.mkdir(mode=0o700, parents=True)
    ssh = [*ssh_args(), host]
    rsh = shlex.join(ssh_args())

    def call(*args):
        try:
            subprocess.run(args, check=True)
        except subprocess.CalledProcessError as ex:
            raise RuntimeError(f"{args[0]} exited {ex.returncode} for {folder}") from ex

    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        for rel in paths:
            target = stage / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(root / rel, target)
        (stage / "config.yaml").write_text(
            yaml.safe_dump(spec, allow_unicode=True), encoding="utf-8"
        )
        call(*ssh, "umask 077 && mkdir -p robotops-runs && mkdir " + folder)
        call("rsync", "-a", "-e", rsh, str(stage) + "/", host + ":" + folder + "/")
    run_error = None
    try:
        call(
            *ssh,
            "umask 077 && cd "
            + folder
            + " && export ROBOTOPS_HOME=$PWD/state && uv sync --frozen --extra models "
            + "&& job=$(.venv/bin/robotctl submit config.yaml --queue-only) "
            + '&& .venv/bin/robotctl worker --id "$job" && .venv/bin/robotctl status "$job"',
        )
    except (RuntimeError, OSError) as ex:
        run_error = ex
    try:
        call(
            "rsync",
            "-rt",
            "-e",
            rsh,
            host + ":" + folder + "/state/jobs/",
            str(dst) + "/",
        )
    except (RuntimeError, OSError) as ex:
        if run_error:
            raise RuntimeError(
                f"{run_error}. Result retrieval also failed: {ex}"
            ) from run_error
        raise
    if run_error:
        raise RuntimeError(f"{run_error}. Retrieved logs in {dst}") from run_error
    states = [read(x) for x in dst.glob("*/state.json")]
    if len(states) != 1 or states[0]["status"] != "completed":
        raise RuntimeError(f"Remote job did not complete. Inspect {dst}")
    return dst
