"""Source comparison covers the audit scope independently of the warning page."""

import fcntl
import json
import sys

import numpy as np
import pytest

from robotops import audit_inputs, cli, data, report, review, tools
from robotops.util import read, write


@pytest.fixture
def sources(tmp_path, monkeypatch):
    rows = {}
    for key in ("first", "second", "clean"):
        path = tmp_path / f"{key}.npz"
        extra = {} if key == "clean" else {"tracking_confidence": [0.96, 0.6, 0.95]}
        np.savez(path, timestamp=np.arange(3) * 0.1, **extra)
        rows[key] = data.Source(key, "Local", key, path)
    for module in (report, cli, tools):
        monkeypatch.setattr(module, "catalog", lambda: rows)
    folder = tmp_path / "Validation"
    monkeypatch.setenv("ROBOTOPS_REPORTS", str(tmp_path))
    report.audit(folder)
    return folder, rows


def test_sources_scope_ignores_issue_paging(sources):
    folder, rows = sources
    before = review.issues(rows)
    assert before["count"] == 2 and "sources" not in before["report"]
    rows["first"].path.unlink()
    rows.pop("clean")
    np.savez(rows["second"].path, timestamp=np.arange(4))
    result = review.issues(rows, limit=1, offset=1, sources=True)
    assert result["report"]["revision"] == before["report"]["revision"]
    assert result["items"][0]["source_status"] == "changed_source"
    assert result["report"]["sources"] == dict(
        matched=0,
        differences=[
            dict(id="clean", reason="unavailable"),
            dict(id="first", reason="unavailable"),
            dict(id="second", reason="changed_source"),
        ],
    )
    assert review.issues(rows, sources=True, key="none")["report"] == result["report"]
    missing = tools.list_issues(episode_id="clean", sources=True)
    assert missing["count"] == 0
    assert missing["report"]["sources"]["differences"] == [
        dict(id="clean", reason="unavailable")
    ]
    with pytest.raises(ValueError, match="No saved"):
        review.issues(rows, sources=True, episode="other")
    with pytest.raises(ValueError, match="boolean"):
        review.issues(rows, sources=1)


def test_cli_match_and_drift(sources, monkeypatch, capsys):
    _, rows = sources
    capsys.readouterr()
    monkeypatch.setattr(
        sys, "argv", ["robotctl", "issues", "--id", "first", "--sources"]
    )
    cli.main()
    first = json.loads(capsys.readouterr().out)
    assert first["items"][0]["source_status"] == "matched"
    assert first["report"]["sources"] == dict(matched=1, differences=[])
    rows["first"].path.touch()
    with pytest.raises(SystemExit) as ex:
        cli.main()
    assert ex.value.code == 2
    assert (
        json.loads(capsys.readouterr().out)["items"][0]["source_status"]
        == "changed_source"
    )


def test_running_or_changed_disallows_comparison(sources, monkeypatch):
    folder, rows = sources
    with (folder / ".audit.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with pytest.raises(ValueError, match="running"):
            review.issues(rows, sources=True)
    compare = audit_inputs.compare_sources

    def replace(*args):
        path = folder / "summary.json"
        write(path, read(path))
        return compare(*args)

    monkeypatch.setattr(audit_inputs, "compare_sources", replace)
    with pytest.raises(ValueError, match="changed"):
        review.issues(rows, sources=True)


def test_source_lookup_is_opt_in(sources, monkeypatch):
    _, rows = sources

    def unexpected(*args):
        pytest.fail("Read originals without source comparison")

    monkeypatch.setattr(audit_inputs, "compare_sources", unexpected)
    assert review.issues(rows)["count"] == 2
