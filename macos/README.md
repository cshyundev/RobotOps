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
| Open in Browser | ⌘B | Open the current local Viewer or Workspace URL in the default browser. |
| Quit | ⌘Q | Close the window and stop its local server. Closing the last window also quits. |

Go to **Datasets** and open a registered recording. Ask an agent to register new sources or use **Register from catalog** to select recordings already known to this machine. Keep the app running and the browser address private. See [viewer controls](../docs/viewer.md).

## Results

Open **Projects → select project → Artifacts** to inspect outputs. Read HTML run summaries in **Reports**. Use `robotctl artifact share` to link an artifact to another project by reference. The [Artifacts index](../docs/artifacts.md) covers all projects. **Settings → AI usage** shows [tool traffic](../docs/ai-usage.md).

**Projects → Experiments & runs** records existing results and their inputs. Use the [CLI or MCP](../docs/agent-workflows.md) for experiment execution and queue management.

## Settings

- **Models** shows the local depth, DINOv2 and SigLIP models. Expand a model to inspect its revision. **Use cached model** stays offline. **Download and use** can download weights. Confirm the revision to verify the files and set the local default. Refer to [pinned models](../docs/agent-workflows.md#pinned-models) for other revisions.
- **Docs** searches this version’s CLI help and MCP schemas. Expand **MCP connection settings** for the local client configuration. Keep the paths private. Regenerate after moving the app.
- As of 0.50, **Settings** replaces the Mac Operations window. Tool documentation is read-only. For direct catalog review outside the workspace, use `robotctl view`. The app has no separate file browser.

## Where the data lives

The app starts a private Python process on a random IPv4 loopback port. It uses the same adapters and TypeScript viewer as the [CLI](../README.md). Opening the app alone leaves the job queue untouched. The bundle contains no personal recordings, queue state or neural weights.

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
  uv run --no-project --python 3.12 python macos/smoke_settings.py "$dest/RobotOps.app"
)
```

The tests use temporary data to check signatures, WebKit rendering, navigation, shutdown, model inventory, Docs and MCP. Add `--models` to `smoke_settings.py` to verify cached weights offline. Also check Finder launch and toolbar. See [development](../docs/development.md).

## Release notifications

Open **RobotOps → Local Release Notifications** to opt into a grouped macOS alert for new unread local reminders while Workspace is running. The app only requests permission when you enable this option. Use **Alerts** inside the selected workspace for details and remote reminders. See [release retention](../docs/releases.md).
