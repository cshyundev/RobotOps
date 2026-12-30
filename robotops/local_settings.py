"""Typed controller settings. No command dispatch, user-supplied paths or SSH."""

import asyncio
import sys
from threading import Lock
from typing import Literal

from pydantic import Field

from . import hub
from .workspace_schema import Request

_model_write = Lock()


class Activation(Request):
    task: str
    revision: str = Field(pattern=r"^[a-f0-9]{40}$")
    mode: Literal["cache", "download"]
    confirm: bool


def _activate(body):
    choice = Activation.model_validate(body)
    if not choice.confirm or choice.task not in hub.MODELS:
        raise ValueError("Confirm the selected model and revision")
    if not _model_write.acquire(blocking=False):
        raise ValueError("Another model installation is in progress")
    try:
        # The same reviewed-revision gate and hash checks as robotctl download.
        hub.install(
            choice.task,
            choice.revision,
            offline=choice.mode == "cache",
            activate=True,
        )
        return dict(task=choice.task, revision=choice.revision)
    except ValueError:
        raise
    except Exception:
        # Never forward transport errors with signed download URLs to the page.
        if choice.mode == "cache":
            raise ValueError("Cannot use this revision from the local cache") from None
        raise ValueError(
            "Model installation failed. Check connectivity and disk space."
        ) from None
    finally:
        _model_write.release()


def _verify():
    from .weights import inspect_snapshot

    result = {}
    for task in hub.MODELS:
        try:
            folder = hub.resolve_snapshot(task)
            result[task] = inspect_snapshot(task, folder, hash_weights=True)
        except (OSError, ValueError, ImportError) as error:
            result[task] = dict(valid=False, reason=str(error)[:240])
    return result


def _docs():
    from .cli_help import schema
    from .cli_parser import command_parser

    _, commands = command_parser()
    reference = schema(commands)
    return dict(
        version=reference["version"],
        commands=[
            {key: row[key] for key in ("name", "group", "description", "help")}
            for row in reference["commands"]
        ],
    )


def _mcp():
    from .tools import m

    return [
        dict(name=t.name, description=t.description, schema=t.inputSchema)
        for t in asyncio.run(m.list_tools())
    ]


def _connection():
    from . import artifact_store, data, util
    from .review import reports_dir

    # Only the roots required to reproduce this workspace. No provider settings.
    env = dict(
        ROBOTOPS_HOME=str(util.STATE),
        ROBOTOPS_WORKSPACE=str(data.W),
        ROBOTOPS_BENCH=str(data.BENCH),
        ROBOTOPS_ARTIFACTS=str(artifact_store.root()),
        ROBOTOPS_REPORTS=str(reports_dir()),
    )
    server = dict(
        command=sys.executable, args=["-I", "-B", "-m", "robotops.cli", "mcp"], env=env
    )
    return dict(mcpServers=dict(robotops=server))


def execute(action, body):
    if action == "activate":
        return _activate(body)
    if body:
        raise ValueError("Unexpected settings parameters")
    if action == "folder":
        from . import folder_picker

        return folder_picker.register()
    read = {
        "models": hub.inventory,
        "hardware": hub.hardware,
        "verify": _verify,
        "docs": _docs,
        "mcp": _mcp,
        "connection": _connection,
    }
    if action not in read:
        raise ValueError("Unsupported settings action")
    return read[action]()
