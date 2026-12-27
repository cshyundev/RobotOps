"""Generate a standalone HTML evidence table through the public CLI, without writing state."""

import argparse
import html
import json
import subprocess
import sys
from pathlib import Path


def query(action, **body):
    cmd = Path(__file__).resolve().parents[1] / "robotctl"
    proc = subprocess.run(
        [cmd, "workspace", action, "--file", "-"],
        input=json.dumps(body),
        stdout=subprocess.PIPE,
        text=True,
    )
    if proc.returncode:
        if proc.returncode == 3:
            print(proc.stdout, file=sys.stderr)
        raise SystemExit(proc.returncode)
    return json.loads(proc.stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project")
    parser.add_argument("runs", nargs="+")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    index = query("list")
    runs = {r["run"]: r for r in index["run"] if r["project"] == args.project}
    if set(args.runs) - runs.keys():
        parser.error("Use existing run IDs in the same project")
    checked = {}
    episodes = {r["release"]: r for r in index["release"]}
    rows = []
    for name in args.runs:
        r = runs[name]
        for ref, sha in r["manifests"].items():
            if episodes[ref]["digest"] != sha:
                parser.error("Unexpected input digest")
            if ref not in checked:
                checked[ref] = query("verify", release=ref)
            count = len(episodes[ref]["episodes"])
            fields = [
                name,
                r["experiment"],
                r["summary"],
                r["code"],
                ref,
                count,
                sha,
                checked[ref]["checked"],
            ]
            rows.append(
                "<tr>"
                + "".join("<td>" + html.escape(str(v)) + "</td>" for v in fields)
                + "</tr>"
            )
    with args.out.open("x", encoding="utf-8") as f:
        f.write(
            """<!doctype html><html lang="en"><meta charset="utf-8">
<title>Run evidence</title>
<style>
body{font:15px/1.5 system-ui;color:#eaf2f4;background:#151b20;padding:2em}
table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:.8em;vertical-align:top;border-bottom:1px solid #475863}
th{color:#76e3c6}td:nth-last-child(-n+2){font:12px/1.5 monospace;overflow-wrap:anywhere}
</style><h1>"""
            + html.escape(args.project)
            + """ · Run evidence</h1>
<p>One row per registered input. Full source hashes matched at the times shown.
Summaries are supplied by the runner. This check cannot establish which bytes an external process used.</p>
<table><thead><tr><th>Run</th><th>Experiment</th><th>Summary</th><th>Code</th>
<th>Release</th><th>Episodes</th><th>Manifest SHA-256</th><th>Checked (UTC)</th></tr></thead>
<tbody>"""
            + "".join(rows)
            + "</tbody></table></html>"
        )
    print(
        json.dumps(
            {
                "project": args.project,
                "runs": args.runs,
                "path": str(args.out.resolve()),
            }
        )
    )


if __name__ == "__main__":
    main()
