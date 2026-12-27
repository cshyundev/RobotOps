# Review a CPU experiment

This exercise uses a synthetic recording and a separate local queue. Start from the repository root. Pick a fresh directory if you have already created `puck-example`. If you just followed the README, reuse that folder and skip the export.

```sh
./robotctl selftest --export-project ./puck-example
```

Open the generated `README.md` to inspect the three flagged frames and the job recipe. To exercise the full process without permanently registering a recording or starting a worker on an existing queue, run the built-in check.

```sh
./robotctl selftest
```

The check creates a temporary dataset, registers it, plans and runs CPU work, verifies the outputs, and tests cache reuse. Look for `"ok": true` and the CPU providers for flow, tracking and segmentation. Its temporary files are removed on exit.

## Keep a report

Review the two steps in `puck-example/job.yaml`. Run this block as a unit to isolate the worker from any existing queue. Each run creates a new directory under `puck-example`. The environment settings expire when the block ends.

```sh
(
  set -eu
  ctl=./robotctl
  project="$PWD/puck-example"
  run=$(mktemp -d "$project/run.XXXXXXXX")
  export ROBOTOPS_HOME="$run/state"
  export ROBOTOPS_WORKSPACE="$run/empty"
  export ROBOTOPS_BENCH="$run/empty"
  export ROBOTOPS_REPORTS="$run/reports"
  export ROBOTOPS_MODELS=0
  "$ctl" add puck "$project/puck.npz"
  "$ctl" verify --signals "$project/signals"
  "$ctl" audit "$ROBOTOPS_REPORTS/Validation" --ids puck --json
  "$ctl" issues --id puck --sources
  "$ctl" plan "$project/job.yaml"
  id=$("$ctl" submit "$project/job.yaml" --queue-only)
  "$ctl" worker
  "$ctl" wait "$id" --timeout 0
  "$ctl" verify "$id" --inputs --sources
  "$ctl" export-job "$id" "$run/result"
  "$ctl" verify --folder "$run/result"
  printf '\n%s\n' "$run/result/index.html"
)
```

Open the printed `result/index.html` path. Look for one tracking confidence warning at frames 57–59. The second step shows optical flow, tracked points and a mask for those frames. Its bounding box and hints are specific to the example camera.

To adapt this recipe, register a new ID, update both steps and choose frames and regions from the new video. Review the plan before submitting. The exported folder can be verified separately. Comparing against the originals requires the source recordings.
