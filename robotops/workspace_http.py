"""Loopback transport for typed workspace operations and pinned episode reads."""

from collections import OrderedDict
from urllib.parse import urlparse

from . import artifacts, workspace
from .viewer_http import SHARED_PAGES
from .workspace_inputs import stamps
from .workspace_schema import ReportRef, Selection


def handle_post(handler, dynamic):
    live = handler.path in ("/live/poll", "/live/ack", "/live/leave")
    preferences = handler.path == "/preferences"
    assistant = handler.path in (
        "/assistant/list",
        "/assistant/select",
        "/assistant/reset",
        "/assistant/propose",
        "/assistant/chat",
    )
    origin = "http://" + handler.headers.get("Host", "")
    local = {
        f"http://{h}:{handler.server.server_port}" for h in ("localhost", "127.0.0.1")
    }
    if (
        (not dynamic and not live and not preferences and not assistant)
        or origin not in local
        or handler.headers.get_all("Origin") != [origin]
        or handler.headers.get_all("X-RobotOps-Workspace") != ["1"]
        or len(handler.headers.get_all("X-RobotOps-Machine", [])) > 1
        or (
            not preferences
            and not assistant
            and not live
            and not handler.path.startswith("/workspace/")
        )
        or handler.headers.get_content_type() != "application/json"
    ):
        return handler.send({}, code=403)
    try:
        body = handler.read_object()
        if body is None:
            return
        if live:
            if "X-RobotOps-Machine" in handler.headers or not handler.server.live:
                return handler.send({}, code=403)
            return handler.send(
                handler.server.live.browser(handler.path.split("/")[-1], body)
            )
        if assistant:
            if "X-RobotOps-Machine" in handler.headers:
                return handler.send({}, code=403)
            if handler.path == "/assistant/chat":
                if not dynamic:
                    return handler.send({}, code=403)
                return _chat(handler, body)
            from .assistant import execute as assistant_command

            return handler.send(assistant_command(handler.path.split("/")[-1], body))
        if preferences:
            from .preferences import update

            if "X-RobotOps-Machine" in handler.headers:
                return handler.send({}, code=403)
            return handler.send(update(body))
        action = urlparse(handler.path).path.removeprefix("/workspace/")
        machine = handler.headers.get("X-RobotOps-Machine")
        if machine is not None and (
            not machine.strip() or action.startswith("machine/")
        ):
            return handler.send({}, code=403)
        if action.startswith("local/"):
            if machine is not None:
                return handler.send({}, code=403)
            if action.startswith("local/project-"):
                return handler.send(
                    handler.server.project_selections.execute(
                        action.removeprefix("local/project-"), body
                    )
                )
            if action == "local/folder-submit":
                return handler.send(handler.server.folder_reviews.submit(body))
            from .local_settings import execute

            return handler.send(execute(action[6:], body))
        if action.startswith("machine/"):
            from .machines import execute

            result = execute(action[8:], body, web=True)
        elif machine:
            from .machines import request

            prefix = action if action.startswith("artifact/") else "workspace/" + action
            result = request(machine, prefix, body)
        elif action.startswith("artifact/"):
            result = artifacts.execute(action[9:], body, web=True)
        else:
            result = workspace.execute(action, body, web=True)
        return handler.send(result)
    except (BrokenPipeError, ConnectionResetError):
        return
    except Exception as ex:
        return handler.send(dict(error=str(ex)), code=422)


def _chat(handler, body):
    from .agent_planner import propose
    from .chat_tools import Tools
    from .workspace_inputs import encode

    handler.send_response(200)
    handler.send_header("Content-Type", "application/x-ndjson")
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.send_header("Connection", "close")
    handler.close_connection = True
    handler.end_headers()

    def emit(event):
        handler.wfile.write((encode(event) + "\n").encode())

    try:
        emit(dict(step="connecting"))
        result = propose(body, tools=Tools(emit, handler.server.folder_reviews))
        emit(dict(result=result))
    except (BrokenPipeError, ConnectionResetError):
        return
    except Exception as exc:
        emit(
            dict(
                error=str(exc)
                if type(exc) is ValueError
                else "Chat failed. Check the local service and try again."
            )
        )


def report(handler, params):
    q = ReportRef(project=params["project"][0], report=params["report"][0])
    html = workspace.execute("read-report", q.model_dump())["html"].encode()
    send_report(handler, html)


def forward(handler, page, params):
    from urllib.parse import urlencode

    from .machines import request

    if page not in SHARED_PAGES:
        return handler.send({}, code=403)
    if handler.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin":
        return handler.send({}, code=403)
    key = params.pop("machine")[0]
    status, data = request(key, path="/" + page + "?" + urlencode(params, doseq=True))
    if status != 200:
        return handler.send(data, code=status)
    if page == "workspace-report":
        return send_report(handler, data)
    if page == "frames":
        return handler.send(data, "application/octet-stream")
    if page == "frame":
        return handler.send(
            data, "image/png" if data.startswith(b"\x89PNG\r\n\x1a\n") else "image/jpeg"
        )
    return handler.send(data, "application/json")


def send_report(handler, html):
    handler.send_response(200)
    handler.send_header("Content-Type", "text/html; charset=utf-8")
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.send_header("Referrer-Policy", "no-referrer")
    handler.send_header(
        "Content-Security-Policy",
        "sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; media-src data: blob:; base-uri 'none'; form-action 'none'; frame-ancestors 'self'",
    )
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Content-Length", str(len(html)))
    handler.end_headers()
    handler.wfile.write(html)


class Pinned:
    """Hold a bounded number of verified episodes, never inject them into the library."""

    def __init__(self):
        self.entries = OrderedDict()

    def episode(self, ident, expected, refresh):
        from .viewer import StaleResult

        _, ref, eid = ident.split(":", 2)
        if ident.startswith("ws:"):
            Selection(release=ref, episode=eid)
        if refresh or ident not in self.entries:

            def load(store):
                if ident.startswith("vs:"):
                    from .view_store import open_view

                    return open_view(store, ident)
                e, scopes = store.open(ref, eid, interactive=True)
                workspace.lifecycle.touch(store, ref)
                return e, store.get("release", ref)["digest"], scopes

            self.entries[ident] = workspace.transact(load, True)
            self.entries.move_to_end(ident)
            if len(self.entries) > 2:
                self.entries.popitem(last=False)
        e, revision, scopes = self.entries[ident]
        if expected and expected != revision:
            raise StaleResult("Release revision changed")
        if not refresh:
            if workspace.transact(
                lambda s: any(
                    s.get("deleted", r, {}) for r in getattr(e, "view_releases", [ref])
                )
            ):
                self.entries.pop(ident, None)
                raise StaleResult("Release deleted")
            for roots, snapshot in scopes:
                if stamps(roots) != snapshot:
                    self.entries.pop(ident, None)
                    raise StaleResult("원본이 변경됐습니다. 릴리스를 다시 검증하세요.")
        return e, revision
