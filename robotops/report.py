"""Idempotent scans with input fingerprints, atomic episode results and HTML."""

import hashlib
import tempfile
from pathlib import Path

import numpy as np

from .audit_inputs import combined, input_fingerprint, rules_fingerprint
from .audit_view import render
from .checks import validate
from .data import catalog, load
from .records import AuditTotals, _digest, read_selection, validate_record
from .util import publish_files, read, write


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
        html = body.encode("utf-8")
        data["html_sha256"] = hashlib.sha256(html).hexdigest()
        (stage / "index.html").write_bytes(html)
        write(stage / "summary.json", data)
        publish_files(stage, path, ("index.html", "summary.json"))
    return data


def fingerprint(e, deep):
    return combined(input_fingerprint(e.src), rules_fingerprint(deep))


def audit(path, ids=None, deep=False, resume=False, *, selection_sha256=None):
    import fcntl

    path = Path(path).resolve()
    if selection_sha256 is not None:
        if not resume:
            raise ValueError("--selection-sha256 requires --resume")
        if not path.is_dir():
            raise ValueError("Missing audit folder for saved selection")
    path.mkdir(parents=True, exist_ok=True)
    with (path / ".audit.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as ex:
            raise RuntimeError(f"Audit already running in {path}") from ex
        return _audit(path, ids, deep, resume, selection_sha256)


def _row_axis(e, checks):
    """Identify ordered numeric timestamps and optional explicit frame numbers."""
    if not len(e) or any(
        c["key"] in {"clock", "timestamp.finite", "frame_index"}
        and c["status"] == "FAIL"
        for c in checks
    ):
        return None
    digest = hashlib.sha256(b"robotops.axis.v1")
    for key, values in (("time", e.t), ("frame_index", e.arrays.get("frame_index"))):
        if values is None:
            continue
        x = np.asarray(values)
        if (
            x.shape not in ((len(e),), (len(e), 1))
            or x.dtype.kind not in "iuf"
            or not np.isfinite(x).all()
        ):
            return None
        x = x.reshape(-1)
        if not (x[1:] > x[:-1]).all():
            return None
        # Equal small numbers share a representation across file formats.
        # Sub-nanosecond and high counter bits must survive a round trip.
        if (
            x.dtype.kind in "iu"
            and x.dtype.itemsize == 8
            and (int(x.max()) >= 2**53 or int(x.min()) <= -(2**53))
        ):
            data = x.astype("<u8" if int(x.min()) >= 0 else "<i8", copy=False)
        else:
            data = x.astype("<f8", copy=True)
            if x.dtype.itemsize > 8 and not np.array_equal(x, data):
                return None
            data[data == 0] = 0.0
        digest.update(f"{key}/{data.dtype.str}/{len(data)}/".encode())
        digest.update(np.ascontiguousarray(data))
    return digest.hexdigest()


def _episode_result(src, id, deep, dest, resume, rules):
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
        inputs = input_fingerprint(src)
        key = combined(inputs, rules)
        if (
            cached.get("input_fingerprint") == inputs
            and cached.get("rules_fingerprint") == rules
        ):
            return cached
        e = load(src)
        item = dict(
            id=id,
            family=src.family,
            n=len(e),
            clock=e.clock,
            checks=validate(e, deep),
            fingerprint=key,
            input_fingerprint=inputs,
            rules_fingerprint=rules,
        )
        item["axis_sha256"] = _row_axis(e, item["checks"])
        if input_fingerprint(src) != inputs:
            raise ValueError("Source changed during audit. Retry with --resume")
        validate_record(item, selected=False)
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


def prepare_audit(path, ids, deep, resume, selection_sha256=None):
    """Resolve the requested selection without starting a scan or writing reports."""
    has_summary = (path / "summary.json").exists()
    if has_summary and not resume:
        raise FileExistsError("Use a new output directory or --resume")
    selection_path = path / "selection.json"
    existing = set((path / "episodes").glob("*.json"))
    stored = read_selection(selection_path) if selection_path.exists() else None
    if selection_sha256 is not None and (
        stored is None or _digest(stored) != selection_sha256
    ):
        raise ValueError(
            "Saved selection.json is missing or changed. Check the selected episodes before resuming."
        )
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
    return stored, rows, ids, paths


def _audit(path, ids, deep, resume, selection_sha256=None):
    stored, rows, ids, paths = prepare_audit(path, ids, deep, resume, selection_sha256)
    selection_path = path / "selection.json"
    if stored is None or "result_sha256" not in stored:
        selection = {"ids": ids, "deep": deep}
        selection["result_sha256"] = _digest(selection)
        write(selection_path, selection)
        stored = selection
    items = []
    rules = rules_fingerprint(deep)
    for i, id in enumerate(ids):
        item = _episode_result(rows[id], id, deep, paths[id], resume, rules)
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
