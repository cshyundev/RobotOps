"""Local, content-free usage ledger. Model counters and tool observations never add up."""

import hmac
import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from functools import cache
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from . import util
from .cli_help import release

_version = cache(release)

GROUPS = (
    "operation",
    "provider",
    "model",
    "provider_model",
    "client",
    "transport",
    "machine",
    "project",
    "release",
    "session",
    "version",
    "day",
    "encoding",
    "status",
)
LABEL = re.compile(r"[a-zA-Z0-9][\w.:@+-]{0,127}", re.ASCII)
FILTERS = (
    "client",
    "provider",
    "model",
    "transport",
    "operation",
    "machine",
    "project",
    "release",
    "version",
)


def label(value, default="unknown"):
    if (
        isinstance(value, str)
        and LABEL.fullmatch(value)
        and not value.lower().startswith(
            ("sk-", "sk_", "ghp_", "github_pat_", "xoxb-", "akia")
        )
    ):
        return value
    return default


def model_label(value, default="unknown"):
    # Some providers assign a namespace, e.g. org/model.
    if isinstance(value, str) and value.count("/") == 1 and len(value) <= 128:
        if all(label(part, None) for part in value.split("/")):
            return value
    return label(value, default)


class Query(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    days: int | None = Field(None, ge=1, le=36500)
    kind: Literal["tool", "model"] | None = None
    provider: str | None = None
    model: str | None = None
    client: str | None = None
    transport: str | None = None
    operation: str | None = None
    machine: str | None = None
    project: str | None = None
    release: str | None = None
    version: str | None = None
    session: str | None = Field(None, max_length=512)
    group_by: Literal[*GROUPS] = "operation"
    limit: int = Field(10, ge=1, le=100)
    before: int | None = Field(None, gt=0, le=2**63 - 1)


def root():
    return util.STATE / "usage"


def disabled():
    return os.environ.get("ROBOTOPS_USAGE", "").lower() in {"0", "false", "off"}


def settings():
    path = root() / "settings.json"
    data = util.read(path) if path.exists() else {}
    return {
        "enabled": data.get("enabled", True) and not disabled(),
        "encoding": data.get("encoding", "estimate"),
        "environment_disabled": disabled(),
    }


def storage_file(name):
    folder = root()
    path = folder / name
    if folder.is_symlink() or path.is_symlink():
        raise ValueError("Indirect usage storage")
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


@contextmanager
def database(*, automatic=False):
    path = storage_file("ledger.sqlite")
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    os.close(fd)
    with closing(sqlite3.connect(path, timeout=0.6 if automatic else 5)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA secure_delete=ON")
        db.execute(
            "CREATE TABLE IF NOT EXISTS metadata (name TEXT PRIMARY KEY, value BLOB)"
        )
        db.execute("""CREATE TABLE IF NOT EXISTS events (
          id INTEGER PRIMARY KEY AUTOINCREMENT, time REAL NOT NULL, kind TEXT NOT NULL,
          version TEXT, transport TEXT, client TEXT, provider TEXT, model TEXT, machine TEXT,
          project TEXT, release TEXT, session TEXT, operation TEXT, status TEXT, error TEXT,
          elapsed_ms REAL, request_bytes INTEGER, request_tokens INTEGER, response_bytes INTEGER, encoding TEXT,
          response_tokens INTEGER, request_key TEXT, response_key TEXT,
          event_key TEXT UNIQUE, input_tokens INTEGER, output_tokens INTEGER,
          cache_read INTEGER, cache_write INTEGER, reasoning INTEGER)""")
        db.execute("CREATE INDEX IF NOT EXISTS usage_time ON events(time)")
        row = db.execute("SELECT value FROM metadata WHERE name='key'").fetchone()
        if not row:
            db.execute(
                "INSERT OR IGNORE INTO metadata VALUES ('key',?)",
                (secrets.token_bytes(32),),
            )
            row = db.execute("SELECT value FROM metadata WHERE name='key'").fetchone()
        db.commit()
        yield db, row[0]


def fingerprint(key, *parts):
    raw = json.dumps(parts, sort_keys=True, default=str, separators=(",", ":")).encode()
    return hmac.digest(key, raw, "sha256").hex()[:32]


def record(db, key, values, *, event_id=None, session=None):
    row = dict(values)
    row.setdefault("version", _version())
    if session:
        row["session"] = fingerprint(key, "session", session)
    if event_id:
        row["event_key"] = fingerprint(key, "model", row["provider"], event_id)
        prior = db.execute(
            "SELECT * FROM events WHERE event_key=?", (row["event_key"],)
        ).fetchone()
        if prior:
            if any(
                prior[k] != v for k, v in row.items() if k not in {"version", "time"}
            ):
                raise ValueError("Conflicting usage for existing event ID")
            return False
    row.setdefault("time", time.time())
    # Keys are built by the two internal adapters, never taken from input JSON.
    db.execute(
        f"INSERT INTO events ({','.join(row)}) VALUES ({','.join('?' for _ in row)})",
        tuple(row.values()),
    )
    return True


def where(q, key):
    terms = []
    params = []
    for name in (*FILTERS, "kind"):
        value = getattr(q, name)
        if value is not None:
            terms.append(f"{name}=?")
            params.append(value)
    if q.session:
        terms.append("session=?")
        params.append(
            q.session[4:]
            if q.session.startswith("key:")
            else fingerprint(key, "session", q.session)
        )
    if q.days:
        terms.append("time>=?")
        params.append(time.time() - 86400 * q.days)
    if q.before:
        terms.append("id<?")
        params.append(q.before)
    return (" WHERE " + " AND ".join(terms) if terms else ""), params


_STATS = """count(*) events, round(avg(elapsed_ms),2) avg_ms,
 count(response_tokens) tool_calls, count(input_tokens) model_events,
 coalesce(sum(status='error'),0) failures,
 count(request_key)-count(DISTINCT request_key) repeated_requests,
 count(response_key)-count(DISTINCT response_key) repeated_responses,
 sum(request_tokens) request_tokens, sum(response_bytes) response_bytes, sum(response_tokens) response_tokens,
 sum(input_tokens) input_tokens, sum(output_tokens) output_tokens, sum(input_tokens+output_tokens) model_tokens,
 sum(cache_read) cache_read, sum(cache_write) cache_write, sum(reasoning) reasoning,
 count(cache_read) cache_read_events, count(cache_write) cache_write_events, count(reasoning) reasoning_events"""


def read(action, body):
    q = Query.model_validate(body)
    with database() as (db, key):
        clause, args = where(q, key)
        if action == "usage-history":
            rows = db.execute(
                "SELECT * FROM events" + clause + " ORDER BY id DESC LIMIT ?",
                (*args, q.limit + 1),
            ).fetchall()
            items = []
            for r in rows[: q.limit]:
                item = {
                    k: r[k]
                    for k in r.keys()
                    if r[k] is not None and not k.endswith("_key")
                }
                item["time"] = datetime.fromtimestamp(item["time"], UTC).isoformat()
                items.append(item)
            return dict(
                items=items, before=items[-1]["id"] if len(rows) > q.limit else None
            )
        group = {
            "day": "date(time,'unixepoch')",
            "provider_model": "provider || ' / ' || model",
        }.get(q.group_by, q.group_by)
        db.execute("BEGIN")
        total = dict(
            db.execute(f"SELECT {_STATS} FROM events" + clause, args).fetchone()
        )
        order = (
            "bucket DESC"
            if q.group_by == "day"
            else "response_tokens DESC, input_tokens DESC, events DESC, bucket"
        )
        rows = db.execute(
            f"SELECT {group} bucket,{_STATS} FROM events"
            + clause
            + f" GROUP BY 1 ORDER BY {order} LIMIT ?",
            (*args, q.limit + 1),
        ).fetchall()
        return dict(
            tracking=settings(),
            totals=total,
            group_by=q.group_by,
            items=[
                {
                    k: v
                    for k, v in dict(r).items()
                    if v is not None
                    and (
                        v
                        or k
                        in {
                            "bucket",
                            "response_tokens",
                            "input_tokens",
                            "output_tokens",
                            "model_tokens",
                            "cache_read",
                            "cache_write",
                            "reasoning",
                        }
                    )
                }
                for r in rows[: q.limit]
            ],
            more=len(rows) > q.limit,
        )


def prune(before, confirm):
    cutoff = datetime.strptime(before, "%Y-%m-%d").replace(tzinfo=UTC).timestamp()
    with database() as (db, _):
        db.execute("BEGIN IMMEDIATE")
        count = db.execute(
            "SELECT count(*) FROM events WHERE time<?", (cutoff,)
        ).fetchone()[0]
        if confirm:
            db.execute("DELETE FROM events WHERE time<?", (cutoff,))
    return dict(before_utc=before, events=count, deleted=confirm)
