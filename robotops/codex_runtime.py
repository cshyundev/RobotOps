"""One isolated Codex App Server turn. The host supplies the only tools."""

import json
import os
import selectors
import signal
import subprocess
import tempfile
import time
from contextlib import suppress

from .cli_help import release
from .workspace_inputs import encode


def turn(exe, env, selection, prompt, images, tools, timeout):
    args = [exe, "app-server", "--stdio"]
    for feature in ("plugins", "apps", "hooks", "shell_tool"):
        args.extend(["--disable", feature])
    with (
        tempfile.TemporaryDirectory(prefix="robotops-chat-") as cwd,
        subprocess.Popen(
            args,
            cwd=cwd,
            env=env,
            start_new_session=True,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ) as child,
    ):
        try:
            return _exchange(child, selection, prompt, images, tools, timeout)
        finally:
            # Close the ephemeral host on cancellation, timeout or protocol failure.
            with suppress(ProcessLookupError):
                os.killpg(child.pid, signal.SIGKILL)


def _messages(pipe, timeout, emit):
    deadline = time.monotonic() + timeout
    pending = b""
    with selectors.DefaultSelector() as selector:
        selector.register(pipe, selectors.EVENT_READ)
        while time.monotonic() < deadline:
            if not selector.select(1):
                emit({"heartbeat": True})
                continue
            chunk = os.read(pipe.fileno(), 65536)
            if not chunk:
                raise ValueError(
                    "Codex stopped. Check the installed Codex version and sign-in."
                )
            pending += chunk
            if len(pending) > 2 * 1024**2:
                raise ValueError("Oversized Codex event")
            while b"\n" in pending:
                line, pending = pending.split(b"\n", 1)
                yield json.loads(line)
    raise ValueError("Codex timed out. Retry with a smaller request.")


def _exchange(child, selection, prompt, images, tools, timeout):
    def send(**message):
        child.stdin.write(encode(message).encode() + b"\n")
        child.stdin.flush()

    send(
        id=1,
        method="initialize",
        params=dict(
            clientInfo=dict(name="robotops", version=release()),
            capabilities=dict(experimentalApi=True),
        ),
    )
    thread = turn_id = answer = None
    incompatible = (
        "Codex did not confirm isolated tools. Update the Codex CLI and try again."
    )
    for message in _messages(child.stdout, timeout, tools.emit):
        method = message.get("method")
        key = message.get("id")
        args = message.get("params", {})
        result = message.get("result", {})
        if message.get("error") or method == "error":
            if not thread:
                raise ValueError(incompatible)
            raise ValueError(
                "Codex failed. Check sign-in, model access and usage limits."
            )
        if method is None and key == 1:
            send(method="initialized", params={})
            send(
                id=2,
                method="thread/start",
                params=dict(
                    model=selection.model,
                    ephemeral=True,
                    environments=[],
                    isolatedDynamicTools=True,
                    dynamicTools=tools.specs,
                    baseInstructions="You are the RobotOps research assistant. Follow the host tool policy. Respond in the user's language.",
                    developerInstructions=tools.instructions,
                ),
            )
        elif method is None and key == 2:
            if result.get("isolatedDynamicTools") is not True:
                raise ValueError(incompatible)
            thread = result["thread"]["id"]
            content = [dict(type="text", text=prompt)]
            content.extend(
                dict(type="image", url="data:image/jpeg;base64," + image)
                for image in images
            )
            send(
                id=3,
                method="turn/start",
                params=dict(threadId=thread, input=content, effort=selection.effort),
            )
        elif method is None and key == 3:
            turn_id = result["turn"]["id"]
        elif method and key is not None:
            if (
                method != "item/tool/call"
                or not thread
                or not turn_id
                or args.get("threadId") != thread
                or args.get("turnId") != turn_id
                or args.get("namespace")
            ):
                raise ValueError("Unexpected Codex request. No authority granted.")
            text = tools.call(args["tool"], args["arguments"])
            send(
                id=key,
                result=dict(
                    success=True, contentItems=[dict(type="inputText", text=text)]
                ),
            )
        elif method == "item/completed" and args.get("turnId") == turn_id:
            item = args["item"]
            if item["type"] == "agentMessage" and item.get("phase") != "commentary":
                answer = item["text"]
        elif method == "turn/completed" and turn_id and args["turn"]["id"] == turn_id:
            if args["turn"]["status"] != "completed" or not answer:
                raise ValueError("Codex did not finish the request.")
            return answer.encode()
    raise ValueError("Incomplete Codex response")
