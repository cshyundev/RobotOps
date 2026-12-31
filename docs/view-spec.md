# ViewSpec v1

Use one owner per view. Keep the machine ID with the view ID and revision. Use exact release, episode and artifact IDs from [live checks](agent-workflows.md). An experiment can produce multiple files. Resolve the intended member with `artifact search` by project/run and `artifact inspect`. A view records comparison inputs, never proof of a run.

Read run summaries in **Project → Reports**. Keep reports out of new Viewer specs. For compatibility, v1 report pins remain verifiable. The Viewer skips report panels in mixed views. A legacy report-only link opens the project report or its report list.

## Agent workflow

1. Send the spec to `workspace_query` action `view-check` or `robotctl workspace view-check --file view.json`. Check `reference`, `matched` (samples and gaps), `pins`, `signals` (axis counts), `paths`, `cameras` and `available`. Do not guess clock or pose alignment.
2. In a running workspace use [live `apply`](live-viewer.md). For a new window preview with `robotctl view --spec view.json` or `--spec -` for stdin. A draft lives in that viewer process. Keep the printed session URL private.
3. Only on request, call `workspace_edit` action `view-save` or `robotctl workspace view-save --file save.json` with `{"view":"tracking","title":"Tracking","previous":0,"spec":{…}}`. Use the latest revision for updates. Reconcile conflicts. A new revision records references, layout and source digests without copying recordings or files.
4. Use `view-list` with `offset` and `limit`, or `view-get` with `{"view":"tracking","revision":1}` via `workspace_query` or CLI. Open with `robotctl view --saved tracking --revision 1`. Omit revision for latest. Add `--machine gpu` for an SSH owner. Use CLI for remote saves.

Example `view.json` with placeholder IDs

```json
{
  "version": 1,
  "sources": [
    {"alias":"raw","source":{"kind":"episode","release":"walk@r3","episode":"ep_1"}},
    {"alias":"slam","source":{"kind":"artifact","artifact":"OUTPUT_ID","file":"trajectory.tum"},"time":"timestamp","tolerance_s":0.02,"world":true},
    {"alias":"metric","source":{"kind":"artifact","artifact":"OUTPUT_ID","file":"score.csv"},"time":"elapsed","offset_s":0.1}
  ],
  "charts":{"signal":{"scale":"shared","series":[{"signal":"metric/score","axis":0}]}},
  "tree":{"direction":"x","ratio":0.6,"first":"scene","second":"signal"}
}
```

## Binding rules

- 1–8 unique aliases. The first episode supplies the clock, native rig, calibration and streams. Without episodes, the first timed table supplies the clock. Extra camera, numeric and path keys use `alias/key`. Secondary cameras are sampled without importing their calibration. Artifact-only tables also use the alias prefix.
- Additional timed inputs require `time`. Use `timestamp` for known matching clock origins or `elapsed` to subtract each start. Add signed `offset_s` to the secondary clock. Nearest timestamp within `tolerance_s` (default 0.05 seconds), earlier on ties. Gaps stay missing. Never use rows alone. No matches fails.
- `world:true` asserts a verified common frame and scale. Required for extra TUM/PLY layers. Secondary episode paths and clouds are excluded unless asserted. No spatial registration is inferred. TUM uses seconds, XYZ, quaternion XYZW. CSV/TSV needs unique numeric channels and `time_s` in seconds.
- Artifact members up to 32 MiB each. PLY previews sample at most 20,000 vertices per layer. Images, MP4/WebM and text use `fileN` with the 1-based source position. Media panels have independent playback. For tabular text use `mode:"panel"` inside `source`. HTML artifacts stay text. Register a report to render sandboxed HTML.
- Omit `tree` for automatic layout. Repeat an available type with distinct [view IDs](live-viewer.md#view-instances). Save [component styles](live-viewer.md#component-styles) in `styles` using names from `view-check`. Set `camera` to an exact name or `*` and bind additional image views in `images`. Use [chart bindings](workspace-writes.md) for named traces. Use only comparable units on a shared scale. Playback position stays separate.
- Reopen verifies the selected inputs. A deleted release makes dependent views unavailable. Delete plans list affected views. Saved artifact members keep their artifacts out of cleanup suggestions.

## Agent selection

Open [chat](agent-plans.md) to discuss the recording and review changes. Expand the model menu to change the provider, model or effort. **Copy context** copies JSON with the current route, machine, row, bindings and preference for manual handoff. Inspect before sharing. No credentials, media or loopback URL are needed. Saving a preference does not start a model or change another client's settings.

```sh
robotctl assistant list --provider codex
robotctl assistant list --provider claude
robotctl assistant list --provider ollama --model MODEL_ID
robotctl assistant select --provider codex --model MODEL_ID --effort LEVEL
robotctl assistant reset
```

Codex and Claude Code use the local CLI catalog snapshots under `CODEX_HOME` and `CLAUDE_CONFIG_DIR` (defaults `~/.codex` and `~/.claude`). These cache formats can change. A listed model does not guarantee account access. Refresh the provider CLI first if outdated. Ollama uses loopback port 11434, `/api/tags` and the selected model’s `/api/show`. Boolean choices are `on` and `off`. Omit effort for provider defaults. Refresh rereads the source. Missing models or unsupported effort require reselection. Offline and empty catalogs keep the saved choice without substituting another model.
