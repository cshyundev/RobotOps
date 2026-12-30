<img src="../docs/app-icon.png" alt="RobotOps arm icon" width="96" align="right">

# RobotOps for macOS

**Apple silicon · macOS 15+**. Expand the ZIP and open **RobotOps.app**. Includes Python 3.12, viewer assets, CPU tools, PyTorch, torchvision and Transformers. Viewing works offline. The app is signed locally without Apple notarization or Developer ID. If Gatekeeper blocks a downloaded copy, [build trusted source](#build-and-verify).

## Update the installed app

Keep one `RobotOps.app` at its current path. Quit and finish jobs using the bundled runtime.

- **ZIP** · Expand elsewhere and replace the stable bundle in Finder.
- **Source** · Update the trusted checkout first. Double-click [Update RobotOps.command](../Update%20RobotOps.command) or use [build and verify](#build-and-verify). The script includes Rust when Cargo is available. It never pulls changes.
- **Destination** · Default `~/Applications` or beside `RobotOps.html` in the original handoff. For a custom path always pass the existing parent directory to the builder.
- **Checks** · The installer signs and tests a staged build before atomic replacement. A running app, symlink, unknown bundle or downgrade blocks installation.

## Inspect a recording

| Action | Shortcut | What happens |
| --- | --- | --- |
| Back / Forward | ⌘[ / ⌘] | Follow the current session's navigation history. Select a parent in the path to go up a level. |
| Show Workspace | ⌘3 | Return from preview or the recording catalog. In the workspace this focuses the current page. |
| Operations | ⌘2 | Manage models and access setup, data and analysis tools. |
| Viewer | ⌘1 | Return to the recording without closing Operations. |
| Open in Browser | ⌘B | Open the current local Viewer or Workspace URL in the default browser. |
| Preview Recording or Folder | ⌘O | Temporarily inspect an NPZ, HDF5, MP4 or Parquet file, a Zarr store, a supported LeRobot root, or a folder of recordings. |
| Browse Recordings | ⌘L | Return to the catalog and its registration diagnostics. |
| Quit | ⌘Q | Close the window and stop its local server. Closing the last window also quits. |

Keep the app running and the browser address private. **File → Preview Recording or Folder** starts a temporary session without registering the source. Back returns to the workspace in a fresh session. These transitions invalidate previous browser links. Use **Open in Browser** again for the new address. Register catalog items under **Datasets** for persistent review. See [viewer controls](../docs/viewer.md).

## Results

Open **Projects → select project → Outputs**. Verify before **Share with project**. The [Artifacts index](../docs/artifacts.md) covers all projects. **Settings → AI usage** shows [tool traffic](../docs/ai-usage.md).

## Operations

Use **File → Show Operations** (⌘2) for **Models** and **Tools**. Relative paths resolve from the displayed working directory. Closing Operations preserves running commands.

### Review existing work

**Projects → Experiments & runs** records existing results and their inputs. Use the [CLI or MCP](../docs/agent-workflows.md) for experiment execution and queue management, including remote jobs. Prior jobs and their evidence are unchanged. The workspace still shows progress for data operations.

### Install models

CPU flow, tracking and segmentation are bundled. For depth, DINOv2 or SigLIP, check device and cache in **Models**. Choose **Tested version** or a full 40-character lowercase commit. **Use cached model** stays offline. **Install and use** can download weights. Activation checks files and sets the workspace default. Explicit recipe pins take precedence.

```sh
./robotctl models --json
./robotctl download depth 5426e4f0f36572d16453bbda7a8389317b1bef99 --offline --activate
./robotctl doctor --weights depth
```

### Tools and output

**Help** shows the selected command. **Browse…** selects existing inputs. **New path…** chooses a destination. Separate IDs with spaces or commas. Inspect exit code and output. **Copy and save** preserves full output. History holds 30 completed entries until quit. Treat exports as private.

- `mcp` uses standard input and output. Copy or save the client configuration, then import it in your MCP client so it can launch RobotOps. Check `--probe` to test a real local handshake and list tools. Recreate the configuration if you move the app.
- `lineage ID` verifies local evidence and records a receipt. Optional [publication](../docs/lineage.md) requires a URL and `--publish`.
- `view` and `watch` in Tools follow the CLI's browser behavior. Use **Interrupt** to stop a command that supports interruption. The separate viewer window remains available.

## Where the data lives

The app starts a private Python process on a random IPv4 loopback port. It uses the same adapters and TypeScript viewer as the [CLI](../README.md). Opening the app alone leaves the job queue untouched. Relative paths in Operations use the state directory displayed in the window. The bundle contains no personal recordings, queue state or neural weights.

- In a workspace with a neighboring `RobotOps.html` and `../work/state`, the app uses that state directory and looks for reports alongside the app. Keep the app there to retain this workspace context.
- Elsewhere it uses `~/.local/share/robotops` and its `reports` subdirectory by default. Existing supported layouts in `~/workspace` and `~/Dataset/SubtaskBench` may also appear. Moving the app leaves data in place.
- Explicit `ROBOTOPS_ARTIFACTS`, `ROBOTOPS_HOME`, `ROBOTOPS_REPORTS`, `ROBOTOPS_WORKSPACE` and `ROBOTOPS_BENCH` environment settings take precedence. If a recording is missing, check its drive and file permissions, then reopen the recording.

## Build and verify

On an Apple silicon Mac, install Xcode Command Line Tools with a macOS 15 or newer SDK, pkg-config, uv and a managed Python 3.12. First sync compiles [the pinned video library](../docs/licensing.md#video-build). Run these commands from the repository root in a logged-in desktop session. The initial build may need network access.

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

The tests use temporary data to check signatures, WebKit rendering, navigation, preview, shutdown, tool visibility, artifact verification and MCP. Use `--models` with pre-cached snapshots only. Also check Finder launch and toolbar. See [development](../docs/development.md).

## Release notifications

Open **RobotOps → Local Release Notifications** to opt into a grouped macOS alert for new unread local reminders while Workspace is running. The app only requests permission when you enable this option. Use **Alerts** inside the selected workspace for details and remote reminders. See [release retention](../docs/releases.md).
