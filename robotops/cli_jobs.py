"""Job lifecycle commands. Use shared services for both local and SSH jobs."""

import sys

from . import jobs
from .cli_output import command, show
from .report_ui import text as ui

COMMANDS = frozenset(
    {
        "plan",
        "submit",
        "worker",
        "_step",
        "wait",
        "status",
        "logs",
        "preview",
        "results",
        "export-job",
        "retry",
        "resume",
        "cancel",
        "lineage",
    }
)


def _queue_notice(ids):
    print(
        f"{ui('Jobs blocked by missing model packages ·', '모델 패키지가 없어 실행을 보류한 작업')} {len(ids)}{ui(' jobs ·', '건 ·')} {', '.join(ids)}\n"
        + ui(
            "Run robotctl worker with the models extra and the same ROBOTOPS_HOME.",
            "RobotOps의 models 옵션을 설치한 환경에서 같은 ROBOTOPS_HOME으로 robotctl worker를 실행하세요.",
        ),
        file=sys.stderr,
    )


def _submitted(job_id, *, queue_only=False):
    print(job_id)
    if not queue_only and jobs.waiting_for_models(job_id):
        _queue_notice([job_id])


def _wait(a):

    def progress(state, step, total):
        print(f"{a.id} · {state} · {step}/{total}", file=sys.stderr, flush=True)

    try:
        result = jobs.wait(a.id, a.timeout, progress=progress if a.progress else None)
    except KeyboardInterrupt:
        print(
            f"{ui('Stopped waiting. Check job status with', '대기만 중단했습니다. 작업 상태는')} {command('status', a.id)}{ui('.', '로 확인하세요.')}",
            file=sys.stderr,
        )
        sys.exit(130)
    show(result)
    if result["status"] in ("queued", "running"):
        print(
            f"Wait timeout · {a.id} · {result['status']} {ui('· The job was not canceled.', '· 작업은 취소하지 않았습니다.')}",
            file=sys.stderr,
        )
        sys.exit(3)
    if result["status"] != "completed":
        sys.exit(2)


def _status(a, parser, target):
    from .machines import request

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


def _logs(a, target):
    from .machines import request

    if not target and not a.follow:
        text, clipped = jobs.log_tail(a.id, lines=a.lines)
        if clipped:
            print(
                ui(
                    "Earlier log lines omitted beyond the last 1 MiB.",
                    "요청한 줄이 마지막 1 MiB를 넘어 로그 앞부분을 생략했습니다.",
                ),
                file=sys.stderr,
            )
        print(text, end="" if text.endswith("\n") else "\n")
    else:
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


def dispatch(a, parser, target):
    c = a.cmd
    if target:
        from .machines import request
    if c == "plan":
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
                f"Queue busy · {key} {ui('· Another worker is using the queue.', '· 다른 워커가 큐를 사용 중입니다.')}",
                file=sys.stderr,
            )
            sys.exit(3)
        show(result)
        if result["status"] == "queued":
            print(
                f"{ui('Model packages required ·', '모델 패키지 필요 ·')} {key} {ui('· In the models environment run robotctl worker --id', '· models 환경에서 robotctl worker --id')} {key}{ui(' to retry.', '로 다시 실행하세요.')}",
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
        _wait(a)
    elif c == "status":
        _status(a, parser, target)
    elif c == "logs":
        _logs(a, target)
    elif c == "preview":
        print(jobs.export_preview(a.id, a.step, a.out))
    elif c == "results":
        show([str(p) for p in jobs.job(a.id).glob("step-*/*")])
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
    elif c == "lineage":
        from .lineage import bridge

        show(bridge(jobs.job(a.id), a.registry, a.publish))
