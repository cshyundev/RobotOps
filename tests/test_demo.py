import json
import os
import subprocess
import sys
from pathlib import Path

from robotops.checks import validate
from robotops.demo import sample


def test_demo_known_findings():
    e = sample()
    assert len(e) == 120 and e.frame(59).size == (400, 240)
    assert next(c for c in validate(e) if c["key"] == "tracking_confidence")[
        "frames"
    ] == [57, 58, 59]


def test_viewer_has_no_demo_mode():
    from robotops.cli import command_parser

    _, commands = command_parser()
    assert "demo" not in commands
    assert "--export-project" in commands["selftest"].format_help()


def test_demo_exports_an_offline_pair_without_loading_local_sources(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    source_map = state / "sources.json"
    source_map.write_text("intentionally invalid")
    env = dict(
        os.environ,
        ROBOTOPS_HOME=str(state),
        PYTHONPATH=str(Path(__file__).resolve().parents[1]),
        HF_HUB_OFFLINE="1",
    )
    out = tmp_path / "example export"

    def run(*args, code=0):
        p = subprocess.run(
            [sys.executable, "-m", "robotops.cli", *args],
            env=env,
            cwd=tmp_path,
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert p.returncode == code and "Traceback" not in p.stderr, p.stderr
        return json.loads(p.stdout) if p.stdout else None

    before = run("selftest", "--export-signals", out)
    assert {p.name for p in out.iterdir()} == {"signals.npz", "metadata.json"}
    assert "source" not in json.loads((out / "metadata.json").read_text())
    assert before["rows"] == 120 and before["labels"] == 3 and before["channels"] == 3
    assert before["issues"] == [
        dict(key="tracking_confidence", status="WARN", count=3, frames=[57, 58, 59])
    ]
    run("selftest", "--export-signals", out, code=2)
    assert run("verify", "--signals", out) == before
    assert (
        list(state.iterdir()) == [source_map]
        and source_map.read_text() == "intentionally invalid"
    )
