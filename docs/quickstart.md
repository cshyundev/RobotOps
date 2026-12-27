# Review a CPU experiment

This exercise uses a synthetic recording and a separate local queue. Start from the repository root. Pick a fresh directory if you have already created `puck-example`. If you just followed the README, reuse that folder and skip the export.

```sh
./robotctl demo --export-project ./puck-example
```

Open the generated `README.md` to inspect the three flagged frames and the job recipe. To exercise the full process without permanently registering a recording or starting a worker on an existing queue, run the built-in check.

```sh
./robotctl selftest
```

The check creates a temporary dataset, registers it, plans and runs CPU work, verifies the outputs, and tests cache reuse. Look for `"ok": true` and the CPU providers for flow, tracking and segmentation. Its temporary files are removed on exit.

To keep the results of your own run, follow the [starter instructions](../robotops/starter.md) inside the exported folder. Read the recipe before submitting. A worker may start jobs already waiting in its queue.
