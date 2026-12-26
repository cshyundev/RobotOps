"""Bounded, presentation-time checked video cursors for the live viewer."""

import threading
from collections import OrderedDict
from pathlib import Path

import av

from .data import _INDEX_LOCKS, _presentation_times, video_frame


class _Cursor:
    def __init__(self):
        self.lock = threading.Lock()
        self.file = self.frames = None
        self.previous = -1

    def reset(self):
        self.frames = None
        self.previous = -1
        if self.file is not None:
            self.file.close()
            self.file = None

    def read(self, path, index, times):
        target = int(times[index])
        if self.frames is None or not 0 < index - self.previous <= 16:
            self.reset()
            self.file = av.open(str(path))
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
        return None


class Playback:
    """Keep one serialized decoder per live video, independently across cameras."""

    def __init__(self, capacity=6):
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
        path = episode.cameras[camera]
        if not isinstance(path, Path) or path.is_dir():
            return episode.frame(index, camera)
        path = path.resolve()
        idx = index + episode.meta.get("offsets", {}).get(camera, 0)
        if idx < 0:
            raise IndexError(idx)
        st = path.stat()
        key = (path, st.st_mtime_ns, st.st_size)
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
            c = self.cursors.setdefault(key, _Cursor())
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
