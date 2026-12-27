# RobotOps installation and first launch for agents

Use this runbook for an initial installation, a first launch, or a restart of RobotOps 0.36.0. Follow the matching host section only. Use the same Git revision on all hosts when possible. The setup guide lives on `main` after the original `v0.36.0` tag. The package version is unchanged.

## 1. Identify the role before installing

| Host | Execution environment | UI | Default install |
| --- | --- | --- | --- |
| Linux workstation | Local Bash and OpenSSH | Local browser | Base |
| Windows workstation with approved WSL 2 | Bash and OpenSSH inside one Linux distribution | Windows browser via localhost | Base inside WSL |
| Windows workstation without WSL | Windows OpenSSH client, RobotOps on Linux | Windows browser via an approved SSH forward | No Windows Python install |
| Linux GPU server | Noninteractive Linux SSH account | Headless peer started on demand | Base for viewing, optional models for neural jobs |

Collect the intended role, approved repository URL or existing checkout, trusted SSH alias, Python environment policy, and any existing state or dataset locations from the task or deployment environment. Use placeholders below only after resolving them. Never infer an SSH destination from an unrelated Git remote. Skip the remote steps for a local-only installation.

- Work as the intended user. Keep the repository, per-user state and recordings in separate directories. Never share one SQLite database between hosts. Keep an existing state location stable.
- Respect company policy for software distribution, package mirrors, SSH, WSL and dataset access. Do not change firewall, VPN, SSH host verification or OS security settings. No public listener, phone access, persistent service or external upload is needed.
- Use approved Git, uv, Python 3.12 and OpenSSH installations. The Python wheel and committed viewer assets work without Node.js, Swift or a Rust toolchain. Rust is optional. Stop and report the missing prerequisite if company controls prevent installation. Keep credentials out of command arguments, logs and Git.
- Preserve existing changes and jobs. Never run a general worker, submit an experiment, publish a release, import artifacts or download weights as part of setup. The CPU self-test creates its own disposable queue.

## 2. Windows decision

In PowerShell, discover the installed distributions using [Microsoft's WSL commands](https://learn.microsoft.com/en-us/windows/wsl/basic-commands).

```powershell
wsl.exe --list --verbose
```

If an approved version 2 distribution exists, substitute its exact name and enter it.

```powershell
wsl.exe --distribution Ubuntu --exec bash -l
```

Run sections 3–6 **inside that distribution**. Use a Linux checkout such as `~/src/robotops`. Use SSH identities, host verification and aliases available to the WSL account. Windows SSH configuration and WSL SSH configuration are separate. Do not copy private keys. Use Linux paths for datasets, such as an existing permitted mount under `/mnt/d/`. Keep the virtual environment, queue and SQLite on the Linux filesystem. Open the printed URL in the Windows browser using [WSL localhost networking](https://learn.microsoft.com/en-us/windows/wsl/networking). If this fails, check the URL from inside WSL first, then check the same URL on Windows. Do not broaden the bind address.

The 0.36.0 runtime uses POSIX `fcntl` locks and Unix-domain socket forwarding. Native Windows Python is unsupported. If WSL is absent or disallowed, use section 7 if SSH forwarding is permitted. Do not install or enable WSL without authorization.

## 3. Linux and WSL installation

Use Bash. Start in the existing checkout if present. Confirm `pyproject.toml` declares `robotops-local` and the checkout contains `robotops/cli.py`. The separate [Robot Lineage](https://github.com/cshyundev/robot-lineage) repository provides the optional `robot-release` SDK. It is not the RobotOps application.

For a new checkout, use the public upstream below when permitted. If an internal mirror is required, set `ROBOTOPS_REPO_URL` to its approved URL without embedded credentials before running this block.

```bash
mkdir -p "$HOME/src"
git clone --branch main --single-branch "${ROBOTOPS_REPO_URL:-https://github.com/cshyundev/RobotOps.git}" "$HOME/src/robotops"
cd "$HOME/src/robotops"
```

For an approved offline handoff, the clone source can also be an absolute path to a Git bundle containing `main`. In that case the cloned `origin` points to a local file. Do not push to the bundle. Use an approved package mirror or a populated cache for dependencies.

For every role, inspect the current checkout and environment before changing it. Record the full SHA. For an existing installation, do not switch branches, reset changes or replace a running environment during setup.

```bash
git status -sb
git rev-parse HEAD
git describe --tags --always
uname -sm
uv --version
command -v ssh
grep '^version =' pyproject.toml
```

Use a fresh dedicated project environment for installation. If `UV_PROJECT_ENVIRONMENT` or an existing `.venv` points elsewhere, resolve that first. A second base sync can remove an existing models extra. Reuse the matching installation on restart. For a fresh checkout choose **one** of these profiles.

```bash
# Base for a local controller, CPU tools or a headless viewer
uv sync --frozen --python 3.12 --no-dev
```

```bash
# Linux server only when neural inference packages are requested
uv sync --frozen --python 3.12 --no-dev --extra models
```

If the approved cache is prefilled, add `--offline`. Report missing distributions instead of rewriting `uv.lock`. In each new shell set the variables below from the checkout root. Use the installed entry point directly so noninteractive SSH sessions do not need a package manager on PATH.

```bash
export ROBOTOPS_HOME="${ROBOTOPS_HOME:-$HOME/.local/share/robotops}"
ctl="$PWD/.venv/bin/robotctl"
"$ctl" --version
"$ctl" workspace settings
"$ctl" machine list
```

Require `RobotOps 0.36.0` on each side for this release. If a newer revision was supplied, follow its setup guide. Check the reported paths before opening a viewer. Preserve any deployment overrides for `ROBOTOPS_WORKSPACE` and `ROBOTOPS_BENCH` (discovery roots), `ROBOTOPS_REPORTS` and `ROBOTOPS_ARTIFACTS`. Only `ROBOTOPS_HOME` can be set directly by a registered peer profile. Other remote overrides must be present in the noninteractive server environment. Use a pre-approved fixed launcher if necessary. Never use a dataset folder as state.

## 4. First-run validation

Run on each Linux installation. In an empty environment, `doctor` can return 2 with only `No episodes`. Check the JSON issues individually. Missing input data alone does not invalidate the installation. Do not attach real datasets to silence that diagnostic.

```bash
"$ctl" selftest
"$ctl" mcp --probe
"$ctl" doctor
```

Require `ok: true` in the CPU self-test and `machine_query` and `machine_submit` in the stdio probe. Keep optional package absence separate from missing OS libraries. For a GPU installation, check visibility and the selected Python environment separately.

```bash
nvidia-smi
"$ctl" gpu
"$ctl" doctor --gpu
"$ctl" models
```

Check `hardware.device` in the doctor result. A visible device in `nvidia-smi` alone cannot confirm Torch CUDA operation. For an authorized CUDA installation with the models extra, perform this small device check on an allocated GPU.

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

Report any missing driver, runtime, allocation or model snapshots. Do not change drivers, install unpinned Torch packages or claim inference readiness from the device probe. For a headless server, record the absolute `ctl` and home paths for the client, then stop here. No server process needs to be started by hand for section 6.

## 5. Start a controller on Linux or WSL

Use a supervised terminal or an agent-managed long-running process. Preserve its PID and stdout for the session. Use port 0 to avoid occupying another application's port.

```bash
"$ctl" view --workspace --no-open --port 0
```

Read the printed `http://127.0.0.1:PORT/workspace` URL and open it in the workstation browser. In a second shell set `ROBOTOPS_URL` to that exact URL and check the server. The initial view can legitimately contain zero datasets.

```bash
curl --fail --silent --show-error "${ROBOTOPS_URL:?Use the printed loopback URL}" | grep -F 'workspace.js' >/dev/null
```

Verify that **Datasets** and **Machines** open. Leave the requested viewer alive. On restart reuse the same home and executable, inspect any existing viewer before creating another, and return its current URL. To stop, use Ctrl+C in the owning terminal or terminate only the viewer PID started by this session.

## 6. Connect the controller to a Linux server

Use the client's **existing trusted SSH alias**. Check login, host key, noninteractive PATH and the exact absolute executable using the approved SSH client. For example, replace `gpu-lab` and the paths below with the verified values. Both the client and the remote command must report 0.36.0.

```bash
ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes gpu-lab /opt/robotops/.venv/bin/robotctl --version
ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes gpu-lab env ROBOTOPS_HOME=/srv/robotops/state /opt/robotops/.venv/bin/robotctl workspace settings
"$ctl" machine list
```

On the controller, add a profile only if the selected ID is unused. For an existing ID check its host and owner. Stop on an unexpected match or changed owner. The executable is on Linux, and the home belongs to the remote account. Use `--file -` and serialize JSON instead of interpolating untrusted names into shell commands.

```bash
"$ctl" machine add --file - <<'JSON'
{"machine":"gpu","host":"gpu-lab","executable":"/opt/robotops/.venv/bin/robotctl","home":"/srv/robotops/state"}
JSON
```

Connect a new or intentionally re-enabled profile. On restart use `sync` for an enabled profile. The short-lived CLI closes its own tunnel on exit. A later command or viewer request opens a new one.

```bash
"$ctl" machine connect --json '{"machine":"gpu"}'
"$ctl" machine status --json '{"machine":"gpu"}'
"$ctl" workspace list --machine gpu
"$ctl" status --summary --machine gpu
"$ctl" machine inventory
```

Confirm the owner UUID, version, resources and live query. In **Machines**, open the remote workspace and check the SSH badge. An empty catalog is valid. Cached metadata is only for discovery. Do not treat a disconnected cache as live verification. For an optional connection test, disconnect only a disposable profile. Disconnect affects other clients sharing that home.

RobotOps launches the peer over SSH with a per-session token and a private forwarded socket. Do not invoke `machine serve` directly or log its handshake. If forwarding is denied, report the policy constraint and keep local features usable. For additional options see [Machines](machines.md).

## 7. Windows browser with an SSH forward only

Use this path if local Linux execution is unavailable and an approved Linux account has completed sections 3–4. The Linux workspace is the active owner. There is no local Windows inventory. Check `Get-Command ssh.exe` in PowerShell. Choose one free port on **both** hosts. Keep the same port on both sides for the viewer's same-origin checks. Substitute the approved alias and absolute server paths.

```powershell
ssh.exe -T -o StrictHostKeyChecking=yes -o ExitOnForwardFailure=yes -L 127.0.0.1:18764:127.0.0.1:18764 gpu-lab env ROBOTOPS_HOME=/srv/robotops/state /opt/robotops/.venv/bin/robotctl view --workspace --no-open --port 18764
```

Keep the SSH session open. After startup, verify `http://127.0.0.1:18764/workspace` in the Windows browser. Confirm that a tab such as **Machines** can load its data. This is a regular viewer on the server. Its **local** label refers to the Linux host. A loopback listener on a multi-user host can be accessible to other users on that host. Use this route only where policy permits the viewer on that host. Prefer the authenticated peer in section 6 for shared servers. Close the session when finished and verify the specific viewer exited. Never run an unrestricted cleanup command.

## 8. Handoff to the next agent

For CLI work, use the absolute `.venv/bin/robotctl` and the same state environment. For stdio MCP, use that path as the command and `["mcp"]` as arguments. Run the agent in the same Linux or WSL environment, or use an approved client bridge. The Windows browser-only path does not create a local MCP service. Read [agent workflows](agent-workflows.md) before handling data.

Return a short setup report with the following fields. Keep personal paths and identifiers in the private handoff only.

```text
role | OS / architecture | Git SHA | RobotOps and Python versions
executable | state home | workspace URL and process owner
CPU selftest | MCP probe | catalog status | optional CUDA and weights checks
selected peer | owner UUID | live verification or cached-only | last sync
blocked checks and exact non-secret error | next launch command | shutdown method
```
