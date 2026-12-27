"""Compile the Swift controller test outside the signed app and use a disposable queue."""

import argparse
import os
import subprocess
import tempfile
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument(
        "--models",
        action="store_true",
        help="Require all tested snapshots in the local cache",
    )
    args = parser.parse_args()
    source = Path(__file__).resolve().parent
    verify = [
        "codesign",
        "--verify",
        "--deep",
        "--strict",
        args.app.resolve(strict=True),
    ]
    subprocess.run(verify, check=True)
    with tempfile.TemporaryDirectory(prefix="RobotOps QA ") as scratch:
        root = Path(scratch).resolve()
        (root / "runtime").symlink_to(
            args.app.resolve(strict=True) / "Contents/Resources/runtime"
        )
        test = root / "Integration"
        subprocess.run(
            [
                "xcrun",
                "swiftc",
                "-swift-version",
                "5",
                "-target",
                "arm64-apple-macosx15.0",
                source / "Operations.swift",
                source / "tests/Integration.swift",
                "-o",
                test,
            ],
            check=True,
        )
        env = dict(
            os.environ,
            HF_HUB_OFFLINE="1",
            TRANSFORMERS_OFFLINE="1",
            PATH="/usr/bin:/bin",
        )
        for key in ("HOME", "REPORTS", "WORKSPACE", "BENCH", "ARTIFACTS"):
            env["ROBOTOPS_" + key] = str(root / key)
        subprocess.run(
            [test, *(["--models"] if args.models else [])],
            cwd=root,
            env=env,
            check=True,
            timeout=300,
        )

    subprocess.run(verify, check=True)
    print("PASS signature after queue execution")


if __name__ == "__main__":
    main()
