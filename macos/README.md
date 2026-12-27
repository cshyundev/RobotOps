<img src="../docs/app-icon.png" alt="RobotOps arm icon" width="96" align="right">

# RobotOps for macOS

Double-click **RobotOps.app** in Finder. If you have the desktop ZIP, expand it first. You can drag the app to the Dock for quick access. The viewer opens in a single window with a native toolbar. The toolbar and menus are in English. The inspection panels use Korean.

This build targets **Apple silicon and macOS 15 or later**. It includes Python 3.12, the compiled viewer and the CPU libraries needed to inspect recordings. Viewing works offline without installing developer tools. This is a locally signed build for this Mac. It has no Developer ID signature or Apple notarization. Gatekeeper may block a downloaded copy. For another Mac, build from trusted source below.

## Inspect a recording

| Action | Shortcut | What happens |
| --- | --- | --- |
| Open | ⌘O | Choose an NPZ, HDF5, MP4 or Parquet file, a Zarr store, a supported LeRobot root, or a folder of recordings. |
| Library | ⌘L | Return to the catalog and its registration diagnostics. |
| Demo | ⌘D | Explore 120 synthetic frames. Step to frame 58 to inspect a confidence warning. |
| Reload | ⌘R | Restart the local viewer and reopen the current source. This resets the playhead. |
| Quit | ⌘Q | Close the window and stop its local server. Closing the last window also quits. |

Press **Space** to play or pause and **← / →** to step. Use **검토 목록** to find flagged frames. When you export validation JSON, select a destination in the macOS save dialog. Treat exports as private if the recording contains sensitive information.

The app opens the library on launch. If there are no recordings or registration problems, it starts with the demo. **Open** only selects data for the current session. It leaves source files and the saved catalog unchanged. A plain folder lists supported files at its top level. Select the root of a LeRobot dataset to load its metadata.

## Where the data lives

The app starts a private Python process on a random IPv4 loopback port. It uses the same adapters and TypeScript viewer as the [CLI](../README.md). The app does not start a queue worker. Use the CLI to register persistent sources, schedule experiments or install optional neural models. The bundle contains no personal recordings, queue state or neural weights.

- In a workspace with a neighboring `RobotOps.html` and `../work/state`, the app uses that state directory and looks for reports alongside the app. Keep the app there to retain this workspace context.
- Elsewhere it uses `~/.local/share/robotops` and its `reports` subdirectory by default. Existing supported layouts in `~/workspace` and `~/Dataset/SubtaskBench` may also appear. Moving the app leaves data in place.
- Explicit `ROBOTOPS_HOME`, `ROBOTOPS_REPORTS`, `ROBOTOPS_WORKSPACE` and `ROBOTOPS_BENCH` environment settings take precedence. If a recording is missing, check its drive and file permissions, then use **Reload**.

## Build and verify

On an Apple silicon Mac, install Xcode Command Line Tools with a macOS 15 or newer SDK, uv and a managed Python 3.12. Run these commands from the repository root in a logged-in desktop session. The initial build may need network access.

```sh
uv python install 3.12
uv run --no-project --python 3.12 python macos/build.py dist
uv run --no-project --python 3.12 python macos/smoke.py dist/RobotOps.app
```

To include the optional Rust encoder, install Rust stable and add `--rust` to the build command. Choose a fresh output directory for each build. The builder refuses to overwrite an app. The bundle version comes from `pyproject.toml`. The builder uses the locked runtime dependencies, compiles the Swift host and icon, installs a wheel, checks native imports and signs the bundle ad hoc.

To check relocation, archive the app, unpack it in a fresh directory, and run the test there.

```sh
ditto -c -k --sequesterRsrc --keepParent dist/RobotOps.app dist/RobotOps-macOS-arm64.zip
dest=$(mktemp -d)
ditto -x -k dist/RobotOps-macOS-arm64.zip "$dest"
uv run --no-project --python 3.12 python macos/smoke.py "$dest/RobotOps.app"
```

The test verifies the signature and version, exports a temporary recording using the bundled interpreter, opens the demo and recording in WebKit, checks the image and WebGL scene, and confirms both ports close. Also launch the app in Finder and exercise the toolbar with your library. See [development](../docs/development.md) for the shared tests.
