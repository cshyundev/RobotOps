"""Camera failures must remain navigable and verifiable at episode granularity."""

from types import SimpleNamespace

import av
import numpy as np
import pytest
from PIL import Image

from robotops import data, report, validate
from robotops.records import load_complete, validate_record


def episode(path, camera, *, shared=False, offset=0, n=3):
    src = data.Source("clip", "Local", "clip", path, dict(shared=shared))
    return data.Episode(
        src,
        np.arange(n) / 30,
        "recorded",
        cameras={"eye": camera},
        meta={"offsets": {"eye": offset}},
    )


def checked(ep, deep=True):
    result = validate(ep, deep=deep)
    validate_record(
        dict(id="clip", family="Local", n=len(ep), checks=result), selected=False
    )
    return {c["key"]: c for c in result}


def test_broken_and_missing_jpegs_are_one_finding(tmp_path):
    folder = tmp_path / "jpg"
    folder.mkdir()
    Image.new("RGB", (8, 8)).save(folder / "0.jpg")
    (folder / "2.jpg").write_bytes(b"not a jpeg")
    e = episode(tmp_path / "clip.npz", folder)
    assert checked(e, False)["video.eye"]["frames"] == [1]
    assert checked(e)["video.eye"]["frames"] == [1, 2]


def test_invalid_extra_camera_rows_are_reported_without_outside_links(
    tmp_path, monkeypatch
):
    path = tmp_path / "clip.npz"
    rgb = np.zeros((5, 4, 4, 3), float)
    rgb[[1, 4], 0, 0, 0] = np.nan
    np.savez(path, t=np.arange(3) / 30, rgb=rgb)
    src = data.Source("clip", "Local", "clip", path)
    monkeypatch.setattr(report, "catalog", lambda: {"clip": src})
    out = tmp_path / "report"
    assert report.audit(out)["checks"]["FAIL"] == 1
    record = load_complete(out)[2]["clip", "video.rgb"]
    assert record["count"] == 1 and record["frames"] == [1]
    assert "5" in record["note"] and "시연 밖" in record["note"]


def fake_video(monkeypatch, points, *, max_frames=None):
    class Container:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        streams = SimpleNamespace(
            video=[SimpleNamespace(cctx=SimpleNamespace(), frames=len(points))]
        )

        def decode(self, stream):
            for i, pts in enumerate(points):
                if max_frames is not None and i >= max_frames:
                    raise OSError("corrupt unrelated episode")
                yield SimpleNamespace(pts=pts)

    monkeypatch.setattr(av, "open", lambda _: Container())


@pytest.mark.parametrize(
    "pts,bad",
    [
        ([0, 0, 0, 1, 2, 3, 3], []),
        ([0, 1, 2, 2, 4, 5, 6], [1]),
        ([0, 1, None, 3, 4, 5, 6], [0]),
        ([0, 1, 2, 4, None, 6, 7], [2]),
    ],
)
def test_shared_stream_pts_are_local(tmp_path, monkeypatch, pts, bad):
    fake_video(monkeypatch, pts)
    path = tmp_path / "shared.mp4"
    ep = episode(path, path, shared=True, offset=2)
    result = checked(ep)
    assert result["pts.eye"]["frames"] == bad
    assert result["video.eye"]["status"] == "PASS"


def test_shared_decode_stops_after_selected_rows(tmp_path, monkeypatch):
    path = tmp_path / "shared.mp4"
    fake_video(monkeypatch, range(12), max_frames=6)
    result = checked(episode(path, path, shared=True, offset=3))
    assert result["video.eye"]["status"] == "PASS"
    assert result["pts.eye"]["status"] == "PASS"


def test_first_pts_and_extra_video_rows(tmp_path, monkeypatch):
    path = tmp_path / "solo.mp4"
    fake_video(monkeypatch, [None, 1, 2, 2, 2])
    result = checked(episode(path, path))
    assert result["video.eye"]["status"] == "FAIL"
    assert result["pts.eye"]["frames"] == [0]


@pytest.mark.parametrize("offset", [True, False, -1, 1.0])
def test_bad_media_offset_is_not_used(tmp_path, offset):
    path = tmp_path / "unit.npz"
    result = checked(
        episode(path, np.zeros((6, 4, 4, 3), np.uint8), shared=True, offset=offset)
    )
    assert result["video.eye"]["status"] == "FAIL"


@pytest.mark.parametrize(
    "length,missing", [(1, [0, 1, 2]), (3, [1, 2]), (4, [2]), (5, [])]
)
def test_shared_stream_marks_missing_local_rows(tmp_path, monkeypatch, length, missing):
    path = tmp_path / "short.mp4"
    fake_video(monkeypatch, range(length))
    result = checked(episode(path, path, shared=True, offset=2))
    assert result["video.eye"]["frames"] == missing
    assert result["video.eye"]["status"] == ("FAIL" if missing else "PASS")
    assert result["pts.eye"]["status"] == ("SKIP" if length <= 2 else "PASS")
    assert f"{3 - len(missing)}/3" in result["video.eye"]["note"]


def test_mixed_short_and_invalid_rgb(tmp_path):
    path = tmp_path / "short.npz"
    camera = np.zeros((2, 2, 2, 3), float)
    camera[0, 0, 0] = np.nan
    assert checked(episode(path, camera, n=4))["video.eye"]["frames"] == [0, 2, 3]
