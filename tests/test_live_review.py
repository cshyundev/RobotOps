"""Do not present an active, mixed or interrupted checkpoint as a clean audit."""

import fcntl

import pytest

from robotops import report, review
from robotops.util import read, write


@pytest.fixture
def audit(tmp_path, monkeypatch):
    monkeypatch.setenv("ROBOTOPS_REPORTS", str(tmp_path))
    folder = tmp_path / "Validation"
    item = dict(
        id="trial",
        family="Local",
        n=3,
        clock="recorded",
        checks=[dict(key="clock", note="", status="PASS", count=0, frames=[])],
    )
    item["result_sha256"] = report._digest(item)
    write(folder / "episodes/one.json", item)
    report.summary([item], folder, 1, False)
    return folder


def details():
    info = review.issues({})["report"]
    assert info["complete"] is (info["state"] == "complete")
    assert bool(info["revision"]) is info["complete"]
    return info


def test_writer_with_previous_complete_checkpoint(audit):
    initial = details()
    assert initial["complete"] and initial["html_verified"]
    with (audit / ".audit.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        busy = details()
        assert busy["state"] == "running" and busy["consistent"]
        assert not busy["html_verified"]
    assert details()["revision"] == initial["revision"]


def test_overlapping_summary_replacement(audit, monkeypatch):
    original = review.check_html

    def replace(folder, header):
        # Same bytes in an atomic replacement still mean this was not a stable read.
        write(folder / "summary.json", header)
        return original(folder, header)

    monkeypatch.setattr(review, "check_html", replace)
    assert details()["state"] == "changed"


def test_pending_before_summary(audit):
    (audit / "summary.json").unlink()
    with (audit / ".audit.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        assert details()["total"] is None
        write(audit / "selection.json", dict(ids=["trial"], deep=False))
        info = details()
        assert info["total"] == 1 and info["state"] == "running"
    assert details()["state"] == "incomplete"
    write(audit / "selection.json", dict(ids=["trial"], deep=True))
    with pytest.raises(ValueError, match="mode"):
        details()


def test_interrupted_with_matching_partial_counts(audit):
    header = read(audit / "summary.json")
    write(audit / "summary.json", dict(header, total=2))
    info = details()
    assert info["consistent"] and info["state"] == "incomplete"


def test_html_drift_is_not_json_drift(audit):
    (audit / "index.html").unlink()
    status = details()
    assert (
        status["html_changed"]
        and status["state"] == "inconsistent"
        and status["consistent"]
    )
    header = read(audit / "summary.json")
    header.pop("html_sha256")
    write(audit / "summary.json", header)
    legacy = details()
    assert (
        legacy["complete"]
        and not legacy["html_verified"]
        and not legacy["html_changed"]
    )


def test_revision_changes_with_findings_even_when_counts_are_unchanged(audit):
    path = audit / "episodes/one.json"
    original = read(path)
    before = details()["revision"]
    original["checks"][0]["note"] = "changed"
    original["result_sha256"] = report._digest(original)
    write(path, original)
    assert details()["state"] == "inconsistent"
    report.summary([original], audit, 1, False)
    assert details()["revision"] != before


@pytest.mark.parametrize("value", [False, 2, -1, 1.0])
def test_bad_presentation_count(audit, value):
    header = read(audit / "summary.json")
    write(audit / "summary.json", dict(header, presentation_episodes=value))
    with pytest.raises(ValueError, match="presentation"):
        details()
