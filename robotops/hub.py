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


def validate_disks(disks, box, count):
    if disks is None:
        return
    if not isinstance(disks, list) or len(disks) != count or not box:
        raise ValueError("Provide one foreground disk per frame and a segmentation box")
    x, y, w, h = box
    for d in disks:
        if not isinstance(d, list) or len(d) != 3 or any(type(v) is not int for v in d):
            raise ValueError("Each foreground disk must be [x,y,radius] in pixels")
        cx, cy, r = d
        if r < 1 or cx - r < x or cy - r < y or cx + r >= x + w or cy + r >= y + h:
            raise ValueError("Foreground disks must be inside the segmentation box")


def classical(task, ims, box=None, foreground_disks=None):
    import cv2 as cv

    cv.setNumThreads(1)
    rgb = [np.asarray(im) for im in ims]
    gray = [cv.cvtColor(x, cv.COLOR_RGB2GRAY) for x in rgb]
    if task == "segment":
        if not box:
            raise ValueError("Provide box x,y,w,h")
        out = []
        for j, img in enumerate(rgb):
            mask = np.zeros(img.shape[:2], np.uint8)
            if foreground_disks:
                x, y, w, h = box
                roi = mask[y : y + h, x : x + w]
                roi[:] = cv.GC_PR_BGD
                cx, cy, r = foreground_disks[j]
                cv.circle(roi, (cx - x, cy - y), 2 * r, cv.GC_PR_FGD, -1)
                cv.circle(roi, (cx - x, cy - y), r, cv.GC_FGD, -1)
                cv.grabCut(img, mask, None, None, None, 4, cv.GC_INIT_WITH_MASK)
            else:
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
        # LK can report a successful fit when the patch still overlaps an
        # edge but its center has left the image. Never revive a lost point.
        x, y = pts[:, 0].T
        ok &= (
            (status.ravel() > 0)
            & (x >= 0)
            & (y >= 0)
            & (x < b.shape[1])
            & (y < b.shape[0])
        )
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

    def run(
        self, task, images, batch=4, revision=None, box=None, foreground_disks=None
    ):
        if not isinstance(images, (list, tuple)):
            images = [images]
        ims = [
            (im if isinstance(im, Image.Image) else Image.fromarray(im)).convert("RGB")
            for im in images
        ]
        if type(batch) is not int or batch < 1 or not ims:
            raise ValueError("empty batch")
        if task not in MODELS and task not in CLASSIC:
            raise ValueError(task)
        if task != "segment":
            box = foreground_disks = None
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
        validate_disks(foreground_disks, box, len(ims))
        if task == "segment" and len({im.size for im in ims}) > 1:
            raise ValueError("Segmentation requires equal image sizes")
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
        cache_version = 4 if task == "track" else 3
        h = hashlib.sha256(
            str((task, rev, box, device, versions, cache_version)).encode()
        )
        requested = min(batch, len(ims))
        batches = []
        if path:
            h.update(f"batch={requested}".encode())
        if foreground_disks:
            h.update(repr(foreground_disks).encode())
        for im in ims:
            h.update(str(im.size).encode())
            h.update(im.tobytes())
        dest = self.cache / task / (h.hexdigest() + ".npy")
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.with_suffix(".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            existed = dest.exists()
            y = _read_cache(dest, batches if path else None, len(ims), requested)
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
                            disks=foreground_disks or [],
                        )
                        script = "from robotops.hub import classical;import sys,numpy as np;d=np.load(sys.argv[1]);np.save(sys.argv[2],classical(sys.argv[3],d['frames'],d['box'].tolist(),d['disks'].tolist()))"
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
                                values = z.float().cpu().numpy()
                                batches.append(len(part))
                                return values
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
                _save_cache(dest, y, batches if path else None)
        self.last = dict(
            task=task,
            provider=MODELS.get(task),
            device=device,
            revision=rev,
            versions=versions,
            cache_hit=hit,
            cache_recovered=existed and not hit,
            file=str(dest),
            shape=list(y.shape),
            digest=h.hexdigest(),
        )
        if path:
            self.last.update(
                batch_requested=batch,
                batch_sizes=batches,
                batch_split=len(batches) > (len(ims) + requested - 1) // requested,
            )
        if task == "track":
            self.last.update(valid_points=y[:, :, 2].astype(bool).sum(axis=1).tolist())
        if task == "segment":
            self.last.update(
                box=box,
                foreground_disks=foreground_disks,
                foreground_pixels=y.sum(axis=(1, 2)).tolist(),
            )
        return y


def _batch_digest(key, digest, batches):
    return hashlib.sha256(repr((key, digest, batches)).encode()).hexdigest()


def _read_cache(dest, batches=None, count=None, limit=None):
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
        if not np.isfinite(data).all():
            return None
        if batches is not None:
            saved = info.get("batch_sizes")
            if (
                not isinstance(saved, list)
                or not saved
                or any(type(n) is not int or not 0 < n <= limit for n in saved)
                or sum(saved) != count
                or not data.ndim
                or len(data) != count
                or info.get("batch_digest")
                != _batch_digest(dest.stem, info["sha256"], saved)
            ):
                return None
            batches.extend(saved)
        return data
    except (OSError, KeyError, ValueError, TypeError, EOFError):
        return None


def _save_cache(dest, y, batches=None):
    if not np.isfinite(y).all():
        raise ValueError("Non-finite inference")
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as f:
            tmp = Path(f.name)
            np.save(f, y, allow_pickle=False)
        os.replace(tmp, dest)
        info = dict(
            key=dest.stem, shape=list(y.shape), dtype=y.dtype.str, sha256=sha(dest)
        )
        if batches is not None:
            info.update(
                batch_sizes=batches,
                batch_digest=_batch_digest(dest.stem, info["sha256"], batches),
            )
        write(dest.with_suffix(".json"), info)
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)
