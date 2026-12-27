import argparse
import json
import re
import shlex
import sys
from pathlib import Path

from . import jobs
from .checks import validate
from .data import catalog, load
from .util import read


def _command(*args):
    # The source launcher preserves cwd. It may not be on the user's PATH.
    if Path(sys.argv[0]).name == "cli.py":
        launcher = Path(__file__).resolve().parents[1] / "robotctl"
        if launcher.is_file():
            return shlex.join([str(launcher), *args])
        return shlex.join([sys.executable, "-m", "robotops.cli", *args])
    return shlex.join([sys.argv[0], *args])


def _queue_notice(ids):
    print(
        f"모델 패키지가 없어 실행을 보류한 작업 {len(ids)}건 · {', '.join(ids)}\n"
        "RobotOps의 models 옵션을 설치한 환경에서 같은 ROBOTOPS_HOME으로 robotctl worker를 실행하세요.",
        file=sys.stderr,
    )


def _submitted(job_id, *, queue_only=False):
    print(job_id)
    if not queue_only and jobs.waiting_for_models(job_id):
        _queue_notice([job_id])


def command_parser():
    from .cli_help import DESCRIPTIONS, NOTES, guide, release

    parser = argparse.ArgumentParser(
        prog="robotctl",
        description="RobotOps · 로봇 시연 검사와 실험 관리",
        epilog=guide(),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "-V",
        "--version",
        action="version",
        version=f"RobotOps {release()}",
        help="RobotOps 버전 표시",
    )
    sub = parser.add_subparsers(dest="cmd", required=True, metavar="COMMAND")
    for name, args in {
        "commands": [],
        "artifact": [],
        "workspace": [],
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
    }.items():
        p = sub.add_parser(
            name,
            description=DESCRIPTIONS.get(name),
            epilog=NOTES.get(name),
            formatter_class=argparse.RawDescriptionHelpFormatter,
        )
        for key in args:
            p.add_argument(key)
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

            p.add_argument("action", choices=["schema", *ACTIONS])
            src = p.add_mutually_exclusive_group()
            src.add_argument("--json", help="Request object as JSON")
            src.add_argument(
                "--file", help="Read a JSON object from a file or - for stdin"
            )
        if name in ("check", "audit", "issues"):
            p.add_argument(
                "--deep",
                action="store_true",
                help="저장된 전체 디코딩 결과 읽기"
                if name == "issues"
                else "영상 전체 디코딩 포함",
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
            p.add_argument("--ids", nargs="+", help="선택할 시연 ID 목록")
            p.add_argument(
                "--resume", action="store_true", help="변경되지 않은 검사 기록 재사용"
            )
            p.add_argument(
                "--json",
                action="store_true",
                help="Write the final summary alone to stdout and send progress to stderr",
            )
            p.add_argument(
                "--selection-sha256",
                help="With --resume, require the saved selection digest before scanning",
            )
        if name == "selftest":
            p.add_argument("--models", action="store_true")
        if name == "models":
            p.add_argument(
                "--json",
                action="store_true",
                help="Show cache, runtime and tested revisions",
            )
        if name == "download":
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
        if name in ("plan", "submit"):
            p.add_argument(
                "--base-dir", help="Resolve relative inspect paths from this directory"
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
        if name == "index":
            p.add_argument(
                "--samples",
                type=int,
                default=3,
                help="시연별 대표 영상 수 (1~12, 기본 3)",
            )
            p.add_argument(
                "--device",
                choices=("auto", "cpu", "mps", "cuda"),
                default="auto",
                help="특징 추출 장치 선택 (기본 auto)",
            )
            p.add_argument("--ids", nargs="+", help="선택할 시연 ID 목록")
            p.add_argument(
                "--allow-partial",
                action="store_true",
                help="일부 시연에 실패해도 색인 저장",
            )
            p.add_argument(
                "--force",
                action="store_true",
                help="시연별 색인 캐시를 쓰지 않고 대표 프레임 다시 읽기",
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
        if name == "catalog":
            p.add_argument("--family")
        if name == "demo":
            demo_export = p.add_mutually_exclusive_group()
            demo_export.add_argument(
                "--export-project",
                metavar="DIR",
                help="Write a synthetic RGB recording, CPU job, signal export and instructions in a new directory",
            )
            demo_export.add_argument(
                "--export-signals",
                metavar="DIR",
                help="Export and verify the synthetic numerical recording without starting a viewer",
            )
        if name == "view":
            p.add_argument(
                "--workspace",
                action="store_true",
                help="Open the project and dataset workspace",
            )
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
        if name in ("remote", "add", "remove", "relocate"):
            p.add_argument("--dry-run", action="store_true")
        if name == "lineage":
            p.add_argument(
                "registry",
                nargs="?",
                help="Optional v1 registry URL. Omit for a local receipt.",
            )
            p.add_argument("--publish", action="store_true")
    return parser, sub.choices


def dispatch():
    parser, commands = command_parser()
    a = parser.parse_args()
    c = a.cmd

    def show(x):
        print(json.dumps(x, ensure_ascii=False, default=str, indent=2))

    target = getattr(a, "machine", None)
    if target is not None:
        from .machine_schema import Target
        from .machines import request

        Target(machine=target)
    if c == "commands":
        from .cli_help import schema

        show(schema(commands))
    elif c in ("workspace", "artifact", "machine"):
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
    elif c == "demo" and a.export_project is not None:
        from .demo import export_project

        show(export_project(a.export_project))
    elif c == "demo" and a.export_signals is not None:
        from .demo import sample
        from .signals import export_signals, verify_signals

        export_signals(sample(), a.export_signals, portable=True)
        result = verify_signals(a.export_signals)
        show(result)
        if result["checks"].get("FAIL"):
            sys.exit(2)
    elif c in ("view", "demo"):
        import signal
        import threading

        from .viewer import serve

        if threading.current_thread() is not threading.main_thread():
            return serve(
                a.port,
                not a.no_open,
                demo=c == "demo",
                workspace=getattr(a, "workspace", False),
                **({"machine": target} if target else {}),
            )
        # Allow the viewer's finally block and process resource cleanup to run
        # when a launcher stops the local server.
        previous = signal.signal(signal.SIGTERM, signal.default_int_handler)
        try:
            serve(
                a.port,
                not a.no_open,
                demo=c == "demo",
                workspace=getattr(a, "workspace", False),
                **({"machine": target} if target else {}),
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
            once = _command("watch", str(Path(a.out).absolute()), "--once")
            print(
                f"관찰을 종료했습니다. 별도로 실행 중인 검사는 계속될 수 있습니다. 상태 확인 명령은 {once}",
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
            print("검사를 중단했습니다.", file=sys.stderr)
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
                print(_command(*args), file=sys.stderr)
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

            print(install(a.task, a.revision, offline=a.offline, activate=a.activate))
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
    elif c == "plan":
        show(
            jobs.plan(jobs.load_yaml(a.file, base_dir=a.base_dir), verify_assets=True)[
                1
            ]
        )
    elif c == "submit" and target:
        item = request(
            target,
            "submit",
            dict(
                spec=jobs.load_yaml(a.file, base_dir=a.base_dir),
                queue_only=a.queue_only,
            ),
        )
        print(item["id"])
        if item.get("warning"):
            print(item["warning"], file=sys.stderr)
    elif c == "submit":
        _submitted(
            jobs.submit(jobs.load_yaml(a.file, base_dir=a.base_dir), not a.queue_only),
            queue_only=a.queue_only,
        )
    elif c == "worker" and a.id is not None:
        if len(a.id) != 1:
            parser.error("Use worker --id with one job ID")
        key = a.id[0]
        result = jobs.run_one(key)
        if result is None:
            print(
                f"Queue busy · {key} · 다른 워커가 큐를 사용 중입니다.", file=sys.stderr
            )
            sys.exit(3)
        show(result)
        if result["status"] == "queued":
            print(
                f"모델 패키지 필요 · {key} · models 환경에서 robotctl worker --id {key}로 다시 실행하세요.",
                file=sys.stderr,
            )
            sys.exit(3)
        if result["status"] != "completed":
            sys.exit(2)
    elif c == "worker":
        pending = jobs.worker()
        if pending:
            _queue_notice(pending)
            sys.exit(3)
    elif c == "_step":
        jobs.step(a.id, int(a.index))
    elif c == "wait":

        def progress(state, step, total):
            print(f"{a.id} · {state} · {step}/{total}", file=sys.stderr, flush=True)

        try:
            result = jobs.wait(
                a.id, a.timeout, progress=progress if a.progress else None
            )
        except KeyboardInterrupt:
            print(
                f"대기만 중단했습니다. 작업 상태는 {_command('status', a.id)}로 확인하세요.",
                file=sys.stderr,
            )
            sys.exit(130)
        show(result)
        if result["status"] in ("queued", "running"):
            print(
                f"Wait timeout · {a.id} · {result['status']} · 작업은 취소하지 않았습니다.",
                file=sys.stderr,
            )
            sys.exit(3)
        if result["status"] != "completed":
            sys.exit(2)
    elif c == "status":
        if a.summary or a.id is not None:
            if (a.summary and a.id is not None) or any(
                x is not None for x in (a.state, a.offset, a.limit)
            ):
                parser.error("Use status ID or status --summary without other filters")
            if target:
                show(request(target, "jobs", dict(summary=a.summary, id=a.id)))
            else:
                show(jobs.queue_summary() if a.summary else jobs.status(a.id))
        elif target:
            show(
                request(
                    target,
                    "jobs",
                    dict(state=a.state, offset=a.offset or 0, limit=a.limit),
                )
            )
        else:
            show(
                jobs.select_jobs(
                    jobs.list_jobs(), state=a.state, offset=a.offset or 0, limit=a.limit
                )
            )
    elif c == "logs" and not target and not a.follow:
        text, clipped = jobs.log_tail(a.id, lines=a.lines)
        if clipped:
            print(
                "요청한 줄이 마지막 1 MiB를 넘어 로그 앞부분을 생략했습니다.",
                file=sys.stderr,
            )
        print(text, end="" if text.endswith("\n") else "\n")
    elif c == "logs":
        import time

        from .machine_api import dispatch as local_call

        previous = ""
        while True:
            q = dict(id=a.id, lines=a.lines)
            data = request(target, "logs", q) if target else local_call("logs", q)
            text, clipped = data["text"], data["clipped"]
            if text != previous:
                if clipped:
                    print("Log tail clipped to 1 MiB", file=sys.stderr)
                print(
                    text.removeprefix(previous),
                    end="" if text.endswith("\n") else "\n",
                    flush=True,
                )
            if not a.follow or data["status"] not in ("running", "queued"):
                break
            previous = text
            time.sleep(1)
    elif c == "preview":
        print(jobs.export_preview(a.id, a.step, a.out))
    elif c == "results":
        show([str(p) for p in jobs.job(a.id).glob("step-*/*")])
    elif (
        c == "verify"
        and a.models
        and any(x is not None for x in (a.index, a.signals, a.audit))
    ):
        parser.error("--models requires a job ID, --folder or --search")
    elif c == "verify" and a.index is not None:
        from .research import verify_sources

        if not a.root or a.inputs or a.sources:
            parser.error("use verify --index JSON --root PATH")
        result = verify_sources(read(a.index), a.root)
        show(result)
        if result["differences"]:
            sys.exit(2)
    elif c == "verify" and a.root is not None:
        parser.error("--root requires --index")
    elif c == "verify" and a.signals is not None:
        from .signals import verify_signals

        if a.sources or a.inputs:
            parser.error(
                "--signals checks the exported pair only. Omit --sources and --inputs"
            )
        result = verify_signals(a.signals)
        show(result)
        if result["checks"].get("FAIL"):
            sys.exit(2)
    elif c == "verify" and a.search is not None:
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
    elif c == "verify" and a.audit is not None:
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
    elif c == "verify":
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
    elif c == "export-job":
        show(jobs.export_job(a.id, a.out))
    elif c == "retry":
        _submitted(jobs.retry(a.id, launch=not a.queue_only), queue_only=a.queue_only)
    elif c == "resume":
        jobs.resume(a.id, launch=not a.queue_only)
        if a.queue_only:
            print(a.id)
        elif jobs.waiting_for_models(a.id):
            _queue_notice([a.id])
    elif c == "cancel":
        jobs.cancel(a.id)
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
