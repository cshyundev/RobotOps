import json
import os
import subprocess
import sys
from pathlib import Path

from robotops import selftest


def test_isolated_offline_cpu(tmp_path):
    # Deliberately unusable registry. The self-test must ignore it.
    registry = tmp_path / "sources.json"
    registry.write_text("{")
    before = set(tmp_path.iterdir())
    root = Path(__file__).resolve().parents[1]
    env = dict(
        os.environ,
        ROBOTOPS_HOME=str(tmp_path),
        ROBOTOPS_REPORTS=str(tmp_path),
        PYTHONPATH=str(root),
    )
    result = subprocess.run(
        [sys.executable, "-m", "robotops.cli", "selftest"],
        env=env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    item = json.loads(result.stdout)
    assert item["ok"] and len(item["checks"]) == 8
    assert item["models"] == dict(flow="cpu", track="cpu", segment="cpu")
    assert set(tmp_path.iterdir()) == before and registry.read_text() == "{"


def test_selftest_error_reports_stage_and_cleans_up(monkeypatch):
    roots = []

    def failure(cmd, **kwargs):
        roots.append(kwargs["cwd"])
        return subprocess.CompletedProcess(cmd, 2, "", "broken install")

    monkeypatch.setattr(selftest.subprocess, "run", failure)
    result = selftest.run()
    assert result["ok"] is False and result["failed"] == "add"
    assert result["error"] == "broken install" and not roots[0].exists()
