# End-to-end example with new files only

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

Expect a verified metric, a downstream reference in `review`, and a separate writable copy. See [artifact contracts](artifacts.md).
