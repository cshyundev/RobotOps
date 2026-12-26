import numpy as np
import pytest

from robotops import data
from robotops.checks import validate


@pytest.fixture
def root(tmp_path, monkeypatch):
    for attr in ("W", "U", "STUDY", "BENCH"):
        monkeypatch.setattr(data, attr, tmp_path)
    return tmp_path


HEADER = "id,topic_ko,video,annotation,fps,frames,sha256\n"
GOOD = "good,ok,file.mp4,file.json,30,15,\n"


@pytest.mark.parametrize(
    "bad",
    [
        "bad,ok,bad.mp4,bad.json,NaN,5,",
        "bad,ok,bad.mp4,bad.json,0,5,",
        "bad,ok,bad.mp4,bad.json,15,-5,",
        "bad,ok,bad.mp4,bad.json,15,invalid,",
        "bad,ok,bad.mp4,,15,5,",
        "bad,ok,,a.json,15,5,",
        "bad,ok,bad.mp4",
        "bad,ok,bad.mp4,a.json,15,5,not-a-checksum",
    ],
)
def test_corrupt_row_does_not_hide_valid_episode(root, bad):
    (root / "manifest.csv").write_text(HEADER + bad + "\n" + GOOD)
    notes = []
    rows = data.catalog(custom={}, diagnostics=notes)
    assert list(rows) == ["bench-good"]
    assert notes[0]["episodes"] == 1 and notes[0]["status"] == "partial"
    assert "2" in notes[0]["error"]
    with pytest.warns(UserWarning, match="manifest.csv"):
        data.catalog(custom={})


@pytest.mark.parametrize(
    "broken", [b"\xff", b"", b"other\ndata\n", b"id,id,annotation\na,a,a\n"]
)
def test_bad_manifest_does_not_block_custom_source(root, broken):
    (root / "manifest.csv").write_bytes(broken)
    p = root / "ok.npz"
    p.touch()
    notes = []
    assert list(data.catalog(custom={"own": str(p)}, diagnostics=notes)) == ["own"]
    assert notes[0]["status"] == "unavailable" and notes[0]["error"]


def test_duplicate_bench_and_nested_ego_are_ambiguous(root):
    (root / "manifest.csv").write_text(
        HEADER + GOOD + GOOD + "other,ok,b.mp4,b.json,30,5,\n"
    )
    for folder in ["one", "two"]:
        path = root / "human_ego/raw" / folder / "run" / "a.hdf5"
        path.parent.mkdir(parents=True)
        path.touch()
    notes = []
    rows = data.catalog(custom={}, diagnostics=notes)
    assert list(rows) == ["bench-other"]
    assert {i["name"] for i in notes} == {"ego", "bench"}
    assert all("duplicate" in i["error"].lower() for i in notes)


def test_missing_declared_annotation_explicit_failure(root):
    options = dict(annotation=root / "missing.json")
    src = data.Source("clip", "SubtaskBench", "clip", root / "clip.mp4", options)
    episode = data.Episode(src, np.arange(3), "index")
    result = {r["key"]: r for r in validate(episode)}
    assert result["annotation.file"]["status"] == "FAIL"
    assert result["annotation.file"]["frames"] == []
    src.options.clear()
    assert "annotation.file" not in {r["key"] for r in validate(episode)}
