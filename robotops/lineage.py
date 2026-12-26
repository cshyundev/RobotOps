"""Build local evidence first. Registry writes require an explicit --publish."""

import sys
from datetime import datetime
from pathlib import Path

from .util import read, write


def bridge(folder, registry, publish=False):
    try:
        from robot_release import lineage as l
    except ImportError:
        sdk = Path.home() / "workspace/robot-release/src"
        if not sdk.exists():
            raise RuntimeError("Install robot-release SDK")
        sys.path.insert(0, str(sdk))
        from robot_release import lineage as l
    s = read(folder / "state.json")
    if s["status"] != "completed":
        raise ValueError("Use completed job")
    dest = folder / "lineage"
    dest.mkdir(exist_ok=True)
    receipt = dest / "receipt.json"
    if not receipt.exists():
        code = l.Artifact.from_files(
            kind="code",
            files={p.name: p for p in (folder / "source").glob("*.py")},
            format="python",
        )
        cfg = l.Artifact.from_files(
            kind="config", files={"job.json": folder / "job.json"}, format="json"
        )
        files = {
            str(p.relative_to(folder)): p
            for p in folder.glob("step-*/**/*")
            if p.is_file() and not p.is_symlink()
        }
        if not files:
            raise ValueError("No result files")
        result = l.Artifact.from_files(kind="file", files=files, format="bundle")
        artifacts = [code, cfg]
        inputs = {"settings": l.Input(role="config", ref=cfg.ref)}
        for manifest in folder.glob("step-*/predictions.json"):
            from .hub import MODELS

            for row in read(manifest):
                if row["task"] not in MODELS:
                    continue
                model = l.Artifact.model(
                    provider=MODELS[row["task"]], revision=row["revision"]
                )
                artifacts.append(model)
                inputs["model_" + str(len(inputs))] = l.Input(
                    role="model", ref=model.ref
                )
        job = l.JobReceipt.create(
            title=s["title"],
            kind="robotops",
            job_id=s["id"],
            started_at=datetime.fromisoformat(s["started"]),
            ended_at=datetime.fromisoformat(s["ended"]),
            status="completed",
            code=l.CodeRef(source=code.ref),
            config=cfg.ref,
            inputs=inputs,
            outputs={
                "results": l.Output(role="file", artifact=result, uses=tuple(inputs))
            },
        )
        write(dest / "refs.json", [x.model_dump(mode="json") for x in artifacts])
        write(dest / "target.json", dict(registry=registry))
        job.write(receipt)
    if read(dest / "target.json")["registry"] != registry:
        raise ValueError("Registry mismatch")
    out = dict(receipt=str(receipt), published=False)
    if publish:
        client = l.Lineage(registry=registry)
        for a in read(dest / "refs.json"):
            client.register_artifact(l.Artifact.model_validate(a))
        response = client.publish_job(l.JobReceipt.read(receipt))
        out.update(published=True, response=response.model_dump(mode="json"))
        write(dest / "publication.json", out)
    return out
