import numpy as np
import pytest

from robotops import review
from robotops.data import Source
from robotops.util import write


def test_review_isolates_bad_records(tmp_path, monkeypatch):
    monkeypatch.setenv("ROBOTOPS_REPORTS", str(tmp_path))
    monkeypatch.setattr(review, "STATE", tmp_path / "state")
    root = tmp_path / "Validation"
    write(
        root / "summary.json",
        dict(completed=1, total=1, rows=42, deep=False, checks={"FAIL": 1}),
    )
    write(
        root / "episodes/one.json",
        dict(
            id="old",
            checks=[
                dict(
                    key="finite",
                    status="FAIL",
                    count=40,
                    frames=list(range(40)),
                    note="nan",
                )
            ],
        ),
    )
    (root / "episodes/two.json").write_text("{")
    r = review.overview({})["reports"]["Validation"]
    assert r["unreadable"] == 1 and not r["issues"][0]["available"]
    assert r["issues"][0]["frames"] == list(range(12))


def test_nearest_excludes_same_and_missing(tmp_path, monkeypatch):
    monkeypatch.setenv("ROBOTOPS_REPORTS", str(tmp_path))
    index = [
        dict(id=k, frame=i)
        for k, i in zip(["q", "q", "d", "e", "d", "removed"], [5, 8, 2, 7, 4, 9])
    ]
    write(tmp_path / "Search/frames.json", dict(rows=index))
    np.save(
        tmp_path / "Search/embeddings.npy",
        np.array([[1, 0], [0, 1], [1, 0], [0, 1], [0.2, 0.8], [0, 1]], float),
    )
    rows = {x: Source(x, "Unit", x, tmp_path / x) for x in ("q", "d", "e")}
    ans = review.neighbors(rows, "q", 9)
    assert ans["reference"]["frame"] == 8
    assert [r["frame"] for r in ans["results"]] == [7, 4]
    np.save(tmp_path / "Search/embeddings.npy", np.zeros((5, 1)))
    with pytest.raises(ValueError):
        review.neighbors(rows, "q", 9)


def test_changed_or_missing_report_does_not_look_clean(tmp_path, monkeypatch):
    from robotops import report

    monkeypatch.setenv("ROBOTOPS_REPORTS", str(tmp_path))
    root = tmp_path / "Validation"
    write(
        root / "summary.json",
        dict(completed=1, total=1, rows=8, deep=False, checks={"FAIL": 1}),
    )
    file = root / "episodes/e.json"
    row = dict(
        id="test",
        n=8,
        checks=[dict(key="finite", status="FAIL", note="", count=1, frames=[1])],
    )
    row["result_sha256"] = report._digest(row)
    write(file, row)
    before = review.issues({})
    assert before["count"] == 1 and before["report"]["consistent"]
    row["checks"][0]["status"] = "PASS"
    write(file, row)
    changed = review.issues({})["report"]
    assert changed["unreadable"] == 1 and not changed["consistent"]
    file.unlink()
    assert not review.issues({})["report"]["consistent"]


def test_malformed_jobs_do_not_hide_healthy_ones(tmp_path, monkeypatch):
    monkeypatch.setattr(review, "STATE", tmp_path)
    monkeypatch.setenv("ROBOTOPS_REPORTS", str(tmp_path))
    for name, created in [("A", "now"), ("B", 99)]:
        write(
            tmp_path / "jobs" / name / "state.json",
            dict(id=name, created=created, status="completed", step=1, total=1),
        )
    write(
        tmp_path / "jobs/A/step-00/predictions.json",
        [dict(task="segment", frames=None)],
    )
    result = review.overview({})
    assert [j["id"] for j in result["jobs"]] == ["A"]
    assert not result["jobs"][0]["outputs"] and len(result["errors"]) == 2
