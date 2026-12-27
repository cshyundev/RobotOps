"""Measure the viewer server's sampled RSS separately from latency runs."""

import concurrent.futures
import hashlib
import json
import os
import sys
import tempfile
import threading
from pathlib import Path

import httpx
import psutil
from compare import MOBILE, jumps, server


def measure(base):
    proc = next(
        p
        for p in psutil.Process().children()
        if "from robotops.viewer import serve" in " ".join(p.cmdline())
    )

    def rss():
        return proc.memory_info().rss / 2**20

    samples = []
    stop = threading.Event()

    def monitor():
        while not stop.wait(0.01):
            samples.append(rss())

    def frame(cam):
        return (
            client.get(
                "frame", params=dict(id=MOBILE, cam=cam, i=i, rev=ep["revision"])
            )
            .raise_for_status()
            .content
        )

    digest = hashlib.sha256()
    with httpx.Client(base_url=base, trust_env=False, timeout=30) as client:
        ep = client.get("episode", params={"id": MOBILE}).raise_for_status().json()
        assert len(ep["cameras"]) == 4
        before = rss()
        watcher = threading.Thread(target=monitor)
        watcher.start()
        try:
            with concurrent.futures.ThreadPoolExecutor(4) as pool:
                for i in [*range(24), *jumps(len(ep["t"]), 12)]:
                    for jpeg in pool.map(frame, ep["cameras"]):
                        digest.update(jpeg)
        finally:
            stop.set()
            watcher.join()
    return dict(
        before=before,
        peak=max(samples),
        after=rss(),
        samples=len(samples),
        sha256=digest.hexdigest(),
    )


if __name__ == "__main__":
    out = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(dir=out.parent) as folder:
        os.environ.update(
            ROBOTOPS_HOME=folder, PYTHONPATH=str(Path.cwd()), HF_HUB_OFFLINE="1"
        )
        with server() as base:
            result = measure(base)
        out.write_text(json.dumps(result, indent=2))
        print(result)
