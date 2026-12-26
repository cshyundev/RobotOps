"""Recompute the receipt before every replay. Registry writes require --publish."""

import fcntl
import sys
import tempfile
import uuid
from datetime import datetime
from pathlib import Path

from . import evidence
from .util import read, write


def _build(sdk_api, folder, state):
    spec, files = evidence.check(folder, state)
    if not files:
        raise ValueError("No result files")
    code = sdk_api.Artifact.from_files(
        kind="code",
        files={p.name: p for p in (folder / "source").glob("*.py")},
        format="python",
    )
    cfg = sdk_api.Artifact.from_files(
        kind="config", files={"job.json": folder / "job.json"}, format="json"
    )
    result = sdk_api.Artifact.from_files(
        kind="file", files={k: folder / k for k in files}, format="bundle"
    )
    for key, digest in files.items():
        if result.specification["files"][key]["sha256"] != "sha256:" + digest:
            raise ValueError(f"Result changed during receipt generation: {key}")
    artifacts = [code, cfg]
    inputs = {"settings": sdk_api.Input(role="config", ref=cfg.ref)}
    for index, step in enumerate(spec["steps"]):
        if step["task"] != "infer":
            continue
        rows = read(folder / f"step-{index:02}" / "predictions.json")
        if [row["task"] for row in rows] != step["models"]:
            raise ValueError("Model list differs from inference plan")
        for row in rows:
            if not row["provider"]:
                continue
            model = sdk_api.Artifact.model(
                provider=row["provider"], revision=row["revision"]
            )
            artifacts.append(model)
            inputs["model_" + str(len(inputs))] = sdk_api.Input(
                role="model", ref=model.ref
            )
    job = sdk_api.JobReceipt.create(
        title=state["title"],
        kind="robotops",
        job_id=state["id"],
        run_id=uuid.uuid5(
            uuid.NAMESPACE_URL, "robotops:" + state["id"] + ":" + state["started"]
        ).hex,
        started_at=datetime.fromisoformat(state["started"]),
        ended_at=datetime.fromisoformat(state["ended"]),
        status="completed",
        code=sdk_api.CodeRef(source=code.ref),
        config=cfg.ref,
        inputs=inputs,
        outputs={
            "results": sdk_api.Output(role="file", artifact=result, uses=tuple(inputs))
        },
    )
    return job, artifacts


def bridge(folder, registry, publish=False):
    try:
        from robot_release import lineage as sdk_api
    except ImportError:
        sdk = Path.home() / "workspace/robot-release/src"
        if not sdk.exists():
            raise RuntimeError("Install robot-release SDK")
        sys.path.insert(0, str(sdk))
        from robot_release import lineage as sdk_api
    dest = folder / "lineage"
    with (folder / ".lineage.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = read(folder / "state.json")
        if state["status"] != "completed":
            raise ValueError("Use completed job")
        job, artifacts = _build(sdk_api, folder, state)
        refs = [a.model_dump(mode="json") for a in artifacts]
        target = dict(registry=registry)
        receipt = dest / "receipt.json"
        if dest.is_symlink():
            raise ValueError("Linked receipt directory")
        if dest.exists():
            if read(dest / "target.json") != target:
                raise ValueError("Registry mismatch")
            if (
                read(dest / "refs.json") != refs
                or sdk_api.JobReceipt.read(receipt) != job
            ):
                raise ValueError("Stored receipt or references differ from this job")
        else:
            with tempfile.TemporaryDirectory(dir=folder) as stage:
                tmp = Path(stage)
                write(tmp / "refs.json", refs)
                write(tmp / "target.json", target)
                job.write(tmp / "receipt.json")
                tmp.rename(dest)
        out = dict(receipt=str(receipt), published=False)
        if publish:
            client = sdk_api.Lineage(registry=registry)
            for artifact in artifacts:
                client.register_artifact(artifact)
            response = client.publish_job(job)
            out.update(published=True, response=response.model_dump(mode="json"))
            write(dest / "publication.json", out)
        return out
