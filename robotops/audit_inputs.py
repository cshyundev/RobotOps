"""Source and validator identities for read-only checks and episode-level audit reuse."""

import hashlib
import json
from pathlib import Path

from . import data
from .util import file_stamp, sha


def _identity(value):
    payload = json.dumps(
        value, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":")
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def dependencies(src):
    """Also track absent optional inputs so adding a sidecar invalidates a result."""
    path = src.path
    ext = path.suffix.lower()
    files = {path}
    opts = src.options
    files.update(Path(p) for p in opts.get("videos", {}).values())
    files.update(Path(opts[k]) for k in ("info", "annotation") if opts.get(k))
    if src.family == "UMI":
        files.update(
            [
                data.U / ("reports/cup_%03d/robots/panda.npz" % opts["ep"]),
                data.ROBOTS / "panda/panda.urdf",
            ]
        )
    elif src.family == "DexUMI":
        files.add(path.with_suffix(""))
    elif ext == ".mp4":
        if not opts.get("annotation"):
            files.add(path.with_suffix(".json"))
    elif ext == ".parquet":
        if src.family in ("Local", "ALOHA"):
            files.add(path.with_suffix(".mp4"))
        if src.family == "ALOHA":
            files.add(path.parent / "info.json")
        if src.family == "G1":
            files.add(data.ROBOTS / "g1/g1_29dof.urdf")
    elif ext in (".h5", ".hdf5", ".npz", ".zarr"):
        files.add(path.with_suffix(".mp4"))
        if ext == ".npz":
            files.add(path.with_name("metadata.json"))
    return sorted(files)


def input_fingerprint(src):
    stamps = []
    for path in dependencies(src):
        stamps.append(file_stamp(path))
        if path.is_dir():
            stamps.extend(file_stamp(item) for item in sorted(path.rglob("*")))
    return _identity((src.id, src.family, src.options, stamps))


def rules_fingerprint(deep):
    rules = ("checks", "data", "geometry", "signals", "audit_inputs")
    return _identity((deep, [sha(Path(__file__).with_name(k + ".py")) for k in rules]))


def combined(inputs, rules):
    return _identity((inputs, rules))


def compare_sources(records, catalog, deep):
    rules = rules_fingerprint(deep)
    differences = []
    for name, saved in sorted(records.items()):
        src = catalog.get(name)
        if not saved.get("fingerprint"):
            reason = "no_fingerprint"
        elif not saved.get("input_fingerprint"):
            reason = "legacy_fingerprint"
        elif src is None:
            reason = "unavailable"
        else:
            try:
                if not src.path.exists():
                    reason = "unavailable"
                else:
                    changed = input_fingerprint(src) != saved["input_fingerprint"]
                    updated = rules != saved["rules_fingerprint"]
                    if not changed and not updated:
                        continue
                    reason = "changed_source" if changed else "changed_rules"
                    if updated and changed:
                        reason = "changed_source_and_rules"
            except OSError:
                reason = "unreadable"
        differences.append(dict(id=name, reason=reason))
    return dict(matched=len(records) - len(differences), differences=differences)
