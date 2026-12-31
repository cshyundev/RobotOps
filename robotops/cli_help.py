"""Short, offline command guide shared by the top level and each subcommand."""

from importlib.metadata import PackageNotFoundError, version
from pathlib import Path


def release():
    """A source checkout can take precedence over a different installed wheel."""
    root = Path(__file__).resolve().parents[1]
    project = root / "pyproject.toml"
    if project.is_file() and (root / "robotctl").is_file():
        import tomllib

        try:
            info = tomllib.loads(project.read_text(encoding="utf-8"))["project"]
            if info["name"] == "robotops-local":
                return info["version"]
        except (KeyError, OSError, ValueError, TypeError):
            pass
    try:
        return version("robotops-local")
    except PackageNotFoundError:
        return "unknown"


GROUPS = {
    "Getting started": {
        "usage": "Review local AI usage, configure capture and ingest provider counters",
        "commands": "Show commands and options as JSON",
        "doctor": "Inspect installation, paths and models",
        "selftest": "Test in a temporary workspace",
        "view": "Open recordings in the local viewer",
        "preferences": "Change language or legacy display defaults. Use viewer patch for components",
    },
    "Data management": {
        "project": "Create, find and manage projects by working folder or name",
        "artifact": "Manage central artifacts and provenance",
        "loader": "Register and validate versioned dataset adapters",
        "viewer": "Inspect and temporarily control an open local Viewer",
        "assistant": "Select an agent or request a proposal. Codex auto without candidates searches workspace metadata",
        "agent": "Set up project instructions for AI assistants",
        "release": "Manage retention, export and safe cleanup",
        "notifications": "Review release and storage alerts",
        "workspace": "Manage projects, releases, layouts and reports",
        "catalog": "List recordings and datasets",
        "sources": "Check registered sources and coverage",
        "add": "Register a file or folder",
        "relocate": "Update a source path",
        "remove": "Unregister without deleting data",
        "export": "Export signals, times and intervals",
    },
    "Validation and review": {
        "check": "Validate one recording",
        "audit": "Run an audit and save results",
        "issues": "List flagged rows",
        "watch": "Watch or resume an audit",
        "diff": "Compare audit results",
        "report": "Export HTML or JSON results",
        "verify": "Verify saved results",
    },
    "Experiments and jobs": {
        "plan": "Validate a recipe and estimate space",
        "submit": "Submit a job and return its ID",
        "worker": "Process jobs. Use --id for a single job",
        "status": "Inspect a job or queue",
        "wait": "Wait for a job",
        "logs": "Read recent logs",
        "results": "List step outputs",
        "preview": "Rebuild inference previews",
        "export-job": "Copy a verified job",
        "cancel": "Request job cancellation",
        "resume": "Resume using the same ID",
        "retry": "Retry with a new ID",
    },
    "Image search and models": {
        "index": "Index representative frames",
        "similar": "Find similar frames",
        "gpu": "List inference devices",
        "models": "Inspect local models",
        "download": "Download a pinned model",
    },
    "Research and integration": {
        "inspect": "Index local resources",
        "lookup": "Search a resource index",
        "mcp": "Start a stdio MCP server",
        "fetch": "Download and verify SHA-256",
        "machine": "Manage SSH machines and remote jobs",
        "remote": "Run over SSH. Preview with --dry-run",
        "lineage": "Manage receipts. Publish with --publish",
    },
}
DESCRIPTIONS = {name: text for group in GROUPS.values() for name, text in group.items()}

NOTES = {
    "view": "robotctl view --spec view.json · robotctl view --saved comparison --revision 2",
    "viewer": "robotctl viewer list · viewer inspect --viewer ID · viewer seek --viewer ID --expected-revision N --frame 30 · viewer patch --file patch.json · see docs/live-viewer.md",
    "assistant": "robotctl assistant list --provider codex · robotctl assistant select --provider codex --model ID --effort LEVEL · robotctl assistant propose --file - · robotctl assistant reset",
    "usage": "robotctl usage summary --days 7 · robotctl usage history --limit 5 · robotctl usage import --format openai --file events.jsonl · robotctl usage configure --tracking off",
    "machine": 'robotctl machine schema · robotctl machine list · robotctl machine browse --json \'{"kind":"dataset"}\' · robotctl machine inventory',
    "project": "robotctl project create --path . · robotctl project create --name SLAM · robotctl project context · robotctl project attach --path ../tools",
    "artifact": "robotctl artifact schema · robotctl artifact search · robotctl artifact gc --dry-run",
    "release": "robotctl release create --file recipe.json --ttl 7d · robotctl release cleanup --dry-run · robotctl release delete-plan train@r1",
    "workspace": "robotctl workspace operators · robotctl workspace op-plan --file - · robotctl workspace schema · robotctl workspace list · robotctl workspace viewer-state · robotctl workspace tasks · robotctl workspace cancel-task --file task.json · robotctl workspace register --file dataset.json",
    "submit": 'A worker can run other queued jobs. To run one, stop other workers and use\n  id=$(robotctl submit job.yaml --queue-only) && robotctl worker --id "$id"',
    "worker": "The default worker processes all eligible jobs. With --id, exit codes are 0 for success, 2 for failure or cancellation, 3 for unavailable jobs or missing packages.",
    "watch": "Read progress once with --once.\n  robotctl watch ./Validation --once",
    "wait": "Exits 0 on success, 2 on failure or cancellation, 3 on timeout. Verify outputs separately.",
    "audit": "Omit --ids to audit all recordings.\n  robotctl audit ./Validation --ids puck --json",
    "verify": "To check saved files only, run robotctl verify --folder ./result.\nUse --inputs for registered inputs, --sources for audit sources and --models for model files.",
    "index": "Omit --ids to index all recordings.\n  robotctl index ./Search --ids puck --device cpu --samples 3",
    "resume": "Use --queue-only to avoid starting a worker.",
    "retry": "Use --queue-only to avoid starting a worker.",
}


def guide():
    lines = []
    for title, commands in GROUPS.items():
        lines.append(title)
        lines.extend(f"  {name:12} {text}" for name, text in commands.items())
        lines.append("")
    lines.append("Use robotctl COMMAND --help for detailed options.")
    return "\n".join(lines)


def schema(commands):
    """Keep the command reference and machine clients in sync with the CLI parser."""
    import argparse

    from .util import STATE

    def field(action, parser):
        group = next(
            (
                i
                for i, g in enumerate(parser._mutually_exclusive_groups)
                if action in g._group_actions
            ),
            None,
        )
        return dict(
            name=action.dest,
            option=action.option_strings[-1] if action.option_strings else None,
            required=action.required
            and group is None
            and (bool(action.option_strings) or action.nargs != "?"),
            flag=isinstance(action, argparse._StoreTrueAction),
            many=action.nargs in ("+", "*"),
            allow_empty=action.nargs == "*",
            choices=list(action.choices or []),
            default=str(action.default) if action.default is not None else "",
            hint=action.help or "",
            exclusive=group,
        )

    def describe(group, name):
        p = commands[name]
        return dict(
            name=name,
            group=group,
            description=p.description,
            help=p.format_help(),
            fields=[field(a, p) for a in p._actions if a.dest != "help"],
            required_groups=[
                i for i, g in enumerate(p._mutually_exclusive_groups) if g.required
            ],
        )

    return dict(
        version=release(),
        state=str(STATE),
        commands=[
            describe(group, name)
            for group, members in GROUPS.items()
            for name in members
        ],
    )
