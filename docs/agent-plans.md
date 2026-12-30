# Agent plans

## In the app

Open the chat bubble and type. Enter sends and Shift+Enter inserts a line. The model menu below the message remembers the provider, model and effort. On first use, check the displayed default. Missing saved choices require a replacement. Hide the panel to keep your message. **New chat** clears the current thread.

**Send** shares recent turns and relevant names or Viewer metadata with the selected provider. Attach up to four images or UTF-8 files with **+**, paste or drop. Only the current message includes file contents. Check [provider access](security.md#viewer-and-agent-preferences) first.

- In Viewer, ask about signals, change playback or request [depth, masks, motion or features](operators.md). Review changes before applying. **Undo** reverts a preview. Reuse computed results without running inference again.
- Ask to release the current episode. Mention the annotation draft explicitly to publish it. Review the draft notice before approving.
- Outside Viewer, name recordings to register or releases to combine on the current owner. Try “Use seconds 14 to 16 of raw@r1 for reach and keep it for 7 days.” The end is exclusive. Supply more specific names if the candidate list is ambiguous.
- Review exact inputs and costs before **Start in background**. ZIP storage requires separate review. **View progress** shows status and cancellation.

### Codex in a local workspace

- Use a signed-in Codex CLI with App Server support for `isolatedDynamicTools`. Tested with `0.180.0-alpha.5.1`. The controller requires a positive isolation acknowledgement before sending the request. An incompatible binary needs updating. See [the App Server protocol](https://developers.openai.com/codex/app-server/).
- Ask “List my datasets”, then “Register egocentric_samples under local Datasets”. Give the folder name for a direct child of `~/Datasets`, or type the exact `Datasets/…`, `~/…` or absolute path. RobotOps checks it locally and shows the path, recording count and size in chat. Select **Register dataset** once to create a source snapshot in place. Existing paths get a Viewer link. If the path fails, send the corrected path in chat. **Add folder** still opens the system chooser.
- Ask “Open the first recording of that dataset”. Navigation uses a live local result. **Stop** ends the inference request. Dismiss an open system chooser separately. For a submitted job use the existing task cancellation control.
- The local workspace shares six recent messages across pages for the same Codex model in this tab. New model turns are ephemeral. Other providers, remote-owner pages and the standalone Viewer retain scoped proposals.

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

For read-only Codex discovery, omit `candidates` and use `{"selection":{"provider":"codex","model":"MODEL_ID"},"scope":"auto","prompt":"List my datasets"}`. This CLI form can look up inputs and propose an operation. It cannot launch a chooser or submit changes. Use the owner CLI for approved path operations.

For automatic routing over a fixed list use `"scope":"auto"` and supply `"candidates":{"recordings":[{"id":"clip","title":"Clip"}],"releases":[{"id":"raw@r1","title":"Raw","can_zip":false}]}`. Limit each list to ten. Optional `attachments` entries have `name`, `kind` (`text` or `image`) and `data` (UTF-8 text up to 24 KB or base64 image). Use stdin for private requests. No file paths.

Handle `clarify` with optional `choices` by asking the user. Pass up to six `history` entries with `role` (user or assistant) and `text`. Treat `answer` and optional `diagram` as read-only. Inspect `operation` and `request` before planning. A Viewer proposal is a display change, never a data operation. Use [live control](live-viewer.md) for external Viewer clients.
