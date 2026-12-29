"""Explicit, local ingestion of final provider counters. Never persist raw events."""

import json
import time
from datetime import datetime

from . import usage_store as store

FORMATS = ("normalized", "openai", "anthropic", "codex", "claude-code", "gemini")
MAX_LINE = 16 * 1024**2


def count(obj, name, required=False):
    n = obj.get(name)
    if n is None and not required:
        return None
    if type(n) is not int or not 0 <= n <= 10**12:
        raise ValueError("Missing or invalid token count")
    return n


def parse_usage(fmt, u):
    """Input includes cache reads/writes. Output includes reasoning when reported."""
    write = reason = None
    if fmt == "gemini":
        inp = count(u, "promptTokenCount", True) + (
            count(u, "toolUsePromptTokenCount") or 0
        )
        reason = count(u, "thoughtsTokenCount")
        out = count(u, "candidatesTokenCount", True) + (reason or 0)
        cache = count(u, "cachedContentTokenCount")
    elif fmt == "openai" and "prompt_tokens" in u:
        inp = count(u, "prompt_tokens", True)
        out = count(u, "completion_tokens", True)
        cache = count(u.get("prompt_tokens_details") or {}, "cached_tokens")
        reason = count(u.get("completion_tokens_details") or {}, "reasoning_tokens")
    else:
        inp = count(u, "input_tokens", True)
        out = count(u, "output_tokens", True)
        if fmt == "openai":
            cache = count(u.get("input_tokens_details") or {}, "cached_tokens")
            reason = count(u.get("output_tokens_details") or {}, "reasoning_tokens")
        elif fmt == "codex":
            cache = count(u, "cached_input_tokens")
            reason = count(u, "reasoning_output_tokens")
        elif fmt in ("anthropic", "claude-code"):
            cache = count(
                u,
                "cache_read_input_tokens"
                if fmt == "anthropic"
                else "cache_read_tokens",
            )
            write = count(
                u,
                "cache_creation_input_tokens"
                if fmt == "anthropic"
                else "cache_creation_tokens",
            )
            inp += (cache or 0) + (write or 0)
        else:
            cache = count(u, "cache_read")
            write = count(u, "cache_write")
            reason = count(u, "reasoning")
    total = count(u, "totalTokenCount" if fmt == "gemini" else "total_tokens")
    if (
        (cache or 0) + (write or 0) > inp
        or (reason or 0) > out
        or (total is not None and total != inp + out)
    ):
        raise ValueError("Inconsistent provider totals")
    return dict(
        input_tokens=inp,
        output_tokens=out,
        cache_read=cache,
        cache_write=write,
        reasoning=reason,
    )


def identity(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 512:
        raise ValueError("Missing or invalid identifier")
    return value


def metadata(value):
    safe = store.label(value, None)
    if not safe:
        raise ValueError("Use a short public ID without secrets or paths")
    return safe


def timestamp(value):
    if isinstance(value, str):
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo is None:
            raise ValueError("Timestamp requires a zone")
        value = stamp.timestamp()
    if type(value) not in (float, int) or not 0 <= value <= time.time() + 86400:
        raise ValueError("Use UTC dates or Unix seconds")
    return value


def rows(stream):
    while line := stream.readline(MAX_LINE + 1):
        if len(line) > MAX_LINE:
            raise ValueError("Usage line exceeds 16 MiB")
        if line.strip():
            yield line


def ingest(stream, a):
    if not store.settings()["enabled"]:
        raise ValueError("Usage tracking is disabled")
    fmt = a.format or "normalized"
    thread = None
    turn = inserted = duplicates = 0
    main = {
        "gemini": "google",
        "openai": "openai",
        "anthropic": "anthropic",
        "codex": "openai",
        "claude-code": "anthropic",
    }
    clients = {"codex": "codex", "claude-code": "claude"}
    # Batches are atomic. Parse locally before acquiring the ledger write lock.
    pending = []
    for line, raw in enumerate(rows(stream), 1):
        try:
            obj = json.loads(raw)
            if not isinstance(obj, dict):
                raise ValueError()
            if fmt == "codex":
                if obj.get("type") == "thread.started":
                    thread = identity(obj["thread_id"])
                    turn = 0
                    continue
                if obj.get("type") != "turn.completed":
                    if "type" not in obj:
                        raise ValueError()
                    continue
                turn += 1
            if fmt == "openai" and obj.get("status", "completed") != "completed":
                raise ValueError()
            event_id = obj.get("event_id") or obj.get("request_id") or obj.get("id")
            if fmt == "gemini":
                event_id = event_id or obj.get("responseId")
            if fmt == "codex":
                event_id = obj.get("turn_id") or event_id
                if not event_id:
                    event_id = (
                        f"codex:{identity(a.batch_id or thread or a.session)}:{turn}"
                    )
            session = a.session or obj.get("session_id") or thread
            if session is not None:
                identity(session)
            provider = metadata(a.provider or obj.get("provider") or main.get(fmt))
            model = store.model_label(
                obj.get("model") or obj.get("modelVersion") or a.model or "unknown",
                None,
            )
            if not model or (a.model and model != a.model):
                raise ValueError()
            if a.provider and obj.get("provider", a.provider) != a.provider:
                raise ValueError()
            usage = (
                obj.get("usageMetadata", obj)
                if fmt == "gemini"
                else obj.get("usage", obj)
            )
            data = dict(
                kind="model",
                transport=fmt,
                operation="model.usage",
                status="ok",
                client=metadata(
                    a.client or obj.get("client") or clients.get(fmt, "unknown")
                ),
                provider=provider,
                model=model,
                machine=metadata(a.machine or obj.get("machine", "local")),
                **parse_usage(fmt, usage),
            )
            for k in ("project", "release"):
                value = getattr(a, k) or obj.get(k)
                if value is not None:
                    data[k] = metadata(value)
            when = obj.get("timestamp", obj.get("created_at", obj.get("created")))
            if when is not None:
                data["time"] = timestamp(when)
            pending.append((identity(event_id), session, data))
            if len(pending) > 10000:
                raise ValueError()
        except (
            TypeError,
            ValueError,
            KeyError,
            AttributeError,
            OverflowError,
            RecursionError,
            OSError,
        ):
            raise ValueError(
                f"Invalid {fmt} event on nonblank line {line}. Check IDs, model, final counts and UTC timestamp. Limit 10000 events."
            ) from None
    if not pending:
        raise ValueError("No final usage events found")
    with store.database() as (db, key):
        db.execute("BEGIN IMMEDIATE")
        for event_id, session, data in pending:
            if store.record(db, key, data, event_id=event_id, session=session):
                inserted += 1
            else:
                duplicates += 1
    return dict(inserted=inserted, duplicates=duplicates, format=fmt)
