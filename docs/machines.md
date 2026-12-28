# Remote workspaces

RobotOps 0.41.0 lets a local viewer, script or stdio MCP client work with an installed copy on a research server. Each machine owns its recordings, release manifests, artifacts and job queue. Local inventory records point back to that owner. The same project or release ID on two machines can refer to different data.

For a fresh Linux workstation or GPU server setup, start with the [agent setup runbook](agent-setup.md).

## Set up once

1. Install the **same RobotOps version** on both sides. On a headless host use the Python 3.12 wheel in a dedicated environment or the source launcher. Run `robotctl --version` and `robotctl workspace settings` on the host. Prepare any models and register the host's datasets there. No Node.js, browser, Swift or Rust build is required for the Python peer.
2. Use an existing trusted SSH alias with verified host keys and noninteractive login. The client needs OpenSSH with local Unix socket forwarding. The host must permit TCP forwarding to its own loopback interface. Confirm the remote login can run `robotctl` without interactive shell initialization or a banner on stdout. For a virtual environment, use its absolute executable path. RobotOps does not provision keys or accept passwords.
3. On the Mac choose **Workspace → Machines → ＋ Add SSH machine**, enter a short machine ID and SSH alias, then **Connect**. For custom paths use **Operations → All tools → machine** with action `add` and the JSON below. A local command-line client can use the same request.

```sh
robotctl machine add --json '{"machine":"gpu","host":"gpu-lab","executable":"/opt/robotops/bin/robotctl","home":"/srv/robotops/state"}'
robotctl machine connect --json '{"machine":"gpu"}'
robotctl machine list
robotctl machine status --json '{"machine":"gpu"}'
robotctl view --machine gpu
```

Only `machine` and `host` are required for registration. `home` sets the remote `ROBOTOPS_HOME`. Other environment variables, including dataset discovery roots and an optional artifact store override, come from the remote process. A trusted local CLI profile can specify `ssh_config` for SSH's `-F`. Never put secrets in profile fields. Keep distinct IDs for distinct accounts and state directories. `local` is reserved.

## Browse and verify

The Machines screen shows available RAM, artifact storage, CPU and optional NVIDIA utilization and VRAM. A missing or unsupported `nvidia-smi` shows as unavailable. Refresh a machine to update its snapshot. Search across machines by project, release, run or artifact. Open the matching row for live inspection. An SSH badge identifies the destination of workspace edits. Project reports retain the browser sandbox. Rendering runs on the client. The peer decodes requested images, reads signal arrays and serves robot meshes. Large episodes can transfer a full signal sequence, and a report or mesh can be large. There is no remote GPU renderer or automatic file mirror.

```sh
robotctl machine inventory
robotctl workspace list --all-machines
robotctl artifact search --all-machines --json '{"project":"motion","type":"metrics"}'
robotctl catalog --machine gpu
robotctl workspace list --machine gpu
robotctl workspace verify --machine gpu --json '{"release":"cup@r1"}'
robotctl artifact search --machine gpu --json '{"project":"motion"}'
robotctl machine sync --json '{"machine":"gpu"}'
robotctl machine disconnect --json '{"machine":"gpu"}'
robotctl machine cache --json '{"machine":"gpu"}'
```

`inventory` combines local metadata with the last successful sync per remote. It works offline. The snapshot includes machine identity, timestamps, resources, project names, release details, project links, run IDs and artifact summaries. Raw frames, arrays, annotations, HTML, logs, SSH credentials and session tokens stay out of the snapshot. Cached results can be stale even while connected. Reconnect and verify exact inputs live before use. Sync again after edits. For a repository filter or complete metadata, search the selected machine directly.

Use `workspace schema`, `artifact schema` and `machine schema` locally for input shapes. `--machine` on workspace and artifact commands supports the viewer operations. Use catalog IDs for registration. Host filesystem paths, new output staging, imports, HTML registration and artifact materialization require the owner's own CLI. Keep all dependencies for a derived release on one owner. Cross-machine deduplication, conflict reconciliation and distributed writes are outside this protocol.

## Submit and observe

Review the target catalog first. A job can contain explicit-ID audits and inference steps using models available there. Arbitrary commands, path inspection and implicit whole-catalog audits are rejected. A minimal job file is shown below.

```yaml
title: Review Cup transfer
steps:
  - task: audit
    ids: [cup-252]
  - task: infer
    id: cup-252
    models: [flow]
    frames: [0, 1]
```

```sh
job=$(robotctl submit review.yaml --machine gpu)
robotctl status "$job" --machine gpu
robotctl logs "$job" --machine gpu --follow --lines 80
robotctl status --summary --machine gpu
```

`submit` attempts to start a detached worker for this ID only. Use `--queue-only` to leave it for the host's worker. A busy worker or missing runtime may leave a job queued. Inspect the queue and use the existing worker controls on the host. In **Machines → Job queue**, select a recent job for bounded log polling, or submit an audit or two-frame flow job. The UI and `machine submit` default to queue only. Disconnecting never cancels a job. If a response is lost, inspect the remote queue or revision before any repeat submission. The pre-existing `remote` command remains available for the separate transfer-and-collect workflow.

## Connection lifecycle

`connect` checks the version and protocol, pins a workspace UUID and synchronizes the inventory. Enabled profiles reconnect on demand. A short-lived CLI process closes its tunnel on exit. `connected` means the current client process has a live SSH child. The viewer and MCP process can reuse a tunnel. `disconnect` disables automatic connections across clients sharing this home. Other clients check the profile on use and retire idle connections on a two-second interval.

The headless peer starts under SSH on demand, binds IPv4 loopback, and exits on SSH stdin EOF. Protocol 2 sends a new credential from the client over SSH stdin. The startup reply identifies the owner and versions. The client then sends authenticated requests through a private forwarded Unix socket. Upgrade the viewer and server together using the [security guide](security.md). A new connection stays disabled until the handshake and inventory agree. The owner pin and inventory are saved in the same transaction. Do not invoke `machine serve` directly or record its output. Only registered machine profiles can be used. Keep SSH configuration, the account, both machines and local CLI clients trusted. A changed remote workspace identity is rejected. Inspect the remote home and register a different ID for a deliberate replacement. No last-known-good data is served as a live result. Interrupted reads may retry once. Writes are never replayed by the transport. Individual RPC requests are limited to 4 MiB and client responses to 256 MiB.

## Reproduce the transport test

From a development checkout with Chromium installed, use a disposable SSH test environment. No system sshd or real account is required.

```sh
lab=$(mktemp -d)
uv venv --python 3.12 "$lab/venv"
uv pip install --python "$lab/venv/bin/python" asyncssh==2.25.0
ROBOTOPS_TEST_SSH_PYTHON="$lab/venv/bin/python" .venv/bin/python -m pytest -q tests/test_machines.py
```

The test starts an isolated loopback SSH listener with temporary keys and a single permitted peer command, then connects using the system SSH client. It checks host rejection, identity pinning, data access, browser edits, stdio MCP, job survival, lost connections, cache isolation and shutdown. GPU telemetry parsing uses fixtures. Test the actual server's forwarding policy, network throughput, GPU drivers and model runtime separately.
