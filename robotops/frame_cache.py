"""Bounded compressed previews shared by single and multi-camera requests."""

import io
import struct
import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

from PIL import Image

from .thumbnail import thumbnail

MAX_CAMERAS = 8
CAMERA_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="cameras")


def encode(playback, ep, index, cam, preview):
    extra = getattr(ep, "view_cameras", {}).get(cam)
    if extra is not None:
        ep, cam, lookup = extra
        index = int(lookup[index])
        if index < 0:
            from PIL import ImageDraw

            im = Image.new("RGB", (480, 270), "#151b20")
            ImageDraw.Draw(im).text((240, 135), "No matching frame", anchor="mm")
            buf = io.BytesIO()
            im.save(buf, "PNG")
            return buf.getvalue(), "image/png"
    im = playback.frame(ep, index, cam)
    stream = getattr(ep, "streams", {}).get(cam)
    buf = io.BytesIO()
    if stream and stream.spec.type not in {"image", "video"}:
        if stream.spec.type == "mask":
            im.thumbnail((864, 540), resample=Image.Resampling.NEAREST)
        else:
            im = thumbnail(im)
        im.save(buf, "PNG")
        return buf.getvalue(), "image/png"
    if preview:
        im.thumbnail((576, 360), resample=Image.Resampling.BILINEAR)
        im.save(buf, "JPEG", quality=75)
    else:
        thumbnail(im).save(buf, "JPEG", quality=85)
    return buf.getvalue(), "image/jpeg"


class PreviewCache:
    """Cache compressed bytes only. Validate before lookup and before publishing misses."""

    def __init__(self, playback, budget=48 * 1024**2):
        self.playback = playback
        self.budget = budget
        self.size = 0
        self.entries = OrderedDict()
        self.lock = threading.Lock()

    def _put(self, key, value):
        with self.lock:
            if key in self.entries or len(value[0]) > self.budget:
                return
            self.entries[key] = value
            self.size += len(value[0])
            while self.size > self.budget or len(self.entries) > 320:
                _, (payload, _) = self.entries.popitem(last=False)
                self.size -= len(payload)

    def read(self, ep, ident, revision, index, cameras, preview, validate):
        if not 1 <= len(cameras) <= MAX_CAMERAS or len(set(cameras)) != len(cameras):
            raise ValueError("Choose one to eight distinct cameras")
        if not 0 <= index < len(ep) or any(
            c not in ep.cameras and c not in getattr(ep, "view_cameras", {})
            for c in cameras
        ):
            raise ValueError("Unknown camera or row")
        keys = [(ident, revision, index, cam, preview) for cam in cameras]
        values = {}
        with self.lock:
            for key in keys:
                if key in self.entries:
                    self.entries.move_to_end(key)
                    values[key] = self.entries[key]
        missing = [key for key in keys if key not in values]
        if missing:

            def render(key):
                return encode(self.playback, ep, index, key[3], preview)

            if len(missing) == 1:
                values[missing[0]] = render(missing[0])
            else:
                values.update(
                    zip(missing, CAMERA_POOL.map(render, missing), strict=True)
                )
            validate()
            for key in missing:
                self._put(key, values[key])
        if len(keys) == 1:
            return values[keys[0]]
        # Network byte order lengths followed by JPEG/PNG bytes in request order.
        payloads = [values[k][0] for k in keys]
        header = struct.pack(f"!{len(keys)}I", *map(len, payloads))
        return header + b"".join(payloads), "application/octet-stream"
