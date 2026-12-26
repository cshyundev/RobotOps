"""Local visual index. Similarity ranks frames for review, never deletes or relabels."""

import base64
import fcntl
import hashlib
import io
import json
import os
import tempfile
from pathlib import Path

import numpy as np

from .data import catalog, load
from .hub import Hub, snapshot
from .util import STATE, file_stamp, publish_files, read, sha, write
from .weights import snapshot_digest


def source_stamp(src, *, recursive=True):
    p = src.path
    paths = {
        p,
        p.with_suffix(".mp4"),
        p.with_suffix(".json"),
        *src.options.get("videos", {}).values(),
    }
    if src.family == "DexUMI":
        paths.add(p.with_suffix(""))
    for key in ("info", "annotation"):
        if src.options.get(key):
            paths.add(src.options[key])
    facts = []
    for path in sorted(paths):
        for item in (
            [path, *sorted(path.rglob("*"))] if recursive and path.is_dir() else [path]
        ):
            facts.append(file_stamp(item))
    return hashlib.sha256(repr((src, facts)).encode()).hexdigest()


def _hash(record):
    return hashlib.sha256(
        json.dumps(record, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def _checkpoint_rows(rows, src, count):
    from PIL import Image

    if not isinstance(rows, list) or not 1 <= len(rows) <= count:
        return False
    previous = -1
    for row in rows:
        if (
            not isinstance(row, dict)
            or row.get("id") != src.id
            or row.get("family") != src.family
            or row.get("title") != src.title
            or type(row.get("frame")) is not int
            or row["frame"] <= previous
            or not isinstance(row.get("cam"), str)
            or not row["cam"].strip()
            or row["cam"] != rows[0]["cam"]
            or not isinstance(row.get("thumb"), str)
        ):
            return False
        previous = row["frame"]
        raw = base64.b64decode(row["thumb"], validate=True)
        if not raw.endswith(b"\xff\xd9"):
            return False
        with Image.open(io.BytesIO(raw), formats=["JPEG"]) as image:
            if image.width > 164 or image.height > 108:
                return False
            image.load()
    return True


def _cached(file, src, count, revision):
    from PIL import Image

    try:
        data = read(file)
        if (
            not isinstance(data, dict)
            or data.pop("digest", None) != _hash(data)
            or data["key"] != file.stem
            or not isinstance(data["model"], dict)
            or data["model"].get("revision") != revision
            or not isinstance(data["model"].get("device"), str)
            or not data["model"]["device"].strip()
            or not _checkpoint_rows(data["rows"], src, count)
        ):
            return None
        features = np.asarray(data["vectors"], dtype=np.float32)
        if not _valid(features, len(data["rows"])):
            return None
        return data["rows"], features, data["model"]
    except (
        ValueError,
        KeyError,
        OSError,
        TypeError,
        OverflowError,
        Image.DecompressionBombError,
        SyntaxError,
    ):
        return None


def _valid(matrix, count):
    return (
        matrix.ndim == 2
        and count > 0
        and len(matrix) == count
        and np.isfinite(matrix).all()
        and (matrix != 0).any(axis=1).all()
    )


def _sample(src, count, hub, revision, identity):
    e = load(src)
    if not e.cameras or len(e) == 0:
        raise ValueError("no image")
    camera = "head_main" if "head_main" in e.cameras else next(iter(e.cameras))
    indexes = np.unique(
        np.round(
            np.linspace(0.15, 0.85, count) * (len(e) - 1)
            if count > 1
            else [(len(e) - 1) / 2]
        ).astype(int)
    )
    ims = []
    for i in indexes:
        image = e.frame(int(i), camera)
        image.thumbnail((512, 512))
        ims.append(image)
    result = np.asarray(
        hub.run("embedding", ims, batch=4, revision=revision, expected_model=identity),
        dtype=np.float32,
    )
    if not _valid(result, len(ims)) or hub.last["revision"] != revision:
        raise ValueError("Invalid visual embedding or model revision")
    rows = []
    for i, im in zip(indexes, ims, strict=True):
        im.thumbnail((164, 108))
        stream = io.BytesIO()
        im.save(stream, "JPEG", quality=66)
        rows.append(
            dict(
                id=src.id,
                title=src.title,
                family=src.family,
                frame=int(i),
                cam=camera,
                thumb=base64.b64encode(stream.getvalue()).decode(),
            )
        )
    return rows, result, dict(device=hub.last["device"], revision=revision)


def search_index(
    out, count=3, device="auto", *, ids=None, force=False, allow_partial=False
):
    if type(count) is not int or not 1 <= count <= 12:
        raise ValueError("samples must be 1..12")
    out = Path(out)
    out.mkdir(exist_ok=True, parents=True)
    with (out / ".index.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as ex:
            raise RuntimeError("Index build already running") from ex
        sources = catalog()
        ids = list(sources) if ids is None else list(ids)
        if not ids or len(set(ids)) != len(ids) or set(ids) - set(sources):
            raise ValueError("Select unique, available episode IDs")
        path = snapshot("embedding")
        revision = path.name
        identity = snapshot_digest(path)
        hub = Hub(device=device)
        rows, features, errors = [], [], []
        reused = 0
        devices = set()
        stamps = {}
        try:
            for number, id in enumerate(ids, 1):
                src = sources[id]
                try:
                    stamp = source_stamp(src)
                    # v3 pins the local processor and model files as well as the revision.
                    key = _hash([3, stamp, count, revision, device, identity])
                    file = STATE / "search-cache" / (key + ".json")
                    cached = None if force else _cached(file, src, count, revision)
                    if cached is None:
                        part, vectors, model = _sample(
                            src, count, hub, revision, identity
                        )
                        if source_stamp(src) != stamp:
                            raise ValueError("Source changed while indexing")
                        record = dict(
                            key=key, rows=part, vectors=vectors.tolist(), model=model
                        )
                        write(file, dict(**record, digest=_hash(record)))
                    else:
                        part, vectors, model = cached
                        reused += 1
                    if features and len(vectors[0]) != len(features[0]):
                        raise ValueError("Inconsistent embedding dimensions")
                    stamps[id] = stamp
                    devices.add(model["device"])
                    features.extend(vectors)
                    rows.extend(part)
                    print(
                        number,
                        len(ids),
                        id,
                        "reused" if cached else model["device"],
                        flush=True,
                    )
                except Exception as ex:
                    errors.append(dict(id=id, error=str(ex)[:250]))
                    print("Skipped", id, errors[-1], flush=True)
        finally:
            hub.unload()
        if not features or (errors and not allow_partial):
            write(out / "last-error.json", dict(errors=errors, source_count=len(ids)))
            raise RuntimeError(
                f"Index unchanged. {len(errors)} failures, see {out / 'last-error.json'}"
            )
        # Construct fully before publishing. Replace the checksummed manifest last.
        with tempfile.TemporaryDirectory(dir=out) as tmp:
            stage = Path(tmp)
            save(
                stage,
                rows,
                features,
                dict(
                    device=",".join(sorted(devices)),
                    revision=revision,
                    model_sha256=identity,
                ),
                errors,
                len(ids),
                stamps=stamps,
            )
            from .search_records import verify_search

            verify_search(stage)
            changed = [
                k for k, stamp in stamps.items() if source_stamp(sources[k]) != stamp
            ]
            if changed:
                write(
                    out / "last-error.json",
                    dict(
                        errors=[
                            dict(id=k, error="Source changed while indexing")
                            for k in changed
                        ],
                        source_count=len(ids),
                    ),
                )
                raise RuntimeError(f"Source changed while indexing: {changed[:5]}")
            if snapshot_digest(path) != identity:
                raise RuntimeError("Model files changed while indexing")
            publish_files(stage, out, ("embeddings.npy", "index.html", "frames.json"))
        (out / "last-error.json").unlink(missing_ok=True)
        return dict(
            frames=len(rows),
            episodes=len(ids) - len(errors),
            reused=reused,
            errors=errors,
        )


def save(out, rows, features, model, errors, total, *, stamps=None):
    from .search_records import normalized

    x = normalized(np.stack(features))
    np.save(out / "embeddings.npy", x)
    info = dict(
        matrix_sha256=sha(out / "embeddings.npy"),
        revision=model["revision"],
        device=model["device"],
        source_count=total,
        sampled_episodes=len({r["id"] for r in rows}),
        rows=[{k: v for k, v in r.items() if k != "thumb"} for r in rows],
        errors=errors,
    )
    if "model_sha256" in model:
        info["model_sha256"] = model["model_sha256"]
    if stamps is not None:
        info["source_stamps"] = stamps
    # Dot products in blocks avoid an unbounded N × N allocation.
    ids = np.array([r["id"] for r in rows])
    neighbors = []
    for start in range(0, len(rows), 96):
        sims = np.clip(x[start : start + 96] @ x.T, -1.0, 1.0)
        for j, v in enumerate(sims):
            used = {ids[start + j]}
            matches = []
            for k in np.argsort(-v, kind="stable"):
                if ids[k] in used:
                    continue
                used.add(ids[k])
                matches.append([int(k), round(float(v[k]), 4)])
                if len(matches) == 10:
                    break
            neighbors.append(matches)
    code = (Path(__file__).parent / "web/search.html").read_text(encoding="utf-8")
    code = code.replace("__OMITTED__", str(len(errors)))
    payload = json.dumps(rows, ensure_ascii=False, separators=(",", ":")).replace(
        "<", r"\u003c"
    )
    tmp = out / "search.tmp"
    tmp.write_text(
        code.replace("__NEIGHBORS__", json.dumps(neighbors)).replace(
            "__DATA__", payload
        )
    )
    os.replace(tmp, out / "index.html")
    info["html_sha256"] = sha(out / "index.html")
    info["digest"] = _hash(info)
    write(out / "frames.json", info)
