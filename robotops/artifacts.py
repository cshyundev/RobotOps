"""Project-scoped evidence and a shared immutable store. No deletion API."""

import hashlib
import subprocess
from pathlib import Path
from uuid import uuid4

from . import artifact_store as objects
from .artifact_scan import git, inventory
from .artifact_schema import ACTIONS, READ
from .workspace import now, transact
from .workspace_inputs import digest


def relations(s, key):
    a = s.get("artifact", key)
    consumers = [x for x in s.all("run") if key in x.get("artifact_pins", {})]
    return dict(
        producer=s.get("run", a["project"] + "/" + a["run"]) if a["run"] else None,
        parents=a["inputs"],
        children=[x["artifact"] for x in s.all("artifact") if key in x["inputs"]],
        consumers=consumers,
        releases=[
            r["release"] for r in s.all("release") if key in r.get("artifacts", {})
        ],
        shared=[r["project"] for r in s.all("share") if r["artifact"] == key],
    )


def catalog(s):
    projects = {}
    for pair in s.all("share"):
        projects.setdefault(pair["artifact"], set()).add(pair["project"])
    for link in s.all("link"):
        for ident in s.get("release", link["release"]).get("artifacts", {}):
            projects.setdefault(ident, set()).add(link["project"])
    for run in s.all("run"):
        for ident in run.get("artifact_pins", {}):
            projects.setdefault(ident, set()).add(run["project"])
    return [
        dict(a, projects=sorted({a["project"]} | projects.get(a["artifact"], set())))
        for a in s.all("artifact")
    ]


def matches(a, q):
    """Apply the same producer and consumer scope to live and cached results."""
    if q.project and q.project not in a["projects"]:
        return False
    if q.type and q.type != a["type"] or q.tag and q.tag not in a["tags"]:
        return False
    if q.run and (q.run != a["run"] or q.project and a["project"] != q.project):
        return False
    if q.experiment and q.experiment != a["experiment"]:
        return False
    if q.repository and q.repository not in a["repositories"]:
        return False
    if q.query.casefold() not in str(a).casefold():
        return False
    return True


def lookup(s, q):
    items = []
    for a in reversed(catalog(s)):
        if not matches(a, q):
            continue
        items.append(a)
    return dict(total=len(items), items=items[q.offset : q.offset + q.limit])


def budget(s, gc):
    refs = set()
    for r in s.all("run"):
        refs.update(r.get("artifact_pins", {}))
    for r in s.all("release"):
        refs.update(r.get("artifacts", {}))
    for record in s.all("view_spec"):
        refs.update(
            b["source"]["artifact"]
            for b in record["spec"]["sources"]
            if b["source"]["kind"] == "artifact"
        )
    for pair in s.all("share"):
        refs.add(pair["artifact"])
    rows = s.all("artifact")
    for a in rows:
        refs.update(a["inputs"])
    logical = 0
    sizes = {}
    keep = set()
    candidates = []
    for a in rows:
        k = a["artifact"]
        logical += a["bytes"]
        content = {v["sha256"]: v["size"] for v in s.get("files", k).values()}
        sizes.update(content)
        if a["retention"] in ("temporary", "cache") and k not in refs:
            candidates.append(k)
        else:
            keep.update(content)
    if gc:
        return dict(
            dry_run=True,
            candidates=candidates,
            protected=sorted(refs),
            reclaimable_bytes=sum(v for k, v in sizes.items() if k not in keep),
        )
    return dict(
        artifacts=len(rows),
        objects=len(sizes),
        logical_bytes=logical,
        unique_bytes=sum(sizes.values()),
        deduplicated_bytes=logical - sum(sizes.values()),
    )


def repo(s, q):
    s.get("project", q.project)
    root = Path(q.path).expanduser().resolve(strict=True)
    if not (root / ".git").exists():
        raise ValueError("Choose a local Git worktree")
    records = s.all("repository")
    for x in records:
        if (x["repository"] == q.repository) != (x["path"] == str(root)):
            raise ValueError("Repository ID and path must be unique")
    entry = dict(repository=q.repository, path=str(root))
    s.write("repository", q.repository, entry, update=True)
    s.write(
        "repo_link",
        q.project + "/" + q.repository,
        dict(repository=q.repository, project=q.project),
        update=True,
    )
    return entry


def snapshot(s, key):
    path = Path(s.get("repository", key)["path"])
    try:
        rev = git(path, "rev-parse", "--verify", "HEAD").decode().strip()
        diff = git(
            path, "diff", "--no-textconv", "--no-ext-diff", "--binary", "HEAD", "--"
        )
        untracked = git(path, "ls-files", "--others", "--exclude-standard", "-z")
        if git(path, "rev-parse", "--verify", "HEAD").decode().strip() != rev:
            raise ValueError("Revision changed during capture")
    except (subprocess.SubprocessError, OSError) as exc:
        raise ValueError("Cannot snapshot repository") from exc
    body = dict(
        repository=key,
        commit=rev,
        dirty=bool(diff or untracked),
        tracked_diff_sha256=hashlib.sha256(diff).hexdigest(),
        untracked_count=untracked.count(b"\0"),
        captured=now(),
    )
    ident = "rev_" + digest(body)[:24]
    return s.write("snapshot", ident, dict(snapshot=ident, **body))


def publish(s, ident, info, source, stage):
    s.get("project", info["project"])
    run = s.get("run", info["project"] + "/" + info["run"]) if info["run"] else {}
    inputs = dict(run.get("artifact_pins", {}))
    for ref in run.get("inputs", []):
        inputs.update(s.get("release", ref).get("artifacts", {}))
    inputs.update(objects.checked(s, info.pop("inputs")))
    if inputs != objects.checked(s, inputs):
        raise ValueError("Input digest mismatch")
    files = objects.ingest(source, stage)
    version = 1 + sum(
        1
        for a in s.all("artifact")
        if (a["project"], a["name"]) == (info["project"], info["name"])
    )
    s.write("files", ident, files)
    return s.write(
        "artifact",
        ident,
        dict(
            **info,
            artifact=ident,
            version=version,
            created=now(),
            inputs=inputs,
            experiment=run.get("experiment"),
            datasets=run.get("manifests", {}),
            repositories=run.get("revisions", {}),
            digest=digest(files),
            files=len(files),
            bytes=sum(x["size"] for x in files.values()),
        ),
    )


def perform(s, action, q):
    if action == "repository":
        return repo(s, q)
    if action == "snapshot":
        return snapshot(s, q.repository)
    if action == "repositories":
        return dict(
            repositories=s.all("repository"),
            links=s.all("repo_link"),
            snapshots=s.all("snapshot"),
        )
    if action == "staging":
        return dict(items=s.all("stage"))
    if action == "search":
        return lookup(s, q)
    if action in ("usage", "gc"):
        return budget(s, action == "gc")
    if action in ("begin", "import"):
        ident = "art_" + uuid4().hex
        if action == "import":
            return publish(
                s,
                ident,
                q.model_dump(exclude={"path"}),
                Path(q.path).expanduser(),
                False,
            )
        s.get("project", q.project)
        if q.run:
            s.get("run", q.project + "/" + q.run)
        objects.checked(s, q.inputs)
        folder = objects.under("staging", ident, create=True)
        return s.write(
            "stage",
            ident,
            dict(artifact=ident, path=str(folder), request=q.model_dump()),
        )
    k = q.artifact
    if action == "commit":
        row = s.get("stage", k)
        folder = objects.under("staging", k)
        if row["path"] != str(folder):
            raise ValueError("Wrong staging volume")
        info = row["request"]
        if q.run:
            if info["run"] and info["run"] != q.run:
                raise ValueError("Run conflict")
            info["run"] = q.run
        out = publish(s, k, info, folder, True)
        s.db.execute("DELETE FROM records WHERE kind='stage' AND id=?", (k,))
        return out, s.get("files", k), folder
    a = s.get("artifact", k)
    if action == "inspect":
        return dict(
            **a,
            manifest=s.get("files", k),
            versions=[
                x["artifact"]
                for x in s.all("artifact")
                if x["project"] == a["project"] and x["name"] == a["name"]
            ],
        )
    if action == "lineage":
        return relations(s, k)
    if action == "share":
        s.get("project", q.project)
        objects.checked(s, [k])
        return s.write("share", q.project + "/" + k, q.model_dump(), update=True)
    if action == "retain":
        return s.write("artifact", k, dict(a, retention=q.retention), update=True)
    if action == "verify":
        return objects.verify(s, k)
    if action == "resolve":
        return dict(artifact=k, paths=objects.resolve(s, k))
    if action == "materialize":
        return objects.materialize(s, k, q.path)
    if action == "preview":
        return objects.preview(s, k, q.file)
    raise ValueError("Unknown action")


def execute(action, request, *, web=False):
    if action == "schema" and not web:
        return {name: cls.model_json_schema() for name, cls in ACTIONS.items()}
    if action not in ACTIONS or web and action not in READ | {"share"}:
        raise ValueError("Unsupported artifact action")
    q = ACTIONS[action].model_validate(request)
    if action == "scan":
        return inventory(q.roots)
    result = transact(
        lambda s: perform(s, action, q),
        action not in READ | {"repositories", "resolve", "materialize", "staging"},
    )
    if action == "commit":
        item, manifest, folder = result
        # Staging belongs to RobotOps. Only release these copies after the
        # publication transaction commits. Never touch input paths on import.
        item["staging_retained"] = not objects.finish_stage(folder, manifest)
        return item
    return result
