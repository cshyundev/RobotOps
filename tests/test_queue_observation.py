"""Observe a queue without starting a worker or editing state."""

import json
import sys

import pytest

from robotops import cli, jobs
from robotops.util import sha, write


@pytest.fixture
def queue(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(jobs, "ROOT", tmp_path / "jobs")
    monkeypatch.setattr(jobs, "worker", lambda: pytest.fail("no execution"))
    monkeypatch.setattr(jobs, "wake", lambda: pytest.fail("no worker"))
    for n in range(9):
        key = f"{n:016x}"
        folder = jobs.job(key)
        spec = {
            "steps": [
                dict(task="infer", id="a", models=["embedding"])
                if n == 4
                else dict(task="audit", ids=["a"])
            ]
        }
        write(folder / "job.json", spec)
        write(
            folder / "state.json",
            dict(
                id=key,
                created=str(n),
                status=["completed", "queued", "failed"][n % 3],
                step=1 if n % 3 == 0 else 0,
                total=1,
                error="failed before launch" if n % 3 == 2 else None,
                spec_sha256=sha(folder / "job.json"),
            ),
        )
    write(jobs.job("a" * 16) / "state.json", {})

    def run(*args, code=0):
        def snapshot():
            return {f: f.stat().st_mtime_ns for f in tmp_path.rglob("*")}

        before = snapshot()
        capsys.readouterr()
        monkeypatch.setattr(sys, "argv", ["robotctl", *args])
        if code:
            with pytest.raises(SystemExit) as ex:
                cli.main()
            assert ex.value.code == code
        else:
            cli.main()
        assert snapshot() == before
        return capsys.readouterr()

    return run


def test_job_selectors(queue):
    all_rows = json.loads(queue("status").out)
    assert len(all_rows) == 10 and all_rows[-1]["status"] == "unreadable"
    assert json.loads(queue("status", "--state", "unreadable").out) == all_rows[-1:]
    assert json.loads(
        queue("status", "--state", "queued", "--offset", "1", "--limit", "1").out
    ) == [jobs.status(f"{4:016x}")]
    assert json.loads(queue("status", "--offset", "30").out) == []
    assert json.loads(queue("status", f"{5:016x}").out) == jobs.status(f"{5:016x}")


@pytest.mark.parametrize("missing", [[], ["torch"]])
def test_deferred_jobs_in_summary(queue, monkeypatch, missing):
    monkeypatch.setattr(jobs, "missing_model_packages", lambda: missing)
    summary = json.loads(queue("status", "--summary").out)
    assert summary["states"] == dict(queued=3, failed=3, completed=3, unreadable=1)
    assert summary["total"] == 10 and summary["missing_model_packages"] == missing
    assert summary["waiting_for_models"] == ([f"{4:016x}"] if missing else [])


@pytest.mark.parametrize(
    "options",
    [
        ["--state", "bad"],
        ["--offset", "-1"],
        ["--limit", "0"],
        ["--summary", "--limit", "2"],
        ["--summary", "--state", "queued"],
        ["0" * 16, "--state", "queued"],
        ["0" * 16, "--summary"],
        ["0" * 16, "--offset", "1"],
    ],
)
def test_bad_options(queue, options):
    assert not queue("status", *options, code=2).out


def test_log_unicode_progress_and_invalid_bytes(queue):
    key = "0" * 16
    log = jobs.job(key) / "run.log"
    log.write_bytes(b"\xff\xfe\r\nprogress 1\rprogress 2\r\n" + "마지막🧭\n".encode())
    assert queue("logs", key, "--lines", "2").out == "progress 2\n마지막🧭\n"
    assert queue("logs", key).out.startswith("��\nprogress 1")
    log.write_text("one\n\nthree")
    assert queue("logs", key, "--lines", "2").out == "\nthree\n"


def test_bounded_log_tail_uses_code_points(queue):
    key = "0" * 16
    log = jobs.job(key) / "run.log"
    log.write_text("old\n" + "한" * 500000)
    assert queue("logs", key).out == "한" * 16000 + "\n"
    response = queue("logs", key, "--lines", "2")
    assert 1048500 < len(response.out.encode()) <= 1048577
    assert "�" not in response.out and "MiB" in response.err
    with log.open("ab") as f:
        f.write(b"\nlast\n")
    response = queue("logs", key, "--lines", "1")
    assert response.out == "last\n" and not response.err


def test_missing_logs_include_status_and_existing_error(queue):
    assert "queued" in queue("logs", f"{1:016x}").out
    assert "failed before launch" in queue("logs", f"{2:016x}").out
    assert not queue("logs", "b" * 16, code=2).out


def test_log_redirects_and_limits_rejected(queue):
    key = "0" * 16
    for lines in ("0", "-1", "10001", "other"):
        queue("logs", key, "--lines", lines, code=2)
    folder = jobs.job(key)
    (folder / "run.log").symlink_to(folder / "state.json")
    assert not queue("logs", key, code=2).out
