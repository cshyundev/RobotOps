import json
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

from . import cli_jobs, jobs
from .checks import validate
from .cli_output import command, show
from .cli_parser import command_parser
from .data import catalog, load
from .report_ui import text as ui
from .util import read


def _verify(a, parser):
    if a.models and any(x is not None for x in (a.index, a.signals, a.audit)):
        parser.error("--models requires a job ID, --folder or --search")
    elif a.index is not None:
        from .research import verify_sources

        if not a.root or a.inputs or a.sources:
            parser.error("use verify --index JSON --root PATH")
        result = verify_sources(read(a.index), a.root)
        show(result)
        if result["differences"]:
            sys.exit(2)
    elif a.root is not None:
        parser.error("--root requires --index")
    elif a.signals is not None:
        from .signals import verify_signals

        if a.sources or a.inputs:
            parser.error(
                "--signals checks the exported pair only. Omit --sources and --inputs"
            )
        result = verify_signals(a.signals)
        show(result)
        if result["checks"].get("FAIL"):
            sys.exit(2)
    elif a.search is not None:
        from .search_records import verify_search

        if a.inputs:
            parser.error("--inputs requires an inference job")
        info = verify_search(
            a.search, catalog() if a.sources else None, models=a.models
        )
        show(info)
        if (a.sources and info["sources"]["differences"]) or (
            a.models and info["models"]["differences"]
        ):
            sys.exit(2)
    elif a.audit is not None:
        from .records import load_complete

        if a.inputs:
            parser.error("--inputs is for inference jobs, not --audit")
        info, records, _ = load_complete(
            a.audit, with_fingerprints=a.sources, verify_html=True
        )
        if a.sources:
            from .audit_inputs import compare_sources

            info["sources"] = compare_sources(records, catalog(), info["deep"])
        show(dict(consistent=True, **info))
        if a.sources and info["sources"]["differences"]:
            sys.exit(2)
    else:
        result = (
            jobs.verify_folder(
                a.folder, inputs=a.inputs, sources=a.sources, models=a.models
            )
            if a.folder is not None
            else jobs.verify(a.id, inputs=a.inputs, sources=a.sources, models=a.models)
        )
        show(result)
        if not result["verified"]:
            sys.exit(2)


def _structured(a, target):
    c = a.cmd
    if target:
        from .machines import request
    if c == "machine":
        from .machines import execute
    elif c == "workspace":
        from .workspace import execute
    else:
        from .artifacts import execute

        if a.dry_run and a.action != "gc":
            raise ValueError("--dry-run applies to gc only")

    body = (
        (json.load(sys.stdin) if a.file == "-" else read(a.file))
        if a.file
        else json.loads(a.json or "{}")
    )
    from .usage_capture import structured

    structured(body)
    if getattr(a, "all_machines", False):
        from .machines import aggregate

        result = aggregate(c, a.action, body)
    elif target:
        result = request(target, c + "/" + a.action, body)
    else:
        result = execute(a.action, body)
    if c == "machine" and a.action == "serve":
        return
    show(result)
    if a.action == "verify" and result["status"] != "match":
        sys.exit(3)


def dispatch():
    parser, commands = command_parser()
    a = parser.parse_args()
    from .usage_capture import cli

    with cli(a):
        _dispatch(a, parser, commands)


def _dispatch(a, parser, commands):
    c = a.cmd
    if c == "usage":
        from .usage import execute

        show(execute(a))
        return

    target = getattr(a, "machine", None)
    if target is not None:
        from .machine_schema import Target
        from .machines import request

        Target(machine=target)
    if c == "commands":
        from .cli_help import schema

        show(schema(commands))
    elif c == "loader":
        from .loaders import execute

        show(execute(a))
    elif c in ("release", "notifications"):
        from .cli_release import execute

        show(execute(a))
    elif c == "viewer":
        from .live_viewer import run

        show(run(a))
    elif c == "assistant":
        from .assistant import execute

        if a.action == "propose":
            if a.provider or a.model or a.effort or not (a.file or a.json):
                raise ValueError(
                    "Use --file or --json with selection, prompt, scope and inputs or viewer"
                )
            body = (
                (json.load(sys.stdin) if a.file == "-" else read(a.file))
                if a.file
                else json.loads(a.json)
            )
            if (
                isinstance(body, dict)
                and body.get("scope") == "auto"
                and "candidates" not in body
                and isinstance(body.get("selection"), dict)
                and body["selection"].get("provider") == "codex"
            ):
                from .agent_planner import propose
                from .chat_tools import Tools

                show(propose(body, tools=Tools(lambda event: None)))
            else:
                show(execute(a.action, body))
            return
        if a.file or a.json:
            raise ValueError("Use --file or --json only with propose")
        show(
            execute(
                a.action,
                {
                    k: v
                    for k, v in vars(a).items()
                    if k in ("model", "provider", "effort") and v is not None
                },
            )
        )
    elif c == "project":
        from .cli_project import execute

        show(execute(a))
    elif c == "agent":
        from .agent_setup import execute

        show(execute(a))
    elif c in ("workspace", "artifact", "machine"):
        _structured(a, target)
    elif c in cli_jobs.COMMANDS:
        cli_jobs.dispatch(a, parser, target)
    elif c == "verify":
        _verify(a, parser)
    elif c == "catalog" and target:
        show(
            [
                row
                for row in request(target, "catalog")
                if not a.family or row["family"] == a.family
            ]
        )
    elif c == "catalog":
        show(
            [
                dict(id=s.id, title=s.title, family=s.family)
                for s in catalog().values()
                if not a.family or s.family == a.family
            ]
        )
    elif c in ("add", "remove", "relocate"):
        from .registry import change

        show(
            change(
                a.name,
                getattr(a, "path", None),
                replace=c == "relocate",
                dry_run=a.dry_run,
            )
        )
    elif c == "similar":
        from .review import neighbors

        show(neighbors(catalog(), a.id, a.frame, a.limit))
    elif c == "issues":
        from .review import issues

        result = issues(
            catalog(),
            a.deep,
            a.id,
            a.limit,
            a.offset,
            key=a.key,
            sources=a.sources,
            frame_offset=a.frame_offset,
            frame_limit=a.frame_limit,
        )
        show(result)
        if a.sources and result["report"]["sources"]["differences"]:
            sys.exit(2)
    elif c == "sources":
        details = []
        catalog(diagnostics=details)
        show(details)
    elif c == "selftest" and a.export_project is not None:
        from .demo import export_project

        show(export_project(a.export_project))
    elif c == "selftest" and a.export_signals is not None:
        from .demo import sample
        from .signals import export_signals, verify_signals

        export_signals(sample(), a.export_signals, portable=True)
        result = verify_signals(a.export_signals)
        show(result)
        if result["checks"].get("FAIL"):
            sys.exit(2)
    elif c == "selftest":
        from .selftest import run

        result = run(a.models)
        show(result)
        if not result["ok"]:
            sys.exit(2)
    elif c == "doctor":
        from .doctor import doctor

        result = doctor(a.gpu, a.weights)
        show(result)
        if not result["ok"]:
            sys.exit(2)
    elif c == "index":
        from .search import search_index

        show(
            search_index(
                a.out,
                a.samples,
                device=a.device,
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
    elif c == "preferences":
        from .preferences import configure

        show(configure(a))
    elif c == "view":
        import signal
        import threading

        from .viewer import serve

        if a.revision is not None and (not a.saved or a.revision < 1):
            parser.error("--revision requires --saved and a positive revision")
        options = {"machine": target} if target else {}
        if a.saved or a.spec:
            from .workspace import execute as workspace_command

            def query(action, body):
                if target:
                    return request(target, "workspace/" + action, body)
                return workspace_command(action, body)

            if a.spec:
                spec = json.load(sys.stdin) if a.spec == "-" else read(a.spec)
                query("view-check", spec)
                _, key, rev = query("view-preview", spec)["id"].split(":")
            else:
                saved = query("view-get", dict(view=a.saved, revision=a.revision or 0))
                key, rev = saved["view"], saved["revision"]
            from .workspace_schema import GetView

            options["view"] = GetView(view=key, revision=int(rev))
        if threading.current_thread() is not threading.main_thread():
            return serve(
                a.port,
                not a.no_open,
                workspace=a.workspace,
                loop=a.loop,
                **options,
            )
        # Allow the viewer's finally block and process resource cleanup to run
        # when a launcher stops the local server.
        previous = signal.signal(signal.SIGTERM, signal.default_int_handler)
        try:
            serve(
                a.port,
                not a.no_open,
                workspace=a.workspace,
                loop=a.loop,
                **options,
            )
        except KeyboardInterrupt:
            return
        finally:
            signal.signal(signal.SIGTERM, previous)
    elif c == "report":
        from .audit_view import export

        print(
            export(a.audit, a.out, issues_only=a.issues_only, omit_notes=a.omit_notes)
        )
    elif c == "watch":
        from .night import snapshot, watch

        try:
            if a.once:
                checkpoint = snapshot(a.out)
                show(checkpoint)
                if checkpoint["state"] != "complete":
                    sys.exit(3)
                sys.exit(2 if checkpoint["checks"].get("FAIL") else 0)
            sys.exit(watch(a.out, not a.no_open))
        except KeyboardInterrupt:
            once = command("watch", str(Path(a.out).absolute()), "--once")
            print(
                f"{ui('Stopped watching. A separate audit may still be running. Check status with', '관찰을 종료했습니다. 별도로 실행 중인 검사는 계속될 수 있습니다. 상태 확인 명령은')} {once}",
                file=sys.stderr,
            )
            sys.exit(130)
    elif c == "diff":
        from .compare import compare, render_diff

        result = compare(a.before, a.after, strict=a.strict)
        if a.html:
            render_diff(result, a.html)
        if a.summary:
            result = {
                k: v
                for k, v in result.items()
                if k not in ("episodes", "changes", "alignment_details")
            }
        show(result)
        if (a.gate or a.strict) and result["gate_reasons"]:
            sys.exit(2)
    elif c == "audit":
        from .report import audit

        try:
            from contextlib import redirect_stdout

            with redirect_stdout(sys.stderr if a.json else sys.stdout):
                report = audit(
                    a.out, a.ids, a.deep, a.resume, selection_sha256=a.selection_sha256
                )
        except KeyboardInterrupt:
            print(ui("Audit interrupted.", "검사가 중단되었습니다."), file=sys.stderr)
            if (Path(a.out) / "selection.json").is_file():
                args = ["audit", str(Path(a.out).absolute())]
                if a.deep:
                    args.append("--deep")
                args.append("--resume")
                if a.json:
                    args.append("--json")
                from .records import _digest, read_selection

                token = a.selection_sha256
                if token is None:
                    try:
                        token = _digest(read_selection(Path(a.out) / "selection.json"))
                    except (OSError, ValueError):
                        pass
                if token is not None:
                    args.extend(["--selection-sha256", token])
                print(command(*args), file=sys.stderr)
            sys.exit(130)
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
            from .hub import install

            print(
                install(
                    a.task,
                    a.revision,
                    offline=a.offline,
                    activate=a.activate,
                    reviewed_license=a.reviewed_license,
                )
            )
        elif a.json:
            from .hub import inventory

            show(inventory())
        else:
            for k, v in MODELS.items():
                try:
                    print(k, v, snapshot(k))
                except OSError:
                    print(k, v, "not cached")
                except ValueError as exc:
                    print(k, v, "invalid:", str(exc))
    elif c == "mcp":
        if a.probe:
            import asyncio

            from .tools import probe

            show(asyncio.run(probe()))
        else:
            from .tools import run

            run()
    elif c == "export":
        from .signals import export_signals

        export_signals(
            load(a.id), a.out, portable=a.portable, omit_labels=a.omit_labels
        )
    elif c == "lookup":
        from .research import lookup

        show(lookup(read(Path(a.index)), a.query, a.kind, a.offset, a.limit))
    elif c == "inspect":
        from .research import export

        export(a.path, a.out, a.html)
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


def main():
    import os

    import yaml

    # Python's -B flag is process-local. Propagate it to nested CLI commands
    # so a direct invocation inside a signed app leaves the runtime immutable.
    if sys.dont_write_bytecode:
        os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    try:
        dispatch()
    except (
        OSError,
        ValueError,
        KeyError,
        IndexError,
        RuntimeError,
        sqlite3.Error,
        subprocess.SubprocessError,
        yaml.YAMLError,
    ) as ex:
        if os.environ.get("ROBOTOPS_DEBUG") == "1":
            raise
        print(f"robotctl: {ex}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
