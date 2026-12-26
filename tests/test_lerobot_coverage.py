import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from robotops import catalog, data, load, validate
from robotops.util import write


@pytest.fixture
def partial(tmp_path, monkeypatch):
    for attr in ["W", "BENCH", "U", "STUDY"]:
        monkeypatch.setattr(data, attr, tmp_path)
    root = tmp_path / "raw/mobile/mumi_pantry_unpack"
    write(
        root / "meta/info.json",
        dict(
            total_episodes=2,
            fps=30,
            features={
                "observation.images.main": {"dtype": "video"},
                "timestamp": {"dtype": "float32"},
            },
        ),
    )
    meta = root / "meta/episodes/chunk-000/file-000.parquet"
    meta.parent.mkdir(parents=True)
    pq.write_table(
        pa.Table.from_pylist(
            [
                {
                    "episode_index": i,
                    "data/chunk_index": 0,
                    "data/file_index": i,
                    "length": 3,
                }
                for i in range(2)
            ]
        ),
        meta,
    )
    p = root / "data/chunk-000/file-000.parquet"
    p.parent.mkdir(parents=True)
    pq.write_table(
        pa.table({"episode_index": [0] * 3, "timestamp": [0.0, 0.1, 0.2]}), p
    )
    return root


def test_subset_coverage(partial):
    details = []
    rows = catalog(custom={}, diagnostics=details)
    assert len(rows) == 1
    assert details[0]["episodes"] == 1 and details[0]["declared"] == 2
    assert details[0]["status"] == "partial"
    details = []
    assert "tmp-0" in catalog(custom={"tmp": str(partial)}, diagnostics=details)
    assert next(x for x in details if x["name"] == "tmp")["declared"] == 2


def test_missing_camera_metadata(partial):
    episode = load(data.lerobot(partial)[0])
    c = {x["key"]: x for x in validate(episode)}
    assert c["video.main"]["status"] == "FAIL"


def test_unreadable_builtin_does_not_hide_other_roots(partial, tmp_path):
    (partial / "meta/info.json").write_text("{")
    details = []
    path = tmp_path / "ok.npz"
    path.touch()
    rows = catalog(custom={"other": str(path)}, diagnostics=details)
    assert list(rows) == ["other"]
    assert details[0]["status"] == "unavailable"


def test_negative_camera_offset(partial):
    e = load(data.lerobot(partial)[0])
    import numpy as np

    e.cameras["main"] = np.zeros((3, 2, 2, 3), np.uint8)
    e.meta["offsets"]["main"] = -1
    r = {x["key"]: x for x in validate(e)}
    assert r["video.main"]["status"] == "FAIL"
