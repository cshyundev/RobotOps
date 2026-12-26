"""An audit from a different source revision must not masquerade as a cache hit."""

import json
import os
import sys

import numpy as np
import pytest

from robotops import cli, data, report
from robotops.util import read, write


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    rows = {}
    for id in ("A", "B"):
        path = tmp_path / (id + ".npz")
        np.savez(path, t=np.arange(5), x=np.ones(5))
        rows[id] = data.Source(id, "Local", id, path)
    monkeypatch.setattr(report, "catalog", lambda: rows)
    monkeypatch.setattr(cli, "catalog", lambda: rows)
    return rows


def test_detect_replacement_while_reader_is_open(catalog, tmp_path, monkeypatch):
    folder = tmp_path / "audit"
    path = catalog["A"].path

    def replace_source(src):
        episode = data.load(src)
        np.savez(path, t=np.arange(5), x=np.full(5, np.nan))
        return episode

    monkeypatch.setattr(report, "load", replace_source)
    result = report.audit(folder, ids=["A"])
    assert result["checks"] == {"FAIL": 1}
    record = next((folder / "episodes").glob("*.json"))
    failed = read(record)
    assert (
        "changed" in failed["checks"][0]["note"].lower() and "fingerprint" not in failed
    )
    monkeypatch.setattr(report, "load", data.load)
    assert report.audit(folder, resume=True)["checks"]["FAIL"] == 1
    finite = next(c for c in read(record)["checks"] if c["key"] == "finite")
    assert finite["frames"] == list(range(5))


def test_reuse_clean_rows_without_opening_media(catalog, tmp_path, monkeypatch):
    folder = tmp_path / "audit"
    first = report.audit(folder, deep=True)
    monkeypatch.setattr(
        report, "load", lambda _: pytest.fail("unchanged source opened")
    )
    assert report.audit(folder, resume=True, deep=True) == first


def test_only_changed_sources_are_opened(catalog, tmp_path, monkeypatch):
    folder = tmp_path / "audit"
    report.audit(folder)
    calls = []

    def count(src):
        calls.append(src.id)
        return data.load(src)

    monkeypatch.setattr(report, "load", count)
    catalog["A"].path.with_suffix(".mp4").touch()
    assert report.audit(folder, resume=True)["checks"]["FAIL"] == 1
    assert calls == ["A"]
    catalog["A"].path.with_suffix(".mp4").unlink()
    catalog["B"].options["length"] = 7
    report.audit(folder, resume=True)
    assert calls == ["A", "A", "B"]


def verify(folder, monkeypatch, capsys, code=0, flags=("--sources",)):
    capsys.readouterr()
    monkeypatch.setattr(
        sys, "argv", ["robotctl", "verify", "--audit", str(folder), *flags]
    )
    if code:
        with pytest.raises(SystemExit) as err:
            cli.main()
        assert err.value.code == code
    else:
        cli.main()
    return json.loads(capsys.readouterr().out)


def test_verify_current_sources_without_loading(catalog, tmp_path, monkeypatch, capsys):
    folder = tmp_path / "audit"
    report.audit(folder)

    def snapshot():
        return {
            f: (f.stat().st_mtime_ns, f.read_bytes())
            for f in folder.rglob("*")
            if f.is_file()
        }

    before = snapshot()
    monkeypatch.setattr(report, "load", lambda _: pytest.fail("source opened"))
    initial = verify(folder, monkeypatch, capsys)
    assert initial["consistent"] and initial["sources"]["matched"] == 2
    assert initial["sources"]["differences"] == []
    p = catalog["A"].path
    st = p.stat()
    np.savez(p, t=np.arange(5), x=np.zeros(5))
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
    del catalog["B"]
    result = verify(folder, monkeypatch, capsys, 2)
    assert result["consistent"] and result["sources"]["matched"] == 0
    assert result["sources"]["differences"] == [
        {"id": "A", "reason": "changed_source"},
        {"id": "B", "reason": "unavailable"},
    ]
    assert "sources" not in verify(folder, monkeypatch, capsys, flags=())
    assert snapshot() == before


def test_unverified_legacy_and_failed_readers(catalog, tmp_path, monkeypatch, capsys):
    folder = tmp_path / "audit"
    catalog["B"].path.write_bytes(b"broken")
    report.audit(folder)
    items = []
    for file in (folder / "episodes").glob("*.json"):
        row = read(file)
        if row["id"] == "A":
            row.pop("input_fingerprint", None)
            row.pop("rules_fingerprint", None)
            row["result_sha256"] = report._digest(row)
            write(file, row)
        items.append(row)
    report.summary(items, folder, 2, False)
    result = verify(folder, monkeypatch, capsys, 2)
    assert result["sources"]["differences"] == [
        {"id": "A", "reason": "legacy_fingerprint"},
        {"id": "B", "reason": "no_fingerprint"},
    ]


def test_source_flag_rejects_invalid_job_id(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["robotctl", "verify", "--sources", "1234"])
    with pytest.raises(SystemExit) as err:
        cli.main()
    assert err.value.code == 2 and "Invalid job id" in capsys.readouterr().err


def test_separate_validation_rules_from_source_files(
    catalog, tmp_path, monkeypatch, capsys
):
    from robotops import audit_inputs

    folder = tmp_path / "saved"
    report.audit(folder)
    monkeypatch.setattr(audit_inputs, "rules_fingerprint", lambda deep: "a" * 64)
    catalog["B"].options["length"] = 9
    result = verify(folder, monkeypatch, capsys, 2)
    assert result["sources"]["differences"] == [
        dict(id="A", reason="changed_rules"),
        dict(id="B", reason="changed_source_and_rules"),
    ]


def test_stamp_validation_after_nested_record_edit(
    catalog, tmp_path, monkeypatch, capsys
):
    folder = tmp_path / "saved"
    report.audit(folder)
    file = next((folder / "episodes").glob("*.json"))
    record = read(file)
    record["input_fingerprint"] = "b" * 64
    record["result_sha256"] = report._digest(record)
    write(file, record)
    from robotops.records import load_complete

    with pytest.raises(ValueError, match="fingerprint"):
        load_complete(folder)
    report.audit(folder, resume=True)
    assert verify(folder, monkeypatch, capsys)["sources"]["matched"] == 2


@pytest.mark.parametrize(
    "kind",
    [
        "npz_manifest",
        "zarr",
        "video_sidecar",
        "jpeg",
        "urdf",
        "derived",
        "shared_camera",
        "shared_info",
        "aloha",
    ],
)
def test_sidecar_and_directory_changes_are_tracked(tmp_path, monkeypatch, kind):
    from robotops.audit_inputs import input_fingerprint

    monkeypatch.setattr(data, "ROBOTS", tmp_path / "robots")
    monkeypatch.setattr(data, "U", tmp_path)
    src = data.Source("abc", "Local", "abc", tmp_path / "demo.npz")
    if kind == "npz_manifest":
        file = tmp_path / "metadata.json"
    if kind == "zarr":
        src.path = tmp_path / "unit.zarr"
        file = src.path / "video/index/0"
    if kind == "video_sidecar":
        src.path = tmp_path / "cam.mp4"
        file = tmp_path / "cam.json"
    if kind == "jpeg":
        src.family = "DexUMI"
        file = tmp_path / "demo/2.jpg"
    if kind == "urdf":
        src.family = "G1"
        src.path = tmp_path / "state.parquet"
        file = data.ROBOTS / "g1/g1_29dof.urdf"
    if kind == "derived":
        src.family = "UMI"
        src.options["ep"] = 7
        file = tmp_path / "reports/cup_007/robots/panda.npz"
    if kind in ("shared_camera", "shared_info"):
        src.family = "LeRobot"
        src.path = tmp_path / "state.parquet"
        src.options = dict(
            info=tmp_path / "meta/info.json",
            videos=dict(top=tmp_path / "videos/first.mp4"),
        )
        file = (
            src.options["info"]
            if kind == "shared_info"
            else src.options["videos"]["top"]
        )
    if kind == "aloha":
        src.family = "ALOHA"
        src.path = tmp_path / "example.parquet"
        file = tmp_path / "info.json"
    file.parent.mkdir(parents=True, exist_ok=True)
    before = input_fingerprint(src)
    file.write_bytes(b"old")
    first = input_fingerprint(src)
    assert before != first
    st = file.stat()
    other = tmp_path / "replacement"
    other.write_bytes(b"new")
    os.utime(other, ns=(st.st_atime_ns, st.st_mtime_ns))
    other.replace(file)
    assert input_fingerprint(src) != first


def test_job_audit_legacy_baseline_and_malformed_selections(
    catalog, tmp_path, monkeypatch
):
    from robotops.inputs import verify_audits

    monkeypatch.setattr(data, "catalog", lambda: catalog)

    folder = tmp_path / "step-00"
    report.audit(folder, ids=["A"])
    spec = {"steps": [dict(task="audit", ids=["A"])]}
    for plan in (None, [{}]):
        result = verify_audits(tmp_path, spec, plan)
        assert result["matched"] == 1 and not result["differences"]
        assert not result["steps"][0]["submission_checked"]
    for bad in (None, False, [], {}, {"A": "x"}, {"B": "0" * 64}, {"A": None}):
        with pytest.raises(ValueError, match="fingerprints"):
            verify_audits(tmp_path, spec, [dict(audit_sources=bad)])
    for step in (
        dict(ids=["B"]),
        dict(ids=["A", "A"]),
        dict(ids=[None]),
        dict(deep=True),
    ):
        with pytest.raises(ValueError, match="selection"):
            verify_audits(tmp_path, {"steps": [dict(task="audit", **step)]}, None)
