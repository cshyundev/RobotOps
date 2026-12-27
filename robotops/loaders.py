"""Local immutable loader packages. Only explicit CLI preparation runs trusted code."""

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from . import data, util
from .primitive_io import Manifest, parse
from .workspace_inputs import digest, stamps


def folder(key):
    if not re.fullmatch(
        r"[A-Za-z0-9][\w-]{0,62}@[0-9]+\.[0-9]+\.[0-9]+", key, re.ASCII
    ):
        raise ValueError("Expected name@major.minor.patch")
    path = util.STATE / "loaders" / key
    if path.resolve() != path:
        raise ValueError("Indirect loader path")
    return path


def describe(key):
    path = folder(key)
    package = path / "package.json"
    if package.is_symlink():
        raise ValueError("Indirect package descriptor")
    meta = util.read(package)
    if (
        not isinstance(meta, dict)
        or set(meta) != {"kind", "sha256"}
        or meta["kind"] not in ("py", "json", "yaml")
    ):
        raise ValueError("Invalid package")
    code = path / ("adapter." + meta["kind"])
    if code.is_symlink() or util.sha(code) != meta["sha256"]:
        raise ValueError(f"Loader changed: {key}")
    return dict(id=key, schema=1, **meta)


def inventory():
    items = []
    for path in sorted((util.STATE / "loaders").glob("*@*")):
        try:
            items.append(describe(path.name))
        except (OSError, KeyError, ValueError):
            items.append(dict(id=path.name, error="Unavailable"))
    return dict(loaders=items)


def install(key, path):
    path = Path(path).expanduser()
    dest = folder(key)
    kind = path.suffix.lower().lstrip(".")
    if (
        kind not in ("py", "json", "yaml")
        or path.is_symlink()
        or not path.is_file()
        or path.stat().st_size > 16 << 20
    ):
        raise ValueError("Expected a regular .yaml, .json or .py file up to 16 MiB")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp) / "pkg"
        stage.mkdir()
        copy = stage / ("adapter." + kind)
        copy.write_bytes(path.read_bytes())
        if kind != "py":
            Manifest.model_validate(parse(copy))
        else:
            try:
                compile(copy.read_bytes(), "adapter.py", "exec")
            except SyntaxError as ex:
                raise ValueError(str(ex)) from ex
        meta = dict(kind=kind, sha256=util.sha(copy))
        util.write(stage / "package.json", meta)
        if dest.exists():
            prev = describe(key)
            if any(prev[k] != v for k, v in meta.items()):
                raise ValueError("Version already registered. Choose a new version.")
            return prev
        stage.rename(dest)
    return describe(key)


def source_hash(base):
    before = stamps([base])
    h = digest([str(base), {name: util.sha(name) for name in before}])
    if not before or stamps([base]) != before:
        raise ValueError("Missing or changing input")
    return h


def prepared(key, sha):
    path = util.STATE / "prepared" / key / (sha + ".json")
    if path.resolve() != path:
        raise ValueError("Indirect prepared output")
    return path


def prepare(key, base, allowed):
    meta = describe(key)
    if meta["kind"] != "py" or not allowed:
        raise ValueError("Trusted Python preparation requires --allow-python")
    source = source_hash(base)
    out = prepared(key, source)
    if out.exists():
        raise ValueError(
            "Already prepared. Use a new loader version for different output."
        )
    with tempfile.TemporaryDirectory() as tmp:
        # This is trusted local execution, not a sandbox. No inherited secrets or stdin.
        with tempfile.TemporaryFile() as stdout:
            subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    str(folder(key) / "adapter.py"),
                    str(base),
                ],
                env={"PATH": os.defpath, "HOME": tmp, "TMPDIR": tmp},
                cwd=tmp,
                stdin=subprocess.DEVNULL,
                stdout=stdout,
                check=True,
                timeout=120,
            )
            if stdout.tell() > 16 << 20:
                raise ValueError("Emit file references instead of large literal arrays")
            stdout.seek(0)
            obj = json.load(stdout)
    Manifest.model_validate(obj)
    if describe(key) != meta or source_hash(base) != source:
        raise ValueError("Input changed during preparation")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp) / "output.json"
        util.write(
            stage, dict(loader=meta, source=source, manifest=obj, python=sys.version)
        )
        os.link(stage, out)
    return dict(loader=meta, source=source, result=util.sha(out))


def pin(base, key=None):
    if key:
        meta = describe(key)
        if meta["kind"] == "py":
            h = source_hash(base)
            path = prepared(key, h)
            if not path.is_file():
                raise ValueError("Run loader prepare for this exact input and version")
            meta.update(source=h, result=util.sha(path))
        return meta
    if base.is_dir():
        for name in ("streams.json", "streams.yaml"):
            if (base / name).is_file():
                return dict(schema=1, kind="manifest", file=name)
    if base.name.endswith((".robotops.json", ".robotops.yaml")):
        return dict(schema=1, kind="manifest")
    ext = base.suffix.lower()
    if ext == ".ply" and base.is_file():
        with base.open("rb") as f:
            header = f.read(65536).split(b"end_header")[0]
        if b"scale_0" in header and b"rot_0" in header:
            return dict(schema=1, kind="gaussians")
        if re.search(rb"element face [1-9]", header):
            return dict(schema=1, kind="mesh")
        if b" red" in header:
            return dict(schema=1, kind="point_cloud")
    if ext in (".stl", ".obj", ".splat"):
        return dict(schema=1, kind="gaussians" if ext == ".splat" else "mesh")
    return None


def dependencies(meta):
    if "id" not in meta:
        return []
    key = meta["id"]
    actual = describe(key)
    if any(meta.get(k) != v for k, v in actual.items()):
        raise ValueError("Registered adapter digest mismatch")
    paths = [folder(key)]
    if actual["kind"] == "py":
        out = prepared(key, meta["source"])
        if util.sha(out) != meta["result"]:
            raise ValueError("Prepared adapter output changed")
        paths.append(out)
    return paths


def manifest(src):
    meta = src.options["loader"]
    paths = dependencies(meta)
    if meta["schema"] != 1:
        raise ValueError("Unsupported loader schema")
    kind = meta["kind"]
    if kind == "manifest":
        return parse(src.path / meta["file"] if meta.get("file") else src.path)
    if kind == "py":
        result = util.read(paths[1])
        if result["loader"] != describe(meta["id"]) or result["source"] != source_hash(
            src.path
        ):
            raise ValueError("Stale preparation")
        return result["manifest"]
    if paths:
        return parse(paths[0] / ("adapter." + kind))
    return dict(version=1, streams=[dict(name=kind, type=kind, file=".", static=True)])


def execute(a):
    if a.action == "schema":
        return Manifest.model_json_schema()
    if a.action == "list":
        return inventory()
    if a.action == "inspect" and a.id:
        return describe(a.id)
    if a.action == "register" and a.path and a.id:
        return install(a.id, a.path)
    if a.action in ("prepare", "validate") and a.source and a.id:
        base = Path(a.source).expanduser().resolve(strict=True)
        if a.action == "prepare":
            return prepare(a.id, base, a.allow_python)
        from .primitives import load

        e = load(
            data.Source(
                "validation",
                "Primitives",
                "validation",
                base,
                dict(loader=pin(base, a.id)),
            )
        )
        return dict(frames=len(e), streams=[v.describe() for v in e.streams.values()])
    raise ValueError(
        "Supply --id and --path for register or --source for prepare/validate"
    )
