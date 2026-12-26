import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.request import urlopen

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
            with urlopen(base + "frame?id=demo-transfer&cam=top&i=57", timeout=3) as r:
                assert r.read(2) == b"\xff\xd8"
            assert list(state.iterdir()) == [config] and config.read_text() == "{"
        finally:
            proc.terminate()
