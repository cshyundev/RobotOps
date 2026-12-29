"""Controller-local model preferences. No shell, inference, OAuth or SSH here.

Vendor catalogs are snapshots, not evidence of credentials or entitlement.
Expose only normalized model IDs and supported effort options to the UI.
"""

import fcntl
import http.client
import json
import os
import re
from pathlib import Path
from typing import Literal

from pydantic import Field

from . import util
from .workspace_schema import Request

Provider = Literal["codex", "claude", "ollama"]
PROVIDERS = ("codex", "claude", "ollama")
MODEL = r"^[a-zA-Z0-9][a-zA-Z0-9._:/+@-]{0,191}$"
LEVEL = r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,39}$"


class Selection(Request):
    provider: Provider
    model: str = Field(pattern=MODEL)
    effort: str | None = Field(default=None, pattern=LEVEL)


class Query(Request):
    provider: Provider | None = None
    model: str | None = Field(default=None, pattern=MODEL)


def _snapshot(path):
    if path.stat().st_size > 16 * 1024**2:
        raise ValueError("Oversized catalog")
    return json.loads(path.read_bytes())


def _codex():
    root = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex")
    data = _snapshot(root / "models_cache.json")
    for entry in data["models"]:
        if entry.get("visibility") != "list" or entry.get("hidden"):
            continue
        yield (
            entry["slug"],
            entry.get("display_name"),
            [x["effort"] for x in entry.get("supported_reasoning_levels", [])],
        )


def _claude():
    root = Path(os.getenv("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    latest = None
    for path in (root / "cache/model-catalog").glob("*.json"):
        try:
            doc = _snapshot(path)
        except (OSError, ValueError):
            continue
        if (
            not isinstance(doc, dict)
            or not isinstance(doc.get("catalog"), dict)
            or doc["catalog"].get("surface") != "cc"
        ):
            continue
        if latest is None or doc["fetchedAt"] > latest["fetchedAt"]:
            latest = doc
    if latest is None:
        raise FileNotFoundError()
    for entry in latest["catalog"]["config"]["models"]:
        if entry.get("hidden") or entry.get("section") in {"hidden", "disabled"}:
            continue
        advertised = [
            x["id"] for x in (entry.get("thinking") or {}).get("effort_options", [])
        ]
        supported = (entry.get("runtime") or {}).get("effort_levels")
        levels = [v for v in advertised if supported is None or v in supported]
        yield entry["id"], entry.get("name"), levels


OLLAMA_PORT = 11434


def _ollama_api(model=None):
    # Use a literal loopback address. No proxy, redirects, URL input or credentials.
    conn = http.client.HTTPConnection("127.0.0.1", OLLAMA_PORT, timeout=2)
    try:
        if model is None:
            conn.request("GET", "/api/tags")
        else:
            conn.request(
                "POST",
                "/api/show",
                json.dumps(dict(model=model)),
                {"Content-Type": "application/json"},
            )
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError("Ollama unavailable")
        raw = response.read(4 * 1024**2 + 1)
        if len(raw) > 4 * 1024**2:
            raise ValueError("Oversized response")
        return json.loads(raw)
    finally:
        conn.close()


def _ollama(selected):
    for m in _ollama_api()["models"]:
        key = m["name"]
        if m.get("remote_host") or key.endswith((":cloud", "-cloud")):
            continue
        levels = []
        if key == selected:
            info = _ollama_api(key)
            if info.get("remote_host"):
                continue
            values = (info.get("thinking") or {}).get("values", [])
            if values != [False]:
                levels = [
                    "on" if x is True else "off" if x is False else x for x in values
                ]
        yield key, key, levels


def catalog(provider, selected):
    try:
        rows = (
            _ollama(selected)
            if provider == "ollama"
            else _claude()
            if provider == "claude"
            else _codex()
        )
        result = {}
        for key, name, levels in rows:
            if not re.fullmatch(MODEL, key):
                continue
            if key in result:
                continue
            result[key] = dict(
                id=key,
                name=(name or key)[:128],
                efforts=list(
                    dict.fromkeys(
                        v
                        for v in levels
                        if isinstance(v, str) and re.fullmatch(LEVEL, v)
                    )
                ),
            )
        return list(result.values()), "available" if result else "empty"
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        http.client.HTTPException,
        RecursionError,
    ):
        return [], "unavailable"


def status(selection, models, state):
    if selection is None:
        return "unset"
    if state == "unavailable":
        return state
    found = next((m for m in models if m["id"] == selection.model), None)
    if not found:
        return "missing-model"
    if selection.effort and selection.effort not in found["efforts"]:
        return "missing-effort"
    return "ready"


def execute(action, body):
    path = util.STATE / "assistant.json"
    if action == "propose":
        from .agent_planner import propose

        return propose(body)
    if action == "reset":
        Request.model_validate(body)
        _write(path, {})
        return {"selection": None}
    if action not in ("list", "select"):
        raise ValueError("Unknown assistant action")
    try:
        raw = util.read(path)
        saved = Selection.model_validate(raw) if raw else None
    except FileNotFoundError:
        saved = None
    select = action == "select"
    q = Selection.model_validate(body) if select else Query.model_validate(body)
    provider = q.provider or (saved.provider if saved else "codex")
    active = saved if saved and saved.provider == provider else None
    selected = q.model or (active.model if active else None)
    models, state = catalog(provider, selected)
    if select:
        valid = status(q, models, state)
        if valid != "ready":
            raise ValueError(
                "Refresh and choose an available model and effort: " + valid
            )
        _write(path, q.model_dump())
        saved = active = q
    # Ollama details apply only to the inspected model.
    availability = (
        "other-model"
        if provider == "ollama" and active and selected != active.model
        else status(active, models, state)
    )
    return dict(
        provider=provider,
        models=models,
        source="loopback" if provider == "ollama" else "cache",
        state=state,
        selection=saved.model_dump() if saved else None,
        status=availability,
    )


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        util.write(path, value)


def options(p):
    p.add_argument("action", choices=["list", "select", "reset", "propose"])
    src = p.add_mutually_exclusive_group()
    src.add_argument("--file", help="Proposal request JSON or - for stdin")
    src.add_argument("--json", help="Proposal request as JSON")
    p.add_argument("--provider", choices=PROVIDERS)
    p.add_argument(
        "--model",
        help="Exact model ID. For Ollama include to inspect effort capabilities",
    )
    p.add_argument("--effort", help="Supported level or omit for the provider default")
