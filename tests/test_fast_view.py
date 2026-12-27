from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest
from PIL import Image

from robotops.thumbnail import thumbnail


@pytest.mark.parametrize(
    "size",
    [
        (1920, 1200),
        (1920, 1080),
        (1280, 960),
        (1080, 1920),
        (2160, 1440),
        (1600, 1000),
        (3840, 2160),
        (1241, 967),
        (640, 480),
    ],
)
def test_thumbnail_exact(size):
    rng = np.random.default_rng(42)
    im = Image.fromarray(rng.integers(0, 256, size[::-1] + (3,), np.uint8))
    expected = im.copy()
    expected.thumbnail((864, 540))
    actual = thumbnail(im)
    assert actual.size == expected.size
    assert actual.tobytes() == expected.tobytes()


def test_concurrent_thumbnails():
    images = [Image.new("RGB", (1920, 1080), (i, 255 - i, 0)) for i in range(8)]
    with ThreadPoolExecutor(4) as pool:
        for i, im in enumerate(pool.map(thumbnail, images)):
            assert im.getextrema() == ((i, i), (255 - i, 255 - i), (0, 0))


def test_video_size_replaced(tmp_path, monkeypatch):
    import av

    from robotops.camera import _size

    path = tmp_path / "clip.mp4"
    calls = []

    class Clip:
        def __enter__(self):
            self.streams = self
            self.video = [self]
            self.width, self.height = path.stat().st_size, 3
            return self

        def __exit__(self, *args):
            calls.append(self.width)

    monkeypatch.setattr(av, "open", lambda p: Clip())
    path.write_bytes(b"x")
    assert _size(path) == _size(path) == [1, 3]
    path.write_bytes(b"xyz")
    assert _size(path) == [3, 3]
    assert calls == [1, 3]


def test_encoding_depends_on_episode_and_mesh_identity():
    import weakref

    from robotops.wire import LastEncoding

    class Snapshot:
        pass

    cache = LastEncoding()
    a = Snapshot()
    ref = weakref.ref(a)
    shape = {}
    assert cache.get(a, lambda: b"a", visuals=shape) == b"a"
    assert cache.get(a, lambda: b"bad", visuals=shape) == b"a"
    assert cache.get(a, lambda: b"b", visuals={}) == b"b"
    del a
    assert ref() is None
    assert cache.get(Snapshot(), lambda: b"c", visuals=shape) == b"c"
