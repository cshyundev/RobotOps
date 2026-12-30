# Viewer controls

| Goal | Action |
| --- | --- |
| Direct review | `./robotctl view` opens the local catalog for direct review. Register a local source with `./robotctl add session /absolute/path`. |
| Persistent review | Mac app or `./robotctl view --workspace` → **Datasets → Add folder** for local data. Register remote sources on their owner. Opening a dataset checks its sources. |
| Navigation | Select a parent in the top path, e.g. **Projects → project → Reports → report**. Use browser history or Mac **⌘[** and **⌘]** to retrace a search or a jump between projects and datasets. |
| Browser | **⌘B** opens the active view. Keep the app running. The full loopback URL is private and changes after restart. |
| Compare results | Open a recording or a project artifact in **Viewer**. Use **Sources** to add another input or output. Choose the time alignment and confirm shared coordinates before layering 3D outputs. **Save view** stores a revision. Reopen under **Viewer → Saved views** on the owner. [ViewSpec](view-spec.md) |
| Read a run summary | Open **Project → Reports** or follow a report node in the run lineage. Registered HTML opens in the dedicated sandbox. |
| Work with an agent | **Chat → Model menu → Copy context** includes the live tab ID. A connected [CLI or MCP agent](live-viewer.md) can adjust that tab. **Undo** reverses one preview step. |
| Check one frame | Space toggles playback. Arrow keys step one row. Click a graph to seek. **Loop** repeats (`./robotctl view --loop`). Playback may skip rows under load. |
| Change layout | Drag a title to the center to swap, an edge to split. Drag dividers to resize. Double-click to expand. Use **×** or **＋ Add panel** when more panels are available. Layouts skip missing content. **Add annotation** opens the text panel after the first note. Static files have no recording timeline. |
| Compare signals | **Compare & filter** → choose up to 8 channel/axis pairs → **Apply**. Shared scale for like units, separate scales for shapes. Toggle via legend. Add Signals 2 or 3 for separate graphs. |
| Check calibration | Intrinsics and lens model define camera rays. World overlays need poses. Compare projected joints and paths against the displayed frame. [Rig example](../examples/rig.cameras.json) · [Lens comparison](../examples/frustum.html) |
| Change display | **Settings → Appearance** or the viewer’s **Display** panel sets language, up axis, grid, axes, path and point colors, marker size and trace palette. Display changes preserve calibration, source text and annotations. |

**Scope.** Direct views remember tab-local layouts and per-recording traces. Workspace saves named [layout revisions](workspace-writes.md) on the owner. [Playback state](workspace-activity.md) is separate. Client preferences apply locally even over SSH. `./robotctl preferences --help` lists overrides. **Restore display defaults** preserves language.

**Deep links.** Append `#data/RELEASE/EPISODE?row=57&view=Confidence%20QA&revision=1` or `#lineage/RELEASE` to the current private workspace address. Use zero-based rows and URL-encode names. Share the identifiers without the private address.
