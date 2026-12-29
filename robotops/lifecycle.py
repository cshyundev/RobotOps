"""Mutable retention and deletion receipts, separate from immutable manifests."""

import shutil
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

from . import release_storage as storage
from .workspace_inputs import digest


def now():
    return datetime.now(UTC)


def defaults(s):
    return s.get("policy", "retention", dict(days=30, agent_days=7))


def retention(ttl):
    if ttl == "forever":
        return dict(pinned=True, days=None, expires=None)
    if ttl.endswith("d"):
        days = int(ttl[:-1])
        return dict(
            pinned=False, days=days, expires=(now() + timedelta(days=days)).isoformat()
        )
    until = datetime.combine(date.fromisoformat(ttl), time.max, UTC)
    return dict(pinned=False, days=None, expires=until.isoformat())


def initialize(s, ref, parents, ttl):
    row = dict(
        release=ref,
        location=storage.placement(s, parents),
        last_used=None,
        **retention(ttl or str(defaults(s)["days"]) + "d"),
    )
    s.write("life", ref, row)


def touch(s, ref):
    life = s.get("life", ref, {})
    if life:
        life["last_used"] = now().isoformat()
        if life["days"]:
            life["expires"] = (now() + timedelta(days=life["days"])).isoformat()
        s.write("life", ref, life, update=True)


def status(life):
    if life["pinned"]:
        return "pinned"
    left = datetime.fromisoformat(life["expires"]) - now()
    return (
        "expired"
        if left <= timedelta()
        else "soon"
        if left <= timedelta(days=3)
        else "active"
    )


def info(s, meta, *, paths=False):
    ref = meta["release"]
    life = s.get("life", ref, {}) or dict(last_used=None, **retention("forever"))
    loc = life.get("location", {})
    item = life.get("managed", {})
    deleted = s.get("deleted", ref, {})
    result = dict(
        release=ref,
        title=meta["title"],
        created=meta["created"],
        digest=meta["digest"],
        source=not meta["parents"],
        parents=list(meta["parents"]),
        episodes=len(meta["episodes"]),
        status="deleted" if deleted else status(life),
        machine=loc.get("machine", "local"),
        bytes=0 if deleted and not deleted.get("pending") else item.get("bytes", 0),
        previous=s.get("dataset", meta["dataset"])["version"],
        **{k: life[k] for k in ("days", "expires", "last_used", "pinned")},
    )
    if deleted:
        result.update(deleted)
    if paths and loc:
        result["storage"] = loc["root"]
        if item and not deleted:
            result["path"] = str(Path(loc["root"]) / (item["id"] + ".zip"))
            result["sha256"] = item["sha256"]
    return result


def items(s, deleted=False):
    gone = {r["release"] for r in s.all("deleted")}
    return [info(s, m) for m in s.all("release") if (m["release"] in gone) == deleted]


def blockers(s, ref):
    from .jobs import status as job_status

    reasons = []
    gone = {r["release"] for r in s.all("deleted")}
    for m in s.all("release"):
        if ref in m["parents"] and m["release"] not in gone:
            reasons.append("Used by " + m["release"])
    for r in s.all("run"):
        if ref in r["inputs"] and r.get("job"):
            try:
                if job_status(r["job"])["status"] in (
                    "completed",
                    "failed",
                    "cancelled",
                    "canceled",
                ):
                    continue
            except (ValueError, OSError):
                pass
            reasons.append("Active or unknown job " + r["job"])
    return reasons


def plan(s, ref):
    receipt = s.get("deleted", ref, {})
    if not receipt.get("pending"):
        s.release(ref)
    meta = s.get("release", ref)
    life = s.get("life", ref, {})
    reasons = blockers(s, ref)
    if not meta["parents"]:
        reasons.append("Source snapshots are protected")
    elif life.get("pinned", True):
        reasons.append("Pinned release")
    projects = [r["project"] for r in s.all("link") if r["release"] == ref]
    present = False
    if not reasons and life.get("managed"):
        present = storage.validate(s, ref, life, pending=bool(receipt))
    view = dict(
        release=ref,
        digest=meta["digest"],
        projects=projects,
        bytes=life.get("managed", {}).get("bytes", 0) if present else 0,
        pending=bool(receipt),
        blocked=reasons,
    )
    affected = sorted(
        {
            v["view"]
            for v in s.all("view_spec")
            if any(b["source"].get("release") == ref for b in v["spec"]["sources"])
        }
    )
    if affected:
        view["views"] = affected
    return dict(**view, token=None if reasons else digest([view, life]))


def delete(s, q):
    if q.confirm != q.release:
        raise ValueError("Type the exact release ID to confirm")
    ref = q.release
    check = plan(s, ref)
    if check["blocked"] or check["token"] != q.token:
        raise ValueError("Deletion blocked or plan changed. Review a new plan.")
    life = s.get("life", ref)
    receipt = dict(
        release=ref,
        deleted_at=now().isoformat(),
        projects=check["projects"],
        removed_bytes=0,
        pending=bool(life.get("managed")),
    )
    if check["pending"]:
        receipt = s.get("deleted", ref)
    else:
        s.write("deleted", ref, receipt)
    for project in check["projects"]:
        s.db.execute(
            "DELETE FROM records WHERE kind='link' AND id=?",
            (project + "/" + ref.split("@")[0],),
        )
    if receipt["pending"]:
        # Persist the exact deletion intent before irreversible filesystem I/O.
        # On interruption keep a visible pending receipt. Never retry unattended.
        if not check["pending"]:
            s.db.commit()
            s.db.execute("BEGIN IMMEDIATE")
        if s.get("deleted", ref) != receipt:
            raise ValueError("Deletion already resolved")
        if check["bytes"]:
            storage.validate(s, ref, life, remove=True)
        elif storage.validate(s, ref, life, pending=True):
            raise ValueError("Storage changed. Review a new plan.")
        receipt.update(removed_bytes=check["bytes"], pending=False)
        s.write("deleted", ref, receipt, update=True)
    return receipt


def change(s, q, meta):
    ref = q.release
    s.release(ref)
    if not meta["parents"]:
        raise ValueError("Source snapshots are protected")
    life = s.get("life", ref, {})
    if not life:
        initialize(s, ref, meta["parents"], "forever")
        life = s.get("life", ref)
    if (q.ttl is not None) != (q.operation == "set") or (q.days is not None) != (
        q.operation == "extend"
    ):
        raise ValueError("Use ttl with set and days with extend")
    if q.operation == "use":
        s.verified(ref)
        touch(s, ref)
        return
    if q.operation == "extend":
        if life["pinned"]:
            raise ValueError("Set retention first")
        until = max(now(), datetime.fromisoformat(life["expires"])) + timedelta(
            days=q.days
        )
        life.update(days=None, expires=until.isoformat())
    elif q.operation == "expire":
        if life["pinned"]:
            raise ValueError("Set retention first")
        life.update(days=None, expires=now().isoformat())
    else:
        life.update(retention(q.ttl or "forever"))
    s.write("life", ref, life, update=True)


def notifications(s):
    seen = {r["id"] for r in s.all("read")}
    events = []
    volumes = set()

    def add(kind, row):
        key = digest([kind, row["release"], row["expires"]])
        events.append(
            dict(
                id=key,
                kind=kind,
                read=key in seen,
                release=row["release"],
                expires=row["expires"],
                bytes=row["bytes"],
            )
        )

    for row in items(s):
        if row["status"] in ("soon", "expired"):
            add(row["status"], row)
        loc = s.get("life", row["release"], {}).get("location")
        if loc and loc["base"][0] not in volumes:
            volumes.add(loc["base"][0])
            try:
                base = Path(loc["root"]).parent
                if storage.identity(base.stat()) != loc["base"]:
                    add("offline", row)
                    continue
                volume = shutil.disk_usage(base)
                if volume.free < min(10 * 1024**3, volume.total // 20):
                    add("low-space", row)
            except OSError:
                add("offline", row)
    for row in s.all("deleted"):
        if row["pending"]:
            add("pending", info(s, s.get("release", row["release"])))
    return dict(unread=sum(not e["read"] for e in events), items=events)


def dispatch(s, action, q, web):
    if action == "release-defaults":
        return defaults(s)
    if action == "set-defaults":
        return s.write("policy", "retention", q.model_dump(), update=True)
    if action == "notifications":
        return notifications(s)
    if action == "mark-read":
        for event in notifications(s)["items"]:
            if event["id"] in q.ids:
                s.write("read", event["id"], dict(id=event["id"]), update=True)
        return notifications(s)
    if action == "release-list":
        return [
            r for r in items(s, q.deleted) if not q.expired or r["status"] == "expired"
        ]
    if action == "cleanup":
        rows = [
            dict(row, blocked=blockers(s, row["release"]))
            for row in items(s)
            if row["status"] == "expired"
        ]
        for row in rows:
            if row["blocked"] or not row["bytes"]:
                continue
            try:
                ref = row["release"]
                storage.validate(s, ref, s.get("life", ref))
            except (OSError, ValueError):
                row["blocked"].append("Storage unavailable or changed")
        rows.sort(key=lambda x: (x["last_used"] or x["created"], -x["bytes"]))
        return dict(
            dry_run=True,
            items=rows,
            bytes=sum(r["bytes"] for r in rows if not r["blocked"]),
        )
    ref = q.release
    meta = s.get("release", ref)
    if action == "release-info":
        return info(s, meta, paths=not web)
    if action == "delete-plan":
        return plan(s, ref)
    if action == "delete-release":
        return delete(s, q)
    if action == "recreate":
        gone = s.get("deleted", ref)
        body = s.get("manifest", ref)
        if gone["pending"] or digest(body) != meta["digest"] or not meta["parents"]:
            raise ValueError("Unverified recipe")
        for p, h in body["parents"].items():
            s.verified(p)
            if s.get("release", p)["digest"] != h:
                raise ValueError("Parent changed")
        new = s.publish(meta["dataset"], meta["title"], q.previous, body)
        s.verified(new["release"])
        initialize(s, new["release"], body["parents"], q.ttl)
        return new
    s.release(ref)
    if action == "release-recipe":
        from .release_data import recipe

        return recipe(s, ref)
    if action == "export-copy":
        from uuid import uuid4

        from .workspace_schema import Export

        life = s.get("life", ref)
        loc = life["location"]
        base = Path(loc["root"]).parent
        if storage.identity(base.stat()) != loc["base"] or base.resolve() != base:
            raise ValueError("Release volume unavailable")
        out = base / (ref + "-" + uuid4().hex[:12] + ".zip")
        copy = storage.export(s, Export(release=ref, out=str(out)))
        touch(s, ref)
        return dict(name=out.name, bytes=copy["bytes"], sha256=copy["sha256"])
    if action == "retention":
        change(s, q, meta)
    elif action == "materialize":
        if not meta["parents"]:
            raise ValueError("Create a derived release first")
        if not s.get("life", ref, {}):
            initialize(s, ref, meta["parents"], "forever")
        life = s.get("life", ref)
        if "managed" in life:
            storage.validate(s, ref, life)
        else:
            life["managed"] = storage.pack(s, ref, life["location"])
            s.write("life", ref, life, update=True)
        touch(s, ref)
    elif action == "release-export":
        result = storage.export(s, q)
        if q.format == "zip":
            touch(s, ref)
        return result
    else:
        raise ValueError("Unknown lifecycle action")
    return info(s, meta, paths=not web)
