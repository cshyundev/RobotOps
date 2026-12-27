"""Build a relocatable, locally signed RobotOps.app from a locked source tree."""

import argparse
import os
import platform
import plistlib
import shutil
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = "15.0"


def run(*args, **kwargs):
    subprocess.run(args, cwd=ROOT, check=True, **kwargs)


def bundle_python(tmp, resources, rust):
    deps = tmp / "environment"
    env = dict(
        os.environ,
        UV_PROJECT_ENVIRONMENT=str(deps),
        UV_PYTHON_PREFERENCE="only-managed",
    )
    run(
        "uv",
        "sync",
        "--frozen",
        "--no-dev",
        "--extra",
        "models",
        "--no-install-project",
        "--link-mode",
        "copy",
        env=env,
    )
    base = Path(
        subprocess.check_output(
            [deps / "bin/python", "-I", "-c", "import sys; print(sys.base_prefix)"],
            text=True,
        ).strip()
    )
    runtime = resources / "runtime"
    exe = runtime / "bin/python3.12"
    exe.parent.mkdir(parents=True)
    shutil.copy2(base / "bin/python3.12", exe)
    stdlib = runtime / "lib/python3.12"
    shutil.copytree(
        base / "lib/python3.12",
        stdlib,
        ignore=shutil.ignore_patterns("__pycache__", "site-packages"),
    )
    for lib in (base / "lib").glob("*.dylib"):
        shutil.copy2(lib, runtime / "lib")
    packages = stdlib / "site-packages"
    shutil.copytree(
        deps / "lib/python3.12/site-packages",
        packages,
        ignore=shutil.ignore_patterns("__pycache__", "_virtualenv.*"),
    )
    run("uv", "build", "--wheel", "--out-dir", tmp)
    (wheel,) = tmp.glob("robotops_local-*.whl")
    with zipfile.ZipFile(wheel) as archive:
        archive.extractall(packages)
    # The remote CLI stages a whitelisted source tree from the package parent.
    for name in ("uv.lock", "pyproject.toml"):
        shutil.copy2(ROOT / name, packages / name)
    if rust:
        run(deps / "bin/python", "native/build.py")
        (extension,) = (ROOT / "robotops").glob("_robotops_native.cpython-312-*.so")
        shutil.copy2(extension, packages / "robotops")
    run(
        exe,
        "-I",
        "-B",
        "-c",
        "from robotops import desktop, wire; import av, pyarrow, h5py, torch, torchvision, transformers; "
        f"assert (wire.numeric is not None) == {rust!r}",
    )


def build(tmp, rust):
    app = tmp / "RobotOps.app"
    contents = app / "Contents"
    resources = contents / "Resources"
    resources.mkdir(parents=True)
    (contents / "MacOS").mkdir()
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    info = dict(
        CFBundleName="RobotOps",
        CFBundleDisplayName="RobotOps",
        CFBundleExecutable="RobotOps",
        CFBundleIconFile="RobotOps.icns",
        CFBundleIdentifier="local.robotops.inspector",
        CFBundlePackageType="APPL",
        CFBundleInfoDictionaryVersion="6.0",
        CFBundleVersion=version,
        CFBundleShortVersionString=version,
        LSMinimumSystemVersion=TARGET,
        NSHighResolutionCapable=True,
        NSPrincipalClass="NSApplication",
        NSAppTransportSecurity={"NSAllowsLocalNetworking": True},
        NSDocumentsFolderUsageDescription="Open your local recordings and saved RobotOps reports.",
    )
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))
    run(
        "xcrun",
        "swiftc",
        "-swift-version",
        "5",
        "-O",
        "-target",
        f"arm64-apple-macosx{TARGET}",
        "-o",
        contents / "MacOS/RobotOps",
        *sorted(p for p in (ROOT / "macos").glob("*.swift") if p.name != "Icon.swift"),
    )
    icons = tmp / "RobotOps.iconset"
    icons.mkdir()
    run("xcrun", "swift", "macos/Icon.swift", icons)
    run("iconutil", "-c", "icns", icons, "-o", resources / "RobotOps.icns")
    bundle_python(tmp, resources, rust)
    run("codesign", "--force", "--sign", "-", "--timestamp=none", app)
    run("codesign", "--verify", "--deep", "--strict", app)
    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="Directory for a new RobotOps.app")
    parser.add_argument(
        "--rust", action="store_true", help="Build the optional native encoder"
    )
    args = parser.parse_args()
    if sys.platform != "darwin" or platform.machine() != "arm64":
        parser.error("Build this distribution on Apple silicon")
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    dest = out / "RobotOps.app"
    if dest.exists() or dest.is_symlink():
        parser.error(f"Choose a fresh destination. Already present: {dest}")
    with tempfile.TemporaryDirectory(dir=out) as scratch:
        app = build(Path(scratch), args.rust)
        app.rename(dest)
    print(dest)


if __name__ == "__main__":
    main()
