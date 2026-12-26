"""Validate a job before writing it to the queue. No model downloads or execution."""

import copy
import re
import shutil
import sys
from importlib.util import find_spec
from pathlib import Path

from .frames import RGB_MEMORY_LIMIT
from .hub import CLASSIC, MODELS, validate_disks
from .util import STATE


def _text(value):
    if not isinstance(value, str) or "\x00" in value:
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _strings(items):
    return (
        isinstance(items, list)
        and bool(items)
        and all(_text(x) and x.strip() for x in items)
    )


def _ints(items):
    return (
        isinstance(items, list)
        and bool(items)
        and all(type(x) is int and x >= 0 for x in items)
    )


def config(spec):
    if (
        not isinstance(spec, dict)
        or set(spec) - {"title", "steps"}
        or not isinstance(spec.get("steps"), list)
        or not spec["steps"]
    ):
        raise ValueError("A job requires a nonempty steps list and optional title")
    if "title" in spec and not _text(spec["title"]):
        raise ValueError("title must be text")
    keys = {
        "infer": {
            "id",
            "models",
            "frames",
            "camera",
            "batch",
            "device",
            "revisions",
            "box",
            "foreground_disks",
        },
        "audit": {"ids", "deep"},
        "command": {"argv"},
        "inspect": {"path"},
    }
    for i, step in enumerate(spec["steps"]):

        def require(ok, msg):
            if not ok:
                raise ValueError(f"steps[{i}]: {msg}")

        require(
            isinstance(step, dict)
            and isinstance(step.get("task"), str)
            and step["task"] in keys,
            "unknown task",
        )
        task = step["task"]
        extra = set(step) - keys[task] - {"task", "timeout_s"}
        require(not extra, f"unknown fields {extra}")
        timeout = step.get("timeout_s", 86400)
        require(
            type(timeout) in (int, float) and 0 < timeout <= sys.float_info.max,
            "timeout_s must be a positive finite number in range",
        )
        if task == "command":
            require(
                _strings(step.get("argv")),
                "argv requires nonempty UTF-8 strings without NUL",
            )
        if task == "inspect":
            require(_strings([step.get("path")]), "path required")
        if task == "audit":
            if "ids" in step:
                ids = step["ids"]
                require(
                    _strings(ids) and len(set(ids)) == len(ids),
                    "ids must be unique and nonempty. Omit ids to request the full catalog.",
                )
            require(type(step.get("deep", False)) is bool, "deep must be boolean")
        if task == "infer":
            require(_strings([step.get("id")]), "episode id required")
            models = step.get("models")
            require(
                _strings(models)
                and set(models) <= set(MODELS) | set(CLASSIC)
                and len(set(models)) == len(models),
                "models must contain unique supported names",
            )
            idx = step.get("frames", [0])
            require(
                _ints(idx) and len(idx) <= 512,
                "use 1 to 512 non-negative integer frames",
            )
            if {"track", "flow"}.intersection(models):
                require(
                    len(idx) > 1 and all(a < b for a, b in zip(idx, idx[1:])),
                    "tracking needs at least two strictly increasing frames",
                )
            if "camera" in step:
                require(_strings([step["camera"]]), "invalid camera")
            if "segment" in models or "box" in step:
                box = step.get("box")
                require(
                    _ints(box) and len(box) == 4 and min(box[2:]) > 0,
                    "box requires x,y,width,height",
                )
            if "foreground_disks" in step:
                require(
                    "segment" in models and step["foreground_disks"] is not None,
                    "foreground_disks requires segment and coordinates",
                )
                try:
                    validate_disks(step["foreground_disks"], box, len(idx))
                except ValueError as ex:
                    require(False, str(ex))
            batch = step.get("batch", 4)
            require(
                type(batch) is int and batch > 0, "batch must be a positive integer"
            )
            require(
                step.get("device", "auto") in ("cpu", "mps", "cuda", "auto"),
                "invalid device",
            )
            rev = step.get("revisions", {})
            require(
                isinstance(rev, dict)
                and all(
                    k in MODELS
                    and k in models
                    and isinstance(v, str)
                    and re.fullmatch("[0-9a-f]{40}", v)
                    for k, v in rev.items()
                ),
                "use full cached model revisions",
            )
    return spec


def requires_models(spec, start=0):
    """Only remaining built-in inference steps need the optional runtime."""
    return any(
        step["task"] == "infer" and any(name in MODELS for name in step["models"])
        for step in config(spec)["steps"][start:]
    )


def missing_model_packages():
    return [
        name
        for name in ("torch", "torchvision", "transformers")
        if find_spec(name) is None
    ]


def _storage(width, height, count, models):
    """Estimate dense CPU payloads, excluding NPY headers and model-specific shapes."""
    pixels = width * height
    rgb = pixels * count * 3
    sizes = {}
    if "flow" in models:
        sizes["flow"] = pixels * max(0, count - 1) * 2 * 4
    if "segment" in models:
        sizes["segment"] = pixels * count
    # At most 128 Shi–Tomasi corners, each stored as float32 x,y,visibility.
    track = 128 * 3 * 4 * count if "track" in models else 0
    spill = rgb if rgb > RGB_MEMORY_LIMIT else 0
    path = STATE
    while not path.exists() and path != path.parent:
        path = path.parent
    try:
        free = shutil.disk_usage(path).free
    except OSError:
        free = None
    cold = spill + 2 * (sum(sizes.values()) + track)
    return dict(
        sampled_size_wh=[width, height],
        rgb_bytes=rgb,
        temporary_rgb_bytes=spill,
        dense_output_bytes=sizes,
        track_max_bytes=track,
        cold_storage_estimate_bytes=cold,
        unestimated_models=[k for k in models if k in MODELS],
        state_free_bytes=free,
        warning="Estimated CPU outputs, cache and temporary RGB exceed free disk space"
        if free is not None and cold > free
        else None,
    )


def plan(spec, *, verify_assets=False):
    from .data import catalog, load
    from .hub import snapshot
    from .inputs import capture
    from .weights import snapshot_digest

    spec = copy.deepcopy(config(spec))
    sources = None
    info = []
    for i, step in enumerate(spec["steps"]):
        task = step["task"]
        row = {"step": i, "task": task}
        if task in ("infer", "audit"):
            if sources is None:
                sources = catalog()
            ids = step.get("ids", list(sources)) if task == "audit" else [step["id"]]
            missing = [k for k in ids if k not in sources]
            if missing:
                raise ValueError(f"steps[{i}]: unavailable episodes {missing[:5]}")
            if not ids:
                raise ValueError("No registered episodes to audit")
            row.update(episodes=len(ids), examples=ids[:5])
            if task == "audit":
                from .audit_inputs import input_fingerprint

                step["ids"] = ids
                # Audits still examine the files present at execution. Keep a
                # submission baseline so later verification can expose drift.
                row["audit_sources"] = {k: input_fingerprint(sources[k]) for k in ids}
                row["deep"] = step.get("deep", False)
            else:
                ep = load(sources[step["id"]])
                idx = step.get("frames", [0])
                cam = step.get("camera") or next(iter(ep.cameras), None)
                if cam not in ep.cameras:
                    raise ValueError(
                        f"steps[{i}]: available cameras {list(ep.cameras)}"
                    )
                if max(idx) >= len(ep):
                    raise ValueError(f"steps[{i}]: frame outside 0..{len(ep) - 1}")
                try:
                    if verify_assets:
                        row["inputs"], (width, height) = capture(ep, cam, idx)
                    else:
                        width, height = ep.frame(idx[0], cam).size
                except (OSError, IndexError, KeyError, ValueError) as ex:
                    message = (
                        str(ex)
                        if verify_assets
                        else f"cannot read {cam} frame {idx[0]}: {ex}"
                    )
                    raise ValueError(f"steps[{i}]: {message}") from ex
                row["storage"] = _storage(width, height, len(idx), step["models"])
                if "box" in step:
                    x, y, w, h = step["box"]
                    if x + w > width or y + h > height or (w, h) == (width, height):
                        raise ValueError(
                            f"steps[{i}]: box must fit inside {width}x{height} and leave some background"
                        )
                step["camera"] = cam
                row.update(
                    camera=cam,
                    frames=len(idx),
                    range=[min(idx), max(idx)],
                    models=step["models"],
                )
                if verify_assets:
                    revisions = step.setdefault("revisions", {})
                    for model in step["models"]:
                        if model not in MODELS:
                            continue
                        p = snapshot(model, revisions.get(model))
                        revisions[model] = p.name
                        row.setdefault("model_sha256", {})[model] = snapshot_digest(p)
                    row["revisions"] = revisions
        elif task == "inspect":
            path = Path(step["path"]).expanduser().resolve(strict=True)
            row["path"] = step["path"] = str(path)
        else:
            row["program"] = step["argv"][0]
        info.append(row)
    return spec, info
