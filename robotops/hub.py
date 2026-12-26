"""Offline inference. Explicit download via CLI, immutable snapshots in cache keys."""

import fcntl
import gc
import hashlib
import os
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

from .util import STATE, read, sha, write

MODELS = {
    "depth": "depth-anything/Depth-Anything-V2-Small-hf",
    "embedding": "facebook/dinov2-base",
    "siglip": "google/siglip2-base-patch16-224",
}
CLASSIC = ("flow", "track", "segment")


def snapshot(task, revision=None, download=False):
    from huggingface_hub import snapshot_download

    return Path(
        snapshot_download(
            MODELS[task],
            revision=revision,
            local_files_only=not download,
            allow_patterns=["*.json", "*.safetensors", "*.model", "*.txt"],
        )
    )


def hardware():
    import shutil
    import subprocess

    import psutil

    info = {
        "ram_available_gib": round(psutil.virtual_memory().available / 2**30, 2),
        "device": "cpu",
    }
    if shutil.which("nvidia-smi"):
        q = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.free,memory.total,utilization.gpu",
                "--format=csv,noheader",
            ],
            text=True,
            capture_output=True,
            timeout=8,
        )
        info["nvidia"] = q.stdout.splitlines()
    try:
        import torch

        if torch.cuda.is_available():
            info["device"] = "cuda"
        elif torch.backends.mps.is_available():
            info["device"] = "mps"
            info["mps_recommended_gib"] = round(
                torch.mps.recommended_max_memory() / 2**30, 2
            )
    except ImportError:
        pass
    return info


def classical(task, ims, box=None):
    import cv2 as cv

    cv.setNumThreads(1)
    rgb = [np.asarray(im) for im in ims]
    gray = [cv.cvtColor(x, cv.COLOR_RGB2GRAY) for x in rgb]
    if task == "segment":
        if not box:
            raise ValueError("Provide box x,y,w,h")
        out = []
        for img in rgb:
            mask = np.zeros(img.shape[:2], np.uint8)
            cv.grabCut(img, mask, tuple(box), None, None, 4, cv.GC_INIT_WITH_RECT)
            out.append(np.isin(mask, [1, 3]))
        return np.array(out)
    if len(ims) < 2:
        raise ValueError("At least two frames")
    if task == "flow":
        return np.array(
            [
                cv.calcOpticalFlowFarneback(a, b, None, 0.5, 3, 15, 3, 5, 1.2, 0)
                for a, b in zip(gray, gray[1:])
            ]
        )
    if task != "track":
        raise ValueError(task)
    pts = cv.goodFeaturesToTrack(gray[0], 128, 0.01, 8)
    if pts is None:
        raise ValueError("No corners")
    ok = np.ones(len(pts), bool)
    out = [np.c_[pts[:, 0], ok]]
    for a, b in zip(gray, gray[1:]):
        pts, status, _ = cv.calcOpticalFlowPyrLK(a, b, pts, None)
        ok &= status.ravel() > 0
        out.append(np.c_[pts[:, 0], ok])
    return np.array(out)


class Hub:
    def __init__(self, device="auto", cache=None):
        self.device = device
        self.cache = Path(cache or STATE / "inference")
        self.active = None
        self.model = None
        self.processor = None

    def unload(self):
        self.model = self.processor = self.active = None
        gc.collect()
        if self.device in ("mps", "cuda"):
            import torch

            getattr(torch, self.device).empty_cache()

    def _init(self, task, path):
        from transformers import (
            AutoImageProcessor,
            AutoModel,
            AutoModelForDepthEstimation,
        )

        key = (task, path)
        if self.active == key:
            return
        self.unload()
        if self.device == "auto":
            self.device = hardware()["device"]
        self.processor = AutoImageProcessor.from_pretrained(
            str(path), local_files_only=True, use_fast=False
        )
        cls = AutoModelForDepthEstimation if task == "depth" else AutoModel
        self.model = (
            cls.from_pretrained(str(path), local_files_only=True, use_safetensors=True)
            .eval()
            .to(self.device)
        )
        self.active = key

    def run(self, task, images, batch=4, revision=None, box=None):
        if not isinstance(images, (list, tuple)):
            images = [images]
        ims = [
            (im if isinstance(im, Image.Image) else Image.fromarray(im)).convert("RGB")
            for im in images
        ]
        if batch < 1 or not ims:
            raise ValueError("empty batch")
        if task not in MODELS and task not in CLASSIC:
            raise ValueError(task)
        if task != "segment":
            box = None
        elif box is None or len(box) != 4 or any(type(i) is not int for i in box):
            raise ValueError("segment requires integer box [x, y, width, height]")
        else:
            box = list(box)
            x, y, w, h = box
            if (
                min(x, y) < 0
                or min(w, h) < 1
                or any(
                    x + w > im.width or y + h > im.height or (w, h) == im.size
                    for im in ims
                )
            ):
                raise ValueError("Invalid segmentation box")
        if task in ("track", "flow") and (
            len(ims) < 2 or len({im.size for im in ims}) != 1
        ):
            raise ValueError("Tracking requires two or more equal-size images")
        path = snapshot(task, revision) if task in MODELS else None
        if path and self.device == "auto":
            self.device = hardware()["device"]
        device = self.device if path else "cpu"
        rev = path.name if path else "opencv"
        import importlib.metadata as md

        versions = [
            md.version(p)
            for p in (["torch", "transformers"] if path else ["opencv-python-headless"])
        ]
        h = hashlib.sha256(str((task, rev, box, device, versions, 3)).encode())
        for im in ims:
            h.update(str(im.size).encode())
            h.update(im.tobytes())
        dest = self.cache / task / (h.hexdigest() + ".npy")
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.with_suffix(".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            existed = dest.exists()
            y = _read_cache(dest)
            hit = y is not None
            if not hit:
                if not path:
                    # AVFoundation symbols in macOS FFmpeg wheels can collide. Isolate OpenCV.
                    import subprocess
                    import sys

                    with tempfile.TemporaryDirectory() as tmp:
                        f = Path(tmp) / "data.npz"
                        target = Path(tmp) / "result.npy"
                        np.savez(
                            f,
                            frames=np.stack([np.asarray(x) for x in ims]),
                            box=box or [],
                        )
                        script = "from robotops.hub import classical;import sys,numpy as np;d=np.load(sys.argv[1]);np.save(sys.argv[2],classical(sys.argv[3],d['frames'],d['box'].tolist()))"
                        subprocess.run(
                            [sys.executable, "-c", script, str(f), str(target), task],
                            check=True,
                        )
                        y = np.load(target)
                else:
                    self._init(task, path)
                    import torch

                    def infer(part):
                        try:
                            with torch.inference_mode():
                                x = self.processor(images=part, return_tensors="pt")[
                                    "pixel_values"
                                ].to(self.device)
                                if task == "depth":
                                    z = self.model(pixel_values=x).predicted_depth
                                elif task == "siglip":
                                    z = self.model.vision_model(
                                        pixel_values=x
                                    ).pooler_output
                                else:
                                    z = self.model(pixel_values=x).last_hidden_state[
                                        :, 0
                                    ]
                                return z.float().cpu().numpy()
                        except RuntimeError as ex:
                            if "out of memory" not in str(ex).lower() or len(part) < 2:
                                raise
                        gc.collect()
                        if self.device in ("cuda", "mps"):
                            getattr(torch, self.device).empty_cache()
                        k = len(part) // 2
                        return np.concatenate([infer(part[:k]), infer(part[k:])])

                    y = np.concatenate(
                        [infer(ims[i : i + batch]) for i in range(0, len(ims), batch)]
                    )
                _save_cache(dest, y)
        self.last = dict(
            task=task,
            device=device,
            revision=rev,
            versions=versions,
            cache_hit=hit,
            cache_recovered=existed and not hit,
            file=str(dest),
            shape=list(y.shape),
            digest=h.hexdigest(),
        )
        return y


def _read_cache(dest):
    # Entries from before the checksum manifest are recomputed once.
    if not dest.is_file():
        return None
    try:
        info = read(dest.with_suffix(".json"))
        if info["key"] != dest.stem or sha(dest) != info["sha256"]:
            return None
        data = np.load(dest, allow_pickle=False)
        if not isinstance(data, np.ndarray) or data.dtype.kind not in "biuf":
            return None
        if list(data.shape) != info["shape"] or data.dtype.str != info["dtype"]:
            return None
        return data if np.isfinite(data).all() else None
    except (OSError, KeyError, ValueError, TypeError, EOFError):
        return None


def _save_cache(dest, y):
    if not np.isfinite(y).all():
        raise ValueError("Non-finite inference")
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as f:
            tmp = Path(f.name)
            np.save(f, y, allow_pickle=False)
        os.replace(tmp, dest)
        write(
            dest.with_suffix(".json"),
            dict(
                key=dest.stem, shape=list(y.shape), dtype=y.dtype.str, sha256=sha(dest)
            ),
        )
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)
