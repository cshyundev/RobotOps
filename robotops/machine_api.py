"""Bounded operations for a single RobotOps owner. No user-supplied commands."""

import os
import platform
import secrets
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Literal
from uuid import uuid4

import psutil
from pydantic import Field, model_validator

from . import artifacts, jobs, util, workspace
from .artifact_schema import READ
from .cli_help import release
from .workspace_schema import READ as WORKSPACE_READ
from .workspace_schema import WEB, Id, Overview, Request, Row

PROTOCOL = 1


class Target(Request):
    machine: Id


class Profile(Target):
    host: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.@-]{0,180}$")
    executable: str = "robotctl"
    home: str | None = None
    ssh_config: str | None = None

    @model_validator(mode="after")
    def check(self):
        if self.machine == "local":
            raise ValueError("local is reserved")
        for name in [
            self.home,
            None if self.executable == "robotctl" else self.executable,
        ]:
            if name is not None and (
                not name.startswith("/") or "\n" in name or "\x00" in name
            ):
                raise ValueError("Use absolute remote paths or the default robotctl")
        if self.ssh_config is not None:
            self.ssh_config = str(
                Path(self.ssh_config).expanduser().resolve(strict=True)
            )
        return self


class Serve(Request):
    port: int = Field(ge=1024, le=65535)


class JobList(Request):
    id: str | None = None
    state: str | None = None
    summary: bool = False
    offset: Row = 0
    limit: int | None = Field(default=None, ge=1)


class Tail(Request):
    id: str
    lines: int | None = Field(default=None, ge=1, le=10000)


class Submission(Request):
    spec: dict
    queue_only: bool = True


class Query(Target):
    request: dict = Field(default_factory=dict)


class RequestJob(Target, Submission):
    pass


class Lookup(Query):
    group: Literal["workspace", "artifact"]
    action: str


ACTIONS = {
    "add": Profile,
    "list": Overview,
    "connect": Target,
    "disconnect": Target,
    "sync": Target,
    "status": Target,
    "cache": Target,
    "inventory": Overview,
    "jobs": Query,
    "logs": Query,
    "catalog": Target,
    "submit": RequestJob,
    "query": Lookup,
    "serve": Serve,
}
REMOTE_READ = {
    "workspace": WORKSPACE_READ | {"restore"},
    "artifact": READ,
}


def node_id():
    def create(s):
        record = s.get("machine_identity", "owner", {})
        if not record:
            record = s.write("machine_identity", "owner", dict(id=uuid4().hex))
        return record["id"]

    return workspace.transact(create, True)


def devices():
    cmd = shutil.which("nvidia-smi")
    if not cmd:
        return {"status": "unavailable", "items": []}
    try:
        data = subprocess.run(
            [
                cmd,
                "--query-gpu=index,name,utilization.gpu,memory.used,memory.total",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=4,
            check=True,
        )
        items = []
        for line in data.stdout.splitlines():
            index, name, percent, used, total = [x.strip() for x in line.split(",")]
            items.append(
                dict(
                    index=int(index),
                    name=name,
                    percent=float(percent) if percent.isnumeric() else None,
                    used_mib=int(used),
                    total_mib=int(total),
                )
            )
        return dict(status="ok", items=items)
    except (OSError, ValueError, subprocess.SubprocessError):
        return dict(status="unavailable", items=[])


def metrics():
    mem = psutil.virtual_memory()
    disks = {}
    for label, p in [("state", util.STATE), ("artifacts", artifacts.objects.root())]:
        while not p.exists() and p != p.parent:
            p = p.parent
        disks[label] = shutil.disk_usage(p)._asdict()
    return dict(
        at=workspace.now(),
        version=release(),
        system=platform.system(),
        cpu_percent=psutil.cpu_percent(interval=0.1),
        cores=psutil.cpu_count(),
        ram=dict(total=mem.total, available=mem.available),
        disk=disks,
        gpu=devices(),
    )


def inventory():
    def collect(s):
        overview = s.overview()
        # Store descriptors and lineage only, never arrays, HTML, job logs or file contents.
        return dict(
            project=[
                dict(project=p["project"], title=p["title"])
                for p in overview["project"]
            ],
            dataset=overview["dataset"],
            release=[
                {k: v for k, v in r.items() if k != "episodes"}
                | dict(episodes=len(r["episodes"]))
                for r in overview["release"]
            ],
            run=[
                {
                    k: r[k]
                    for k in ("project", "experiment", "run", "inputs", "registered")
                }
                for r in overview["run"]
            ],
            link=overview["link"],
            artifact=[
                {
                    k: a[k]
                    for k in (
                        "artifact",
                        "name",
                        "project",
                        "projects",
                        "experiment",
                        "run",
                        "version",
                        "type",
                        "files",
                        "bytes",
                        "digest",
                        "tags",
                    )
                }
                for a in artifacts.catalog(s)
            ],
        )

    return dict(
        owner=node_id(),
        synced=workspace.now(),
        metrics=metrics(),
        **workspace.transact(collect),
    )


def submit(q):
    from .planning import config

    spec = config(q.spec)
    for step in spec["steps"]:
        if step["task"] not in ("audit", "infer") or (
            step["task"] == "audit" and not step.get("ids")
        ):
            raise ValueError(
                "Only inference or audits with explicit catalog IDs are supported"
            )
    key = jobs.submit(spec, launch=False)
    response = dict(id=key, queue_only=q.queue_only)
    if not q.queue_only:
        # Target this one ID, never wake a general worker on a shared host.
        try:
            child = subprocess.Popen(
                [sys.executable, "-B", "-m", "robotops.cli", "worker", "--id", key],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                env=jobs._env(),
            )
            threading.Thread(target=child.wait, daemon=True).start()
        except OSError:
            response["warning"] = "Submitted, but worker launch failed. Inspect status."
    return response


def dispatch(op, body):
    if op == "status":
        return metrics()
    if op == "inventory":
        return inventory()
    if op == "catalog":
        from .data import catalog

        return [
            dict(id=s.id, title=s.title, family=s.family) for s in catalog().values()
        ]
    if op == "jobs":
        q = JobList.model_validate(body)
        if q.state is not None and q.state not in (*jobs.JOB_STATES, "unreadable"):
            raise ValueError("Invalid job filter")
        if (q.id is not None or q.summary) and (
            q.state or q.offset or q.limit or (q.id is not None and q.summary)
        ):
            raise ValueError("Choose a job ID, a summary or list filters")
        if q.id is not None:
            return jobs.status(q.id)
        if q.summary:
            return jobs.queue_summary()
        return jobs.select_jobs(
            jobs.list_jobs(), offset=q.offset, limit=q.limit, state=q.state
        )
    if op == "logs":
        q = Tail.model_validate(body)
        text, clipped = jobs.log_tail(q.id, lines=q.lines)
        return dict(text=text, clipped=clipped, status=jobs.status(q.id)["status"])
    if op == "submit":
        return submit(Submission.model_validate(body))
    group, _, action = op.partition("/")
    if group == "workspace" and action in WEB:
        return workspace.execute(action, body, web=True)
    if group == "artifact" and action in READ | {"share"}:
        return artifacts.execute(action, body, web=True)
    raise ValueError("Unsupported remote operation")


class Peer:
    def __init__(self):
        self.token = secrets.token_urlsafe(32)
        self.owner = node_id()

    def handshake(self):
        return dict(
            protocol=PROTOCOL, version=release(), token=self.token, owner=self.owner
        )

    def authorized(self, handler):
        return len(
            handler.headers.get_all("Authorization", [])
        ) == 1 and secrets.compare_digest(
            handler.headers.get("Authorization", "").encode(),
            ("Bearer " + self.token).encode(),
        )

    def post(self, handler):
        if handler.path != "/rpc":
            return handler.send({}, code=403)
        try:
            q = handler.read_object()
            if q is None:
                return
            if (
                set(q) != {"op", "request"}
                or not isinstance(q["op"], str)
                or not isinstance(q["request"], dict)
            ):
                raise ValueError("Invalid RPC request")
            handler.send(dispatch(q["op"], q["request"]))
        except Exception as ex:
            handler.send(dict(error=str(ex)), code=422)


def serve(port):
    # SSH owns the only writer. EOF closes the headless peer, not submitted workers.
    import signal

    from .viewer import serve as viewer

    def watch():
        os.read(0, 1)
        os.kill(os.getpid(), signal.SIGTERM)

    threading.Thread(target=watch, daemon=True).start()
    viewer(port, False, peer=Peer())
