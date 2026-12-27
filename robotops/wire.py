"""Strict JSON with bounded reuse of immutable viewer snapshot sections."""

import json
import weakref

import numpy as np

try:
    from ._robotops_native import numeric
except ModuleNotFoundError as exc:
    if exc.name != __package__ + "._robotops_native":
        raise
    numeric = None


def supported(x):
    return x.ndim in (1, 2) and x.size >= 128 and x.dtype == np.float64


def arrays(value):
    """Only descend into known mapping fields. Other values use strict JSON."""
    if numeric is None:
        return encode(value)
    if isinstance(value, np.ndarray):
        return numeric(value.tobytes(), value.shape[1] if value.ndim == 2 else None)
    if isinstance(value, dict) and all(isinstance(k, str) for k in value):
        return (
            b"{"
            + b",".join(
                encode(key) + b":" + arrays(item) for key, item in value.items()
            )
            + b"}"
        )
    return encode(value)


def encode(value):
    return json.dumps(
        value, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()


def combine(first, second):
    """Join two nonempty, disjoint JSON objects produced by our own encoders."""
    return b"".join((first[:-1], b",", second[1:]))


class LastEncoding:
    """One response per route. Never keep a loaded episode alive for reuse."""

    def __init__(self):
        self._last = None

    def get(self, episode, build, *, visuals=None):
        last = self._last
        if last is not None and last[0]() is episode and last[1] is visuals:
            return last[2]
        result = build()
        if len(result) <= 16 * 2**20:
            self._last = weakref.ref(episode), visuals, result
        return result
