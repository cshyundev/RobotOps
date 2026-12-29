# AI usage in RobotOps

Open **Workspace → AI usage**. **Tool calls** shows which operations return the most text, including repeated responses and failures. **Model usage** shows imported final token counters, grouped by provider and model. Select a period and grouping, then expand an event for details. The CLI, app and MCP server need the same `ROBOTOPS_HOME` to share a ledger.

## Find expensive operations

```sh
./robotctl usage summary --days 7 --kind tool --group-by operation --limit 5
./robotctl usage history --operation workspace.inspect --limit 5
./robotctl usage summary --days 7 --kind model --group-by provider_model
./robotctl usage summary --kind model --provider openai --group-by client
```

Use `workspace_query` over MCP with `action="usage-summary"` and `request={"kind":"tool","days":7,"limit":5}`. Ask for `usage-history` only when needed. History is newest insertion first. Pass the returned `before` as `--before-id` on the CLI or `before` in an MCP request. Date filters use event time, including older imports. The day grouping uses UTC. Totals include groups beyond the limit.

For a remote target, `usage summary --machine lab` filters local observations tagged with that machine. `workspace usage-summary --machine lab --json '{"kind":"tool"}'` reads the ledger owned by the SSH peer. Both installations need usage support. The read-only workspace routes do not expose imports, settings changes or pruning.

### Interpret the measurements

- Tool records measure UTF-8 bytes and estimated tokens of normalized arguments and response text (CLI stdout or MCP text blocks). Timing excludes the final ledger write. Binary data, stderr, model context, protocol framing, screenshots and chat history are outside the measurement. A call that fails before dispatch may have no record.
- Repeats count occurrences after the first within the selection and grouping. Identical requests share a keyed fingerprint scoped to transport, client, provider, model, machine, operation and session, when known. Repeated responses also require identical nonempty response bytes. A missing session can group unrelated calls. Repeated reads can be intentional.
- Model counts describe a whole request or turn. They may cover many tools and unrelated context. Never add tool estimates to model totals or assign the full turn to every call. Missing optional values stay unknown. Check `cache_read_events`, `cache_write_events` and `reasoning_events` for coverage. Token counts alone do not determine cost, subscription credits or remaining quota.

For a before/after comparison, use the same task, data, client, model and encoding. Compare response bytes, repeats and failures first. Use provider totals for a dedicated session when available.

## Automatic tool capture

Enabled by default, including manual CLI calls. Calls with no client attribution show up as `unknown`. Usage queries, the self-test, offline signal verification, long-lived servers, internal worker steps and macOS operations launched with `ROBOTOPS_UI=1` are excluded. A storage failure can lose an observation without rerunning or failing the underlying operation.

Use optional environment variables in the agent launcher or MCP server environment. Only set labels you know. Restart long-lived clients after changing their environment.

| Variable | Meaning |
| --- | --- |
| `ROBOTOPS_AI_CLIENT` | Public client name. Otherwise RobotOps recognizes common MCP client names and checks `CODEX_THREAD_ID` and `CLAUDECODE`. |
| `ROBOTOPS_AI_PROVIDER`, `ROBOTOPS_AI_MODEL` | Provider and model or deployment IDs. No model is inferred from a client name. |
| `ROBOTOPS_AI_SESSION` | Opaque session label, otherwise `CODEX_THREAD_ID` if present. Use the same ID on import. Filter with `--session key:HASH` using the stored session fingerprint. |
| `ROBOTOPS_AI_PROJECT`, `ROBOTOPS_AI_RELEASE` | Fallback context for calls without explicit project or release IDs. |
| `ROBOTOPS_AI_ENCODING` | Per-process reference encoding when a matching vocabulary is already cached. |

The default `utf8_div3_v1` estimate rounds bytes divided by three up. It is a rough comparison across calls. For a chosen reference vocabulary run `./robotctl usage configure --encoding o200k_base` or select `cl100k_base`. This explicit setup can download public tokenizer data. Ordinary capture checks the local cache. A missing or invalid vocabulary, a request or response over 512 KiB, or 5,000 buffered writes triggers the byte estimate. Check each event's `encoding`. Return to the default with `--encoding estimate`.

## Import provider counters

RobotOps never scans private agent histories, intercepts provider traffic or needs provider credentials. Supply an authorized JSONL export or pipe records through `--file -`. Prefer a metadata-only export. Use one final event per line, never cumulative snapshots or streaming deltas. An authorized client integration can forward these records after each request.

```sh
./robotctl usage import --format openai --file final.jsonl
./robotctl usage import --format codex --file run.jsonl --model "$ACTUAL_MODEL" --batch-id run-17
./robotctl usage import --format normalized --file - <<'EOF'
{"event_id":"run-12-request-1","provider":"local","model":"org/model-v1","client":"cursor","session_id":"run-12","input_tokens":1200,"cache_read":500,"output_tokens":300,"reasoning":80}
EOF
```

This example contributes 1,500 model tokens. Input includes cache reads and writes. Output includes reasoning when reported as a component. Missing detail fields are optional. Source adapters handle different conventions.

| `--format` | Accepted record |
| --- | --- |
| `openai` | [Responses](https://platform.openai.com/docs/api-reference/responses/object) or Chat Completions final `usage` with input/output or prompt/completion counters and details. |
| `anthropic` | [Messages usage](https://platform.claude.com/docs/en/build-with-claude/prompt-caching) with separate `cache_read_input_tokens` and `cache_creation_input_tokens` added to uncached input. |
| `claude-code` | Flattened [API request event](https://code.claude.com/docs/en/monitoring-usage) with a stable event ID, `input_tokens`, `output_tokens` and optional `cache_read_tokens` and `cache_creation_tokens`. Extract the attributes before importing an OTLP envelope. |
| `codex` | [Non-interactive JSONL](https://learn.chatgpt.com/docs/non-interactive-mode) with `thread.started` and `turn.completed`. Other typed events are ignored. Pass a distinct, stable `--batch-id` for each resumed export when turn IDs are absent. Keep the same ID and order on replay. |
| `gemini` | [GenerateContent](https://ai.google.dev/api/generate-content) with `responseId`, `modelVersion` and `usageMetadata`. Tool prompt tokens join input and thought tokens join candidate output. Inconsistent totals fail validation. |
| `normalized` | The inclusive fields shown above, optional `cache_write`, and a required provider. Use for local models and custom clients. |

Use `event_id`, `request_id` or `id` stable within a provider. Codex falls back to batch or thread plus turn ordinal. Use one source per request to avoid counting it twice under different IDs. Replaying a matching event is safe. Inconsistent counters or conflicting metadata for an existing ID reject the whole batch. Split batches above 10,000 final records. A missing timestamp uses import time. Supply `timestamp` as Unix seconds or ISO 8601 with a zone to preserve event time.

Use `--provider` for an alternate backend, `--model` for missing model IDs, and `--client`, `--machine`, `--project`, `--release` or `--session` to label a batch. Use exact public IDs. Do not put secrets, file paths, prompts or personal information in labels.

## Storage and retention

The private directory `$ROBOTOPS_HOME/usage` contains `ledger.sqlite` and optional `settings.json`. The ledger stores public labels, timestamps, counters, status, exception class and keyed fingerprints. It does not archive command arguments, raw sessions, prompts, responses or import files. The fingerprint key lives in the same database. Protect this directory and any backups as local metadata. Workspace readers can see the labels and counts. Keep session URLs private.

```sh
./robotctl usage settings
./robotctl usage configure --tracking off
./robotctl usage configure --tracking on
./robotctl usage prune --before 2026-01-01
```

`ROBOTOPS_USAGE=off` disables collection and imports for a process. Pausing preserves history. Records remain until explicitly pruned. Inspect the preview, then add `--confirm` only for approved permanent removal of events strictly before the UTC date. Pruning also forgets the removed event IDs, so reimporting those events can restore counts. Source recordings, artifacts and releases are untouched.
