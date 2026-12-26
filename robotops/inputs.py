"""Pin only the camera samples and clock values that an inference step selects."""

import hashlib
from contextlib import closing

from .playback import Playback


def image_digest(image):
    digest = hashlib.sha256(repr((image.mode, image.size)).encode())
    digest.update(image.tobytes())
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
                frame = cursor.frame(ep, i, camera) if images is None else images[pos]
            except (OSError, IndexError, KeyError, ValueError) as exc:
                raise ValueError(
                    f"Cannot read {ep.src.id} {camera} frame {i}: {exc}"
                ) from exc
            if size is None:
                size = frame.size
            elif size != frame.size:
                raise ValueError(
                    f"Inconsistent size for {ep.src.id} {camera} frame {i}"
                )
            hashes.append(image_digest(frame))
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
