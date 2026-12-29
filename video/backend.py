"""Build the pinned PyAV wheel with replaceable, LGPL-only FFmpeg libraries."""

import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
from pathlib import Path

SOURCES = {
    "https://ffmpeg.org/releases/ffmpeg-9.1.tar.xz": "1a4d394ae63d190a526cd052eb4415c156b5c5e2df37efab41a7de0b8fde2433",
    "https://download.videolan.org/pub/videolan/dav1d/1.5.5/dav1d-1.5.5.tar.xz": "ca96b1d0ba3f01f55de7231d775892b64994ba061aaeeaaa4f662a390b3abf9e",
    "https://files.pythonhosted.org/packages/63/8f/2fde0455ca6da60fbb9a6f0e0d6b90f969ebd017207ffe83f4b5991513aa/av-19.1.0.tar.gz": "ad3b5d28670c1fe1ea8d4754f723ed9a05748fc882ff1af41455c9c76e6262b8",
}
MAC = sys.platform == "darwin"
SPEC = Path(__file__).with_name("pyproject.toml")
VERSION = tomllib.loads(SPEC.read_text())["project"]["version"]


def run(cwd, *args, **kwargs):
    subprocess.run(args, cwd=cwd, check=True, stdout=sys.stderr, **kwargs)


def sources(tmp):
    local = os.environ.get("ROBOTOPS_VIDEO_SOURCES")
    for url, digest in SOURCES.items():
        name = url.split("/")[-1]
        archive = (Path(local) if local else tmp) / name
        if not local:
            run(
                tmp,
                "curl",
                "-q",
                "--proto",
                "=https",
                "-fsSL",
                "--retry",
                "3",
                "-o",
                archive,
                url,
            )
        if hashlib.sha256(archive.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Unexpected checksum for {name}")
        with tarfile.open(archive) as tar:
            tar.extractall(tmp, filter="data")
        yield tmp / name.split(".tar.")[0]


def compile_video(prefix, ff, dav):
    jobs = str(min(os.cpu_count() or 1, int(os.getenv("ROBOTOPS_BUILD_JOBS", "8"))))
    run(
        dav,
        "meson",
        "setup",
        "out",
        "--prefix",
        prefix,
        "--libdir=lib",
        "--default-library=static",
        "-Db_staticpic=true",
        "-Denable_tests=false",
        "-Denable_tools=false",
        "--buildtype=release",
    )
    run(dav, "ninja", "-C", "out", "-j", jobs, "install")
    flags = [
        "--disable-static",
        "--enable-shared",
        "--disable-autodetect",
        "--disable-gpl",
        "--disable-nonfree",
        "--disable-version3",
        "--disable-programs",
        "--disable-doc",
        "--enable-zlib",
        "--enable-libdav1d",
    ]
    if MAC:
        flags += [
            "--install-name-dir=@loader_path",
            "--enable-videotoolbox",
            "--enable-audiotoolbox",
        ]
    run(
        ff,
        "./configure",
        f"--prefix={prefix}",
        *flags,
        env=dict(
            os.environ,
            PKG_CONFIG_PATH="",
            PKG_CONFIG_LIBDIR=str(prefix / "lib/pkgconfig"),
        ),
    )
    run(ff, "make", "-s", "-j", jobs, "install")
    return flags


def assemble(tmp, prefix, ff, dav, dist, out, flags):
    # Use sonames only, so the components can be replaced in place.
    package = dist / "av"
    for pattern in ("libav*", "libsw*"):
        for binary in (prefix / "lib").glob(pattern):
            if MAC and binary.suffix == ".dylib" and len(binary.suffixes) == 2:
                shutil.copy2(binary, package)
            elif (
                not MAC
                and ".so." in binary.name
                and binary.name.split(".so.")[1].isdigit()
            ):
                shutil.copy2(binary, package / binary.name)
    if not MAC:
        for lib in [*package.glob("*.so"), *package.glob("*.so.*")]:
            run(tmp, "patchelf", "--set-rpath", "$ORIGIN", lib)
    (info,) = dist.glob("*.dist-info")
    notices = info / "licenses"
    shutil.copy2(ff / "COPYING.LGPLv2.1", notices)
    shutil.copy2(dav / "COPYING", notices / "dav1d-COPYING")
    (notices / "BUILD.txt").write_text(
        "PyAV repackaged by RobotOps (local version suffix only).\n"
        "FFmpeg LGPL-2.1-or-later, dynamically linked, with dav1d (BSD).\n"
        + " ".join(flags)
        + "\n"
        + "".join(f"{sha}  {url}\n" for url, sha in SOURCES.items())
    )
    run(tmp, "wheel", "pack", dist, "-d", out)


def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    if sys.platform not in ("darwin", "linux"):
        raise RuntimeError("RobotOps video requires macOS or Linux")
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td).resolve()
        ff, dav, av = sources(tmp)
        prefix = tmp / "libs"
        flags = compile_video(prefix, ff, dav)
        (av / "av/about.py").write_text(f'__version__ = "{VERSION}"\n')
        run(av, sys.executable, "setup.py", f"--ffmpeg-dir={prefix}", "bdist_wheel")
        (wheel,) = (av / "dist").glob("*.whl")
        run(tmp, "wheel", "unpack", wheel)
        (dist,) = tmp.glob("av-*+robotops.*")
        out = tmp / "wheel"
        out.mkdir()
        assemble(tmp, prefix, ff, dav, dist, out, flags)
        run(
            dist,
            sys.executable,
            "-s",
            "-c",
            "import av; assert av.__version__ == " + repr(VERSION) + "; "
            "assert not {'libx264', 'libx265'}.intersection(av.codecs_available)",
            env=dict(os.environ, PYTHONPATH=str(dist)),
        )
        (result,) = out.glob("*.whl")
        shutil.copy2(result, wheel_directory)
        return result.name
