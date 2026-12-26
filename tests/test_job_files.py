"""Job files must preserve explicit fields and match command line execution."""

import json

import pytest

from robotops import jobs
from robotops.planning import config


@pytest.mark.parametrize(
    "text",
    [
        "steps: []\nsteps: [{task: command, argv: [echo]}]",
        "steps: [{task: command, argv: [echo], argv: [echo, changed]}]",
        "steps: [{task: infer, id: a, models: [depth], revisions: {depth: x, depth: '"
        + "1" * 40
        + "'}}]",
        "steps: [{task: audit, deep: false, 'deep': true}]",
        "steps: [{task: audit, ids: [a], ids: [b]}]",
        "steps: [{task: audit, <<: {ids: [a], ids: [b]}}]",
    ],
)
def test_yaml_rejects_silent_overrides(text, tmp_path):
    p = tmp_path / "job.yaml"
    p.write_text(text)
    with pytest.raises(ValueError, match="Duplicate"):
        jobs.load_yaml(p)


def test_yaml_merge_can_set_explicit_overrides(tmp_path):
    p = tmp_path / "config.yml"
    p.write_text(
        "steps:\n - &default {task: audit, ids: [run1], deep: false}\n - {<<: *default, ids: [run2]}\n"
    )
    assert jobs.load_yaml(p)["steps"] == [
        dict(task="audit", ids=[name], deep=False) for name in ("run1", "run2")
    ]


def test_json_must_preserve_scientific_numbers_and_unicode(tmp_path):
    p = tmp_path / "job.json"
    p.write_text(
        r'{"title":"\ud83d\udcaa","steps":[{"task":"command","argv":["true"],"timeout_s":1e3}]}'
    )
    spec = jobs.load_yaml(p)
    assert spec == json.loads(p.read_text())
    p.write_text('{"steps":[],"steps":[{"task":"audit"}]}')
    with pytest.raises(ValueError, match="Duplicate"):
        jobs.load_yaml(p)


@pytest.mark.parametrize(
    "step",
    [
        dict(task="command", argv=["echo", "foo\x00bar"]),
        dict(task="command", argv=["echo", "\ud800"]),
        dict(task="inspect", path="bad\x00path"),
        dict(task="command", argv=["true"], timeout_s=10**406),
    ],
)
def test_invalid_job_rejected_early(step):
    with pytest.raises(ValueError, match="steps"):
        config(dict(steps=[step]))
