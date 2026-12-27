"""Read-only inventory. No worktree refresh, writes, imports or follows of links."""

import os
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

OUTPUTS = set(
    "outputs output results runs reports checkpoints logs artifacts predictions reconstructions evaluation evals exports derived encoded insv_out output_mcap calibrations wandb tensorboard".split()
)
SKIP = set(
    "node_modules vendor third_party upstream build dist target __pycache__ env venv raw datasets weights cache caches data site-packages".split()
)
TYPES = {
    "model": "ckpt pt pth safetensors onnx engine tflite",
    "reconstruction": "splat spz",
    "pointcloud": "ply pcd las",
    "trajectory": "tum traj",
    "visualization": "mp4 webm mov html png jpg jpeg gif pdf rrd",
    "prediction": "npz npy parquet hdf5 h5",
    "metrics": "csv tsv json jsonl",
    "log": "log txt",
    "recording": "mcap bag",
}
EXT = {suffix: kind for kind, suffixes in TYPES.items() for suffix in suffixes.split()}


def git(root, *args):
    # Do not refresh the user's index or invoke the fsmonitor hook.
    return subprocess.run(
        [
            "git",
            "--no-optional-locks",
            "-c",
            "core.fsmonitor=false",
            "-c",
            "core.hooksPath=/dev/null",
            "-C",
            str(root),
            *args,
        ],
        capture_output=True,
        check=True,
        timeout=90,
        env={
            **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_NO_LAZY_FETCH": "1",
        },
    ).stdout


def inventory(roots):
    candidates = []
    scanned = []
    for raw in roots:
        root = Path(raw).expanduser().resolve(strict=True)
        if not root.is_dir():
            raise ValueError("Select repository or research directories")
        skipped = Counter()
        groups = defaultdict(list)
        isgit = (root / ".git").exists()
        tracked = set()
        if isgit:
            try:
                tracked = {
                    os.fsdecode(k)
                    for k in git(root, "ls-files", "-z", "--cached").split(b"\0")
                }
            except (subprocess.SubprocessError, OSError) as ex:
                raise ValueError(f"Cannot check tracked files in {root}") from ex

        def denied(error):
            skipped["unreadable"] += 1

        for base, dirs, files in os.walk(root, followlinks=False, onerror=denied):
            here = Path(base)
            for name in dirs.copy():
                folder = here / name
                if (
                    name.startswith(".")
                    or name.lower() in SKIP
                    or folder.is_symlink()
                    or (folder / ".git").exists()
                ):
                    skipped["excluded_dirs"] += 1
                    dirs.remove(name)
            for name in files:
                p = here / name
                rel = p.relative_to(root)
                if str(rel) in tracked:
                    skipped["tracked"] += 1
                    continue
                if name.startswith(".") or any(
                    s in name.lower()
                    for s in (
                        "secret",
                        "credential",
                        "token",
                        "password",
                        "private_key",
                    )
                ):
                    skipped["sensitive_or_hidden"] += 1
                    continue
                ext = p.suffix.lower()[1:]
                parts = rel.parts
                idx = next(
                    (n for n, part in enumerate(parts[:-1]) if part.lower() in OUTPUTS),
                    None,
                )
                kind = EXT.get(ext)
                if name in {"cameras.bin", "images.bin", "points3D.bin"}:
                    kind = "reconstruction"
                if not kind or (
                    idx is None
                    and kind
                    not in ("model", "reconstruction", "pointcloud", "trajectory")
                    and ext != "rrd"
                ):
                    continue
                try:
                    if p.is_symlink() or not p.is_file():
                        skipped["links_or_special"] += 1
                        continue
                    size = p.stat().st_size
                except OSError as ex:
                    denied(ex)
                    continue
                group = (
                    rel if idx is None else Path(*parts[: min(idx + 2, len(parts) - 1)])
                )
                groups[str(group)].append((str(rel), kind, size))
        for group, rows in sorted(groups.items()):
            kinds = Counter(x[1] for x in rows)
            selected = sorted(rows, key=lambda r: (-r[2], r[0]))
            candidates.append(
                dict(
                    root=str(root),
                    relative=group,
                    files=len(rows),
                    bytes=sum(r[2] for r in rows),
                    types=dict(kinds),
                    examples=[r[0] for r in selected[:3]],
                    members=[r[0] for r in selected],
                    tracking="untracked" if isgit else "unconfirmed",
                    reason="output directory"
                    if any(x.lower() in OUTPUTS for x in Path(group).parts)
                    else "result extension",
                )
            )
        scanned.append(dict(root=str(root), git=isgit, skipped=dict(skipped)))
    return dict(
        mode="proposal-only",
        roots=scanned,
        candidates=sorted(candidates, key=lambda r: -r["bytes"]),
        bytes=sum(r["bytes"] for r in candidates),
    )
