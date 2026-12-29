import hashlib
import subprocess
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest
import yaml

from robotops import transfer
from robotops.util import write


@pytest.fixture
def redirects(monkeypatch):
    visited = []

    @contextmanager
    def fake(method, url, **kwargs):
        visited.append(str(url))
        assert not kwargs["follow_redirects"]
        req = httpx.Request(method, url)
        dest = {
            "start": "/final",
            "old": "http://example.invalid/cleartext",
            "loop": "/loop",
        }.get(req.url.path.strip("/"))
        if dest:
            yield httpx.Response(302, request=req, headers={"location": dest})
        else:
            yield httpx.Response(200, request=req, content=b"example")

    monkeypatch.setattr(transfer.httpx, "stream", fake)
    return visited


def test_https_chain(tmp_path, redirects):
    dest = tmp_path / "result"
    digest = hashlib.sha256(b"example").hexdigest()
    transfer.fetch("https://example.invalid/start", digest, dest)
    assert len(redirects) == 2 and dest.read_bytes() == b"example"
    transfer.fetch("https://example.invalid/start", digest, dest)
    assert len(redirects) == 2


@pytest.mark.parametrize("source", ["old", "loop"])
def test_invalid_redirects(tmp_path, redirects, source):
    with pytest.raises(ValueError):
        transfer.fetch(
            "https://example.invalid/" + source, "0" * 64, tmp_path / "result"
        )
    assert len(redirects) <= 6 and all(k.startswith("https://") for k in redirects)
    assert not list(tmp_path.iterdir())


@pytest.fixture
def stub(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(transfer, "STATE", tmp_path / "state")
    config = tmp_path / "job.yaml"
    config.write_text("steps:\n  - task: audit\n    ids: [one]\n")

    def run(cmd, check):
        calls.append(cmd)
        if cmd[0] == "rsync" and cmd[-1].startswith("example:"):
            archive = Path(cmd[-2])
            assert (archive / "robotops/cli.py").is_file()
            assert (archive / "uv.lock").is_file()
            assert yaml.safe_load((archive / "config.yaml").read_text())["steps"][0][
                "ids"
            ] == ["one"]
            assert not any(
                p.suffix in {".npz", ".pyc", ".env"} for p in archive.rglob("*")
            )
        if cmd[0] == "rsync" and cmd[-2].startswith("example:"):
            write(Path(cmd[-1]) / "1234" / "state.json", dict(status="completed"))
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(transfer.subprocess, "run", run)
    return config, calls


def test_remote_preview_offline(stub):
    config, calls = stub
    info = transfer.remote("example", config, dry_run=True)
    assert not calls and info["host"] == "example" and not transfer.STATE.exists()
    assert {
        "robotops/cli.py",
        "video/backend.py",
        "video/pyproject.toml",
        "LICENSE",
        "THIRD_PARTY_NOTICES.md",
        "robotops/web/THREE-LICENSE.txt",
    } <= set(info["files"])


def test_remote_lifecycle_stub(stub):
    config, calls = stub
    dest = transfer.remote("example", config)
    assert (dest / "1234/state.json").exists()
    assert [c[0] for c in calls] == ["ssh", "rsync", "ssh", "rsync"]
    for setting in (
        "StrictHostKeyChecking=yes",
        "ForwardAgent=no",
        "ForwardX11=no",
        "ControlPath=none",
        "PermitLocalCommand=no",
    ):
        assert all(setting in " ".join(c) for c in calls)
    assert calls[0][-1].startswith("umask 077")
    assert 'worker --id "$job"' in calls[2][-1]
    assert calls[3][1] == "-rt"


def test_reject_command_before_dispatch(stub):
    config, calls = stub
    config.write_text("steps:\n  - task: command\n    argv: [echo, example]\n")
    with pytest.raises(ValueError):
        transfer.remote("example", config)
    assert not calls


def test_pull_logs_after_remote_error(stub, monkeypatch):
    config, calls = stub
    original = transfer.subprocess.run

    def fail_worker(cmd, check):
        if cmd[0] == "ssh" and "worker" in cmd[-1]:
            raise subprocess.CalledProcessError(77, cmd)
        return original(cmd, check)

    monkeypatch.setattr(transfer.subprocess, "run", fail_worker)
    with pytest.raises(RuntimeError, match="exited 77.*Retrieved"):
        transfer.remote("example", config)
    assert calls[-1][0] == "rsync" and "state/jobs/" in calls[-1][-2]


def test_network_error_has_no_query_string(tmp_path, monkeypatch):
    @contextmanager
    def fail(*args, **kwargs):
        raise httpx.ReadTimeout("failed at ?token=private")
        yield

    monkeypatch.setattr(transfer.httpx, "stream", fail)
    with pytest.raises(RuntimeError, match="ReadTimeout") as err:
        transfer.fetch(
            "https://example.invalid/start?token=private", "0" * 64, tmp_path / "result"
        )
    assert "private" not in str(err.value)
    assert not list(tmp_path.iterdir())
