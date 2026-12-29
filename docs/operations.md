# Catalog checks and jobs

Use `./robotctl` before CLI fragments. Catalog IDs and workspace episode keys are distinct. Use [workspace reads](agent-workflows.md) to analyze an exact release. [Isolated CPU example](quickstart.md)

| Task | CLI | MCP | Check |
| --- | --- | --- | --- |
| Find a catalog ID | `catalog --family Local` | `list_episodes` with `query` | Follow `next_offset` only as needed. |
| Quick validation | `check ID` | `check_episode` with `episode_id` | Metadata and samples. MCP includes up to 20 example rows per check. |
| Decode video | `check ID --deep` | CLI | Report skipped checks separately. |
| Save audit | `audit OUT --ids ID --json` | CLI | Restrict scope. Read JSON from stdout. |
| Audit status | `watch OUT --once` | CLI | Running or incomplete exits 3. Complete exits 2 on FAIL, otherwise 0. |
| Saved findings | `issues --id ID --sources` | `list_issues` with `episode_id` and `sources:true` | Require complete and stable revision. Page a finding with `key` and `frame_offset`. |
| Similar frames | `similar ID --frame 57 --limit 3` | `find_similar` with `episode_id`, `frame`, `limit` | Identify closest indexed reference frame. No new inference. |
| Check evidence | `verify --audit OUT --sources` | CLI | Compare sources and rules. `diff OLD NEW --summary` checks coverage and changes. |
| Job progress | `status JOB_ID`, `logs JOB_ID --lines 20` | `jobs_status` with `job_id` | Use `state` and `offset` only without an ID. |
| Job result | `verify JOB_ID --inputs --sources` | `workspace_query` → `job-lineage` for recorded evidence | Recheck model files separately with `--models`. [Receipts](lineage.md) |

## Authorized execution

1. Inspect `gpu`, `models`, local weights and exact input camera. Review `plan FILE` for IDs, tasks, rows and storage. [Recipe](../examples/night.yaml) uses example IDs.
2. `submit FILE --queue-only` returns a job ID. Existing general workers may claim it. `worker --id JOB_ID` targets one job. Avoid unrestricted workers. For MCP use `enqueue_inference` only for approved catalog inference. [Remote jobs](machines.md#submit-and-observe) have different defaults.
3. `wait JOB_ID --timeout 0` checks once. Read state and logs before retrying. `resume` validates saved inputs and completed steps. `retry` creates new work.
4. Verify outputs before `export-job JOB_ID NEW_DIR`. Verify the copy with `verify --folder NEW_DIR`. Protect exports as research data.

[Detailed rules and recovery by task](guide.ko.md)
