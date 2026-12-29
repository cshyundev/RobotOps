# Workspace releases

A release fixes source hashes, parent digests, selections and annotations. Projects share exact IDs. Retention, storage receipts and use dates can change independently. Source registrations are protected. **Keep original bytes available.**

For planned background work, use [Agent or data_operation](agent-plans.md). The following direct commands still run synchronously.

## From source to subset

1. Choose one owner. Verify all parents live. Keep machine, owner UUID, release ID and digest together. All sources must share one OS device identity. Separate mounts can differ. No automatic transfers.
2. Use **Datasets → Create release**, `workspace derive` or MCP `workspace_edit` with action `derive`. Set `previous` to the current dataset version when updating a derived dataset.
3. Windows are relative to each episode's first timestamp, end exclusive. Require increasing clocks and at least one selected row per episode. Nested windows preserve absolute bounds. Annotation rows are inclusive and clipped.

```sh
robotctl release create --ttl 7d --file - <<'JSON'
{"dataset":"grasp","title":"Grasp training","parents":["bench@r1","wrist@r3"],
 "window":{"start_s":30,"end_s":150}}
JSON
robotctl release list
robotctl release info grasp@r1
robotctl workspace verify --json '{"release":"grasp@r1"}'
```

Add `--machine gpu` for a registered SSH owner. [Request fields](workspace-writes.md)

## Physical storage and export

| Operation | Stored content | Lifetime |
| --- | --- | --- |
| Default | Selection metadata only | Requires original inputs |
| `materialize` / Store ZIP | Private ZIP beside first source | Managed per release. Verification still needs sources. |
| `export-copy` / Export ZIP | Independent named ZIP beside first source | User-owned. Survives deletion. |
| `export --out` | New ZIP or JSON recipe at owner-local path | User-owned. Recipe requires original inputs and catalog. |

Use the first file's containing directory or folder's parent on the same filesystem. Managed ZIPs use `.robotops-releases-<uid>` (0700), files 0600. No crossing mount roots or overwriting files. For read-only parents use a virtual release and owner CLI export. Browser and SSH RPC reject arbitrary output paths.

```sh
robotctl release materialize grasp@r1
robotctl release export grasp@r1 --out ./grasp.zip
robotctl release export grasp@r1 --format recipe --out ./grasp.json
robotctl release export-copy grasp@r1 --machine gpu
```

A ZIP contains `manifest.json` and normalized episode data under relative member names. Read arrays with `numpy.load(file, allow_pickle=False)`. The `t` member preserves the episode clock. Signal and path dictionaries map names to NPY members. Typed streams use a per-row `lookup` with -1 for gaps, optional counts and face indices, and numeric or Unicode NPY values. Video frames are decoded to PNGs and indexed by row. Typed image streams preserve array values. Scene point clouds use the viewer sample. Treat the archive as data for analysis. It does not include raw containers, audio, robot assets, external artifacts or a full workspace backup. Decoded images can take more space than compressed video. Export only the window you need. Large exports are synchronous and serialize workspace edits.

## Retention and reminders

- **Settings → Release defaults** applies to new derived releases. Initial idle limits are 30 days for GUI/CLI, 7 for MCP. Existing protected releases stay pinned.
- `--ttl` overrides the default. `7d` slides, `YYYY-MM-DD` expires at UTC day end, `forever` pins. `extend` adds days to the later of now or deadline. `set` can unpin. Change policy only with approval.
- Views, sampling, resolving, run registration, ZIP creation/export and explicit use refresh idle limits. Listing, inspection, verification and recipe downloads do not.
- Alerts cover deadlines within three days, expiry, storage warnings and interrupted deletions. Read status is per owner. [Mac reminders](../macos/README.md#release-notifications)

```sh
robotctl release defaults
robotctl notifications list
robotctl notifications mark-read --ids EVENT_ID
robotctl release cleanup --dry-run
```

For authorized changes choose one of `release pin ID`, `release extend ID --days 30`, `release set ID --ttl 30d` or `release use ID`. Owner defaults use `release set-defaults --days 30 --agent-days 7`.

## Deletion requires review

Expiration never removes files. Cleanup only lists expired versions, ordered by oldest use or creation, then by managed size. It reports blockers and excludes blocked bytes from the total. Managed bytes count ZIP file lengths, so actual free space can differ. The original datasets, artifacts and independent exports are outside cleanup.

1. Use `robotctl release delete-plan grasp@r1` or **Manage → Review deletion**. Check the owner, digest, bytes and project links. A live child, a protected source, a pinned release, or an unfinished or unreadable job linked through a run prevents deletion. Pin inputs for external tools or jobs that RobotOps cannot observe.
2. Obtain explicit approval for that exact plan. In the GUI type the exact ID. In the CLI use `robotctl release delete grasp@r1 --confirm grasp@r1 --token REVIEWED_TOKEN`. A changed plan requires fresh review. Only the verified private ZIP can be unlinked. Ownership, directory and file identities, link count, size, modification time, SHA-256 and embedded receipt must agree. The operation never removes a directory.
3. The live project links shown in the plan are removed. Run digests, metadata, annotation content and the recipe remain for history. Deletion is not secure erasure. If interrupted, inspect **Deleted** and re-run the review for that same version. Never remove an unfamiliar file to force a retry.
4. Use `robotctl release list --deleted`. To recreate, use `robotctl release recreate grasp@r1 --previous 1` with the current dataset version from `release info`. Recreating verifies the pinned parents and artifacts and allocates a new version. It cannot recover missing input bytes. Recreate needed children before deleting their parents.

For agent permissions and remote use, see [agent workflows](agent-workflows.md).
