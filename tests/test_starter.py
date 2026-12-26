import numpy as np
import pytest
import yaml

from robotops import demo, signals
from robotops.data import load_dataset
from robotops.hub import Hub


def test_cpu_recipe_tracks_visible_disk(tmp_path):
    folder = tmp_path / "합성 시연"
    info = demo.export_project(folder)
    episode = load_dataset(folder / info["dataset"])[0]
    assert len(episode) == info["rows"] == 120
    assert episode.clock == "recorded"
    assert episode.cameras["top"].shape == (120, 240, 400, 3)
    assert episode.cameras["top"].dtype == np.uint8
    report = signals.verify_signals(folder / "signals")
    assert report["clock"] == "nominal"
    assert report["labels"] == report["channels"] == 3
    job = yaml.safe_load((folder / info["job"]).read_text(encoding="utf-8"))
    audit, infer = job["steps"]
    assert audit["ids"] == [infer["id"]] == ["puck"]
    assert infer["device"] == "cpu"
    assert infer["models"] == ["flow", "track", "segment"]
    rows = infer["frames"]
    assert rows == report["issues"][0]["frames"] == [57, 58, 59]
    masks = Hub("cpu", tmp_path / "cache").run(
        "segment",
        [episode.frame(k, infer["camera"]) for k in rows],
        box=infer["box"],
        foreground_disks=infer["foreground_disks"],
    )
    # Compare with the projected top surface, excluding the two gripper fingers.
    y, x = np.indices((240, 400)) * 2 + 0.5
    for k, mask in zip(rows, masks, strict=True):
        px, py, _ = episode.arrays["tcp_xyz"][k]
        cx = int(158 + 484 * (px - 0.10) / 0.36)
        cy = int(260 - (py - 0.20) * 1300)
        half = int(episode.arrays["gripper_width_m"][k] * 770)
        disk = (x - cx) ** 2 + (y - cy) ** 2 <= 44**2
        disk &= ~((abs(x - cx) >= half) & (y < cy + 24))
        pixels = mask.astype(bool)
        assert (pixels & disk).sum() / (pixels | disk).sum() > 0.8


def test_export_project_preserves_existing_paths(tmp_path):
    dest = tmp_path / "project"
    dest.mkdir()
    with pytest.raises(FileExistsError):
        demo.export_project(dest)
    link = tmp_path / "link"
    link.symlink_to(tmp_path / "missing")
    with pytest.raises(FileExistsError):
        demo.export_project(link)
    assert link.is_symlink() and not link.exists()
    assert list(dest.iterdir()) == []


def test_failed_export_never_publishes_incomplete_project(tmp_path, monkeypatch):
    def fail(*args, **kwargs):
        raise OSError("no space")

    monkeypatch.setattr(signals, "export_signals", fail)
    with pytest.raises(OSError, match="no space"):
        demo.export_project(tmp_path / "project")
    assert list(tmp_path.iterdir()) == []
