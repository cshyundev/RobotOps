"""Local presentation settings, independent of recordings, SSH and layout revisions."""

import fcntl
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from .util import STATE, read, write

FILE = STATE / "preferences.json"
Color = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]
UP = ("auto", "z", "y", "down")
TRACES = [
    "#6be2bd",
    "#ffb060",
    "#84aaff",
    "#ff7799",
    "#c6a4ff",
    "#f4e477",
    "#5bd9ff",
    "#e99bcb",
]


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    language: Literal["en", "ko"] = "en"
    up: Literal["auto", "z", "y", "down"] = "auto"
    grid: bool = True
    axes: bool = False
    line: Color | Literal["auto"] = "auto"
    point: Color | Literal["auto"] = "auto"
    cloud: Color = "#88bfff"
    size: int = Field(default=3, ge=1, le=12)
    markers: int = Field(default=100, ge=25, le=300)
    traces: list[Color] = Field(default=TRACES, min_length=8, max_length=8)


def load():
    try:
        return Preferences.model_validate(read(FILE)).model_dump()
    except (OSError, ValueError):
        return Preferences().model_dump()


def update(patch):
    if not patch:
        return load()
    FILE.parent.mkdir(parents=True, exist_ok=True)
    with FILE.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = Preferences.model_validate({**load(), **patch}).model_dump()
        write(FILE, data)
        return data


def options(parser):
    parser.add_argument("--language", choices=["en", "ko"])
    parser.add_argument("--up", choices=UP, help="World up axis. down means negative Y")
    for key in ("grid", "axes"):
        parser.add_argument("--" + key, choices=["on", "off"])
    for key in ("line", "point", "cloud"):
        parser.add_argument(
            "--" + key, help="Hex RGB color" + (" or auto" if key != "cloud" else "")
        )
    parser.add_argument("--size", type=int, help="Cloud point size in pixels (1–12)")
    parser.add_argument("--markers", type=int, help="Marker scale in percent (25–300)")
    parser.add_argument(
        "--traces", nargs="+", help="Eight hex RGB colors in chart order"
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Restore defaults before applying overrides",
    )


def configure(args):
    patch = Preferences().model_dump() if args.reset else {}
    for key in Preferences.model_fields:
        value = getattr(args, key)
        if value is not None:
            patch[key] = value == "on" if key in {"grid", "axes"} else value
    return update(patch)
