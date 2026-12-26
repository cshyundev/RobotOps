"""Local job integrity checks. These records detect drift, not malicious rewrites."""

import hashlib
import json
from pathlib import Path

from .util import read, sha, write


def _file(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected a regular file: {path}")
    return sha(path)


def _files(root):
    if root.is_symlink() or not root.is_dir():
        raise ValueError(f"Missing or linked directory: {root}")
    for entry in sorted(root.iterdir()):
        if entry.is_symlink():
            raise ValueError(f"Linked output: {entry}")
        if entry.is_dir():
            yield from _files(entry)
        else:
            yield entry


def sources(root):
    if root.is_symlink() or not root.is_dir():
        raise ValueError(f"Invalid source directory: {root}")
    result = {p.name: _file(p) for p in root.glob("*.py")}
    if not result:
        raise ValueError("Missing source snapshot")
    return hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()


def specification(folder, state):
    path = folder / "job.json"
    if _file(path) != state.get("spec_sha256"):
        raise ValueError("Job specification changed after submission")
    return read(path)


def checked_plan(folder, state):
    if "plan_sha256" not in state:
        return None
    path = folder / "plan.json"
    if _file(path) != state["plan_sha256"]:
        raise ValueError("Job plan changed after submission")
    plan = read(path)
    if (
        not isinstance(plan, list)
        or len(plan) != state["total"]
        or not all(
            isinstance(row, dict) and row.get("step") == i for i, row in enumerate(plan)
        )
    ):
        raise ValueError("Inconsistent job plan")
    return plan


def _snapshot(folder, index):
    return {
        str(p.relative_to(folder)): _file(p)
        for p in _files(folder / f"step-{index:02}")
    }


def record(folder, state, index):
    path = folder / "evidence" / f"step-{index:02}.json"
    write(path, _snapshot(folder, index))
    state["step_sha256"].append(sha(path))


def check(folder, state, *, runnable=False):
    spec = specification(folder, state)
    if state["id"] != folder.name or len(spec["steps"]) != state["total"]:
        raise ValueError("Job identity or step count changed")
    plan = checked_plan(folder, state)
    code = sources(folder / "source")
    if state.get("source_sha256") != code:
        raise ValueError("Source snapshot missing or changed. Use retry for a new run")
    if runnable and sources(Path(__file__).parent) != code:
        raise ValueError("Source changed, submit retry as a new job")
    digests = state.get("step_sha256")
    if not isinstance(digests, list) or len(digests) != state["step"]:
        raise ValueError("Missing step evidence. Use retry for a new run")
    results = {}
    for i, expected in enumerate(digests):
        path = folder / "evidence" / f"step-{i:02}.json"
        if _file(path) != expected:
            raise ValueError(f"Changed evidence: {path.name}")
        stored = read(path)
        actual = _snapshot(folder, i)
        if stored != actual:
            changed = next(
                key
                for key in sorted(stored.keys() | actual.keys())
                if stored.get(key) != actual.get(key)
            )
            raise ValueError(f"Result missing, added or changed: {changed}")
        step = spec["steps"][i]
        if plan is not None and step["task"] == "infer":
            from .inputs import compare

            meta = read(folder / f"step-{i:02}" / "predictions.json")
            if (
                not isinstance(meta, list)
                or not all(isinstance(row, dict) for row in meta)
                or [row.get("task") for row in meta] != step["models"]
            ):
                raise ValueError("Missing or unexpected inference results")
            for row in meta:
                if (row.get("episode"), row.get("camera"), row.get("frames")) != (
                    step["id"],
                    step["camera"],
                    step.get("frames", [0]),
                ):
                    raise ValueError("Inference selection does not match job")
                compare(plan[i].get("inputs"), row, step)
        results.update(actual)
    if state["status"] == "completed":
        if state["step"] != state["total"]:
            raise ValueError("Incomplete job")
        extra = {p.name for p in folder.glob("step-*")} - {
            f"step-{i:02}" for i in range(state["step"])
        }
        if extra:
            raise ValueError(f"Unexpected step: {min(extra)}")
    return spec, results
