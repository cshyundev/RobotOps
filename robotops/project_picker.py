"""Private desktop selections, scoped to one loopback viewer."""

import secrets
import time
from threading import Lock

from . import folder_picker, projects, workspace
from .workspace_schema import Id, Overview, Request, Title


class Target(Request):
    project: Id


class Link(Target):
    previous: Id | None = None


class Remove(Target):
    folder: Id


class Create(Request):
    selection: Id
    title: Title


class Selections:
    def __init__(self):
        self.pending = {}
        self.lock = Lock()

    def execute(self, action, body):
        if action == "folders":
            q = Target.model_validate(body)
            return workspace.transact(
                lambda s: [
                    {field: f[field] for field in ("folder", "path", "git")}
                    for f in projects.folders(s, q.project)
                ]
            )
        if action == "detach":
            q = Remove.model_validate(body)
            return workspace.transact(
                lambda s: projects.detach(s, q.project, q.folder), True
            )
        if action == "create":
            q = Create.model_validate(body)
            with self.lock:
                item = self.pending.pop(q.selection, None)
            if not item or item[0] <= time.monotonic():
                raise ValueError("Selection expired. Choose the folder again.")
            return workspace.transact(
                lambda s: projects.create(s, q.title, item[1]), True
            )
        if action == "pick":
            Overview.model_validate(body)
        elif action == "attach":
            q = Link.model_validate(body)
        else:
            raise ValueError("Unknown folder action")
        chosen = folder_picker.choose(project=True)
        if chosen is None:
            return None
        folder = projects.inspect_folder(chosen)
        if action == "attach":
            return workspace.transact(
                lambda s: projects.attach(s, q.project, folder, q.previous), True
            )
        token = secrets.token_hex(24)
        with self.lock:
            now = time.monotonic()
            self.pending = {k: v for k, v in self.pending.items() if v[0] > now}
            if len(self.pending) >= 64:
                raise ValueError("Too many pending folder choices")
            self.pending[token] = (now + 900, folder)
        return dict(
            selection=token, title=projects.suggestion(folder), path=folder["path"]
        )
