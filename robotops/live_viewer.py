"""Private per-user control socket and acknowledged, single-flight tab mailbox."""

import base64
import hashlib
import json
import os
import secrets
import socket
import socketserver
import stat
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from . import util
from .live_protocol import Command
from .viewer_http import MAX_BODY
from .workspace_schema import Request, Row, TaskId

LIMIT = 256 * 1024
TIMEOUT = 15


def directory():
    # macOS sockaddr_un only allows 103 bytes. Never place a socket on a NAS.
    scope = hashlib.sha256(os.fsencode(util.STATE)).hexdigest()[:20]
    root = Path("/tmp") / f"robotops-{os.getuid()}-{scope}"
    root.mkdir(mode=0o700, exist_ok=True)
    info = root.lstat()
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
    ):
        raise ValueError("Viewer socket directory must be private")
    return root


class Summary(Request):
    machine: str
    source: str
    revision: Row
    focused: bool


class Message(Request):
    tab: TaskId
    state: Summary | None = None
    id: TaskId | None = None
    result: dict | None = None
    error: str | None = None


@dataclass
class Tab:
    state: Summary
    seen: float
    pending: dict | None = None
    delivered: bool = False
    reply: dict | None = None


def _encode(value):
    return (
        json.dumps(
            value, allow_nan=False, ensure_ascii=False, separators=(",", ":")
        ).encode()
        + b"\n"
    )


class ControlHandler(socketserver.StreamRequestHandler):
    timeout = 3

    def handle(self):
        try:
            cmd = Command.model_validate_json(self.rfile.readline(LIMIT + 1))
            data = self.server.broker.dispatch(cmd)
            response = _encode(data)
        except Exception as exc:
            response = _encode(dict(error=str(exc)[:1000]))
        self.wfile.write(response)


class Broker:
    """Only the local Viewer owns one. Browser clients can poll and ACK, never issue commands."""

    def __init__(self):
        self.key = secrets.token_hex(8)
        self.changed = threading.Condition()
        self.tabs = {}
        self.server = None
        self.closed = False

    def start(self):
        if self.server is not None:
            return
        address = str(directory() / (self.key + ".sock"))
        server = socketserver.ThreadingUnixStreamServer(address, ControlHandler)
        os.chmod(address, 0o600)
        server.daemon_threads = True
        server.broker = self
        self.server = server
        threading.Thread(target=server.serve_forever, args=(0.1,), daemon=True).start()

    def close(self):
        with self.changed:
            self.closed = True
            self.tabs.clear()
            self.changed.notify_all()
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            Path(self.server.server_address).unlink(missing_ok=True)

    def _expire(self):
        for key, tab in list(self.tabs.items()):
            if not tab.pending and time.monotonic() - tab.seen > 12:
                del self.tabs[key]

    def browser(self, action, body):
        msg = Message.model_validate(body)
        with self.changed:
            if self.closed:
                raise ValueError("Viewer stopped")
            self._expire()
            tab = self.tabs.get(msg.tab)
            if action == "leave":
                self.tabs.pop(msg.tab, None)
                self.changed.notify_all()
                return {}
            if action == "ack":
                if (
                    not tab
                    or not tab.pending
                    or not tab.delivered
                    or tab.pending["id"] != msg.id
                ):
                    raise ValueError("Expired viewer request")
                if msg.state:
                    tab.state = msg.state
                tab.reply = (
                    dict(error=msg.error) if msg.error else dict(result=msg.result)
                )
                tab.seen = time.monotonic()
                self.changed.notify_all()
                return {}
            if action != "poll" or not msg.state:
                raise ValueError("Expected a viewer poll")
            if len(_encode(msg.state.model_dump())) > 2048:
                raise ValueError("Oversized viewer summary")
            self.start()
            if not tab:
                if len(self.tabs) >= 64:
                    raise ValueError("Viewer limit reached")
                self.tabs[msg.tab] = Tab(msg.state, time.monotonic())
                return dict(viewer=f"{self.key}.{msg.tab}")
            tab.seen, tab.state = time.monotonic(), msg.state
            self.changed.wait_for(
                lambda: (
                    self.tabs.get(msg.tab) is not tab
                    or (tab.pending is not None and not tab.delivered)
                ),
                timeout=3,
            )
            if self.tabs.get(msg.tab) is tab and tab.pending and not tab.delivered:
                tab.delivered = True
                return tab.pending
            return {}

    def dispatch(self, cmd):
        payload = cmd.payload()
        with self.changed:
            self._expire()
            if cmd.action == "list":
                return dict(
                    items=[
                        dict(viewer=f"{self.key}.{key}", **tab.state.model_dump())
                        for key, tab in self.tabs.items()
                    ]
                )
            if not cmd.viewer or not cmd.viewer.startswith(self.key + "."):
                raise ValueError("Unknown viewer")
            key = cmd.viewer.split(".")[1]
            tab = self.tabs.get(key)
            if not tab:
                raise ValueError("Viewer expired. List again")
            if tab.pending:
                raise ValueError("Viewer busy. Inspect again")
            tab.pending = dict(
                **payload,
                id=secrets.token_hex(16),
                deadline=int((time.time() + TIMEOUT - 1) * 1000),
            )
            tab.delivered, tab.reply = False, None
            self.changed.notify_all()
            try:
                self.changed.wait_for(
                    lambda: tab.reply is not None or self.tabs.get(key) is not tab,
                    TIMEOUT,
                )
                if not tab.reply:
                    raise ValueError(
                        "Viewer disconnected or timed out. Inspect before retrying"
                    )
                if tab.reply.get("error"):
                    raise ValueError(tab.reply["error"])
                result = tab.reply["result"]
                if not isinstance(result, dict) or not isinstance(
                    result.get("revision"), int
                ):
                    raise ValueError("Invalid viewer response")
                return dict(**result, viewer=cmd.viewer)
            finally:
                tab.pending = tab.reply = None


def _call(path, cmd):
    packet = _encode(cmd.model_dump())
    if len(packet) > LIMIT:
        raise ValueError("Viewer request exceeds 256 KiB")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(0.5)
        client.connect(str(path))
        if cmd.action != "list":
            client.settimeout(TIMEOUT + 2)
        client.sendall(packet)
        with client.makefile("rb") as stream:
            data = json.loads(stream.readline(MAX_BODY + 1024))
    if "error" in data:
        raise ValueError(data["error"])
    return data


def discover():
    items = []
    for path in sorted(directory().glob("????????????????.sock")):
        try:
            items.extend(_call(path, Command(action="list"))["items"])
        except ConnectionRefusedError:
            # A forcibly terminated server leaves its own random socket behind.
            if path.is_socket():
                path.unlink(missing_ok=True)
        except FileNotFoundError:
            continue
    return dict(items=items)


def execute(action, viewer=None, expected_revision=None, request=None):
    cmd = Command(
        action=action,
        viewer=viewer,
        expected_revision=expected_revision,
        request={} if request is None else request,
    )
    cmd.payload()
    if action == "list":
        return discover()
    if viewer is None:
        items = discover()["items"]
        if len(items) != 1:
            raise ValueError("Choose one active viewer from viewer list")
        cmd = cmd.model_copy(update=dict(viewer=items[0]["viewer"]))
    try:
        return _call(directory() / (cmd.viewer.split(".")[0] + ".sock"), cmd)
    except (FileNotFoundError, ConnectionRefusedError) as exc:
        raise ValueError("Viewer expired. List again") from exc


def jpeg(data):
    raw = base64.b64decode(data.pop("jpeg", ""), validate=True)
    if not raw.startswith(b"\xff\xd8\xff") or not raw.endswith(b"\xff\xd9"):
        raise ValueError("Invalid JPEG capture")
    return raw


def run(args):
    if (args.action == "capture") != (args.out is not None):
        raise ValueError("Use --out only and always with capture")
    request = {}
    if args.json is not None:
        request = json.loads(args.json)
    elif args.file is not None:
        request = json.load(sys.stdin) if args.file == "-" else util.read(args.file)
    if not isinstance(request, dict):
        raise ValueError("Expected an object")
    for name in (
        "frame",
        "time",
        "start",
        "end",
        "clear_range",
        "loop",
        "speed",
        "panel",
        "width",
    ):
        value = getattr(args, name)
        if value is not None:
            if name in request:
                raise ValueError("Duplicate option: " + name)
            request[name] = value == "on" if name == "loop" else value
    result = execute(args.action, args.viewer, args.expected_revision, request)
    if args.action == "capture":
        raw = jpeg(result)
        with Path(args.out).open("xb") as f:
            f.write(raw)
        result.update(path=args.out, bytes=len(raw))
    return result
