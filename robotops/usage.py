"""CLI management of the owner-local usage ledger."""

import sys
from contextlib import nullcontext

from . import usage_capture, usage_providers, usage_store, util


def options(p):
    p.add_argument(
        "action",
        choices=["summary", "history", "settings", "configure", "import", "prune"],
    )
    p.add_argument("--days", type=int, help="Look back N days")
    p.add_argument("--limit", type=int, help="1 to 100 groups or rows")
    p.add_argument("--before-id", type=int, help="History continuation ID, exclusive")
    p.add_argument("--group-by", choices=usage_store.GROUPS)
    p.add_argument("--kind", choices=["tool", "model"])
    for name in (*usage_store.FILTERS, "session"):
        p.add_argument(
            "--" + name, help="Filter or assign a public " + name + " identifier"
        )
    p.add_argument("--tracking", choices=["on", "off"])
    p.add_argument(
        "--encoding",
        choices=["estimate", *usage_capture.ENCODINGS],
        help="Reference encoding. Explicit setup may fetch public vocabulary.",
    )
    p.add_argument("--file", help="Usage JSONL or - for stdin")
    p.add_argument("--format", choices=usage_providers.FORMATS)
    p.add_argument("--batch-id", help="Stable Codex export ID for resumed sessions")
    p.add_argument("--before", help="Prune records before YYYY-MM-DD UTC")
    p.add_argument(
        "--confirm",
        action="store_true",
        help="Apply usage prune after reviewing the preview",
    )


def execute(a):
    query = set(usage_store.FILTERS) | {"days", "limit", "kind", "session", "before_id"}
    fields = {
        k: v
        for k, v in vars(a).items()
        if k not in {"cmd", "action"} and v is not None and v is not False
    }
    allowed = {
        "summary": (query - {"before_id"}) | {"group_by"},
        "history": query,
        "settings": set(),
        "configure": {"tracking", "encoding"},
        "prune": {"before", "confirm"},
        "import": {
            "file",
            "format",
            "provider",
            "model",
            "client",
            "session",
            "machine",
            "project",
            "release",
            "batch_id",
        },
    }
    if fields.keys() - allowed[a.action]:
        raise ValueError("Invalid options for usage " + a.action)
    if a.action in ("summary", "history"):
        if "before_id" in fields:
            fields["before"] = fields.pop("before_id")
        return usage_store.read("usage-" + a.action, fields)
    if a.action == "settings":
        return usage_store.settings()
    if a.action == "configure":
        if not fields:
            raise ValueError("Choose --tracking or --encoding")
        if usage_store.disabled():
            raise ValueError("Remove ROBOTOPS_USAGE=off before configuring")
        opts = usage_store.settings()
        if a.encoding and a.encoding != "estimate":
            import tiktoken

            try:
                tiktoken.get_encoding(a.encoding)
                usage_capture.tokenizer(a.encoding)
            except Exception:
                raise ValueError(
                    "Cannot prepare encoding. Check the tiktoken cache or network."
                ) from None
        util.write(
            usage_store.storage_file("settings.json"),
            dict(
                enabled=a.tracking == "on" if a.tracking else opts["enabled"],
                encoding=a.encoding or opts["encoding"],
            ),
        )
        return usage_store.settings()
    if a.action == "prune":
        if not a.before:
            raise ValueError("Provide --before YYYY-MM-DD")
        return usage_store.prune(a.before, a.confirm)
    if not a.file or a.batch_id and a.format != "codex":
        raise ValueError("Usage import requires --file. Only Codex accepts --batch-id.")
    with (
        nullcontext(sys.stdin) if a.file == "-" else open(a.file, encoding="utf-8")
    ) as f:
        return usage_providers.ingest(f, a)
