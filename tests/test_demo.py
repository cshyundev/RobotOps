import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen

import pytest

from robotops.demo import report, sample


def test_demo_known_findings():
    e = sample()
    assert len(e) == 120 and e.frame(59).size == (400, 240)
    assert report(e)["reports"]["Validation"]["issues"][0]["frames"] == [57, 58, 59]


def test_demo_ignores_existing_registry(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    config = state / "sources.json"
    config.write_text("{")
    env = dict(
        os.environ,
        ROBOTOPS_HOME=str(state),
        PYTHONPATH=str(Path(__file__).resolve().parents[1]),
    )
    with subprocess.Popen(
        [sys.executable, "-u", "-m", "robotops.cli", "demo", "--no-open"],
        stdout=subprocess.PIPE,
        cwd=tmp_path,
        env=env,
        text=True,
    ) as proc:
        try:
            base = proc.stdout.readline().strip()
            assert base.startswith("http://127.0.0.1:")
            with urlopen(base + "catalog", timeout=3) as r:
                data = json.load(r)
            assert [d["id"] for d in data] == ["demo-transfer"]
            with urlopen(base + "overview", timeout=3) as r:
                report0 = json.load(r)
            assert (
                not report0["jobs"] and report0["reports"]["Validation"]["total"] == 1
            )
            for route in ["job-history", "audit-sources?report=Validation&rev=test"]:
                with pytest.raises(HTTPError) as ex:
                    urlopen(base + route, timeout=3)
                assert ex.value.code == 404
            with urlopen(base + "frame?id=demo-transfer&cam=top&i=57", timeout=3) as r:
                assert r.read(2) == b"\xff\xd8"
            assert list(state.iterdir()) == [config] and config.read_text() == "{"
        finally:
            proc.terminate()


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

    before = run("demo", "--export-signals", out)
    assert {p.name for p in out.iterdir()} == {"signals.npz", "metadata.json"}
    assert "source" not in json.loads((out / "metadata.json").read_text())
    assert before["rows"] == 120 and before["labels"] == 3 and before["channels"] == 3
    assert before["issues"] == [
        dict(key="tracking_confidence", status="WARN", count=3, frames=[57, 58, 59])
    ]
    run("demo", "--export-signals", out, code=2)
    assert run("verify", "--signals", out) == before
    assert (
        list(state.iterdir()) == [source_map]
        and source_map.read_text() == "intentionally invalid"
    )
