"""Shared invariants for saved audit rows, selection and summary totals."""

import hashlib
import json
from collections import Counter, defaultdict

from .util import read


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
        self.presentation = self.rows = self.completed = 0

    def add(self, item):
        counts = Counter(c["status"] for c in item["checks"])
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
            presentation_episodes=self.presentation,
            completed=self.completed,
            rows=self.rows,
            checks=dict(self.checks),
            families={f: dict(g) for f, g in self.families.items()},
        )

    def matches(self, header):
        # Compare JSON types too. Python otherwise treats 1, 1.0 and True as equal.
        for key, value in self.fields().items():
            if key in ("presentation_episodes", "families") and key not in header:
                continue
            if json.dumps(header.get(key), sort_keys=True) != json.dumps(
                value, sort_keys=True
            ):
                return False
        return True
