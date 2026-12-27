"""Compare submitted inference selections and audit fingerprints to local sources."""

import hashlib
from contextlib import closing

from .frames import FrameStore
from .playback import Playback


def image_digest(image):
    return _digest(image.mode, image.size, image.tobytes())


def _digest(mode, size, data):
    digest = hashlib.sha256(repr((mode, size)).encode())
    digest.update(data)
    return digest.hexdigest()


def clock_digest(episode, indices):
    values = episode.t[indices]
    dtype = values.dtype.newbyteorder("<")
    digest = hashlib.sha256(dtype.str.encode())
    digest.update(values.astype(dtype, copy=False).tobytes())
    return digest.hexdigest()


def capture(ep, camera, indices, *, images=None):
    """Read one image at a time, reusing a cursor or the worker's exact inputs."""
    if camera not in ep.cameras:
        raise ValueError(f"Missing camera {camera!r} in {ep.src.id}")
    hashes = []
    size = None
    with closing(Playback()) as cursor:
        for pos, i in enumerate(indices):
            try:
                if isinstance(images, FrameStore):
                    shape = images.sizes[pos]
                    digest = _digest("RGB", shape, images.rgb_bytes(pos))
                else:
                    frame = (
                        cursor.frame(ep, i, camera) if images is None else images[pos]
                    )
                    shape = frame.size
                    digest = image_digest(frame)
            except (OSError, IndexError, KeyError, ValueError) as exc:
                raise ValueError(
                    f"Cannot read {ep.src.id} {camera} frame {i}: {exc}"
                ) from exc
            if size is None:
                size = shape
            elif size != shape:
                raise ValueError(
                    f"Inconsistent size for {ep.src.id} {camera} frame {i}"
                )
            hashes.append(digest)
    return dict(
        images_sha256=hashes, clock=ep.clock, times_sha256=clock_digest(ep, indices)
    ), size


def compare(expected, actual, step):
    if not isinstance(expected, dict) or not isinstance(actual, dict):
        raise ValueError("Missing input record")
    label = f"{step['id']} {step['camera']}"
    indices = step.get("frames", [0])
    old, new = expected.get("images_sha256"), actual.get("images_sha256")
    if not all(isinstance(d, list) and len(d) == len(indices) for d in (old, new)):
        raise ValueError(f"Incomplete input hashes for {label}")
    for row, a, b in zip(indices, old, new, strict=True):
        if a != b:
            raise ValueError(
                f"Input changed: {label} frame {row}. Use retry to submit the new selection."
            )
    if not expected.get("times_sha256") or any(
        expected.get(k) != actual.get(k) for k in ("clock", "times_sha256")
    ):
        raise ValueError(
            f"Input changed: {label} time axis. Use retry to submit the new selection."
        )


def verify_current(spec, plan):
    from .data import catalog, load

    if plan is None:
        raise ValueError("No recorded input plan for this legacy job")
    rows = catalog()
    count = 0
    for j, step in enumerate(spec["steps"]):
        if step["task"] != "infer":
            continue
        idx = step.get("frames", [0])
        if step["id"] not in rows:
            raise ValueError(f"Missing original episode: {step['id']}")
        ep = load(rows[step["id"]])
        actual, _ = capture(ep, step["camera"], idx)
        compare(plan[j].get("inputs"), actual, step)
        count += len(idx)
        del ep
    if not count:
        raise ValueError("No inference inputs in this job")
    return count


def verify_audits(folder, spec, plan):
    """Verify every audit against the catalog and, when recorded, submission."""
    import re

    from .audit_inputs import compare_sources
    from .data import catalog
    from .records import load_complete

    audits = [(i, row) for i, row in enumerate(spec["steps"]) if row["task"] == "audit"]
    if not audits:
        raise ValueError("--sources requires an audit step in this job")
    sources = catalog()
    details = []
    differences = []
    matched = 0
    for index, step in audits:
        saved = folder / f"step-{index:02}"
        info, records, _ = load_complete(saved, with_fingerprints=True)
        ids = step.get("ids")
        if (
            info["deep"] is not step.get("deep", False)
            or ids is not None
            and (
                not isinstance(ids, list)
                or not all(isinstance(k, str) for k in ids)
                or len(ids) != len(records)
                or set(ids) != records.keys()
            )
        ):
            raise ValueError(f"Audit selection does not match job step {index}")
        submitted = plan is not None and "audit_sources" in plan[index]
        baseline = plan[index]["audit_sources"] if submitted else None
        if submitted and (
            not isinstance(baseline, dict)
            or baseline.keys() != records.keys()
            or not all(
                isinstance(v, str) and re.fullmatch(r"[a-f0-9]{64}", v)
                for v in baseline.values()
            )
        ):
            raise ValueError(f"Invalid audit source fingerprints in step {index}")
        result = compare_sources(records, sources, info["deep"])
        by_id = {entry["id"]: entry["reason"] for entry in result["differences"]}
        for name, record in sorted(records.items()):
            reason = by_id.get(name)
            changed = (
                submitted
                and record.get("input_fingerprint") is not None
                and baseline[name] != record["input_fingerprint"]
            )
            if reason or changed:
                delta = dict(
                    step=index, id=name, reason=reason or "changed_since_submission"
                )
                if reason and changed:
                    delta["changed_since_submission"] = True
                differences.append(delta)
            else:
                matched += 1
        details.append(
            dict(
                step=index,
                episodes=len(records),
                deep=info["deep"],
                submission_checked=submitted,
            )
        )
    return dict(matched=matched, differences=differences, steps=details)
