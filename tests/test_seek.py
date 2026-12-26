from fractions import Fraction

import av
import numpy as np
import pytest

from robotops.data import video_frame


def movie(p, stamps):
    with av.open(str(p), mode="w") as container:
        stream = container.add_stream("libx264", rate=30)
        stream.cctx.width, stream.cctx.height = 64, 48
        stream.cctx.pix_fmt = "yuv420p"
        stream.cctx.options = {"g": "12", "bf": "2"}
        for i, pts in enumerate(stamps):
            a = np.full((48, 64, 3), i * 4, np.uint8)
            f = av.VideoFrame.from_ndarray(a, format="rgb24")
            f.pts = pts
            f.time_base = Fraction(1, 30)
            container.mux(stream.encode(f))
        container.mux(stream.encode(None))


@pytest.mark.parametrize("vfr", [True, False])
def test_seek_exact_ordinal(tmp_path, vfr):
    p = tmp_path / "example.mp4"
    movie(p, [i + (15 if vfr and i >= 30 else 0) + 3 for i in range(60)])
    with av.open(str(p)) as f:
        frames = [v.to_image().tobytes() for v in f.decode(video=0)]
    assert len(frames) == 60
    errors = [
        i
        for i in (59, 47, 35, 27, 14, 13, 51, 0, 22, 30, 31)
        if video_frame(p, i).tobytes() != frames[i]
    ]
    assert not errors
    with pytest.raises(IndexError):
        video_frame(p, len(frames))


def test_playback_offsets_seek_and_eviction(tmp_path):
    from robotops.data import Episode, Source
    from robotops.playback import Playback

    paths = [tmp_path / f"{k}.mp4" for k in range(2)]
    for p in paths:
        movie(p, [i + (8 if i >= 25 else 0) for i in range(60)])
    episode = Episode(
        Source("a", "Test", "a", paths[0]),
        np.arange(52),
        "index",
        cameras=dict(left=paths[0], right=paths[1]),
        meta={"offsets": {"right": 7}},
    )
    player = Playback(1)
    with av.open(str(paths[0])) as f:
        ref = [v.to_image().tobytes() for v in f.decode(video=0)]
    for cam, offset in [("left", 0), ("right", 7), ("left", 0)]:
        previous = next(iter(player.cursors.values()), None)
        for i in [0, 1, 2, 15, 20, 25, 27, 48, 51, 49, 14]:
            assert player.frame(episode, i, cam).tobytes() == ref[i + offset]
        if previous:
            assert previous.file is None
    for i in [-1, 52]:
        with pytest.raises(IndexError):
            player.frame(episode, i, "left")
    player.close()
    assert not player.cursors
    with pytest.raises(RuntimeError):
        player.frame(episode, 0, "left")


def test_concurrent_playback(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    from robotops.data import Episode, Source
    from robotops.playback import Playback

    paths = [tmp_path / f"{k}.mp4" for k in range(3)]
    for p in paths:
        movie(p, range(24))
    episode = Episode(
        Source("a", "Test", "a", paths[0]),
        np.arange(24),
        "index",
        cameras=dict(enumerate(paths)),
    )
    player = Playback(2)
    with av.open(str(paths[0])) as f:
        ref = [v.to_image().tobytes() for v in f.decode(video=0)]
    indices = [(i % 3, i * 5 % 24) for i in range(42)]
    with ThreadPoolExecutor(max_workers=5) as pool:
        result = list(
            pool.map(
                lambda item: player.frame(episode, item[1], item[0]).tobytes(), indices
            )
        )
    assert result == [ref[i] for _, i in indices]
    assert len(player.cursors) <= 2
    player.close()


def test_presentation_clock_and_override(tmp_path):
    from robotops.data import load_dataset
    from robotops.util import write

    p = tmp_path / "timed.mp4"
    stamps = [i + (15 if i >= 30 else 0) + 3 for i in range(60)]
    movie(p, stamps)
    e = load_dataset(p)[0]
    assert e.clock == "presentation"
    np.testing.assert_allclose(e.t, (np.asarray(stamps) - 3) / 30, atol=1e-6)
    assert e.t[30] - e.t[29] > 0.5
    write(p.with_suffix(".json"), dict(timestamp=(np.arange(60) * 0.02).tolist()))
    e = load_dataset(p)[0]
    assert e.clock == "recorded" and e.t[30] == pytest.approx(0.6)


@pytest.mark.parametrize(
    "data,field",
    [
        ([], "object"),
        ({"signals": []}, "signals"),
        ({"signals": {"grip": ["a"]}}, "grip"),
        ({"signals": {"grip": 1.5}}, "grip"),
        ({"segments": 3}, "segments"),
        ({"timestamp": True}, "timestamp"),
        ({"timestamp": [False, True]}, "timestamp"),
        ({"timestamp": [[0], [1]]}, "timestamp"),
    ],
)
def test_invalid_sidecar_errors_name_field(tmp_path, data, field):
    from robotops.data import load_dataset
    from robotops.util import write

    p = tmp_path / "clip.mp4"
    movie(p, range(2))
    write(p.with_suffix(".json"), data)
    with pytest.raises(ValueError, match=field):
        load_dataset(p)[0]


def test_replaced_video_with_same_mtime_and_size_reopens_decoder(tmp_path):
    import os

    from robotops.data import load_dataset
    from robotops.playback import Playback

    p = tmp_path / "clip.mp4"
    edited = tmp_path / "replacement.mp4"
    movie(p, range(30))
    movie(edited, [i + (10 if i >= 12 else 0) for i in range(30)])
    total = max(x.stat().st_size for x in [p, edited]) + 8
    for path in [p, edited]:
        extra = total - path.stat().st_size
        with path.open("ab") as f:
            f.write(extra.to_bytes(4, "big") + b"free" + bytes(extra - 8))
    st = p.stat()
    pool = Playback(capacity=1)
    try:
        e = load_dataset(p)[0]
        pool.frame(e, 0, "video")
        old = next(iter(pool.cursors.values()))
        os.utime(edited, ns=(st.st_atime_ns, st.st_mtime_ns))
        edited.replace(p)
        e2 = load_dataset(p)[0]
        pool.frame(e2, 1, "video")
        assert e2.t[12] - e.t[12] == pytest.approx(10 / 30)
        assert old.file is None and len(pool.cursors) == 1
    finally:
        pool.close()
