"""Strict JSON with bounded reuse of immutable viewer snapshot sections."""

import json
import weakref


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
