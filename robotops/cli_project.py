"""Folder-based project shortcuts. Only the owner CLI accepts filesystem paths."""

from pathlib import Path

ACTIONS = (
    "create",
    "list",
    "resolve",
    "context",
    "attach",
    "detach",
    "relink",
    "rename",
    "archive",
    "restore",
)


def options(p):
    p.add_argument("action", choices=ACTIONS)
    p.add_argument(
        "--path",
        help="Working folder. Resolve and context default to the current directory",
    )
    p.add_argument("--name", help="Project name for create or rename")
    p.add_argument(
        "--project",
        help="Existing project name. Defaults to the current working folder",
    )
    p.add_argument("--previous", help="Previous folder for relink")
    p.add_argument(
        "--archived", action="store_true", help="List archived projects only"
    )


def execute(args):
    from . import projects, workspace
    from .workspace_schema import ProjectUpdate

    action = args.action
    for flag, allowed in (
        ("name", {"create", "rename"}),
        ("project", set(ACTIONS) - {"create", "list", "resolve"}),
        ("path", {"create", "resolve", "context", "attach", "detach", "relink"}),
        ("previous", {"relink"}),
        ("archived", {"list"}),
    ):
        value = getattr(args, flag)
        if isinstance(value, str) and not value.strip():
            raise ValueError(f"Empty --{flag}")
        if value not in (False, None) and action not in allowed:
            raise ValueError(f"Unexpected --{flag} for {action}")
    if action == "context" and args.path and args.project:
        raise ValueError("Select a project by name or path")
    if action in {"attach", "detach", "relink"} and not args.path:
        raise ValueError("Provide --path")
    if action == "relink" and not args.previous:
        raise ValueError("Provide --previous")
    if action == "rename" and not args.name:
        raise ValueError("Provide --name")
    if action == "create" and not (args.name or args.path):
        raise ValueError("Choose --path or --name")
    folder = (
        projects.inspect_folder(args.path)
        if args.path and action in {"create", "attach", "relink"}
        else None
    )

    def apply(store):
        if action == "create":
            return projects.create(store, args.name, folder)
        if action == "list":
            return [
                projects.summary(p)
                for p in store.all("project")
                if p.get("archived", False) == args.archived
            ]
        if args.project:
            p = projects.select(store, args.project)
        else:
            found = projects.resolve(
                store,
                args.path if action in {"resolve", "context"} and args.path else ".",
            )
            if action == "resolve" or (
                action == "context" and found["status"] != "matched"
            ):
                return found
            if found["status"] not in (
                {"archived"} if action == "restore" else {"matched"}
            ):
                raise ValueError(
                    "Cannot select a unique project here. Use project resolve or --project with its name."
                )
            p = store.get("project", found["project"])
        key = p["project"]
        if action == "context":
            return projects.context(store, p) | {
                "folders": [f["path"] for f in projects.folders(store, key)]
            }
        if action == "attach":
            return projects.attach(store, key, folder)
        if action in {"detach", "relink"}:
            old = str(Path(args.previous or args.path).expanduser().resolve())
            for item in projects.folders(store, key):
                if old == item["path"]:
                    if action == "detach":
                        return projects.detach(store, key, item["folder"])
                    return projects.attach(store, key, folder, item["folder"])
            raise ValueError("Folder not connected to this project")
        return projects.summary(
            projects.update(
                store, ProjectUpdate(action=action, project=key, title=args.name)
            )
        )

    return workspace.transact(apply, write=action not in {"list", "resolve", "context"})
