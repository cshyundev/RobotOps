# Reusable operators

Use `robotctl workspace ACTION --file -` or MCP `data_operation` with `{"action":"ACTION","request":{...}}`. For SSH keep `--machine gpu` or `"machine":"gpu"` on every owner request. Live Viewer commands always target the local controller. No automatic transfers, downloads or provider calls.

## Shortest path

1. Match owner, exact release, episode and camera using [Viewer inspect](live-viewer.md) or `workspace inspect`. A `ws:RELEASE:EPISODE` source is a single registered recording. Verify the release before reuse.
2. Check `derived-list` with `{"release":"raw@r1","episode":"EP"}`. Inspect a candidate using `derived-info` with `{"id":"RESULT"}`. Check digest, operator, model, camera, rows and available samples. Reuse a match directly at step 5.
3. For missing rows, query `operators` with `{"query":"depth"}`. If unavailable, check packages and [pinned models](agent-workflows.md#pinned-models) on the owner. Use `op-plan` with a bounded selection.

```json
{"operation":"compute","request":{"release":"raw@r1","episode":"EP","camera":"head_main","operator":"depth","mode":"preview","start":14,"end":90},"max_output_bytes":1073741824}
```

4. Review normalized input, machine, device, model revision, unit count, disk and budget. Indexed entries are candidates. Revalidation may require fresh inference. Follow [approval, submission and cancellation](agent-plans.md#from-an-external-agent). Read `result`, `computed`, `reused` and `new_bytes` from the completed task. Repeated submissions of one plan share a task.
5. Use `robotctl viewer derived --viewer ID --expected-revision N --json '{"result":"RESULT","display":"side"}'` or MCP `viewer_control` action `derived`. Use `overlay` for aligned images. Reinspect before changing the display. `undo` restores the previous view.

## Semantics

| Operator | Cache unit | Output |
| --- | --- | --- |
| `depth` | frame | Relative depth. Display colors use per-frame percentiles. Never report meters. |
| `embedding` / `siglip` | frame | DINOv2 / SigLIP2 feature vector. Displayed as a feature grid without spatial alignment. |
| `segment` | frame | GrabCut mask. Supply `box:[x,y,width,height]` in source pixels. |
| `flow` | consecutive selected pair | Displacement to next selected row in pixels. The final row has no result. |
| `track` | exact ordered sequence | Point coordinates and validity. A new starting row changes the track. |

Rows are zero-based, release-relative and inclusive. `interactive` uses `start` and adds the next frame for pairs and tracks. `preview` samples up to 16 rows. `batch` accepts up to 512 rows. Both ranges support `stride`. Split larger intervals. Preserve one overlapping frame for flow across batches. Tracks restart across batches.

Reuse is scoped to one owner. Verified source identity, absolute rows, camera, parameters, decoder and model/runtime identity bind cache entries. A clip can reuse its parent's samples. Publication checks source stamps again. Missing or corrupted results require a new approved plan. Stored results are disposable and are never automatically pinned to a release.

The default 1 GiB limit covers new NPY arrays published to the inference cache. Temporary files, model memory, existing entries and metadata are separate. A cancelled or failed run can leave valid individual cache entries. One worker reuses the model within a task and releases it on exit. Other jobs and homes can still use the same accelerator.

## Owner CLI

- `derived-frame` with `{"result":"RESULT","frame":14}` returns a PNG preview in base64. Fetch only for an explicit visual request. `derived-export` adds `"output":"new.npy"` to write the numeric sample to a new file on the local owner. Stage important exports as artifacts.
- Register a named recipe once with `operator-register`. Save the JSON outside the repository and pipe it with `--file`. Names are immutable. Use a new name for revisions. No executable plugins are loaded. A recipe can preset a segmentation box or threshold relative depth or flow magnitude into a mask, reusing the underlying prediction.

```json
{"name":"moving_v1","title":"Motion above two pixels","base":"flow","threshold":2.0}
```
