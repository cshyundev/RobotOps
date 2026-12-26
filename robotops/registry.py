"""User registrations live in local state. Changes never modify dataset files."""

import fcntl
import hashlib
import json
import re
from contextlib import contextmanager, nullcontext
from pathlib import Path

from .util import STATE, read, write


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate key in sources.json: {key!r}")
        result[key] = value
    return result


def registrations():
    file = STATE / "sources.json"
    if not file.exists():
        return {}
    result = json.loads(file.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique)
    if not isinstance(result, dict):
        raise ValueError(f"{file} must be a JSON object")
    return result


@contextmanager
def _locked():
    STATE.mkdir(parents=True, exist_ok=True)
    with (STATE / "sources.lock").open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        if (STATE / "sources.json").is_symlink():
            raise ValueError("Cannot replace linked sources.json")
        yield registrations()


def _directory(p):
    return (
        p.is_dir()
        and p.suffix.lower() != ".zarr"
        and not (p / "meta/info.json").is_file()
    )


def _reserved(name, entry):
    if isinstance(entry, str):
        entry = {"path": entry}
    if not isinstance(entry, dict):
        return set()
    path = entry.get("path")
    if (
        "ids" not in entry
        and "files" not in entry
        and isinstance(path, str)
        and Path(path).suffix.lower()
        in (".npz", ".zarr", ".h5", ".hdf5", ".mp4", ".parquet")
    ):
        # Legacy single-file registrations used the source name as their only ID.
        return {name}
    files = entry.get("files", {})
    ids = entry.get("ids", [])
    if not isinstance(files, dict) or not isinstance(ids, list):
        raise ValueError("Invalid episode ID map")
    values = [*files.values(), *ids]
    if not all(isinstance(x, str) and x.strip() for x in values) or len(
        set(values)
    ) != len(values):
        raise ValueError("Invalid or duplicate episode ID in registration")
    return set(values)


def _parse(name, config):
    from .data import discover

    if isinstance(config, str):
        config = {"path": config}
    _reserved(name, config)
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


def _preview(name, cfg, action, ids=(), path=None):
    previous = set()
    old_status = None
    if name in cfg:
        rows, details = registered_rows((), {name: cfg[name]})
        old_status = details[0]["status"]
        previous.update(s.id for s in rows)
        try:
            previous.update(_reserved(name, cfg[name]))
        except ValueError:
            pass  # A malformed entry can still be explicitly removed.
    after = set(ids)
    return dict(
        dry_run=True,
        action=action,
        name=name,
        path=str(path) if path else None,
        previous_status=old_status,
        ids=sorted(previous) if action == "remove" else list(ids),
        added=sorted(after - previous),
        removed=sorted(previous - after),
        kept=sorted(previous & after),
        files_deleted=0,
    )


def change(name, path=None, *, replace=False, dry_run=False):
    from .data import catalog, discover

    if not re.fullmatch("[a-zA-Z][a-zA-Z0-9_-]{0,50}", name):
        raise ValueError("Invalid source name")
    if dry_run and (STATE / "sources.json").is_symlink():
        raise ValueError("Cannot replace linked sources.json")
    with nullcontext(registrations()) if dry_run else _locked() as cfg:
        if path is None:
            if name not in cfg:
                raise ValueError(f"No registration named {name}")
            if dry_run:
                return _preview(name, cfg, "remove")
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
            elif isinstance(old, dict) and isinstance(old.get("files", {}), dict):
                entry["files"] = old.get("files", {})
        items = _parse(name, entry)
        other = {k: v for k, v in cfg.items() if k != name}
        occupied = catalog(custom=other)
        ids = [s.id for s in items]
        if not _directory(p):
            entry["ids"] = ids
        reserved = set(occupied)
        for key, definition in other.items():
            reserved.update(_reserved(key, definition))
        conflict = reserved.intersection(set(ids) | _reserved(name, entry))
        if conflict:
            raise ValueError(f"Duplicate episode ID: {sorted(conflict)[:5]}")
        if dry_run:
            return _preview(name, cfg, "relocate" if replace else "add", ids, p)
        cfg[name] = entry
        write(STATE / "sources.json", cfg)
        return ids
