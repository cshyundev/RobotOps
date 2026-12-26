"""The same revision guards JPEG, region and camera state, even after eviction."""

import io
import os
import subprocess
import sys
from pathlib import Path

import httpx
import numpy as np
import zarr
from PIL import Image

from robotops.util import write


def test_in_place_camera_edits_reject_previous_revision(tmp_path):
    state = tmp_path / "state"
    env = dict(
        os.environ,
        PYTHONPATH=str(Path(__file__).resolve().parents[1]),
        ROBOTOPS_HOME=str(state),
        ROBOTOPS_WORKSPACE=str(tmp_path),
        ROBOTOPS_BENCH=str(tmp_path / "empty"),
        ROBOTOPS_REPORTS=str(tmp_path / "reports"),
    )
    dex = tmp_path / "umi/studies/umi_data/derived/dex"
    dex.mkdir(parents=True)
    np.savez(dex.with_suffix(".npz"), pose=np.zeros((4, 7)))
    for i in range(4):
        Image.new("RGB", (48, 32), (24, 24, 24)).save(dex / f"{i}.jpg")
    path = tmp_path / "capture.zarr"
    root = zarr.open_group(str(path), mode="w")
    root.create_dataset("t", data=np.arange(4) / 30)
    root.create_dataset(
        "rgb",
        data=np.full((4, 32, 48, 3), 24, np.uint8),
        chunks=(1, 32, 48, 3),
        compressor=None,
    )
    other = tmp_path / "extra.npz"
    np.savez(other, t=np.arange(4) / 30, x=np.arange(4))
    write(state / "sources.json", {"group": str(path), "extra": str(other)})
    proc = subprocess.Popen(
        [sys.executable, "-u", "-m", "robotops.cli", "view", "--no-open"],
        cwd=tmp_path,
        env=env,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        url = proc.stdout.readline().strip()
        with httpx.Client(base_url=url, trust_env=False) as c:

            def revision(name):
                return (
                    c.get("episode", params={"id": name})
                    .raise_for_status()
                    .json()["revision"]
                )

            def request(name, index, cam, rev, route):
                return c.get(
                    route,
                    params=dict(id=name, i=index, cam=cam, rev=rev),
                    headers={"X-RobotOps-Preview": "1"},
                )

            def replace(target, content):
                old = target.stat()
                target.write_bytes(content)
                os.utime(target, ns=(old.st_atime_ns, old.st_mtime_ns))
                assert target.stat().st_size == old.st_size

            def pixel(response):
                return Image.open(
                    io.BytesIO(response.raise_for_status().content)
                ).getpixel((0, 0))[0]

            original = revision("group")
            old = revision("dex-44")
            assert pixel(request("dex-44", 0, "wrist", old, "frame")) == 24
            for index in (0, 1):
                buffer = io.BytesIO()
                Image.new("RGB", (48, 32), (194, 194, 194)).save(buffer, "JPEG")
                replace(dex / f"{index}.jpg", buffer.getvalue())
                for route in ("frame", "region"):
                    assert (
                        request("dex-44", index, "wrist", old, route).status_code == 409
                    )
            new = revision("dex-44")
            assert pixel(request("dex-44", 0, "wrist", new, "frame")) == 194
            revision("extra")  # Evict the Zarr episode from the two-entry cache.
            replace(path / "rgb/2.0.0.0", bytes([201]) * (32 * 48 * 3))
            for route in ("frame", "region"):
                assert request("group", 2, "rgb", original, route).status_code == 409
            assert pixel(request("group", 2, "rgb", revision("group"), "frame")) == 201
    finally:
        proc.terminate()
        proc.wait(timeout=8)
    assert proc.returncode == 0


def test_change_inside_load_rejects_snapshot(tmp_path, monkeypatch):
    import pytest

    from robotops import data, viewer

    p = tmp_path / "clip.npz"
    np.savez(p, t=np.arange(4), x=np.arange(4))
    src = data.Source("id", "Local", "clip", p)
    before = viewer._revision(src)

    def change(src):
        row = data.load(src)
        np.savez(p, t=np.arange(4), x=np.arange(4) * 3)
        return row

    monkeypatch.setattr(viewer, "load", change)
    with pytest.raises(viewer.StaleResult):
        viewer._snapshot(src, before)
