import fcntl
from pathlib import Path

import numpy as np
import pytest

from robotops import data, jobs, report
from robotops.planning import config, plan
from robotops.util import read


@pytest.mark.parametrize(
    "step",
    [
        dict(task="audit", ids=[]),
        dict(task="audit", ids=["a", "a"]),
        dict(task="audit", deep="no"),
        dict(task="audit", ids="all"),
        dict(task="audit", ep="typo"),
        dict(task="command", argv=["true"], timeout_s=-1),
        dict(task="infer", id="a", frames=[1.8], models=["depth"]),
        dict(task="infer", id="a", frames=[True], models=["depth"]),
        dict(task="infer", id="a", models=["flow"], frames=[5, 5]),
        dict(task="infer", id="a", models=["invalid"]),
        dict(task="infer", id="a", models=["segment"]),
        dict(task="infer", id="a", models=["track"], frames=[3, 2]),
        dict(task="infer", id="a", model="depth"),
        dict(task="infer", id="a", models=["depth"], revisions={"depth": "main"}),
    ],
)
def test_reject_invalid(step):
    with pytest.raises(ValueError, match="steps"):
        config({"steps": [step]})


@pytest.fixture
def source(tmp_path, monkeypatch):
    p = tmp_path / "data.npz"
    np.savez(p, t=np.arange(3), rgb=np.zeros((3, 8, 8, 3), np.uint8))
    c = {"demo": data.Source("demo", "Local", "demo", p)}
    monkeypatch.setattr(data, "catalog", lambda: c)
    monkeypatch.setattr(report, "catalog", lambda: c)
    return c


def test_verify_selection(source):
    original = dict(
        steps=[
            dict(task="audit"),
            dict(task="infer", id="demo", models=["segment"], box=[0, 0, 5, 5]),
        ]
    )
    safe, rows = plan(original)
    assert "ids" not in original["steps"][0]
    assert safe["steps"][0]["ids"] == ["demo"]
    assert rows[1]["camera"] == "rgb"
    for override in [
        dict(camera="left"),
        dict(frames=[3]),
        dict(box=[0, 0, 8, 8]),
        dict(id="deleted"),
    ]:
        with pytest.raises(ValueError):
            plan(dict(steps=[{**original["steps"][1], **override}]))


def test_audit_resume(source, tmp_path):
    path = tmp_path / "audit"
    with pytest.raises(ValueError):
        report.audit(path, ids=[])
    with pytest.raises(ValueError):
        report.audit(path, ids=["missing"])
    report.audit(path)
    with pytest.raises(ValueError):
        report.audit(path, deep=True, resume=True)
    record = next((path / "episodes").glob("*.json"))
    record.write_bytes(b'{"truncated":')
    report.audit(path, resume=True)
    assert read(record)["id"] == "demo"
    with (path / ".audit.lock").open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        with pytest.raises(RuntimeError):
            report.audit(path, resume=True)


def test_relative_yaml(tmp_path):
    configfile = tmp_path / "job.yaml"
    configfile.write_text("steps:\n - task: inspect\n   path: .\n")
    assert (
        Path(jobs.load_yaml(configfile)["steps"][0]["path"]).resolve()
        == tmp_path.resolve()
    )


def test_resume_uses_original_selection(source, tmp_path):
    source["extra"] = data.Source("extra", "Local", "extra", source["demo"].path)
    path = tmp_path / "partial"
    report.audit(path, ids=["demo"], deep=True)
    source["new"] = data.Source("new", "Local", "new", source["demo"].path)
    assert report.audit(path, deep=True, resume=True)["total"] == 1
    with pytest.raises(ValueError, match="Different selection"):
        report.audit(path, ids=["extra"], deep=True, resume=True)
    del source["demo"]
    with pytest.raises(ValueError, match="Unavailable"):
        report.audit(path, deep=True, resume=True)


def test_resume_invalid_contents(source, tmp_path):
    import json

    path = tmp_path / "missing"
    initial = report.audit(path)
    record = next((path / "episodes").glob("*.json"))
    row = read(record)
    row["checks"] = []
    record.write_text(json.dumps(row))
    assert report.audit(path, resume=True) == initial
    row = read(record)
    row["checks"][0]["status"] = "FAIL"
    record.write_text(json.dumps(row))
    (path / "summary.json").write_text("{")
    assert report.audit(path, resume=True) == initial


@pytest.mark.parametrize(
    "bad", [None, [], [[2, 2, 1]], [[1, 2, 2], [4, 4, 2]], [[2, 2, True], [2, 2, 1]]]
)
def test_refuse_bad_foreground_disks(bad):
    with pytest.raises(ValueError, match="steps"):
        config(
            dict(
                steps=[
                    dict(
                        task="infer",
                        id="a",
                        frames=[0, 1],
                        models=["segment"],
                        box=[0, 0, 10, 10],
                        foreground_disks=bad,
                    )
                ]
            )
        )


def test_storage_planning(source):
    _, info = plan(
        dict(
            steps=[
                dict(
                    task="infer",
                    id="demo",
                    frames=[0, 1, 2],
                    models=["track", "flow", "segment", "embedding"],
                    box=[0, 0, 4, 4],
                )
            ]
        )
    )
    s = info[0]["storage"]
    assert s["sampled_size_wh"] == [8, 8] and s["rgb_bytes"] == 576
    assert s["dense_output_bytes"] == {"flow": 1024, "segment": 192}
    assert s["temporary_rgb_bytes"] == 0
    assert s["track_max_bytes"] == 128 * 12 * 3
    assert s["unestimated_models"] == ["embedding"]


def test_storage_pressure_is_advisory(monkeypatch):
    from types import SimpleNamespace

    from robotops import planning

    monkeypatch.setattr(
        planning.shutil, "disk_usage", lambda p: SimpleNamespace(free=500000000)
    )
    s = planning._storage(1920, 1200, 64, ["flow", "track"])
    assert s["warning"] and s["temporary_rgb_bytes"] == 442368000
    assert s["dense_output_bytes"]["flow"] == 1161216000
    assert s["cold_storage_estimate_bytes"] == 442368000 + 2 * (
        1161216000 + 64 * 128 * 12
    )
    assert not planning._storage(32, 32, 2, ["flow"])["warning"]


def test_unreadable_first_frame(source, monkeypatch):
    def fail(*args):
        raise OSError("missing image")

    monkeypatch.setattr(data.Episode, "frame", fail)
    with pytest.raises(ValueError, match="cannot read rgb frame 1"):
        plan(
            dict(steps=[dict(task="infer", id="demo", frames=[1, 2], models=["flow"])])
        )


def test_resume_rechecks_rewritten_file_with_restored_mtime(source, tmp_path):
    import os

    path = tmp_path / "same-size"
    report.audit(path)
    f = source["demo"].path
    st = f.stat()
    np.savez(f, t=np.array([0, 1, 1]), rgb=np.zeros((3, 8, 8, 3), np.uint8))
    assert f.stat().st_size == st.st_size
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert report.audit(path, resume=True)["checks"]["FAIL"] == 1


@pytest.mark.parametrize(
    "damage", ["no_selection", "extra_record", "switched_id", "mode_number"]
)
def test_audit_preserves_previous_scope_on_damage(source, tmp_path, damage):
    folder = tmp_path / "saved"
    report.audit(folder)
    source["new"] = data.Source("new", "Local", "new", source["demo"].path)
    selection = folder / "selection.json"
    record = next((folder / "episodes").glob("*.json"))
    if damage == "no_selection":
        selection.unlink()
    elif damage == "extra_record":
        record.with_name("extra.json").write_bytes(record.read_bytes())
    elif damage == "switched_id":
        selection.write_text('{"ids":["new"],"deep":false}')
    else:
        selection.write_text('{"ids":["demo"],"deep":0}')

    def snapshot():
        return {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}

    before = snapshot()
    with pytest.raises(ValueError):
        report.audit(folder, resume=True)
    assert before == snapshot()


def test_reader_failure_can_be_checked_and_retried(source, tmp_path):
    folder = tmp_path / "saved"
    p = source["demo"].path
    p.unlink()
    assert report.audit(folder)["checks"] == {"FAIL": 1}
    record = next((folder / "episodes").glob("*.json"))
    failed = read(record)
    assert failed["checks"][0]["key"] == "reader"
    assert failed["result_sha256"] == report._digest(failed)
    np.savez(p, t=np.arange(3), x=np.ones(3))
    recovered = report.audit(folder, resume=True)
    assert not recovered["checks"].get("FAIL") and recovered["rows"] == 3


def test_audit_write_failure_keeps_previous_record(source, tmp_path, monkeypatch):
    folder = tmp_path / "saved"
    report.audit(folder)
    record = next((folder / "episodes").glob("*.json"))
    original = record.read_bytes()
    np.savez(source["demo"].path, t=np.arange(6), x=np.zeros(6))
    write = report.write

    def fail_first(path, value):
        if path == record and value.get("n") == 6:
            raise OSError("simulated storage failure")
        write(path, value)

    monkeypatch.setattr(report, "write", fail_first)
    with pytest.raises(OSError, match="storage"):
        report.audit(folder, resume=True)
    assert record.read_bytes() == original


def test_selection_bound_to_summary_and_result_ranges(source, tmp_path, monkeypatch):
    from robotops import review
    from robotops.compare import compare
    from robotops.util import write

    monkeypatch.setenv("ROBOTOPS_REPORTS", str(tmp_path))
    folder = tmp_path / "Validation"
    report.audit(folder)
    selection = folder / "selection.json"
    saved = selection.read_bytes()
    selection.unlink()
    with pytest.raises(ValueError, match="selection"):
        compare(folder, folder)
    assert not review.issues({})["report"]["consistent"]
    selection.write_bytes(saved)
    record = next((folder / "episodes").glob("*.json"))
    row = read(record)
    row["checks"][0].update(status="WARN", count=1, frames=[9])
    row["result_sha256"] = report._digest(row)
    write(record, row)
    report.audit(folder, resume=True)
    assert read(record)["checks"][0]["frames"] == []
    assert review.issues({})["report"]["consistent"]


def test_resume_rejects_expanded_selection(source, tmp_path):
    from robotops.util import write

    folder = tmp_path / "saved"
    report.audit(folder)
    source["extra"] = data.Source("extra", "Local", "extra", source["demo"].path)
    selection = dict(ids=["demo", "extra"], deep=False)
    selection["result_sha256"] = report._digest(selection)
    write(folder / "selection.json", selection)
    with pytest.raises(ValueError, match="selection"):
        report.audit(folder, resume=True)
    assert read(folder / "summary.json")["total"] == 1
