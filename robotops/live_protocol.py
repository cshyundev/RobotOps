"""Typed local display operations. No workspace writes, paths or scripts."""

from typing import Annotated, Literal, get_args

from pydantic import Field, model_validator

from .workspace_schema import (
    Branch,
    Chart,
    ChartId,
    ImageBindings,
    Leaf,
    PlotRange,
    Request,
    Row,
    Styles,
    TaskId,
    ViewSpec,
    check_tree,
)

Action = Literal[
    "list",
    "inspect",
    "seek",
    "play",
    "pause",
    "playback",
    "patch",
    "apply",
    "derived",
    "undo",
    "capture",
]


class Seek(Request):
    frame: Row | None = None
    time: float | None = None

    @model_validator(mode="after")
    def target(self):
        if (self.frame is None) == (self.time is None):
            raise ValueError("Specify either frame or time in seconds")
        return self


class Playback(Request):
    speed: float | None = None
    loop: bool | None = None
    start: Row | None = None
    end: Row | None = None
    clear_range: bool = False

    @model_validator(mode="after")
    def bounds(self):
        if self.speed is not None and self.speed not in (0.25, 0.5, 1, 2):
            raise ValueError("Use speed 0.25, 0.5, 1 or 2")
        if (self.start is None) != (self.end is None) or (
            self.start is not None and (self.clear_range or self.start >= self.end)
        ):
            raise ValueError("Use increasing start and end rows or clear_range")
        return self


class Layer(Request):
    visible: bool | None = None
    color: (
        Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")] | Literal["auto"] | None
    ) = None


class Patch(Request):
    images: ImageBindings | None = None
    styles: Styles | None = None
    tree: Branch | Leaf | None = None
    camera: str | None = None
    charts: dict[ChartId, Chart] | None = None
    ranges: dict[ChartId, PlotRange] | None = None
    layers: dict[str, Layer] | None = None
    yaw: float | None = None
    pitch: float | None = Field(default=None, ge=-1.48, le=1.48)
    zoom: float | None = Field(default=None, ge=0.1, le=5)
    mode: Literal["off", "wire", "image"] | None = None
    depth: int | None = Field(default=None, ge=5, le=100, multiple_of=5)
    space: str | None = None
    overlay: bool | None = None
    skeleton: bool | None = None
    trail: Literal["0", "30", "90", "all"] | None = None

    @model_validator(mode="after")
    def verify_tree(self):
        check_tree(self.tree)
        return self


class Capture(Request):
    panel: Leaf | Literal["board"] = "board"
    width: int = Field(default=1440, ge=160, le=2048)


class Derived(Request):
    result: TaskId
    display: Literal["side", "overlay"] = "side"


class Command(Request):
    action: Action
    viewer: str | None = Field(default=None, pattern=r"^[a-f0-9]{16}\.[a-f0-9]{32}$")
    expected_revision: Row | None = None
    request: dict = Field(default_factory=dict)

    def payload(self):
        model = {
            "seek": Seek,
            "play": Playback,
            "playback": Playback,
            "apply": ViewSpec,
            "derived": Derived,
            "patch": Patch,
            "capture": Capture,
        }.get(self.action, Request)
        data = model.model_validate(self.request).model_dump(exclude_none=True)
        if self.action == "patch" and not data:
            raise ValueError("Provide display settings to patch")
        if self.action == "list" and (
            self.viewer or self.expected_revision is not None
        ):
            raise ValueError("List takes no target")
        if self.action not in ("list", "inspect") and (
            not self.viewer or self.expected_revision is None
        ):
            raise ValueError("Use viewer and expected_revision from inspect")
        return dict(
            action=self.action, request=data, expected_revision=self.expected_revision
        )


def options(parser):
    parser.add_argument("action", choices=get_args(Action))
    parser.add_argument("--viewer", help="Exact live viewer ID from list")
    parser.add_argument(
        "--expected-revision",
        type=int,
        help="Revision from inspect, required for changes and capture",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--json", help="Action parameters as a JSON object")
    group.add_argument("--file", help="Action parameters or ViewSpec JSON, - for stdin")
    parser.add_argument("--frame", type=int, help="Zero-based row")
    parser.add_argument(
        "--time", type=float, help="Nearest displayed timestamp in seconds"
    )
    parser.add_argument("--start", type=int, help="First playback row, inclusive")
    parser.add_argument("--end", type=int, help="Last playback row, inclusive")
    parser.add_argument(
        "--clear-range",
        action="store_true",
        default=None,
        help="Restore full playback range",
    )
    parser.add_argument("--loop", choices=["on", "off"])
    parser.add_argument("--speed", type=float)
    parser.add_argument("--panel", help="Capture board, scene, image or a chart ID")
    parser.add_argument("--width", type=int, help="Maximum capture width in pixels")
    parser.add_argument("--out", help="New JPEG file for capture")
