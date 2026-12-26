"""Verify selected inputs before spending compute, including on a resumed run."""

import os
from pathlib import Path

import numpy as np
import pytest

from robotops import jobs, registry
from robotops.util import read, write


@pytest.fixture
def clip(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "ROOT", tmp_path / "jobs")
    monkeypatch.setattr(registry, "STATE", tmp_path)
    monkeypatch.setattr(jobs, "wake", lambda: None)
    monkeypatch.setenv("ROBOTOPS_HOME", str(tmp_path))
    monkeypatch.setenv("ROBOTOPS_WORKSPACE", str(tmp_path / "empty"))
    monkeypatch.setenv("ROBOTOPS_BENCH", str(tmp_path / "empty"))
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[1]))
    file = tmp_path / "data.npz"
    write(tmp_path / "sources.json", {"clip": str(file)})
    rgb = np.random.default_rng(40).integers(0, 256, (4, 32, 48, 3), dtype=np.uint8)
    np.savez(file, rgb=rgb, timestamp=np.arange(4) / 30)
    spec = {"steps": [dict(task="infer", models=["flow"], id="clip", frames=[0, 3])]}
    return file, spec


def change(file, what):
    before = file.stat()
    with np.load(file, allow_pickle=False) as z:
        arrays = dict(z)
    if what == "clock":
        arrays["timestamp"][3] += 0.001
    else:
        arrays["rgb"][what, 0, 0, 0] ^= 1
    np.savez(file, **arrays)
    os.utime(file, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert file.stat().st_size == before.st_size
    return file


@pytest.mark.parametrize("what", [0, 3, "clock"])
def test_submit_detects_changes_before_worker(clip, what):
    file, spec = clip
    job = jobs.submit(spec)
    change(file, what)
    jobs.worker()
    state = jobs.status(job)
    assert state["status"] == "failed" and state["step"] == 0
    assert "input changed" in (jobs.job(job) / "run.log").read_text().lower()
    assert not (jobs.job(job) / "step-00/flow.npy").exists()
    jobs.resume(job)
    jobs.worker()
    assert jobs.status(job)["status"] == "failed"
    fresh = jobs.retry(job)
    jobs.worker()
    assert jobs.verify(fresh, inputs=True)["input_frames"] == 2


def test_verify_current_inputs_is_opt_in(clip):
    file, spec = clip
    job = jobs.submit(spec)
    change(file, 1)
    jobs.worker()
    assert jobs.verify(job, inputs=True)["input_frames"] == 2
    predictions = jobs.job(job) / "step-00/predictions.json"
    result = read(predictions)[0]
    assert result["file"] == "flow.npy"
    assert (predictions.parent / result["file"]).is_file()
    assert str(file.parent) not in predictions.read_text()
    change(file, 3)
    with pytest.raises(ValueError, match="frame 3"):
        jobs.verify(job, inputs=True)
    file.unlink()
    assert jobs.verify(job)["verified"]


def test_plan_file_has_own_digest(clip):
    _, spec = clip
    job = jobs.submit(spec)
    folder = jobs.job(job)
    plan = read(folder / "plan.json")
    plan[0]["range"] = [0, 1]
    write(folder / "plan.json", plan)
    jobs.worker()
    assert jobs.status(job)["status"] == "failed"
    assert "plan" in jobs.status(job)["error"].lower()
    assert not (folder / "step-00").exists()


def test_unreadable_noninitial_input_cannot_enter_queue(clip):
    file, spec = clip
    rgb = np.zeros((4, 32, 48, 3), dtype=np.float32)
    rgb[3, 0, 0, 0] = np.nan
    np.savez(file, rgb=rgb)
    with pytest.raises(ValueError, match="frame 3"):
        jobs.submit(spec)
    assert not jobs.list_jobs()


def test_preview_detects_clock_change(clip, tmp_path, monkeypatch):
    from robotops import data, preview

    file, spec = clip
    job = jobs.submit(spec)
    jobs.worker()
    change(file, "clock")
    monkeypatch.setattr(
        preview, "load", lambda key: data.load(data.Source(key, "Local", key, file))
    )
    with pytest.raises(ValueError, match="time"):
        preview.render(jobs.job(job) / "step-00", tmp_path / "later.html")


def test_rebuild_preview_verifies_evidence_and_preserves_queue(
    clip, tmp_path, monkeypatch
):
    from robotops import preview

    _, spec = clip
    job = jobs.submit(spec)
    jobs.worker()
    step = jobs.job(job) / "step-00"
    out = tmp_path / "new folder/view.html"
    jobs.export_preview(job, 0, out)
    assert out.read_bytes() == (step / "preview.html").read_bytes()
    with pytest.raises(FileExistsError):
        jobs.export_preview(job, 0, out)

    link = tmp_path / "alias"
    link.symlink_to(step, target_is_directory=True)
    with pytest.raises(ValueError, match="queue"):
        jobs.export_preview(job, 0, link / "changed.html")
    assert jobs.verify(job)["verified"]

    race = tmp_path / "concurrent.html"
    with monkeypatch.context() as m:

        def other_writer(folder, new):
            race.write_text("first writer")
            new.write_text("second writer")

        m.setattr(preview, "render", other_writer)
        with pytest.raises(FileExistsError):
            jobs.export_preview(job, 0, race)
        assert race.read_text() == "first writer"

    manifest = step / "predictions.json"
    rows = read(manifest)
    rows[0]["device"] = "new device"
    write(manifest, rows)
    dest = tmp_path / "changed.html"
    with pytest.raises(ValueError, match="changed"):
        jobs.export_preview(job, 0, dest)
    assert not dest.exists()


def test_completed_inference_preview_after_later_failure(clip, tmp_path):
    import sys

    _, spec = clip
    spec["steps"].append(dict(task="command", argv=[sys.executable, "-c", "exit(1)"]))
    job = jobs.submit(spec)
    jobs.worker()
    assert jobs.status(job)["status"] == "failed"
    jobs.export_preview(job, 0, tmp_path / "ok.html")
    with pytest.raises(ValueError, match="completed inference"):
        jobs.export_preview(job, 1, tmp_path / "not-ok.html")


def test_job_sources_cover_each_audit_and_expose_nonvisual_changes(
    clip, tmp_path, monkeypatch, capsys
):
    import json
    import sys

    from robotops import cli

    file, spec = clip
    spec["steps"].insert(0, dict(task="audit", ids=["clip"]))
    spec["steps"].append(dict(task="audit", ids=["clip"], deep=True))
    ident = jobs.submit(spec)
    jobs.worker()
    assert jobs.status(ident)["status"] == "completed"
    target = tmp_path / "portable"
    jobs.export_job(ident, target)
    assert (
        "robotctl verify --folder . <span>--sources --inputs</span>"
        in (target / "index.html").read_text()
    )

    def verify(*args, changed=False):
        monkeypatch.setattr(
            sys, "argv", ["robotctl", "verify", *map(str, args), "--sources"]
        )
        capsys.readouterr()
        if changed:
            with pytest.raises(SystemExit) as e:
                cli.main()
            assert e.value.code == 2
        else:
            cli.main()
        result = json.loads(capsys.readouterr().out)
        assert result["verified"] is not changed
        assert result["artifacts_verified"] is True
        return result

    summary = verify(ident, "--inputs")
    assert summary["input_frames"] == 2
    assert summary["sources"] == dict(
        matched=2,
        differences=[],
        steps=[
            dict(step=0, episodes=1, deep=False, submission_checked=True),
            dict(step=2, episodes=1, deep=True, submission_checked=True),
        ],
    )
    assert verify("--folder", target)["sources"] == summary["sources"]
    change(file, 1)  # infer selects only rows 0 and 3
    assert jobs.verify(ident, inputs=True)["input_frames"] == 2
    for args in ((ident,), ("--folder", target)):
        updated = verify(*args, changed=True)
        assert updated["sources"]["matched"] == 0
        assert updated["sources"]["differences"] == [
            dict(step=k, id="clip", reason="changed_source") for k in (0, 2)
        ]
    file.unlink()
    assert all(
        x["reason"] == "unavailable"
        for x in verify("--folder", target, changed=True)["sources"]["differences"]
    )
    assert jobs.verify_folder(target)["verified"]


def test_queued_audit_reports_input_replacement_without_changing_execution(clip):
    file, _ = clip
    job = jobs.submit({"steps": [dict(task="audit", ids=["clip"])]})
    change(file, 1)
    jobs.worker()
    assert jobs.verify(job)["verified"]
    state = jobs.verify(job, sources=True)
    assert not state["verified"]
    assert state["sources"]["differences"] == [
        dict(step=0, id="clip", reason="changed_since_submission")
    ]
    change(file, 2)
    drift = jobs.verify(job, sources=True)["sources"]["differences"]
    assert drift == [
        dict(step=0, id="clip", reason="changed_source", changed_since_submission=True)
    ]
    fresh = jobs.retry(job)
    jobs.worker()
    assert jobs.verify(fresh, sources=True)["verified"]
