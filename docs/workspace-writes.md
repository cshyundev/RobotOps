# Workspace writes

Use `robotctl workspace ACTION --file -` on the owner. MCP `workspace_edit` allows `project` (title only), `draft`, `layout`, `view-save` and `derive`, via `{"action":"ACTION","request":{...}}`. Check authorization, [live inputs](agent-workflows.md) and current revisions. On conflict reread and reconcile. Never silently replace a newer revision.

## Projects

[Resolve](agent-workflows.md#find-a-project) first. Run these on the owner after a request. Working folders can overlap. Never merge projects by name.

| Intent | `robotctl project` arguments |
| --- | --- |
| Create | `create --path .` (optional `--name`) or `create --name "Arm tracking"`. MCP `workspace_edit` accepts `{"action":"project","request":{"title":"Arm tracking"}}`. |
| Connect another folder | `attach --path ../tools` from a connected folder, or add `--project "Arm tracking"` |
| Move a reference | `relink --previous OLD --path NEW --project "Arm tracking"` |
| Disconnect | `detach --path DIR --project "Arm tracking"` |
| Rename | `rename --name "Hand tracking" --project "Arm tracking"` |
| Hide or restore | `archive --project NAME`, `list --archived`, `restore --project NAME` |

These actions preserve files, recorded runs, reports and snapshots. Connection does not take a code snapshot or install agent instructions. Remote project creation takes a title on the selected owner. Connect remote folders via that host’s CLI.

## Register

- `register` takes `dataset`, `title` and either `catalog_ids` or an absolute `path`. Directories include all regular files. A file includes recognized dependencies. Keep reports and state outside sources. Save returned release ID, digest and episode keys.
- Numeric CSV needs `time_s`. TUM directories use `trajectory.tum` with optional `map.ply` and timestamped `keyframes/`. PLY alone is static. For other data see [loaders](primitive-loaders.md).
- `refresh` publishes a new source version with the current dataset version as `previous`. Preserve the old release. `resolve` returns verified local input references.

## Edit a verified episode

Start with `inspect`. Include `release` and `episode` in both writes.

| Action | Request rules |
| --- | --- |
| `draft` | Set `previous=draft.revision`. Start from `draft.notes` if present, else `annotations`. Send the **entire** list. Inclusive row bounds, overlaps allowed. `[]` clears labels, `null` discards edits. |
| `layout` | Send `name`, `tree` and `previous` (current named revision or 0 for new). Preserve `camera`, `images`, stream, chart bindings and [component styles](live-viewer.md#component-styles). `restore` reads an older layout. Save it as a new revision to apply it. `select` remembers a choice. |
| `derive` | New dataset ID for the first derived release. Pin `parents`, optional `episodes` and exact `drafts` revisions. For subsequent versions include the prior release as a parent and current version as `previous`. See [retention and storage](releases.md). |

Use unique [view IDs](live-viewer.md#view-instances) in the tree. Repeat `image`, `scene` and `signal` with numeric suffixes. Use `checks`, `notes`, `values` and `streams` once each. Each chart needs distinct raw channel and flattened axis pairs with at least one visible. Use `shared` for comparable units or `independent` for shapes. Legacy `signal` and `axis` must match the first primary series. Reward is a signal.

```json
{"charts":{"signal":{"scale":"independent","series":[{"signal":"tracking_confidence","axis":0},{"signal":"gripper_width_m","axis":0}]}}}
```

## Record results

1. Use the returned project key. Legacy `workspace project` still accepts explicit keys. `link` pins an exact release. Replacing a pin requires its previous value.
2. `run` records existing work against verified pins. Include settings, code revision, [artifacts and snapshots](artifacts.md) and measured results. Check [job evidence](lineage.md) separately. A link alone cannot establish which bytes were used.
3. `report` registers standalone UTF-8 HTML up to 16 MiB with an existing project and run IDs. Inline assets, escape text, document method, scope, evidence and exclusions. Use a fresh ID for revisions. View untrusted HTML only in the sandbox.

[Disposable end-to-end example](workspace-example.md) · [Report generator](../examples/workspace_report.py)
