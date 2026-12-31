"""Local research workspace. No source writes or arbitrary command execution."""

import json
import sqlite3
import threading
from collections import OrderedDict
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from . import artifact_store, data, lifecycle, progress, release_data, util
from .workspace_inputs import (
    boundary,
    digest,
    encode,
    recordings,
    scan,
    source_notes,
    stamps,
)
from .workspace_schema import (
    ACTIONS,
    LIFE,
    LIFE_READ,
    OPERATOR_ACTIONS,
    VIEWS,
    WEB,
    Note,
)


def now():
    return datetime.now(UTC).isoformat()


def schema():
    return {name: cls.model_json_schema() for name, cls in ACTIONS.items()}


# Never retain episode buffers for layout validation. The key pins the full
# dependency chain. A cache hit still requires a live source and artifact check.
_layouts = OrderedDict()
_layout_lock = threading.Lock()


def _layout_fields(ep):
    axes = {
        name: arr[0].size
        for name, arr in ep.arrays.items()
        if arr.ndim in (1, 2, 3) and len(arr) == len(ep) and arr[0].size <= 128
    }
    streams = getattr(ep, "streams", {})
    clouds = {c["name"] for c in ep.meta.get("cloud_parts", [])}
    if not clouds and ep.meta.get("cloud"):
        clouds.add("map")
    clouds.update(
        "stream:" + k for k, v in streams.items() if v.spec.type == "point_cloud"
    )
    targets = {
        "cloud": clouds,
        "layer": ({"robot"} if ep.robot else set())
        | {
            "stream:" + k
            for k, v in streams.items()
            if v.spec.type in ("gaussians", "mesh", "pose", "bbox3d")
        },
        "path": frozenset(ep.paths),
        "hand": {
            name
            for name in ep.paths
            if name in ("leftHand", "rightHand") and "ego" in ep.cameras
        },
        "skeleton": {k for k, v in streams.items() if v.spec.type == "skeleton"},
    }
    return len(ep), frozenset(ep.cameras), frozenset(streams), axes, targets


def check_styles(styles, cameras, axes, targets):
    for item in styles:
        if item.kind == "world":
            continue
        if item.kind == "trace":
            valid = item.axis < axes.get(item.name, 0)
        elif item.kind == "camera":
            valid = item.name in cameras
        else:
            valid = item.name in targets[item.kind]
        if not valid:
            raise ValueError(f"Unknown {item.kind} component: {item.name}")


def registration_spec(q):
    if bool(q.path) == bool(q.catalog_ids):
        raise ValueError("Select one local path or catalog_ids")
    spec = q.model_dump(exclude={"loader"})
    if q.loader is not None and (not q.loader or not q.path):
        raise ValueError("A loader requires a local path and version")
    if q.path:
        path = Path(q.path).expanduser().absolute()
        if path.is_symlink():
            raise ValueError("Register the actual source, not a link")
        spec["path"] = str(path.resolve(strict=True))
        from .loaders import pin

        if meta := pin(Path(spec["path"]), q.loader):
            spec["loader_pin"] = meta
    return spec


class Store:
    def __init__(self, db):
        self.db = db
        self._manifests = {}

    def get(self, group, key, default=None):
        row = self.db.execute(
            "SELECT doc FROM records WHERE kind=? AND id=?", (group, key)
        ).fetchone()
        if not row:
            if default is not None:
                return default
            raise ValueError(f"Unknown {group}: {key}")
        return json.loads(row[0])

    def all(self, group):
        return [
            json.loads(x[0])
            for x in self.db.execute(
                "SELECT doc FROM records WHERE kind=? ORDER BY rowid", (group,)
            )
        ]

    def write(self, group, key, obj, *, update=False):
        sql = "INSERT INTO records VALUES(?,?,?)"
        if update:
            sql += " ON CONFLICT(kind,id) DO UPDATE SET doc=excluded.doc"
        try:
            self.db.execute(sql, (group, key, encode(obj)))
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"Duplicate {group} {key}") from exc
        return obj

    def overview(self):
        drafts = {}
        for ident, raw in self.db.execute(
            "SELECT id,doc FROM records WHERE kind='draft'"
        ):
            d = json.loads(raw)
            if d["notes"] is not None:
                drafts[ident] = d["revision"]
        result = {
            "drafts": drafts,
            "repo_links": self.all("repo_link"),
            "snapshots": self.all("snapshot"),
            "recent": {r["release"]: r for r in self.all("recent")},
        } | {
            key: self.all(key)
            for key in ("dataset", "release", "project", "link", "run", "report")
        }

        deleted = {r["release"] for r in self.all("deleted")}
        if deleted:
            result["release"] = [
                r for r in result["release"] if r["release"] not in deleted
            ]
            heads = {r["dataset"]: r for r in result["release"]}
            result["dataset"] = [
                dict(
                    d,
                    release=heads[d["dataset"]]["release"],
                    title=heads[d["dataset"]]["title"],
                )
                for d in result["dataset"]
                if d["dataset"] in heads
            ]
            result["recent"] = {
                k: v for k, v in result["recent"].items() if k not in deleted
            }
        return result

    def release(self, name):
        if self.get("deleted", name, {}):
            raise ValueError("Deleted release: " + name)
        if name in self._manifests:
            return self._manifests[name]
        r = self.get("release", name)
        body = self.get("manifest", name)
        if digest(body) != r["digest"]:
            raise ValueError("Corrupt manifest: " + name)
        self._manifests[name] = body
        return body

    def publish(self, dataset, title, previous, body):
        old = self.get("dataset", dataset, {})
        if previous != old.get("version", 0):
            raise ValueError("Dataset version conflict. Refresh first.")
        version = previous + 1
        ref = f"{dataset}@r{version}"
        head = dict(dataset=dataset, title=title, version=version, release=ref)
        self.write("dataset", dataset, head, update=True)
        self.write("manifest", ref, body)
        episodes = {
            k: {a: v for a, v in val.items() if a != "notes"}
            | {"annotations": len(val["notes"])}
            for k, val in body["episodes"].items()
        }
        return self.write(
            "release",
            ref,
            dict(
                **head,
                created=now(),
                digest=digest(body),
                parents=body.get("parents", {}),
                artifacts=body.get("artifacts", {}),
                episodes=episodes,
            ),
        )

    def register(self, q):
        spec = registration_spec(q)
        self.write("source", q.dataset, spec)
        return self.source_release(spec, 0)

    def source_release(self, spec, previous):
        body, snapshot = scan(spec)
        body["spec"] = spec
        rows = {s.id: s for s in recordings(spec)}
        for entry in body["episodes"].values():
            if entry["family"] == "Primitives":
                from .primitives import load

                load(rows[entry["source"]])
            entry["notes"] = source_notes(rows[entry["source"]])
        if stamps(boundary(spec, rows.values())) != snapshot:
            raise ValueError("Source changed while reading its annotations")
        from .release_storage import source_boundaries

        head = self.publish(spec["dataset"], spec["title"], previous, body)
        self.write(
            "source_dirs",
            head["release"],
            dict(roots=source_boundaries(spec, rows.values())),
        )
        return head

    def refresh(self, q):
        spec = self.get("source", q.dataset)
        if q.loader is not None or spec.get("loader_pin", {}).get("kind") == "py":
            from .loaders import pin

            if not spec.get("path") or q.loader == "":
                raise ValueError("Expected path and loader ID")
            spec["loader_pin"] = pin(
                Path(spec["path"]), q.loader or spec["loader_pin"]["id"]
            )
            self.write("source", q.dataset, spec, update=True)
        return self.source_release(spec, q.previous)

    def roots(self, ref):
        todo = [ref]
        seen = set()
        while todo:
            name = todo.pop()
            if name in seen:
                continue
            seen.add(name)
            m = self.release(name)
            if "spec" in m:
                yield name, m
            for p, h in m.get("parents", {}).items():
                if self.get("release", p)["digest"] != h:
                    raise ValueError("Dependency digest mismatch")
                todo.append(p)

    def check(self, ref, *, interactive=False):
        changes = []
        unavailable = []
        snapshot = {}
        for key, h in self.release(ref).get("artifacts", {}).items():
            try:
                if artifact_store.checked(self, [key])[key] != h:
                    changes.append(
                        dict(artifact=key, reason="Artifact digest mismatch")
                    )
            except ValueError as exc:
                changes.append(dict(artifact=key, reason=str(exc)))
            except OSError as exc:
                unavailable.append(dict(artifact=key, reason=str(exc)))
        for name, root in self.roots(ref):
            try:
                current, stamp = scan(root["spec"], interactive=interactive)
                snapshot[name] = stamp
                old, new = root["files"], current["files"]
                for p in sorted(old.keys() | new.keys()):
                    if old.get(p) != new.get(p):
                        changes.append(
                            dict(
                                release=name,
                                path=p,
                                before=old.get(p),
                                after=new.get(p),
                            )
                        )
                if {k: v["identity"] for k, v in root["episodes"].items()} != {
                    k: v["identity"] for k, v in current["episodes"].items()
                }:
                    changes.append(
                        dict(
                            release=name, reason="episode membership or adapter changed"
                        )
                    )
            except (OSError, ValueError, KeyError) as ex:
                unavailable.append(dict(release=name, reason=str(ex)))
        status = "mismatch" if changes else "unknown" if unavailable else "match"
        return dict(
            release=ref,
            status=status,
            changes=changes,
            unavailable=unavailable,
            checked=now(),
        ), snapshot

    def verified(self, ref, *, interactive=False):
        check, stamp = self.check(ref, interactive=interactive)
        if check["status"] != "match":
            raise ValueError(f"Input {ref}: {check['status']}. Check workspace verify.")
        return stamp

    def verify(self, q):
        return self.check(q.release)[0]

    def manifest(self, q):
        m = dict(self.release(q.release))
        files = sorted(m.pop("files", {}).items())
        return dict(
            **m,
            release=q.release,
            digest=self.get("release", q.release)["digest"],
            files=dict(files[q.offset : q.offset + q.limit]),
            total=len(files),
        )

    def resolve(self, q):
        self.verified(q.release)
        return dict(
            release=q.release,
            digest=self.get("release", q.release)["digest"],
            episodes=self.release(q.release)["episodes"],
            artifacts={
                k: artifact_store.resolve(self, k)
                for k in self.release(q.release).get("artifacts", {})
            },
            sources={r: s["spec"] for r, s in self.roots(q.release)},
        )

    def source(self, ref, eid):
        item = self.release(ref)["episodes"][eid]
        spec = self.release(item.get("origin", ref))["spec"]
        return next(s for s in recordings(spec) if s.id == item["source"])

    def open(self, ref, eid, *, interactive=False):
        snapshot = self.verified(ref, interactive=interactive)
        src = self.source(ref, eid)
        from . import primitives

        ep = primitives.load(src) if src.family == "Primitives" else data.load(src)
        if not len(ep):
            raise ValueError("Empty episode")
        scopes = []
        for name, m in self.roots(ref):
            roots = boundary(m["spec"], recordings(m["spec"]))
            if stamps(roots) != snapshot[name]:
                raise ValueError("Source changed during read")
            scopes.append((roots, snapshot[name]))
        return release_data.sliced(
            ep, self.release(ref)["episodes"][eid].get("rows")
        ), scopes

    def derive(self, q):
        if self.get("source", q.dataset, {}):
            raise ValueError("Choose a separate derived dataset ID")
        if len(set(q.parents)) != len(q.parents):
            raise ValueError("Duplicate parent")
        parents = {}
        entries = {}
        sources = {}
        artifacts = artifact_store.checked(self, q.artifacts)
        for ref in q.parents:
            artifacts.update(self.release(ref).get("artifacts", {}))
            self.verified(ref)
            parents[ref] = self.get("release", ref)["digest"]
            for eid, ep in self.release(ref)["episodes"].items():
                if q.episodes and eid not in q.episodes:
                    continue
                if eid in entries:
                    raise ValueError("Duplicate episode across inputs: " + eid)
                entries[eid] = {"origin": ref, **ep}
                sources[eid] = ref
        if (
            not entries
            or set(q.episodes) - entries.keys()
            or set(q.drafts) - entries.keys()
        ):
            raise ValueError("Invalid episode selection")
        for eid, key in q.annotation_artifacts.items():
            if eid not in entries or eid in q.drafts:
                raise ValueError("Select one annotation source per episode")
            meta = self.get("artifact", key)
            paths = artifact_store.resolve(self, key)
            if (
                meta["type"] != "annotation"
                or len(paths) != 1
                or meta["bytes"] > 4 * 1024**2
            ):
                raise ValueError("Choose a single annotation JSON up to 4 MiB")
            raw = Path(next(iter(paths.values()))).read_bytes()
            import hashlib

            if (
                hashlib.sha256(raw).hexdigest()
                != next(iter(self.get("files", key).values()))["sha256"]
            ):
                raise ValueError("Annotation bytes changed")
            rows = json.loads(raw)
            if not isinstance(rows, list) or len(rows) > 10000:
                raise ValueError("Expected a list of annotations")
            notes = [Note.model_validate(row) for row in rows]
            ep, _ = self.open(sources[eid], eid)
            if any(n.start > n.end or n.end >= len(ep) for n in notes):
                raise ValueError("Invalid annotation bounds")
            entries[eid]["notes"] = [n.model_dump() for n in notes]
            entries[eid]["annotation_revision"] = dict(artifact=key)
            artifacts[key] = meta["digest"]
        for eid, version in q.drafts.items():
            ident = sources[eid] + "/" + eid
            d = self.get("draft", ident)
            if d["revision"] != version or d["notes"] is None:
                raise ValueError("Draft changed. Reload.")
            entries[eid]["notes"] = d["notes"]
            entries[eid]["annotation_revision"] = dict(
                release=sources[eid], draft=version
            )
            self.write(
                "draft", ident, dict(revision=version + 1, notes=None), update=True
            )
        if q.window:
            for eid, entry in entries.items():
                release_data.clip(self, sources[eid], eid, entry, q.window)
        result = self.publish(
            q.dataset,
            q.title,
            q.previous,
            dict(parents=parents, episodes=entries, artifacts=artifacts),
        )

        lifecycle.initialize(self, result["release"], parents, q.ttl)
        return result

    def search(self, q):
        hits = [
            dict(episode=eid, **n)
            for eid, ep in self.release(q.release)["episodes"].items()
            for n in ep["notes"]
            if (not q.type or n["type"] == q.type)
            and q.query.casefold() in n["text"].casefold()
        ]
        return dict(total=len(hits), items=hits[q.offset : q.offset + 100])

    def saved(self, ref, eid):
        ident = ref + "/" + eid
        entry = self.release(ref)["episodes"][eid]
        return dict(
            annotations=entry["notes"],
            draft=self.get("draft", ident, dict(revision=0, notes=None)),
            layouts=self.get("layouts", ident, {}),
        )

    def loader_schema(self, q):
        from .primitive_io import Manifest

        return Manifest.model_json_schema()

    def loaders(self, q):
        from .loaders import inventory

        return inventory()

    def primitive(self, q):
        from .primitives import extract

        return extract(self.open(q.release, q.episode, interactive=True)[0], q)

    def inspect(self, q):
        e, _ = self.open(q.release, q.episode, interactive=True)
        return dict(
            **self.saved(q.release, q.episode),
            frames=len(e),
            clock=e.clock,
            cameras=list(e.cameras),
            paths=list(e.paths),
            channels={
                k: dict(shape=list(v.shape), dtype=str(v.dtype))
                for k, v in e.arrays.items()
            },
            streams=[v.describe() for v in getattr(e, "streams", {}).values()],
            loader=e.src.options.get("loader"),
            points=e.meta.get("point_count", 0),
        )

    def sample(self, q):
        import numpy as np

        def values(a):
            if a.dtype.kind in "iub" or np.isfinite(a).all():
                return a.tolist()
            return np.where(np.isfinite(a), a, None).tolist()

        e, _ = self.open(q.release, q.episode, interactive=True)
        if q.start >= len(e):
            raise ValueError("Row out of bounds")
        sl = slice(q.start, q.start + q.count)
        rows = {}
        for name in q.channels or e.arrays:
            a = e.arrays[name]
            if not a.ndim or len(a) != len(e) or a[sl].size > 12800:
                if q.channels:
                    raise ValueError(
                        f"Select a smaller sample or a row-aligned signal: {name}"
                    )
                continue
            rows[name] = values(a[sl])
        return dict(clock=e.clock, start=q.start, t=values(e.t[sl]), channels=rows)

    def draft(self, q):
        current = self.saved(q.release, q.episode)["draft"]
        if q.previous != current["revision"]:
            raise ValueError("Draft conflict. Reload.")
        if q.notes is not None:
            ep, _ = self.open(q.release, q.episode)
            if any(n.start > n.end or n.end >= len(ep) for n in q.notes):
                raise ValueError("Invalid annotation bounds")
        return self.write(
            "draft",
            q.release + "/" + q.episode,
            dict(revision=q.previous + 1, notes=q.model_dump()["notes"]),
            update=True,
        )

    def layout_fields(self, q):
        key = (self.get("release", q.release)["digest"], q.episode)
        with _layout_lock:
            fields = _layouts.get(key)
            if fields is not None:
                _layouts.move_to_end(key)
        if fields is not None:
            self.verified(q.release, interactive=True)
            return fields
        ep, _ = self.open(q.release, q.episode, interactive=True)
        fields = _layout_fields(ep)
        with _layout_lock:
            _layouts[key] = fields
            if len(_layouts) > 128:
                _layouts.popitem(last=False)
        return fields

    def layout(self, q):
        history = self.saved(q.release, q.episode)["layouts"]
        versions = history.setdefault(q.name, [])
        if q.previous != len(versions):
            raise ValueError("Layout conflict. Reload.")
        traces = {
            (s.signal, s.axis) for chart in q.charts.values() for s in chart.series
        }
        if q.signal is not None:
            traces.add((q.signal, q.axis))
        if (
            q.images
            or q.styles
            or traces
            or q.camera is not None
            or q.stream is not None
            or q.reference
        ):
            length, cameras, streams, axes, targets = self.layout_fields(q)
            if not cameras.issuperset(q.images.values()):
                raise ValueError("Unknown image camera")
            check_styles(q.styles, cameras, axes, targets)
            if (
                q.stream is not None and q.stream not in streams
            ) or q.reference >= length:
                raise ValueError("Unknown stream or reference row")
            for name, axis in traces:
                if axis >= axes.get(name, 0):
                    raise ValueError("Invalid signal or dimension")
            if q.camera not in (None, "*") and q.camera not in cameras:
                raise ValueError("Unknown camera")
        record = dict(
            **q.model_dump(exclude={"previous"}), revision=q.previous + 1, created=now()
        )
        versions.append(record)
        self.write("layouts", q.release + "/" + q.episode, history, update=True)
        return record

    def restore(self, q):
        versions = self.saved(q.release, q.episode)["layouts"][q.name]
        return versions[q.revision - 1]

    def settings(self, q):
        return dict(
            home=str(util.STATE),
            artifacts=str(artifact_store.root()),
            workspace=str(util.STATE / "workspace" / "catalog.sqlite"),
            sources=str(data.W),
            bench=str(data.BENCH),
        )

    def select(self, q):
        stored = self.saved(q.release, q.episode)
        if q.name and q.name not in stored["layouts"]:
            raise ValueError("Unknown view")
        return self.write("recent", q.release, q.model_dump(), update=True)

    def project(self, q):
        from secrets import token_hex

        key = q.project or "prj_" + token_hex(10)
        return self.write("project", key, dict(q.model_dump(), project=key))

    def project_list(self, q):
        from .projects import summary

        return [summary(p) for p in self.all("project")]

    def project_context(self, q):
        from .projects import context, select

        return context(self, select(self, q.project), q.limit)

    def project_update(self, q):
        from .projects import update

        return update(self, q)

    def link(self, q):
        self.get("project", q.project)
        dataset = self.get("release", q.release)["dataset"]
        key = q.project + "/" + dataset
        if self.get("link", key, {}).get("release") != q.previous:
            raise ValueError("Project link conflict. Specify previous.")
        self.verified(q.release)
        return self.write(
            "link",
            key,
            dict(project=q.project, dataset=dataset, release=q.release),
            update=True,
        )

    def lineage(self, q):
        from .workspace_lineage import neighborhood

        return neighborhood(self, q)

    def job_lineage(self, q):
        from .lineage import describe

        info = describe(q.job)
        runs = []
        outputs = self.all("artifact")
        for row in self.all("run"):
            if row.get("job") != q.job:
                continue
            expected = row.get("job_receipt")
            if expected and expected != info["receipt_id"]:
                raise ValueError("Job receipt differs from the registered run")
            keys = ("project", "experiment", "run", "manifests", "artifact_pins")
            runs.append(
                dict(
                    {k: row.get(k) for k in keys},
                    pinned=bool(expected),
                    outputs={
                        a["artifact"]: a["digest"]
                        for a in outputs
                        if (a["project"], a["run"]) == (row["project"], row["run"])
                    },
                )
            )
        return dict(**info, runs=runs)

    def run(self, q):
        self.get("project", q.project)
        if not q.inputs and not q.artifacts:
            raise ValueError("Record at least one release or artifact input")
        pins = artifact_store.checked(self, q.artifacts)
        revisions = {}
        for key in q.snapshots:
            snap = self.get("snapshot", key)
            repo = snap["repository"]
            self.get("repo_link", q.project + "/" + repo)
            if repo in revisions:
                raise ValueError("Choose one snapshot per repository")
            revisions[repo] = snap
        manifests = {}
        for ref in q.inputs:
            release = self.get("release", ref)
            if self.get("link", q.project + "/" + release["dataset"])["release"] != ref:
                raise ValueError("Use an exact project pin")
            self.verified(ref)
            manifests[ref] = release["digest"]
            lifecycle.touch(self, ref)
        receipt = {}
        if q.job:
            from .jobs import status
            from .lineage import describe

            if status(q.job)["status"] == "completed":
                receipt["job_receipt"] = describe(q.job)["receipt_id"]
        return self.write(
            "run",
            q.project + "/" + q.run,
            dict(
                **q.model_dump(),
                **receipt,
                manifests=manifests,
                artifact_pins=pins,
                revisions=revisions,
                registered=now(),
                verification="checked-at-registration",
            ),
        )

    def report(self, q):
        for run in q.runs:
            self.get("run", q.project + "/" + run)
        path = Path(q.path).expanduser()
        if (
            path.suffix.lower() not in {".htm", ".html"}
            or not path.is_file()
            or path.stat().st_size > 16 * 1024**2
        ):
            raise ValueError("Use standalone UTF-8 HTML up to 16 MiB")
        html = path.read_text(encoding="utf-8")
        ident = q.project + "/" + q.report
        self.write("html", ident, html)
        return self.write(
            "report",
            ident,
            dict(
                **q.model_dump(exclude={"path"}), digest=digest(html), registered=now()
            ),
        )

    def read_report(self, q):
        key = q.project + "/" + q.report
        info = self.get("report", key)
        html = self.get("html", key)
        if digest(html) != info["digest"]:
            raise ValueError("Report digest mismatch")
        return dict(**info, html=html)


def transact(fn, write=False, *, seal=True):
    root = util.STATE / "workspace"
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        with (
            closing(sqlite3.connect(root / "catalog.sqlite", timeout=30)) as conn,
            conn,
        ):
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute(
                "CREATE TABLE IF NOT EXISTS records(kind TEXT,id TEXT,doc TEXT,PRIMARY KEY(kind,id))"
            )
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            result = fn(Store(conn))
            if seal:
                progress.seal()
            return result
    except sqlite3.Error as exc:
        raise ValueError(f"Workspace storage: {exc}") from exc


def execute(action, request, *, web=False):
    if action == "schema" and not web:
        return schema()
    if action not in ACTIONS or (web and action not in WEB):
        raise ValueError("Unknown workspace action")
    q = ACTIONS[action].model_validate(request)
    if web and (
        (action == "register" and q.path is not None)
        or getattr(q, "loader", None) is not None
    ):
        raise ValueError("File selection requires the local CLI")
    if action in OPERATOR_ACTIONS:
        from .operators import execute as operator_action

        return operator_action(action, q)
    if action in ("op-plan", "op-submit"):
        from .data_ops import execute as operation

        return operation(action, q, web=web)
    if action in VIEWS:
        from .view_store import execute as view_action

        return view_action(action, q)
    if action in ("usage-summary", "usage-history"):
        from .usage_store import read

        return read(action, q)
    if action == "tasks":
        return progress.query(q)
    if action == "cancel-task":
        return progress.cancel(q)
    if action in progress.TRACKED:
        return progress.run(action, q, lambda: _dispatch(action, q, web))
    return _dispatch(action, q, web)


def _dispatch(action, q, web):
    if action in {"remember-view", "viewer-state"}:
        from . import activity

        if action == "viewer-state":
            return activity.state(q)

        def validate(store):
            if q.project:
                store.get("project", q.project)
            else:
                v = q.viewer
                meta = store.get("release", v.release)
                if (
                    store.get("deleted", v.release, {})
                    or meta["digest"] != v.digest
                    or v.episode not in meta["episodes"]
                ):
                    raise ValueError("Unknown or stale viewport")

        transact(validate)
        return activity.remember(q)
    if action in LIFE:
        return transact(
            lambda s: lifecycle.dispatch(s, action, q, web), action not in LIFE_READ
        )
    if action in ("sample", "primitive", "resolve"):

        def read(s):
            result = getattr(s, action)(q)
            lifecycle.touch(s, q.release)
            return result

        return transact(read, True)
    if action == "list":
        return transact(lambda s: s.overview())
    return transact(
        lambda s: getattr(s, action.replace("-", "_"))(q),
        action
        in {
            "project",
            "project-update",
            "select",
            "link",
            "run",
            "report",
            "register",
            "refresh",
            "derive",
            "draft",
            "layout",
        },
    )
