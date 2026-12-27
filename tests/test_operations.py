import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pytest
from safetensors.numpy import save_file

from robotops import cli, cli_help, hub, jobs
from robotops.util import read, write


def test_commands_are_the_public_parser(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["robotctl", "commands"])
    cli.main()
    data = json.loads(capsys.readouterr().out)
    _, choices = cli.command_parser()
    assert data["version"] == cli_help.release()
    assert {item["name"] for item in data["commands"]} == set(choices) - {"_step"}
    for item in data["commands"]:
        parser = choices[item["name"]]
        fields = item["fields"]
        actions = [a for a in parser._actions if a.dest != "help"]
        assert [a.dest for a in actions] == [f["name"] for f in fields]
        for a, f in zip(actions, fields, strict=True):
            assert f["option"] == (a.option_strings or [None])[-1]
            assert f["flag"] == isinstance(a, argparse._StoreTrueAction)
            assert f["many"] == (a.nargs in ("+", "*"))
            assert f["choices"] == list(a.choices or [])
        if item["name"] == "verify":
            assert item["required_groups"] == [0]
            assert {f["name"] for f in fields if f["exclusive"] == 0} == {
                "id",
                "folder",
                "search",
                "index",
                "audit",
                "signals",
            }


def test_edited_recipe_base(tmp_path):
    recipe = tmp_path / "job.yaml"
    recipe.write_text("steps: [{task: inspect, path: ./notes}]")
    assert jobs.load_yaml(recipe)["steps"][0]["path"] == str(tmp_path / "notes")
    base = tmp_path / "경로 test"
    assert jobs.load_yaml(recipe, base_dir=base)["steps"][0]["path"] == str(
        base / "notes"
    )


def test_install_checks_assets_before_switching(tmp_path, monkeypatch, capsys):
    import huggingface_hub

    monkeypatch.setattr(hub, "STATE", tmp_path)
    rev = "a" * 40
    other = "b" * 40
    calls = []

    def download(repo, revision, local_files_only, **kwargs):
        calls.append((repo, revision, local_files_only))
        if repo != hub.MODELS["embedding"]:
            raise OSError("no cache")
        return tmp_path / (revision or "default")

    monkeypatch.setattr(huggingface_hub, "snapshot_download", download)
    assert set(hub.TESTED) == set(hub.MODELS)
    folder = tmp_path / rev
    write(folder / "config.json", dict(model_type="dinov2"))
    write(folder / "preprocessor_config.json", dict(image_processor_type="image"))
    save_file({"x": np.ones(2)}, folder / "model.safetensors")
    monkeypatch.setattr(
        sys,
        "argv",
        ["robotctl", "download", "embedding", rev, "--offline", "--activate"],
    )
    cli.main()
    assert Path(capsys.readouterr().out.strip()) == folder
    assert calls[-1][-1] is True
    assert hub.snapshot("embedding") == folder
    assert hub.resolve_snapshot("embedding", other) == tmp_path / other
    with pytest.raises(ValueError):
        hub.install("embedding", other, activate=True)
    assert calls[-1][-1] is False
    assert read(tmp_path / "models/embedding.json") == {"revision": rev}
    assert hub.inventory()["models"][1]["revision"] == rev
    write(tmp_path / "models/embedding.json", {})
    with pytest.raises(ValueError, match="Invalid revision"):
        hub.snapshot("embedding")
    with pytest.raises(ValueError):
        hub.install("../bad", rev, activate=True)
