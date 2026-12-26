"""User registrations live in local state. Changes never modify dataset files."""

import fcntl
import hashlib
import re
from contextlib import contextmanager
from pathlib import Path

from .util import STATE, read, write


def registrations():
    file = STATE / "sources.json"
    if not file.exists():
        return {}
    result = read(file)
    if not isinstance(result, dict):
        raise ValueError(f"{file} must be a JSON object")
    return result


@contextmanager
def _locked():
    STATE.mkdir(parents=True, exist_ok=True)
    with (STATE / "sources.lock").open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield registrations()


def _directory(p):
    return (
        p.is_dir()
        and p.suffix.lower() != ".zarr"
        and not (p / "meta/info.json").exists()
    )


def _parse(name, config):
    from .data import discover

    if isinstance(config, str):
        config = {"path": config}
    p = Path(config["path"])
    items = discover(p, name)
    if not items:
        raise ValueError("No supported episodes")
    if _directory(p):
        pinned = config.get("files", {})
        for s in items:
            tag = hashlib.sha256(s.path.name.encode()).hexdigest()[:14]
            s.id = pinned.get(s.path.name, f"{name}-f{tag}")
    if len({s.id for s in items}) != len(items):
        raise ValueError("Duplicate episode IDs")
    return items


def coverage(detail, items):
    if not items or not items[0].options.get("info"):
        return
    count = read(items[0].options["info"]).get("total_episodes")
    if type(count) is not int or count < 0:
        return
    detail.update(declared=count)
    if len(items) < count:
        detail.update(status="partial", not_local=count - len(items))
    elif len(items) > count:
        detail.update(status="inconsistent", error="More local episodes than declared")


def registered_rows(occupied, config=None):
    cfg = registrations() if config is None else config
    details = []
    rows = []
    seen = set(occupied)
    for name, definition in cfg.items():
        path = (
            definition
            if isinstance(definition, str)
            else definition.get("path")
            if isinstance(definition, dict)
            else None
        )
        info = dict(name=name, path=path, episodes=0, status="unavailable")
        try:
            if not isinstance(path, str) or not path:
                raise ValueError("Invalid source path")
            items = _parse(name, definition)
            collisions = seen.intersection(s.id for s in items)
            if collisions:
                raise ValueError(
                    "Conflicting IDs: " + ", ".join(sorted(collisions)[:4])
                )
            info.update(episodes=len(items), status="ok")
            coverage(info, items)
            rows.extend(items)
            seen.update(s.id for s in items)
            if isinstance(definition, dict) and definition.get("files"):
                missing = set(definition["files"]) - {s.path.name for s in items}
                if missing:
                    info.update(status="partial", missing=sorted(missing))
        except (
            OSError,
            OverflowError,
            ValueError,
            TypeError,
            KeyError,
            IndexError,
            AttributeError,
        ) as err:
            info.update(error=str(err), status="unavailable")
        details.append(info)
    return rows, details


def change(name, path=None, *, replace=False):
    from .data import catalog, discover

    if not re.fullmatch("[a-zA-Z][a-zA-Z0-9_-]{0,50}", name):
        raise ValueError("Invalid source name")
    with _locked() as cfg:
        if path is None:
            if name not in cfg:
                raise ValueError(f"No registration named {name}")
            del cfg[name]
            write(STATE / "sources.json", cfg)
            return {"unregistered": name, "files_deleted": 0}
        if (name in cfg) != replace:
            raise ValueError(
                "Use relocate for an existing source or add for a new source"
            )
        p = Path(path).expanduser().resolve()
        entry = {"path": str(p)}
        old = cfg.get(name, {})
        if _directory(p):
            # Pin initial numeric aliases. Later files use the filename, independent of order.
            if not replace:
                entry["files"] = {s.path.name: s.id for s in discover(p, name)}
            elif isinstance(old, dict):
                entry["files"] = old.get("files", {})
        items = _parse(name, entry)
        other = {k: v for k, v in cfg.items() if k != name}
        occupied = catalog(custom=other)
        if set(occupied).intersection(s.id for s in items):
            raise ValueError("Duplicate episode ID")
        cfg[name] = entry
        write(STATE / "sources.json", cfg)
        return [s.id for s in items]
