"""Run in each checkout with PYTHONPATH=. and identical read-only recordings."""

import argparse
import hashlib
import json
import random
import resource
import time
from pathlib import Path

import av

from robotops import load
from robotops.playback import Playback
from robotops.util import sha


def decode(path):
    before = sha(path)
    digest = hashlib.sha256()
    count = 0
    with av.open(str(path)) as src:
        stream = src.streams.video[0]
        for frame in src.decode(stream):
            digest.update(
                f"{frame.pts}/{frame.time_base}/{frame.width}/{frame.height}:".encode()
            )
            digest.update(frame.to_image().tobytes())
            count += 1
        codec = stream.cctx.name
    if not count or sha(path) != before:
        raise ValueError("Empty or changing video")
    return dict(source=before, frames=count, codec=codec, rgb_pts=digest.hexdigest())


def measure(ep, cam, indices, verify):
    player = Playback(rewind_bytes=64 << 20)
    times = []
    digest = hashlib.sha256()
    try:
        player.frame(ep, 0, cam)
        for i in indices:
            start = time.perf_counter_ns()
            im = player.frame(ep, i, cam)
            times.append(round((time.perf_counter_ns() - start) / 1e6, 4))
            if verify:
                digest.update(im.tobytes())
    finally:
        player.close()
    return {"sha256": digest.hexdigest()} if verify else {"ms": times}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("episodes", nargs="+")
    args = parser.parse_args()
    rows = {}
    for name in args.episodes:
        ep = load(name)
        n = min(len(ep) - 1, 120)
        for cam, path in ep.cameras.items():
            if not isinstance(path, Path) or not path.is_file():
                continue
            row = rows[name + "/" + cam] = {}
            if args.verify:
                row["decode"] = decode(path)
            for mode, indices in [
                ("play", range(1, n + 1)),
                ("seek", random.Random(42).sample(range(len(ep)), min(24, n))),
                ("reverse", range(n, 0, -1)),
            ]:
                row[mode] = measure(ep, cam, indices, args.verify)
    if not rows:
        raise ValueError("Choose an episode with video files")
    print(
        json.dumps(
            dict(
                av=av.__version__,
                rows=rows,
                maxrss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            )
        )
    )


if __name__ == "__main__":
    main()
