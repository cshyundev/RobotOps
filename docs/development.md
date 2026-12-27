# Development

Run commands from the project root unless a block changes directories. The launcher uses uv and Python 3.12. Model packages and weights are optional. For the exact dataset adapters and validation rules see the [operations manual](guide.ko.md).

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
