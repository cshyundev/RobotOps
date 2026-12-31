# Development

Run commands from the project root unless a block changes directories. The launcher uses uv and Python 3.12. Model packages and weights are optional. See [adapters](primitive-loaders.md), [validation rules](reference/validation.ko.md) and [build prerequisites](../macos/README.md#build-and-verify).

See [video build and distribution checks](licensing.md) before installing from source or changing dependencies.

## Where changes belong

| Concern | Source of truth |
| --- | --- |
| CLI and generated Docs | `cli_parser.py` defines arguments, `cli_help.py` describes them, `cli.py` dispatches, `cli_jobs.py` handles queue commands and `cli_output.py` formats shared output |
| Agent instructions | `agent_setup.py` generates project blocks, `tools.py` exposes MCP contracts and [agent workflows](agent-workflows.md) routes tasks |
| Usage | `usage_capture.py` measures tools, `usage_providers.py` imports model events, `usage_store.py` persists counters |
| Job evidence | `evidence.py` validates the recorded job, `receipts.py` encodes v1 data, `lineage.py` manages local files, `receipt_http.py` handles opt-in registry publication |
| Typed streams | `loaders.py` pins local packages, `primitive_io.py` handles files, `primitives.py` validates and synchronizes samples, `streams.ts` and `gaussian.ts` render them |
| Local browser | `viewer_http.py` controls the HTTP session, `viewer.py` serves data and `workspace_http.py` routes typed requests and sandboxed reports |
| Multi-source Viewer | `view_sources.py` aligns readings, `view_store.py` verifies and stores revisions and `views.ts` binds the shared Dock and player. Keep current playback separate from the immutable spec. |
| Live control | `live_protocol.py` validates commands, `live_viewer.py` brokers local tab requests and `live.ts` owns transient state. `capture.ts` composes rendered pixels. |
| Operators | `operators.py` binds verified release rows to Hub cache units. `derived.ts` decodes results alongside RGB and commits matching rows. |
| Agent planning | `assistant.py` validates provider selections, `agent_planner.py` requests typed proposals, `proposal.ts` reviews them. `codex_runtime.py` connects the isolated App Server to `chat_tools.py`. Never accept command lines from a browser or model. |
| Data operations | `data_ops.py` estimates cost, binds approvals and runs owner-local workers. `progress.py` handles cooperative cancellation. `release_storage.py` caps ZIP output. |
| SSH peer | `machine_schema.py` owns input contracts and allowlists, `ssh_transport.py` owns the connection, `machines.py` manages profiles and caches, `machine_api.py` implements peer requests |

For longer-term agent permissions and approval boundaries, see the [agent runtime design](agent-runtime-design.md).

These modules live in `robotops/`. Keep new actions out of browser and agent allowlists until their input validation, authority and side effects have been reviewed. See [security](security.md) before changing a boundary.

## Python

```sh
uv sync --frozen --extra dev
.venv/bin/python -m playwright install chromium
.venv/bin/ruff check .
.venv/bin/python -m pytest -q
.venv/bin/python -m robotops.cli selftest
```

Add `--extra models` to the sync command for neural tests. Only run model inference with available local weights. For manual testing set `ROBOTOPS_HOME` and `ROBOTOPS_REPORTS` to fresh directories. Set `ROBOTOPS_WORKSPACE` and `ROBOTOPS_BENCH` to empty directories to hide automatic discovery. Keep the same environment across commands in a test.

## Viewer and reports

```sh
(cd frontend && npm ci --ignore-scripts && npm run typecheck && npm run build && npm run check)
.venv/bin/python -m pytest -q tests/test_viewer_browser.py tests/test_frustum_browser.py tests/test_issue_browser.py
```

The [frontend guide](../frontend/README.md) describes generated assets. A source install includes the built viewer and works without Node.js.

## Optional Rust acceleration

Use Rust stable and a system linker. Build for the Python interpreter that runs the viewer. Rebuild after changing Python or the crate.

```sh
export PYO3_PYTHON="$PWD/.venv/bin/python"
(cd native && cargo fmt --check && cargo test --locked && cargo clippy --locked --all-targets -- -D warnings)
.venv/bin/python native/build.py
.venv/bin/python -c 'from robotops.wire import numeric; assert numeric is not None'
.venv/bin/python -m pytest -q tests/test_native.py
```

The extension converts large numeric arrays to JSON. It is local to the checkout and excluded from the universal Python wheel. Check the fallback in a fresh checkout or an unpacked wheel. See [performance measurements](../benchmarks/RESULTS.md) and [reproduction instructions](../benchmarks/README.md).

## Desktop and release builds

See [macOS](../macos/README.md) for application packaging. Build a wheel with `uv build --wheel`. The [agent guide](../AGENTS.md) describes release conventions.

## View instances

- Keep `workspace_schema.py` and `dock.ts` IDs compatible. Treat suffixes as opaque names. Allocate only mounted views. Undo should restore the exact prior bindings and leave the saved revision untouched.
- Keep one renderer and one frame group per player. Use viewport dimensions in screen-space shaders. Release detached canvases. Test duplicate, close, restore and live capture with sparse IDs and mixed sources.

## Display and language

- Settings owns interface language. `robotops/preferences.py` retains local fallback defaults for existing CLI clients. Component overrides belong in `ComponentStyle` and `frontend/src/preferences.ts`, keyed by panel, kind, name and axis. Keep live previews reversible and persist workspace edits only in owner layout revisions. Never mutate a release for display.
- `frontend/src/locale.ts` owns the English UI keys, Korean dictionary and presentation of generated diagnostics. Mark dynamic labels with `ui()`. Translate static markup before data loads. Never pass user text, paths, IDs, layout names, captions, signal names, report payloads or annotation drafts through UI lookup.
- Offline templates select `⟦English‖한국어⟧` labels through `report_ui.template` before inserting data. Use `@localized` for a consistent locale during report rendering. Keep labels separate from the JSON evidence.
- Exercise both languages, source immutability, session access checks and the optional accelerated renderer. A display preference must never modify the raw geometry, calibration or projected pixel positions.
