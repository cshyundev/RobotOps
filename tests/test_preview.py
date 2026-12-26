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
    assert "DINOv2" in s and "광류" in s and "-1.000" in s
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
