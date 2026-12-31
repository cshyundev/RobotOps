"""Build CLI and reference input definitions without dispatching commands."""

import argparse

from . import jobs

POSITIONALS = {
    "commands": [],
    "usage": [],
    "loader": [],
    "agent": [],
    "viewer": [],
    "assistant": [],
    "artifact": [],
    "workspace": [],
    "project": [],
    "release": [],
    "notifications": [],
    "machine": [],
    "catalog": [],
    "similar": ["id"],
    "issues": [],
    "sources": [],
    "remove": ["name"],
    "relocate": ["name", "path"],
    "doctor": [],
    "selftest": [],
    "add": ["name", "path"],
    "check": ["id"],
    "view": [],
    "preferences": [],
    "audit": ["out"],
    "diff": ["before", "after"],
    "report": ["audit", "out"],
    "watch": ["out"],
    "gpu": [],
    "index": ["out"],
    "models": [],
    "download": ["task", "revision"],
    "fetch": ["url", "sha256", "out"],
    "submit": ["file"],
    "plan": ["file"],
    "status": [],
    "wait": ["id"],
    "logs": ["id"],
    "results": ["id"],
    "verify": [],
    "export-job": ["id", "out"],
    "preview": ["id", "out"],
    "retry": ["id"],
    "resume": ["id"],
    "worker": [],
    "cancel": ["id"],
    "_step": ["id", "index"],
    "mcp": [],
    "inspect": ["path", "out"],
    "lookup": ["index", "query"],
    "export": ["id", "out"],
    "lineage": ["id"],
    "remote": ["host", "file"],
}


def command_parser():
    from .cli_help import DESCRIPTIONS, NOTES, guide, release

    parser = argparse.ArgumentParser(
        prog="robotctl",
        description="RobotOps · Robotics data, validation and experiments",
        epilog=guide(),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "-V",
        "--version",
        action="version",
        version=f"RobotOps {release()}",
        help="Show RobotOps version",
    )
    sub = parser.add_subparsers(dest="cmd", required=True, metavar="COMMAND")
    for name, args in POSITIONALS.items():
        p = sub.add_parser(
            name,
            description=DESCRIPTIONS.get(name),
            epilog=NOTES.get(name),
            formatter_class=argparse.RawDescriptionHelpFormatter,
        )
        for key in args:
            p.add_argument(key)
        _scope_options(p, name)
        _review_options(p, name)
        _environment_options(p, name)
        _search_options(p, name)
        _viewer_options(p, name)
        _verify_options(p, name)
        _jobs_options(p, name)
        _changes_options(p, name)
    return parser, sub.choices


def _scope_options(p, name):
    if name == "usage":
        from .usage import options

        options(p)
        return
    if name in ("release", "notifications"):
        from .cli_release import options

        options(p, name)
        return
    if name == "loader":
        p.add_argument(
            "action",
            choices=["list", "schema", "inspect", "register", "prepare", "validate"],
        )
        p.add_argument("--id", help="Pinned name@major.minor.patch")
        p.add_argument("--path", help="Local adapter file to register")
        p.add_argument("--source", help="Read-only dataset for prepare or validate")
        p.add_argument(
            "--allow-python",
            action="store_true",
            help="Execute reviewed Python code with your account permissions during prepare",
        )
    if name == "viewer":
        from .live_protocol import options

        options(p)
    if name == "assistant":
        from .assistant import options

        options(p)
    if name == "project":
        from .cli_project import options

        options(p)
    if name == "agent":
        from .agent_setup import CLIENTS

        p.add_argument("action", choices=["doctor", "init"])
        p.add_argument("--client", choices=["all", *CLIENTS], default="all")
        p.add_argument(
            "--root", required=True, help="Project directory for instruction files"
        )
        p.add_argument("--dry-run", action="store_true", help="Show changes only")

    if name in (
        "workspace",
        "artifact",
        "catalog",
        "submit",
        "logs",
        "status",
        "view",
    ):
        hosts = p.add_mutually_exclusive_group()
        hosts.add_argument("--machine", help="Registered SSH machine ID")
        if name in ("workspace", "artifact"):
            hosts.add_argument(
                "--all-machines",
                action="store_true",
                help="Local and cached remote descriptors for list/search",
            )
    if name == "logs":
        p.add_argument(
            "--follow",
            action="store_true",
            help="Poll the log tail until the job leaves the queue",
        )
    if name in ("workspace", "artifact", "machine"):
        if name == "machine":
            from .machine_schema import ACTIONS
        elif name == "workspace":
            from .workspace_schema import ACTIONS
        else:
            from .artifact_schema import ACTIONS

            p.add_argument(
                "--dry-run",
                action="store_true",
                help="Only for gc. Cleanup is always a proposal.",
            )

        p.add_argument(
            "action",
            choices=["schema", *(key for key in ACTIONS if key != "view-preview")],
        )
        src = p.add_mutually_exclusive_group()
        src.add_argument("--json", help="Request object as JSON")
        src.add_argument("--file", help="Read a JSON object from a file or - for stdin")


def _review_options(p, name):
    if name in ("check", "audit", "issues"):
        p.add_argument(
            "--deep",
            action="store_true",
            help="Read saved full-decode results"
            if name == "issues"
            else "Decode all video frames",
        )
    if name == "export":
        p.add_argument(
            "--portable",
            action="store_true",
            help="Omit local source paths and keep only duration and camera intrinsics from extra metadata",
        )
        p.add_argument(
            "--omit-labels",
            action="store_true",
            help="Exclude annotation segments from the exported metadata",
        )
    if name == "report":
        p.add_argument(
            "--omit-notes",
            action="store_true",
            help="Remove all free-text check notes from the exported file",
        )
        p.add_argument(
            "--issues-only",
            action="store_true",
            help="Include only WARN and FAIL in JSON output",
        )
    if name == "watch":
        p.add_argument("--no-open", action="store_true")
        p.add_argument(
            "--once",
            action="store_true",
            help="Print one basic or deep audit checkpoint as JSON without launching or resuming. Exit 3 while unfinished.",
        )
    if name == "diff":
        p.add_argument("--html")
        p.add_argument("--gate", action="store_true")
        p.add_argument(
            "--strict",
            action="store_true",
            help="Gate and require matching recorded row and validation rule fingerprints",
        )
        p.add_argument("--summary", action="store_true")
    if name == "similar":
        p.add_argument("--frame", type=int, required=True)
        p.add_argument("--limit", type=int, default=8)
    if name == "issues":
        p.add_argument(
            "--sources",
            action="store_true",
            help="Compare the selected saved episodes with current inputs and rules, exit 2 for differences",
        )
        p.add_argument("--id")
        p.add_argument("--key", help="Filter by an exact check key")
        p.add_argument(
            "--frame-limit",
            type=int,
            default=12,
            help="Return up to 1..100 frame numbers per finding",
        )
        p.add_argument(
            "--frame-offset",
            type=int,
            default=0,
            help="Skip this many frame numbers in each finding",
        )
        p.add_argument("--limit", type=int, default=40)
        p.add_argument("--offset", type=int, default=0)
    if name == "audit":
        p.add_argument("--ids", nargs="+", help="Recording IDs")
        p.add_argument("--resume", action="store_true", help="Reuse unchanged checks")
        p.add_argument(
            "--json",
            action="store_true",
            help="Write the final summary alone to stdout and send progress to stderr",
        )
        p.add_argument(
            "--selection-sha256",
            help="With --resume, require the saved selection digest before scanning",
        )


def _environment_options(p, name):
    if name == "selftest":
        mode = p.add_mutually_exclusive_group()
        mode.add_argument(
            "--export-project",
            metavar="DIR",
            help="Write a synthetic RGB recording, CPU job, signal export and instructions in a new directory",
        )
        mode.add_argument(
            "--export-signals",
            metavar="DIR",
            help="Export and verify the synthetic numerical recording without starting a viewer",
        )
        mode.add_argument("--models", action="store_true")
    if name == "models":
        p.add_argument(
            "--json",
            action="store_true",
            help="Show cache, runtime and tested revisions",
        )
    if name == "download":
        p.add_argument(
            "--reviewed-license",
            metavar="ID",
            help="Record your approval of this exact model revision after license review",
        )
        p.add_argument(
            "--offline", action="store_true", help="Only use the local cache"
        )
        p.add_argument(
            "--activate",
            action="store_true",
            help="Use this checked revision by default in this workspace",
        )
    if name == "mcp":
        p.add_argument(
            "--probe",
            action="store_true",
            help="Start the local stdio server, list tools and exit",
        )
    if name == "doctor":
        from .hub import MODELS

        p.add_argument("--gpu", action="store_true")
        p.add_argument(
            "--weights",
            nargs="*",
            metavar="MODEL",
            choices=tuple(MODELS),
            help="Hash local weights and check cache names (depth, embedding, siglip; default all)",
        )


def _search_options(p, name):
    if name == "index":
        p.add_argument(
            "--samples",
            type=int,
            default=3,
            help="Frames per recording (1–12, default 3)",
        )
        p.add_argument(
            "--device",
            choices=("auto", "cpu", "mps", "cuda"),
            default="auto",
            help="Feature extraction device (default auto)",
        )
        p.add_argument("--ids", nargs="+", help="Recording IDs")
        p.add_argument(
            "--allow-partial",
            action="store_true",
            help="Keep the index even if some recordings fail",
        )
        p.add_argument(
            "--force",
            action="store_true",
            help="Read frames again without the recording cache",
        )
    if name == "lookup":
        p.add_argument("--kind")
        p.add_argument("--offset", type=int, default=0)
        p.add_argument("--limit", type=int, default=40)
    if name == "inspect":
        p.add_argument("--html")


def _viewer_options(p, name):
    if name == "preferences":
        from .preferences import options

        options(p)
    if name == "catalog":
        p.add_argument("--family")
    if name == "view":
        source = p.add_mutually_exclusive_group()
        source.add_argument("--saved", help="Open a saved multi-source view ID")
        source.add_argument(
            "--spec", help="Open a ViewSpec JSON file or - for stdin without saving"
        )
        p.add_argument(
            "--revision", type=int, help="Exact saved view revision (default latest)"
        )
        p.add_argument(
            "--workspace",
            action="store_true",
            help="Open the project and dataset workspace",
        )
        p.add_argument(
            "--loop",
            action="store_true",
            help="Repeat playback at the end of a recording",
        )
        p.add_argument("--port", type=int, default=0)
        p.add_argument("--no-open", action="store_true")


def _verify_options(p, name):
    if name == "verify":
        target = p.add_mutually_exclusive_group(required=True)
        target.add_argument("id", nargs="?")
        target.add_argument(
            "--signals",
            metavar="PATH",
            help="Verify a signals export directory or NPZ without registering it",
        )
        target.add_argument(
            "--search",
            metavar="DIR",
            help="Check saved visual search records and embeddings",
        )
        target.add_argument(
            "--index",
            metavar="JSON",
            help="Check the source files of a saved inspect index",
        )
        p.add_argument(
            "--root",
            metavar="PATH",
            help="Current source directory or file for --index",
        )
        target.add_argument(
            "--audit",
            metavar="DIR",
            help="Check a complete saved audit without opening the sources",
        )
        target.add_argument(
            "--folder",
            metavar="DIR",
            help="Read a completed job directory without changing local state",
        )
        p.add_argument(
            "--sources",
            action="store_true",
            help="Compare saved search, audit or job audit fingerprints with current sources",
        )
        p.add_argument(
            "--inputs",
            action="store_true",
            help="Check current inference frames and timestamps against the submitted plan",
        )
        p.add_argument(
            "--models",
            action="store_true",
            help="Compare job or search model files with local snapshots, without downloading",
        )


def _jobs_options(p, name):
    if name in ("plan", "submit"):
        p.add_argument(
            "--base-dir", help="Resolve relative inspect paths from this directory"
        )
    if name == "wait":
        p.add_argument(
            "--timeout",
            type=float,
            default=300,
            help="Maximum seconds to observe, default 300. Use 0 for a single snapshot.",
        )
        p.add_argument(
            "--progress",
            action="store_true",
            help="Print job state and step changes to stderr",
        )
    if name == "status":
        p.add_argument("id", nargs="?", help="Read this job only")
        p.add_argument(
            "--summary",
            action="store_true",
            help="Count states and identify jobs waiting for model packages in this environment",
        )
        p.add_argument("--state", choices=(*jobs.JOB_STATES, "unreadable"))
        p.add_argument("--offset", type=int)
        p.add_argument("--limit", type=int)
    if name == "logs":
        p.add_argument(
            "--lines",
            type=int,
            help="Last 1..10000 lines within the final 1 MiB. Default is the last 16000 characters.",
        )
    if name == "preview":
        p.add_argument("--step", type=int, default=0)
    if name in ("submit", "resume", "retry"):
        p.add_argument(
            "--queue-only",
            action="store_true",
            help="Queue without starting a worker",
        )
    if name == "worker":
        p.add_argument(
            "--id",
            action="append",
            metavar="ID",
            help="Run only this queued job if the queue lock is free",
        )
    if name == "lineage":
        p.add_argument(
            "registry",
            nargs="?",
            help="Optional v1 registry URL. Omit for a local receipt.",
        )
        p.add_argument("--publish", action="store_true")


def _changes_options(p, name):
    if name in ("remote", "add", "remove", "relocate"):
        p.add_argument("--dry-run", action="store_true")
