"""Build a relocatable, locally signed RobotOps.app from a locked source tree."""

import argparse
import ctypes
import fcntl
import os
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = "15.0"
BUNDLE_ID = "local.robotops.inspector"
APP_NAME = "RobotOps.app"
# Darwin sys/stdio.h. Both operations are atomic on the destination volume.
RENAME_SWAP = 0x02
RENAME_EXCL = 0x04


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
    run(sys.executable, "tools/distribution.py", "--wheel", wheel)
    with zipfile.ZipFile(wheel) as archive:
        archive.extractall(packages)
    # The remote CLI stages a whitelisted source tree from the package parent.
    for name in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
        shutil.copy2(ROOT / name, resources / name)
        shutil.copy2(ROOT / name, packages / name)
    for name in ("uv.lock", "pyproject.toml"):
        shutil.copy2(ROOT / name, packages / name)
    (packages / "video").mkdir()
    for name in ("backend.py", "pyproject.toml"):
        shutil.copy2(ROOT / "video" / name, packages / "video" / name)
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
    app = tmp / APP_NAME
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
        CFBundleIdentifier=BUNDLE_ID,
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
    run(
        sys.executable,
        "tools/distribution.py",
        "--stage",
        resources,
        *(["--rust"] if rust else []),
    )
    run("codesign", "--force", "--sign", "-", "--timestamp=none", app)
    run("codesign", "--verify", "--deep", "--strict", app)
    return app


def install_directory(root):
    # Match Runtime.environment and robotctl so an update keeps the same library.
    folder = root.parent
    if (folder / "RobotOps.html").is_file() and (folder.parent / "work/state").is_dir():
        return folder
    return Path.home() / "Applications"


def version(app):
    if app.is_symlink() or not app.is_dir():
        raise ValueError(f"Expected a real application bundle at {app}")
    info = plistlib.loads((app / "Contents/Info.plist").read_bytes())
    number = info.get("CFBundleShortVersionString")
    if (
        info.get("CFBundleIdentifier") != BUNDLE_ID
        or info.get("CFBundleExecutable") != "RobotOps"
        or info.get("CFBundlePackageType") != "APPL"
        or not isinstance(number, str)
        or not re.fullmatch(r"[0-9]+[.][0-9]+[.][0-9]+", number)
    ):
        raise ValueError(f"Refusing to replace an unrecognized app at {app}")
    return tuple(map(int, number.split(".")))


def require_idle(app):
    processes = subprocess.check_output(
        ["/bin/ps", "-axww", "-o", "comm="], text=True, errors="replace"
    )
    if any(line.strip().startswith(str(app) + "/") for line in processes.splitlines()):
        raise RuntimeError(f"Quit {app} and finish its active jobs before updating.")


def registration(action, app):
    # WebKit smoke launches can leave a second entry in Launch Services.
    # Registration is a Finder convenience and is independent of installation.
    tool = Path(
        "/System/Library/Frameworks/CoreServices.framework/Frameworks/"
        "LaunchServices.framework/Support/lsregister"
    )
    if tool.is_file():
        try:
            subprocess.run([tool, action, app], capture_output=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            print(f"Could not refresh Finder registration for {app}", file=sys.stderr)


def publish(app, dest):
    # Fresh builds and updates both stage inside dest.parent. Never copy into a
    # signed bundle. A failed rename leaves the installed copy intact.
    new_version = version(app)
    mode = RENAME_EXCL
    if dest.exists() or dest.is_symlink():
        previous = version(dest)
        if new_version < previous:
            raise ValueError(f"Cannot downgrade {dest}")
        run("/usr/bin/codesign", "--verify", "--deep", "--strict", dest)
        require_idle(dest)
        mode = RENAME_SWAP
    rename = ctypes.CDLL(None, use_errno=True).renamex_np
    rename.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(os.fsencode(app), os.fsencode(dest), mode):
        errno = ctypes.get_errno()
        raise OSError(errno, os.strerror(errno), str(dest))


def install(folder, rust):
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / APP_NAME
    # Serialize writers across source checkouts. Keep the lock outside the app.
    with (folder / ".robotops-install.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if dest.exists() or dest.is_symlink():
            version(dest)
            require_idle(dest)
        with tempfile.TemporaryDirectory(prefix=".robotops-", dir=folder) as tmp:
            stage = Path(tmp)
            app = build(stage, rust)
            moved = stage / "check" / APP_NAME
            moved.parent.mkdir()
            app.rename(moved)
            try:
                run(sys.executable, "macos/smoke.py", moved)
                run(sys.executable, "macos/smoke_operations.py", moved)
            finally:
                registration("-u", moved)
            run("/usr/bin/codesign", "--verify", "--deep", "--strict", moved)
            publish(moved, dest)
            registration("-f", dest)
            # The old app now occupies the disposable staging path.
    return dest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, nargs="?", help="Output directory")
    parser.add_argument(
        "--install",
        action="store_true",
        help="Test and replace the single local RobotOps.app in place",
    )
    parser.add_argument(
        "--rust", action="store_true", help="Build the optional native encoder"
    )
    args = parser.parse_args()
    if sys.platform != "darwin" or platform.machine() != "arm64":
        parser.error("Build this distribution on Apple silicon")
    if args.install:
        out = (args.output or install_directory(ROOT)).expanduser().resolve()
        try:
            print(install(out, args.rust))
        except (ValueError, RuntimeError, OSError, plistlib.InvalidFileException) as ex:
            parser.error(str(ex))
        return
    if not args.output:
        parser.error("Specify an output directory or use --install")
    out = args.output.expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    dest = out / APP_NAME
    if dest.exists() or dest.is_symlink():
        parser.error(f"Already present: {dest}. Use --install to update it.")
    with tempfile.TemporaryDirectory(dir=out) as scratch:
        app = build(Path(scratch), args.rust)
        app.rename(dest)
    print(dest)


if __name__ == "__main__":
    main()
