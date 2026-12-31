"""Viewer commands shared by CLI, MCP, SSH and the workspace.

Drafts store only typed bindings in the serving process. Persisted revisions
are metadata in the owner's catalog. Playback always reopens exact inputs.
"""

import secrets
import threading
from collections import OrderedDict

from . import view_sources, workspace
from .workspace_inputs import digest
from .workspace_schema import GetView, ViewSpec, panel_kind

_drafts = OrderedDict()
_lock = threading.Lock()


def _check(store, spec):
    ep, scopes, meta = view_sources.resolve(store, spec)
    frames, cameras, streams, axes, targets = workspace._layout_fields(ep)
    cameras = cameras.union(ep.view_cameras)
    axes = {
        k + " Δs" if k.startswith("capture_ts_ns.") else k: v
        for k, v in axes.items()
        if v
    }
    panels = list(meta["panels"])
    if cameras:
        panels.append("image")
    if ep.paths or ep.robot or ep.meta.get("cloud") or streams or cameras:
        panels.extend(["scene", "scene2"])
    if axes:
        panels.extend(["signal", "signal2", "signal3"])
    if streams:
        panels.append("streams")
    panels.extend(["checks", "values"])

    def check(node):
        if isinstance(node, str):
            if panel_kind(node) not in panels:
                raise ValueError("Unavailable view panel: " + node)
            if node not in panels:
                panels.append(node)
        else:
            check(node.first)
            check(node.second)

    if spec.tree:
        check(spec.tree)
    if not cameras.issuperset(spec.images.values()):
        raise ValueError("Unknown image camera")
    if spec.camera not in (None, "*") and spec.camera not in cameras:
        raise ValueError("Unknown camera")
    workspace.check_styles(spec.styles, cameras, axes, targets)
    if any(panel_kind(s.panel) not in panels for s in spec.styles):
        raise ValueError("Unavailable panel for style")
    for chart in spec.charts.values():
        for trace in chart.series:
            if trace.axis >= axes.get(trace.signal, 0):
                raise ValueError("Unknown channel or dimension: " + trace.signal)
    return (
        ep,
        scopes,
        dict(
            **meta,
            available=panels,
            repeatable=[p for p in ("scene", "signal", "image") if p in panels],
            frames=frames,
            cameras=sorted(cameras),
            signals=axes,
            paths=list(ep.paths),
            components={k: sorted(v) for k, v in targets.items() if v},
        ),
    )


def _get(store, q):
    revision = q.revision or store.get("view_head", q.view)["revision"]
    return store.get("view_spec", f"{q.view}/{revision}")


def execute(action, q):
    def run(s):
        if action == "view-list":
            total = s.db.execute(
                "SELECT COUNT(*) FROM records WHERE kind='view_head'"
            ).fetchone()[0]
            keys = s.db.execute(
                "SELECT id FROM records WHERE kind='view_head' ORDER BY rowid DESC LIMIT ? OFFSET ?",
                (q.limit, q.offset),
            )
            return dict(total=total, items=[s.get("view_head", k) for (k,) in keys])
        if action == "view-get":
            return _get(s, q)
        if action == "view-preview":
            # Do not read any files until the Viewer opens the draft.
            key = secrets.token_hex(16)
            with _lock:
                _drafts[key] = q
                if len(_drafts) > 64:
                    _drafts.popitem(last=False)
            return dict(id=f"vs:{key}:0")
        if action == "view-check":
            return _check(s, q)[2]
        head = s.get("view_head", q.view, {})
        if q.previous != head.get("revision", 0):
            raise ValueError("View conflict. Reopen the latest revision.")
        meta = _check(s, q.spec)[2]
        summary = dict(
            view=q.view, title=q.title, revision=q.previous + 1, created=workspace.now()
        )
        s.write("view_head", q.view, summary, update=True)
        return s.write(
            "view_spec",
            f"{q.view}/{q.previous + 1}",
            dict(**summary, spec=q.spec.model_dump(), pins=meta["pins"]),
        )

    return workspace.transact(run, action == "view-save")


def open_view(store, ident):
    _, key, revision = ident.split(":")
    q = GetView(view=key, revision=int(revision))
    if q.revision:
        saved = _get(store, q)
        spec = ViewSpec.model_validate(saved["spec"])
    else:
        with _lock:
            spec = _drafts.get(key)
        if spec is None:
            raise ValueError("Draft expired. Select the sources again.")
        saved = None
    ep, scopes, info = _check(store, spec)
    if saved and saved["pins"] != info["pins"]:
        raise ValueError("View source identity changed")
    ep.view_info = dict(
        **info, spec=spec.model_dump(), title=saved["title"] if saved else None
    )
    ep.view_releases = [
        b.source.release for b in spec.sources if b.source.kind == "episode"
    ]
    for ref in set(ep.view_releases):
        workspace.lifecycle.touch(store, ref)
    return ep, digest([spec.model_dump(), info["pins"]]), scopes
