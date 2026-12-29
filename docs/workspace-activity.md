# Resume work and monitor long operations

## Resume a workspace

Open Workspace without a fragment to return to the last project or dataset
viewer on that owner. Use `#datasets` or `#projects` to start at a list.
An explicit episode or `?row=` inside a viewer fragment takes precedence.
Playback always starts paused. Select **Range** in a Signals panel to set
inclusive zero-based row bounds. **All rows** restores the full graph. Each
panel has independent bounds.

RobotOps records the row, speed, loop setting, 3D angle and zoom, frustum
controls, reprojection options, annotation filter and signal ranges. The
workspace retains one viewport per exact release and episode for the 96 most
recently used selections. Layouts still own panel placement, cameras, streams
and signal choices. Moving a camera does not create a layout revision. The
owner stores UI state in `workspace/activity.sqlite` under `ROBOTOPS_HOME`.
No files are written into the source. A fresh launch uses local state. Choose a
remote workspace explicitly to resume that owner's work. Clients sharing one
owner also share its most recent view.

`robotctl workspace viewer-state` returns the last project and viewer.
Use an exact release and episode pair to retrieve a particular viewport.
`remember-view` accepts either a project ID or a viewport with the matching
release digest. Save the whole viewer object when editing it. Omitted optional
fields reset to their defaults.

```sh
./robotctl workspace viewer-state
./robotctl workspace viewer-state --json '{"release":"trial@r1","episode":"EPISODE_ID"}'
./robotctl workspace remember-view --json '{"project":"review"}'
./robotctl workspace remember-view --file view.json
```

## Trace results

Open a project for its latest registered report and recent run summaries. Select a run, output, report or release **Lineage** to follow its recorded inputs and uses. Project defaults and sharing permissions are separate. Each hop stays on the current owner. Direct routes include `#project/PROJECT/runs/RUN`, `#project/PROJECT/reports/REPORT` and `#project/PROJECT/artifacts/ARTIFACT`. [CLI and MCP](agent-workflows.md#trace-a-result)

## Monitor an operation

Open **Alerts → Task history** at any time. A **Tasks** shortcut appears while a registration, refresh, verification, release creation,
recreation, materialization or ZIP export runs. The original command retains
its synchronous result and exit code. The UI releases long-running forms so
you can navigate. Catalog writes still serialize. Keep the originating app,
CLI and any SSH connection open. A stopped process may leave an interrupted
task. Inspect the release or output before repeating the action.

```sh
./robotctl workspace tasks --json '{"limit":5}'
./robotctl workspace tasks --json '{"id":"TASK_ID"}'
./robotctl workspace tasks --machine gpu
./robotctl workspace cancel-task --json '{"id":"TASK_ID"}'
```

Replace `TASK_ID` with the full 32-character task ID on that owner. Use
`--machine gpu` on both commands for a remote task. The same read operations
are available through `workspace_query` with `tasks` or `viewer-state`. MCP
does not grant cancellation. A task is distinct from a training queue job.

Progress is per stage. Hashes count source files and bytes, ZIP creation
reports episode and camera frames where available, and the checksum stage
tracks bytes read back. An indeterminate bar means the total is unknown.
`completed` means the operation returned. For verification, check
`verification == "match"` separately. Completed history is bounded and
provides operational status only. Use the original receipt for lineage.

Cancellation is cooperative. A request first returns `cancelling`. Wait for
`cancelled`. File reads, array writes or a busy database may delay the next
checkpoint. A cancellation rolls back the pending catalog update and discards
the partial ZIP created by that operation. Finalization rejects cancellation.
Deletion is never a cancellable background task. Existing deletion checks and
confirmation still apply.
