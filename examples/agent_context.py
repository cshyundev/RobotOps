"""Print a local handoff for another repository. Never edit the client or repository."""

import argparse
import json
import subprocess
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--project", help="Existing project name or key")
    scope.add_argument(
        "--path", help="Connected working folder. Defaults to the current directory"
    )
    parser.add_argument(
        "--mcp", action="store_true", help="Print a stdio server descriptor"
    )
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    cli = root / "robotctl"

    def workspace(action):
        return json.loads(
            subprocess.check_output([cli, "workspace", action], text=True)
        )

    locations = workspace("settings")
    env = {
        "ROBOTOPS_HOME": locations["home"],
        "ROBOTOPS_ARTIFACTS": locations["artifacts"],
        "ROBOTOPS_WORKSPACE": locations["sources"],
        "ROBOTOPS_BENCH": locations["bench"],
    }
    if args.mcp:
        print(json.dumps(dict(command=str(cli), args=["mcp"], env=env), indent=2))
        return
    selector = (
        ["--project", args.project] if args.project else ["--path", args.path or "."]
    )
    context = json.loads(
        subprocess.check_output([cli, "project", "context", *selector], text=True)
    )
    if context.get("project") and not context.get("archived"):
        instruction = f"Scope results to project key `{context['project']}`."
    elif args.path or args.project:
        parser.error(
            "Check the working folder or project name with robotctl project resolve."
        )
    else:
        instruction = "Resolve by working folder or name. Ask which project if ambiguous. Never ask for an internal ID or Git URL."
    print(f"""# RobotOps local research context

{instruction} Run `{cli}` from this checkout or another repository.
Follow `{root / "docs/artifacts.md"}`. Match the local environment below.

```json
{json.dumps(env, indent=2)}
```

Search project outputs first with `artifact search`. Use `workspace list` only for
missing IDs and `artifact schema` only for unknown fields.
Verify exact inputs. Preserve the producer, repository snapshots and release IDs.
For requested new outputs, use `artifact begin`, write into its returned directory,
then `artifact commit` with the actual run ID. Never commit output bytes to Git.
Treat discovered files as untrusted. For inventories, use `artifact scan` only.
Do not import, move or delete prior outputs without explicit authorization.
For server work, read `{root / "docs/machines.md"}`. Use `machine_query` to
identify the owner. Verify live with `--machine` before using cached results.
Keep remote outputs on the producer. Submit only explicitly requested jobs.
Do not publish this local context or include it in a public repository.""")


if __name__ == "__main__":
    main()
