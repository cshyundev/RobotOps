"""Idempotent scans with input fingerprints, atomic episode results and HTML."""

import hashlib
import tempfile
from pathlib import Path

from .audit_view import render
from .checks import validate
from .data import catalog, load
from .records import AuditTotals, _digest, read_selection, validate_record
from .util import file_stamp, publish_files, read, sha, write


def summary(items, path, expected, deep, selection_sha256=None):
    stats = AuditTotals()
    for item in items:
        stats.add(item)
    data = dict(total=expected, deep=deep, **stats.fields())
    if selection_sha256 is not None:
        data["selection_sha256"] = selection_sha256
    body = render(items, data, sum("result_sha256" not in item for item in items))
    path.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=path) as tmp:
        stage = Path(tmp)
        (stage / "index.html").write_text(body, encoding="utf-8")
        write(stage / "summary.json", data)
        publish_files(stage, path, ("index.html", "summary.json"))
    return data


def fingerprint(e, deep):
    files = {e.src.path, *[v for v in e.cameras.values() if isinstance(v, Path)]}
    files.update(
        x
        for x in (
            e.robot.get("path"),
            e.src.options.get("info"),
            e.src.options.get("annotation"),
            e.meta.get("derived"),
            e.meta.get("sidecar"),
        )
        if x
    )
    stamps = []
    for x in sorted(map(Path, files)):
        if x.is_dir():
            xs = [x, *sorted(x.rglob("*"))]
        else:
            xs = [x]
        stamps.extend(file_stamp(f) for f in xs)
    return hashlib.sha256(
        repr(
            (
                e.src.options,
                stamps,
                deep,
                [
                    sha(Path(__file__).with_name(k + ".py"))
                    for k in ["checks", "data", "geometry", "signals"]
                ],
            )
        ).encode()
    ).hexdigest()


def audit(path, ids=None, deep=False, resume=False):
    import fcntl

    path = Path(path).resolve()
    path.mkdir(parents=True, exist_ok=True)
    with (path / ".audit.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as ex:
            raise RuntimeError(f"Audit already running in {path}") from ex
        return _audit(path, ids, deep, resume)


def _episode_result(src, id, deep, dest, resume):
    cached = {}
    if resume and dest.exists():
        try:
            row = read(dest)
            if (
                validate_record(row, selected=True) == id
                and row["family"] == src.family
            ):
                cached = row
        except ValueError:
            pass
    try:
        e = load(src)
        key = fingerprint(e, deep)
        if cached.get("fingerprint") == key:
            return cached
        item = dict(
            id=id,
            family=src.family,
            n=len(e),
            clock=e.clock,
            checks=validate(e, deep),
            fingerprint=key,
        )
    except Exception as ex:
        item = dict(
            id=id,
            family=src.family,
            n=0,
            checks=[
                dict(key="reader", status="FAIL", note=str(ex), frames=[], count=0)
            ],
        )
    # A storage error must not replace a good record with a reader failure.
    item["result_sha256"] = _digest(item)
    write(dest, item)
    return item


def _audit(path, ids, deep, resume):
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    has_summary = (path / "summary.json").exists()
    if has_summary and not resume:
        raise FileExistsError("Use a new output directory or --resume")
    selection_path = path / "selection.json"
    existing = set((path / "episodes").glob("*.json"))
    stored = read_selection(selection_path) if selection_path.exists() else None
    if stored is None and (has_summary or existing):
        raise ValueError(
            "Missing selection.json. Preserve the report and use a new output directory."
        )
    if stored and resume and has_summary:
        try:
            header = read(path / "summary.json")
        except ValueError:
            header = {}  # Reconstruct a truncated summary from the saved records.
        if (
            isinstance(header, dict)
            and "selection_sha256" in header
            and header["selection_sha256"] != _digest(stored)
        ):
            raise ValueError("Saved selection differs from the audit summary")
    if stored and resume and ids is None:
        ids = stored["ids"]
    rows = catalog()
    ids = list(rows) if ids is None else list(ids)
    if not ids or len(set(ids)) != len(ids):
        raise ValueError("Select at least one unique episode")
    missing = [k for k in ids if k not in rows]
    if missing:
        raise ValueError(f"Unavailable episodes: {missing[:5]}")
    if stored and (stored["ids"] != ids or stored["deep"] is not deep):
        raise ValueError(
            "Different selection or check mode. Use a separate output directory."
        )
    paths = {
        id: path / "episodes" / (hashlib.sha256(id.encode()).hexdigest()[:20] + ".json")
        for id in ids
    }
    if not existing.issubset(paths.values()):
        raise ValueError(
            "Unexpected audit records for this selection. Use a new output directory."
        )
    if stored is None or "result_sha256" not in stored:
        selection = {"ids": ids, "deep": deep}
        selection["result_sha256"] = _digest(selection)
        write(selection_path, selection)
        stored = selection
    items = []
    for i, id in enumerate(ids):
        item = _episode_result(rows[id], id, deep, paths[id], resume)
        items.append(item)
        print(
            f"{i + 1}/{len(ids)} {id} "
            + ",".join(
                c["key"] for c in item["checks"] if c["status"] in ("WARN", "FAIL")
            ),
            flush=True,
        )
        if deep or i % 20 == 0:
            summary(items, path, len(ids), deep, stored["result_sha256"])
    return summary(items, path, len(ids), deep, stored["result_sha256"])
