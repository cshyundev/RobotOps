"""Small untrusted context and explicit per-turn attachments for chat."""

import base64
import io
from typing import Literal

from PIL import Image, ImageOps
from pydantic import Field

from .workspace_schema import Ref, Request


class Recording(Request):
    id: str = Field(min_length=1, max_length=256)
    title: str = Field(max_length=100)


class Release(Request):
    id: Ref
    title: str = Field(max_length=100)
    can_zip: bool


class Candidates(Request):
    recordings: list[Recording] = Field(max_length=10)
    releases: list[Release] = Field(max_length=10)

    def allowed(self, operation):
        if operation == "register":
            return [r.id for r in self.recordings]
        return [r.id for r in self.releases if operation == "derive" or r.can_zip]


class Attachment(Request):
    name: str = Field(min_length=1, max_length=128)
    kind: Literal["image", "text"]
    data: str = Field(min_length=1, max_length=2_500_000)


def prepare(items):
    if sum(len(item.data) for item in items) > 2_500_000:
        raise ValueError("Attachments too large")
    text, images = [], []
    for item in items:
        if item.kind == "text":
            if len(item.data.encode()) > 24000 or "\0" in item.data:
                raise ValueError("Expected a UTF-8 attachment up to 24 KB")
            text.append(dict(name=item.name, content=item.data))
            continue
        try:
            raw = base64.b64decode(item.data, validate=True)
            with Image.open(io.BytesIO(raw), formats=("JPEG", "PNG", "WEBP")) as image:
                if max(image.size) > 4096 or image.width * image.height > 8_000_000:
                    raise ValueError
                output = io.BytesIO()
                photo = ImageOps.exif_transpose(image).convert("RGB")
                photo.thumbnail((1600, 1600))
                photo.save(output, "JPEG", quality=90)
                images.append(base64.b64encode(output.getvalue()).decode("ascii"))
        except (Image.DecompressionBombError, OSError, ValueError, SyntaxError):
            raise ValueError("Invalid or oversized image") from None
    return text, images
