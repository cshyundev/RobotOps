"""Offline inference. Explicit download via CLI, immutable snapshots in cache keys."""

import fcntl
import gc
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image

from .arrays import finite, samples
from .frames import FrameStore
from .model_terms import terms
from .util import STATE, read, sha, write
from .weights import snapshot_digest

MODELS = {
    "depth": "depth-anything/Depth-Anything-V2-Small-hf",
    "embedding": "facebook/dinov2-base",
    "siglip": "google/siglip2-base-patch16-224",
}
CLASSIC = ("flow", "track", "segment")


def snapshot(task, revision=None, download=False):
    from .weights import inspect_snapshot

    path = resolve_snapshot(task, revision, download)
    inspect_snapshot(task, path)
    return path


def resolve_snapshot(task, revision=None, download=False):
    from huggingface_hub import snapshot_download

    if task not in MODELS:
        raise ValueError(f"Unknown model {task}")
    if revision is None:
        pin = STATE / "models" / f"{task}.json"
        if pin.exists():
            saved = read(pin)
            revision = saved.get("revision") if isinstance(saved, dict) else None
            if not isinstance(revision, str) or not re.fullmatch(
                "[0-9a-f]{40}", revision
            ):
                raise ValueError(f"Invalid revision for {task}")
    if revision is None:
        revision = TESTED[task]
    terms(STATE, MODELS[task], revision)
    path = Path(
        snapshot_download(
            MODELS[task],
            revision=revision,
            local_files_only=not download,
            allow_patterns=["*.json", "*.safetensors", "*.model", "*.txt"],
        )
    )
    if path.name != revision:
        raise ValueError("Downloaded snapshot differs from the requested revision")
    return path


def neural_runtime():
    import importlib.metadata as md

    try:
        return {p: md.version(p) for p in ("torch", "transformers", "Pillow")}
    except md.PackageNotFoundError as ex:
        raise RuntimeError("Missing model packages. Install the models extra.") from ex


def hardware():
    import shutil

    import psutil

    info = {
        "ram_available_gib": round(psutil.virtual_memory().available / 2**30, 2),
        "device": "cpu",
    }
    if shutil.which("nvidia-smi"):
        try:
            q = subprocess.run(
                [
                    "nvidia-smi",
                    "--query-gpu=name,memory.free,memory.total,utilization.gpu",
                    "--format=csv,noheader",
                ],
                text=True,
                capture_output=True,
                timeout=8,
                errors="replace",
            )
            if q.returncode:
                info["nvidia_error"] = (
                    q.stderr.strip()[:250] or f"nvidia-smi exited {q.returncode}"
                )
            else:
                info["nvidia"] = q.stdout.splitlines()
        except (OSError, subprocess.TimeoutExpired) as exc:
            info["nvidia_error"] = str(exc)
    info["torch_available"] = False
    try:
        import torch

        info["torch_available"] = True
        if torch.cuda.is_available():
            info["device"] = "cuda"
        elif getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
            info["device"] = "mps"
            memory = getattr(
                getattr(torch, "mps", None), "recommended_max_memory", None
            )
            if callable(memory):
                info["mps_recommended_gib"] = round(memory() / 2**30, 2)
    except (ImportError, OSError, RuntimeError, AttributeError) as exc:
        info["torch_error"] = str(exc)[:240]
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
    from .motion import generate

    if task in ("track", "flow") and len(ims) < 2:
        raise ValueError("At least two frames")
    return np.stack(list(generate(task, ims, box, foreground_disks)))


def _packed(images):
    if isinstance(images, FrameStore):
        for i in range(len(images)):
            yield images.rgb_bytes(i)
    else:
        for image in images:
            yield image.tobytes()


def _publish_cache(tmp, dest):
    # Only approved operator tasks set this budget. Charge new arrays, not hits.
    from . import progress

    task = progress.current.get()
    if task and task.action == "compute" and task.max_output_bytes is not None:
        size = tmp.stat().st_size
        if size > task.max_output_bytes:
            raise progress.OutputBudgetExceeded("New prediction cache exceeds budget")
        task.max_output_bytes -= size
    os.replace(tmp, dest)


def _stream_classical(dest, task, images, box, disks):
    w, h = images[0].size
    args = json.dumps([w, h, len(images), box, disks])
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as target:
            tmp = Path(target.name)
            with tempfile.TemporaryFile() as errors:
                with subprocess.Popen(
                    [sys.executable, "-m", "robotops.motion", task, args],
                    stdin=subprocess.PIPE,
                    stdout=target,
                    stderr=errors,
                ) as proc:
                    try:
                        with proc.stdin:
                            for data in _packed(images):
                                proc.stdin.write(data)
                    except BrokenPipeError:
                        pass
                    if proc.wait():
                        errors.seek(0)
                        reason = (
                            errors.read().decode(errors="replace").strip().splitlines()
                        )
                        raise RuntimeError(
                            f"{task}: "
                            + (
                                reason[-1]
                                if reason
                                else f"worker exited {proc.returncode}"
                            )
                        )
        data = np.load(tmp, mmap_mode="r", allow_pickle=False)
        if len(data) != len(images) - (task == "flow"):
            raise ValueError("Truncated worker output")
        _publish_cache(tmp, dest)
        write(
            dest.with_suffix(".json"),
            dict(
                key=dest.stem,
                shape=list(data.shape),
                dtype=data.dtype.str,
                sha256=sha(dest),
            ),
        )
        return np.load(dest, mmap_mode="r", allow_pickle=False)
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)


class Hub:
    def __init__(self, device="auto", cache=None):
        self.device = device
        self.cache = Path(cache or STATE / "inference")
        self.active = None
        self.model = None
        self.processor = None

    def unload(self):
        loaded = self.model is not None
        self.model = self.processor = self.active = None
        gc.collect()
        if loaded and self.device in ("mps", "cuda"):
            import torch

            getattr(torch, self.device).empty_cache()

    def _init(self, task, path, identity):
        from transformers import (
            AutoImageProcessor,
            AutoModel,
            AutoModelForDepthEstimation,
        )

        key = (task, path, identity)
        if self.active == key:
            return
        self.unload()
        if self.device == "auto":
            self.device = hardware()["device"]
        self.processor = AutoImageProcessor.from_pretrained(
            str(path), local_files_only=True, trust_remote_code=False, backend="pil"
        )
        cls = AutoModelForDepthEstimation if task == "depth" else AutoModel
        self.model = (
            cls.from_pretrained(
                str(path),
                local_files_only=True,
                trust_remote_code=False,
                use_safetensors=True,
            )
            .eval()
            .to(self.device)
        )
        self.active = key

    def run(
        self,
        task,
        images,
        batch=4,
        revision=None,
        box=None,
        foreground_disks=None,
        *,
        mmap_output=False,
        expected_model=None,
    ):
        if isinstance(images, FrameStore):
            ims = images
            sizes = images.sizes
        else:
            if not isinstance(images, (list, tuple)):
                images = [images]
            ims = [
                (im if isinstance(im, Image.Image) else Image.fromarray(im)).convert(
                    "RGB"
                )
                for im in images
            ]
            sizes = [im.size for im in ims]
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
                    x + w > width or y + h > height or (w, h) == (width, height)
                    for width, height in sizes
                )
            ):
                raise ValueError("Invalid segmentation box")
        validate_disks(foreground_disks, box, len(ims))
        if task == "segment" and len(set(sizes)) > 1:
            raise ValueError("Segmentation requires equal image sizes")
        if task in ("track", "flow") and (len(ims) < 2 or len(set(sizes)) != 1):
            raise ValueError("Tracking requires two or more equal-size images")
        path = snapshot(task, revision) if task in MODELS else None
        identity = snapshot_digest(path) if path else None
        if expected_model is not None and identity != expected_model:
            raise ValueError(
                f"Model files changed since planning: {task}. Check local files and retry."
            )
        if path and self.device == "auto":
            self.device = hardware()["device"]
        device = self.device if path else "cpu"
        rev = path.name if path else "opencv"
        import importlib.metadata as md

        runtime = neural_runtime() if path else None
        versions = (
            [runtime["torch"], runtime["transformers"]]
            if path
            else [md.version("opencv-python-headless")]
        )
        cache_version = 4 if task == "track" else 3
        h = hashlib.sha256(
            str((task, rev, box, device, versions, cache_version)).encode()
        )
        requested = min(batch, len(ims))
        batches = []
        if path:
            h.update(
                f"model={identity},batch={requested},pillow={runtime['Pillow']}".encode()
            )
        if foreground_disks:
            h.update(repr(foreground_disks).encode())
        for size, data in zip(sizes, _packed(ims), strict=True):
            h.update(str(size).encode())
            h.update(data)
        del data
        dest = self.cache / task / (h.hexdigest() + ".npy")
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.with_suffix(".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            existed = dest.exists()
            y = _read_cache(dest, batches if path else None, len(ims), requested)
            hit = y is not None
            if not hit:
                if not path:
                    y = _stream_classical(dest, task, ims, box, foreground_disks)
                else:
                    self._init(task, path, identity)
                    if snapshot_digest(path) != identity:
                        self.unload()
                        raise ValueError("Model files changed during loading")
                    import torch

                    def prepare(part):
                        with torch.inference_mode():
                            return self.processor(images=part, return_tensors="pt")[
                                "pixel_values"
                            ]

                    def infer(part, pending=None):
                        try:
                            with torch.inference_mode():
                                if pending is None and pool is not None:
                                    pending = pool.submit(prepare, part)
                                cpu = (
                                    pending.result()
                                    if pending is not None
                                    else prepare(part)
                                )
                                x = cpu.to(self.device)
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

                    # Only the CPU processor runs on a worker. One batch
                    # ahead, in order, with the same worker for split retries.
                    pool = None
                    starts = range(0, len(ims), batch)
                    if (
                        self.device in ("mps", "cuda")
                        and len(starts) > 1
                        and batch <= 8
                        and max(w * h for w, h in sizes) * batch * 4 <= 64 * 2**20
                    ):
                        values = []
                        with ThreadPoolExecutor(1) as pool:
                            part = ims[:batch]
                            pending = pool.submit(prepare, part)
                            for start in starts[1:]:
                                following = ims[start : start + batch]
                                future = pool.submit(prepare, following)
                                values.append(infer(part, pending))
                                part, pending = following, future
                            values.append(infer(part, pending))
                        y = np.concatenate(values)
                    else:
                        y = np.concatenate([infer(ims[i : i + batch]) for i in starts])
                    if snapshot_digest(path) != identity:
                        self.unload()
                        raise ValueError("Model files changed during inference")
                    _save_cache(dest, y, batches)
            elif path and snapshot_digest(path) != identity:
                raise ValueError("Model files changed during cache lookup")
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
                model_sha256=identity,
                runtime=runtime,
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
                foreground_pixels=[int(np.count_nonzero(x)) for x in samples(y)],
            )
        if isinstance(y, np.memmap) and not mmap_output:
            return np.array(y)
        return y


def _batch_digest(key, digest, batches):
    return hashlib.sha256(repr((key, digest, batches)).encode()).hexdigest()


def _read_cache(dest, batches=None, count=None, limit=None, *, expected_sha=None):
    # Entries from before the checksum manifest are recomputed once.
    if not dest.is_file():
        return None
    try:
        info = read(dest.with_suffix(".json"))
        if expected_sha is not None and expected_sha != info["sha256"]:
            return None
        if info["key"] != dest.stem or sha(dest) != info["sha256"]:
            return None
        data = np.load(
            dest, allow_pickle=False, mmap_mode="r" if batches is None else None
        )
        if not isinstance(data, np.ndarray) or data.dtype.kind not in "biuf":
            return None
        if list(data.shape) != info["shape"] or data.dtype.str != info["dtype"]:
            return None
        if not data.ndim or not data.size or not finite(data):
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
        _publish_cache(tmp, dest)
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


# Known working snapshots. Explicit job revisions always take precedence over
# the workspace selection, which never modifies Hugging Face's shared refs.
TESTED = {
    "depth": "5426e4f0f36572d16453bbda7a8389317b1bef99",
    "embedding": "f9e44c814b77203eaa57a6bdbbd535f21ede1415",
    "siglip": "75de2d55ec2d0b4efc50b3e9ad70dba96a7b2fa2",
}


def install(task, revision, *, offline=False, activate=False, reviewed_license=None):
    from .weights import inspect_snapshot

    if task not in MODELS or not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError("Choose a supported model and a full pinned revision")
    if reviewed_license is not None:
        terms(STATE, MODELS[task], revision, reviewed=reviewed_license)
    path = snapshot(task, revision, not offline)
    if activate:
        if path.name != revision:
            raise ValueError("Downloaded snapshot differs from the requested revision")
        inspect_snapshot(task, path, hash_weights=True)
        write(STATE / "models" / f"{task}.json", dict(revision=revision))
    return path


def inventory():
    from .planning import missing_model_packages
    from .weights import inspect_snapshot

    models = []
    for task, repo in MODELS.items():
        row = dict(
            task=task,
            repo=repo,
            tested=TESTED[task],
            tested_terms=terms(STATE, repo, TESTED[task]),
        )
        try:
            path = snapshot(task)
            info = inspect_snapshot(task, path)
            row.update(
                path=str(path),
                revision=path.name,
                terms=terms(STATE, repo, path.name),
                bytes=sum(w["bytes"] for w in info["weights"]),
            )
        except (OSError, ValueError, KeyError, TypeError) as exc:
            row["error"] = str(exc)[:350]
        models.append(row)
    return dict(models=models, missing=missing_model_packages())
