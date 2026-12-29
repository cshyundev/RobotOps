"""Check the actual library in use, independently of package metadata."""

import ctypes
import sys
from pathlib import Path

import av
import pytest


def test_video_runtime():
    package = Path(av.__file__).parent
    assert "+robotops." in av.__version__
    assert not any(c.startswith(("libx264", "libx265")) for c in av.codecs_available)
    for name in ("h264", "hevc", "mpeg4", "libdav1d", "vp9", "mjpeg"):
        assert av.Codec(name, "r").is_decoder
    pattern = "libavcodec.*.dylib" if sys.platform == "darwin" else "libavcodec.so.*"
    (codec,) = package.glob(pattern)
    lib = ctypes.CDLL(str(codec))
    lib.avcodec_license.restype = lib.avcodec_configuration.restype = ctypes.c_char_p
    assert lib.avcodec_license() == b"LGPL version 2.1 or later"
    flags = lib.avcodec_configuration().decode().split()
    assert {"--disable-gpl", "--disable-nonfree", "--disable-autodetect"} <= set(flags)
    assert not any(
        flag.startswith(("--enable-gpl", "--enable-nonfree", "--enable-libx26"))
        for flag in flags
    )


def test_source_checksum_before_unpack(tmp_path, monkeypatch):
    from video import backend

    monkeypatch.setenv("ROBOTOPS_VIDEO_SOURCES", str(tmp_path))
    (tmp_path / next(iter(backend.SOURCES)).split("/")[-1]).write_bytes(b"changed")
    with pytest.raises(ValueError, match="checksum"):
        next(backend.sources(tmp_path))
