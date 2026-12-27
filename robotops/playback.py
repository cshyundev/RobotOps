"""Bounded, presentation-time checked video cursors for the live viewer."""

import threading
from collections import OrderedDict
from pathlib import Path

import av

from .data import _INDEX_LOCKS, _presentation_times, video_frame
from .util import file_stamp


class _Cursor:
    def __init__(self, rewind_bytes):
        self.rewind_bytes = rewind_bytes
        self.rewind = OrderedDict()
        self.retained = 0
        self.lock = threading.Lock()
        self.file = self.frames = None
        self.previous = -1

    def clear_rewind(self):
        self.rewind.clear()
        self.retained = 0

    def reset(self):
        self.clear_rewind()
        self.frames = None
        self.previous = -1
        if self.file is not None:
            self.file.close()
            self.file = None

    def remember(self, frame):
        size = sum(p.buffer_size for p in frame.planes)
        if size <= 0 or size > self.rewind_bytes or frame.pts in self.rewind:
            return
        while self.retained + size > self.rewind_bytes:
            _, (_, cost) = self.rewind.popitem(last=False)
            self.retained -= cost
        self.rewind[frame.pts] = (frame, size)
        self.retained += size

    def read(self, path, index, times):
        target = int(times[index])
        # Preserve the decoder position on a hit. A later forward read can
        # continue from the actual last decoded frame.
        if target in self.rewind:
            return self.rewind[target][0].to_image()
        if (
            self.rewind
            and index > 16
            and next(reversed(self.rewind)) < times[index - 16]
        ):
            self.clear_rewind()
        # Only collect frames already decoded while seeking backwards. Never
        # seek to an earlier keyframe merely to populate this cache.
        reverse = self.rewind_bytes > 0 and 0 < self.previous - index <= 32
        earliest = int(times[max(0, index - 16)]) if reverse else None
        if self.frames is None or not 0 < index - self.previous <= 16:
            # Reuse the demuxer on seeks, but preserve the original
            # decode-from-start path for early frames and non-seekable media.
            if index <= 12:
                self.reset()
            else:
                self.frames = None
                self.clear_rewind()
            if self.file is None:
                self.file = av.open(str(path))
                stream = self.file.streams.video[0]
                # Frame threading adds decode-ahead and memory per camera.
                # It pays off on HD logs with long prediction chains.
                if (
                    stream.cctx.width * stream.cctx.height >= 1_000_000
                    and stream.cctx.name
                    in {
                        "h264",
                        "mpeg4",
                    }
                ):
                    stream.cctx.thread_type = "FRAME"
                    stream.cctx.thread_count = 5
            else:
                stream = self.file.streams.video[0]
            if index > 12:
                self.file.seek(target, stream=stream, backward=True)
            self.frames = self.file.decode(stream)
        for item in self.frames:
            if item.pts == target:
                self.previous = index
                return item.to_image()
            if item.pts is None or item.pts > target:
                break
            if reverse and item.pts >= earliest:
                self.remember(item)
        return None


class Playback:
    """Keep one serialized decoder per live video, independently across cameras."""

    def __init__(self, capacity=6, *, rewind_bytes=0):
        if type(rewind_bytes) is not int or rewind_bytes < 0:
            raise ValueError("Expected non-negative rewind bytes per cursor")
        self.rewind_bytes = rewind_bytes
        if capacity < 1:
            raise ValueError("positive decoder capacity required")
        self.capacity = capacity
        self.lock = threading.Lock()
        self.cursors = OrderedDict()
        self.closed = False

    def close(self):
        with self.lock:
            self.closed = True
            for c in self.cursors.values():
                with c.lock:
                    c.reset()
            self.cursors.clear()

    def frame(self, episode, index, camera):
        if not 0 <= index < len(episode):
            raise IndexError(index)
        item = getattr(episode, "streams", {}).get(camera)
        if item is not None and item.video and item.lookup[index] >= 0:
            return self._video(item.video, int(item.lookup[index]))
        path = episode.cameras[camera]
        if not isinstance(path, Path) or path.is_dir():
            return episode.frame(index, camera)
        path = path.resolve()
        idx = index + episode.meta.get("offsets", {}).get(camera, 0)
        if idx < 0:
            raise IndexError(idx)
        return self._video(path, idx)

    def _video(self, path, idx):
        key = (path, file_stamp(path))
        try:
            with _INDEX_LOCKS[hash(path) % len(_INDEX_LOCKS)]:
                times = _presentation_times(*key)
        except av.error.FFmpegError:
            times = None
        if times is None or idx >= len(times):
            return video_frame(path, idx)
        with self.lock:
            if self.closed:
                raise RuntimeError("Playback closed")
            if key not in self.cursors and len(self.cursors) >= self.capacity:
                _, old = self.cursors.popitem(last=False)
                with old.lock:
                    old.reset()
            c = self.cursors.get(key)
            if c is None:
                c = self.cursors[key] = _Cursor(self.rewind_bytes)
            self.cursors.move_to_end(key)
            # Acquire before releasing the pool lock so eviction cannot orphan
            # an active decoder. No code holding a cursor takes the pool lock.
            c.lock.acquire()
        try:
            try:
                im = c.read(path, idx, times)
                if im is not None:
                    return im
            except av.error.FFmpegError:
                pass
            c.reset()
        finally:
            c.lock.release()
        return video_frame(path, idx)
