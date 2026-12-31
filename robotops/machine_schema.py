"""Machine input contracts shared by the CLI, peer, browser and MCP."""

from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from .artifact_schema import READ
from .workspace_schema import READ as WORKSPACE_READ
from .workspace_schema import Id, Overview, Request, Row

PROTOCOL = 2
HOST_PATTERN = r"^[a-zA-Z0-9][a-zA-Z0-9_.@-]{0,180}$"
SESSION_PATTERN = r"[A-Za-z0-9_-]{43}"


class Target(Request):
    machine: Id


class Profile(Target):
    host: str = Field(pattern=HOST_PATTERN)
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
                not name.startswith("/") or not name.isprintable()
            ):
                raise ValueError("Use absolute remote paths or the default robotctl")
        if self.ssh_config is not None:
            config = Path(self.ssh_config).expanduser().resolve(strict=True)
            if not config.is_file():
                raise ValueError("Expected SSH config file")
            self.ssh_config = str(config)
        return self


class Browse(Request):
    """Search local and cached heads without opening SSH connections."""

    kind: Literal["project", "dataset"]
    machine: Id | None = None
    query: str = Field(default="", max_length=256)
    sources: bool = False
    archived: bool = False
    offset: Row = 0
    limit: int = Field(default=50, ge=1, le=200)

    @model_validator(mode="after")
    def sources_only(self):
        if self.archived and self.kind != "project":
            raise ValueError("archived requires project")
        if self.sources and self.kind != "dataset":
            raise ValueError("sources requires dataset")
        return self


class Sync(Target):
    summary: bool = False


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
    "sync": Sync,
    "browse": Browse,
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
WEB_ACTIONS = frozenset(
    {
        "add",
        "list",
        "connect",
        "disconnect",
        "sync",
        "cache",
        "inventory",
        "browse",
        "status",
        "catalog",
    }
)
REMOTE_READ = {
    "workspace": WORKSPACE_READ | {"restore"},
    "artifact": READ,
}
