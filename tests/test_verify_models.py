"""Verify offline model comparisons independently of media and torch."""

import json
import sys

import pytest

from robotops import cli, hub, jobs, weights
from robotops.util import write

REV = "a" * 40
DIGEST = "b" * 64


@pytest.fixture
def model(tmp_path, monkeypatch):
    import numpy as np
    from safetensors.numpy import save_file

    path = tmp_path / REV
    path.mkdir()
    write(path / "config.json", dict(model_type="dinov2"))
    write(
        path / "preprocessor_config.json",
        dict(image_processor_type="BitImageProcessor"),
    )
    save_file({"test": np.zeros(3, dtype=np.float32)}, path / "model.safetensors")

    def resolve(task, revision, download):
        assert (task, revision, download) == ("embedding", REV, False)
        return path

    monkeypatch.setattr(hub, "resolve_snapshot", resolve)
    monkeypatch.setitem(sys.modules, "torch", None)
    return path


def test_compare_without_runtime_and_distinguish_drift(model, monkeypatch):
    snapshot = weights.snapshot_digest(model)
    records = [
        dict(task="embedding", revision=REV, step=k, expected=snapshot) for k in (0, 1)
    ]
    assert weights.compare_models(records) == dict(matched=2, differences=[])
    write(model / "config.json", dict(model_type="dinov2", version=2))
    result = weights.compare_models(records)
    assert result["matched"] == 0
    assert [(d["step"], d["reason"]) for d in result["differences"]] == [
        (0, "changed"),
        (1, "changed"),
    ]
    (model / "model.safetensors").write_bytes(b"broken")
    assert weights.compare_models(records)["differences"][0]["reason"] == "invalid"

    def missing(*args):
        raise FileNotFoundError()

    monkeypatch.setattr(hub, "resolve_snapshot", missing)
    assert weights.compare_models(records)["differences"][0]["reason"] == "unavailable"


def test_legacy_records_are_not_matches(monkeypatch):
    monkeypatch.setattr(hub, "snapshot", lambda *a, **k: pytest.fail("No local access"))
    job = dict(steps=[dict(task="infer", models=["embedding", "flow"])])
    result = weights.job_models(job, None)
    assert result["matched"] == 0 and result["differences"][0]["reason"] == "unrecorded"
    with pytest.raises(ValueError, match="neural inference"):
        weights.job_models(dict(steps=[dict(task="infer", models=["flow"])]), None)
    for revision in ["main", "../other", "a" * 39, [], None]:
        with pytest.raises(ValueError, match="revision"):
            weights.compare_models(
                [dict(task="embedding", revision=revision, expected=DIGEST)]
            )


def test_model_provenance_must_match_prediction_and_plan():
    step = dict(models=["flow", "embedding"], revisions=dict(embedding=REV))
    plan = dict(model_sha256=dict(embedding=DIGEST), revisions=dict(embedding=REV))
    cpu = dict(task="flow")
    pred = dict(task="embedding", model_sha256=DIGEST, revision=REV)
    weights.check_predictions(step, plan, [cpu, pred])
    for modified in [
        dict(model_sha256="c" * 64),
        dict(revision="d" * 40),
        dict(model_sha256=None),
    ]:
        with pytest.raises(ValueError, match="does not match"):
            weights.check_predictions(step, plan, [cpu, dict(pred, **modified)])
    with pytest.raises(ValueError, match="model set"):
        weights.check_predictions(step, {}, [cpu, pred])
    with pytest.raises(ValueError, match="Unexpected"):
        weights.check_predictions(step, plan, [dict(cpu, model_sha256=DIGEST), pred])
    weights.check_predictions(step, {}, [cpu, dict(task="embedding")])


@pytest.mark.parametrize("arg", ["--audit", "--index", "--signals"])
def test_cli_rejects_wrong_target(arg, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["robotctl", "verify", arg, "unused", "--models"])
    with pytest.raises(SystemExit) as ex:
        cli.main()
    assert ex.value.code == 2 and "--models requires" in capsys.readouterr().err


def test_sources_and_models_both_contribute_to_verified(tmp_path, monkeypatch):
    state = dict(id="a" * 16, status="completed", step=1)
    monkeypatch.setattr(jobs.evidence, "check", lambda *a, **k: ({}, {}))
    monkeypatch.setattr(jobs.evidence, "checked_plan", lambda *a: [])
    monkeypatch.setattr(
        "robotops.inputs.verify_audits", lambda *a: dict(differences=[{"id": "x"}])
    )
    monkeypatch.setattr(
        weights, "job_models", lambda *a: dict(differences=[], matched=1)
    )
    info, _ = jobs._verify(tmp_path, state, models=True, sources=True)
    assert not info["verified"] and info["artifacts_verified"]


def test_search_models_cli(tmp_path, model, monkeypatch, capsys):
    from robotops.search import save

    folder = tmp_path / "search"
    folder.mkdir()
    rows = [dict(id="one", frame=0, title="one", cam="top", family="Local", thumb="")]
    identity = weights.snapshot_digest(model)
    save(
        folder,
        rows,
        [[1.0, 0.0]],
        dict(revision=REV, device="cpu", model_sha256=identity),
        [],
        1,
    )
    monkeypatch.setattr(
        sys, "argv", ["robotctl", "verify", "--search", str(folder), "--models"]
    )
    cli.main()
    assert json.loads(capsys.readouterr().out)["models"]["matched"] == 1
    write(model / "config.json", dict(model_type="dinov2", test=True))
    with pytest.raises(SystemExit) as ex:
        cli.main()
    assert ex.value.code == 2
    assert (
        json.loads(capsys.readouterr().out)["models"]["differences"][0]["reason"]
        == "changed"
    )
