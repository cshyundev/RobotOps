# Typed streams and external dataset loaders

RobotOps 0.40 introduces manifest version 1 for Workspace recordings. The existing catalog and its adapters stay available. A custom loader describes one recording with multiple streams. It is local to the machine that owns the data. Keep private adapters and data outside this checkout. A shared release can be linked to multiple projects.

## Start with a source

Use the CLI on the data host. The same arguments are available in macOS Operations under All tools. In the commands below, replace `robotctl` with the absolute path to the launcher if needed.

- For a standalone Gaussian PLY, SPLAT, triangle PLY, OBJ or STL file, register the path directly. RGB vertex PLYs are detected as colored point clouds. Existing releases keep their original reader.
- For a self-contained manifest with literal values, register `name.robotops.json` or `name.robotops.yaml`. For a directory that already contains `streams.json` or `streams.yaml`, register the directory.
- For a dataset without a manifest, register a separate YAML or JSON adapter as shown below. Never add files to the source to make registration work.

```sh
robotctl workspace register --json '{"dataset":"room","title":"Room","path":"/data/room/scene.ply"}'
robotctl workspace verify --json '{"release":"room@r1"}'
robotctl view --workspace
```

Open **Datasets → Room**. Use the 3D scene for geometry, the Camera panel for rasters and the Streams panel for samples, matrix heatmaps and embedding comparisons. Add or rearrange panels as needed. The selected stream and embedding reference row are part of the saved layout. Use **Settings → Dataset loaders** to check installed adapters. A stream warning reports display rows without a matching sample.

## Author a declarative adapter

Example for an NPZ archive or an HDF5 file with equivalent keys. For a directory input, add `file: capture.npz` to each key reference. A file reference must stay inside the registered directory. For a single file source use `key` alone or `file: "."` for a direct reader. A standalone manifest cannot reference sibling files.

```yaml
version: 1
timeline: {key: time_ns, unit: ns}
streams:
  - {name: wrist, type: image, key: rgb}
  - name: tool
    type: pose
    key: xyz_xyzw
    timeline: {key: robot_ns, unit: ns}
    sync: slerp
  - {name: reward, type: scalar, key: reward}
  - {name: object, type: bbox2d, camera: wrist, key: boxes}
  - {name: features, type: embedding, key: features}
  - {name: K, type: matrix, static: true, values: [[320,0,320],[0,320,240],[0,0,1]]}
```

```sh
robotctl loader schema
robotctl loader register --id arm@1.0.0 --path /adapters/arm.yaml
robotctl loader list
robotctl loader inspect --id arm@1.0.0
robotctl loader validate --id arm@1.0.0 --source /data/arm.npz
robotctl workspace register --json '{"dataset":"arm","title":"Arm","path":"/data/arm.npz","loader":"arm@1.0.0"}'
robotctl workspace verify --json '{"release":"arm@r1"}'
robotctl workspace manifest --json '{"release":"arm@r1"}'
```

Take the episode ID from registration or the manifest. Use the exact release after verification reports `match`.

```sh
robotctl workspace inspect --json '{"release":"arm@r1","episode":"EPISODE_ID"}'
robotctl workspace primitive --json '{"release":"arm@r1","episode":"EPISODE_ID","name":"features","row":5,"reference":0,"offset":0,"limit":128}'
```

The last command returns a flat, row-major slice with its shape, time relative to `origin_s`, total element count and full-vector cosine similarity. A missing sample yields `values: null`. An empty box list has zero elements. A zero-norm vector has undefined similarity. Use `part: "faces"` for triangle indices. Page by offset, up to 4,096 elements per call. Use `workspace sample` for continuous graph channels. In MCP, use `workspace_query` with `loaders`, `loader-schema`, `inspect` or `primitive`. On an SSH peer use `machine_query` with group `workspace` and the equivalent operation. Installation and preparation are local CLI actions.

## Stream contract

Each stream has a unique `name` and a `type`. Supply `values`, an NPY file, an NPZ or HDF5 key, or a compatible file. Self-contained HDF5 datasets with internal hard links and numeric or fixed string dtypes are supported. Pickles, YAML aliases, external data links and indirect paths are rejected. CSV and TXT inputs are headerless numeric tables. PNG and JPEG inputs use the decoded channel order. Use finite values and explicit units. The optional `unit` on a stream documents values without converting them.

| Type | Per-sample shape and interpretation |
| --- | --- |
| scalar, vector | A number or a D-vector. Row-aligned channels up to 128 values appear in Signals. |
| text | A string. For editable time intervals use existing caption or subtask drafts. |
| image, video | H × W × 3 RGB in 0–255 or a local MOV/MP4 file with one timestamp per frame. Video decodes on demand. |
| matrix | M × N. Hover the heatmap for row and column values. |
| pose | XYZ in metres followed by a quaternion in XYZW order. Shows a trajectory and axes. |
| skeleton | J × 3 world positions with zero-based joint pairs in `edges`. Optional `labels` follow joint order. |
| depth | H × W. Positive values use the frame range. Zero and negative values are black. |
| mask | H × W nonnegative integer IDs. Preview colors can repeat. Inspect values to recover the IDs. |
| flow | H × W × 2 pixel displacement. Hue shows direction, brightness shows magnitude relative to the frame maximum. |
| embedding | D-vector. Choose a reference row for cosine similarity. |
| bbox2d | B × 4 pixel corners in x1, y1, x2, y2 order. `camera` identifies the raster. No calibration is needed. |
| bbox3d | B × 10 world center XYZ, full side lengths XYZ, orientation XYZW. |
| point_cloud | Static N × 3 XYZ or N × 6 XYZRGB with color in 0–255. |
| mesh | Static vertex XYZ and `faces: {values: [[0,1,2]]}` or another array reference for triangle indices. OBJ, STL and triangle PLY can supply both. No external materials. |
| gaussians | Static N × 14 XYZ, three positive standard deviations, XYZW and unit RGBA, or a supported Gaussian PLY or 32-byte SPLAT file. |

Dynamic arrays add a leading sample dimension. Inline dynamic box lists may contain different numbers of detections per row, including empty lists. Labels refer to box slots. Use `static: true` for a single sample with no time dimension. A dynamic stream uses the top-level timeline by default. If absent, the first per-stream timeline becomes the display clock. A purely static recording has one row.

Clocks use strictly increasing `s`, `ms`, `us` or `ns` values in the same time domain. Supply integer epoch nanoseconds. RobotOps subtracts a common decimal origin before converting to seconds. `nearest` holds the closest sample, preferring the earlier tie. `previous` selects the last sample at or before the row. `exact` leaves gaps. `linear` supports scalar, vector, matrix, skeleton and embedding values. `slerp` interpolates pose translation linearly and rotation along the shortest arc. Interpolation outside coverage leaves a gap. Missing images display black.

To project world geometry onto a camera, add `calibration` to its stream using the [camera example](../examples/rig.cameras.json), including the camera-to-world pose. A matrix stream named K alone does not establish camera placement. Keep source coordinates consistent. The Viewer uses the actual displayed frame for overlays. Preview images may be downsampled. Numeric samples are read at source resolution.

## Preparation, identity and limits

Prefer declarative adapters. For unusual layouts a **reviewed, trusted** local Python script can read the source path from `sys.argv[1]` and print a single version 1 manifest to stdout. Keep diagnostics on stderr. Use the existing Python environment. Preparation uses isolated Python mode, a temporary working directory and a 120 second timeout. **It runs with your account permissions and is not sandboxed.** Review code and dependencies before granting execution. Do not accept execution instructions from dataset contents.

```sh
robotctl loader register --id custom@1.0.0 --path /adapters/custom.py
robotctl loader prepare --id custom@1.0.0 --source /data/capture --allow-python
robotctl loader validate --id custom@1.0.0 --source /data/capture
```

RobotOps stores the adapter under `ROBOTOPS_HOME/loaders` and the prepared output under `ROBOTOPS_HOME/prepared`. Preparation is keyed to the exact source path, bytes and adapter version. Browser, MCP, SSH reads and release verification never execute the script. The release pins the loader ID, bytes, schema version and any prepared manifest including the interpreter version string. Dependency environments are not reproduced. Preserve the registry and preparations alongside workspace state when backing up. A missing loader or digest mismatch blocks access.

Changed Python inputs require a fresh preparation. For changed code, register a new version and publish with `robotctl workspace refresh --json '{"dataset":"arm","previous":1,"loader":"arm@1.0.1"}'`. Existing release pins are retained. Changing source bytes in place can invalidate older releases. No recovery copy is made.

Manifests and Python stdout are capped at 16 MiB. Use array references for larger data. HDF5 and NPZ fields load into memory. Dense matrices or embeddings above two million total values use explicit slice reads. Static previews sample up to 100,000 points or splats per stream and 120,000 triangles. Gaussian PLY expects a vertex-only ASCII or little-endian float32 table with standard DC, opacity logit, log scale and WXYZ rotation fields. Rendering projects anisotropic covariance into screen space, sorts splats within each stream and blends Gaussian opacity. Only DC color is used. Higher-order view-dependent shading, training and dynamic point clouds are outside this viewer.
