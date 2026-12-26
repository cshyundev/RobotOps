"""Shared invariants for saved audit rows, selection and summary totals."""

import fcntl
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from .util import file_stamp, read, sha


def _digest(row):
    canonical = json.dumps(
        {k: v for k, v in row.items() if k != "result_sha256"},
        sort_keys=True,
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def read_selection(path):
    stored = read(path)
    if (
        not isinstance(stored, dict)
        or type(stored.get("deep")) is not bool
        or not isinstance(stored.get("ids"), list)
        or not stored["ids"]
        or not all(isinstance(k, str) and k for k in stored["ids"])
        or len(set(stored["ids"])) != len(stored["ids"])
        or ("result_sha256" in stored and stored["result_sha256"] != _digest(stored))
    ):
        raise ValueError("Invalid selection.json")
    return stored


def checked_selection(folder, header):
    path = folder / "selection.json"
    if not path.exists():
        if "selection_sha256" in header:
            raise ValueError("Missing selection.json")
        return None
    stored = read_selection(path)
    if (
        stored["deep"] is not header["deep"]
        or len(stored["ids"]) != header["total"]
        or (
            "selection_sha256" in header
            and header["selection_sha256"] != _digest(stored)
        )
    ):
        raise ValueError("Audit selection mismatch")
    return set(stored["ids"])


def validate_record(item, *, selected, strict=True):
    """Allow sparse historical records only in the read-only issue viewer."""
    if (
        not isinstance(item, dict)
        or not isinstance(item.get("id"), str)
        or not item["id"]
        or not isinstance(item.get("checks"), list)
        or not item["checks"]
        or ((strict or "family" in item) and not isinstance(item.get("family"), str))
        or (item.get("clock") is not None and not isinstance(item["clock"], str))
        or (
            (strict or "n" in item)
            and (type(item.get("n")) is not int or item["n"] < 0)
        )
    ):
        raise ValueError("Invalid audit episode")
    name = item["id"]
    if "result_sha256" in item and item["result_sha256"] != _digest(item):
        raise ValueError(f"Changed audit record: {name}")
    axis = item.get("axis_sha256")
    if axis is not None and (
        not isinstance(axis, str) or not re.fullmatch(r"[0-9a-f]{64}", axis)
    ):
        raise ValueError(f"Invalid audit axis fingerprint: {name}")
    if "input_fingerprint" in item or "rules_fingerprint" in item:
        from .audit_inputs import combined

        inputs, rules = item.get("input_fingerprint"), item.get("rules_fingerprint")
        if not all(
            isinstance(token, str) and re.fullmatch(r"[0-9a-f]{64}", token)
            for token in (inputs, rules)
        ) or item.get("fingerprint") != combined(inputs, rules):
            raise ValueError(f"Invalid audit fingerprint: {name}")
    seen = set()
    for c in item["checks"]:
        if (
            not isinstance(c, dict)
            or not isinstance(c.get("key"), str)
            or not c["key"]
            or c["key"] in seen
            or c.get("status") not in ("PASS", "SKIP", "WARN", "FAIL")
            or not isinstance(c.get("note"), str)
            or type(c.get("count")) is not int
            or not isinstance(c.get("frames"), list)
            or c["count"] != len(c["frames"])
            or (c["status"] in ("PASS", "SKIP") and c["frames"])
        ):
            raise ValueError(f"Invalid or duplicate check: {name}")
        seen.add(c["key"])
        last = -1
        for i in c["frames"]:
            if type(i) is not int or i <= last or ("n" in item and i >= item["n"]):
                raise ValueError(f"Invalid frame in {name} · {c['key']}")
            last = i
    # Prior reader failures had no source fingerprint or result digest.
    legacy_failure = (
        seen == {"reader"}
        and item.get("n") == 0
        and "fingerprint" not in item
        and item["checks"][0]["status"] == "FAIL"
    )
    if selected and "result_sha256" not in item and not legacy_failure:
        raise ValueError(f"Missing result digest: {name}")
    return name


class AuditTotals:
    def __init__(self):
        self.checks = Counter()
        self.families = defaultdict(Counter)
        self.records = {}
        self.presentation = self.rows = self.completed = 0

    def add(self, item):
        counts = Counter(c["status"] for c in item["checks"])
        self.records[item["id"]] = item.get("result_sha256") or _digest(item)
        self.checks.update(counts)
        self.presentation += int(item.get("clock") == "presentation")
        self.rows += item.get("n", 0)
        self.completed += 1
        g = self.families[item.get("family")]
        g["ep"] += 1
        g["n"] += item.get("n", 0)
        g.update(counts)
        g["ep_fail"] += int(bool(counts["FAIL"]))
        g["ep_warn"] += int(bool(counts["WARN"]))
        return counts

    def fields(self):
        return dict(
            records_sha256=_digest({"records": self.records}),
            presentation_episodes=self.presentation,
            completed=self.completed,
            rows=self.rows,
            checks=dict(self.checks),
            families={f: dict(g) for f, g in self.families.items()},
        )

    def matches(self, header):
        # Compare JSON types too. Python otherwise treats 1, 1.0 and True as equal.
        for key, value in self.fields().items():
            if (
                key in ("presentation_episodes", "families", "records_sha256")
                and key not in header
            ):
                continue
            if json.dumps(header.get(key), sort_keys=True) != json.dumps(
                value, sort_keys=True
            ):
                return False
        return True


def audit_running(path):
    """Detect direct scans and jobs using the same exclusive writer lock."""
    try:
        with (path / ".audit.lock").open("rb") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
    except FileNotFoundError:
        pass
    return False


def check_html(folder, header):
    """Return False for legacy JSON and reject missing or mismatched saved pages."""
    if "html_sha256" not in header:
        return False
    page = folder / "index.html"
    expected = header["html_sha256"]
    if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ValueError("Invalid html_sha256 in summary.json")
    before = file_stamp(page)
    if (
        page.is_symlink()
        or not page.is_file()
        or sha(page) != expected
        or file_stamp(page) != before
    ):
        raise ValueError(
            f"Missing or changed index.html: {page}. "
            "Use robotctl report AUDIT NEW.html to recover a separate copy from JSON."
        )
    return True


def load_complete(path, *, with_fingerprints=False, verify_html=False):
    path = Path(path)
    if audit_running(path):
        raise ValueError(f"Audit still running: {path}")
    stamp = file_stamp(path / "summary.json")
    header = read(path / "summary.json")
    if (
        not isinstance(header, dict)
        or type(header.get("deep")) is not bool
        or type(header.get("total")) is not int
        or header["total"] < 1
        or type(header.get("completed")) is not int
        or type(header.get("rows")) is not int
        or not isinstance(header.get("checks"), dict)
        or any(type(v) is not int for v in header["checks"].values())
        or header.get("completed") != header["total"]
    ):
        raise ValueError(f"Expected a complete audit: {path}")
    selection = checked_selection(path, header)
    stats = AuditTotals()
    items = {}
    checks = {}
    missing_hashes = 0
    for file in sorted((path / "episodes").glob("*.json")):
        item = read(file)
        name = validate_record(item, selected=selection is not None)
        if name in items:
            raise ValueError(f"Duplicate episode: {file}")
        stats.add(item)
        missing_hashes += int("result_sha256" not in item)
        items[name] = {k: item.get(k) for k in ("family", "n", "clock")}
        if with_fingerprints:
            if "axis_sha256" in item:
                items[name]["axis_sha256"] = item["axis_sha256"]
            for key in ("fingerprint", "input_fingerprint", "rules_fingerprint"):
                items[name][key] = item.get(key)
        for c in item["checks"]:
            checks[name, c["key"]] = c
    if selection is not None and selection != items.keys():
        raise ValueError(f"Selection mismatch: {path}")
    if not stats.matches(header):
        raise ValueError(f"Summary does not match episodes: {path}")
    info = dict(
        deep=header["deep"],
        episodes=len(items),
        rows=header["rows"],
        checks=dict(stats.checks),
        without_digest=missing_hashes,
    )
    if verify_html:
        info["html_verified"] = check_html(path, header)
    if audit_running(path) or stamp != file_stamp(path / "summary.json"):
        raise ValueError(f"Audit changed during verification: {path}")
    return info, items, checks


def frame_ranges(frames):
    start = last = frames[0]
    groups = []
    for i in frames[1:]:
        if i > last + 1:
            groups.append((start, last))
            start = i
        last = i
    groups.append((start, last))
    return ", ".join(str(a) if a == b else f"{a}–{b}" for a, b in groups)
