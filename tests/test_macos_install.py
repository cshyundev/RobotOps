"""Use tiny bundles to exercise install and rollback without touching the user's app."""

import plistlib
import subprocess
import sys
from pathlib import Path

import pytest

from macos import build


@pytest.fixture(autouse=True)
def registrations(monkeypatch):
    calls = []
    monkeypatch.setattr(
        build, "registration", lambda action, path: calls.append((action, path))
    )
    return calls


def bundle(folder, number="0.40.0", identifier=build.BUNDLE_ID):
    path = folder / build.APP_NAME
    (path / "Contents").mkdir(parents=True)
    (path / "Contents/Info.plist").write_bytes(
        plistlib.dumps(
            dict(
                CFBundleIdentifier=identifier,
                CFBundlePackageType="APPL",
                CFBundleExecutable="RobotOps",
                CFBundleShortVersionString=number,
            )
        )
    )
    return path


def test_destination_preserves_desktop_library(tmp_path):
    root = tmp_path / "outputs/robotops"
    root.mkdir(parents=True)
    assert build.install_directory(root) == Path.home() / "Applications"
    (root.parent / "RobotOps.html").touch()
    (tmp_path / "work/state").mkdir(parents=True)
    assert build.install_directory(root) == root.parent


def test_reject_unrelated_or_linked_destination(tmp_path):
    other = bundle(tmp_path / "foreign", identifier="example.foreign")
    with pytest.raises(ValueError, match="unrecognized"):
        build.install(other.parent, False)
    link = tmp_path / build.APP_NAME
    link.symlink_to(other, target_is_directory=True)
    with pytest.raises(ValueError, match="real application"):
        build.install(tmp_path, False)
    assert link.is_symlink() and other.exists()


@pytest.mark.parametrize("failure", ["smoke.py", "smoke_operations.py", "codesign"])
def test_failed_checks_preserve_install(tmp_path, monkeypatch, failure):
    dest = bundle(tmp_path, "0.39.0")

    def fail(*args):
        if any(str(arg).endswith("/" + failure) for arg in args):
            raise subprocess.CalledProcessError(1, args)

    monkeypatch.setattr(build, "build", lambda stage, rust: bundle(stage))
    monkeypatch.setattr(build, "run", fail)
    monkeypatch.setattr(build, "require_idle", lambda path: None)
    with pytest.raises(subprocess.CalledProcessError):
        build.install(tmp_path, True)
    assert build.version(dest) == (0, 39, 0)
    assert list(tmp_path.rglob("*.app")) == [dest]


def test_refuse_active_or_older_install(tmp_path, monkeypatch):
    dest = bundle(tmp_path)
    monkeypatch.setattr(
        subprocess,
        "check_output",
        lambda *args, **kwargs: f"{dest}/Contents/Resources/runtime/bin/python3.12\n",
    )
    with pytest.raises(RuntimeError, match="finish"):
        build.install(tmp_path, True)
    with pytest.raises(ValueError, match="downgrade"):
        build.publish(bundle(tmp_path / "older", "0.39.0"), dest)
    assert build.version(dest) == (0, 40, 0)


@pytest.mark.skipif(sys.platform != "darwin", reason="Darwin atomic rename")
def test_first_install_and_atomic_update(tmp_path, monkeypatch, registrations):
    monkeypatch.setattr(build, "run", lambda *args: None)
    monkeypatch.setattr(
        build,
        "build",
        lambda stage, rust: bundle(stage, "0.39.0" if not rust else "0.40.0"),
    )
    dest = build.install(tmp_path, False)
    first = dest.stat().st_ino
    assert build.version(dest) == (0, 39, 0)
    assert build.install(tmp_path, True) == dest
    assert build.version(dest) == (0, 40, 0)
    assert dest.stat().st_ino != first
    assert list(tmp_path.rglob("*.app")) == [dest]
    assert [action for action, _ in registrations] == ["-u", "-f", "-u", "-f"]
    assert registrations[-1][1] == dest
