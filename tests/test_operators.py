"""Contract, partial reuse, provenance and corruption recovery without model downloads."""

import base64
import io
import time

import numpy as np
import pytest
from PIL import Image

from robotops import util
from robotops.tools import data_operation
from robotops.workspace import execute as ws


@pytest.fixture
def source(tmp_path, monkeypatch):
    monkeypatch.setattr(util, "STATE", tmp_path / "home")
    monkeypatch.setenv("ROBOTOPS_HOME", str(util.STATE))
    for name in ["WORKSPACE", "BENCH", "REPORTS", "ARTIFACTS"]:
        monkeypatch.setenv("ROBOTOPS_" + name, str(tmp_path / name))
    src = tmp_path / "demo.npz"
    frames = np.random.default_rng(4).integers(0, 256, (24, 64, 64, 3), dtype=np.uint8)
    np.savez(src, t=np.arange(24) / 4, rgb=frames)
    result = ws("register", dict(dataset="raw", title="Raw", path=str(src)))
    return dict(
        episode=next(iter(result["episodes"])), release=result["release"], camera="rgb"
    )


def plan(source, op="flow", limit=2**20, **kw):
    return data_operation(
        "op-plan",
        dict(
            operation="compute",
            request=dict(source, operator=op, **kw),
            max_output_bytes=limit,
        ),
    )


def run(p, status="completed"):
    key = data_operation("op-submit", dict(plan=p["plan"], confirm=p["confirm"]))["id"]
    for _ in range(200):
        t = data_operation("tasks", dict(id=key))["items"][0]
        if t["status"] not in ("running", "finalizing", "cancelling"):
            break
        time.sleep(0.05)
    assert t["status"] == status, t
    return t


def test_units_and_reuse(source, tmp_path):
    first = run(plan(source, mode="batch", end=2))
    assert first["samples"] == first["computed"] == 2 and first["new_bytes"] > 0
    second = run(plan(source, mode="batch", start=1, end=3))
    assert second["computed"] == second["reused"] == 1
    third = run(plan(source, limit=1))
    assert third["reused"] == 1 and third["new_bytes"] == 0
    info = ws("derived-info", dict(id=first["result"]))
    assert info["available"] == [0, 1] and info["rows"] == [0, 1, 2]
    sel = dict(result=first["result"], frame=1)
    img = ws("derived-frame", sel)
    assert Image.open(io.BytesIO(base64.b64decode(img["image"]))).size == (64, 64)
    with pytest.raises(ValueError):
        ws("derived-frame", dict(sel, frame=2))
    out = tmp_path / "out.npy"
    ws("derived-export", dict(sel, output=str(out)))
    assert np.load(out, allow_pickle=False).shape == (64, 64, 2)
    with pytest.raises(FileExistsError):
        ws("derived-export", dict(sel, output=str(out)))
    with pytest.raises(ValueError):
        ws("derived-export", dict(sel, output=str(out)), web=True)
    assert run(plan(source, "track", mode="batch", end=2))["samples"] == 3
    assert run(plan(source, "track", mode="batch", start=1, end=2))["computed"] == 1


def test_compose_across_releases(source, tmp_path):
    recipe = dict(name="moving", title="Moving pixels", base="flow", threshold=0.2)
    with pytest.raises(ValueError):
        ws("operator-register", recipe, web=True)
    ws("operator-register", recipe)
    with pytest.raises(ValueError):
        ws("operator-register", recipe)
    assert data_operation("operators", dict(query="moving"))[0]["output"] == "mask"
    first = run(plan(source, start=2))
    short = ws(
        "derive",
        dict(
            parents=["raw@r1"],
            dataset="clip",
            title="Clip",
            window=dict(start_s=0.5, end_s=1.5),
        ),
    )
    child = dict(source, release=short["release"])
    p = plan(child, "moving")
    assert p["estimate"]["indexed"] == 1
    item = run(p)
    assert item["reused"] == 1 and item["new_bytes"] == 0
    info = ws("derived-info", dict(id=item["result"]))
    assert (
        info["source_digest"] == ws("derived-info", dict(id=first["result"]))["digest"]
    )
    out = tmp_path / "mask.npy"
    ws("derived-export", dict(result=item["result"], frame=0, output=str(out)))
    assert np.load(out).dtype == bool
    assert (
        len(
            data_operation(
                "derived-list", dict(release="raw@r1", episode=source["episode"])
            )
        )
        == 1
    )


def test_reject_and_recover(source):
    with pytest.raises(ValueError):
        plan(source, "segment")
    with pytest.raises(ValueError):
        plan(source, mode="preview", stride=1)
    with pytest.raises(ValueError):
        plan(source, start=23)
    assert (
        plan(source, "segment", mode="preview", box=[5, 5, 30, 30])["estimate"][
            "frames"
        ]
        <= 16
    )
    failed = run(plan(source, limit=1), "failed")
    assert failed["error"] == "OutputBudgetExceeded"
    assert not list((util.STATE / "inference").rglob("*.npy"))
    t = run(plan(source))
    path = next((util.STATE / "inference").rglob("*.npy"))
    path.write_bytes(b"broken")
    with pytest.raises(ValueError):
        ws("derived-frame", dict(result=t["result"], frame=0))
    assert run(plan(source))["computed"] == 1
    assert ws("verify", dict(release="raw@r1"))["status"] == "match"
    (util.STATE.parent / "demo.npz").write_bytes(b"changed")
    with pytest.raises(ValueError):
        ws("derived-frame", dict(result=t["result"], frame=0))
