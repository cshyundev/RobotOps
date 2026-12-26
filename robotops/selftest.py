"""End-to-end smoke test in disposable state, using the installed CLI."""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

from .demo import sample
from .util import read, write


def run(models=False):
    checks = []
    started = time.monotonic()
    step = "workspace"
    with tempfile.TemporaryDirectory(prefix="robotops smoke ") as scratch:
        root = Path(scratch)
        state = root / "state"
        env = dict(
            os.environ,
            ROBOTOPS_HOME=str(state),
            ROBOTOPS_WORKSPACE=str(root / "empty"),
            ROBOTOPS_BENCH=str(root / "empty"),
            ROBOTOPS_REPORTS=str(root / "reports"),
            PYTHONPATH=str(Path(__file__).resolve().parents[1]),
            HF_HUB_OFFLINE="1",
            TRANSFORMERS_OFFLINE="1",
        )

        def cli(*args):
            nonlocal step
            step = str(args[0])
            command = [sys.executable, "-m", "robotops.cli", *map(str, args)]
            result = subprocess.run(
                command, cwd=root, env=env, capture_output=True, text=True, timeout=300
            )
            if result.returncode:
                raise RuntimeError(
                    (result.stderr or result.stdout or str(result.returncode))[
                        -700:
                    ].strip()
                )
            return result.stdout.strip()

        def require(condition, message):
            if not condition:
                raise ValueError(message)

        try:
            e = sample()
            f = root / "puck motion.npz"
            # Short clip retaining all three low-confidence rows.
            subset = slice(55, 62)
            np.savez(
                f,
                t=e.t[subset],
                rgb=e.cameras["top"][subset],
                **{key: v[subset] for key, v in e.arrays.items()},
            )
            cli("add", "puck", f)
            checks.append("register")
            report = root / "reports/Validation"
            cli("audit", report, "--ids", "puck")
            items = json.loads(cli("issues", "--id", "puck"))["items"]
            require(
                any(r["frames"] == [2, 3, 4] and r["status"] == "WARN" for r in items),
                "Expected low confidence at rows 2–4",
            )
            checks.append("audit")
            cli("export", "puck", root / "signals")
            cli("add", "restored", root / "signals/signals.npz")
            original = {r["key"]: r for r in json.loads(cli("check", "puck"))}
            restored = {r["key"]: r for r in json.loads(cli("check", "restored"))}
            require(
                original.pop("video.rgb")["status"] == "PASS"
                and restored.pop("video")["status"] == "SKIP",
                "Unexpected camera coverage after numeric export",
            )
            require(original == restored, "Exported signal checks differ")
            with np.load(root / "signals/signals.npz", allow_pickle=False) as saved:
                require(np.array_equal(saved["t_s"], e.t[subset]), "Time axis differs")
                for key, arr in e.arrays.items():
                    require(
                        np.array_equal(saved[key], arr[subset]),
                        f"Channel mismatch: {key}",
                    )
            checks.append("export_reload")
            tasks = ["flow", "track", "segment"]
            if models:
                tasks += ["depth", "embedding", "siglip"]
            recipe = root / "recipe.json"
            write(
                recipe,
                dict(
                    steps=[
                        dict(task="audit", ids=["puck"]),
                        dict(
                            task="infer",
                            id="puck",
                            camera="rgb",
                            frames=[2, 3, 4],
                            models=tasks,
                            box=[130, 30, 145, 100],
                            foreground_disks=[[194, 78, 4], [200, 78, 4], [208, 78, 4]],
                            batch=2,
                        ),
                    ]
                ),
            )
            cli("plan", recipe)
            checks.append("plan")
            jobs = [cli("submit", recipe, "--queue-only") for _ in range(2)]
            cli("worker")
            previous = None
            for i, id in enumerate(jobs):
                job = state / "jobs" / id
                info = read(job / "state.json")
                message = info.get("error", "Job incomplete")
                if info["status"] != "completed" and (job / "run.log").exists():
                    message += " " + (job / "run.log").read_text()[-550:]
                require(info["status"] == "completed", message)
                require(
                    json.loads(cli("verify", id, "--inputs"))["input_frames"] == 3,
                    "Input verification failed",
                )
                dest = job / "step-01"
                predictions = read(dest / "predictions.json")
                require(
                    [r["task"] for r in predictions] == tasks, "Missing model output"
                )
                require(
                    all(r["cache_hit"] == bool(i) for r in predictions),
                    "Unexpected cache outcome",
                )
                digests = [r["sha256"] for r in predictions]
                require(
                    previous is None or previous == digests,
                    "Cold and warm results differ",
                )
                previous = digests
                if not i:
                    checks.append("queue_verify")
                    cli("diff", report, job / "step-00", "--gate", "--summary")
                    checks.append("compare")
                    html = root / "regenerated.html"
                    cli("preview", id, html, "--step", "1")
                    require(
                        html.read_bytes() == (dest / "preview.html").read_bytes(),
                        "Preview differs",
                    )
                    checks.append("preview")
            checks.append("cache_replay")
            return dict(
                ok=True,
                checks=checks,
                models={r["task"]: r["device"] for r in predictions},
                elapsed_s=round(time.monotonic() - started, 2),
            )
        except (
            ValueError,
            RuntimeError,
            OSError,
            TypeError,
            KeyError,
            subprocess.TimeoutExpired,
        ) as exc:
            return dict(
                ok=False,
                checks=checks,
                failed=step,
                error=str(exc),
                elapsed_s=round(time.monotonic() - started, 2),
            )
