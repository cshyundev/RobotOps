"""Public requests for the central object store."""

from typing import Literal

from pydantic import Field

from .workspace_schema import Id, Overview, Request, Row, Title

Policy = Literal["temporary", "cache", "standard", "pinned"]


class Artifact(Request):
    artifact: Id


class Begin(Request):
    """Reserve a new staging directory. Attach a recorded run now or on commit."""

    project: Id
    run: Id | None = None
    name: Title
    type: Id = "generic"
    tags: list[Title] = Field(default_factory=list, max_length=64)
    metadata: dict = Field(default_factory=dict)
    inputs: list[Id] = Field(default_factory=list)
    retention: Policy = "standard"


class Import(Begin):
    """Copy a complete file or directory. The source is never moved or removed."""

    path: str = Field(min_length=1)


class Commit(Artifact):
    run: Id | None = None


class Search(Request):
    project: Id | None = None
    run: Id | None = None
    experiment: str | None = None
    repository: Id | None = None
    type: Id | None = None
    tag: str | None = None
    query: str = ""
    offset: Row = 0
    limit: int = Field(default=100, ge=1, le=500)


class Destination(Artifact):
    path: str = Field(min_length=1)


class File(Artifact):
    file: str


class Share(Artifact):
    project: Id


class Retain(Artifact):
    retention: Policy


class Scan(Request):
    """Inventory candidate groups only. No state updates or migration."""

    roots: list[str] = Field(min_length=1, max_length=500)


class Repository(Request):
    project: Id
    repository: Id
    path: str = Field(min_length=1)


class Snapshot(Request):
    repository: Id


class DryRun(Request):
    dry_run: Literal[True] = True


ACTIONS = {
    "begin": Begin,
    "commit": Commit,
    "import": Import,
    "inspect": Artifact,
    "search": Search,
    "resolve": Artifact,
    "materialize": Destination,
    "verify": Artifact,
    "lineage": Artifact,
    "share": Share,
    "retain": Retain,
    "usage": Overview,
    "gc": DryRun,
    "scan": Scan,
    "repository": Repository,
    "snapshot": Snapshot,
    "repositories": Overview,
    "preview": File,
    "staging": Overview,
}
READ = {"inspect", "search", "verify", "lineage", "usage", "gc", "preview"}
