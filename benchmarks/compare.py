"""Run from the checkout under test with a Python environment shared by all builds."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from time import perf_counter_ns

import httpx
import numpy as np

EGO = "ego-add_remove_lid-2048"
MOBILE = "mobile-0"
G1 = "g1-0"
CUP = "cup-252"
CORE = [EGO, MOBILE, G1, CUP]
EXTRAS = ["dex-44", "aloha-ziploc_slide-5", "bench-filing_nail_tips"]
results = {"ms": {}, "sha256": {}, "bytes": {}}


def timed(label, fn, *args, **kw):
    start = perf_counter_ns()
    value = fn(*args, **kw)
    elapsed = (perf_counter_ns() - start) / 1e6
    if label:
        results["ms"].setdefault(label, []).append(elapsed)
    return value


def verify(label, value):
    digest = hashlib.sha256(value).hexdigest()
    assert results["sha256"].setdefault(label, digest) == digest, label


@contextmanager
def server():
    proc = subprocess.Popen(
        [
            sys.executable,
            "-u",
            "-c",
            "from robotops.viewer import serve; serve(port=0, launch=False)",
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        base = proc.stdout.readline().strip()
        assert base.startswith("http://127.0.0.1:")
        yield base
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def jumps(n, count=24):
    return (
        np.random.default_rng(87)
        .choice(np.arange(64, n), count, replace=False)
        .tolist()
    )


def http():
    with (
        server() as base,
        httpx.Client(base_url=base, trust_env=False, timeout=90) as client,
    ):

        def fetch(route, key, phase):
            name = key + "/" + route
            response = timed(name + "/" + phase, client.get, route, params={"id": key})
            obj = response.raise_for_status().json()
            verify(
                name,
                json.dumps(
                    obj, sort_keys=True, ensure_ascii=False, allow_nan=False
                ).encode(),
            )
            results["bytes"][name] = len(response.content)
            return obj

        for key in CORE + EXTRAS:
            obj = fetch("episode", key, "first")
            if key in CORE:
                for _ in range(6):
                    fetch("episode", key, "repeat")
            if obj["robot"]:
                fetch("mesh", key, "first")
                for _ in range(4):
                    fetch("mesh", key, "repeat")
            n = len(obj["t"])
            for cam in obj["cameras"]:
                # One stream for timings. Additional cameras are equality checks.
                label = key + "/" + cam
                measured = key in CORE and cam == obj["cameras"][0]
                seq = list(range(48)) if measured else [0, 1, 2]
                for phase, rows in (
                    ("next", seq),
                    ("cached", seq),
                    ("seek", jumps(n, 24 if measured else 5)),
                ):
                    for j, i in enumerate(rows):
                        metric = (
                            label + "/" + phase
                            if measured and (phase == "seek" or j >= 8)
                            else None
                        )
                        r = timed(
                            metric,
                            client.get,
                            "frame",
                            params={
                                "id": key,
                                "cam": cam,
                                "i": i,
                                "rev": obj["revision"],
                            },
                        )
                        assert (
                            r.raise_for_status().headers["content-type"] == "image/jpeg"
                        )
                        verify(label + "/" + str(i), r.content)
            print("http", key, flush=True)
        # Change episodes between requests to evict the response, keeping
        # the two input snapshots and parsed URDF geometry warm.
        for _ in range(6):
            for key in [CUP, G1]:
                fetch("episode", key, "rebuild")
                fetch("mesh", key, "rebuild")


WATCH = """async rows=>{
 const el=document.getElementById('photos'), times=[];
 for (const k of rows) {
   await new Promise((ok,fail)=>{
     const obs=new MutationObserver(()=>{
       if(el.dataset.frame!==String(k))return;
       times.push(performance.now()-t);
       obs.disconnect(); clearTimeout(timeout);
       if(photos.some(p=>p.frame!==k||!p.im.naturalWidth))fail(Error('bad frame'));
       else ok();
     });
     const timeout=setTimeout(()=>{obs.disconnect();fail(Error('timeout '+k))},10000);
     obs.observe(el,{attributes:true,attributeFilter:['data-frame']});
     const t=performance.now(); setFrame(k);
   })
 }
 return times
}"""


def browser():
    from playwright.sync_api import sync_playwright

    with server() as base, sync_playwright() as pw:
        chrome = pw.chromium.launch(args=["--enable-unsafe-swiftshader"])
        results["chromium"] = chrome.version
        page = chrome.new_page(viewport={"width": 1440, "height": 990})
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.goto(base + "#" + EGO + "?frame=1&cam=ego")
        for key in [EGO, MOBILE]:
            if key == MOBILE:
                page.evaluate("id=>choose(id,1)", key)
            page.wait_for_selector('#photos[data-frame="1"]')
            n, streams = page.evaluate("[n,photos.length]")
            assert streams == (4 if key == MOBILE else 1)
            seq = list(range(2, 50))
            for phase, rows in (("next", seq), ("cached", seq), ("seek", jumps(n))):
                times = page.evaluate(WATCH, rows)
                results["ms"][key + "/browser/" + phase] = times[
                    0 if phase == "seek" else 8 :
                ]
            assert page.evaluate(
                "gl.getContext().getError()===0 && photos.some(p=>!p.canvas.hidden)"
            )
            print("browser", key, flush=True)
        chrome.close()
        assert not errors, errors


def inference(folder):
    import torch

    from robotops.data import catalog, load
    from robotops.frames import FrameStore
    from robotops.hub import Hub
    from robotops.inputs import capture

    assert torch.backends.mps.is_available()
    e = load(catalog()[EGO])
    indices = list(range(16))
    hub = Hub("mps", folder / "models")
    with FrameStore(folder) as images:
        images.read(e, indices, "ego")
        assert images.spilled
        for _ in range(5):
            data, _ = timed(
                "spilled/capture", capture, e, "ego", indices, images=images
            )
            verify("inputs", json.dumps(data, sort_keys=True).encode())
        for model in ("embedding", "siglip", "depth"):
            for rep in range(4):
                # Separate result caches. Keep the model loaded after warmup.
                hub.cache = folder / str(rep)
                key = model + "/miss" if rep else None
                out = timed(key, hub.run, model, images, batch=4)
                assert not hub.last["cache_hit"] and hub.last["batch_sizes"] == [4] * 4
                verify(model + "/key", hub.last["digest"].encode())
                verify(model + "/output", out.tobytes())
                cached = timed(
                    model + "/hit" if rep else None, hub.run, model, images, batch=4
                )
                assert hub.last["cache_hit"]
                np.testing.assert_array_equal(out, cached)
            print("inference", model, flush=True)
        hub.unload()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument(
        "--suite", choices=["http", "browser", "inference", "all"], default="all"
    )
    parser.add_argument("--native", action="store_true", help="Require Rust encoder")
    args = parser.parse_args()
    sys.path.insert(0, str(Path.cwd()))
    with tempfile.TemporaryDirectory(dir=args.out.parent) as temp:
        folder = Path(temp).resolve()
        os.environ.update(
            ROBOTOPS_HOME=str(folder / "state"),
            ROBOTOPS_REPORTS=str(folder / "reports"),
            PYTHONPATH=str(Path.cwd()),
            HF_HUB_OFFLINE="1",
        )
        from robotops import viewer

        assert Path(viewer.__file__).resolve().parent.parent == Path.cwd()
        native = getattr(getattr(viewer, "wire", None), "numeric", None)
        assert bool(native) == args.native
        results["native"] = bool(native)
        results["commit"] = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True
        ).strip()
        for suite, fn in [
            ("http", http),
            ("browser", browser),
            ("inference", lambda: inference(folder)),
        ]:
            if args.suite in ("all", suite):
                fn()
                args.out.write_text(
                    json.dumps(results, ensure_ascii=False, indent=2) + "\n"
                )


if __name__ == "__main__":
    main()
