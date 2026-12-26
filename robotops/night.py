"""Watch an existing local audit or continue it once it is no longer running."""

import json
import os
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

import psutil


def running(out):
    for p in psutil.process_iter(["pid", "cmdline", "cwd"]):
        try:
            args = p.info["cmdline"] or []
            if "audit" not in args or "robotops.cli" not in args:
                continue
            root = Path(p.info["cwd"] or ".")
            if (root / args[args.index("audit") + 1]).resolve() == out:
                return p.pid
        except (psutil.Error, PermissionError, IndexError, OSError):
            pass
    return None


def watch(out, launch=False):
    out = Path(out).resolve()
    last = None
    started = False
    while True:
        p = out / "summary.json"
        data = json.loads(p.read_text()) if p.exists() else {}
        count = data.get("completed", 0)
        if count != last:
            print(
                f"검사 완료 {count} / {data.get('total', '?')}편  ·  {data.get('rows', 0):,}행",
                flush=True,
            )
            last = count
        if launch and (out / "index.html").exists():
            webbrowser.open((out / "index.html").as_uri())
            launch = False
        if data and not data["deep"]:
            raise ValueError("Choose a separate directory for deep validation")
        if count and count == data.get("total"):
            print("전체 디코딩 종료", data["checks"], flush=True)
            return 2 if data["checks"].get("FAIL") else 0
        if not running(out):
            if started:
                raise RuntimeError("검사가 중단되었습니다. 실행 로그를 확인하세요.")
            print("검사가 실행 중이지 않아 저장 지점부터 재개합니다.", flush=True)
            out.mkdir(parents=True, exist_ok=True)
            with open(out / "audit.log", "a") as log:
                subprocess.Popen(
                    [
                        sys.executable,
                        "-m",
                        "robotops.cli",
                        "audit",
                        str(out),
                        "--deep",
                        "--resume",
                    ],
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=log,
                    start_new_session=True,
                    env={**os.environ, "PYTHONUNBUFFERED": "1"},
                )
            started = True
        time.sleep(10)
