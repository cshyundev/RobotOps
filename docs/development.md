# Development

Run commands from the project root unless a block changes directories. The launcher uses uv and Python 3.12. Model packages and weights are optional. For the exact dataset adapters and validation rules see the [operations manual](guide.ko.md).

## Where changes belong

| Concern | Source of truth |
| --- | --- |
| CLI and generated desktop forms | `cli_parser.py` defines arguments, `cli_help.py` describes them, `cli.py` dispatches, `cli_jobs.py` handles queue commands and `cli_output.py` formats shared output |
| Job evidence | `evidence.py` validates the recorded job, `receipts.py` encodes v1 data, `lineage.py` manages local files, `receipt_http.py` handles opt-in registry publication |
| Local browser | `viewer_http.py` controls the HTTP session, `viewer.py` serves data and `workspace_http.py` routes typed requests and sandboxed reports |
| SSH peer | `machine_schema.py` owns input contracts and allowlists, `ssh_transport.py` owns the connection, `machines.py` manages profiles and caches, `machine_api.py` implements peer requests |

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
