"""Use a shared Python environment and three independent source checkouts."""

import argparse
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ["base", "python", "hybrid", "out"]:
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    if len({args.base.resolve(), args.python.resolve(), args.hybrid.resolve()}) != 3:
        parser.error("Use distinct source checkouts")
    env = dict(
        os.environ,
        HF_HUB_OFFLINE="1",
        PYTHONDONTWRITEBYTECODE="1",
        ROBOTOPS_HOME=str(out / "state"),
    )
    for i, order in enumerate(
        [
            ["base", "python", "hybrid"],
            ["hybrid", "base", "python"],
            ["python", "hybrid", "base"],
        ],
        1,
    ):
        for tag in order:
            print(tag, i, flush=True)
            cmd = [
                sys.executable,
                str(HERE / "compare.py"),
                str(out / f"{tag}{i}.json"),
            ]
            if tag == "hybrid":
                cmd.append("--native")
            subprocess.run(cmd, cwd=getattr(args, tag), env=env, check=True)
    subprocess.run(
        [sys.executable, str(HERE / "summarize.py"), str(out)], env=env, check=True
    )
    for tag in ["base", "python", "hybrid"]:
        with (out / f"validate-{tag}.json").open("w") as f:
            subprocess.run(
                [sys.executable, str(HERE / "validate_catalog.py")],
                cwd=getattr(args, tag),
                env=env,
                stdout=f,
                check=True,
            )
    gold = (out / "validate-base.json").read_bytes()
    for tag in ["python", "hybrid"]:
        if (out / f"validate-{tag}.json").read_bytes() != gold:
            raise ValueError(f"catalog results changed on {tag}")


if __name__ == "__main__":
    main()
