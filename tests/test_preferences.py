"""The local CLI and browser share one constrained display-only contract."""

import json
import subprocess
import sys

import pytest
from pydantic import ValidationError

from robotops import preferences


def test_preferences_cli(tmp_path, monkeypatch):
    monkeypatch.setenv("ROBOTOPS_HOME", str(tmp_path))

    def run(*args):
        return json.loads(
            subprocess.check_output(
                [sys.executable, "-m", "robotops.cli", "preferences", *args]
            )
        )

    defaults = run()
    assert defaults["language"] == "en" and defaults["up"] == "auto"
    assert not (tmp_path / "preferences.json").exists()
    saved = run(
        "--language",
        "ko",
        "--up",
        "down",
        "--grid",
        "off",
        "--axes",
        "on",
        "--line",
        "#012abc",
        "--size",
        "6",
    )
    assert saved == dict(
        defaults,
        language="ko",
        up="down",
        grid=False,
        axes=True,
        line="#012abc",
        size=6,
    )
    assert run("--point", "#ABCDEF") == dict(saved, point="#ABCDEF")
    assert run("--reset") == defaults


def test_preference_validation(tmp_path, monkeypatch):
    monkeypatch.setattr(preferences, "FILE", tmp_path / "preferences.json")
    original = preferences.update({"language": "ko"})
    for malformed in [
        {"language": "fr"},
        {"up": "x"},
        {"line": "red"},
        {"line": "#fff123;"},
        {"axes": 1},
        {"markers": 301},
        {"size": 0},
        {"traces": ["#112233"]},
        {"annotation": "edit"},
        {"language": "en", "machine": "other"},
    ]:
        with pytest.raises(ValidationError):
            preferences.update(malformed)
        assert preferences.load() == original
    preferences.FILE.write_text("broken")
    assert preferences.load()["language"] == "en"
