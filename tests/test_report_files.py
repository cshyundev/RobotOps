"""Preserve unrelated files and prior audit summaries on failed updates."""

import os

import pytest

from robotops import report
from robotops.util import read


def rows(key):
    return [
        dict(
            id=key,
            family="Local",
            n=3,
            clock="recorded",
            checks=[
                dict(
                    key="finite",
                    status="WARN",
                    note="candidate",
                    count=2,
                    frames=[0, 2],
                )
            ],
        )
    ]


@pytest.mark.parametrize("target", ["index.html", "summary.json"])
@pytest.mark.parametrize("prior", [True, False])
def test_partial_summary_install_is_rolled_back(tmp_path, monkeypatch, target, prior):
    if prior:
        report.summary(rows("old"), tmp_path, 1, False)

    def state():
        return {f.name: f.read_bytes() for f in tmp_path.iterdir()}

    initial = state()
    replace = os.replace

    def fail(source, dest):
        if dest == tmp_path / target:
            raise OSError("storage failure")
        return replace(source, dest)

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError, match="storage failure"):
        report.summary(rows("new"), tmp_path, 2, False)
    assert state() == initial


def test_preserve_existing_temp_file(tmp_path):
    sentinel = tmp_path / "index.tmp"
    sentinel.write_text("user text")
    report.summary(rows("demo"), tmp_path, 1, False)
    assert sentinel.read_text() == "user text"
    assert read(tmp_path / "summary.json")["completed"] == 1


@pytest.mark.parametrize("name", ["index.html", "summary.json"])
def test_refuse_redirected_report_files(tmp_path, name):
    keep = tmp_path / "notes"
    keep.write_text("do not change")
    (tmp_path / name).symlink_to(keep)
    with pytest.raises(ValueError):
        report.summary(rows("demo"), tmp_path, 1, False)
    assert keep.read_text() == "do not change"
    assert (tmp_path / name).is_symlink()


def test_detect_mixed_run_even_with_matching_counts(tmp_path, monkeypatch):
    import numpy as np

    from robotops import data, review
    from robotops.records import load_complete
    from robotops.util import write

    folder = tmp_path / "Validation"
    monkeypatch.setenv("ROBOTOPS_REPORTS", str(tmp_path))
    source = tmp_path / "signal.npz"

    def save(index):
        confidence = np.ones(5)
        confidence[index] = 0.1
        np.savez(source, t=np.arange(5), tracking_confidence=confidence)

    save(1)
    monkeypatch.setattr(
        report,
        "catalog",
        lambda: {"demo": data.Source("demo", "Local", "unit", source)},
    )
    prior = report.audit(folder)
    save(3)
    current = report.audit(folder, resume=True)
    assert prior["checks"] == current["checks"]
    write(folder / "summary.json", prior)
    with pytest.raises(ValueError, match="Summary"):
        load_complete(folder)
    assert not review.issues({})["report"]["consistent"]
    assert report.audit(folder, resume=True) == current
    assert review.issues({})["report"]["consistent"]
    assert load_complete(folder)[0]["checks"] == current["checks"]
