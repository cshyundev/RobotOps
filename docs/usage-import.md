# Import model usage (optional)

For RobotOps calls, repeats and response volume use [tool usage](ai-usage.md). Model counters describe the entire request or turn. They cannot isolate reasoning spent on a tool response.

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
