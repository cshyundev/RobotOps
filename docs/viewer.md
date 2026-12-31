# Viewer controls

| Goal | Action |
| --- | --- |
| Direct review | `./robotctl view` opens the local catalog for direct review. Register a local source with `./robotctl add session /absolute/path`. |
| Persistent review | Mac app or `./robotctl view --workspace` → **Datasets → Add folder** for local data. Register remote sources on their owner. Opening a dataset checks its sources. |
| Navigation | Select a parent in the top path, e.g. **Projects → project → Reports → report**. Use browser history or Mac **⌘[** and **⌘]** to retrace a search or a jump between projects and datasets. |
| Browser | **⌘B** opens the active view. Keep the app running. The full loopback URL is private and changes after restart. |
| Compare results | Open a recording or project artifact. For multiple sources, use a checked [ViewSpec](view-spec.md). Open a saved revision with `./robotctl view --saved NAME --revision N`. |
| Read a run summary | Open **Project → Reports** or follow a report node in the run lineage. Registered HTML opens in the dedicated sandbox. |
| Work with an agent | **Chat → Model menu → Copy context** includes the live tab ID. A connected [CLI or MCP agent](live-viewer.md) can adjust that tab. **Undo** reverses one preview step. |
| Check one frame | Space toggles playback. Arrow keys step one row. Click a graph to seek. **Loop** repeats (`./robotctl view --loop`). Playback may skip rows under load. |
| Change layout | Open **⋯** on any panel to add a view, duplicate it or close it. Drag a title to the center to swap, an edge to split. Drag dividers to resize. Double-click to expand. Switch between existing layouts when available. Configure panels through the CLI or agent. Static files have no recording timeline. |
| Compare signals | **Compare & filter** → choose distinct channel/axis pairs → **Apply**. Shared scale for like units, separate scales for shapes. Toggle via legend. An agent can prepare separate graphs. |
| Compare cameras | Duplicate the image view and select a camera in each copy. Each view has its own overlays. Reusing a camera shares its decoded frame. |
| Check calibration | Intrinsics and lens model define camera rays. World overlays need poses. Compare projected joints and paths against the displayed frame. [Rig example](../examples/rig.cameras.json) · [Lens comparison](../examples/frustum.html) |
| Review annotations | Select a caption or subtask to seek to its start. Manage drafts through [workspace commands](workspace-writes.md). |
| Inspect a component | Click a panel title to open its properties on the right. Pick an object in 3D, a legend entry, camera label or trace swatch to jump to it. **Reset this component** clears only that selection. |
| Compare geometry | Duplicate a scene or ask Chat for a grid of viewpoints. All views follow one clock. Set the up axis, axes origin and grid per scene, then select a cloud, trajectory, skeleton or camera to edit its appearance. Image overlays have their own controls. |
| Change language | **Settings → Appearance** changes UI language. Recorded text stays intact. |

**Scope.** Workspace saves edits in [layout revisions](workspace-writes.md) for that episode on its owner. Direct recordings and composed views keep manual layout and style edits in the current tab. Agent previews are temporary until explicitly saved. [Playback state](workspace-activity.md) is separate. Existing `robotctl preferences` values supply local fallback defaults. Display edits preserve source coordinates, calibration and annotations.

**Deep links.** Append `#data/RELEASE/EPISODE?row=57&view=Confidence%20QA&revision=1` or `#lineage/RELEASE` to the current private workspace address. Use zero-based rows and URL-encode names. Share the identifiers without the private address.
