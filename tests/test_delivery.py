import hashlib

import av
import httpx
import numpy as np
import pytest

from robotops import catalog, load_dataset
from robotops.hub import Hub
from robotops.report import audit
from robotops.transfer import fetch
from robotops.util import write


def test_download_with_hash(tmp_path, monkeypatch):
    from contextlib import contextmanager

    @contextmanager
    def fake(*a, **kw):
        url = "https://example.invalid/data"
        yield httpx.Response(200, content=b"test", request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "stream", fake)
    dst = tmp_path / "data"
    with pytest.raises(ValueError):
        fetch("https://example.invalid/data", "0" * 64, dst)
    assert not dst.exists()
    fetch("https://example.invalid/data", hashlib.sha256(b"test").hexdigest(), dst)
    assert dst.read_bytes() == b"test"


def test_shared_v3():
    c = catalog()
    if "mobile-0" not in c:
        pytest.skip("no local fixtures")
    d = load_dataset(c["mobile-0"].options["info"].parents[1])
    assert len(d) == 1 and len(d[0]) == 833 and len(d[0].cameras) == 4


def test_resume_fingerprint(tmp_path, monkeypatch):
    from robotops import report
    from robotops.data import Source

    p = tmp_path / "test.npz"
    np.savez(p, t=np.arange(4), x=np.arange(4))
    monkeypatch.setattr(
        report, "catalog", lambda: {"a": Source("a", "test", "title", p)}
    )
    folder = tmp_path / "check"
    x = audit(folder)
    assert x["rows"] == 4
    out = next((folder / "episodes").glob("*.json"))
    first = out.stat().st_mtime_ns
    audit(folder, resume=True)
    assert out.stat().st_mtime_ns == first
    np.savez(p, t=np.arange(5), x=np.arange(5))
    assert audit(folder, resume=True)["rows"] == 5


def test_video_json(tmp_path):
    with av.open(str(tmp_path / "scene.mp4"), mode="w") as container:
        stream = container.add_stream("libx264", rate=24)
        stream.cctx.width, stream.cctx.height = 64, 48
        for i in range(24):
            frame = av.VideoFrame.from_ndarray(
                np.full((48, 64, 3), i, np.uint8), format="rgb24"
            )
            container.mux(stream.encode(frame))
        container.mux(stream.encode(None))
    write(
        tmp_path / "scene.json",
        {"segments": [dict(start_ms=0, end_ms=500, label="hello")]},
    )
    d = load_dataset(tmp_path)
    assert len(d) == 1 and d[0].labels[0]["label"] == "hello"
    assert d[0].frame(0).width > 0


def test_invalid_model():
    with pytest.raises(ValueError):
        Hub("cpu").run("invalid", [np.ones((4, 4, 3), np.uint8)])


def save_legacy_deep(path):
    write(
        path / "summary.json",
        dict(total=2, completed=2, rows=3, deep=True, checks={"PASS": 4}),
    )
    for i in (1, 2):
        write(
            path / f"episodes/{i}.json",
            dict(
                id=str(i),
                family="sample",
                n=i,
                checks=[
                    dict(key=k, status="PASS", frames=[], count=0, note="")
                    for k in ("rows", "finite")
                ],
            ),
        )


def test_watch_finished(tmp_path, monkeypatch):
    from robotops.night import watch

    save_legacy_deep(tmp_path)
    assert watch(tmp_path) == 0


def test_watch_active(tmp_path, monkeypatch):
    from robotops import night

    write(
        tmp_path / "summary.json",
        dict(total=2, completed=1, rows=1, deep=True, checks={"PASS": 1}),
    )
    activity = iter([7654, None])
    monkeypatch.setattr(night, "running", lambda out: next(activity))
    monkeypatch.setattr(
        night.subprocess, "Popen", lambda *a, **k: pytest.fail("duplicate worker")
    )

    def finish(seconds):
        save_legacy_deep(tmp_path)

    monkeypatch.setattr(night.time, "sleep", finish)
    assert night.watch(tmp_path) == 0
