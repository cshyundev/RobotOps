# Workspace releases

A release belongs to one workspace. Multiple projects may link the same exact version. Registering a source creates a protected snapshot. Deriving a release pins parent digests, selected episodes, optional annotations and row bounds. TTL, storage receipts and use dates live outside that immutable content.

## From source to subset

In **Datasets**, choose the machine first. Open a recording in Viewer or choose **Create release**. Select the exact inputs. A time window applies to every selected recording, in seconds relative to its first timestamp. The end is exclusive. Each recording needs a strictly increasing time axis and at least one selected row. Nested windows retain absolute row bounds. Annotations use inclusive row indices and are clipped to the new range.

The CLI accepts the same request as `workspace derive`. Replace the sample references with verified IDs from `workspace list`. Supply the current version number in `previous` when publishing a new version of a derived dataset.

```sh
robotctl release create --ttl 7d --file - <<'JSON'
{"dataset":"grasp","title":"Grasp training","parents":["bench@r1","wrist@r3"],
 "window":{"start_s":30,"end_s":150}}
JSON
robotctl release list
robotctl release info grasp@r1
robotctl workspace verify --json '{"release":"grasp@r1"}'
```

Add `--machine gpu` to execute on the registered SSH owner. Keep the profile, workspace UUID, reference and digest together. One request can only address one workspace. Mixed source filesystems are rejected using the device identity reported by the OS. Multiple mounts of the same physical volume can have different device IDs. A local disk and a NAS mounted on the same computer generally count as different locations. No automatic transfers occur.

## Physical storage and export

By default only metadata is created. Source files and referenced artifacts remain necessary for verification and Viewer. The optional **Store ZIP** action writes a private, independently owned file beside the first registered source on its filesystem, in `.robotops-releases-<uid>` with directory mode 0700 and file mode 0600. A folder source uses its parent directory. File sources use the containing directory. Choose a subdirectory of a mount as the input. RobotOps refuses to cross a mount boundary to write beside its root. Shared storage must support private user directories. If the parent is read-only, use a virtual release and export to an approved destination. A private ZIP never replaces source verification.

```sh
robotctl release materialize grasp@r1
robotctl release export grasp@r1 --out ./grasp.zip
robotctl release export grasp@r1 --format recipe --out ./grasp.json
robotctl release export-copy grasp@r1 --machine gpu
```

**Export ZIP** and `export-copy` create a separately named file beside the first source. The filename and checksum are returned. For another destination run `export --out` directly on the owner. Web and SSH RPC do not accept arbitrary output paths. Existing files are never overwritten. Exported copies belong to the user and are never cleaned up by a release deletion. **Recipe** saves the pinned selection and annotations as JSON. It needs the owner's catalog and original inputs to reproduce the release.

A ZIP contains `manifest.json` and normalized episode data under relative member names. Read arrays with `numpy.load(file, allow_pickle=False)`. The `t` member preserves the episode clock. Signal and path dictionaries map names to NPY members. Typed streams use a per-row `lookup` with -1 for gaps, optional counts and face indices, and numeric or Unicode NPY values. Video frames are decoded to PNGs and indexed by row. Typed image streams preserve array values. Scene point clouds use the viewer sample. Treat the archive as data for analysis. It does not include raw containers, audio, robot assets, external artifacts or a full workspace backup. Decoded images can take more space than compressed video. Export only the window you need. Large exports are synchronous and serialize workspace edits.

## Retention and reminders

**Settings → Release defaults** configures new releases on the selected owner. The starting policy is 30 idle days for GUI and CLI, and 7 for MCP. Existing releases remain pinned. An explicit `--ttl` overrides the default. Use `7d` for a sliding period, `YYYY-MM-DD` for a fixed end of day in UTC, or `forever` to pin. Viewing an episode, reading samples, resolving inputs, registering a run, storing or exporting a ZIP and explicit use refresh idle periods. Listing, inspecting, verifying and downloading the recipe leave them unchanged. Extension adds a fixed number of days to the later of now and the deadline. Use `set` to restore a sliding period or unpin.

```sh
robotctl release defaults
robotctl release set-defaults --days 30 --agent-days 7
robotctl release pin grasp@r1
robotctl release set grasp@r1 --ttl 30d
robotctl release extend grasp@r1 --days 30
robotctl release use grasp@r1
robotctl notifications list
robotctl notifications mark-read --ids EVENT_ID
robotctl release cleanup --dry-run
```

Alerts group upcoming deadlines within three days, expired releases, storage warnings and interrupted deletions. Read status is per workspace. The Mac app also offers opt-in **RobotOps → Local Release Notifications** while Workspace runs. It checks the local owner on launch and every 15 minutes. Remote alerts are visible on their respective workspace pages.

## Deletion requires review

Expiration never removes files. Cleanup only lists expired versions, ordered by oldest use or creation, then by managed size. It reports blockers and excludes blocked bytes from the total. Managed bytes count ZIP file lengths, so actual free space can differ. The original datasets, artifacts and independent exports are outside cleanup.

1. Use `robotctl release delete-plan grasp@r1` or **Manage → Review deletion**. Check the owner, digest, bytes and project links. A live child, a protected source, a pinned release, or an unfinished or unreadable job linked through a run prevents deletion. Pin inputs for external tools or jobs that RobotOps cannot observe.
2. Obtain explicit approval for that exact plan. In the GUI type the exact ID. In the CLI use `robotctl release delete grasp@r1 --confirm grasp@r1 --token REVIEWED_TOKEN`. A changed plan requires fresh review. Only the verified private ZIP can be unlinked. Ownership, directory and file identities, link count, size, modification time, SHA-256 and embedded receipt must agree. The operation never removes a directory.
3. The live project links shown in the plan are removed. Run digests, metadata, annotation content and the recipe remain for history. Deletion is not secure erasure. If interrupted, inspect **Deleted** and re-run the review for that same version. Never remove an unfamiliar file to force a retry.
4. Use `robotctl release list --deleted`. To recreate, use `robotctl release recreate grasp@r1 --previous 1` with the current dataset version from `release info`. Recreating verifies the pinned parents and artifacts and allocates a new version. It cannot recover missing input bytes. Recreate needed children before deleting their parents.

For agent permissions and remote use, see [agent workflows](agent-workflows.md).
