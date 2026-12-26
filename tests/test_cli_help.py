"""The public guide must match the parser in installed and source layouts."""

import argparse
import sys
import tomllib
from pathlib import Path

import pytest

from robotops import cli, cli_help


def test_guide_covers_public_commands(monkeypatch, capsys):
    def show(*args):
        monkeypatch.setattr(sys, "argv", ["robotctl", *args])
        with pytest.raises(SystemExit) as exc:
            cli.main()
        captured = capsys.readouterr()
        assert exc.value.code == 0 and not captured.err
        return captured.out

    monkeypatch.setattr(
        cli, "catalog", lambda: pytest.fail("help must not load the catalog")
    )
    monkeypatch.setenv("COLUMNS", "80")
    actual = set()
    add = argparse._SubParsersAction.add_parser

    def record(self, name, *args, **kwargs):
        actual.add(name)
        return add(self, name, *args, **kwargs)

    monkeypatch.setattr(argparse._SubParsersAction, "add_parser", record)
    top = show("--help")
    assert "_step" not in top and "COMMAND" in top
    assert actual == set(cli_help.DESCRIPTIONS) | {"_step"}
    for name, note in cli_help.DESCRIPTIONS.items():
        assert note in top and note in show(name, "--help")
    assert "--queue-only" in show("resume", "--help")
    assert "--id" in show("worker", "--help")
    assert "--models" in show("verify", "--help")
    assert "--once" in show("watch", "--help")
    assert "--device" in show("index", "--help")
    info = tomllib.loads(
        (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text()
    )
    assert (
        show("-V")
        == show("--version")
        == "RobotOps " + info["project"]["version"] + "\n"
    )


def test_package_version_uses_distribution_without_source_tree(tmp_path, monkeypatch):
    monkeypatch.setattr(
        cli_help, "__file__", str(tmp_path / "robotops" / "cli_help.py")
    )
    monkeypatch.setattr(cli_help, "version", lambda name: "0.9.0")
    assert cli_help.release() == "0.9.0"
    (tmp_path / "robotctl").touch()
    path = tmp_path / "pyproject.toml"
    path.write_text('[project]\nname="other"\nversion="1.0"\n')
    assert cli_help.release() == "0.9.0"
    path.write_text('[project]\nname="robotops-local"\nversion="2.2.2"\n')
    assert cli_help.release() == "2.2.2"
