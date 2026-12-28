<img src="../docs/app-icon.png" alt="RobotOps arm icon" width="96" align="right">

# RobotOps for macOS

Double-click **RobotOps.app** in Finder. If you have the desktop ZIP, expand it first. You can drag the app to the Dock for quick access. The viewer and the Operations window can stay open side by side. English is the default. Open **Settings → Language** in Workspace or Viewer to choose Korean. The Operations panel follows the app window. The toolbar, menus and CLI reference use English.

This build targets **Apple silicon and macOS 15 or later**. It includes Python 3.12, the compiled viewer, CPU processing libraries, PyTorch, torchvision and Transformers. Viewing works offline without installing developer tools. This is a locally signed build for this Mac. It has no Developer ID signature or Apple notarization. Gatekeeper may block a downloaded copy. For another Mac, build from trusted source below.

## Update the installed app

Keep one `RobotOps.app`. Quit the app and finish any jobs using its bundled runtime. For a ZIP update, expand in a temporary folder, then replace the previous app at the same path in Finder. Keep versioned ZIPs for archival use.

For a source install, update the trusted checkout to the intended revision and double-click [Update RobotOps.command](../Update%20RobotOps.command). It uses the local checkout and includes the optional Rust encoder when Cargo is available. It does not pull Git changes or check for updates in the background. The build prerequisites below apply.

```sh
uv run --no-project --python 3.12 python macos/build.py --install
```

The installer defaults to `~/Applications/RobotOps.app`. In the original desktop handoff it installs beside `RobotOps.html` so that the CLI and app continue using the same library. For an existing custom installation, supply its parent folder as the positional argument on every update. Avoid switching destinations. The installer stages a new signed build on the same volume, tests it with disposable data, then exchanges the two bundles atomically. Failed checks leave the current installation in place. It refuses an older version, a symlink, an unrecognized bundle or a running app. A build without `--install` still requires a fresh packaging destination.

## Inspect a recording

| Action | Shortcut | What happens |
| --- | --- | --- |
| Workspace | ⌘3 | Browse shared datasets and project runs. Reopen the last saved view within a release. |
| Operations | ⌘2 | Plan experiments, manage models, run jobs and use any public tool. |
| Viewer | ⌘1 | Return to the recording without closing Operations. |
| Open in Browser | ⌘B | Open the current local Viewer or Workspace URL in the default browser. |
| Open | ⌘O | Choose an NPZ, HDF5, MP4 or Parquet file, a Zarr store, a supported LeRobot root, or a folder of recordings. |
| Viewer | ⌘L | Return to the catalog and its registration diagnostics. |
| Reload | ⌘R | Restart the local viewer and reopen the current source. This resets the playhead. |
| Quit | ⌘Q | Close the window and stop its local server. Closing the last window also quits. |

The browser uses the same server as the app. Keep the app open and the address private. Quitting, reloading the backend or opening another source ends the session. A browser tab has its own playback state. Use **Settings** in the upper right to change language, world up, grid, axes and colors. The app and browser read preferences from the same local state at page load.

Press **Space** to play or pause and **← / →** to step. Check **Loop** for continuous playback. Drag panel titles to rearrange the Viewer. Use **Compare & filter** to overlay traces, then click a legend entry to toggle its visibility. Use **Review** to find flagged frames. When you export validation JSON, select a destination in the macOS save dialog. Treat exports as private if the recording contains sensitive information.

The app opens Workspace on launch. Register catalog items under **Datasets**, or choose **Viewer** for direct catalog access. See the [agent and workspace guide](../docs/agent-workflows.md) for CLI equivalents and input formats. **Open** only selects data for the current session. It leaves source files and the saved catalog unchanged. A plain folder lists supported files at its top level. Select the root of a LeRobot dataset to load its metadata.

## Results

Open a project, expand **Experiments & runs**, and choose an output. The detail stays in the project and links to upstream and downstream runs, reports through the project tab, and related releases. Use **Share with project** to add a reference after verification. **Artifacts** searches the shared store. In Operations → All tools, choose `artifact`, its action and JSON request. Use `--file` for long requests. For portable instructions and examples, see [Central artifacts](../docs/artifacts.md).

## Operations

Click **Operations** or press **⌘2**. The app runs the bundled `robotops.cli` in separate processes with the same state and report paths as the viewer. Every operation is also available from the source CLI. The viewer has no HTTP endpoint for running commands.

### First experiment without Terminal

1. In **All tools**, select `selftest`. Use **New path…** beside `--export-project` to choose a new folder. Click **Run**. This creates a 120-frame example, signal files and a recipe.
2. Select `add`. Use a fresh name such as `puck` and browse to the generated `puck.npz`. Run the command to register it. Use **Viewer** in the viewer to reload the catalog.
3. In **New experiment**, choose **Open…** and open the exported `job.yaml`. The recipe expects the ID `puck`. If you picked another name, change it in both steps. You can also construct a recipe by selecting an episode, frames, models and an optional segmentation box and clicking **Update recipe**. This replaces the editor contents after confirmation.
4. Review the YAML or JSON in the editor. Use **Check plan** to check inputs, disk estimates and model availability. Edit and plan again if needed. **Save…** saves a reusable recipe. Relative inspect paths resolve from the recipe directory, or the displayed working directory for a new draft.
5. Choose **Queue only** to queue or **Run this job** to queue and start a worker targeting that ID. A running worker may already pick up a newly queued job. Only run trusted recipes. A `command` step can execute external programs with your permissions.
6. In **Job queue**, select the job. Check **Logs**, **Results** and **Verify** for logs, files and verification. Use **Export…** and select a new path for a portable report with an `index.html`.

### Manage work

The queue refreshes every four seconds while active. You can also refresh manually. Filter by state, name or ID. **Cancel job** asks the CLI to cancel a queued or running job. **Resume in queue** resumes a stopped job under its existing ID. **Retry with new ID** creates a new queued job. Resume preserves the CLI's evidence checks. Finish older jobs with their matching release or submit a fresh job when source verification prevents a resume.

**Run all pending jobs** starts a general worker after confirmation. This can process all eligible work, including new submissions. In All tools, running `submit`, `retry` or `resume` without `--queue-only` retains the same CLI behavior and may start a detached worker. Closing the Operations window preserves running commands. Quit waits for foreground workers to finish or for you to cancel the job. Detached CLI workers can continue after the app exits.

### Install models

In **Models**, check the active revision, local weight size and device availability. Flow, tracking and segmentation are built in. Depth Anything, DINOv2 and SigLIP use separately cached weights. Use **Tested version** to fill the tested revision or enter a full 40-character lowercase commit. **Install and use** can download from Hugging Face. **Use cached model** is offline. Each selection checks the snapshot and hashes the weight files before recording the default for this workspace. The shared Hub reference is left in place. Revisions explicitly pinned by a recipe take priority.

The equivalent commands for a local selection are shown below. Omit `--offline` to permit a download. Omitting `--activate` keeps the current workspace selection.

```sh
./robotctl models --json
./robotctl download depth 5426e4f0f36572d16453bbda7a8389317b1bef99 --offline --activate
./robotctl doctor --weights depth
```

### All tools and output

Search **All tools** by CLI name or description. This page reads `robotctl commands` and generates the public forms from the parser, including required fields, mutually exclusive targets, switches, choices and multi-value arguments. **Help** shows the command's own help. Use **Browse…** to select an existing file or folder. **New path…** selects a new destination. For multiple IDs, use spaces, commas or the episode menu.

The bottom panel shows the command preview, exit code and recent output. Select a previous command to return to its output. **Copy and save** copies the preview or saves full stdout, stderr and the editor recipe where available. Commands run directly using an argument array. History is temporary and keeps up to 30 completed entries. Save important recipes and outputs before quitting. Use absolute paths when sharing a recipe across workspaces. The source launcher uses the caller's working directory.

- `mcp` uses standard input and output. Copy or save the client configuration, then import it in your MCP client so it can launch RobotOps. Check `--probe` to test a real local handshake and list tools. Recreate the configuration if you move the app.
- `remote` needs an SSH alias, keys, known host and compatible remote environment. Use `--dry-run` to inspect the transfer before connecting.
- `lineage ID` verifies local evidence and records a receipt. Optional [publication](../docs/lineage.md) requires a URL and `--publish`.
- `view` and `watch` in All tools follow the CLI's browser behavior. Use **Interrupt** to stop a command that supports interruption. The separate viewer window remains available.

## Where the data lives

The app starts a private Python process on a random IPv4 loopback port. It uses the same adapters and TypeScript viewer as the [CLI](../README.md). Opening the app alone leaves the job queue untouched. Relative paths in Operations use the state directory displayed in the window. The bundle contains no personal recordings, queue state or neural weights.

- In a workspace with a neighboring `RobotOps.html` and `../work/state`, the app uses that state directory and looks for reports alongside the app. Keep the app there to retain this workspace context.
- Elsewhere it uses `~/.local/share/robotops` and its `reports` subdirectory by default. Existing supported layouts in `~/workspace` and `~/Dataset/SubtaskBench` may also appear. Moving the app leaves data in place.
- Explicit `ROBOTOPS_ARTIFACTS`, `ROBOTOPS_HOME`, `ROBOTOPS_REPORTS`, `ROBOTOPS_WORKSPACE` and `ROBOTOPS_BENCH` environment settings take precedence. If a recording is missing, check its drive and file permissions, then use **Reload**.

## Build and verify

On an Apple silicon Mac, install Xcode Command Line Tools with a macOS 15 or newer SDK, uv and a managed Python 3.12. Run these commands from the repository root in a logged-in desktop session. The initial build may need network access.

```sh
uv python install 3.12
uv run --no-project --python 3.12 python macos/build.py --install
```

To include the optional Rust encoder, install Rust stable and add `--rust` to the build command. The bundle version comes from `pyproject.toml`. The builder uses the locked runtime dependencies, compiles the Swift host and icon, installs a wheel, checks native imports and signs the bundle ad hoc.

For distribution, package the verified app from its stable path. Set `app` to that path and use a versioned ZIP filename. The temporary verification copy is removed on exit.

```sh
(
  set -eu
  app="$HOME/Applications/RobotOps.app"
  version=$(plutil -extract CFBundleShortVersionString raw "$app/Contents/Info.plist")
  archive="RobotOps-$version-macOS-arm64.zip"
  test ! -e "$archive"
  dest=$(mktemp -d)
  trap 'rm -rf -- "$dest"' EXIT
  ditto -c -k --sequesterRsrc --keepParent "$app" "$archive"
  ditto -x -k "$archive" "$dest"
  uv run --no-project --python 3.12 python macos/smoke.py "$dest/RobotOps.app"
  uv run --no-project --python 3.12 python macos/smoke_operations.py "$dest/RobotOps.app"
)
```

The Operations test compiles a separate Swift test runner and uses the bundled runtime with a disposable catalog and queue. It exercises form generation, submission, cancellation, resume, a targeted worker, retry, verification, export, remote dry run and MCP. Add `--models` to use pre-cached tested snapshots offline. The viewer test verifies the signature and version, exports a temporary recording using the bundled interpreter, opens Workspace and a recording in WebKit, checks the image and WebGL scene, and confirms both ports close. Also launch the app in Finder and exercise the toolbar with your library. See [development](../docs/development.md) for the shared tests.

## Release notifications

Open **RobotOps → Local Release Notifications** to opt into a grouped macOS alert for new unread local reminders while Workspace is running. The app only requests permission when you enable this option. Use **Alerts** inside the selected workspace for details and remote reminders. See [release retention](../docs/releases.md).
