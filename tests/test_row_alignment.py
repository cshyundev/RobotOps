"""Time/ordinal identity must be checked before contrasting issue row numbers."""

import json
import sys

import numpy as np
import pytest

from robotops import cli, report
from robotops.compare import compare, render_diff
from robotops.data import Source
from robotops.records import load_complete
from robotops.util import read, write


@pytest.fixture
def audits(tmp_path, monkeypatch):
    p = tmp_path / "data.npz"
    src = Source("sample", "local", "sample", p)
    monkeypatch.setattr(report, "catalog", lambda: {"sample": src})

    def save(name, t=None, index=None, alerts=(1, 3)):
        folder = tmp_path / name
        arr = np.ones(5)
        arr[list(alerts)] = 0.1
        fields = {"timestamp": np.arange(5) if t is None else t, "arm_confidence": arr}
        if index is not None:
            fields["frame_index"] = index
        np.savez(p, **fields)
        report.audit(folder)
        return folder

    return save


def update(folder, **changes):
    f = next((folder / "episodes").glob("*.json"))
    rec = read(f)
    for k, v in changes.items():
        if v is ...:
            rec.pop(k, None)
        else:
            rec[k] = v
    rec["result_sha256"] = report._digest(rec)
    write(f, rec)
    report.summary(
        [rec], folder, 1, False, report._digest(read(folder / "selection.json"))
    )


@pytest.mark.parametrize(
    "other",
    [
        {"t": np.arange(5) + 30},
        {"t": [0.0, 1.0, 2.1, 3.0, 4.0]},
        {"index": np.arange(5) + 3},
        {"index": np.arange(5)},
    ],
)
def test_changed_axis_cannot_clear_old_warning(audits, other, tmp_path):
    result = compare(audits("a"), audits("b", alerts=(), **other))
    assert "different_axes" in result["gate_reasons"]
    assert result["alignment"]["axis"]["different"] == 1
    assert result["alignment_details"] == [
        dict(id="sample", axis="different", rules="same")
    ]
    assert result["frame_totals"]["cleared"] == 0
    assert result["frame_totals"]["uncompared_checks"] == 1
    assert all(row["frame_delta"] is None for row in result["changes"])
    html = tmp_path / "result.html"
    render_diff(result, html)
    assert "Timestamps or frame indices changed" in html.read_text()


@pytest.mark.parametrize(
    "other",
    [
        {"t": [0.0, 1.0, 1.0, 3.0, 4.0]},
        {"t": [0.0, 1.0, np.nan, 3.0, 4.0]},
        {"index": [0, 2, 3, 4, 5]},
        {"index": [0, 1, 2, 3]},
        {"index": np.full(5, False)},
    ],
)
def test_invalid_axes_suppress_positional_claims(audits, other):
    r = compare(audits("a"), audits("b", alerts=(), **other))
    assert r["alignment"]["axis"]["invalid"] == 1
    assert "invalid_axes" in r["gate_reasons"]
    assert not r["frame_totals"]["cleared"]


def test_equal_numbers_compare_across_byte_order_and_width(audits):
    before = audits("a", index=np.arange(5, dtype=">u4").reshape(5, 1))
    after = audits("b", t=np.arange(5, dtype=">f4"), index=np.arange(5), alerts=())
    r = compare(before, after, strict=True)
    assert not r["gate_reasons"] and not r["alignment_details"]
    assert r["frame_totals"]["cleared"] == 2
    assert r["alignment"]["axis"]["same"] == 1


def test_wide_timestamps_never_round_to_the_same_axis(audits):
    t = np.arange(5, dtype=np.uint64) + 2**63
    assert compare(audits("a", t=t), audits("b", t=t + 1))["gate_reasons"] == [
        "different_axes"
    ]


def test_legacy_alignment_is_explicit_and_optional(audits, monkeypatch, capsys):
    before = audits("before")
    after = audits("after", alerts=())
    update(before, axis_sha256=..., input_fingerprint=..., rules_fingerprint=...)
    old = compare(before, after)
    assert not old["gate_reasons"]
    assert old["alignment"]["axis"]["missing"] == 1
    assert old["frame_totals"]["cleared"] == 2
    monkeypatch.setattr(
        sys,
        "argv",
        ["robotctl", "diff", str(before), str(after), "--strict", "--summary"],
    )
    capsys.readouterr()
    with pytest.raises(SystemExit) as err:
        cli.main()
    assert err.value.code == 2
    result = json.loads(capsys.readouterr().out)
    assert set(result["gate_reasons"]) == {
        "missing_axis_fingerprints",
        "missing_rule_fingerprints",
    }
    assert result["frame_totals"]["cleared"] == 0
    assert not {"changes", "alignment_details", "episodes"} & result.keys()


def test_distinct_rules_can_be_gated_separately(audits, monkeypatch):
    before = audits("a")
    monkeypatch.setattr(report, "rules_fingerprint", lambda deep: "0" * 64)
    after = audits("b")
    assert not compare(before, after)["gate_reasons"]
    strict = compare(before, after, strict=True)
    assert strict["gate_reasons"] == ["different_rules"]
    assert strict["alignment"]["rules"]["different"] == 1


@pytest.mark.parametrize(
    "field,value",
    [
        ("axis_sha256", False),
        ("axis_sha256", ""),
        ("axis_sha256", "g" * 64),
        ("axis_sha256", []),
        ("axis_sha256", "0" * 63),
    ],
)
def test_invalid_axis_token_rejected(audits, field, value):
    path = audits("a")
    update(path, **{field: value})
    with pytest.raises(ValueError, match="axis"):
        load_complete(path)


def test_no_clock_on_either_side_is_not_a_match(audits):
    before = audits("before")
    after = audits("after", alerts=())
    for path in before, after:
        update(path, clock=None)
    for strict in False, True:
        r = compare(before, after, strict=strict)
        assert r["gate_reasons"] == ["invalid_axes"]
        assert r["frame_totals"]["uncompared_checks"] == 1
        assert r["frame_totals"]["cleared"] == 0


@pytest.mark.parametrize("strict", [False, True])
def test_legacy_html_explains_scope_and_exclusions(audits, tmp_path, strict):
    before = audits("old")
    after = audits("new", alerts=())
    update(before, axis_sha256=..., input_fingerprint=..., rules_fingerprint=...)
    html = tmp_path / "comparison.html"
    render_diff(compare(before, after, strict=strict), html)
    page = html.read_text()
    assert page.count("Missing evidence 1 recording") == 2
    assert "Review row data and validation rules" in page
    assert 'data-heading="Timestamps and frame indices"' in page
    assert 'data-heading="Validation rules"' in page
    assert 'id="reset"' in page
    assert "No matching items" in page
    if strict:
        assert "Strict mode excludes recordings without row fingerprints" in page
        assert "Gate blocked" in page and "Rows incomparable" in page
        assert "Cleared 2 rows" not in page
    else:
        assert "Default mode" in page
        assert "Gate passed" in page and "Cleared 2 rows" in page
