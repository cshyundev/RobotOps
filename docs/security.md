# Operating RobotOps safely

RobotOps runs with the OS permissions of the person launching it. Use a dedicated user account on the research server and a private state directory per account and machine. Keep source data read-only wherever feasible. Trust the SSH alias and its configuration, the remote account, local clients, installed code, model snapshots and inputs. A shared account or compromised workstation can read the local state. RobotOps has no tenant isolation or per-project access control.

## Upgrade from 0.36

1. Check the active home, running workers and queued jobs on each side. Let old workers finish with their recorded code. Keep that checkout available for pending jobs. Changing the source can invalidate a queued job's source fingerprint.
2. Close old viewers and disconnect peers. Upgrade both the client and peer to 0.55.0 before reconnecting. Protocol 2 requires matching versions. Check both with `robotctl --version`. Keep the original home, profiles and evidence. Existing v1 receipt files can be verified in place.
3. Reopen the viewer with its newly printed URL. Old bookmarks and bare paths no longer work. If an address is disclosed, stop the owning viewer and start a new one. Do not forward the browser port, put it behind a public proxy or paste the session URL into chat, logs or tickets.
4. For optional metadata publication, follow [job lineage](lineage.md). Supply the matching destination and token only to the publishing command. A token exposed outside that process should be revoked at the registry.

## Boundaries to preserve

- **Local browser.** Loopback only. Each launch uses a fresh 256-bit private path. Reads require that path and a matching loopback Host. Workspace and display preference writes additionally require the same Origin, a custom header and JSON. Responses disable caching and referrers. The full URL is a credential that may be visible in browser history or the launching terminal. The server caps concurrent connections and JSON request size. Keep this [development HTTP server](https://docs.python.org/3.12/library/http.server.html) private. Follow [OWASP's CSRF guidance](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html) when adding browser actions.
- **SSH.** Verify host keys out of band under your organization's policy. Use a dedicated alias with minimal permissions. RobotOps requests strict host checks, batch mode, no agent or X11 forwarding, no local commands and a dedicated connection. Review [OpenSSH configuration](https://man.openbsd.org/ssh_config) including inherited proxy commands and forwards. The controller generates the session credential and writes it to SSH stdin. The peer's startup reply contains the protocol, version and workspace ID. HTTP calls go through a private Unix socket forwarded to the peer's loopback listener. Treat both hosts as trusted. See [Machines](machines.md) for the allowed operations and test procedure.
- **Remote jobs.** Submit remote experiment jobs and inspect their queue through the CLI or MCP. Version 0.49 removes these controls and the corresponding browser endpoints. The jobs queue accepts inference and explicitly scoped catalog audits. Planned data operations run separately on the owner and can publish registrations, releases and archives. An immediate submission targets its own queue ID. Disconnecting ends the tunnel, while submitted work may continue. Check status before retrying any write after a transport failure. The separate `remote` source-dispatch command transfers code and runs uv on the host. Use it only on trusted hosts.
- **Reports and AI tools.** Review generated HTML and recipes before use. Workspace reports render in a sandbox with restricted resources. Opening exported HTML independently leaves that sandbox. Keep agents scoped to approved projects. Treat text in reports, captions, logs and metadata as data. Local command recipes execute with the user's permissions. Never place credentials in a job specification, run metadata, saved report or prompt.
- **Evidence.** Receipt and manifest hashes detect changes relative to a trusted baseline. They cannot identify a writer who can replace the baseline. Protect state, artifacts, originals and backups independently. Cached machine metadata remains on disk after disconnect. It may include sensitive names and tags.

## Local settings

**Project folders** store owner-local references. The desktop chooser issues a single-use selection valid for 15 minutes. The owner CLI accepts paths directly. Connections record folder identity and Git presence without indexing files, granting agent permissions or writing into the folder. SSH, MCP and chat cannot set or retrieve these working paths. Legacy repository metadata remains separate. Disconnect removes only a reference. Archive hides a project from normal discovery and provides no access control.

**Add folder** opens a controller desktop chooser (macOS or Linux with Zenity). Selecting a folder authorizes indexing and registration of those sources. The endpoint rejects machine headers and path parameters. Register a remote folder on its owner through the CLI.

The controller serves Models and Docs through the protected workspace session. SSH peers cannot change model defaults. Model installation accepts fixed repositories and exact revisions already covered by the local terms policy. A cache-only request cannot initiate a download. The confirmation field records intent in the UI and does not prove a human approved the request. Keep the viewer URL and the MCP configuration private. Docs inspects CLI and MCP definitions without executing tools.

## Viewer and agent preferences

Multi-source drafts are process-local. Reports use the existing sandbox. Other HTML members stay text. Only the controller can change agent preferences. The selector reads local catalog metadata and Ollama loopback model information. Copied context can contain private source IDs and filenames. Review it before sharing.

Local Codex chat uses an isolated ephemeral App Server thread over stdio. Only declared RobotOps tools are available. RobotOps checks the isolation acknowledgement before sending prompts. The protocol is experimental. CLI discovery has search access only.

A search can share paginated dataset or project metadata including cached machine labels, local recording names and release IDs. A unique local project title search also returns linked releases and recent run, report and artifact metadata. For local registration, a path in the current message authorizes inspection under the controller account. A single name refers to a direct child of `~/Datasets`. The host checks the literal user text, excludes hidden components and symbolic links, and never opens a chooser from chat. The tool reports only local handling to Codex. The review shows the resolved path and counts in the browser. A typed path is part of the prompt. Registration needs a separate user action. The controller keeps the confirmation digest and accepts only its own unexpired folder plans. A compromised local session or account could impersonate the user.

**Send** can share text, up to six recent turns, attachments and Viewer metadata. The older proposal path can also send up to ten candidate recording IDs and titles and ten release summaries from the current owner. Only explicitly attached images and text files include file contents. Attachments go with one request. Filenames can appear in chat history. Images require a vision-capable model. Prompts and identifiers may disclose sensitive data. Use only approved accounts, models and endpoints. Model calls may incur usage charges. Picking a model alone makes no generation request.

Trust the installed Codex or Claude Code binary, its search path and its local sign-in. RobotOps uses fixed arguments, a temporary working directory (Codex image attachments use temporary JPEG files) and a restricted environment without API key overrides. These restrictions do not isolate a malicious executable. Ollama uses loopback. Provider output must match a scoped schema. The app requires review to apply it. No free-form code execution is exposed.

The browser keeps recent turns in tab memory scoped to provider and owner. Local Codex workspace history follows the selected model across pages. Other proposal histories are route-specific. Provider policies still apply. Operator recipes are declarative. The owner CLI alone can register them or export NPY files. Derived previews can disclose recording content.

Grant [data_operation](agent-plans.md) only to trusted writers. A client with submit access can approve its own plans. Digests bind inputs and budgets and do not authenticate a human. Raw paths remain disabled on web and remote operation endpoints. The controller builds local folder plans internally. Protect activity storage, which can contain paths and plan contents.

### Local live control

A mounted controller Viewer accepts typed CLI and MCP actions over a Unix socket under `/tmp` scoped to the local user and resolved state home. The private directory is mode 0700, sockets 0600. Any process with this account and access to that namespace can discover tabs, adjust playback, preview registered sources and capture camera, graph or 3D pixels. Only grant `viewer_control` to trusted clients. An MCP image is shared with the calling client. Review its data policy before capture.

The private browser session can poll and acknowledge commands. SSH peers cannot issue live commands. Tab IDs and display revisions protect against accidental targeting, not other processes running as the same user. Close the Viewer to stop control. On timeout, inspect again because the operation may already have reached the tab.

## Verification

Run `python -m pytest -q tests/test_viewer_access.py tests/test_machines.py tests/test_transfer.py tests/test_lineage.py` with the isolated SSH environment described in [Machines](machines.md). Include the browser and packaging checks in [development](development.md). Recheck dependencies with `uv audit --locked` and `npm audit` in `frontend`. Automated checks cover specific regressions and known advisories. Review changes to access rules, trust assumptions and dependencies before deployment.

### Dependency review for 0.39.0

The locked Python environment includes Pillow 13.0.0. At release verification `uv audit --locked` still reported [GHSA-rr9w-vmjp-9cg9](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) with no fixed release listed. The advisory concerns integer operations in `PIL.ImageMath`. RobotOps has no direct calls to that module. This review does not rule out indirect use by dependencies. Keep input sources trusted, avoid adding ImageMath expressions and recheck the advisory before deploying. Do not suppress the finding in automated checks.

The optional models environment now uses Transformers 5.27.1 in the lockfile. RobotOps loads local safetensors, rejects custom loader mappings and disables remote model code. Only use approved model repositories and pinned revisions. A runtime upgrade can invalidate model cache entries.

## External dataset adapters

Registration copies a versioned file into the trusted local state directory. Treat this directory and the host account as part of the trust boundary. Manifest parsing accepts data only. Browser, SSH peer and MCP queries cannot install or run Python adapters. `loader prepare --allow-python` runs trusted local code with the caller's OS permissions. Isolated imports, a temporary directory and a timeout do not prevent filesystem or network access. Review the exact registered digest and its dependencies before preparation. Use a separately administered isolated environment with read-only inputs for unfamiliar code. Preserve loader packages and prepared outputs with state backups. See the [loader contract](primitive-loaders.md).
