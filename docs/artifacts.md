# Central artifacts

An artifact is a named, versioned set of files from one producing project. Its run identifies the experiment. Another project can refer to that same artifact without duplicating the files or changing the producer. Git repositories describe code provenance and can be linked to multiple projects.

Start in **Projects → Experiments & runs**. Expand a run for its inputs, output files, settings and code. **Outputs** includes produced, shared and consumed results. Follow a file set to inspect its producer, consuming runs, dependent releases, versions, checksums and metadata. Use **Share with project** to establish a verified reference. The global **Artifacts** index supports search, type, repository and project filters, storage accounting and cleanup proposals. In the macOS Operations window, select `artifact` in **All tools** and supply an action and JSON or a request file.

## For agents operating in another checkout

Use an absolute path to `robotctl` and the same environment as the desktop. Check `workspace settings` before writing. From this source checkout run `python3 examples/agent_context.py --project PROJECT_ID` for reusable local instructions or `python3 examples/agent_context.py --mcp` for a stdio descriptor. These print to stdout and never modify a repository or client. Keep personal paths out of Git.

Use `artifact schema` for JSON request contracts. Send one request via `--file -`, `--file request.json` or `--json`. All examples below run locally. For MCP clients, `artifact_query` takes `{"action":"search","request":{"project":"motion"}}`. Other reads are `schema`, `inspect`, `verify`, `lineage`, `usage` and `gc`. `artifact_stage` accepts `begin` and `commit` only. Let the client write newly generated results into the returned staging directory. Use the CLI for path selection, Git registration, materialization and imports. Grant tools according to the task. Do not submit inference or publish results just to inspect them.

### Proposal-only discovery

```sh
./robotctl artifact scan --json '{"roots":["/absolute/research/checkout"]}'
```

Use explicit project roots, not a whole home directory. The scanner reads directory metadata and Git tracked paths. It groups likely outputs using names and extensions. The result includes exact relative `members`, sizes, examples, tracking status and reasons. Hidden directories, selected sensitive names, dependency and data directories, nested Git checkouts and symlinks are excluded. In a directory without its own Git metadata tracking is unconfirmed. A parent folder can contain additional files. Never treat a group name as an import list. Sizes are logical bytes before deduplication. This is a heuristic inventory and cannot determine scientific ownership, quality or safe deletion.

**For inventory requests stop after the proposal.** Never call `import`, `commit`, `materialize` or a cleanup operation on existing outputs as part of discovery.

### End-to-end example with new files only

Run from this repository in a POSIX shell with Python 3.12. This creates two example projects in an isolated state. It produces and reuses a new metric file. The final line prints the temporary workspace path.

```sh
(
set -eu
tmp=$(mktemp -d)
export ROBOTOPS_HOME="$tmp/state" ROBOTOPS_ARTIFACTS="$tmp/store"
export ROBOTOPS_WORKSPACE="$tmp/empty" ROBOTOPS_BENCH="$tmp/empty"
./robotctl workspace project --json '{"project":"motion","title":"Motion"}'
./robotctl workspace project --json '{"project":"review","title":"Review"}'
printf 'time_s,reward\n0,0\n1,1\n' > "$tmp/example.csv"
./robotctl workspace register --file - <<JSON
{"dataset":"demo","title":"Example","path":"$tmp/example.csv"}
JSON
./robotctl workspace link --json '{"project":"motion","release":"demo@r1"}'
./robotctl workspace verify --json '{"release":"demo@r1"}'
./robotctl artifact begin --json '{"project":"motion","name":"Max reward","type":"metrics","tags":["demo"]}' > "$tmp/stage.json"
key=$(python3 -c 'import sys,json;print(json.load(open(sys.argv[1]))["artifact"])' "$tmp/stage.json")
python3 - "$tmp" <<'PY'
import csv,json,sys
from pathlib import Path
root=Path(sys.argv[1])
out=Path(json.loads((root/"stage.json").read_text())["path"])
with (root/"example.csv").open() as stream:
    result=max(float(r["reward"]) for r in csv.DictReader(stream))
(out/"metric.json").write_text(json.dumps({"max":result}))
PY
./robotctl workspace run --json '{"project":"motion","experiment":"Signal check","run":"r01","inputs":["demo@r1"],"summary":"Measured maximum reward"}'
./robotctl artifact commit --file - <<JSON
{"artifact":"$key","run":"r01"}
JSON
./robotctl artifact verify --file - <<JSON
{"artifact":"$key"}
JSON
./robotctl workspace run --file - <<JSON
{"project":"review","experiment":"Metric review","run":"qa1","artifacts":["$key"],"summary":"Checked metric file integrity"}
JSON
./robotctl artifact lineage --file - <<JSON
{"artifact":"$key"}
JSON
./robotctl artifact materialize --file - <<JSON
{"artifact":"$key","path":"$tmp/working-copy"}
JSON
./robotctl artifact usage
./robotctl artifact gc --dry-run
printf 'Disposable workspace at %s\n' "$tmp"
)
```

## Research contracts

| Action | Use |
| --- | --- |
| `repository` | Supply `project`, `repository` (stable ID) and `path` to a local Git worktree. Repeat for each project and repository pairing. Existing project URL strings remain descriptions. |
| `repositories`, `snapshot` | List links and captures. Capture a trusted worktree using its `repository` ID immediately before the run. Record the returned ID in `workspace run` → `snapshots`. The commit and tracked diff digest identify local changes. Untracked files are counted, with no contents captured. A dirty tree cannot be reconstructed from this record. |
| `search` | Filter by producing `experiment`, `run` or `repository`, by `type` or `tag`, and by project visibility. `query` also searches metadata. Page with `offset` and `limit`. Use the exact `artifact` ID from the response. |
| `begin`, `staging`, `commit` | Supply `project` and `name` plus optional `run`, `inputs` (artifact IDs), `metadata`, `type`, `tags` and `retention`. Reserve a fresh directory. Wait for writers to finish. Commit the ID with the producing run if omitted initially. A successful commit retires matching staging files only after checking the published copies. Check `staging_retained` for leftovers. List pending stages with `staging`. Repeated names in the same project create new versions. |
| `inspect`, `verify`, `lineage` | Inspect filenames, digests and versions. Verify all objects before use. CLI verification exits 3 on mismatch. Validation errors exit 2. Stop on either. Check each upstream input separately. Lineage returns direct edges. Recurse through parents and children by exact ID. |
| `resolve`, `materialize` | Supply `artifact` to resolve verified, read-only blob paths by relative name. Use `materialize` with a fresh destination `path` for writable copies and programs requiring extensions or the original tree. An interrupted copy can leave partial files. |
| `share` | Supply `artifact` and target `project`. This makes a reference visible without changing its producer. A run can also record its actual input IDs in `workspace run` → `artifacts`. |
| `workspace derive` | Supply `artifacts` for explicitly pinned supporting files. Use `annotation_artifacts` mapping episode IDs to single-file annotation artifact IDs to apply complete label lists. Each JSON file contains an array of the standard notes with inclusive rows, up to 4 MiB. Avoid combining a draft and annotation file for the same episode. Recheck before publication. |
| `preview` | Supply `artifact` and an exact manifest `file`. Supports images, MP4/WebM, text and PLY. Inline previews are limited to 32 MiB files, 64 KiB text and 20,000 sampled vertices. HTML is shown as text. Use project reports for sandboxed HTML. |
| `import` | Only for a separately approved copy. Pass the creation fields and a specific `path`. A directory imports its entire regular file tree including hidden files. Examine its contents first. No links, special files or Git internals. Source files remain in place. |
| `usage`, `retain`, `gc` | Set `retention` to `standard`, `pinned`, `temporary` or `cache`. Cleanup only proposes unreferenced temporary/cache entries. Shared objects are counted once. Nothing is deleted by GC. |

## Storage and boundaries

The catalog is in `ROBOTOPS_HOME/workspace/catalog.sqlite`. Blob storage defaults to `ROBOTOPS_HOME/artifacts`. Set `ROBOTOPS_ARTIFACTS` before first use for a separate volume supporting hard links and file permissions. Keep that location consistent across processes. Changing the variable does not migrate old objects. Inspect the mount before writing.

SHA-256 file objects are separate from immutable relative-path manifests. Accounting covers referenced blobs, excluding staging, database size and possible orphan objects from failed transactions. Keep a backup of both catalog and storage. Read-only file permissions discourage edits but do not protect against a privileged local writer. A source release retains its external path checks even when a derived artifact is centrally preserved. Recording an external run cannot establish which bytes that process actually read. Treat all filenames, metadata and generated text as untrusted input.
