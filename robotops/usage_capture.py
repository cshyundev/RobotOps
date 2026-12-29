"""Observe CLI and MCP at their response boundary. Never persist arguments or text."""

import hashlib
import json
import os
import sys
import tempfile
import time
from contextlib import contextmanager, redirect_stdout, suppress
from contextvars import ContextVar
from functools import lru_cache
from pathlib import Path

from . import usage_store as store

ENCODINGS = {
    "cl100k_base": "223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7",
    "o200k_base": "446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d",
}
_current = ContextVar("active_usage", default=None)
MAX_TEXT = 512 * 1024
READS = ("usage-summary", "usage-history")
SKIP = {"selftest", "usage", "mcp", "_step", "view", "worker", "watch"}


@lru_cache(maxsize=2)
def tokenizer(name):
    # An unconfigured workstation must not start a download on a tool call.
    import tiktoken

    root = os.getenv(
        "TIKTOKEN_CACHE_DIR",
        os.getenv(
            "DATA_GYM_CACHE_DIR", os.path.join(tempfile.gettempdir(), "data-gym-cache")
        ),
    )
    url = f"https://openaipublic.blob.core.windows.net/encodings/{name}.tiktoken"
    cache = Path(root) / hashlib.sha1(url.encode(), usedforsecurity=False).hexdigest()
    if (
        not root
        or cache.stat().st_size > 5 * 1024**2
        or hashlib.sha256(cache.read_bytes()).hexdigest() != ENCODINGS[name]
    ):
        raise ValueError("Missing or invalid tokenizer cache")
    return tiktoken.get_encoding(name)


def client_name(advertised):
    explicit = os.getenv("ROBOTOPS_AI_CLIENT")
    if explicit:
        return store.label(explicit)
    for name in ("claude", "copilot", "cursor", "codex"):
        if name in advertised.casefold():
            return name
    if os.environ.get("CODEX_THREAD_ID"):
        return "codex"
    if os.environ.get("CLAUDECODE") == "1":
        return "claude"
    return "unknown"


class Observation:
    def __init__(self, transport, operation, arguments, encoding, advertised):
        self.skip = False
        self.start = time.monotonic()
        self.encoding = encoding
        self.response = hashlib.sha256()
        self.size = 0
        self.texts = []
        self.session = os.getenv("ROBOTOPS_AI_SESSION") or os.getenv("CODEX_THREAD_ID")
        self.fields = dict(
            kind="tool",
            transport=transport,
            operation=operation,
            client=client_name(advertised),
            provider=store.label(os.getenv("ROBOTOPS_AI_PROVIDER")),
            model=store.model_label(os.getenv("ROBOTOPS_AI_MODEL")),
            machine=store.label(arguments.get("machine"), "local"),
        )
        self.request(arguments)

    def request(self, body):
        raw = json.dumps(
            body, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str
        ).encode()
        self.request_digest = hashlib.sha256(raw).hexdigest()
        self.fields["request_bytes"] = len(raw)
        self.request_text = (
            raw.decode()
            if self.encoding in ENCODINGS and len(raw) <= MAX_TEXT
            else None
        )
        if not isinstance(body, dict):
            return
        if self.fields["operation"].startswith("machine."):
            self.fields["machine"] = store.label(body.get("machine"), "local")
            if (
                self.fields["operation"] == "machine.query"
                and body.get("group") == "workspace"
                and body.get("action") in READS
            ):
                self.skip = True
        req = body.get("request")
        if isinstance(req, dict):
            body = req
        for name in ("project", "release"):
            self.fields[name] = store.label(
                body.get(name) or os.getenv("ROBOTOPS_AI_" + name.upper()), None
            )

    def count(self, text):
        raw = text.encode("utf-8", "replace")
        self.response.update(raw)
        self.size += len(raw)
        if (
            self.encoding in ENCODINGS
            and self.size <= MAX_TEXT
            and len(self.texts) < 5000
        ):
            self.texts.append(text)

    def finish(self, error):
        elapsed = round((time.monotonic() - self.start) * 1000, 2)
        if self.skip or not store.settings()["enabled"]:
            return
        encoding = "utf8_div3_v1"
        tokens = (self.size + 2) // 3
        request_tokens = (self.fields["request_bytes"] + 2) // 3
        if (
            self.request_text is not None
            and self.encoding in ENCODINGS
            and self.size <= MAX_TEXT
            and len(self.texts) < 5000
        ):
            with suppress(Exception):
                encode = tokenizer(self.encoding).encode_ordinary
                tokens, request_tokens = (
                    len(encode("".join(self.texts))),
                    len(encode(self.request_text)),
                )
                encoding = self.encoding
        with store.database(automatic=True) as (db, key):
            scope = [
                self.fields[k]
                for k in (
                    "transport",
                    "client",
                    "provider",
                    "model",
                    "machine",
                    "operation",
                )
            ]
            request_key = store.fingerprint(
                key, "request", scope, self.session, self.request_digest
            )
            self.fields.update(
                status="error" if error else "ok",
                error=error,
                elapsed_ms=elapsed,
                request_tokens=request_tokens,
                response_bytes=self.size,
                response_tokens=tokens,
                encoding=encoding,
                request_key=request_key,
                response_key=store.fingerprint(
                    key, "response", request_key, self.response.hexdigest()
                )
                if self.size
                else None,
            )
            store.record(db, key, self.fields, session=self.session)


@contextmanager
def observation(transport, operation, args, advertised=""):
    item = None
    # A locked disk, malformed preferences or optional instrumentation failure
    # must never turn a successful operation into a retryable failure.
    with suppress(Exception):
        if not store.disabled() and (opts := store.settings())["enabled"]:
            encoding = os.getenv("ROBOTOPS_AI_ENCODING", opts["encoding"])
            item = Observation(transport, operation, args, encoding, advertised)
    token = _current.set(item)
    error = None
    try:
        yield item
    except SystemExit as ex:
        if ex.code not in (0, None):
            error = "exit_" + str(ex.code) if type(ex.code) is int else "exit"
        raise
    except BaseException as ex:
        error = type(ex).__name__
        raise
    finally:
        _current.reset(token)
        if item:
            try:
                item.finish(error)
            except Exception:
                with suppress(Exception):
                    print(
                        "RobotOps usage event could not be saved. Check the local ledger.",
                        file=sys.stderr,
                    )


def structured(body):
    if item := _current.get():
        with suppress(Exception):
            item.request(body)


class Output:
    def __init__(self, stream, item):
        self.stream = stream
        self.item = item

    def write(self, text):
        written = self.stream.write(text)
        with suppress(Exception):
            self.item.count(text)
        return written

    def __getattr__(self, name):
        return getattr(self.stream, name)


@contextmanager
def cli(args):
    action = getattr(args, "action", None)
    if (
        os.getenv("ROBOTOPS_UI") == "1"
        or args.cmd in SKIP
        or (args.cmd == "assistant" and action == "propose")
        or (args.cmd == "verify" and args.signals is not None)
        or (args.cmd == "machine" and action == "serve")
        or (args.cmd == "workspace" and action in READS)
    ):
        yield
        return
    operation = args.cmd + ("." + action if isinstance(action, str) else "")
    with observation("cli", operation, vars(args)) as item:
        if not item:
            yield
        else:
            with redirect_stdout(Output(sys.stdout, item)):
                yield


async def mcp(server, call, name, args):
    if (name == "workspace_query" and args.get("action") in READS) or (
        name == "machine_query"
        and args.get("action") == "query"
        and args.get("group") == "workspace"
        and args.get("operation") in READS
    ):
        return await call(name, args)
    advertised = ""
    # Only registered tool names and declared action enum values become labels.
    operation = "unknown"
    with suppress(Exception):
        tool = next((t for t in await server.list_tools() if t.name == name), None)
        if tool:
            operation = name
            choices = (
                tool.inputSchema.get("properties", {}).get("action", {}).get("enum", [])
            )
            if args.get("action") in choices:
                operation += "." + args["action"]
        advertised = server.get_context().session.client_params.clientInfo.name
    with observation("mcp", operation, args, advertised) as item:
        result = await call(name, args)
        if item:
            with suppress(Exception):
                for block in result:
                    if getattr(block, "type", None) == "text":
                        item.count(block.text)
        return result
