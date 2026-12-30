# Agent runtime proposal

**Design archive · baseline v0.51.0, `366f510`.** v0.52 ships the [local Codex workflow](agent-plans.md#codex-in-a-local-workspace). Remaining capabilities are proposals. Names below describe proposed interfaces. See [current commands](agent-plans.md) and [current trust boundaries](security.md) before operating an existing install.

## Product contract

Type a goal in the existing side panel. The agent follows evidence across datasets, releases, projects, code, tasks, reports and Viewer tabs. It can inspect, plan, act, verify and continue across several tool calls. Ask the researcher when intent is ambiguous, access is missing or a consequential decision is due. Machine, task type, paths, IDs and model selection stay out of the normal setup flow.

**Acceptance scenario.** Start with an empty local catalog and a previously unseen folder. No recording ID, manual catalog step or advance file attachment.

| User or situation | Required behavior |
| --- | --- |
| “Show current datasets” | Use the same inventory and filters as Datasets. Show source and derived labels, total, visible scope and direct links. Render pages locally. Only report zero after a successful, complete query for that scope. Mark cached and unavailable owners separately. |
| “Register egocentric_samples under local Datasets” | Resolve the local owner. Look for that exact child of the authorized Datasets root. If authorization is missing, offer one native folder grant in the thread. Continue the original request after approval. |
| Multiple matches or none | Prefer explicit location over page context. Show short location choices only for real ambiguity. For no match, report where the search ran and offer to pick another folder. Never ask for a recording ID to register an unindexed folder. |
| One match | Inspect structure with bounded reads. Detect supported loaders, missing dependencies, duplicates, estimated I/O and any excluded files. Show a compact plan from actual results. A duplicate opens the existing entry. Changed data needs a new version decision. |
| Approval | Register in place using the existing owner worker. Hash and verify sources. Publish the catalog entry and first source snapshot only on success. Return a Viewer link, actual recording count and exceptions. Refresh inventory. Never claim success from a proposal or enqueue event. |
| “Now show the first sequence and compare the two signals” | Resolve “first” against the verified result. Inspect available streams, preview on the target tab and verify its acknowledgement. Ask only if signal selection remains ambiguous. |

## Control flow

```text
Chat / scoped CLI / scoped MCP
           │ goal, references, follow-ups, cancel
           ▼
Python session controller ─── provider adapter ⇄ model and tool requests
           │                         │
           │ progress and results    ▼
           │                 Tool broker and policy
           │                  ├─ read, inspect, preview
           │                  ├─ isolated code runner → staged outputs
           │                  └─ proposed effects → review queue
           │                                      ▲
           │                             trusted human decision
           ▼                                      │
Owner service ← authorized dispatch ───────────────┘
           └─ verify → evidence, links, next step or stop
```

- **Controller** owns thread, run, active owner, tool budget and cancellation. The model chooses the next tool using the last observation. Provider runtimes with native loops use their own turn/event protocol. RobotOps drives the loop for tool-calling models without one. Never nest a second planning model by default.
- **Tool broker** validates each request against a typed registry. Each entry declares scope, data exposure, side effects, resource limits, review policy and result schema. Resolve machine and object identity on the server. Expose only relevant tool summaries, then the schema for the requested tool. No generic host command or arbitrary RPC forwarder.
- **Owner** holds actual paths, source permissions, catalog writes, GPU and storage. The controller uses local calls or existing SSH transport. The owner independently enforces grants, validates live identity and rejects unsupported operations. A cached listing is never authority to write. Keep raw data on its owner.
- **UI** renders typed events and verified result cards, including links to Viewer and separate project reports. Stream visible work such as “Inspecting folder” or “Verifying 6 files” from tool state. Keep details collapsed. Show stop, answer, permission and review controls only when applicable. Do not expose hidden reasoning or render model text as trusted controls.

### Session and recovery

A thread belongs to one RobotOps workspace and user, independent of the page. A run records the triggering request, pinned owner UUID, input references, provider, allowed disclosure and budgets. A tool call records its own ID, parent run, action, outcome and evidence reference. A task keeps its existing owner-side ID.

Use a monotonically increasing event cursor for reconnection. States are running, waiting for clarification, waiting for permission, waiting for approval, executing, verifying and terminal (succeeded, partial, failed or cancelled). Store resumable task links and minimal redacted events locally. Keep chat and attachments transient by default. Never persist full tool results, credentials or private session URLs in telemetry. Reuse [usage capture](ai-usage.md) for calls, bytes, latency, retries and outcomes per provider and tool.

Navigation supplies a new hint for the next request. Keep pending work bound to its original targets. Check Viewer tab and revision before every change. A provider change starts a separate model context. Cancel stops new calls, signals active work and reports any work already committed or still running. After a disconnect, reconcile by owner and operation ID before attempting another write.

Bound turns, wall time, returned bytes, disk and compute per run. Interrupt repeated identical calls with unchanged observations. Refresh stale evidence once before asking. Missing access, unsupported input, no match, partial inventory and service failure are distinct outcomes.

## Reuse and new interfaces

| Proposed capability | Implementation boundary |
| --- | --- |
| Inventory and lineage | Back dataset listing with `machine_browse.browse` just like the directory. Page summaries by query and scope. Preserve errors and freshness per owner. Read exact manifests and run evidence only on demand. Replace `proposal.ts` candidate guessing as the source of truth. |
| Find and inspect folders | New owner-side root registry and scoped directory handles. Search names inside granted roots only. Bind handles to session, owner, root, identity and expiry. Resolve on the owner. Never let browser or model choose an unrestricted server path. |
| Register and derive | Add an owner-side path from a verified folder handle to the existing `data_ops` plan and worker. Keep raw paths internal. Preserve web and remote path rejection. Reuse draft revision, immutable parents, retention and same-device checks. Separate permission to inspect from permission to register. |
| Analyze and visualize | Query ready operators and cached results first. Reuse `live_viewer` acknowledgements and undo. Ask separately for new downloads, expensive inference, persistent layouts or media disclosure. Keep generated HTML sandboxed in Reports. |
| Code, experiments and artifacts | Prepare a patch or isolated project checkout. Run tests in the runner. Show a diff before applying to a named repository. Use existing job and artifact services to record owner, exact inputs, code revision, outputs and verification. A project may span repositories. |

Keep CLI operations authoritative. Use the same domain services for GUI, CLI and MCP. Keep existing direct CLI commands and `assistant propose` for scripts. Add scoped session operations for starting, following, replying, cancelling and retrieving results. External Codex or Claude Code may call scoped tools directly without paying for a second model. Give the embedded runtime a dedicated restricted tool surface. Never hand it the unrestricted existing MCP configuration, a general `robotctl` executable with host credentials or an approval operation.

## Permission model

Policy is the intersection of organization restrictions, machine and project grants, this run's purpose, data exposure and resource budget. Unknown effects fail closed. A prompt, file, model response or tool output cannot expand a grant.

| Default decision | Examples |
| --- | --- |
| Automatic within granted scope | Query inventory, inspect metadata, check duplicate identity, reuse existing results, temporary reversible Viewer changes in the active target, bounded scratch work in a verified sandbox. |
| Grant access when needed | Read a new folder, attach a repository or access a new machine. Default to this task. Offer remembering one named read-only root per owner. Settings shows and revokes remembered grants. Never grant the entire home by default. |
| Review exact effects | Registration, new release, consuming a draft, permanent artifact, repository patch, job submission, costly GPU use, downloads or export. Bundle predictable related effects into one review. No blanket future write permission. |
| Separate sensitive action | Deleting a managed release uses its existing impact review and explicit target confirmation. External publication and sharing require a named destination and approved content. Disable these tools in the first milestone. |
| Denied to the agent | Modifying originals or immutable releases, reading credentials, changing access policy, self-approval, unrestricted host terminal, arbitrary SSH, disabling isolation or executing code embedded in dataset files. |

**Review protocol.** A trusted UI renders the normalized operation, machine, target, changes, inputs, visibility and estimated costs. Approvals travel over a separate authenticated user channel outside the provider and runner. Never infer an approval from free text inside an attachment, model-supplied flag or tool response. The current `op-plan` returns both plan and confirm values. Keep both inside the broker for embedded work. A matching digest alone provides no evidence of a human decision.

Bind approval to principal, task, action, owner, exact parameters, input identity, policy revision, budgets and expiry. Atomically check and consume it when reserving execution. Revalidate source identity and grants at use. If inputs change, invalidate and show the difference. Replays return the existing task status. Keep durable deduplication independent of plan expiry. Revocation immediately blocks new calls and cancels pending effects where safe.

**Data leaving the machine.** Reading a dataset locally does not authorize sending it to a provider. Configure permitted providers and metadata fields per workspace and owner. Apply disclosure rules before every model turn, including paths, error text, filenames, screenshots, attachments, generated summaries and history. Where names are sensitive, use opaque references and render labels locally. Restricted workspaces can require local-only inference with network egress blocked or disable inference entirely. Never silently switch to cloud. An inference server on loopback alone does not prove offline operation.

**Isolation.** A temporary working directory organizes files. Enforce isolation separately. Restrict provider-native shell, file, web, plugins, hooks, inherited instructions and extra MCP servers. Probe actual effective tools at startup. Disable an integration when its required restrictions cannot be established. Treat dataset metadata, READMEs, code, HTML, remote messages and tool output as untrusted.

- On the owner, validate descendants including symlinks, mount crossings and dependencies such as referenced meshes. Pin identities across discovery, review and use. Reject escapes and special files. Keep arbitrary loaders out of the inspection process.
- For generated Python, notebooks or shell use a disposable restricted VM on macOS or an unprivileged isolated worker on Linux. Provide read-only staged inputs, a private writable work area, no host sockets, SSH agent, cloud secrets or default network. Enforce runtime, process, memory, disk and accelerator limits. If unavailable, keep typed tools working and offer a patch without running it.
- Treat outputs as untrusted. Import only validated regular files within size caps. Review code or loader promotion separately. No automatic plugin installation. Delete scratch data after completion or expiry.
- RobotOps v0.51 trusts the launching OS account. A separate broker inside that same account cannot stop another unrestricted process with the same filesystem and CLI authority. For enforcement against such agents, run privileged state and execution under a separate OS identity with protected storage and authenticated IPC. Only the trusted human client can approve. Prevent direct CLI, writable database and live socket bypasses before claiming enforced mode. On shared infrastructure use individual accounts and owner-side authorization.

## Provider adapters

| Provider | Proposed integration |
| --- | --- |
| Codex | First integration. Use [App Server](https://developers.openai.com/codex/app-server/) over private stdio, provider-managed sign-in, thread events, interruption and native requests. Use a dedicated RobotOps thread and restricted tool broker. Never attach unrelated desktop threads. |
| Claude Code | Support the unmodified user-installed client with scoped MCP where permitted. For an embedded [Agent SDK](https://code.claude.com/docs/en/agent-sdk/permissions) integration use authorized API or supported cloud credentials. Follow [authentication and hosting requirements](https://code.claude.com/docs/en/legal-and-compliance). Never extract subscription tokens. |
| Ollama | Use [tool calling](https://docs.ollama.com/capabilities/tool-calling) with a controller-managed loop. Test the selected model's tool and image capabilities. A model without reliable tool support can answer questions within policy but cannot run actions. |

The controller owns decisions even when the provider offers approval callbacks. Test each connector with real authorized credentials before declaring it supported. See [OWASP agent security guidance](https://cheatsheetseries.owasp.org/cheatsheets/AI_Agent_Security_Cheat_Sheet.html).

## Implementation order and release gates

1. **Local workflow.** Codex, shared inventory, folder grants, native inspection, plan, approval, register, verify, open Viewer. Start with an unregistered folder and an empty catalog. Check more than ten datasets, duplicate names, missing permissions, unsupported formats and failed reads. Compare the listing to Datasets. Require unchanged input hashes and exactly one new entry after a duplicate click.
2. **Continuity and providers.** Follow-up across routes, cancellation, reconnect, progress, scoped CLI/MCP, Claude Code and Ollama. Test on authorized installations separately from protocol fixtures. Log tool and response costs. Verify that changing models never leaks prior content.
3. **Research tasks.** Viewer previews, combined releases, existing operators, artifacts and reports. Verify stale tabs, edited drafts, cached results, separate ZIP approval and interrupted jobs. Add remote grants only after validating owner changes, stale inventory and connection loss.
4. **Programmable work.** Isolated analysis, custom loaders, experiment patches and tests. Require denied host writes, credential access, policy changes, unapproved network and resource overrun tests on each supported platform. No unrestricted fallback.

Every milestone must reject forged, expired, mismatched or repeated approvals. Test malicious instructions in file names and documents, cross-project leakage, revoked grants and a provider attempting to call a hidden tool. Verify denied effects on disk and in the catalog. UI snapshots and mock replies alone do not establish end-to-end success.
