import argparse
import hashlib
import http.server
import json
import subprocess
import sys
import threading
from pathlib import Path

import numpy as np
import pytest
from safetensors.numpy import save, save_file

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
    rev = hub.TESTED["embedding"]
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
    before = calls.copy()
    with pytest.raises(ValueError, match="Review model terms"):
        hub.resolve_snapshot("embedding", other)
    assert calls == before
    with pytest.raises(ValueError):
        hub.install("embedding", other, activate=True, reviewed_license="Apache-2.0")
    assert calls[-1][-1] is False
    assert read(tmp_path / "models/embedding.json") == {"revision": rev}
    assert hub.inventory()["models"][1]["revision"] == rev
    write(tmp_path / "models/embedding.json", {})
    with pytest.raises(ValueError, match="Invalid revision"):
        hub.snapshot("embedding")
    with pytest.raises(ValueError):
        hub.install("../bad", rev, activate=True)


def test_model_download_to_empty_cache(tmp_path):
    """A disposable loopback Hub exercises the actual download and cache paths."""
    revision = "c" * 40
    repo = "facebook/dinov2-base"
    files = {
        "model.safetensors": save({"test": np.ones(2)}),
        "config.json": b'{"model_type":"dinov2"}',
        "preprocessor_config.json": b'{"image_processor_type":"image"}',
    }

    class Handler(http.server.BaseHTTPRequestHandler):
        def respond(self, head=False):
            if self.path.split("?")[0] == f"/api/models/{repo}/tree/{revision}":
                data = json.dumps(
                    [
                        dict(
                            type="file",
                            path=k,
                            size=len(v),
                            oid=hashlib.sha1(v).hexdigest(),
                        )
                        for k, v in files.items()
                    ]
                ).encode()
            elif self.path.startswith("/api/models/" + repo + "/revision/"):
                data = json.dumps(
                    dict(
                        id=repo,
                        sha=revision,
                        siblings=[dict(rfilename=k) for k in files],
                    )
                ).encode()
            else:
                data = files.get(self.path.split("/")[-1])
                if not data:
                    self.send_error(404)
                    return
            self.send_response(200)
            self.send_header("X-Repo-Commit", revision)
            self.send_header("ETag", '"' + hashlib.sha256(data).hexdigest() + '"')
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if not head:
                self.wfile.write(data)

        def do_GET(self):
            self.respond()

        def do_HEAD(self):
            self.respond(True)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        tmp = str(tmp_path)
        env = dict(
            PYTHONPATH=str(Path(__file__).resolve().parents[1]),
            HOME=tmp,
            PATH="/usr/bin:/bin",
            ROBOTOPS_HOME=tmp + "/state",
            HF_HOME=tmp + "/hf",
            HF_ENDPOINT="http://127.0.0.1:%d" % srv.server_port,
            HF_HUB_DISABLE_IMPLICIT_TOKEN="1",
            HF_HUB_DISABLE_TELEMETRY="1",
            HF_HUB_DISABLE_XET="1",
        )
        cli = [sys.executable, "-B", "-m", "robotops.cli"]
        subprocess.run(
            cli
            + [
                "download",
                "embedding",
                revision,
                "--activate",
                "--reviewed-license",
                "MIT",
            ],
            env=env,
            check=True,
            timeout=25,
        )
        env["HF_HUB_OFFLINE"] = "1"
        r = json.loads(
            subprocess.check_output(cli + ["models", "--json"], env=env, timeout=20)
        )
        assert r["models"][1]["revision"] == revision
        assert r["models"][1]["terms"]["license"] == "MIT"
    finally:
        srv.shutdown()
        srv.server_close()


def test_model_terms_bound_to_repository_and_revision(tmp_path):
    from robotops.model_terms import REVIEWED, terms

    for task, repo in hub.MODELS.items():
        rev = hub.TESTED[task]
        assert (repo, rev) in REVIEWED
        row = terms(tmp_path, repo, rev)
        assert row["license"] == "Apache-2.0" and rev in row["card"]
        with pytest.raises(ValueError):
            terms(tmp_path, repo, rev, reviewed="MIT")
    rev = "d" * 40
    terms(tmp_path, repo, rev, reviewed="MIT")
    assert terms(tmp_path, repo, rev)["review"] == "local"
    for other, sha in [("another/model", rev), (repo, "e" * 40)]:
        with pytest.raises(ValueError, match="Review model terms"):
            terms(tmp_path, other, sha)
