# RobotOps

**A local-first workspace for robotics datasets, experiments and evidence.** RobotOps brings camera images, 3D motion, sensor traces and validation results onto the same timeline. Use it to investigate a bad grasp, check a camera calibration or find the exact frames that need another look before training.

[Agent setup](docs/agent-setup.md) · [Workspace](#workspace) · [Remote machines](docs/machines.md) · [Security](docs/security.md) · [AI agents](docs/agent-workflows.md) · [Open a recording](#open-a-recording) · [macOS app](macos/README.md) · [한국어 상세 가이드](docs/guide.ko.md)

![The synthetic puck transfer at frame 58, with the camera, tool path, confidence trace and warning visible together](docs/viewer.png)

*A self-test recording shows a drop in tracking confidence at frames 57–59 alongside the gripper width. The right-hand panel controls display settings.*

## First installation

Give your setup agent [the installation and first-launch runbook](docs/agent-setup.md). It covers Linux workstations and headless Linux GPU servers, including a disposable CPU test, a separate CUDA check and a restart checklist. Windows setup is deferred.

## Open in a browser

Run `./robotctl view --workspace` for projects and datasets or `./robotctl view` for the recording catalog. Both open the default browser on this computer. In the Mac app, use **File → Open in Browser** (⌘B) while viewing a dataset or recording. Keep the app running. Reloading the app backend or switching its source ends that browser session. The private URL gives access to the session. Do not share it.

## Display settings

Click **Settings** in the upper right of Workspace or Viewer. English is the default. Choose **한국어** under **Language** to reload the interface in Korean. Source text, annotations, saved layout names and historical results retain their original language. New offline report controls use the language at export time.

- **World coordinates** controls the up axis, floor grid and XYZ axes. Auto follows dataset conventions. The up-axis presets orient the world view only. Camera calibration, poses and projected pixel locations stay fixed.
- **Paths and markers** controls trajectory lines, joint overlays and markers. Use **Auto** for the original per-path colors. **Point cloud** controls PLY color and size. **Trace colors** sets the palette by series order across charts.
- **Restore display defaults** keeps the selected language. These local settings are independent of layout history and dataset releases. Reload other open tabs to see changes.

```bash
./robotctl preferences
./robotctl preferences --language en --up z --axes on --point '#ff986d'
./robotctl preferences --help
```

## Workspace

**New in 0.41** · [Workspace releases](docs/releases.md) combine verified sources, time windows and annotations without duplicating recordings. Review expiration alerts, store a private ZIP or export an independent copy on the owning machine. Deletion requires review. Existing versions stay protected.

**Data primitives** · [Typed streams and external dataset loaders](docs/primitive-loaders.md) let a project keep its own adapter outside RobotOps. View depth, masks, optical flow, matrices and embeddings alongside camera images, poses, skeletons, oriented boxes, colored point clouds, meshes and 3D Gaussian splats. Pin the loader version and verify the same release from the CLI, Viewer or MCP. Use `robotctl agent init --root /path/to/project --client all --dry-run` to preview project instructions.

Launch **Workspace** on Mac (⌘3) or use `./robotctl view --workspace`. Keep the printed session URL private and use the new URL after every restart. Choose **Datasets → Register from catalog** to register catalog entries. Open a dataset to see its camera, motion, point cloud, annotations and signals together. Drag panel titles to swap or split, drag dividers to resize and use **＋ New layout** for another named layout. Changes are saved outside the recordings.

Open **AI usage** to spot repeated tool calls and compare imported token counts by provider and model. [The usage guide](docs/ai-usage.md) covers automatic local CLI and MCP recording, privacy controls and JSONL import. Run `./robotctl usage summary --days 7 --kind tool` for a quick check.

The workspace [resumes the last project or viewer and tracks long operations](docs/workspace-activity.md). Open **Tasks** to monitor hashing, publishing and ZIP exports or cancel pending work.

**Lineage** shows the source hashes, versions, parent inputs and project usage. A release pins a manifest, without copying or restoring source bytes. RobotOps blocks use when the original files change or cannot be checked. Combine releases and edited captions or subtasks in a new release. **Projects** links exact releases to external runs and locally rendered HTML reports. Existing job commands remain available.

```sh
./robotctl workspace settings
./robotctl workspace list
./robotctl workspace schema
./robotctl view --workspace
```

The [agent walkthrough](docs/agent-workflows.md) includes an isolated dataset, MCP tools, versioned layouts, project registration and an [HTML report generator](examples/workspace_report.py). Run it from any working directory using the absolute path to this checkout’s launcher and a shared `ROBOTOPS_HOME`. The example shell block itself assumes the repository root.

## Work with a GPU server

Keep large recordings, models and jobs on the server. Open **Workspace → Machines** on your Mac, register an existing SSH alias, then connect. Search across workspaces, browse a remote release on the same timeline, and check queue progress or logs. Remote edits are saved on the selected machine. Offline inventory includes the last sync time. Verify the original inputs on their owner before reuse.

```sh
./robotctl machine add --json '{"machine":"gpu","host":"gpu-lab"}'
./robotctl machine connect --json '{"machine":"gpu"}'
./robotctl workspace list --all-machines
./robotctl view --machine gpu
```

**Upgrading to 0.41.0** requires updating both sides of the SSH connection. [Finish pending jobs and reconnect](docs/security.md#upgrade-from-036) before using the new viewer. The [remote workflow](docs/machines.md) covers SSH prerequisites, custom executable paths, cache scope, job submission, reconnects and local integration tests.

## Job lineage

RobotOps checks the job snapshot and completed outputs locally. In a project, link a job ID when recording a run and select **Verify job history** to check it again. Use `robotctl lineage JOB_ID` to save a receipt or `robotctl workspace job-lineage --json '{"job":"JOB_ID"}'` for a read-only check. See [verified job lineage](docs/lineage.md).

## Project results and central storage

Find each result under **Projects → Experiments & runs → Outputs**. Review the inputs, source revisions and downstream uses before reusing it. Multiple repositories can contribute to a project, and the same repository can serve multiple projects. A shared result keeps its producing run. The global **Artifacts** index searches across projects.

```sh
./robotctl artifact schema
./robotctl artifact search
./robotctl artifact usage
./robotctl artifact gc --dry-run
```

[Central artifact workflow](docs/artifacts.md) · [Print instructions for another checkout](examples/agent_context.py)

Store new output bytes in RobotOps. Keep source datasets in place. Existing files are discovered only when you explicitly scan a path, and scanning never imports them.

## Open a recording

In the app, choose **Open** (⌘O) and pick a file or dataset folder. **Viewer** returns to the saved catalog. Opening a recording this way leaves the catalog unchanged.

For a source checkout, use uv on Linux or macOS. Replace the path with a recording or supported directory.

```sh
./robotctl add session /path/to/data
./robotctl view
```

The viewer reads NPZ, HDF5, Zarr, Parquet, MP4 and supported LeRobot layouts. Available panels depend on the recording. A video alone supports frame inspection. Calibrated recordings can also show camera frustums and project hand joints, robot links and trajectories onto images. World overlays require camera poses. See the [calibration example](examples/rig.cameras.json) and [interactive lens comparison](examples/frustum.html).

## Arrange the Viewer

The direct Viewer (⌘L), files opened with ⌘O and datasets in Workspace share the same panel controls.

- Drag a title onto another panel's center to swap them or onto its edge to split. Drag dividers to resize. Double-click a title to expand or restore a panel. Close with **×** and use **＋ Add panel** to add it back.
- In **Compare & filter**, search for channels and axes, select up to eight traces per graph, and click **Apply**. Toggle a line from its legend. Use a shared range for like units or separate ranges for comparing shapes. Add **Signals 2** or **Signals 3** for separate graphs. Click any chart to seek.
- Use **Space** for playback and **← / →** for single steps. Enable **Loop** to repeat the recording, or start with `./robotctl view --loop`. Playback presents decoded camera groups together with the timeline. Under load it may skip intermediate rows. Step through individual rows for precise inspection.
- Direct viewing remembers the panel tree in the browser tab and trace choices per recording in that tab. Workspace saves named layouts and trace choices in the owning machine's revision history.

The standalone demo command and desktop demo mode were removed in 0.38. For offline checks, run `./robotctl selftest`. The [CPU exercise](docs/quickstart.md) uses the optional `selftest --export-project` fixture.

## From inspection to a repeatable check

| Goal | Where to start |
| --- | --- |
| Check timestamps, signal values and video coverage | Run `./robotctl audit ./puck-audit --ids puck` after registering the example. |
| Verify saved results against current sources | Run `./robotctl verify --audit ./puck-audit --sources`. Inspect warnings and skipped checks separately. |
| Run tracking, optical flow and segmentation | Follow the [CPU walkthrough](docs/quickstart.md) or run `./robotctl selftest` in an isolated workspace. |
| Search similar frames or estimate depth | Check `./robotctl doctor --gpu` and `./robotctl models --help`. Neural inference uses optional packages and local weights. |
| Automate an experiment | Review the [example recipe](examples/night.yaml) before submitting it. Its dataset IDs are specific to the example workspace. |

Keep one installed `RobotOps.app`. To [update it in place](macos/README.md#update-the-installed-app) from a trusted source checkout, quit the app and double-click [Update RobotOps.command](Update%20RobotOps.command).

## Run an experiment on macOS

Open **Operations** (⌘2). In **All tools**, select `add` to register a file or dataset folder. In **New experiment**, choose the registered recording, select frames and tasks, then click **Update recipe** to fill the editor. Check the plan with **Check plan**. Select **Run this job** to process that job or **Queue only** to leave it for a worker. Follow progress and verify results under **Job queue**.

The [desktop guide](macos/README.md) explains model setup, deployment and external integrations. Each operation invokes the same CLI used by scripts. Run `./robotctl commands` to inspect the machine-readable command and option list.

Viewing uses a local loopback server. It does not upload recordings or download model weights. Reports and exported files can contain data from your recordings.

## Inside the repository

| Directory | Responsibility |
| --- | --- |
| [robotops/](robotops/) | Python data adapters, validation, viewer API, model execution and job history |
| [frontend/](frontend/) | Strict TypeScript for the viewer and standalone reports. Compiled assets ship with Python. |
| [native/](native/) | Optional Rust encoder for large numeric arrays. Python handles the same inputs without the extension. |
| [macos/](macos/) | Swift viewer host, native Operations window, CLI process control and app packaging |
| [benchmarks/](benchmarks/) | Reproducible performance comparisons and [measured trade-offs](benchmarks/RESULTS.md) |
| [tests/](tests/) | Unit, integration and browser checks |

For setup and verification, see the [developer guide](docs/development.md). The [detailed operations manual](docs/guide.ko.md) covers formats, validation rules, recovery and exports in Korean.
