# RobotOps installation and first launch for agents

Use this runbook for an initial installation, a first launch, or a restart of RobotOps 0.41.0. This runbook covers Linux workstations and Linux GPU servers. Windows setup is deferred. For macOS, use the [desktop guide](../macos/README.md). Use the same Git revision on all hosts when possible. Before updating existing installations, read the [upgrade procedure](security.md#upgrade-from-036).

## 1. Identify the role before installing

| Host | Execution environment | UI | Default install |
| --- | --- | --- | --- |
| Linux workstation | Local Bash and OpenSSH | Local browser | Base |
| Linux GPU server | Noninteractive Linux SSH account | Headless peer started on demand | Base for viewing, optional models for neural jobs |

Run sections 2 and 3 on each Linux host. On the server, go directly to section 6 after validation. On the workstation, start the viewer in section 4 and use section 5 only if a remote server is needed.

Collect the intended role, approved repository URL or existing checkout, trusted SSH alias, Python environment policy, and any existing state or dataset locations from the task or deployment environment. Use placeholders below only after resolving them. Never infer an SSH destination from an unrelated Git remote. Skip the remote steps for a local-only installation.

- Work as the intended user. Keep the repository, per-user state and recordings in separate directories. Never share one SQLite database between hosts. Keep an existing state location stable.
- Respect company policy for software distribution, package mirrors, SSH and dataset access. Do not change firewall, VPN, SSH host verification or OS security settings. No public listener, phone access, persistent service or external upload is needed.
- Use approved Git, uv, Python 3.12 and OpenSSH installations. The Python wheel and committed viewer assets work without Node.js, Swift or a Rust toolchain. Rust is optional. Stop and report the missing prerequisite if company controls prevent installation. Keep credentials out of command arguments, logs and Git.
- Preserve existing changes and jobs. Never run a general worker, submit an experiment, publish a release, import artifacts or download weights as part of setup. The CPU self-test creates its own disposable queue.

## 2. Install RobotOps on Linux

Use Bash. Start in the existing checkout if present. Confirm `pyproject.toml` declares `robotops-local` and the checkout contains `robotops/cli.py`. Job lineage is built into RobotOps. No additional repository or SDK is required.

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

Require `RobotOps 0.41.0` on each side for this release. If a newer revision was supplied, follow its setup guide. Check the reported paths before opening a viewer. Preserve any deployment overrides for `ROBOTOPS_WORKSPACE` and `ROBOTOPS_BENCH` (discovery roots), `ROBOTOPS_REPORTS` and `ROBOTOPS_ARTIFACTS`. Only `ROBOTOPS_HOME` can be set directly by a registered peer profile. Other remote overrides must be present in the noninteractive server environment. Use a pre-approved fixed launcher if necessary. Never use a dataset folder as state.

## 3. First-run validation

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

Report any missing driver, runtime, allocation or model snapshots. Do not change drivers, install unpinned Torch packages or claim inference readiness from the device probe. For a headless server, record the absolute `ctl` and home paths for the workstation in the handoff. The workstation starts the peer on demand over SSH.

## 4. Start the viewer on the Linux workstation

Use a supervised terminal or an agent-managed long-running process. Keep the PID and read the private launch URL without persisting stdout. Use port 0 to avoid occupying another application's port.

```bash
"$ctl" view --workspace --no-open --port 0
```

Open the complete printed loopback URL in the workstation browser. The random path is a session credential. Keep it private and out of logs, shared prompts and issue reports. In a second Bash shell, paste it at the hidden prompt to check the server. The initial view can legitimately contain zero datasets.

```bash
read -rs -p 'Private loopback URL: ' ROBOTOPS_URL
printf 'url = "%s"\n' "$ROBOTOPS_URL" | curl --disable --noproxy '*' --silent --show-error --fail --config - | grep -F 'workspace.js' >/dev/null
unset ROBOTOPS_URL
```

Verify that **Datasets** and **Machines** open. Leave the requested viewer alive. On restart reuse the same home and executable, inspect any existing viewer before creating another, and open its current private URL locally. To stop, use Ctrl+C in the owning terminal or terminate only the viewer PID started by this session.

## 5. Connect the workstation to the Linux GPU server

Use the client's **existing trusted SSH alias**. Check login, host key, noninteractive PATH and the exact absolute executable using the approved SSH client. For example, replace `gpu-lab` and the paths below with the verified values. Both the client and the remote command must report 0.41.0.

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

## 6. Handoff to the next agent

For CLI work, use the absolute `.venv/bin/robotctl` and the same state environment. For stdio MCP, use that path as the command and `["mcp"]` as arguments. Run the agent in the same Linux environment as the CLI. Read [agent workflows](agent-workflows.md) before handling data.

Return a short setup report with the following fields. Keep personal paths and identifiers in the private handoff only.

```text
role | OS / architecture | Git SHA | RobotOps and Python versions
executable | state home | viewer port and process owner (omit session path)
CPU selftest | MCP probe | catalog status | optional CUDA and weights checks
selected peer | owner UUID | live verification or cached-only | last sync
blocked checks and exact non-secret error | next launch command | shutdown method
```
