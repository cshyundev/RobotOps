"""Bounded parallel Pillow downsampling for the viewer's RGB previews."""

from concurrent.futures import ThreadPoolExecutor
from math import gcd

from PIL import Image

_LIMIT = (864, 540)
_POOL = ThreadPoolExecutor(max_workers=6, thread_name_prefix="thumbnail")


def thumbnail(image):
    width, height = image.size
    if width <= _LIMIT[0] and height <= _LIMIT[1]:
        return image

    # Only split at exact integer source AND destination rows. Require an
    # exact aspect ratio and no reducing_gap pre-pass. Other sizes, modes
    # and small inputs use Pillow's complete thumbnail policy.
    w, h = _LIMIT
    if width * h >= height * w:
        h = height * w // width
    else:
        w = width * h // height
    common = gcd(height, h)
    if (
        image.mode != "RGB"
        or width * height < 1_000_000
        or width * h != height * w
        or height >= 4 * h
        or common < 2
    ):
        image.thumbnail(_LIMIT)
        return image

    image.load()
    count = min(6, common)
    cuts = [i * common // count for i in range(count + 1)]

    def stripe(i):
        a, b = cuts[i : i + 2]
        top = a * h // common
        bottom = b * h // common
        # Resize from the entire image so bicubic taps can cross boundaries.
        box = (0, a * height // common, width, b * height // common)
        part = image.resize((w, bottom - top), Image.Resampling.BICUBIC, box)
        return top, part

    result = Image.new("RGB", (w, h))
    for top, block in _POOL.map(stripe, range(count)):
        result.paste(block, (0, top))
    return result
