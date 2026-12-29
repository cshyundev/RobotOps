import json
import shutil
import sys
from pathlib import Path

import pytest

from robotops import jobs
from robotops.util import read, write


@pytest.fixture
def completed(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "ROOT", tmp_path / "jobs")
    monkeypatch.setattr(jobs, "wake", lambda: None)
    monkeypatch.setenv("ROBOTOPS_HOME", str(tmp_path))
    command = dict(
        task="command",
        argv=[
            sys.executable,
            "-c",
            "from pathlib import Path;p=Path('한글 폴더/ok'); p.parent.mkdir();p.write_text('answer')",
        ],
    )
    ident = jobs.submit(
        {"steps": [command, dict(task="command", argv=[sys.executable, "-c", "pass"])]}
    )
    jobs.worker()
    assert jobs.verify(ident)["files"] == 1
    return ident


def test_export_move_and_check_without_queue(completed, tmp_path, monkeypatch):
    source = jobs.job(completed)
    (source / "partial-00-old").mkdir()
    (source / "partial-00-old/old.txt").write_text("draft")
    target = tmp_path / "out"
    result = jobs.export_job(completed, target)
    assert result["id"] == completed and result["verified"]
    assert not (target / "run.log").exists()
    assert not (target / "partial-00-old").exists()
    assert not (target / ".transition").exists()
    assert (target / "step-01").is_dir()
    moved = target.rename(tmp_path / "복사본")
    monkeypatch.setattr(jobs, "ROOT", tmp_path / "absent")
    assert jobs.verify_folder(moved)["files"] == 1
    assert not jobs.ROOT.exists() and not (moved / ".transition").exists()
    (moved / "step-00/한글 폴더/ok").write_text("altered")
    with pytest.raises(ValueError, match="changed"):
        jobs.verify_folder(moved)
    assert (source / "step-00/한글 폴더/ok").read_text() == "answer"


def test_cannot_replace_destination_or_export_to_queue(completed, tmp_path):
    out = tmp_path / "already here"
    out.mkdir()
    with pytest.raises(FileExistsError):
        jobs.export_job(completed, out)
    with pytest.raises(ValueError, match="queue"):
        jobs.export_job(completed, jobs.job(completed) / "step-00/export")
    assert not list(out.iterdir()) and jobs.verify(completed)["verified"]


@pytest.mark.parametrize(
    "case", ["evidence", "state", "source", "plan", "extra", "manifest", "symlink"]
)
def test_modified_package_rejected(completed, tmp_path, case):
    out = tmp_path / "run"
    jobs.export_job(completed, out)
    if case == "evidence":
        (out / "evidence/step-00.json").write_text("{}")
    if case == "state":
        path = out / "state.json"
        write(path, {**read(path), "title": "other"})
    if case == "source":
        (out / "source/jobs.py").unlink()
    if case == "plan":
        (out / "plan.json").unlink()
    if case == "extra":
        (out / "extra.txt").touch()
    if case == "manifest":
        (out / "robotops-job.json").write_text("[]")
    if case == "symlink":
        old = (out / "evidence").rename(tmp_path / "links")
        (out / "evidence").symlink_to(old, target_is_directory=True)
    with pytest.raises(ValueError):
        jobs.verify_folder(out)


def test_legacy_raw_job_directory_is_read_only(completed, tmp_path):
    dest = tmp_path / "remote" / completed
    shutil.copytree(jobs.job(completed), dest)
    (dest / ".transition").unlink()
    path = dest / "state.json"
    state = read(path)
    del state["plan_sha256"]
    write(path, state)
    (dest / "plan.json").unlink()
    assert jobs.verify_folder(dest)["id"] == completed
    assert not (dest / ".transition").exists()
    with pytest.raises(ValueError, match="legacy"):
        jobs.verify_folder(dest, inputs=True)


def test_failed_export_never_leaves_public_directory(completed, tmp_path, monkeypatch):
    original = shutil.copyfile

    def corrupt(src, dest, *a, **kw):
        p = original(src, dest, *a, **kw)
        if Path(src).name == "ok":
            Path(p).write_text("wrong")
        return p

    monkeypatch.setattr(shutil, "copyfile", corrupt)
    before = set(tmp_path.iterdir())
    with pytest.raises(ValueError, match="changed"):
        jobs.export_job(completed, tmp_path / "failed")
    assert set(tmp_path.iterdir()) == before
    assert jobs.verify(completed)["verified"]


def test_cli_rejects_ambiguous_verify(completed, tmp_path, monkeypatch, capsys):
    from robotops.cli import main

    out = tmp_path / "work"
    monkeypatch.setattr(sys, "argv", ["robotctl", "export-job", completed, str(out)])
    main()
    assert json.loads(capsys.readouterr().out)["verified"]
    monkeypatch.setattr(sys, "argv", ["robotctl", "verify", "--folder", str(out)])
    main()
    assert json.loads(capsys.readouterr().out)["id"] == completed
    for args in [[], [completed, "--folder", str(out)]]:
        monkeypatch.setattr(sys, "argv", ["robotctl", "verify", *args])
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 2


def test_landing_escapes_title_and_is_verified(completed, tmp_path):
    folder = jobs.job(completed)
    path = folder / "state.json"
    write(path, {**read(path), "title": "<script>untrusted</script>"})
    dest = tmp_path / "copy"
    jobs.export_job(completed, dest)
    out = dest / "index.html"
    html = out.read_text()
    assert "&lt;script&gt;" in html and "<script>" not in html
    assert "evidence/step-00.json" in html and "robotctl verify --folder ." in html
    out.write_text("edited")
    with pytest.raises(ValueError, match="manifest"):
        jobs.verify_folder(dest)


def test_audit_template_travels_with_the_verified_source(completed, tmp_path):
    snapshot = jobs.job(completed) / "source/web/audit.html"
    assert (
        snapshot.read_bytes()
        == (Path(jobs.__file__).parent / "web/audit.html").read_bytes()
    )
    output = tmp_path / "package"
    jobs.export_job(completed, output)
    assert (output / "source/web/audit.html").read_bytes() == snapshot.read_bytes()
    assert jobs.verify_folder(output)["verified"]
    (output / "source/web/audit.html").write_text("edited")
    with pytest.raises(ValueError, match="Source snapshot"):
        jobs.verify_folder(output)
    snapshot.unlink()
    with pytest.raises(ValueError, match="Source snapshot"):
        jobs.verify(completed)


def test_template_link_is_not_a_source_snapshot(completed, tmp_path):
    source = jobs.job(completed) / "source"
    web = source / "web"
    if web.is_dir():
        web.rename(tmp_path / "original")
    else:
        (tmp_path / "original").mkdir()
    web.symlink_to(tmp_path / "original", target_is_directory=True)
    with pytest.raises(ValueError, match="source|Source"):
        jobs.verify(completed)


def test_inspect_job_is_searchable_in_delivery(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "ROOT", tmp_path / "jobs")
    monkeypatch.setenv("ROBOTOPS_HOME", str(tmp_path))
    monkeypatch.setenv("PYTHONPATH", str(Path(jobs.__file__).resolve().parents[1]))
    source = tmp_path / "source.py"
    source.write_text("class Camera: pass")
    job = jobs.submit(
        {"steps": [{"task": "inspect", "path": str(source)}]}, launch=False
    )
    jobs.worker()
    out = tmp_path / "copy"
    jobs.export_job(job, out)
    source.unlink()
    assert "step-00/research.html" in (out / "index.html").read_text()
    assert "Camera" in (out / "step-00/research.html").read_text()
    assert jobs.verify_folder(out)["files"] == 2
    (out / "source/web/research.html").write_text("changed")
    with pytest.raises(ValueError, match="Source snapshot"):
        jobs.verify_folder(out)


def test_verify_sources_requires_an_audit_step(completed, monkeypatch, capsys):
    from robotops import cli

    monkeypatch.setattr(sys, "argv", ["robotctl", "verify", completed, "--sources"])
    with pytest.raises(SystemExit) as err:
        cli.main()
    assert err.value.code == 2 and "--sources" in capsys.readouterr().err


@pytest.mark.parametrize(
    "key,value", [("title", 123), ("started", []), ("title", {"html": "example"})]
)
def test_reject_unreadable_display_metadata_before_export(
    completed, tmp_path, key, value
):
    f = jobs.job(completed) / "state.json"
    state = read(f)
    write(f, {**state, key: value})
    dest = tmp_path / "new"
    with pytest.raises(ValueError, match="state"):
        jobs.export_job(completed, dest)
    assert not dest.exists()
    assert jobs.list_jobs()[0]["status"] == "unreadable"


def test_portable_page_formats_explicit_time_zone(completed, tmp_path):
    f = jobs.job(completed) / "state.json"
    state = read(f)
    del state["title"]
    state["started"] = "2026-12-27T04:03:02.987654+09:00"
    write(f, state)
    dest = tmp_path / "job copy"
    jobs.export_job(completed, dest)
    body = (dest / "index.html").read_text()
    assert "2026-12-26 19:03:02 UTC" in body
    assert state["started"] in body
    assert f"<h1>{completed}</h1>" in body


@pytest.mark.parametrize("name", ["LICENSE", "THIRD_PARTY_NOTICES.md"])
def test_export_preserves_snapshot_notices(completed, tmp_path, name):
    target = tmp_path / "delivery"
    jobs.export_job(completed, target)
    notice = target / "source" / name
    assert (
        notice.read_bytes() == (Path(__file__).resolve().parents[1] / name).read_bytes()
    )
    notice.unlink()
    with pytest.raises(ValueError):
        jobs.verify_folder(target)
