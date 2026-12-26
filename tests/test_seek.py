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
