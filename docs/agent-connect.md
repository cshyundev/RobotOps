# Connect an agent

1. Use the data host or a configured [SSH client](machines.md). Run the absolute `robotctl` executable. Match `workspace settings` → `home` to the viewer. Share `ROBOTOPS_HOME`, discovery roots and artifact location across clients on the same host.
2. CLI clients pass argument arrays and serialized JSON on stdin with `--file -`. Never interpolate data into shell commands. For a single command use `--help`. Reserve `commands` for full tool discovery.
3. MCP clients use a local stdio process, `command` = absolute launcher, `args` = `["mcp"]`. Check `robotctl mcp --probe`. Generate a descriptor with `python3 examples/agent_context.py --mcp` or **Settings → Docs → MCP connection settings**. Regenerate after moving the app. Keep local paths private.
4. Expose only required tools. Start with `workspace_query` for review. Enable [`viewer_control`](live-viewer.md) for requests to inspect or change a live tab. This tool can return camera images. Enable [`data_operation`](agent-plans.md) only for authorized inference, registration, release or archive work. Grant `workspace_edit`, `artifact_stage`, `enqueue_inference` or `machine_submit` only for requested writes. No arbitrary shell access via MCP. Never send private content or credentials to an external service without authorization.

## Project instructions

```sh
./robotctl agent doctor --root /path/to/project --client all
./robotctl agent init --root /path/to/project --client all --dry-run
```

Choose `codex` (AGENTS.md), `claude` (CLAUDE.md), `copilot` (.github/copilot-instructions.md) or `cursor` (.cursor/rules/robotops.mdc). For approved installation or refresh, omit `--dry-run`. Only the managed block changes in existing files. Client settings and permissions stay unchanged. Use `python3 examples/agent_context.py --project PROJECT_ID` for a private handoff without edits.

Continue with [one recording](agent-workflows.md#read-one-recording).
