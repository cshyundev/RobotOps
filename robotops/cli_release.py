"""Friendly aliases for the typed workspace release requests."""

import json
import sys

from .util import read

ALIASES = {
    "create": "derive",
    "list": "release-list",
    "info": "release-info",
    "export": "release-export",
    "delete": "delete-release",
    "defaults": "release-defaults",
}
CHANGES = ("pin", "extend", "expire", "set", "use")
COMMANDS = (
    *ALIASES,
    *CHANGES,
    "set-defaults",
    "cleanup",
    "materialize",
    "export-copy",
    "delete-plan",
    "recreate",
)


def options(p, name):
    if name == "notifications":
        p.add_argument("action", choices=["list", "mark-read"])
        p.add_argument("--ids", nargs="+")
    else:
        p.add_argument("action", choices=COMMANDS)
        p.add_argument("release", nargs="?", help="Exact dataset@rN")
        p.add_argument("--file", help="Create request JSON or - for stdin")
        p.add_argument("--ttl", help="7d, 30d, YYYY-MM-DD (UTC) or forever")
        p.add_argument("--days", type=int)
        p.add_argument("--agent-days", type=int)
        p.add_argument("--previous", type=int)
        p.add_argument("--expired", action="store_true")
        p.add_argument("--deleted", action="store_true")
        p.add_argument(
            "--dry-run", action="store_true", help="Cleanup is always a proposal"
        )
        p.add_argument("--out")
        p.add_argument("--format", choices=["zip", "recipe"])
        p.add_argument("--confirm", help="Repeat the exact release ID for delete")
        p.add_argument("--token", help="Fresh delete-plan token")
    p.add_argument("--machine", help="Execute on the registered SSH owner")


def execute(a):
    from .workspace import execute as workspace

    op = a.action
    action = ALIASES.get(op, op)
    body = {
        k: v
        for k, v in vars(a).items()
        if k not in ("action", "cmd", "machine", "file", "dry_run")
        and v is not None
        and v is not False
    }
    if a.cmd == "notifications":
        action = "notifications" if op == "list" else op
    elif a.dry_run and op != "cleanup":
        raise ValueError("Only cleanup supports --dry-run")
    elif a.file:
        if op != "create":
            raise ValueError("--file applies to create")
        raw = json.load(sys.stdin) if a.file == "-" else read(a.file)
        if not isinstance(raw, dict):
            raise ValueError("Expected a create request object")
        body = raw | body
    elif op in CHANGES:
        action = "retention"
        body["operation"] = op
    from .usage_capture import structured

    structured(body)
    if a.machine:
        from .machines import request

        return request(a.machine, "workspace/" + action, body)
    return workspace(action, body)
