"""Named RGB operations. Only typed, immutable recipes cross the owner boundary."""

import base64
import io
import math
import shutil
from importlib.metadata import version
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from . import hub, progress, util, workspace
from .frames import FrameStore
from .playback import Playback
from .workspace_inputs import digest, stamps
from .workspace_schema import OperatorRecipe

BUILTINS = {
    "depth": ("Relative depth", "depth", "frame"),
    "embedding": ("DINOv2 features", "embedding", "frame"),
    "siglip": ("SigLIP2 image features", "embedding", "frame"),
    "flow": ("Optical flow", "flow", "pair"),
    "track": ("Point tracking", "points", "sequence"),
    "segment": ("GrabCut segmentation", "mask", "frame"),
}
LIMIT = 512


def _recipe(store, name):
    if name in BUILTINS:
        return OperatorRecipe(name=name, title=BUILTINS[name][0], base=name)
    return OperatorRecipe.model_validate(store.get("operator", name))


def _describe(recipe):
    _, output, unit = BUILTINS[recipe.base]
    return dict(
        **recipe.model_dump(exclude_none=True),
        output="mask" if recipe.threshold is not None else output,
        unit=unit,
        model=hub.MODELS.get(recipe.base, "OpenCV"),
        requires_box=recipe.base == "segment" and recipe.box is None,
    )


def _register(store, q):
    if (
        q.name in BUILTINS
        or (q.threshold is not None and q.base not in ("depth", "flow"))
        or (q.box and q.base != "segment")
    ):
        raise ValueError(
            "Use a new name, threshold for depth or flow, and box only for segmentation"
        )
    if q.box and not all(q.box[2:]):
        raise ValueError("Choose a positive box size")
    store.write("operator", q.name, q.model_dump(exclude_none=True))
    return _describe(q)


def _search(store, q):
    names = [*BUILTINS, *(r["name"] for r in store.all("operator"))]
    rows = []
    for name in names:
        r = _describe(_recipe(store, name))
        if q.query.casefold() not in " ".join(str(x) for x in r.values()).casefold():
            continue
        try:
            if r["base"] in hub.MODELS:
                hub.neural_runtime()
                r["revision"] = hub.snapshot(r["base"]).name
            r["ready"] = True
        except (OSError, ValueError, ImportError, RuntimeError):
            r["ready"] = False
        rows.append(r)
        if len(rows) == q.limit:
            break
    return rows


def _rows(q, count, unit):
    first = q.start
    if q.mode == "interactive":
        if q.end is not None or q.stride is not None:
            raise ValueError(
                "Interactive uses one sample. Use preview or batch for a range."
            )
        last = first + int(unit != "frame")
    else:
        last = q.end if q.end is not None else count - 1
    if first > last or last >= count:
        raise ValueError("Frame range outside recording")
    step = q.stride or (
        max(1, math.ceil((last - first) / 15)) if q.mode == "preview" else 1
    )
    rows = range(first, last + 1, step)
    if len(rows) > (16 if q.mode == "preview" else LIMIT):
        raise ValueError(
            "Split the interval or increase stride (16 preview, 512 batch)"
        )
    if unit != "frame" and len(rows) < 2:
        raise ValueError("Choose at least two frames")
    return list(rows)


def _units(rows, unit):
    if unit == "sequence":
        return [rows]
    if unit == "pair":
        return [[a, b] for a, b in zip(rows, rows[1:])]
    return [[a] for a in rows]


def _engine(base, device):
    if base not in hub.MODELS:
        if device not in ("auto", "cpu"):
            raise ValueError("OpenCV runs on CPU")
        return dict(device="cpu", revision=version("opencv-python-headless"))
    try:
        runtime = hub.neural_runtime()
        path = hub.snapshot(base)
    except (ImportError, OSError, ValueError, RuntimeError) as err:
        raise ValueError(
            f"Check robotctl models on the owner. Missing or unapproved {base} model or runtime."
        ) from err
    actual = hub.hardware()["device"] if device != "cpu" else "cpu"
    if device not in ("auto", actual):
        raise ValueError("Requested device unavailable")
    return dict(
        device=actual,
        revision=path.name,
        model_sha256=hub.snapshot_digest(path),
        runtime=runtime,
    )


def _entry(store, q, interactive):
    ep, scopes = store.open(q.release, q.episode, interactive=interactive)
    if q.camera not in ep.cameras:
        raise ValueError("Select an available camera")
    recipe = _recipe(store, q.operator)
    spec = _describe(recipe)
    base = recipe.base
    if (q.box and (base != "segment" or recipe.box)) or (
        spec["requires_box"] and not q.box
    ):
        raise ValueError("Specify one segmentation box [x,y,width,height]")
    box = q.box or recipe.box
    if box and not all(box[2:]):
        raise ValueError("Choose a positive box size")
    rows = _rows(q, len(ep), spec["unit"])
    item = store.release(q.release)["episodes"][q.episode]
    offset = item.get("rows", [0])[0]
    engine = _engine(base, q.device)
    engine["decoder"] = version("av")
    root = item.get("origin", q.release)
    source = store.get("release", root)["digest"]
    identity = digest([1, source, item["identity"], q.camera, base, box, engine])
    groups = [
        (digest([identity, [offset + i for i in unit]]), unit)
        for unit in _units(rows, spec["unit"])
    ]
    files = {k: v for _, snap in scopes for k, v in snap.items()}
    info = dict(
        release=q.release,
        episode=q.episode,
        camera=q.camera,
        digest=store.get("release", q.release)["digest"],
        source_digest=source,
        offset=offset,
        operator=spec,
        engine=engine,
        box=box,
        mode=q.mode,
        rows=rows,
    )
    return info, digest([info, files]), files, ep, scopes, groups


def estimate(store, q, limit):
    info, key, files, _, _, groups = _entry(store, q, True)
    known = sum(bool(store.get("inference_unit", k, {})) for k, _ in groups)
    estimate = dict(
        target=q.release,
        episodes=1,
        files=len(files),
        source_bytes=sum(v[2] for v in files.values()),
        storage="cache",
        max_output_bytes=limit,
        compute=info["operator"]["name"],
        operator=info["operator"],
        engine=info["engine"],
        frames=len(info["rows"]),
        first=info["rows"][0],
        last=info["rows"][-1],
        units=len(groups),
        indexed=known,
        free_bytes=shutil.disk_usage(util.STATE).free,
    )
    return estimate, files, key


def _file(base, receipt):
    return util.STATE / "inference" / base / (receipt["key"] + ".npy")


def _cached(base, receipt):
    if not receipt:
        return None
    path = _file(base, receipt)
    if not path.is_file() or path.is_symlink():
        return None
    return hub._read_cache(path, expected_sha=receipt["sha256"])


def _infer(model, info, ep, rows, player):
    base = info["operator"]["base"]
    engine = info["engine"]
    with FrameStore(util.STATE) as frames:
        frames.read(ep, rows, info["camera"], player=player)
        model.run(
            base,
            frames,
            box=info["box"],
            batch=1,
            revision=engine["revision"] if base in hub.MODELS else None,
            expected_model=engine.get("model_sha256"),
            mmap_output=True,
        )
        path = Path(model.last["file"])
        return dict(
            key=path.stem,
            sha256=util.sha(path),
            bytes=path.stat().st_size,
            size=list(frames.sizes[0]),
        ), model.last["cache_hit"]


def run(task, q, expected):
    info, key, _, ep, scopes, groups = workspace.transact(
        lambda s: _entry(s, q, False), seal=False
    )
    if key != expected:
        raise progress.InputsChanged("Inputs changed")
    base = info["operator"]["base"]
    model = hub.Hub(info["engine"]["device"], cache=util.STATE / "inference")
    player = Playback()
    cached = workspace.transact(
        lambda s: {k: s.get("inference_unit", k, {}) for k, _ in groups}, seal=False
    )
    budget = task.max_output_bytes
    outputs = {}
    units = {}
    hits = 0
    try:
        for index, (ident, rows) in enumerate(groups):
            task.update("inference", frame=index, frames=len(groups), reused=hits)
            receipt = cached[ident]
            hit = True
            if _cached(base, receipt) is None:
                if shutil.disk_usage(util.STATE).free < 128 * 1024**2:
                    raise ValueError("Insufficient cache space")
                receipt, hit = _infer(model, info, ep, rows, player)
            hits += int(hit)
            units[ident] = receipt
            selected = rows[:1] if base == "flow" else rows
            for j, row in enumerate(selected):
                outputs[str(row)] = dict(**receipt, index=j)
    finally:
        player.close()
        if model.active:
            model.unload()
    if _engine(base, q.device) | {"decoder": version("av")} != info["engine"]:
        raise progress.InputsChanged("Model changed")
    task.update("finalizing", frame=len(groups), frames=len(groups), reused=hits)
    report = dict(
        **info,
        max_output_bytes=budget,
        new_bytes=budget - task.max_output_bytes,
        result=task.id,
        samples=len(outputs),
        reused=hits,
        computed=len(groups) - hits,
        bytes=sum(v["bytes"] for v in {v["key"]: v for v in units.values()}.values()),
    )

    def publish(store):
        store.release(q.release)
        if any(stamps(roots) != snap for roots, snap in scopes):
            raise progress.InputsChanged("Source changed")
        for ident, receipt in units.items():
            store.write("inference_unit", ident, receipt, update=True)
        store.write("derived", task.id, dict(**report, outputs=outputs))
        return report

    return workspace.transact(publish, True)


def _fetch(store, key):
    doc = store.get("derived", key)
    store.release(doc["release"])
    if doc["digest"] != store.get("release", doc["release"])["digest"]:
        raise ValueError("Stale derived data")
    return doc


def _summary(doc):
    r = {k: v for k, v in doc.items() if k != "outputs"}
    r["available"] = sorted(map(int, doc["outputs"]))
    return r


def _list(store, q):
    store.release(q.release)
    rows = store.db.execute(
        """SELECT id FROM records WHERE kind='derived' AND json_extract(doc,'$.release')=?
        AND json_extract(doc,'$.episode')=? ORDER BY rowid DESC LIMIT ?""",
        (q.release, q.episode, q.limit),
    )
    return [
        dict(
            result=key,
            operator=d["operator"]["name"],
            camera=d["camera"],
            samples=d["samples"],
            mode=d["mode"],
        )
        for (key,) in rows
        for d in [_fetch(store, key)]
    ]


def _data(store, q):
    doc = _fetch(store, q.result)
    receipt = doc["outputs"].get(str(q.frame))
    if not receipt:
        raise ValueError("No derived sample for this row")
    store.verified(doc["release"], interactive=True)
    base = doc["operator"]["base"]
    array = _cached(base, receipt)
    if array is None:
        raise ValueError("Missing or changed cache. Run the operator again.")
    data = array[receipt["index"]]
    if (threshold := doc["operator"].get("threshold")) is not None:
        data = (np.linalg.norm(data, axis=-1) if base == "flow" else data) >= threshold
    return doc, receipt, data


def _render(doc, receipt, data):
    from .preview import depth_image, motion

    kind = doc["operator"]["output"]
    size = receipt["size"]
    canvas = Image.new("RGB", size, "#101823")
    if kind == "depth":
        canvas = depth_image(data, *np.percentile(data, [2, 98])).resize(size)
    elif kind == "flow":
        canvas = motion(canvas, data)
    elif kind == "points":
        draw = ImageDraw.Draw(canvas)
        for x, y, valid in data:
            if valid:
                draw.ellipse((x - 4, y - 4, x + 4, y + 4), fill="#56efc4")
    elif kind == "mask":
        mask = Image.fromarray(data.astype("uint8") * 255).resize(
            size, Image.Resampling.NEAREST
        )
        canvas.paste("#54ebbe", (0, 0, *size), mask)
    else:
        # A signed feature strip, preserving vector order.
        width = math.ceil(math.sqrt(data.size))
        values = np.pad(data, (0, width**2 - data.size)).reshape(width, width)
        canvas = depth_image(values, values.min(), values.max()).resize(
            (448, 448), Image.Resampling.NEAREST
        )
    canvas.thumbnail((1024, 768))
    out = io.BytesIO()
    canvas.save(out, format="PNG")
    return dict(image=base64.b64encode(out.getvalue()).decode(), shape=list(data.shape))


def execute(action, q):
    if action == "operator-register":
        return workspace.transact(lambda s: _register(s, q), True)
    if action == "operators":
        return workspace.transact(lambda s: _search(s, q))
    if action == "derived-list":
        return workspace.transact(lambda s: _list(s, q))
    if action == "derived-info":
        return workspace.transact(lambda s: _summary(_fetch(s, q.id)))
    doc, receipt, data = workspace.transact(lambda s: _data(s, q))
    if action == "derived-export":
        with Path(q.output).expanduser().open("xb") as f:
            np.save(f, data, allow_pickle=False)
        return dict(
            shape=list(data.shape),
            dtype=str(data.dtype),
            sha256=util.sha(Path(q.output).expanduser()),
        )
    return _render(doc, receipt, data)
