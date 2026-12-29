"""Replayable RGB inputs shared across the models in one inference step."""

import tempfile
from pathlib import Path

from PIL import Image

from .playback import Playback

RGB_MEMORY_LIMIT = 64 * 2**20


class FrameStore:
    """Spill large clips to an anonymous file, retaining frame order and size."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.sizes = []
        self._memory = []
        self._offsets = []
        self._file = None
        self.nbytes = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        if self._file is not None:
            self._file.close()
        self._memory.clear()

    def _append(self, im):
        if im.mode != "RGB":
            im = im.convert("RGB")
        size = im.width * im.height * 3
        if self._file is None and self.nbytes + size > RGB_MEMORY_LIMIT:
            self._file = tempfile.TemporaryFile(dir=self.folder)
            for old in self._memory:
                self._file.write(old.tobytes())
            self._memory.clear()
        self.sizes.append(im.size)
        self._offsets.append(self.nbytes)
        self.nbytes += size
        if self._file is None:
            self._memory.append(im)
        else:
            self._file.write(im.tobytes())

    def read(self, ep, idx, camera, *, player=None):
        if self.sizes:
            raise RuntimeError("Frames already loaded")
        playback = player or Playback()
        try:
            for i in idx:
                self._append(playback.frame(ep, i, camera))
        finally:
            if player is None:
                playback.close()

    @property
    def spilled(self):
        return self._file is not None

    def __len__(self):
        return len(self.sizes)

    def rgb_bytes(self, index):
        """Read one packed RGB frame without decoding a spill back into PIL."""
        if self._file is None:
            return self._memory[index].tobytes()
        width, height = self.sizes[index]
        self._file.seek(self._offsets[index])
        data = self._file.read(width * height * 3)
        if len(data) != width * height * 3:
            raise ValueError("Truncated RGB frame")
        return data

    def __getitem__(self, key):
        if isinstance(key, slice):
            return [self[i] for i in range(*key.indices(len(self)))]
        if self._file is None:
            return self._memory[key]
        return Image.frombytes("RGB", self.sizes[key], self.rgb_bytes(key))
