"""Read-only except for ephemeral state directory writability test."""

import platform
import shutil
import sys
import tempfile
from collections import Counter
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from .cli_help import release
from .data import BENCH, W, catalog
from .hub import MODELS, resolve_snapshot
from .util import STATE
from .weights import inspect_snapshot


def doctor(gpu=False, weights=None):
    result = {
        "robotops": release(),
        "python": sys.version.split()[0],
        "system": platform.system(),
        "state": str(STATE),
        "workspace": str(W),
        "bench": str(BENCH),
        "issues": [],
    }
    try:
        STATE.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=STATE):
            pass
        result["free_gib"] = round(shutil.disk_usage(STATE).free / 2**30, 2)
    except OSError as ex:
        result["issues"].append(str(ex))
    result["packages"] = {}
    for pkg in [
        "av",
        "numpy",
        "pyarrow",
        "h5py",
        "zarr",
        "torch",
        "transformers",
        "mcp",
        "robot-release",
    ]:
        try:
            result["packages"][pkg] = version(pkg)
        except PackageNotFoundError:
            result["packages"][pkg] = None
    result["lineage_local_source"] = (
        Path.home() / "workspace/robot-release/src/robot_release/lineage.py"
    ).is_file()
    detail = []
    try:
        c = catalog(diagnostics=detail)
        result.update(
            episodes=len(c),
            families=dict(Counter(x.family for x in c.values())),
            sources=detail,
        )
        result["issues"].extend(
            f"{r['name']}: {r.get('error') or r.get('missing')}"
            for r in detail
            if r["status"] != "ok"
            and not (
                r["status"] == "partial" and "declared" in r and not r.get("error")
            )
        )
        if not c:
            result["issues"].append(
                "No episodes. Add a data path with robotctl add NAME PATH."
            )
    except Exception as ex:
        result["issues"].append("Catalog: " + str(ex))
    result["models"] = {}
    requested = set() if weights is None else set(weights or MODELS)
    for k in MODELS:
        present = False
        try:
            p = resolve_snapshot(k)
            present = all(
                (p / name).is_file()
                for name in ("config.json", "preprocessor_config.json")
            ) and any(f.is_file() for f in p.glob("*.safetensors"))
            result["models"][k] = inspect_snapshot(k, p, hash_weights=k in requested)
        except (ImportError, OSError, ValueError) as ex:
            reason = str(ex)[:240]
            result["models"][k] = {
                "files_present": present,
                "valid": False,
                "reason": reason,
            }
            if k in requested:
                result["issues"].append(f"{k}: {reason}")
    if gpu:
        from .hub import hardware

        result["hardware"] = hardware()
    result["ok"] = not result["issues"]
    return result
