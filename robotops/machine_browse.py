"""Read-only discovery. A row is scoped by machine, workspace owner and exact ID."""

from collections import Counter

from . import workspace
from .machine_api import node_id


def _local(store, kind):
    if kind == "project":
        return dict(
            project=store.all("project"),
            run=[
                dict(project=project)
                for (project,) in store.db.execute(
                    "SELECT json_extract(doc,'$.project') FROM records WHERE kind='run'"
                )
            ],
        )
    deleted = {r["release"] for r in store.all("deleted")}
    # Dataset.version can point past the visible head after a deletion.
    heads = {}
    for (ref,) in store.db.execute(
        "SELECT id FROM records WHERE kind='release' ORDER BY rowid DESC"
    ):
        dataset = ref.split("@", 1)[0]
        if ref not in deleted and dataset not in heads:
            heads[dataset] = store.get("release", ref)
    return dict(dataset=store.all("dataset"), release=list(heads.values()))


def _rows(doc, kind, sources, archived=False):
    if kind == "project":
        counts = Counter(run["project"] for run in doc["run"])
        for p in doc["project"]:
            if p.get("archived", False) != archived:
                continue
            yield dict(
                id=p["project"],
                title=p["title"],
                runs=counts[p["project"]],
                goal=p.get("goal", "")[:200],
            )
        return
    heads = {r["dataset"]: r for r in doc["release"]}
    for dataset in doc["dataset"]:
        head = heads.get(dataset["dataset"])
        if not head or (sources and head.get("parents")):
            continue
        episodes = head["episodes"]
        families = head.get("families", [])
        if isinstance(episodes, dict):
            families = sorted({e["family"] for e in episodes.values()})
            episodes = len(episodes)
        yield dict(
            id=head["dataset"],
            title=head["title"],
            release=head["release"],
            episodes=episodes,
            families=families,
            source=not head.get("parents"),
        )


def browse(q, connected):
    local = node_id()
    needle = q.query.strip().casefold()

    def read(store):
        machines = []
        items = []
        total = 0
        has_archived = False
        profiles = [
            dict(machine="local", owner=local, enabled=True),
            *store.all("machine"),
        ]
        if q.machine and not any(p["machine"] == q.machine for p in profiles):
            raise ValueError("Unknown machine")
        for profile in profiles:
            name = profile["machine"]
            owner = profile["owner"]
            remote = name != "local"
            scope = dict(
                machine=name,
                owner=owner,
                enabled=profile["enabled"],
                connected=not remote or connected(profile),
                cached=remote,
                synced=None,
                count=0,
            )
            machines.append(scope)
            if remote:
                doc = store.get("machine_cache", name, {})
                if not doc:
                    continue
                if not owner or owner != doc.get("owner"):
                    scope["error"] = "Cached identity mismatch"
                    continue
                scope["synced"] = doc["synced"]
            else:
                doc = _local(store, q.kind)
            if q.kind == "project" and (not q.machine or name == q.machine):
                has_archived |= any(p.get("archived", False) for p in doc["project"])
            for row in _rows(doc, q.kind, q.sources, q.archived):
                scope["count"] += 1
                terms = [
                    name,
                    row["id"],
                    row["title"],
                    row.get("release", ""),
                    row.get("goal", ""),
                    *row.get("families", []),
                ]
                if q.machine and name != q.machine:
                    continue
                if needle and needle not in " ".join(terms).casefold():
                    continue
                if q.offset <= total < q.offset + q.limit:
                    items.append(dict(machine=name, owner=owner, cached=remote, **row))
                total += 1
        result = dict(kind=q.kind, machines=machines, total=total, items=items)
        if has_archived:
            result["has_archived"] = True
        return result

    return workspace.transact(read)
