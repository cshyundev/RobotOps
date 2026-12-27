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
    _digest,
    audit_running,
    check_html,
    checked_selection,
    load_complete,
    read_selection,
)
from .report_ui import text as ui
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
        from .report import prepare_audit

        selection = read_selection(out / "selection.json")
        if not selection["deep"]:
            raise ValueError("Expected a saved deep selection")
        if data:
            checked_selection(out, data)
        token = _digest(selection)
        # Reject missing sources before concurrent observers each launch a child.
        # Pin the same selection in the child after it acquires the writer lock.
        prepare_audit(out, None, True, True, token)
        if audit_running(out) or (read(header) if header.exists() else None) != data:
            return None
        print(
            ui(
                "Audit is idle. Resuming from the checkpoint.",
                "검사가 실행 중이지 않아 저장 지점부터 재개합니다.",
            ),
            flush=True,
        )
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
                    "--selection-sha256",
                    token,
                ],
                pass_fds=(lease.fileno(),),
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                start_new_session=True,
                env={**os.environ, "PYTHONUNBUFFERED": "1"},
            )


def _checkpoint(out):
    try:
        data = read(out / "summary.json")
    except FileNotFoundError:
        return None
    if (
        not isinstance(data, dict)
        or type(data.get("deep")) is not bool
        or type(data.get("total")) is not int
        or type(data.get("completed")) is not int
        or type(data.get("rows")) is not int
        or data["rows"] < 0
        or data["total"] < 1
        or not 0 <= data["completed"] <= data["total"]
        or not isinstance(data.get("checks"), dict)
        or any(
            key not in ("PASS", "SKIP", "WARN", "FAIL") or type(n) is not int or n < 0
            for key, n in data["checks"].items()
        )
    ):
        raise ValueError("Invalid audit summary")
    return data


def snapshot(out):
    """One read-only checkpoint. Never start or resume a scan, even on interruption."""
    out = Path(out).resolve()
    busy = audit_running(out)
    data = _checkpoint(out)
    if data is None:
        selection = out / "selection.json"
        stored = read_selection(selection) if selection.is_file() else None
        if not stored and not busy and not audit_running(out):
            raise ValueError(f"No saved audit in {out}")
        status = dict(
            deep=stored["deep"] if stored else None,
            total=len(stored["ids"]) if stored else None,
            completed=0,
            rows=0,
            checks={},
        )
    else:
        checked_selection(out, data)
        status = {k: data[k] for k in ("deep", "total", "completed", "rows", "checks")}
    status.update(verified=False, html_verified=False)
    if busy or audit_running(out):
        return dict(state="running", **status)
    if status["completed"] != status["total"]:
        return dict(state="incomplete", **status)
    info, _, _ = load_complete(out, verify_html=True)
    total = info.pop("episodes")
    return dict(state="complete", total=total, completed=total, verified=True, **info)


def watch(out, launch=False):
    out = Path(out).resolve()
    last = None
    child = None
    while True:
        data = _checkpoint(out)
        if data is not None and not data["deep"]:
            raise ValueError(
                "Expected a deep audit summary. Use --once to inspect a basic audit"
            )
        count = data["completed"] if data else 0
        if count != last:
            progress = data or {}
            print(
                f"{ui('Audit complete', '검사 완료')} {count} / {progress.get('total', '?')}{ui(' recordings  ·', '편  ·')}  {progress.get('rows', 0):,}{ui(' rows', '행')}",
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
            print(
                ui("Full decode finished", "전체 디코딩 종료"),
                info["checks"],
                flush=True,
            )
            if info["without_digest"]:
                print(
                    f"{ui('Missing result hashes for', '결과 해시가 없는 시연')} {info['without_digest']}{ui(' recordings', '편')}",
                    flush=True,
                )
            return 2 if info["checks"].get("FAIL") else 0
        if not active:
            if child is not None:
                raise RuntimeError(
                    f"{ui('Audit interrupted.', '검사가 중단되었습니다.')} {out / 'audit.log'} {ui('Check the file.', '파일을 확인하세요.')}"
                )
            selection = out / "selection.json"
            if not selection.is_file():
                raise ValueError(
                    "No saved deep selection. Start with robotctl audit OUT --deep --ids ID ..."
                )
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
