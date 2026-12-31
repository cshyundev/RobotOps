"""Strict request contracts shared by CLI, MCP and the local workspace."""

from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    model_serializer,
    model_validator,
)

from .usage_store import Query as UsageQuery

Id = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")]
Ref = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}@r[1-9][0-9]*$")]
Title = Annotated[str, Field(min_length=1, max_length=160, pattern=r"\S")]
Row = Annotated[int, Field(ge=0)]
# Existing unnumbered IDs denote the first view of each type. The suffix is
# an identity, never a count or an array index. Sparse IDs need no placeholders.
_SUFFIX = r"(?:[2-9]|[1-9][0-9]+)"
ViewId = Annotated[
    str, Field(pattern=rf"^(?:scene|signal|image){_SUFFIX}?$", max_length=64)
]
ChartId = Annotated[str, Field(pattern=rf"^signal{_SUFFIX}?$", max_length=64)]
ExtraImage = Annotated[str, Field(pattern=rf"^image{_SUFFIX}$", max_length=64)]
ImageBindings = dict[ExtraImage, str]
Panel = ViewId | Literal["checks", "notes", "values", "streams"]


def panel_kind(panel):
    return (
        panel.rstrip("0123456789")
        if panel.startswith(("scene", "image", "signal"))
        else panel
    )


def check_tree(node, depth=0, seen=None):
    if node is None:
        return
    if seen is None:
        seen = set()
    if isinstance(node, str):
        if node in seen:
            raise ValueError("Duplicate panel. A panel may appear once per view")
        seen.add(node)
    else:
        # Bound recursion on untrusted payloads, independent of panel count.
        if depth >= 32:
            raise ValueError("Too many splits")
        check_tree(node.first, depth + 1, seen)
        check_tree(node.second, depth + 1, seen)


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Dataset(Request):
    """Register a local source and publish its initial immutable manifest."""

    dataset: Id
    title: Title
    path: str | None = None
    loader: str | None = None
    catalog_ids: list[str] = Field(default_factory=list, max_length=2000)


class SourceRef(Request):
    dataset: Id


class Release(Request):
    release: Ref


TaskId = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]


class Tasks(Request):
    id: TaskId | None = None
    limit: int = Field(default=20, ge=1, le=100)


class CancelTask(Request):
    id: TaskId


class ViewerState(Request):
    release: Ref | None = None
    episode: Id | None = None

    @model_validator(mode="after")
    def complete(self):
        if (self.release is None) != (self.episode is None):
            raise ValueError("Provide both release and episode")
        return self


class PlotRange(Request):
    first: Row
    last: Row

    @model_validator(mode="after")
    def ordered(self):
        if self.first >= self.last:
            raise ValueError("Choose increasing row bounds")
        return self


class Viewport(Request):
    release: Ref
    episode: Id
    digest: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
    row: Row
    yaw: float = -0.78
    pitch: float = Field(default=0.35, ge=-1.48, le=1.48)
    zoom: float = Field(default=1, ge=0.1, le=5)
    space: str = Field(default="", pattern=r"^(world|follow|[0-9]{0,6})$")
    mode: Literal["off", "wire", "image"] = "image"
    depth: int = Field(default=25, ge=5, le=100, multiple_of=5)
    trail: Literal["0", "30", "90", "all"] = "30"
    speed: Literal[".25", ".5", "1", "2"] = "1"
    loop: bool = False
    overlay: bool = True
    skeleton: bool = True
    notes: Literal["all", "subtask", "caption"] = "all"
    ranges: dict[ChartId, PlotRange] = Field(default_factory=dict)


class RememberView(Request):
    project: Id | None = None
    viewer: Viewport | None = None

    @model_validator(mode="after")
    def single(self):
        if (self.project is None) == (self.viewer is None):
            raise ValueError("Choose a project or a viewer")
        return self


class Check(Release):
    """Compare content, including nested dependencies, even if file sizes match."""


class Manifest(Release):
    """Read the pinned file hashes and episode metadata, including stale versions."""

    offset: Row = 0
    limit: int = Field(default=100, ge=1, le=500)


class Retention(Request):
    """Keep for N idle days, until a fixed ISO date (UTC), or forever."""

    ttl: str | None = Field(
        default=None, pattern=r"^(forever|[1-9][0-9]{0,3}d|[0-9]{4}-[0-9]{2}-[0-9]{2})$"
    )


class Window(Request):
    start_s: float = Field(ge=0)
    end_s: float = Field(gt=0)


class Derive(Retention):
    window: Window | None = None

    dataset: Id
    title: Title
    parents: list[Ref] = Field(min_length=1, max_length=64)
    episodes: list[Id] = Field(default_factory=list)
    artifacts: list[Id] = Field(default_factory=list)
    annotation_artifacts: dict[Id, Id] = Field(default_factory=dict)
    drafts: dict[Id, Row] = Field(default_factory=dict)
    previous: Row = 0


class Selection(Release):
    episode: Id


class ReadPrimitive(Selection):
    name: str
    row: Row = 0
    reference: Row | None = None
    offset: Row = 0
    limit: int = Field(default=256, ge=1, le=4096)
    part: Literal["values", "faces"] = "values"


class ReadRows(Selection):
    start: Row = 0
    count: int = Field(default=1, ge=1, le=100)
    channels: list[str] = Field(default_factory=list)


class Note(Request):
    type: Literal["subtask", "caption"]
    start: Row
    end: Row
    text: str = Field(min_length=1, max_length=4096, pattern=r"\S")
    author: Title = "local"


class Draft(Selection):
    """Replace the full draft. Both start and end are inclusive episode row indices."""

    previous: Row
    notes: list[Note] | None = Field(
        max_length=10000, description="null discards this draft"
    )


class Split(Request):
    direction: Literal["x", "y"]
    ratio: float = Field(ge=0.05, le=0.95)
    first: "Split | Panel"
    second: "Split | Panel"


class Trace(Request):
    signal: str
    axis: Row = 0
    hidden: bool = False


class Chart(Request):
    series: list[Trace] = Field(min_length=1)
    scale: Literal["shared", "independent"] = "shared"

    @model_validator(mode="after")
    def valid(self):
        if all(s.hidden for s in self.series) or len(
            {(s.signal, s.axis) for s in self.series}
        ) != len(self.series):
            raise ValueError("Select distinct traces and keep at least one visible")
        return self


RGB = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]


class ComponentStyle(Request):
    """One sparse override on a named component in one panel."""

    panel: ViewId
    kind: Literal[
        "world", "cloud", "path", "skeleton", "hand", "camera", "trace", "layer"
    ]
    name: str = Field(default="", max_length=512)
    axis: Row = 0
    visible: bool | None = None
    up: Literal["auto", "z", "y", "down"] | None = None
    grid: bool | None = None
    axes: bool | None = None
    origin: Literal["center", "zero"] | None = None
    color: RGB | Literal["auto"] | None = None
    point: RGB | Literal["auto"] | None = None
    size: int | None = Field(default=None, ge=1, le=24)
    opacity: float | None = Field(default=None, ge=0, le=1)
    width: float | None = Field(default=None, ge=1, le=10)
    trail: Literal["0", "30", "90", "all"] | None = None
    mode: Literal["off", "wire", "image"] | None = None
    depth: int | None = Field(default=None, ge=5, le=100)
    overlay: bool | None = None
    skeleton: bool | None = None
    yaw: float | None = Field(default=None, ge=-10000, le=10000)
    pitch: float | None = Field(default=None, ge=-1.48, le=1.48)
    zoom: float | None = Field(default=None, ge=0.1, le=5)

    @model_serializer(mode="wrap")
    def sparse(self, handler):
        # Keep layout histories and agent context proportional to actual edits.
        return {k: v for k, v in handler(self).items() if v is not None}

    @model_validator(mode="after")
    def compatible(self):
        spatial = panel_kind(self.panel) == "scene"
        allowed = {
            "world": {"up", "grid", "axes", "origin"}
            | ({"yaw", "pitch", "zoom"} if self.panel != "scene" else set()),
            "cloud": {"visible", "size", "color", "opacity"},
            "path": {"visible", "color", "point", "size", "width", "trail"},
            "hand": {"visible", "color", "point", "size"},
            "skeleton": {"visible", "color", "point", "size"},
            "camera": {"depth", "mode"}
            if spatial
            else {"overlay", "skeleton", "trail"},
            "trace": {"color", "width"},
            "layer": {"visible"},
        }[self.kind]
        if (
            (self.panel.startswith("signal") != (self.kind == "trace"))
            or (panel_kind(self.panel) == "image" and self.kind != "camera")
            or ((self.kind == "world") != (self.name == ""))
            or (self.axis and self.kind != "trace")
        ):
            raise ValueError("Incompatible component target")
        fields = set(self.model_dump(exclude_none=True)) - {
            "name",
            "axis",
            "panel",
            "kind",
        }
        if not fields <= allowed:
            raise ValueError("Unsupported style for this component")
        return self


def unique_styles(items):
    if len({(s.panel, s.kind, s.name, s.axis) for s in items}) != len(items):
        raise ValueError("Duplicate component target")
    return items


Styles = Annotated[
    list[ComponentStyle], Field(max_length=256), AfterValidator(unique_styles)
]


class Layout(Selection):
    """Save a named layout using the current revision as an optimistic lock."""

    name: Title
    previous: Row
    stream: str | None = None
    reference: Row = 0
    tree: Split | Panel
    images: ImageBindings = Field(default_factory=dict)
    styles: Styles = Field(default_factory=list)
    charts: dict[ChartId, Chart] = Field(default_factory=dict)
    signal: str | None = None
    camera: str | None = None
    axis: Row = 0
    author: Title = "local"

    @model_validator(mode="after")
    def valid_tree(self):
        if "signal" in self.charts:
            primary = self.charts["signal"].series[0]
            if self.signal is not None and (self.signal, self.axis) != (
                primary.signal,
                primary.axis,
            ):
                raise ValueError("Primary signal and chart disagree")
            self.signal, self.axis = primary.signal, primary.axis
        check_tree(self.tree)
        return self


class ViewRef(Selection):
    name: Title
    revision: Row = 0


class Preference(Selection):
    """Remember an episode and named view across browser sessions."""

    name: Title | None = None


class Project(Request):
    project: Id | None = None
    title: Title
    repositories: list[Title] = Field(default_factory=list, max_length=64)
    goal: str = Field(default="", max_length=4096)


class ProjectContext(Request):
    """Compact registered evidence by project key or unambiguous title."""

    project: Title
    limit: int = Field(default=5, ge=1, le=20)


class ProjectUpdate(Request):
    project: Id
    action: Literal["rename", "archive", "restore"]
    title: Title | None = None

    @model_validator(mode="after")
    def check_title(self):
        if (self.action == "rename") != (self.title is not None):
            raise ValueError("Only rename takes a title")
        return self


class Link(Release):
    project: Id
    previous: Ref | None = None


class Lineage(Request):
    """Direct recorded inputs and uses. before/after are upstream/downstream offsets."""

    kind: Literal["release", "run", "artifact", "report"]
    id: Ref | Id
    project: Id | None = None
    before: Row = 0
    after: Row = 0
    limit: int = Field(default=12, ge=1, le=100)

    @model_validator(mode="after")
    def scope(self):
        if (self.kind == "release") != ("@" in self.id):
            raise ValueError("Use an exact version for releases only")
        if (self.kind in ("run", "report")) != (self.project is not None):
            raise ValueError("Specify project for runs and reports only")
        return self


class JobLineage(Request):
    """Check a completed job and show its project and artifact references."""

    job: str = Field(pattern=r"^[a-f0-9]{16}$")


class Run(Request):
    """Record an external execution without scheduling it. Pin exact linked inputs."""

    project: Id
    experiment: Title
    run: Id
    inputs: list[Ref] = Field(default_factory=list)
    artifacts: list[Id] = Field(default_factory=list)
    snapshots: list[Id] = Field(default_factory=list)
    settings: dict = Field(default_factory=dict)
    code: str = ""
    job: str | None = None
    summary: str = Field(max_length=8192)


class Report(Request):
    """Register a standalone HTML report against immutable run IDs."""

    project: Id
    report: Id
    title: Title
    runs: list[Id] = Field(min_length=1)
    path: str
    method: Title


class ReportRef(Request):
    project: Id
    report: Id


class Overview(Request):
    """List sources, releases, projects, runs and report metadata."""


class Search(Request):
    """Find saved text annotations in a published release."""

    release: Ref
    query: str = ""
    type: Literal["subtask", "caption"] | None = None
    offset: Row = 0


class Resolve(Release):
    """Verify all dependencies and return pinned episode locations for local use."""


class Refresh(SourceRef):
    """Publish the current source contents as a new version. Keep existing project pins."""

    previous: Row
    loader: str | None = None


class Inventory(Request):
    expired: bool = False
    deleted: bool = False


class Change(Release, Retention):
    operation: Literal["pin", "extend", "expire", "set", "use"]
    days: int | None = Field(default=None, ge=1, le=9999)


class Delete(Release):
    confirm: Ref
    token: str = Field(pattern=r"^[a-f0-9]{64}$")


class Export(Release):
    out: str = Field(min_length=1)
    format: Literal["zip", "recipe"] = "zip"


class Recreate(Release, Retention):
    previous: Row


class Defaults(Request):
    days: int = Field(ge=1, le=9999)
    agent_days: int = Field(ge=1, le=9999)


class Acknowledge(Request):
    ids: list[str] = Field(min_length=1, max_length=1000)


LIFE_READ = {
    "release-list": Inventory,
    "release-info": Release,
    "cleanup": Overview,
    "notifications": Overview,
    "release-defaults": Overview,
}
LIFE = {
    **LIFE_READ,
    "retention": Change,
    "delete-plan": Release,
    "delete-release": Delete,
    "materialize": Release,
    "export-copy": Release,
    "release-recipe": Release,
    "release-export": Export,
    "recreate": Recreate,
    "set-defaults": Defaults,
    "mark-read": Acknowledge,
}


class Recording(Selection):
    kind: Literal["episode"]


class Member(Request):
    kind: Literal["artifact"]
    artifact: Id
    file: str = Field(min_length=1, max_length=1024)
    mode: Literal["auto", "panel"] = "auto"


class Document(ReportRef):
    kind: Literal["report"]


class Binding(Request):
    alias: Id
    source: Annotated[Recording | Member | Document, Field(discriminator="kind")]
    time: Literal["timestamp", "elapsed"] | None = None
    offset_s: float = 0.0
    tolerance_s: float = Field(default=0.05, ge=0, le=60)
    world: bool = False


Leaf = Panel | Annotated[str, Field(pattern=r"^file[1-8]$")]


class Branch(Request):
    first: "Branch | Leaf"
    second: "Branch | Leaf"
    direction: Literal["x", "y"]
    ratio: float = Field(ge=0.05, le=0.95)


class ViewSpec(Request):
    version: Literal[1] = 1
    sources: list[Binding] = Field(min_length=1, max_length=8)
    tree: Branch | Leaf | None = None
    images: ImageBindings = Field(default_factory=dict)
    styles: Styles = Field(default_factory=list)
    charts: dict[ChartId, Chart] = Field(default_factory=dict)
    camera: str | None = None

    @model_validator(mode="after")
    def distinct(self):
        if len({s.alias for s in self.sources}) != len(self.sources):
            raise ValueError("Use unique source aliases")
        check_tree(self.tree)
        return self


class SaveView(Request):
    view: Id
    title: Title
    previous: Row
    spec: ViewSpec


class GetView(Request):
    view: Id
    revision: Row = 0


class ViewList(Request):
    offset: Row = 0
    limit: int = Field(default=50, ge=1, le=200)


VIEW_READ = {"view-list": ViewList, "view-get": GetView, "view-check": ViewSpec}
VIEWS = {**VIEW_READ, "view-save": SaveView, "view-preview": ViewSpec}


class OperatorRecipe(Request):
    """Register an immutable named composition without loading code."""

    name: Id
    title: Title
    base: Literal["depth", "embedding", "siglip", "flow", "track", "segment"]
    threshold: float | None = None
    box: list[Row] | None = Field(default=None, min_length=4, max_length=4)


class OperatorSearch(Request):
    query: str = Field(default="", max_length=100)
    limit: int = Field(default=12, ge=1, le=50)


class OperatorOptions(Request):
    operator: Id
    camera: str = Field(min_length=1, max_length=256)
    mode: Literal["interactive", "preview", "batch"] = "interactive"
    start: Row = 0
    end: Row | None = None
    stride: int | None = Field(default=None, ge=1)
    box: list[Row] | None = Field(default=None, min_length=4, max_length=4)


class Compute(OperatorOptions):
    release: Ref
    episode: Id
    device: Literal["auto", "cpu", "mps", "cuda"] = "auto"


class DerivedList(Selection):
    limit: int = Field(default=12, ge=1, le=50)


class DerivedFrame(Request):
    result: TaskId
    frame: Row


class DerivedExport(DerivedFrame):
    output: str = Field(min_length=1)


class OperationPlan(Request):
    operation: Literal["register", "derive", "materialize", "compute"]
    request: dict
    max_output_bytes: int | None = Field(default=None, ge=1, le=2**53 - 1)


class OperationSubmit(Request):
    plan: TaskId
    confirm: str = Field(pattern=r"^[0-9a-f]{64}$")


OPERATIONS = {"op-plan": OperationPlan, "op-submit": OperationSubmit}
OPERATOR_READ = {
    "operators": OperatorSearch,
    "derived-list": DerivedList,
    "derived-frame": DerivedFrame,
    "derived-info": CancelTask,
}
OPERATOR_ACTIONS = {
    **OPERATOR_READ,
    "operator-register": OperatorRecipe,
    "derived-export": DerivedExport,
}
ACTIONS = {
    **OPERATOR_ACTIONS,
    **OPERATIONS,
    **VIEWS,
    **LIFE,
    "list": Overview,
    "viewer-state": ViewerState,
    "usage-summary": UsageQuery,
    "usage-history": UsageQuery,
    "tasks": Tasks,
    "cancel-task": CancelTask,
    "remember-view": RememberView,
    "register": Dataset,
    "refresh": Refresh,
    "derive": Derive,
    "verify": Check,
    "manifest": Manifest,
    "resolve": Resolve,
    "sample": ReadRows,
    "primitive": ReadPrimitive,
    "loaders": Overview,
    "loader-schema": Overview,
    "inspect": Selection,
    "search": Search,
    "draft": Draft,
    "layout": Layout,
    "restore": ViewRef,
    "select": Preference,
    "settings": Overview,
    "project": Project,
    "project-list": Overview,
    "project-context": ProjectContext,
    "project-update": ProjectUpdate,
    "link": Link,
    "run": Run,
    "lineage": Lineage,
    "job-lineage": JobLineage,
    "report": Report,
    "read-report": ReportRef,
}
# File selection and arbitrary HTML ingestion stay on the CLI.
READ = frozenset(
    {
        *LIFE_READ,
        *OPERATOR_READ,
        *VIEW_READ,
        "list",
        "project-list",
        "project-context",
        "viewer-state",
        "usage-summary",
        "usage-history",
        "tasks",
        "loaders",
        "loader-schema",
        "primitive",
        "verify",
        "manifest",
        "sample",
        "inspect",
        "search",
        "lineage",
        "job-lineage",
    }
)
WEB = (
    READ
    | OPERATIONS.keys()
    | (LIFE.keys() - {"release-export"})
    | {
        "register",
        "view-save",
        "view-preview",
        "remember-view",
        "cancel-task",
        "refresh",
        "derive",
        "draft",
        "layout",
        "restore",
        "select",
        "settings",
        "project",
        "project-update",
        "link",
        "run",
    }
)
