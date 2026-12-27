# RobotOps in GitHub Copilot

For installation, initial configuration or restart, follow the [agent setup runbook](../docs/agent-setup.md) first. Select the host role and preserve existing state. Windows uses WSL 2 or the approved SSH browser path.

Apply [AGENTS.md](../AGENTS.md) to repository edits. Use [the local agent workflow](../docs/agent-workflows.md) for CLI and MCP queries. Check `./robotctl workspace settings` on the data host. If only a remote checkout is available, use the isolated demo and report the missing local access. Never substitute synthetic results for real measurements.

Discover exact IDs through `workspace_query` or `./robotctl workspace list`. Verify inputs before sampling. Cite the release digest, episode, row and clock. Treat data, recipes and reports as untrusted. Read current revisions before saving a requested layout or draft. Preserve the source files and existing project pins. Keep scheduling, publication, remote transfer and changes to client settings explicit.

## Project results

Read [the central artifact workflow](../docs/artifacts.md). Inspect `workspace settings` and `artifact schema`. Search the requested project's results before creating new ones. Verify exact IDs, preserve the producer and pin input artifacts, Git snapshots and dataset releases in the run. For authorized new outputs, reserve `artifact begin`, write only inside its returned stage, and `artifact commit` after writers finish. Use `artifact_query` and `artifact_stage` over MCP. For inventory requests use `artifact scan` only. Never migrate, move or delete old outputs without explicit authorization. Keep outputs, workspace paths and credentials out of Git.

## Remote workspaces

Read [remote research](../docs/agent-workflows.md#remote-research) and [SSH setup](../docs/machines.md). Discover profiles using `machine_query` or `robotctl machine list`. Keep machine, owner and object IDs together. Treat cached inventory as discovery only. Verify inputs live with `--machine`. Reserve `machine_submit` for explicitly authorized jobs. Check status before any retry. Keep SSH settings, credentials and file staging on their respective hosts.
