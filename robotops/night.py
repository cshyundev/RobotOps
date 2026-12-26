"""Watch an existing local audit or continue it once it is no longer running."""

import fcntl
import os
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

import psutil

from .records import (
    audit_running,
    check_html,
    checked_selection,
    load_complete,
    read_selection,
)
from .util import read


def running(out):
    for p in psutil.process_iter(["pid", "cmdline", "cwd"]):
        try:
            args = p.info["cmdline"] or []
            if "robotops.cli" not in args:
                continue
            command = args.index("robotops.cli") + 1
            if args[command] != "audit":
                continue
            root = Path(p.info["cwd"] or ".")
            if (root / args[command + 1]).resolve() == out:
                return p.pid
        except (psutil.Error, PermissionError, IndexError, OSError):
            pass
    return None


def _resume_once(out, data):
    # Keep the launch lock across exec until the writer exits. Two observers
    # can otherwise race between process enumeration and writer lock acquisition.
    with (out / ".watch.lock").open("a") as lease:
        try:
            fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return None
        header = out / "summary.json"
        latest = read(header) if header.exists() else None
        if data != latest or audit_running(out):
            return None
        print("검사가 실행 중이지 않아 저장 지점부터 재개합니다.", flush=True)
        with open(out / "audit.log", "a") as log:
            return subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "robotops.cli",
                    "audit",
                    str(out),
                    "--deep",
                    "--resume",
                ],
                pass_fds=(lease.fileno(),),
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                start_new_session=True,
                env={**os.environ, "PYTHONUNBUFFERED": "1"},
            )


def watch(out, launch=False):
    out = Path(out).resolve()
    last = None
    child = None
    while True:
        p = out / "summary.json"
        has_summary = p.exists()
        data = read(p) if has_summary else None
        if has_summary and (
            not isinstance(data, dict)
            or data.get("deep") is not True
            or type(data.get("total")) is not int
            or type(data.get("completed")) is not int
            or type(data.get("rows")) is not int
            or data["rows"] < 0
            or data["total"] < 1
            or not 0 <= data["completed"] <= data["total"]
        ):
            raise ValueError("Expected a deep audit summary")
        count = data["completed"] if data else 0
        if count != last:
            progress = data or {}
            print(
                f"검사 완료 {count} / {progress.get('total', '?')}편  ·  {progress.get('rows', 0):,}행",
                flush=True,
            )
            last = count
        active = (
            audit_running(out)
            or (child is not None and child.poll() is None)
            or running(out)
        )
        complete = data and count == data["total"]
        if not active and complete:
            info, _, _ = load_complete(out, verify_html=True)
            if launch and (out / "index.html").is_file():
                webbrowser.open((out / "index.html").as_uri())
            print("전체 디코딩 종료", info["checks"], flush=True)
            if info["without_digest"]:
                print(f"결과 해시가 없는 시연 {info['without_digest']}편", flush=True)
            return 2 if info["checks"].get("FAIL") else 0
        if not active:
            if child is not None:
                raise RuntimeError(
                    f"검사가 중단되었습니다. {out / 'audit.log'} 파일을 확인하세요."
                )
            selection = out / "selection.json"
            if not selection.is_file() or not read_selection(selection)["deep"]:
                raise ValueError(
                    "No saved deep selection. Start with robotctl audit OUT --deep --ids ID ..."
                )
            if data:
                checked_selection(out, data)
            child = _resume_once(out, data)
            if child is None:
                time.sleep(1)
                continue
        if launch and data and not complete and (out / "index.html").is_file():
            try:
                check_html(out, data)
            except (ValueError, OSError):
                # The writer replaces the HTML before publishing its summary.
                # Retry on the next checkpoint, then enforce both at completion.
                pass
            else:
                webbrowser.open((out / "index.html").as_uri())
                launch = False
        time.sleep(2 if not count else 10)
