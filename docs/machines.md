# Remote workspaces

Match RobotOps versions and preferably Git revisions. [Install Linux](agent-setup.md) on each host. Each owns its recordings, jobs, artifacts and releases. Identify objects by machine, owner UUID and exact ID.

## Set up once

Verify the trusted alias from the controller. Substitute the approved executable and home. Keep keys, passwords and handshake output private.

```bash
ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes gpu-lab /opt/robotops/.venv/bin/robotctl --version
ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes gpu-lab env ROBOTOPS_HOME=/srv/robotops/state /opt/robotops/.venv/bin/robotctl workspace settings
robotctl machine list
```

Require verified host keys, noninteractive OpenSSH login, clean stdout, local Unix socket forwarding and remote TCP forwarding to loopback. Never relax SSH policy. Use the owner's absolute executable and home. Other overrides must already be in the server environment.

Register **only** if the ID is unused. For existing profiles check host and owner, then use `robotctl machine sync --json '{"machine":"gpu"}'`. `local` is reserved. Only `machine` and `host` are required. Trusted local CLI profiles can set `ssh_config` for `-F`. In the UI use **Machines → ＋ Add SSH machine**.

```sh
robotctl machine add --json '{"machine":"gpu","host":"gpu-lab","executable":"/opt/robotops/.venv/bin/robotctl","home":"/srv/robotops/state"}'
robotctl machine connect --json '{"machine":"gpu"}'
robotctl machine status --json '{"machine":"gpu"}'
robotctl view --machine gpu
```

## Browse and verify

Check the SSH badge before edits. The peer decodes frames, serves signals and meshes. The client renders. Full signal arrays and reports may be large. Inventory caches resource and object summaries. Use live queries for complete metadata or repository filters. Never rely on cache for verification.

```sh
robotctl machine inventory
robotctl workspace list --all-machines
robotctl artifact search --all-machines --json '{"project":"motion","type":"metrics"}'
robotctl catalog --machine gpu
robotctl workspace list --machine gpu
robotctl workspace verify --machine gpu --json '{"release":"cup@r1"}'
robotctl artifact search --machine gpu --json '{"project":"motion"}'
robotctl machine sync --json '{"machine":"gpu"}'
robotctl machine cache --json '{"machine":"gpu"}'
```

MCP `machine_query` takes `{"action":"query","machine":"gpu","group":"workspace","operation":"verify","request":{"release":"cup@r1"}}`. Require `match`. Use group `artifact` for `search`, `verify` or `lineage`. For remote drafts use the CLI with `--machine` and the current revision. Keep file paths, staging, imports, HTML registration and materialization on the owner's CLI. Derive only on one owner and volume.

## Submit and observe

Review the target catalog first. Save the example as `review.yaml` with approved IDs before submission. A job can contain explicit-ID audits and inference steps using models available there. Arbitrary commands, path inspection and implicit whole-catalog audits are rejected. A minimal job file is shown below.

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

- Only submit requested work. `submit` attempts a detached worker for this ID. `--queue-only` leaves execution to a worker. A busy worker or missing runtime can leave the job queued.
- Mac, `machine submit` and MCP `machine_submit` default to queue only. MCP example `{"machine":"gpu","queue_only":true,"spec":{"steps":[{"task":"audit","ids":["cup-252"]}]}}`.
- Observe with `machine_query` action `jobs` or `logs`, `machine` and `request` containing `id`. Bound logs with `lines`. Check the queue before retry. Disconnect never cancels jobs.
- The legacy `remote` command transfers files. Obtain separate authorization.

## Connection lifecycle

| Event | Behavior |
| --- | --- |
| Connect | Pin UUID and sync inventory atomically. On a changed owner stop and check home. Use a new ID for deliberate replacements. |
| Transport | SSH starts the loopback peer. Protocol 2 delivers a session credential over SSH stdin. The private forwarded socket carries authenticated requests. Never invoke `machine serve` directly or log handshakes. [Security](security.md) |
| Reconnect | Enabled profiles reconnect on demand. CLI exits close their tunnel. Viewer and MCP can reuse theirs. `connected` is per process. |
| Disconnect | Disables reconnect for all clients sharing that home. Peers stop on stdin EOF. |
| Interruption | Reads can retry once. Writes are never replayed. Inspect revisions before retrying. Request limit 4 MiB, response limit 256 MiB. |

## Reproduce the transport test

From a development checkout with Chromium installed, use a disposable SSH test environment. No system sshd or real account is required.

```sh
lab=$(mktemp -d)
uv venv --python 3.12 "$lab/venv"
uv pip install --python "$lab/venv/bin/python" asyncssh==2.25.0
ROBOTOPS_TEST_SSH_PYTHON="$lab/venv/bin/python" .venv/bin/python -m pytest -q tests/test_machines.py
```

The test starts an isolated loopback SSH listener with temporary keys and a single permitted peer command, then connects using the system SSH client. It checks host rejection, identity pinning, data access, browser edits, stdio MCP, job survival, lost connections, cache isolation and shutdown. GPU telemetry parsing uses fixtures. Test the actual server's forwarding policy, network throughput, GPU drivers and model runtime separately.
