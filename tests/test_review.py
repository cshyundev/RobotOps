import numpy as np
import pytest

from robotops import jobs, review
from robotops.data import Source
from robotops.util import write


def test_review_isolates_bad_records(tmp_path, monkeypatch):
    monkeypatch.setenv("ROBOTOPS_REPORTS", str(tmp_path))
    monkeypatch.setattr(jobs, "ROOT", tmp_path / "state/jobs")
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
    monkeypatch.setattr(jobs, "ROOT", tmp_path / "jobs")
    monkeypatch.setenv("ROBOTOPS_REPORTS", str(tmp_path))
    for name, created in [("a" * 16, "now"), ("b" * 16, 99)]:
        write(
            tmp_path / "jobs" / name / "state.json",
            dict(id=name, created=created, status="completed", step=1, total=1),
        )
    write(
        jobs.job("a" * 16) / "step-00/predictions.json",
        [dict(task="segment", frames=None)],
    )
    result = review.overview({})
    assert [j["id"] for j in result["jobs"]] == ["a" * 16]
    assert not result["jobs"][0]["outputs"] and len(result["errors"]) == 2


@pytest.fixture
def findings(tmp_path, monkeypatch):
    from robotops.records import _digest
    from robotops.report import summary

    monkeypatch.setenv("ROBOTOPS_REPORTS", str(tmp_path))
    folder = tmp_path / "Validation"
    checks = [
        dict(
            status="WARN",
            key="confidence",
            count=25,
            frames=list(range(0, 50, 2)),
            note="test",
        ),
        dict(status="FAIL", key="missing", count=0, frames=[], note="whole episode"),
    ]
    item = dict(id="one", family="Local", clock="recorded", n=50, checks=checks)
    item["result_sha256"] = _digest(item)
    file = folder / "episodes/one.json"
    write(file, item)
    summary([item], folder, 1, False)
    return file


def test_page_through_issue_frames(findings):
    first = review.issues({}, limit=1)
    assert first["count"] == 2 and first["items"][0]["key"] == "missing"
    assert first["items"][0]["next_frame_offset"] is None
    result = review.issues({}, episode="one", key="confidence")
    assert result["count"] == 1
    issue = result["items"][0]
    assert not issue["available"] and issue["count"] == 25
    assert issue["frames"] == list(range(0, 24, 2)) and issue["frame_offset"] == 0
    assert issue["next_frame_offset"] == 12
    second = review.issues({}, offset=1, frame_offset=12, frame_limit=12)["items"][0]
    assert (
        second["frames"] == list(range(24, 48, 2)) and second["next_frame_offset"] == 24
    )
    last = review.issues({}, key="confidence", frame_offset=24)["items"][0]
    assert last["frames"] == [48] and last["next_frame_offset"] is None
    assert issue["revision"] == last["revision"] == second["revision"]
    assert review.issues({}, key="unknown")["count"] == 0
    past = review.issues({}, key="confidence", frame_offset=25)["items"][0]
    assert not past["frames"] and past["next_frame_offset"] is None


@pytest.mark.parametrize(
    "options",
    [
        dict(frame_limit=0),
        dict(frame_limit=101),
        dict(frame_offset=-1),
        dict(frame_limit=True),
        dict(frame_offset=0.5),
        dict(offset=-1),
        dict(limit=0),
    ],
)
def test_issue_page_bounds(findings, options):
    with pytest.raises(ValueError):
        review.issues({}, **options)


def test_issue_cli_pages_within_a_single_finding(findings, monkeypatch, capsys):
    import json
    import sys

    from robotops import cli

    monkeypatch.setattr(cli, "catalog", lambda: {})
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "robotctl",
            "issues",
            "--id",
            "one",
            "--key",
            "confidence",
            "--frame-limit",
            "3",
            "--frame-offset",
            "21",
        ],
    )
    cli.main()
    issue = json.loads(capsys.readouterr().out)["items"][0]
    assert issue["frames"] == [42, 44, 46] and issue["next_frame_offset"] == 24
