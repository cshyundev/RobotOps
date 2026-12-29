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


NOTICES = ("LICENSE", "THIRD_PARTY_NOTICES.md")


def source_files(root, *, current=False):
    if root.is_symlink() or not root.is_dir() or (root / "web").is_symlink():
        raise ValueError(f"Invalid source directory: {root}")
    modules = list(root.glob("*.py"))
    if not modules:
        raise ValueError("Missing source snapshot")
    yield from modules
    for name in NOTICES:
        path = root / name
        # The editable checkout holds the canonical files one directory up.
        if root == Path(__file__).parent and not path.exists():
            path = root.parent / name
        if current or path.exists() or path.is_symlink():
            if path.is_symlink() or not path.is_file():
                raise ValueError(f"Missing or linked notice: {name}")
            yield path
    # Earlier jobs may include no templates or just the audit report.
    for name in ("audit.html", "research.html"):
        template = root / "web" / name
        if current or template.exists() or template.is_symlink():
            if template.is_symlink() or not template.is_file():
                raise ValueError("Missing or linked source template")
            yield template


def source_name(root, path):
    return path.name if path.name in NOTICES else str(path.relative_to(root))


def sources(root):
    result = {source_name(root, p): _file(p) for p in source_files(root)}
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


def check(folder, state, *, runnable=False, detached=False):
    spec = specification(folder, state)
    if (
        not isinstance(spec, dict)
        or not isinstance(spec.get("steps"), list)
        or not all(
            isinstance(step, dict) and isinstance(step.get("task"), str)
            for step in spec["steps"]
        )
    ):
        raise ValueError("Invalid job specification")
    if (not detached and state["id"] != folder.name) or len(spec["steps"]) != state[
        "total"
    ]:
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
    if (folder / "evidence").is_symlink():
        raise ValueError("Linked evidence directory")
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
            from .weights import check_predictions

            check_predictions(step, plan[i], meta)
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


def delivery_files(folder, state, results):
    """Only verified outputs and the records needed to check them elsewhere."""
    files = {"state.json", "job.json", *results}
    if "plan_sha256" in state:
        files.add("plan.json")
    files.update(str(p.relative_to(folder)) for p in source_files(folder / "source"))
    files.update(f"evidence/step-{i:02}.json" for i in range(state["total"]))
    return files


def check_package(folder, state, results):
    record = folder / "robotops-job.json"
    if record.is_symlink() or not record.is_file():
        raise ValueError("Missing or linked job manifest")
    manifest = read(record)
    expected = {
        "format": "robotops.job/1",
        "id": state["id"],
        "state_sha256": _file(folder / "state.json"),
        "index_sha256": _file(folder / "index.html"),
    }
    if manifest != expected:
        raise ValueError("Job manifest or recorded state changed")
    actual = {str(p.relative_to(folder)) for p in _files(folder)}
    if actual != delivery_files(folder, state, results) | {record.name, "index.html"}:
        raise ValueError("Unexpected or missing package file")
