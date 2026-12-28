"""Non-destructive windows and standalone, pickle-free episode archives."""

from copy import copy
from dataclasses import replace
from decimal import Decimal
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np

from . import camera, data, progress
from .playback import Playback
from .workspace_inputs import encode, stamps


def clip(store, parent, eid, entry, window):
    ep, _ = store.open(parent, eid)
    t = data.capture_difference(ep.t, ep.t[0])
    if ep.clock == "index" or not np.isfinite(t).all() or (np.diff(t) <= 0).any():
        raise ValueError("Clipping requires a strictly increasing clock in seconds")
    a, b = map(int, np.searchsorted(t, [window.start_s, window.end_s]))
    if a >= b:
        raise ValueError("Empty clip")
    offset = entry.get("rows", [0])[0]
    entry["rows"] = [offset + a, offset + b]
    entry["notes"] = [
        dict(note, start=max(a, note["start"]) - a, end=min(b - 1, note["end"]) - a)
        for note in entry["notes"]
        if note["start"] < b and note["end"] >= a
    ]


def _samples(stream, section):
    lookup = stream.lookup[section]
    if stream.video or stream.spec.static:
        return replace(stream, lookup=lookup)
    # Preview serializes values as well as lookup. Drop samples outside this window.
    indices = np.unique(lookup[lookup >= 0])
    values = stream.data[indices]
    lookup = np.where(lookup < 0, -1, np.searchsorted(indices, lookup))
    counts = stream.counts[indices] if stream.counts is not None else None
    return replace(stream, lookup=lookup, data=values, counts=counts)


def sliced(ep, rows):
    if not rows:
        return ep
    start, stop = rows
    if not 0 <= start < stop <= len(ep):
        raise ValueError("Clip outside recording")
    section = slice(start, stop)

    def subset(items):
        return {
            k: v[section]
            if isinstance(v, np.ndarray) and v.ndim and len(v) == len(ep)
            else v
            for k, v in items.items()
        }

    e = copy(ep)
    e.arrays, e.paths, e.cameras = map(subset, (ep.arrays, ep.paths, ep.cameras))
    e.meta = dict(ep.meta)
    # External calibration files and native pose providers use original row indices.
    lens = camera.calibration(ep)
    for item in lens["items"]:
        for key in ("K", "poses"):
            if len(item.get(key, [])) > 1:
                item[key] = item[key][section]
    e.window_calibration = lens
    e.meta["offsets"] = {
        k: ep.meta.get("offsets", {}).get(k, 0) + start for k in e.cameras
    }
    if "keyframes" in ep.meta:
        e.meta["keyframes"] = ep.meta["keyframes"][section]

    # Preserve directory indices and floating RGB scale from the parent.
    def frame(i, cam=None):
        if not 0 <= i < len(e):
            raise IndexError(i)
        return ep.frame(i + start, cam)

    e.frame = frame
    e.t = ep.t[section]
    if hasattr(ep, "streams"):
        e.streams = {name: _samples(s, section) for name, s in ep.streams.items()}
        e.meta["origin_s"] = str(Decimal(ep.meta["origin_s"]) + Decimal(str(e.t[0])))
        e.t = data.capture_difference(e.t, e.t[0])
    if ep.robot:
        e.robot = subset(ep.robot)
        if "links" in ep.robot:
            e.robot["links"] = subset(ep.robot["links"])
    # Native labels are already mapped to clipped workspace annotations.
    e.labels = []
    return e


def recipe(store, ref):
    body = store.release(ref)
    return dict(
        schema="robotops.release/1",
        release=ref,
        digest=store.get("release", ref)["digest"],
        parents=body.get("parents", {}),
        artifacts=body.get("artifacts", {}),
        episodes={
            k: {
                key: val
                for key, val in v.items()
                if key
                in (
                    "origin",
                    "family",
                    "identity",
                    "notes",
                    "rows",
                    "annotation_revision",
                )
            }
            for k, v in body["episodes"].items()
        },
    )


def _episode(z, ep, eid, player):
    count = 0

    def save(a):
        nonlocal count
        progress.report("archive", bytes=z.fp.tell())
        count += 1
        name = f"episodes/{eid}/{count}.npy"
        with z.open(name, "w", force_zip64=True) as f:
            np.save(f, a, allow_pickle=False)
        return name

    def group(items):
        return {key: save(value) for key, value in items.items()}

    doc = dict(
        t=save(ep.t),
        clock=ep.clock,
        arrays=group(ep.arrays),
        paths=group(ep.paths),
        calibration=camera.calibration(ep),
        cameras={},
        streams={},
    )
    if "cloud" in ep.meta:
        doc["cloud"] = save(np.asarray(ep.meta["cloud"]))
    if ep.robot:
        doc["robot"] = dict(
            q=save(ep.robot["q"]),
            names=ep.robot["names"],
            tcp=ep.robot["tcp"],
            links=group(ep.robot.get("links", {})),
        )
    for name, s in getattr(ep, "streams", {}).items():
        # Only retain samples actually referenced by this clip.
        indices = np.unique(s.lookup[s.lookup >= 0])
        lookup = np.where(s.lookup < 0, -1, np.searchsorted(indices, s.lookup))
        item = dict(**s.describe(), lookup=save(lookup))
        item.update(
            {
                k: v
                for k in ("edges", "camera", "labels")
                if (v := getattr(s.spec, k)) is not None
            }
        )
        if not s.video:
            item["values"] = save(s.data[indices])
        if s.faces is not None:
            item["faces"] = save(s.faces)
        if s.counts is not None:
            item["counts"] = save(s.counts[indices])
        doc["streams"][name] = item
    if "origin_s" in ep.meta:
        doc["origin_s"] = ep.meta["origin_s"]
    for j, name in enumerate(ep.cameras):
        stream = getattr(ep, "streams", {}).get(name)
        if stream and not stream.video:
            continue
        frames = []
        for row in range(len(ep)):
            progress.report(
                "archive",
                bytes=z.fp.tell(),
                camera=j + 1,
                cameras=len(ep.cameras),
                frame=row,
                frames=len(ep),
            )
            if stream and stream.lookup[row] < 0:
                frames.append(None)
                continue
            path = f"episodes/{eid}/camera{j}/{row}.png"
            with z.open(path, "w", force_zip64=True) as f:
                player.frame(ep, row, name).save(f, format="PNG")
            frames.append(path)
        doc["cameras"][name] = frames
    return doc


def archive(store, ref, file, owner):
    doc = recipe(store, ref)
    player = Playback()
    try:
        with ZipFile(file, "w", compression=ZIP_DEFLATED, compresslevel=1) as z:
            for number, (eid, entry) in enumerate(doc["episodes"].items(), 1):
                ep, scopes = store.open(ref, eid)
                progress.report(
                    "archive",
                    episode=number,
                    episodes=len(doc["episodes"]),
                    bytes=file.tell(),
                )
                entry.update(_episode(z, ep, eid, player))
                if any(stamps(paths) != snapshot for paths, snapshot in scopes):
                    raise ValueError("Source changed during export")
            store.verified(ref)
            z.writestr("manifest.json", encode(doc))
            if owner:
                z.writestr("owner.json", encode(owner))
    finally:
        player.close()
