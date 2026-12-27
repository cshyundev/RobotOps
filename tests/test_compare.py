import json
import sys

import pytest

from robotops import cli, report
from robotops.compare import compare, render_diff
from robotops.util import read, write


def audit(
    folder,
    status="PASS",
    *,
    name="E",
    key="data",
    note="",
    deep=False,
    n=4,
    frames=(),
    clock="recorded",
):
    folder.mkdir()
    item = dict(
        id=name,
        family="sample",
        clock=clock,
        n=n,
        fingerprint="source",
        checks=[
            dict(
                key=key,
                status=status,
                note=note,
                count=len(frames),
                frames=list(frames),
            )
        ],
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


@pytest.mark.parametrize(
    "damage",
    [
        "count",
        "duplicate_frame",
        "out_of_range",
        "order",
        "pass_frames",
        "skip_frames",
        "duplicate_check",
        "negative",
        "flag",
        "non_integer_count",
        "non_integer_frame",
        "missing_digest",
        "missing_pair",
        "bad_selection",
        "changed_family_totals",
        "presentation",
    ],
)
def test_diff_and_review_share_consistency_checks(tmp_path, monkeypatch, damage):
    from robotops import review

    monkeypatch.setenv("ROBOTOPS_REPORTS", str(tmp_path))
    folder = audit(tmp_path / "Validation", "WARN")
    other = audit(tmp_path / "copy", "WARN")
    record = folder / "episodes/e.json"
    header = folder / "summary.json"
    item = read(record)
    check = item["checks"][0]
    summary = read(header)
    if damage in (
        "count",
        "duplicate_frame",
        "order",
        "out_of_range",
        "negative",
        "flag",
        "non_integer_frame",
    ):
        frames = {
            "count": [0, 1],
            "duplicate_frame": [1, 1],
            "order": [2, 1],
            "out_of_range": [4],
            "negative": [-1],
            "flag": [True],
            "non_integer_frame": [1.0],
        }[damage]
        check.update(frames=frames, count=len(frames) if damage != "count" else 1)
    if damage == "non_integer_count":
        check.update(count=False)
    if damage in ("pass_frames", "skip_frames"):
        status = damage.split("_")[0].upper()
        check.update(status=status, count=1, frames=[0])
        summary["checks"] = {status: 1}
        summary["families"]["sample"].pop("WARN")
        summary["families"]["sample"].update({status: 1, "ep_warn": 0})
    if damage == "duplicate_check":
        item["checks"] *= 2
        summary["checks"]["WARN"] = 2
        summary["families"]["sample"]["WARN"] = 2
    if damage == "bad_selection":
        write(folder / "selection.json", dict(ids=["other"], deep=False))
    if damage == "changed_family_totals":
        summary["families"]["sample"]["n"] += 1
    if damage == "presentation":
        summary["presentation_episodes"] = 1
    item["result_sha256"] = report._digest(item)
    if damage in ("missing_digest", "missing_pair"):
        del item["result_sha256"]
        if damage == "missing_pair":
            del item["fingerprint"]
    write(record, item)
    write(header, summary)
    view = review.issues({})
    assert not view["report"]["consistent"]
    with pytest.raises(ValueError):
        compare(folder, other)


def test_legacy_reader_record_has_no_digest_and_cannot_pass_gate(tmp_path):
    folder = audit(tmp_path / "reader", "FAIL", key="reader")
    f = folder / "episodes/e.json"
    item = read(f)
    del item["fingerprint"], item["result_sha256"]
    item.update(n=0)
    write(f, item)
    report.summary([item], folder, 1, False)
    result = compare(folder, folder)
    assert result["before"]["without_digest"] == 1
    assert "missing_digests" in result["gate_reasons"]


def test_shift_beyond_first_eight_visible_in_html(tmp_path):
    old = audit(tmp_path / "a", "WARN", n=100, frames=[*range(8), 39, 40, 41, 79])
    new = audit(tmp_path / "b", "WARN", n=100, frames=[*range(8), 45, 46, 47, 81])
    result = compare(old, new)
    assert result["frame_totals"] == dict(
        added=4, cleared=4, retained=8, compared_checks=1, uncompared_checks=0
    )
    assert result["changes"][0]["frame_delta"] == dict(
        added=[45, 46, 47, 81], cleared=[39, 40, 41, 79], retained=8
    )
    dst = tmp_path / "diff.html"
    render_diff(result, dst)
    html = dst.read_text()
    assert "45–47, 81" in html and "39–41, 79" in html
    assert 'data-added="1"' in html and "new flagged rows" in html


@pytest.mark.parametrize(
    "override",
    [
        {"n": 5},
        {"clock": "presentation"},
        {"clock": None},
        {"key": "other"},
        {"status": "SKIP"},
        {"name": "alt"},
    ],
)
def test_unknown_frame_alignment_is_not_recovery(tmp_path, override):
    old = audit(tmp_path / "a", "WARN", frames=[0, 2])
    new = audit(tmp_path / "b", **override)
    result = compare(old, new)
    assert all(c["frame_delta"] is None for c in result["changes"])
    assert result["frame_totals"]["cleared"] == 0
    assert result["frame_totals"]["uncompared_checks"] == 1
    assert result["gate_reasons"]


@pytest.mark.parametrize(
    "before,after,old_frames,new_frames,added,cleared,retained,gate_pass",
    [
        ("FAIL", "WARN", [1, 2], [2, 3], [3], [1], 1, False),
        ("FAIL", "WARN", [1, 2], [2], [], [1], 1, True),
        ("WARN", "PASS", [0, 1], [], [], [0, 1], 0, True),
        ("PASS", "WARN", [], [0, 1], [0, 1], [], 0, False),
        ("WARN", "WARN", [1], [1], [], [], 1, True),
        ("WARN", "WARN", [0, 1], [1], [], [0], 1, False),
    ],
)
def test_frame_delta_gate(
    tmp_path, before, after, old_frames, new_frames, added, cleared, retained, gate_pass
):
    r = compare(
        audit(tmp_path / "a", before, frames=old_frames),
        audit(tmp_path / "b", after, frames=new_frames),
    )
    assert r["changes"][0]["frame_delta"] == dict(
        added=added, cleared=cleared, retained=retained
    )
    assert (not r["gate_reasons"]) == gate_pass
    assert ("new_affected_frames" in r["gate_reasons"]) == bool(added)
