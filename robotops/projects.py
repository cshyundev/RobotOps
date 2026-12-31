"""Owner-local working folders and compact, path-free project evidence."""

import re
import subprocess
from pathlib import Path
from secrets import token_hex

from .artifact_scan import git
from .workspace_schema import Project

FOLDERS = "project_folder"


def summary(p):
    return dict(
        project=p["project"], title=p["title"], archived=p.get("archived", False)
    )


def select(store, selector):
    matches = [
        p
        for p in store.all("project")
        if p["project"] == selector
        or p["title"].strip().casefold() == selector.strip().casefold()
    ]
    if not matches:
        raise ValueError("No project with that name")
    if len(matches) > 1:
        raise ValueError("Several projects have that name. Choose the working folder.")
    return matches[0]


def update(store, q):
    p = store.get("project", q.project)
    if q.action == "rename":
        p["title"] = q.title.strip()
    elif q.action == "archive":
        p["archived"] = True
    else:
        p.pop("archived", None)
    return store.write("project", q.project, p, update=True)


def context(store, p, limit=5):
    """Never forward absolute folders, legacy URLs, report bodies or run settings."""
    key = p["project"]

    def recent(kind, fields):
        rows = store.db.execute(
            "SELECT id FROM records WHERE kind=? AND json_extract(doc,'$.project')=? "
            "ORDER BY rowid DESC LIMIT ?",
            (kind, key, limit),
        )
        return [
            {field: doc[field] for field in fields if field in doc}
            for (ident,) in rows
            for doc in [store.get(kind, ident)]
        ]

    return dict(
        **summary(p),
        releases=[r["release"] for r in store.all("link") if r["project"] == key],
        runs=recent("run", ("run", "experiment", "inputs", "registered")),
        reports=recent("report", ("report", "title", "runs", "registered")),
        artifacts=recent("artifact", ("artifact", "name", "type", "run", "version")),
    )


def inspect_folder(path):
    root = Path(path).expanduser().resolve(strict=True)
    if (
        not root.is_dir()
        or root in (Path(root.anchor), Path.home().resolve())
        or not str(root).isprintable()
    ):
        raise ValueError("Choose a specific working folder")
    stat = root.stat()
    marker = root / ".git"
    return dict(
        path=str(root),
        device=stat.st_dev,
        inode=stat.st_ino,
        git=not marker.is_symlink() and (marker.is_dir() or marker.is_file()),
    )


def suggestion(folder):
    name = Path(folder["path"]).name
    words = re.sub(r"[_-]+", " ", name).split()
    return (" ".join(w[:1].upper() + w[1:] for w in words) or name)[:160]


def _current(folder):
    try:
        path = Path(folder["path"])
        stat = path.stat()
        return (stat.st_dev, stat.st_ino) == (
            folder["device"],
            folder["inode"],
        ) and path.resolve() == path
    except (OSError, RuntimeError):
        return False


def folders(store, key):
    return [f for f in store.all(FOLDERS) if f["project"] == key]


def attach(store, key, folder, previous=None):
    project = store.get("project", key)
    if project.get("archived"):
        raise ValueError("Restore this project before changing folders")
    if not _current(folder):
        raise ValueError("The folder changed. Select it again.")
    if previous:
        _owned(store, key, previous)
    for f in folders(store, key):
        if f["folder"] != previous and f["path"] == folder["path"]:
            raise ValueError("This folder is already connected to the project")
    # Rotate the handle on replacement so stale dialogs cannot detach a new link.
    if previous:
        detach(store, key, previous)
    ident = token_hex(16)
    store.write(FOLDERS, ident, dict(folder=ident, project=key, **folder))
    return summary(project)


def _owned(store, key, ident):
    if store.get(FOLDERS, ident, {}).get("project") != key:
        raise ValueError("Folder connection changed. Reopen project settings.")


def detach(store, key, ident):
    _owned(store, key, ident)
    store.db.execute("DELETE FROM records WHERE kind=? AND id=?", (FOLDERS, ident))
    return summary(store.get("project", key))


def create(store, name, folder=None):
    title = name.strip() if name is not None else suggestion(folder)
    p = store.project(Project(title=title))
    if folder:
        attach(store, p["project"], folder)
    return summary(p)


def _common(root):
    """Owner CLI only. Detect Git worktrees without URLs, a diff or an index scan."""
    try:
        raw = git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
        return Path(raw.decode().removesuffix("\n")).resolve(strict=True)
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return None


def resolve(store, path):
    root = Path(path).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Use a working directory")
    projects = {p["project"]: p for p in store.all("project")}
    entries = store.all(FOLDERS)

    def result(rows, via):
        keys = {f["project"] for f in rows}
        options = [summary(p) for k, p in projects.items() if k in keys]
        if len(options) > 1:
            return dict(status="ambiguous", candidates=options, via=via)
        if options:
            item = options[0]
            return dict(
                status="archived" if item["archived"] else "matched", via=via, **item
            )
        return dict(status="unregistered")

    def nearest(rows, via):
        for parent in (root, *root.parents):
            matches = [f for f in rows if f["path"] == str(parent)]
            if matches:
                if any("inode" in f and not _current(f) for f in matches):
                    return dict(status="changed")
                return result(matches, via)

    if match := nearest(entries, "folder"):
        return match
    repos = {r["repository"]: r["path"] for r in store.all("repository")}
    bindings = [
        dict(project=r["project"], path=repos[r["repository"]])
        for r in store.all("repo_link")
        if r["repository"] in repos
    ]
    if match := nearest(bindings, "repository"):
        return match
    if (bindings or entries) and (common := _common(root)):
        candidates = [*bindings, *(f for f in entries if f["git"] and _current(f))]
        matches = [
            f
            for f in candidates
            if (marker := Path(f["path"]) / ".git") == common
            or (marker.is_file() and _common(f["path"]) == common)
        ]
        return result(matches, "worktree")
    return dict(status="unregistered")
