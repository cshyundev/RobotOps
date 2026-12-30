# Agent plans

## In the app

Open **Agent**, choose a model and effort if available, then **Start conversation**. The Viewer stays interactive. Toggle **Agent** to hide the panel and keep your draft. Switching recordings clears the pending review.

**Send** shares the prompt, up to six recent messages and selected IDs or Viewer metadata with that provider. Answer clarifications in the thread. **New chat** clears this context. Reload to forget the in-memory threads. Review the proposed changes before applying. Check [provider access](security.md#viewer-and-agent-preferences) first.

- **Viewer** can adjust the current view, timeline and playback. Use **Undo** to revert.
- Ask about the recording to see a diagram of cameras, signals and paths. Ask for [relative depth, masks, motion or features](operators.md) in a registered episode. Check the plan, start the task, then select **Show in Viewer**. Change layers or reuse a result without another inference. Use the task list after closing the panel.
- A release requested from the Viewer targets the current episode. When the proposal omits storage, choose references or references followed by a separately reviewed ZIP. Use **Create release** for several parents.
- **Register dataset** creates a source and its first release from catalog recordings.
- **Create release** creates a new dataset ID from exact parents. Try “Keep seconds 14 to 16 as reach, with a 7 day idle limit.” The interval is relative to each episode and excludes the end. Keep the original data available.
- **Store release ZIP** runs separately. Check output budget and free space. Select **Start in background** only for the reviewed operation. Use **View progress** for status and cancellation.

## From an external agent

Use the tools directly. No second model call is needed. Choose one live owner. Verify exact parents with [verify](agent-workflows.md#read-one-recording). Use `robotctl workspace ACTION --file -` with optional `--machine gpu` or MCP `data_operation` with `{"action":"ACTION","request":{...},"machine":"gpu"}`. Omit machine for local work.

Send one `op-plan` request on stdin.

```json
{"operation":"register","request":{"dataset":"raw","title":"Raw","catalog_ids":["clip"]}}
```

```json
{"operation":"derive","request":{"dataset":"reach","title":"Reach","parents":["raw@r1"],"window":{"start_s":14,"end_s":16}}}
```

```json
{"operation":"materialize","request":{"release":"reach@r1"},"max_output_bytes":1073741824}
```

1. Review owner, normalized request, target, selected episodes, drafts, idle limit, source bytes, compute and ZIP budget. Planning inspects metadata and file stamps. It can take time for large trees. The byte count measures source inputs, not predicted RAM, elapsed time or ZIP size.
2. After explicit approval, pass `{"plan":"PLAN_ID","confirm":"RETURNED_DIGEST"}` to `op-submit` on the same owner within 30 minutes. These fields bind the reviewed request. The caller is responsible for obtaining approval. Keep the plan ID as the task ID. Repeating the same submission returns that ID.
3. Use `tasks` with `{"id":"PLAN_ID"}` after disconnects or uncertain submissions. Use `cancel-task` with the same body to request cancellation before finalization. Check the terminal status. Replan changed inputs. Verify the resulting release on its owner.

Only the owner's local CLI accepts `path` instead of `catalog_ids`. Use `workspace register` separately for reviewed loaders. To update an existing derived dataset supply `previous`. Planned derivations inherit the agent idle limit. See [release rules](releases.md).

## Resource limits

One planned data worker runs per `ROBOTOPS_HOME`. Other homes and direct commands are independent. Workers request lower CPU priority and single-threaded numerical libraries. These are hints. Large reads, decoding and hashing can still consume substantial I/O and memory. Operators can use an accelerator on the owner. There is no hard CPU or RAM quota or cluster scheduler. Divide large requests before submitting.

Reference releases reuse media. ZIP creation decodes and compresses on the owner with a default output cap of 1 GiB. It checks for room for the budget plus 64 MiB and enforces the byte cap during writes. A failed budget check discards the partial archive. Free space can change during work.

## Provider proposal only

`robotctl assistant propose --file -` runs one selected provider. Replace the model with an exact local catalog entry.

```json
{"selection":{"provider":"codex","model":"MODEL_ID"},"scope":"derive","inputs":["raw@r1"],"prompt":"Use seconds 14 to 16 as reach"}
```

Handle `clarify` with optional `choices` by asking the user. Pass up to six `history` entries with `role` (user or assistant) and `text`. Treat `answer` and optional `diagram` as read-only. Inspect `operation` and `request` before planning. A Viewer proposal is a display change, never a data operation. Use [live control](live-viewer.md) for external Viewer clients.
