"""OpenSSH process and bounded peer transport, independent of profile storage."""

import http.client
import json
import os
import re
import secrets
import selectors
import shlex
import socket
import subprocess
import tempfile
import threading
import time
from contextlib import suppress
from pathlib import Path

from .cli_help import release
from .machine_schema import HOST_PATTERN, PROTOCOL
from .viewer_http import MAX_BODY


def validate_host(host):
    if not re.fullmatch(HOST_PATTERN, host):
        raise ValueError("Use an SSH config alias")


def ssh_args():
    return [
        "ssh",
        "-T",
        "-oBatchMode=yes",
        "-oStrictHostKeyChecking=yes",
        "-oConnectTimeout=8",
        "-oServerAliveInterval=10",
        "-oServerAliveCountMax=2",
        "-oExitOnForwardFailure=yes",
        "-oControlMaster=no",
        "-oControlPath=none",
        "-oForwardAgent=no",
        "-oForwardX11=no",
        "-oPermitLocalCommand=no",
        "-oStdinNull=no",
    ]


class Forward(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__("127.0.0.1", timeout=120)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


class Tunnel:
    def __init__(self, profile):
        validate_host(profile["host"])
        self.folder = tempfile.TemporaryDirectory(prefix="rob-")
        self.path = str(Path(self.folder.name) / "api")
        self.closed = threading.Event()
        self.process = None
        self.profile = profile
        port = 20000 + secrets.randbelow(40000)
        command = [
            profile["executable"],
            "machine",
            "serve",
            "--json",
            json.dumps(dict(port=port)),
        ]
        if profile["home"]:
            command[:0] = ["env", "ROBOTOPS_HOME=" + profile["home"]]
        args = [*ssh_args(), "-L", f"{self.path}:127.0.0.1:{port}"]
        if profile["ssh_config"]:
            args.extend(["-F", profile["ssh_config"]])
        try:
            self.process = subprocess.Popen(
                [*args, profile["host"], shlex.join(command)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
            self._key = secrets.token_urlsafe(32)
            self.process.stdin.write(self._key.encode("ascii") + b"\n")
            self.process.stdin.flush()
            with selectors.DefaultSelector() as selector:
                selector.register(self.process.stdout, selectors.EVENT_READ)
                raw = b""
                deadline = time.monotonic() + 30
                while b"\n" not in raw and len(raw) < 4096:
                    if not selector.select(max(0, deadline - time.monotonic())):
                        raise ValueError("SSH startup timed out")
                    part = os.read(self.process.stdout.fileno(), 4096 - len(raw))
                    if not part:
                        break
                    raw += part
            if not raw:
                raise ValueError(
                    "SSH startup failed. Check the trusted host key, noninteractive login, forwarding and installed robotctl path."
                )
            try:
                hello = json.loads(raw)
            except ValueError as exc:
                raise ValueError(
                    "Expected a RobotOps peer handshake. Check login output and remote installation."
                ) from exc
            if (
                not isinstance(hello, dict)
                or hello.get("protocol") != PROTOCOL
                or hello.get("version") != release()
            ):
                raise ValueError(
                    f"Version mismatch. Install RobotOps {release()} on both machines."
                )
            if (
                set(hello) != {"protocol", "version", "owner"}
                or not isinstance(hello["owner"], str)
                or not re.fullmatch("[a-f0-9]{32}", hello["owner"])
            ):
                raise ValueError("Malformed remote identity")
            self.owner = hello["owner"]
        except BaseException:
            self.close()
            raise

    def close(self):
        self.closed.set()
        if self.process:
            with suppress(BrokenPipeError):
                self.process.stdin.close()
            try:
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
            self.process.stdout.close()
        self.folder.cleanup()

    def request(self, path, op=None, body=None):
        conn = Forward(self.path)
        try:
            payload = json.dumps(dict(op=op, request=body)).encode() if op else None
            if payload is not None and len(payload) > MAX_BODY:
                raise ValueError("Remote request exceeds the 4 MiB limit")
            conn.request(
                "POST" if op else "GET",
                path,
                body=payload,
                headers={
                    "Authorization": "Bearer " + self._key,
                    "Content-Type": "application/json",
                },
            )
            # A tracked owner operation may outlive the default RPC timeout.
            # Status and cancellation use separate short-lived connections.
            if op and op.startswith("workspace/"):
                from .progress import TRACKED

                if op.removeprefix("workspace/") in TRACKED and conn.sock:
                    conn.sock.settimeout(3600)
            r = conn.getresponse()
            lengths = r.headers.get_all("Content-Length", [])
            if (
                "Transfer-Encoding" in r.headers
                or len(lengths) != 1
                or not lengths[0].isdecimal()
            ):
                raise ValueError("Invalid remote response headers")
            size = int(lengths[0])
            if not 0 <= size <= 256 * 1024**2:
                raise ValueError("Unsupported remote response size")
            data = r.read()
            if len(data) != size:
                raise ConnectionError("Incomplete remote response")
            if not op:
                return r.status, data
            result = json.loads(data)
            if r.status != 200:
                if isinstance(result, dict) and isinstance(result.get("error"), str):
                    raise ValueError(result["error"])
                raise ValueError(f"Remote error {r.status}")
            return result
        finally:
            conn.close()
