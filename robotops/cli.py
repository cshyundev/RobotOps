import argparse
import json
import re
import sys
from pathlib import Path

from . import jobs
from .checks import validate
from .data import catalog, load
from .util import read, write


def dispatch():
    parser = argparse.ArgumentParser(prog="robotctl")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name, args in {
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
        "demo": [],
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
        "lineage": ["id", "registry"],
        "remote": ["host", "file"],
    }.items():
        p = sub.add_parser(name)
        for key in args:
            p.add_argument(key)
        if name in ("check", "audit", "issues"):
            p.add_argument("--deep", action="store_true")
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
        if name == "diff":
            p.add_argument("--html")
            p.add_argument("--gate", action="store_true")
            p.add_argument("--summary", action="store_true")
        if name == "similar":
            p.add_argument("--frame", type=int, required=True)
            p.add_argument("--limit", type=int, default=8)
        if name == "issues":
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
            p.add_argument("--ids", nargs="+")
            p.add_argument("--resume", action="store_true")
        if name == "selftest":
            p.add_argument("--models", action="store_true")
        if name == "doctor":
            p.add_argument("--gpu", action="store_true")
        if name == "index":
            p.add_argument("--samples", type=int, default=3)
            p.add_argument("--ids", nargs="+")
            p.add_argument("--allow-partial", action="store_true")
            p.add_argument("--force", action="store_true")
        if name == "catalog":
            p.add_argument("--family")
        if name in ("view", "demo"):
            p.add_argument("--port", type=int, default=0)
            p.add_argument("--no-open", action="store_true")
        if name == "lookup":
            p.add_argument("--kind")
            p.add_argument("--offset", type=int, default=0)
            p.add_argument("--limit", type=int, default=40)
        if name == "inspect":
            p.add_argument("--html")
        if name == "verify":
            target = p.add_mutually_exclusive_group(required=True)
            target.add_argument("id", nargs="?")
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
                help="Compare saved audit fingerprints with current sources and validation code",
            )
            p.add_argument(
                "--inputs",
                action="store_true",
                help="Check current inference frames and timestamps against the submitted plan",
            )
        if name == "preview":
            p.add_argument("--step", type=int, default=0)
        if name == "submit":
            p.add_argument("--queue-only", action="store_true")
        if name == "remote":
            p.add_argument("--dry-run", action="store_true")
        if name == "lineage":
            p.add_argument("--publish", action="store_true")
    a = parser.parse_args()
    c = a.cmd

    def show(x):
        print(json.dumps(x, ensure_ascii=False, default=str, indent=2))

    if c == "catalog":
        show(
            [
                dict(id=s.id, title=s.title, family=s.family)
                for s in catalog().values()
                if not a.family or s.family == a.family
            ]
        )
    elif c in ("add", "remove", "relocate"):
        from .registry import change

        show(change(a.name, getattr(a, "path", None), replace=c == "relocate"))
    elif c == "similar":
        from .review import neighbors

        show(neighbors(catalog(), a.id, a.frame, a.limit))
    elif c == "issues":
        from .review import issues

        show(
            issues(
                catalog(),
                a.deep,
                a.id,
                a.limit,
                a.offset,
                key=a.key,
                frame_offset=a.frame_offset,
                frame_limit=a.frame_limit,
            )
        )
    elif c == "sources":
        details = []
        catalog(diagnostics=details)
        show(details)
    elif c == "selftest":
        from .selftest import run

        result = run(a.models)
        show(result)
        if not result["ok"]:
            sys.exit(2)
    elif c == "doctor":
        from .doctor import doctor

        result = doctor(a.gpu)
        show(result)
        if not result["ok"]:
            sys.exit(2)
    elif c == "index":
        from .search import search_index

        show(
            search_index(
                a.out,
                a.samples,
                ids=a.ids,
                force=a.force,
                allow_partial=a.allow_partial,
            )
        )
    elif c == "check":
        r = validate(load(a.id), a.deep)
        show(r)
        if any(x["status"] == "FAIL" for x in r):
            sys.exit(2)
    elif c in ("view", "demo"):
        from .viewer import serve

        serve(a.port, not a.no_open, demo=c == "demo")
    elif c == "report":
        from .audit_view import export

        print(
            export(a.audit, a.out, issues_only=a.issues_only, omit_notes=a.omit_notes)
        )
    elif c == "watch":
        from .night import watch

        sys.exit(watch(a.out, not a.no_open))
    elif c == "diff":
        from .compare import compare, render_diff

        result = compare(a.before, a.after)
        if a.html:
            render_diff(result, a.html)
        if a.summary:
            result = {
                k: v for k, v in result.items() if k not in ("episodes", "changes")
            }
        show(result)
        if a.gate and result["gate_reasons"]:
            sys.exit(2)
    elif c == "audit":
        from .report import audit

        report = audit(a.out, a.ids, a.deep, a.resume)
        show(report)
        if report["checks"].get("FAIL"):
            sys.exit(2)
    elif c in ("gpu", "models", "download"):
        from .hub import MODELS, hardware, snapshot

        if c == "gpu":
            show(hardware())
        elif c == "download":
            if not re.fullmatch("[0-9a-f]{40}", a.revision):
                parser.error("use pinned revision")
            print(snapshot(a.task, a.revision, True))
        else:
            for k, v in MODELS.items():
                try:
                    print(k, v, snapshot(k))
                except OSError:
                    print(k, v, "not cached")
    elif c == "plan":
        show(jobs.plan(jobs.load_yaml(a.file), verify_assets=True)[1])
    elif c == "submit":
        print(jobs.submit(jobs.load_yaml(a.file), not a.queue_only))
    elif c == "worker":
        jobs.worker()
    elif c == "_step":
        jobs.step(a.id, int(a.index))
    elif c == "status":
        show(jobs.list_jobs())
    elif c == "logs":
        print((jobs.job(a.id) / "run.log").read_text()[-16000:])
    elif c == "preview":
        from .preview import render

        dest = Path(a.out)
        if dest.exists() or dest.is_symlink():
            raise FileExistsError(dest)
        if a.step < 0:
            raise ValueError("Step index must be non-negative")
        folder = jobs.job(a.id) / f"step-{a.step:02}"
        if jobs.status(a.id)["step"] <= a.step:
            raise ValueError("Choose a completed inference step")
        render(folder, dest)
        print(dest)
    elif c == "results":
        show([str(p) for p in jobs.job(a.id).glob("step-*/*")])
    elif c == "verify" and a.audit is not None:
        from .records import load_complete

        if a.inputs:
            parser.error("--inputs is for inference jobs, not --audit")
        info, records, _ = load_complete(a.audit, with_fingerprints=a.sources)
        if a.sources:
            from .audit_inputs import compare_sources

            info["sources"] = compare_sources(records, catalog(), info["deep"])
        show(dict(consistent=True, **info))
        if a.sources and info["sources"]["differences"]:
            sys.exit(2)
    elif c == "verify":
        if a.sources:
            parser.error("--sources requires --audit")
        show(
            jobs.verify_folder(a.folder, inputs=a.inputs)
            if a.folder is not None
            else jobs.verify(a.id, inputs=a.inputs)
        )
    elif c == "export-job":
        show(jobs.export_job(a.id, a.out))
    elif c == "retry":
        print(jobs.retry(a.id))
    elif c == "resume":
        jobs.resume(a.id)
    elif c == "cancel":
        jobs.cancel(a.id)
    elif c == "mcp":
        from .tools import run

        run()
    elif c == "export":
        from .signals import export_signals

        export_signals(load(a.id), a.out)
    elif c == "lookup":
        from .research import lookup

        show(lookup(read(Path(a.index)), a.query, a.kind, a.offset, a.limit))
    elif c == "inspect":
        from .research import inspect, render

        dest = Path(a.out)
        if dest.exists():
            raise FileExistsError(dest)
        html = Path(a.html) if a.html else None
        if html and (
            html.exists() or html.is_symlink() or html.resolve() == dest.resolve()
        ):
            raise FileExistsError(html)
        data = inspect(Path(a.path))
        page = render(data) if html else None
        write(dest, data)
        if html:
            html.parent.mkdir(parents=True, exist_ok=True)
            with html.open("x", encoding="utf-8") as f:
                f.write(page)
    elif c == "fetch":
        from .transfer import fetch

        fetch(a.url, a.sha256, Path(a.out))
    elif c == "remote":
        from .transfer import remote

        result = remote(a.host, Path(a.file), dry_run=a.dry_run)
        if a.dry_run:
            show(result)
        else:
            print(result)
    elif c == "lineage":
        from .lineage import bridge

        show(bridge(jobs.job(a.id), a.registry, a.publish))


def main():
    import os

    import yaml

    try:
        dispatch()
    except (
        OSError,
        ValueError,
        KeyError,
        IndexError,
        RuntimeError,
        yaml.YAMLError,
    ) as ex:
        if os.environ.get("ROBOTOPS_DEBUG") == "1":
            raise
        print(f"robotctl: {ex}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
