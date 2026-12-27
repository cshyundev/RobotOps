"""One interactive SSH tunnel per machine and client process, cached descriptors on disk."""

import atexit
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
from pathlib import Path

from . import workspace
from .cli_help import release
from .machine_api import (
    ACTIONS,
    PROTOCOL,
    REMOTE_READ,
    Target,
    inventory,
    metrics,
    serve,
)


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
        args = [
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
            "-L",
            f"{self.path}:127.0.0.1:{port}",
        ]
        if profile["ssh_config"]:
            args.extend(["-F", profile["ssh_config"]])
        try:
            self.process = subprocess.Popen(
                [*args, profile["host"], shlex.join(command)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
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
            if not re.fullmatch(
                "[a-f0-9]{32}", hello.get("owner", "")
            ) or not re.fullmatch(r"[\w-]{32,80}", hello.get("token", "")):
                raise ValueError("Malformed remote identity")
            self.owner = hello["owner"]
            self._key = hello["token"]
        except BaseException:
            self.close()
            raise

    def watch(self):
        """Retire idle tunnels after a disconnect by another CLI or viewer process."""
        name = self.profile["machine"]
        while not self.closed.wait(2):
            try:
                current = profile(name)
                if (
                    self.process.poll() is not None
                    or current["generation"] != self.profile["generation"]
                ):
                    close(name, expected=self)
                    return
            except (ValueError, OSError):
                continue

    def close(self):
        self.closed.set()
        if self.process:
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
            conn.request(
                "POST" if op else "GET",
                path,
                body=payload,
                headers={
                    "Authorization": "Bearer " + self._key,
                    "Content-Type": "application/json",
                },
            )
            r = conn.getresponse()
            size = int(r.getheader("Content-Length", "-1"))
            if not 0 <= size <= 256 * 1024**2:
                raise ValueError("Unsupported remote response size")
            data = r.read()
            if len(data) != size:
                raise ConnectionError("Incomplete remote response")
            if not op:
                return r.status, data
            result = json.loads(data)
            if r.status != 200:
                raise ValueError(result.get("error", f"Remote error {r.status}"))
            return result
        finally:
            conn.close()


_sessions = {}
_locks = {}
_guard = threading.Lock()


def _lock(name):
    with _guard:
        return _locks.setdefault(name, threading.RLock())


def close(name=None, *, expected=None):
    if name is None:
        with _guard:
            names = list(_locks)
        for key in names:
            close(key)
        return
    with _lock(name):
        if name in _sessions and (expected is None or _sessions[name] is expected):
            _sessions.pop(name).close()


atexit.register(close)


def profile(name):
    Target(machine=name)
    return workspace.transact(lambda s: s.get("machine", name))


def session(name):
    Target(machine=name)
    with _lock(name):
        p = profile(name)
        if not p["enabled"]:
            close(name)
            raise ValueError("Machine disconnected. Connect it first.")
        t = _sessions.get(name)
        if (
            t
            and t.process.poll() is None
            and p["generation"] == t.profile["generation"]
        ):
            return t
        close(name)
        t = Tunnel(p)

        def pin(s):
            current = s.get("machine", name)
            if not current["enabled"] or current["generation"] != p["generation"]:
                raise ValueError("Connection settings changed")
            if current["owner"] and current["owner"] != t.owner:
                raise ValueError(
                    "Different workspace identity. Review the remote home and use a new machine ID."
                )
            if not current["owner"]:
                s.write("machine", name, dict(current, owner=t.owner), update=True)

        try:
            workspace.transact(pin, True)
        except BaseException:
            t.close()
            raise
        _sessions[name] = t
        threading.Thread(target=t.watch, daemon=True).start()
        return t


def request(name, op=None, body=None, *, path="/rpc"):
    # No automatic retries for submissions or edits. A lost reply may follow a commit.
    group, _, action = (op or "").partition("/")
    readonly = op in (
        None,
        "inventory",
        "catalog",
        "jobs",
        "logs",
        "status",
    ) or action in REMOTE_READ.get(group, set())
    for attempt in range(2):
        t = None
        try:
            t = session(name)
            return t.request(path, op, body or {})
        except (OSError, http.client.HTTPException) as exc:
            if t is not None:
                close(name, expected=t)
            if not readonly or attempt:
                hint = (
                    "Check status before resubmitting."
                    if not readonly
                    else "Reconnect or use cached metadata."
                )
                raise ValueError(f"SSH transport failed. {hint}") from exc


def cached(name):
    p = profile(name)
    doc = workspace.transact(lambda s: s.get("machine_cache", name, {}))
    if not doc:
        raise ValueError("No cached inventory. Connect and sync first.")
    if doc["owner"] != p["owner"]:
        raise ValueError("Cached identity mismatch")
    return dict(machine=name, cached=True, **doc)


def sync(name):
    doc = request(name, "inventory")

    def save(s):
        p = s.get("machine", name)
        if not p["enabled"] or p["owner"] != doc.get("owner"):
            raise ValueError("Workspace changed during sync")
        s.write("machine_cache", name, doc, update=True)

    workspace.transact(save, True)
    return dict(machine=name, cached=False, **doc)


def listings():
    def load(s):
        return [
            dict(
                machine=p["machine"],
                host=p["host"],
                enabled=p["enabled"],
                owner=p["owner"],
                synced=s.get("machine_cache", p["machine"], {}).get("synced"),
            )
            for p in s.all("machine")
        ]

    rows = workspace.transact(load)
    for row in rows:
        with _lock(row["machine"]):
            t = _sessions.get(row["machine"])
            row["connected"] = bool(
                row["enabled"]
                and t
                and t.process.poll() is None
                and t.profile["generation"] == profile(row["machine"])["generation"]
            )
            if t and not row["connected"]:
                close(row["machine"])
    return rows


def inventory_all():
    items = [dict(machine="local", cached=False, **inventory())]
    for row in listings():
        if row["synced"]:
            items.append(cached(row["machine"]))
    return dict(items=items)


def execute(action, body, *, web=False):
    if action == "schema" and not web:
        return {k: v.model_json_schema() for k, v in ACTIONS.items() if k != "serve"}
    if web and action == "add":
        # Browser registrations always use the system SSH configuration and fixed executable.
        if set(body) != {"machine", "host"}:
            raise ValueError("Use the local CLI for custom SSH settings")
    if action not in ACTIONS or web and action in ("serve", "query"):
        raise ValueError("Unsupported machine action")
    q = ACTIONS[action].model_validate(body)
    if action == "serve":
        return serve(q.port)
    if action == "list":
        return dict(items=listings())
    if action == "inventory":
        return inventory_all()
    name = q.machine
    if name == "local":
        if action == "status":
            return metrics()
        raise ValueError("Use the original local commands for this machine")
    if action == "add":
        workspace.transact(
            lambda s: s.write(
                "machine",
                name,
                dict(**q.model_dump(), owner=None, enabled=False, generation=0),
            ),
            True,
        )
        return dict(machine=name, host=q.host, enabled=False)
    if action in ("connect", "disconnect"):

        def update(s):
            p = s.get("machine", name)
            return s.write(
                "machine",
                name,
                dict(p, enabled=action == "connect", generation=p["generation"] + 1),
                update=True,
            )

        updated = workspace.transact(update, True)
        close(name)
        if action == "disconnect":
            return dict(machine=name, enabled=False)
        try:
            return sync(name)
        except Exception:

            def rollback(s):
                current = s.get("machine", name)
                if current["generation"] == updated["generation"]:
                    s.write(
                        "machine",
                        name,
                        dict(
                            current, enabled=False, generation=current["generation"] + 1
                        ),
                        update=True,
                    )

            workspace.transact(rollback, True)
            close(name)
            raise
    if action == "cache":
        return cached(name)
    if action == "sync":
        return sync(name)
    if action == "query":
        if q.action not in REMOTE_READ[q.group]:
            raise ValueError("Read operations only")
        return request(name, q.group + "/" + q.action, q.request)
    if action == "submit":
        return request(name, action, q.model_dump(exclude={"machine"}))
    if action in ("jobs", "logs"):
        return request(name, action, q.request)
    return request(name, action)


def aggregate(group, action, body):
    if (group, action) == ("workspace", "list"):
        if body:
            raise ValueError("No filters for workspace list")
        return inventory_all()
    if (group, action) != ("artifact", "search"):
        raise ValueError("Use --all-machines with workspace list or artifact search")
    from .artifact_schema import Search
    from .artifacts import matches

    q = Search.model_validate(body)
    if q.repository:
        raise ValueError("Use a live --machine to search by code repository")
    rows = []
    for scope in inventory_all()["items"]:
        for a in reversed(scope["artifact"]):
            if not matches(a, q):
                continue
            rows.append(
                dict(
                    machine=scope["machine"],
                    owner=scope["owner"],
                    cached=scope["cached"],
                    synced=scope["synced"],
                    **a,
                )
            )
    return dict(total=len(rows), items=rows[q.offset : q.offset + q.limit])
