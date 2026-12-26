import sys
from pathlib import Path

import h5py
import numpy as np
import pytest
import zarr
from scipy.spatial.transform import Rotation

from robotops import Episode, catalog, jobs, load, load_dataset, validate
from robotops.checks import windows
from robotops.data import Source
from robotops.geometry import fk, inverse, pose, project
from robotops.hub import Hub


def test_windows():
    assert windows(np.arange(6) * 0.1, [1, 1, 0, 1, 1, 1], 0.2).tolist() == [
        False,
        False,
        False,
        True,
    ]
    assert windows(np.array([0, 0.2, 0.5]), [1, 1, 1], 0.8).size == 0
    with pytest.raises(ValueError):
        windows(np.array([0, 0]), [1, 1], 0.1)


def test_poses():
    r = Rotation.from_euler("xyz", [0.2, 0.5, 0.1]).as_matrix()
    T = pose(r, [1, 2, 3])
    np.testing.assert_allclose(inverse(T) @ T, np.eye(4), atol=1e-9)
    assert np.isnan(project(np.eye(3), [[1, 1, -1]])).all()
    np.testing.assert_allclose(project(np.eye(3), [[1, 2, 2]]), [[0.5, 1]])


def test_urdf(tmp_path):
    p = tmp_path / "robot.urdf"
    p.write_text(
        '<robot><link name="a"/><link name="b"/><link name="c"/><joint name="J2" type="prismatic"><axis xyz="1 0 0"/><parent link="b"/><child link="c"/></joint><joint name="J1" type="revolute"><parent link="a"/><child link="b"/><axis xyz="0 0 1"/></joint></robot>'
    )
    np.testing.assert_allclose(
        fk(p, np.array([[0.5, 111, np.pi / 2]]), ["J2", "ignored", "J1"])["c"][
            0, :3, 3
        ],
        [0, 0.5, 0],
        atol=1e-7,
    )


def test_failures():
    e = Episode(
        Source("bad", "test", "bad", Path(".")),
        np.array([0, 0.1, 0.1, 0.3]),
        "recorded",
        dict(
            q=np.array([1, 2, 3, np.nan]),
            quat=np.zeros((4, 4)),
            rot=np.zeros((4, 3, 3)),
            short=np.ones(2),
        ),
    )
    r = {c["key"]: c for c in validate(e)}
    for k in ["rows", "clock", "finite", "quat.quat", "SO3.rot"]:
        assert r[k]["status"] == "FAIL"
    assert (
        r["finite"]["frames"] == [3]
        and r["clock"]["frames"] == [2]
        and r["joint"]["status"] == "SKIP"
    )


@pytest.mark.parametrize("ext", ["npz", "h5", "zarr"])
def test_adapter(tmp_path, ext):
    p = tmp_path / ("a." + ext)
    d = dict(
        timestamp=np.arange(3) * 0.1,
        pos=np.ones((3, 3)),
        rgb=np.ones((3, 4, 4, 3), np.uint8),
    )
    if ext == "npz":
        np.savez(p, **d)
    elif ext == "h5":
        with h5py.File(p, "w") as f:
            for k, x in d.items():
                f[k] = x
    else:
        g = zarr.open_group(str(p), mode="w")
        for k, x in d.items():
            g[k] = x
    e = load_dataset(p)[0]
    assert e.frame(2).size == (4, 4) and len(e.paths) == 1
    assert all(c["status"] != "FAIL" for c in validate(e))


def test_cache(tmp_path):
    imgs = [
        np.random.default_rng(k).integers(0, 255, (64, 64, 3), np.uint8) for k in (1, 2)
    ]
    h = Hub("cpu", tmp_path)
    x = h.run("flow", imgs)
    assert x.shape == (1, 64, 64, 2)
    np.testing.assert_equal(x, h.run("flow", imgs))
    assert h.last["cache_hit"]
    h.run("flow", imgs[::-1])
    assert not h.last["cache_hit"]


def test_real():
    c = catalog()
    if "cup-252" not in c:
        pytest.skip("no local fixtures")
    for name in (
        "cup-252",
        "g1-0",
        "g1-81",
        "dex-44",
        "mobile-0",
        "ego-add_remove_lid-2048",
        "aloha-cups_open-0",
        "bench-52ad8ddf88de_003",
    ):
        if name not in c:
            continue
        e = load(c[name])
        r = {k["key"]: k for k in validate(e)}
        assert (
            all(x["status"] != "FAIL" for x in r.values())
            and e.frame(len(e) // 2).width > 0
        )
        if name == "cup-252":
            assert r["joint.speed"]["frames"] == [77, 92, 361, 367, 368]
        if name.startswith("g1-"):
            assert (
                "right_shoulder_pitch_joint" in e.robot["names"]
                and len(e.robot["names"]) == 29
            )
        if name == "mobile-0":
            assert len(e.cameras) == 4 and r["qc.pose_ambiguous"]["count"] == 41


def test_resume(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "ROOT", tmp_path / "jobs")
    monkeypatch.setattr(jobs, "wake", lambda: None)
    out = tmp_path / "count"
    ok = tmp_path / "ok"

    def cmd(code):
        return dict(task="command", argv=[sys.executable, "-c", code])

    id = jobs.submit(
        dict(
            steps=[
                cmd(f"open({str(out)!r},'a').write('1')"),
                cmd(f"open({str(ok)!r}).read()"),
            ]
        )
    )
    jobs.worker()
    assert jobs.status(id)["status"] == "failed"
    ok.touch()
    jobs.resume(id)
    jobs.worker()
    assert jobs.status(id)["status"] == "completed" and out.read_text() == "1"
    with pytest.raises(ValueError):
        jobs.job("../x")


def test_cancel(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "ROOT", tmp_path / "jobs")
    id = jobs.submit(
        dict(
            steps=[
                dict(
                    task="command", argv=[sys.executable, "-c", "raise AssertionError"]
                )
            ]
        ),
        False,
    )
    (jobs.job(id) / "cancel").touch()
    jobs.worker()
    assert jobs.status(id)["status"] == "cancelled"


def test_viewer_unsigned_capture_delta():
    from robotops.viewer import payload

    times = np.array(
        [2**63 + 5_000_000, 2**63 + 4_000_000, 2**63 + 5_000_039], dtype=np.uint64
    )
    e = Episode(
        Source("test", "test", "test", Path(".")),
        np.arange(3),
        "index",
        {"capture_ts_ns.cam": times},
    )
    signal = payload(e)["signals"]["capture_ts_ns.cam Δs"]
    np.testing.assert_allclose(np.array(signal)[:, 0], [0, -0.001, 39e-9], atol=1e-12)
