# Linux setup and restart

[Mac](../macos/README.md) · [Upgrade](security.md#upgrade-from-036) · [SSH](machines.md)

| Role | Path |
| --- | --- |
| New workstation | Install → validate → local viewer → optional SSH |
| Headless GPU peer | Install → validate → optional GPU check → handoff. The client starts the peer on demand. |
| Restart | [Reuse environment](#reuse-environment) → check existing viewer PID or enabled SSH profile. Skip clone and sync of packages. |

Use the intended account and approved Git, uv, Python 3.12 and OpenSSH. Keep per-user state separate from code and recordings. Never share SQLite across hosts. Preserve jobs, edits, existing overrides and host verification. No drivers, firewall changes, public ports, persistent services, downloads of weights or live queue tests during setup. Windows is deferred.

## Install

Skip cloning for an existing checkout. Set `ROBOTOPS_REPO_URL` for an approved mirror or local bundle with `main`. No credentials in URLs. Use the intended revision on both hosts.

```bash
mkdir -p "$HOME/src"
git clone --branch main --single-branch "${ROBOTOPS_REPO_URL:-https://github.com/cshyundev/RobotOps.git}" "$HOME/src/robotops"
cd "$HOME/src/robotops"
```

Confirm `robotops-local` in `pyproject.toml` and `robotops/cli.py`. Record the SHA and environment before changes.

```bash
git status -sb
git rev-parse HEAD
git describe --tags --always
uname -sm
uv --version
command -v ssh
grep '^version =' pyproject.toml
```

For 0.42+ install the host build prerequisites before first sync, including on source-dispatch peers. On Debian/Ubuntu these are `build-essential pkg-config nasm zlib1g-dev curl ca-certificates`. Use a uv-managed Python 3.12 or supply matching development headers. Allow time for the first local FFmpeg build. For an offline install also stage the [verified video sources](licensing.md#video-build) and Python build requirements. Update both SSH ends together.

Fresh dedicated environment only. Check `UV_PROJECT_ENVIRONMENT` and `.venv` first. Choose **one** profile. Base sync can remove model packages. Use `--offline` for a populated cache. Preserve `uv.lock`.

```bash
# Base for a local controller, CPU tools or a headless viewer
uv sync --frozen --python 3.12 --no-dev
```

```bash
# Linux server only when neural inference packages are requested
uv sync --frozen --python 3.12 --no-dev --extra models
```

## Reuse environment

From the checkout root in each shell use the installed executable. Restore any custom environment first.

```bash
export ROBOTOPS_HOME="${ROBOTOPS_HOME:-$HOME/.local/share/robotops}"
ctl="$PWD/.venv/bin/robotctl"
"$ctl" --version
"$ctl" workspace settings
"$ctl" machine list
```

Check the version against `pyproject.toml` and peer. Confirm home and overrides for `ROBOTOPS_WORKSPACE`, `ROBOTOPS_BENCH`, `ROBOTOPS_REPORTS` and `ROBOTOPS_ARTIFACTS`. Peer profiles can override only `ROBOTOPS_HOME`. Set other paths in the noninteractive host environment.

## Validate

```bash
"$ctl" selftest
"$ctl" mcp --probe
"$ctl" doctor
```

Require `ok: true` and probe tools `machine_query` and `machine_submit`. Inspect `doctor` issues. Exit 2 with only `No episodes` is expected on an empty host. Do not attach private data to silence it.

### GPU check

```bash
nvidia-smi
"$ctl" gpu
"$ctl" doctor --gpu
"$ctl" models
```

Check `hardware.device`. With the models extra and an allocated GPU, verify a CUDA operation.

```bash
.venv/bin/python - <<'PY'
import torch
print(torch.__version__, torch.version.cuda, torch.cuda.is_available())
if not torch.cuda.is_available():
    raise SystemExit("CUDA unavailable in this environment")
x = torch.ones(1, device="cuda")
assert x.item() == 1
print(torch.cuda.get_device_name(x.device))
PY
```

Report driver, runtime, allocation and missing weights separately. This probe does not test model inference.

## Local viewer

Reuse a live instance or start a supervised process. Keep its PID. Open the full loopback address locally. Its random path is a credential. Keep it out of logs and prompts.

```bash
"$ctl" view --workspace --no-open --port 0
```

Optional second-shell check in Bash.

```bash
read -rs -p 'Private loopback URL: ' ROBOTOPS_URL
printf 'url = "%s"\n' "$ROBOTOPS_URL" | curl --disable --noproxy '*' --silent --show-error --fail --config - | grep -F 'workspace.js' >/dev/null
unset ROBOTOPS_URL
```

Check Datasets and Settings → Machines. Leave the requested viewer running. Stop only your own process via Ctrl+C or its PID. Restart with the new private address.

## SSH

Use the absolute installed executable in place of `robotctl`. Follow [machine setup](machines.md#set-up-once) for a trusted alias and matching peer. Check the owner UUID and live status. On restart use `machine sync` on an enabled profile. Never call `machine serve` manually.

## Handoff

Provide privately to the next agent. Omit secrets and session paths.

```text
role | OS / architecture | Git SHA | RobotOps and Python versions
executable | state home | viewer port and process owner (omit session path)
CPU selftest | MCP probe | catalog status | optional CUDA and weights checks
selected peer | owner UUID | live verification or cached-only | last sync
blocked checks and exact non-secret error | next launch command | shutdown method
```

[Connect CLI or MCP](agent-connect.md) · [Read a recording](agent-workflows.md)
