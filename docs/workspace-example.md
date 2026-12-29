# Workspace example

From the RobotOps root in a fresh test state, use Python 3.12. All data and records here are disposable. Run the block in a subshell to leave the caller’s environment unchanged.

```sh
(
set -eu
scratch=$(mktemp -d)
export ROBOTOPS_ARTIFACTS="$scratch/artifacts" ROBOTOPS_MODELS=0
export ROBOTOPS_HOME="$scratch/home" ROBOTOPS_REPORTS="$scratch/reports"
export ROBOTOPS_WORKSPACE="$scratch/empty" ROBOTOPS_BENCH="$scratch/empty"
./robotctl selftest --export-project "$scratch/demo" >/dev/null
./robotctl add puck "$scratch/demo/puck.npz" >/dev/null
./robotctl workspace register --json '{"dataset":"puck","title":"Puck demo","catalog_ids":["puck"]}' > "$scratch/new.json"
ep=$(python3 -c 'import json,sys;print(next(iter(json.load(open(sys.argv[1]))["episodes"])))' "$scratch/new.json")
./robotctl workspace verify --json '{"release":"puck@r1"}'
./robotctl workspace inspect --file - <<JSON
{"release":"puck@r1","episode":"$ep"}
JSON
./robotctl workspace sample --file - <<JSON
{"release":"puck@r1","episode":"$ep","start":57,"count":3,"channels":["tracking_confidence"]}
JSON
./robotctl workspace layout --file - <<JSON
{"release":"puck@r1","episode":"$ep","name":"Confidence QA","author":"agent","previous":0,"tree":{"direction":"x","ratio":0.62,"first":"image","second":{"direction":"y","ratio":0.55,"first":"signal","second":"notes"}}}
JSON
./robotctl workspace draft --file - <<JSON
{"release":"puck@r1","episode":"$ep","previous":0,"notes":[{"type":"caption","start":57,"end":59,"text":"Review the synthetic confidence drop","author":"agent"}]}
JSON
./robotctl workspace derive --file - <<JSON
{"dataset":"review","title":"Puck review","parents":["puck@r1"],"drafts":{"$ep":1}}
JSON
./robotctl workspace project --json '{"project":"motion","title":"Motion quality"}'
./robotctl workspace link --json '{"project":"motion","release":"review@r1"}'
./robotctl workspace verify --json '{"release":"review@r1"}'
./robotctl workspace sample --file - <<JSON
{"release":"review@r1","episode":"$ep","start":57,"count":3,"channels":["tracking_confidence"]}
JSON
./robotctl workspace run --json '{"project":"motion","experiment":"Frame review","run":"read1","inputs":["review@r1"],"settings":{"rows":[57,58,59]},"summary":"Read three demo rows","code":"robotctl workspace sample"}'
python3 examples/workspace_report.py motion read1 --out "$scratch/evidence.html"
./robotctl workspace report --file - <<JSON
{"project":"motion","report":"first","title":"Frame review","runs":["read1"],"method":"Registered inputs and SHA-256 recheck","path":"$scratch/evidence.html"}
JSON
./robotctl workspace read-report --json '{"project":"motion","report":"first"}'
printf 'Disposable state at %s\n' "$scratch"
)
```

Expect `match` for both releases, confidence values `[0.62, 0.42, 0.6]` at rows 57–59, and a report for run `read1`. This fixture is synthetic. See [workspace writes](workspace-writes.md) before adapting.
