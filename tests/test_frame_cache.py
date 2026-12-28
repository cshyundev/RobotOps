"""Grouped previews use one checked revision, including on byte-cache hits."""

import io
import struct
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from robotops.data import Episode
from robotops.frame_cache import PreviewCache
from robotops.playback import Playback


def test_preview_cache_protocol_budget_and_revisions():
    cameras = {
        name: np.full((1, 400, 640, 3), v, np.uint8)
        for name, v in (("a", 10), ("b", 220))
    }
    ep = Episode(SimpleNamespace(), np.arange(1), "index", cameras=cameras)
    playback = Playback()
    checks = []

    def read(cache, cams, rev="rev", preview=False):
        return cache.read(
            ep, "source", rev, 0, cams, preview, lambda: checks.append(rev)
        )[0]

    cache = PreviewCache(playback)
    pair = read(cache, ["b", "a"])
    assert checks == ["rev"]
    a, b = read(cache, ["a"]), read(cache, ["b"])
    assert pair == struct.pack("!II", len(b), len(a)) + b + a
    assert checks == ["rev"]
    assert Image.open(io.BytesIO(a)).size == (640, 400)
    assert Image.open(io.BytesIO(read(cache, ["a"], preview=True))).size == (576, 360)
    assert read(cache, ["a"], "new") == a and checks == ["rev", "rev", "new"]
    small = PreviewCache(playback, budget=max(len(a), len(b)))
    read(small, ["a", "b"])
    assert small.size == len(b) and len(small.entries) == 1
    for cams in ([], ["a", "a"], ["unknown"], list("abcdefghi")):
        with pytest.raises(ValueError):
            read(cache, cams)
    playback.close()


def test_changed_during_decode_never_enters_cache():
    ep = Episode(
        None, np.arange(1), "index", cameras={"c": np.zeros((1, 10, 20, 3), np.uint8)}
    )
    cache = PreviewCache(Playback())

    def changed():
        raise ValueError("changed")

    with pytest.raises(ValueError, match="changed"):
        cache.read(ep, "id", "rev", 0, ["c"], False, changed)
    assert cache.size == 0 and not cache.entries
    cache.playback.close()
