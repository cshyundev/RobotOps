# Project artifacts

On the producing owner, use `robotctl artifact ACTION --file -` with JSON stdin or MCP `artifact_query` with `{"action":"search","request":{"project":"motion","limit":5}}`. Verify each exact ID before reuse. Preserve producer, run, input pins and Git snapshot. One repo can serve many projects and vice versa.

| Task | Route |
| --- | --- |
| Find a result | Projects → select project → Artifacts or Projects → All artifacts, or filtered `search`, then `inspect` / `verify` / `lineage` |
| New output | `artifact_stage` or CLI `begin` → write only inside returned path → close writers → `commit` with producing run. [Disposable example](artifact-example.md) |
| Inventory only | `./robotctl artifact scan --json '{"roots":["/absolute/research/checkout"]}'` then **stop** |
| Local paths, repository registration, imports, working copies | Owner CLI only. [Agent connection](agent-connect.md) |

Scan reports candidate groups, relative `members`, sizes before deduplication and Git tracking where known. Use explicit checkout roots. Hidden, sensitive, dependency, data and nested Git directories and symlinks may be omitted. Inspect exact members. Group names prove neither ownership nor safe deletion. Never move, import, publish or clean up during discovery.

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
