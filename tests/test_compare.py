import json
import sys

import pytest

from robotops import cli, report
from robotops.compare import compare, render_diff
from robotops.util import read, write


def audit(folder, status="PASS", *, name="E", key="data", note="", deep=False):
    folder.mkdir()
    item = dict(
        id=name,
        family="sample",
        clock="recorded",
        n=4,
        fingerprint="source",
        checks=[dict(key=key, status=status, note=note, count=0, frames=[])],
    )
    item["result_sha256"] = report._digest(item)
    write(folder / "selection.json", dict(ids=[name], deep=deep))
    write(folder / "episodes/e.json", item)
    report.summary([item], folder, 1, deep)
    return folder


@pytest.mark.parametrize(
    "before,after,kind,gate",
    [
        ("FAIL", "FAIL", "persistent", False),
        ("FAIL", "PASS", "improvement", True),
        ("FAIL", "WARN", "improvement", True),
        ("PASS", "FAIL", "regression", False),
        ("PASS", "WARN", "regression", False),
        ("WARN", "FAIL", "regression", False),
        ("WARN", "SKIP", "unverified", False),
        ("SKIP", "WARN", "new_issue", False),
        ("SKIP", "FAIL", "new_issue", False),
        ("PASS", "SKIP", "coverage_lost", False),
        ("SKIP", "PASS", "coverage_gained", True),
        ("WARN", "WARN", "persistent", True),
        ("PASS", "PASS", "unchanged", True),
        ("SKIP", "SKIP", "unchanged", True),
    ],
)
def test_transitions(tmp_path, before, after, kind, gate):
    r = compare(audit(tmp_path / "old", before), audit(tmp_path / "new", after))
    assert r["groups"][kind] == r["compared"] == 1
    assert (not r["gate_reasons"]) == gate


def test_absent_check_is_not_recovery(tmp_path):
    r = compare(
        audit(tmp_path / "old", "WARN"), audit(tmp_path / "new", "PASS", key="other")
    )
    assert r["groups"]["unverified"] == r["groups"]["coverage_gained"] == 1
    assert not r["groups"]["improvement"]


def test_different_audits_and_legacy(tmp_path):
    old = audit(tmp_path / "old", "WARN", deep=True)
    new = audit(tmp_path / "new", "PASS", name="other")
    f = old / "episodes/e.json"
    rec = read(f)
    rec.pop("result_sha256")
    write(f, rec)
    with pytest.raises(ValueError, match="digest"):
        compare(old, new)
    (old / "selection.json").unlink()
    r = compare(old, new)
    assert {"different_modes", "missing_digests", "different_episodes"} <= set(
        r["gate_reasons"]
    )
    assert len(r["episodes"]) == 2


@pytest.mark.parametrize(
    "damage",
    [
        "checksum",
        "summary",
        "duplicate",
        "incomplete",
        "selection",
        "missing",
        "duplicate check",
    ],
)
def test_bad_report(tmp_path, damage):
    old = audit(tmp_path / "old")
    new = audit(tmp_path / "new")
    f = old / "episodes/e.json"
    rec = read(f)
    header = old / "summary.json"
    if damage == "summary":
        write(header, dict(read(header), rows=6))
    if damage == "incomplete":
        write(header, dict(read(header), completed=0))
    if damage == "duplicate":
        write(f.with_name("extra.json"), rec)
    if damage == "selection":
        write(old / "selection.json", dict(ids=["other"], deep=False))
    if damage == "checksum":
        write(f, dict(rec, id="changed"))
    if damage == "missing":
        f.unlink()
    if damage == "duplicate check":
        rec["checks"] *= 2
        rec["result_sha256"] = report._digest(rec)
        write(f, rec)
    with pytest.raises(ValueError):
        compare(old, new)


def test_html_escaped_and_cli_gate(tmp_path, monkeypatch, capsys):
    old = audit(tmp_path / "old", "WARN")
    new = audit(tmp_path / "new", "WARN", note="<script>example()</script>")
    dest = tmp_path / "report.html"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "robotctl",
            "diff",
            str(old),
            str(new),
            "--html",
            str(dest),
            "--gate",
            "--summary",
        ],
    )
    with pytest.raises(SystemExit) as ex:
        cli.main()
    assert ex.value.code == 2
    result = json.loads(capsys.readouterr().out)
    assert "changes" not in result and result["gate_reasons"] == ["changed_issue"]
    assert "&lt;script&gt;example()" in dest.read_text()
    with pytest.raises(FileExistsError):
        render_diff(compare(old, new), dest)
