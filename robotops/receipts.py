"""Verified RobotOps job evidence and deterministic v1 receipt encoding."""

import hashlib
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

import rfc8785

from . import evidence
from .util import read, sha


def identifier(record):
    return "sha256:" + hashlib.sha256(rfc8785.dumps(record)).hexdigest()


def _ref(record):
    return dict(type="artifact", artifact_id=identifier(record))


def _artifact(kind, **fields):
    return dict(schema_version=1, kind=kind, specification=fields)


def _file(path, expected=None):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected a regular file: {path.name}")
    size = path.stat().st_size
    digest = sha(path)
    if expected is not None and digest != expected:
        raise ValueError(f"File changed during receipt generation: {path.name}")
    return dict(size=size, sha256="sha256:" + digest)


def _models(folder, spec):
    for i, step in enumerate(spec["steps"]):
        if step["task"] != "infer":
            continue
        rows = read(folder / f"step-{i:02}" / "predictions.json")
        if [row["task"] for row in rows] != step["models"]:
            raise ValueError("Model list differs from inference plan")
        for row in rows:
            if row["provider"]:
                yield _artifact(
                    "model",
                    base=None,
                    files=None,
                    provider=row["provider"],
                    revision=row["revision"],
                )


def _utc(value):
    if not isinstance(value, str):
        raise ValueError("Missing job timestamp")
    stamp = datetime.fromisoformat(value)
    if stamp.utcoffset() is None:
        raise ValueError("Job timestamps require a time zone")
    return stamp.astimezone(UTC)


@dataclass(frozen=True)
class Receipt:
    job: dict
    refs: list[dict]

    @property
    def id(self):
        return identifier(self.job)

    def summary(self):
        output = self.job["outputs"]["results"]["artifact"]
        files = output["specification"]["files"]
        return dict(
            job=self.job["job_id"],
            run_id=self.job["run_id"],
            receipt_id=self.id,
            code=self.job["code"]["source"]["artifact_id"],
            config=self.job["config"]["artifact_id"],
            models=[r["specification"] for r in self.refs if r["kind"] == "model"],
            result=identifier(output),
            files=len(files),
            bytes=sum(x["size"] for x in files.values()),
        )


def build(folder, state):
    if folder.is_symlink() or state["status"] != "completed":
        raise ValueError("Use a completed job in its original directory")
    spec, files = evidence.check(folder, state)
    if not files:
        raise ValueError("No result files")
    start, end = _utc(state.get("started")), _utc(state.get("ended"))
    if end < start:
        raise ValueError("Job ended before it started")
    # v1 identifies the Python source files. evidence.check also verifies the
    # complete source snapshot including templates and any recorded job plan.
    code = _artifact(
        "code",
        format="python",
        files={p.name: _file(p) for p in (folder / "source").glob("*.py")},
    )
    cfg = _artifact(
        "config",
        format="json",
        files={"job.json": _file(folder / "job.json", state["spec_sha256"])},
    )
    output = _artifact(
        "file",
        format="bundle",
        files={k: _file(folder / k, h) for k, h in files.items()},
    )
    refs = [code, cfg, *_models(folder, spec)]
    inputs = {"settings": dict(role="config", ref=_ref(cfg))}
    for index, model in enumerate(refs[2:], 1):
        inputs[f"model_{index}"] = dict(role="model", ref=_ref(model))
    job = dict(
        schema_version=1,
        kind="robotops",
        job_id=state["id"],
        run_id=uuid.uuid5(
            uuid.NAMESPACE_URL, "robotops:" + state["id"] + ":" + state["started"]
        ).hex,
        experiment_id=None,
        title=state["title"],
        tags=[],
        status="completed",
        started_at=start.isoformat().replace("+00:00", "Z"),
        ended_at=end.isoformat().replace("+00:00", "Z"),
        code=dict(source=_ref(code), git_commit=None),
        config=_ref(cfg),
        inputs=inputs,
        outputs={
            "results": dict(role="file", artifact=output, step=None, uses=list(inputs))
        },
    )
    return Receipt(job, refs)
