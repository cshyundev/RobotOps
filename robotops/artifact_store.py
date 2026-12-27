"""SHA-256 blobs and verified file sets. Never write to a producer's inputs."""

import hashlib
import os
import re
import shutil
import stat
import tempfile
from pathlib import Path

from . import util
from .workspace_inputs import digest


def root():
    return (
        Path(os.environ.get("ROBOTOPS_ARTIFACTS", util.STATE / "artifacts"))
        .expanduser()
        .resolve()
    )


def under(*parts, create=False):
    p = root().joinpath(*parts)
    if not p.is_relative_to(root()) or p.resolve() != p or ".." in p.parts:
        raise ValueError("Unsafe store path")
    if create:
        p.mkdir(mode=0o700, parents=True, exist_ok=True)
    return p


def blob(sha):
    if not re.fullmatch("[0-9a-f]{64}", sha):
        raise ValueError("Bad object digest")
    return under("objects", "sha256", sha[:2], sha)


def contents(path):
    rows = {}

    def visit(p):
        info = p.lstat()
        if stat.S_ISDIR(info.st_mode):
            for f in sorted(p.iterdir()):
                visit(f)
        elif stat.S_ISREG(info.st_mode):
            key = str(p.relative_to(path)) if p != path else path.name
            if "\\" in key or ".git" in Path(key).parts:
                raise ValueError("Use an output file or folder outside Git internals")
            rows[key] = (p, util.file_stamp(p))
        else:
            raise ValueError("Symbolic links and special files cannot be imported")

    visit(path)
    if not rows:
        raise ValueError("No files to commit")
    return rows


def store_file(p):
    h = hashlib.sha256()
    tmp = under("incoming", create=True)
    with tempfile.NamedTemporaryFile(dir=tmp) as f:
        with os.fdopen(os.open(p, os.O_RDONLY | os.O_NOFOLLOW), "rb") as src:
            while chunk := src.read(2**20):
                h.update(chunk)
                f.write(chunk)
        f.flush()
        os.fsync(f.fileno())
        size = f.tell()
        sha = h.hexdigest()
        dest = blob(sha)
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.fchmod(f.fileno(), 0o400)
        try:
            os.link(f.name, dest)
        except FileExistsError:
            if not dest.is_file() or util.sha(dest) != sha:
                raise ValueError("Existing object failed verification")
        return dict(sha256=sha, size=size)


def ingest(path, stage=False):
    if path.is_symlink():
        raise ValueError("Select the original output")
    path = path.resolve(strict=True)
    if not stage and (
        root().is_relative_to(path)
        or path.is_relative_to(root())
        or util.STATE.is_relative_to(path)
    ):
        raise ValueError("Input overlaps RobotOps state or storage")
    before = contents(path)
    files = {k: store_file(p) for k, (p, _) in before.items()}
    if before != contents(path):
        raise ValueError("Files changed during commit")
    return files


def verify(store, key):
    a = store.get("artifact", key)
    files = store.get("files", key)
    if digest(files) != a["digest"]:
        raise ValueError("Invalid artifact manifest")
    failed = []
    for name, info in files.items():
        try:
            f = blob(info["sha256"])
            if f.stat().st_size == info["size"] and util.sha(f) == info["sha256"]:
                continue
        except OSError:
            pass
        failed.append(name)
    return dict(
        artifact=key,
        digest=a["digest"],
        status="mismatch" if failed else "match",
        failed=failed,
    )


def checked(store, ids):
    pins = {}
    for key in ids:
        row = verify(store, key)
        if row["failed"]:
            raise ValueError("Artifact verification failed: " + key)
        pins[key] = row["digest"]
    return pins


def resolve(store, key):
    checked(store, [key])
    return {k: str(blob(v["sha256"])) for k, v in store.get("files", key).items()}


def materialize(store, key, to):
    target = Path(to).expanduser()
    if target.is_symlink() or target.exists():
        raise ValueError("Choose a new directory")
    target = target.resolve()
    if target.is_relative_to(root()):
        raise ValueError("Choose a directory outside the store")
    paths = resolve(store, key)
    target.mkdir(parents=True)
    for name, src in paths.items():
        out = target / name
        if not out.resolve().is_relative_to(target):
            raise ValueError("Unsafe file name")
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(src, "rb") as f, out.open("xb") as dst:
            shutil.copyfileobj(f, dst)
        if util.sha(out) != Path(src).name:
            raise ValueError("Materialization digest mismatch")
    return dict(artifact=key, path=str(target), files=len(paths))


def preview(store, key, name):
    import base64
    from io import BytesIO

    files = store.get("files", key)
    if digest(files) != store.get("artifact", key)["digest"]:
        raise ValueError("Invalid manifest")
    info = files[name]
    path = blob(info["sha256"])
    ext = Path(name).suffix.lower()
    if info["size"] > 32 * 1024**2:
        return dict(
            kind="metadata", message="Use materialize for files larger than 32 MiB"
        )
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != info["sha256"]:
        raise ValueError("Invalid artifact object")
    if ext in {".jpg", ".jpeg", ".webp", ".png", ".gif"}:
        from PIL import Image

        with Image.open(BytesIO(data)) as im:
            im.thumbnail((1600, 1200))
            result = BytesIO()
            im.convert("RGB").save(result, "JPEG", quality=90)
        return dict(
            kind="image",
            src="data:image/jpeg;base64,"
            + base64.b64encode(result.getvalue()).decode(),
        )
    if ext in {".mp4", ".webm"}:
        return dict(
            kind="video",
            src="data:video/" + ext[1:] + ";base64," + base64.b64encode(data).decode(),
        )
    if ext == ".ply":
        import numpy as np
        import trimesh

        xyz = np.asarray(
            trimesh.load(BytesIO(data), file_type="ply", process=False).vertices
        )
        xyz = xyz[np.isfinite(xyz).all(axis=1)]
        return dict(
            kind="points", points=xyz[:: max(1, (len(xyz) + 19999) // 20000)].tolist()
        )
    if ext in {
        ".txt",
        ".log",
        ".json",
        ".csv",
        ".md",
        ".yaml",
        ".yml",
        ".jsonl",
        ".html",
        ".htm",
        ".tum",
        ".tsv",
    }:
        return dict(
            kind="text",
            text=data[:65536].decode("utf-8", "replace"),
            truncated=len(data) > 65536,
        )
    return dict(kind="metadata", message="No inline renderer for this file type")


def finish_stage(folder, manifest):
    """Retire only the managed files that still match the published file set."""
    try:
        if folder.parent != under("staging") or folder.resolve() != folder:
            return False
        before = contents(folder)
        if set(before) != set(manifest):
            return False
        for name, (file, stamp) in before.items():
            sha = manifest[name]["sha256"]
            if (
                util.sha(blob(sha)) != sha
                or util.sha(file) != sha
                or util.file_stamp(file) != stamp
            ):
                return False
        for file, stamp in before.values():
            if file.resolve() != file or util.file_stamp(file) != stamp:
                return False
            file.unlink()
        for base, _, _ in os.walk(folder, topdown=False, followlinks=False):
            Path(base).rmdir()
        return not folder.exists()
    except (OSError, ValueError, RuntimeError):
        return False
