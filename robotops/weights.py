"""Inspect a local model snapshot without loading a model or allocating tensors."""

import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path

from .util import file_stamp, read, sha

_TYPES = {"depth": "depth_anything", "embedding": "dinov2", "siglip": "siglip"}


def _config(path):
    try:
        obj = read(path)
    except (ValueError, OSError) as ex:
        raise ValueError(f"Missing or invalid model file: {path.name}") from ex
    if not isinstance(obj, dict) or not obj:
        raise ValueError(f"Expected JSON object in {path.name}")
    return obj


def _shards(folder):
    single = folder / "model.safetensors"
    if single.is_file():
        return {single: None}
    manifest = folder / "model.safetensors.index.json"
    if not manifest.is_file():
        raise ValueError("Missing model.safetensors or its shard index")
    index = _config(manifest).get("weight_map")
    if not isinstance(index, dict) or not index:
        raise ValueError("Missing model shard weight_map")
    result = {}
    for key, name in index.items():
        if (
            not key
            or not isinstance(name, str)
            or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._-]*\.safetensors", name)
        ):
            raise ValueError("Invalid model shard filename or tensor key")
        result.setdefault(folder / name, set()).add(key)
    return result


def inspect_snapshot(task, folder, *, hash_weights=False):
    from safetensors import SafetensorError, safe_open

    folder = Path(folder)
    config = _config(folder / "config.json")
    if config.get("model_type") != _TYPES[task]:
        raise ValueError(f"Unexpected model_type for {task} in config.json")
    processor = _config(folder / "preprocessor_config.json")
    if not any(
        isinstance(processor.get(k), str) and processor[k].strip()
        for k in ("image_processor_type", "feature_extractor_type")
    ):
        raise ValueError("Missing image processor in preprocessor_config.json")
    weights = []
    for path, expected_keys in sorted(_shards(folder).items()):
        if not path.is_file():
            raise ValueError(f"Missing model shard: {path.name}")
        stamp = file_stamp(path)
        try:
            with safe_open(path, framework="np") as handle:
                keys = set(handle.keys())
        except (SafetensorError, OSError, ValueError, OverflowError) as exc:
            raise ValueError(f"Invalid {path.name}: {exc}") from exc
        if not keys or (expected_keys is not None and keys != expected_keys):
            raise ValueError(f"Missing or unexpected tensor keys in {path.name}")
        info = dict(name=path.name, bytes=path.stat().st_size, tensors=len(keys))
        if hash_weights:
            resolved = path.resolve()
            # Local cache blobs are often named by their SHA-256. A plain copy
            # has no reference value, so report its digest without claiming a match.
            digest_name = resolved.parent.name == "blobs" and re.fullmatch(
                "[0-9a-f]{64}", resolved.name
            )
            actual = sha(path)
            if digest_name and actual != resolved.name:
                raise ValueError(f"SHA-256 mismatch for {path.name}")
            info.update(sha256=actual, cache_name_matched=True if digest_name else None)
        if file_stamp(path) != stamp:
            raise ValueError(f"Model file changed during verification: {path.name}")
        weights.append(info)
    return dict(
        snapshot=folder.name,
        model_type=config["model_type"],
        weights=weights,
        valid=True,
        files_present=True,
    )


def _asset_files(folder):
    files = [folder / "config.json", folder / "preprocessor_config.json"]
    if not (folder / "model.safetensors").is_file():
        files.append(folder / "model.safetensors.index.json")
    files.extend(sorted(_shards(folder)))
    return tuple((p.name, p.resolve(strict=True), file_stamp(p)) for p in files)


@lru_cache(maxsize=64)
def _asset_hash(path, stamp):
    # A local file replacement or in-place edit changes the cache key.
    digest = sha(path)
    if (
        path.parent.name == "blobs"
        and re.fullmatch("[0-9a-f]{64}", path.name)
        and digest != path.name
    ):
        raise ValueError(f"SHA-256 mismatch for model asset {path.name}")
    return digest


def snapshot_digest(folder):
    """Bind a cache entry to the actual local weights and image preprocessing."""
    before = _asset_files(folder)
    parts = [(name, _asset_hash(resolved, stamp)) for name, resolved, stamp in before]
    if _asset_files(folder) != before:
        raise ValueError("Model files changed while computing their digest")
    return hashlib.sha256(json.dumps(parts, separators=(",", ":")).encode()).hexdigest()
