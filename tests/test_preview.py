from pathlib import Path

import numpy as np
import pytest

from robotops import preview
from robotops.data import Episode, Source
from robotops.util import read, sha, write


@pytest.fixture
def results(tmp_path, monkeypatch):
    e = Episode(
        Source("sample", "Example", "Test", Path("example.npz")),
        np.array([0.0, 0.2, 0.7]),
        "recorded",
        cameras={"rgb": np.zeros((3, 32, 48, 3), np.uint8)},
    )
    monkeypatch.setattr(preview, "load", lambda k: e)
    meta = []
    for task, arr in [
        (
            "embedding",
            np.array([[1.0, 0.0], [0.0, 1.0], [-1.0, 0.0]], dtype=np.float32),
        ),
        ("flow", np.zeros((2, 32, 48, 2), dtype=np.float32)),
    ]:
        file = tmp_path / (task + ".npy")
        np.save(file, arr)
        meta.append(
            dict(
                task=task,
                episode="sample",
                frames=[0, 1, 2],
                camera="rgb",
                device="cpu",
                shape=list(arr.shape),
                revision="test",
                cache_hit=False,
                sha256=sha(file),
            )
        )
    write(tmp_path / "predictions.json", meta)
    return tmp_path, e


def test_preview_embeds_motion_and_similarity(results):
    root, _ = results
    out = root / "view.html"
    preview.render(root, out)
    s = out.read_text()
    assert "DINOv2" in s and "Optical flow" in s and "-1.000" in s
    assert "0 → 1" in s and "1 → 2" in s


@pytest.mark.parametrize("kind", ["edited", "mismatched", "wrong_shape", "nan"])
def test_invalid_preview_preserves_previous(results, kind):
    root, _ = results
    out = root / "view.html"
    out.write_text("keep")
    f = root / "predictions.json"
    m = read(f)
    data = root / "embedding.npy"
    if kind == "mismatched":
        m[1]["camera"] = "missing"
    if kind == "wrong_shape":
        m[0]["shape"] = [2, 2]
    if kind == "edited":
        np.save(data, np.ones((3, 2)))
    if kind == "nan":
        np.save(data, np.full((3, 2), np.nan))
        m[0]["sha256"] = sha(data)
    write(f, m)
    with pytest.raises(ValueError):
        preview.render(root, out)
    assert out.read_text() == "keep"


def test_source_changed(results):
    root, e = results
    manifest = root / "predictions.json"
    meta = read(manifest)
    for row in meta:
        row["images_sha256"] = [preview.image_digest(e.frame(i)) for i in range(3)]
    write(manifest, meta)
    e.cameras["rgb"][1, 0, 0] = 255
    with pytest.raises(ValueError, match="changed"):
        preview.render(root, root / "view.html")


def test_source_changed_outside_preview_limit(results):
    root, e = results
    e.t = np.arange(17)
    e.cameras["rgb"] = np.zeros((17, 32, 48, 3), np.uint8)
    file = root / "embedding.npy"
    np.save(file, np.ones((17, 2)))
    manifest = root / "predictions.json"
    row = read(manifest)[0]
    row.update(
        shape=[17, 2],
        frames=list(range(17)),
        sha256=sha(file),
        images_sha256=[preview.image_digest(e.frame(j)) for j in range(17)],
    )
    write(manifest, [row])
    e.cameras["rgb"][16, 0, 0] = 255
    with pytest.raises(ValueError, match="frame 16"):
        preview.render(root, root / "view.html")


def test_segment_summary_from_actual_masks(results):
    root, e = results
    manifest = root / "predictions.json"
    data = np.zeros((3, 32, 48), np.uint8)
    data[1, 2, 3] = 1
    file = root / "segment.npy"
    np.save(file, data)
    row = read(manifest)[0]
    row.update(task="segment", shape=list(data.shape), sha256=sha(file))
    write(manifest, [row])
    dest = root / "view.html"
    preview.render(root, dest)
    assert "Empty masks 2 / 3" in dest.read_text()
    row["foreground_pixels"] = [0, 0, 0]
    write(manifest, [row])
    with pytest.raises(ValueError, match="pixel count"):
        preview.render(root, dest)
    data[2, 4, 5] = 2
    np.save(file, data)
    row.update(sha256=sha(file))
    write(manifest, [row])
    with pytest.raises(ValueError, match="binary"):
        preview.render(root, dest)


def test_legacy_offscreen_track_not_drawn_after_return(results):
    root, _ = results
    manifest = root / "predictions.json"
    data = np.array([[[5, 5, 1]], [[48, 4, 1]], [[47, 5, 1]]], dtype=np.float32)
    file = root / "track.npy"
    np.save(file, data)
    row = read(manifest)[0]
    row.update(task="track", shape=list(data.shape), sha256=sha(file))
    write(manifest, [row])
    preview.render(root, root / "out.html")
    text = (root / "out.html").read_text()
    assert text.count("Outside frame 1 excluded") == 2
    assert text.count("Valid tracks 0 / 1") == 2
    data[1, 0, 2] = 0
    np.save(file, data)
    row["sha256"] = sha(file)
    write(manifest, [row])
    with pytest.raises(ValueError, match="visibility"):
        preview.render(root, root / "out.html")


def test_preview_batch_schedule(results):
    root, _ = results
    path = root / "predictions.json"
    rows = read(path)
    rows[0].update(batch_requested=3, batch_sizes=[1, 2], batch_split=True)
    write(path, rows)
    out = root / "index.html"
    preview.render(root, out)
    assert "3 / 1, 2 · Split due to memory limits" in out.read_text()
    rows[0]["batch_sizes"] = [3, 2]
    write(path, rows)
    with pytest.raises(ValueError, match="batches"):
        preview.render(root, out)


def test_replay_reuses_one_cursor_and_releases_on_error(results, monkeypatch):
    root, _ = results
    calls = []

    class Cursor:
        def __init__(self):
            calls.append("open")

        def frame(self, e, i, cam):
            calls.append(i)
            if i == 2:
                raise ValueError("failed to decode")
            return e.frame(i, cam)

        def close(self):
            calls.append("close")

    monkeypatch.setattr(preview, "Playback", Cursor)
    with pytest.raises(ValueError, match="decode"):
        preview.render(root, root / "out.html")
    assert calls == ["open", 0, 1, 2, "close"] and not (root / "out.html").exists()


def test_mobile_preview_keeps_long_camera_and_images_visible(results):
    browser_api = pytest.importorskip("playwright.sync_api")
    folder, e = results
    camera = "head_main_stereo_right_camera_long_name"
    e.cameras[camera] = e.cameras.pop("rgb")
    meta = read(folder / "predictions.json")
    for row in meta:
        row["camera"] = camera
        row["revision"] = "a" * 40
    write(folder / "predictions.json", meta)
    out = folder / "report.html"
    preview.render(folder, out)
    with browser_api.sync_playwright() as p:
        if not Path(p.chromium.executable_path).is_file():
            pytest.skip("no local Chromium")
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(out.as_uri())
        assert page.locator("img").count() == 5
        for w in [320, 390, 700, 1440]:
            page.set_viewport_size(dict(width=w, height=860))
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
            assert page.evaluate(
                "Array.from(document.images).every(x=>x.naturalWidth>0 && x.getBoundingClientRect().right<=innerWidth)"
            )
        browser.close()
