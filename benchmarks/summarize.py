"""Compare three balanced runs per build. Refuse a result with changed outputs."""

import csv
import json
import sys
from pathlib import Path

import numpy as np

home = Path(sys.argv[1])
names = ["base", "python", "hybrid"]
runs = [
    [json.loads((home / f"{name}{i}.json").read_text()) for i in range(1, 4)]
    for name in names
]
ref = runs[0][0]
for name, group in zip(names, runs, strict=True):
    for r in group:
        assert r["commit"] == group[0]["commit"] and r["native"] == (name == "hybrid")
        assert r["chromium"] == ref["chromium"]
        assert r["ms"].keys() == ref["ms"].keys()
        if r["sha256"] != ref["sha256"]:
            diff = [
                k
                for k in ref["sha256"].keys() | r["sha256"].keys()
                if r["sha256"].get(k) != ref["sha256"].get(k)
            ]
            raise ValueError(f"{name} mismatched outputs {diff}")
metrics = {}
with (home / "RobotOps-performance.csv").open(
    "w", encoding="utf-8-sig", newline=""
) as f:
    w = csv.writer(f, lineterminator="\n")
    w.writerow(
        [
            "metric",
            "n_per_build",
            "quantile",
            "base_ms",
            "python_ms",
            "hybrid_ms",
            "base_over_python",
            "base_over_hybrid",
            "python_over_hybrid",
        ]
    )
    for k in ref["ms"]:
        arrays = [np.concatenate([r["ms"][k] for r in g]) for g in runs]
        assert len(set(map(len, arrays))) == 1
        n = len(arrays[0])
        row = metrics[k] = {"id": k, "n": n}
        for q in [50, 95]:
            if q == 95 and n < 5:
                continue
            a, b, c = row[f"p{q}"] = [float(np.percentile(v, q)) for v in arrays]
            w.writerow([k, n, q] + [f"{x:.6f}" for x in [a, b, c, a / b, a / c, b / c]])
print(len(ref["sha256"]), "matching hashes per run,", len(metrics), "metrics")
(home / "metrics.json").write_text(json.dumps(metrics, indent=2))
