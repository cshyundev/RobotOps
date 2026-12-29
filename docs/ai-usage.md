# Measure RobotOps tool usage

**Workspace → AI usage → Tool calls**. Compare calls, response volume, repeats, failures and time. These metrics show what RobotOps returned. A client can truncate, cache or discard it. No measurement attributes model reasoning to a particular response.

## Find costly operations

```sh
./robotctl usage summary --kind tool --days 7 --group-by operation --limit 5
./robotctl usage summary --kind tool --client codex --days 7 --limit 5
./robotctl usage history --kind tool --operation workspace.inspect --limit 5
```

MCP `workspace_query` takes `{"action":"usage-summary","request":{"kind":"tool","days":7,"limit":5}}`. Read `usage-history` only for needed examples. Pass returned `before` via `--before-id` or MCP `before`. History follows insertion order. Date filters use event time, days group by UTC. Totals include groups beyond the limit.

| Signal | Interpretation |
| --- | --- |
| `tool_calls`, `failures`, `avg_ms` | CLI and MCP calls including manual CLI. Filter by known client or session. Calls rejected before dispatch may be absent. Storage failures can lose events. |
| `response_bytes`, `response_tokens` | UTF-8 stdout or MCP text. Request metrics use normalized arguments. Excludes binary data, stderr, framing and chat history. |
| `repeated_requests` | Matches after the first in each selection/group, scoped to transport, client, provider, model, machine, operation and available session. Unknown sessions can group unrelated calls. |
| `repeated_responses` | Same request and identical nonempty response. Check intent before treating a repeat as waste. |

For before/after tests, hold task, data, client, model and encoding constant. Compare failures and returned evidence alongside bytes. `usage summary --machine lab` filters local observations targeting lab. `workspace usage-summary --machine lab` reads the peer's own ledger.

## Capture

Enabled by default. Excludes usage queries, self-test, offline signal checks, server processes, internal worker steps and Mac operations marked `ROBOTOPS_UI=1`. Set optional launcher variables before startup. Use public IDs only.

| `ROBOTOPS_AI_` suffix | Meaning |
| --- | --- |
| `CLIENT` | Explicit client. Otherwise recognized MCP names, `CODEX_THREAD_ID`, `CLAUDECODE` or `unknown`. |
| `PROVIDER`, `MODEL` | Known deployment labels only. Never guess from the client. |
| `SESSION` | Opaque ID, defaults to `CODEX_THREAD_ID` when present. Filter with `--session key:HASH` from history. |
| `PROJECT`, `RELEASE` | Fallback context. |
| `ENCODING` | Per-process override for a cached tokenizer. |

Default `utf8_div3_v1` rounds bytes / 3 up. `./robotctl usage configure --encoding o200k_base` or `cl100k_base` may download a public vocabulary during setup. Normal capture uses the local cache. Missing/invalid cache, either payload above 512 KiB or 5,000 buffered writes trigger the byte estimate. Check `encoding`. Reset with `--encoding estimate`.

## Retention

- Keep `$ROBOTOPS_HOME/usage` private. `ledger.sqlite` holds labels, times, counts, error classes, keyed fingerprints and their key. No raw arguments, sessions, prompts or responses. Workspace readers can see labels and counts.
- `usage settings` shows state. `usage configure --tracking off` pauses without erasing. Use `--tracking on` to resume. `ROBOTOPS_USAGE=off` disables tracking and imports per process.
- `usage prune --before YYYY-MM-DD` previews events before midnight UTC. Add `--confirm` only for approved deletion. No automatic expiry. Reimport can restore deleted counts.
- [Model usage](usage-import.md) is optional. Never add imported totals to tool estimates or scan private chats for counters.
