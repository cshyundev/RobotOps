"""One interactive SSH tunnel per machine and client process, cached descriptors on disk."""

import atexit
import http.client
import threading

from . import workspace
from .machine_api import inventory, metrics, serve
from .machine_schema import ACTIONS, REMOTE_READ, WEB_ACTIONS, Target
from .ssh_transport import Tunnel


def _watch(tunnel):
    """Retire idle tunnels after a disconnect by another CLI or viewer process."""
    name = tunnel.profile["machine"]
    while not tunnel.closed.wait(2):
        try:
            current = profile(name)
            if (
                tunnel.process.poll() is not None
                or current["generation"] != tunnel.profile["generation"]
            ):
                close(name, expected=tunnel)
                return
        except (ValueError, OSError):
            close(name, expected=tunnel)
            return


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


def _disable(name):
    """Invalidate old sessions in every process before changing connectivity."""

    def disable(store):
        current = store.get("machine", name)
        updated = dict(current, enabled=False, generation=current["generation"] + 1)
        return store.write("machine", name, updated, update=True)

    result = workspace.transact(disable, True)
    close(name)
    return result


def _open(profile, *, connect=False):
    """Called under the per-machine lock. Never hold SQLite open across SSH I/O."""
    name = profile["machine"]
    tunnel = Tunnel(profile)
    try:
        if profile["owner"] and profile["owner"] != tunnel.owner:
            raise ValueError(
                "Different workspace identity. Review the remote home and use a new machine ID."
            )
        inventory = None
        if connect:
            inventory = tunnel.request("/rpc", "inventory", {})
            if (
                not isinstance(inventory, dict)
                or inventory.get("owner") != tunnel.owner
            ):
                raise ValueError("Inventory identity mismatch")

        def commit(store):
            if store.get("machine", name) != profile:
                raise ValueError("Connection settings changed")
            if connect or not profile["owner"]:
                enabled = dict(profile, enabled=True, owner=tunnel.owner)
                store.write("machine", name, enabled, update=True)
            if connect:
                store.write("machine_cache", name, inventory, update=True)

        workspace.transact(commit, True)
    except BaseException:
        tunnel.close()
        raise
    _sessions[name] = tunnel
    threading.Thread(target=_watch, args=(tunnel,), daemon=True).start()
    return tunnel, inventory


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
        return _open(p)[0]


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


def _connected(profile):
    # Do not wait for an SSH handshake while drawing cached discovery results.
    tunnel = _sessions.get(profile["machine"])
    return bool(
        profile["enabled"]
        and tunnel
        and tunnel.process.poll() is None
        and tunnel.profile["generation"] == profile["generation"]
    )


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
    if action not in ACTIONS or web and action not in WEB_ACTIONS:
        raise ValueError("Unsupported machine action")
    q = ACTIONS[action].model_validate(body)
    if action == "serve":
        return serve(q.port)
    if action == "list":
        return dict(items=listings())
    if action == "inventory":
        return inventory_all()
    if action == "browse":
        from .machine_browse import browse

        return browse(q, _connected)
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
    if action == "disconnect":
        _disable(name)
        return dict(machine=name, enabled=False)
    if action == "connect":
        with _lock(name):
            pending = _disable(name)
            _, doc = _open(pending, connect=True)
            return dict(machine=name, cached=False, **doc)
    if action == "cache":
        return cached(name)
    if action == "sync":
        result = sync(name)
        if q.summary:
            return {key: result[key] for key in ("machine", "owner", "synced")}
        return result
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
