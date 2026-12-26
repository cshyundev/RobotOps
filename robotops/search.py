"""Local visual index. Similarity ranks frames for review, never deletes or relabels."""

import base64
import fcntl
import hashlib
import io
import json
import os
import shutil
import tempfile
from pathlib import Path

import numpy as np

from .data import catalog, load
from .hub import Hub, snapshot
from .util import STATE, file_stamp, read, sha, write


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


def _publish(stage, out):
    # Keep previous files until the corresponding manifest has been installed.
    # All files are on one volume. A hard link avoids copying large indexes.
    names = ("embeddings.npy", "index.html", "frames.json")
    backup = stage / "original"
    backup.mkdir()
    for name in names:
        target = out / name
        if target.is_symlink() or (target.exists() and not target.is_file()):
            raise ValueError(f"Invalid index target: {target}")
        if target.exists():
            try:
                os.link(target, backup / name)
            except OSError:
                shutil.copy2(target, backup / name)
    replaced = []
    try:
        for name in names:
            os.replace(stage / name, out / name)
            replaced.append(name)
    except BaseException:
        for name in reversed(replaced):
            if (backup / name).exists():
                os.replace(backup / name, out / name)
            else:
                (out / name).unlink(missing_ok=True)
        raise


def _hash(record):
    return hashlib.sha256(
        json.dumps(record, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def _cached(file):
    try:
        data = read(file)
        if (
            not isinstance(data, dict)
            or data.pop("digest", None) != _hash(data)
            or data["key"] != file.stem
        ):
            return None
        features = np.asarray(data["vectors"], dtype=np.float32)
        if not _valid(features, len(data["rows"])):
            return None
        return data["rows"], features, data["model"]
    except (ValueError, KeyError, OSError, TypeError, OverflowError):
        return None


def _valid(matrix, count):
    return (
        matrix.ndim == 2
        and count > 0
        and len(matrix) == count
        and np.isfinite(matrix).all()
        and (np.linalg.norm(matrix, axis=1) > 0).all()
    )


def _sample(src, count, hub, revision):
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
        hub.run("embedding", ims, batch=4, revision=revision), dtype=np.float32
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
        revision = snapshot("embedding").name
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
                    # v2 uses the camera-wide normalized RGB conversion.
                    key = _hash([2, stamp, count, revision, device])
                    file = STATE / "search-cache" / (key + ".json")
                    cached = None if force else _cached(file)
                    if cached is None:
                        part, vectors, model = _sample(src, count, hub, revision)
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
                dict(device=",".join(sorted(devices)), revision=revision),
                errors,
                len(ids),
                stamps=stamps,
            )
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
            _publish(stage, out)
        (out / "last-error.json").unlink(missing_ok=True)
        return dict(
            frames=len(rows),
            episodes=len(ids) - len(errors),
            reused=reused,
            errors=errors,
        )


def save(out, rows, features, model, errors, total, *, stamps=None):
    x = np.stack(features)
    x = x / np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-10)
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
    if stamps is not None:
        info["source_stamps"] = stamps
    info["digest"] = _hash(info)
    write(out / "frames.json", info)
    # Dot products in blocks avoid an unbounded N × N allocation.
    ids = np.array([r["id"] for r in rows])
    neighbors = []
    for start in range(0, len(rows), 96):
        sims = x[start : start + 96] @ x.T
        for j, v in enumerate(sims):
            used = {ids[start + j]}
            matches = []
            for k in np.argsort(-v):
                if ids[k] in used:
                    continue
                used.add(ids[k])
                matches.append([int(k), round(float(v[k]), 4)])
                if len(matches) == 10:
                    break
            neighbors.append(matches)
    code = """<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>RobotOps · Visual search</title>
<style>body{margin:auto;max-width:1300px;padding:30px 4vw;background:#11161b;color:#edf1f4;font:15px/1.5 -apple-system,sans-serif}h1{margin:8px 0}small,b{color:#72e3be}p{color:#adbcc8}input,select,button{background:#1c252d;color:#edf1f4;border:1px solid #364550;border-radius:8px;padding:10px;font:inherit;max-width:100%}button{text-align:left;cursor:pointer;min-width:0}button:hover{border-color:#62eaba}img{display:block;width:100%;aspect-ratio:1.56;object-fit:contain;border-radius:5px;background:#0a0e12;margin-bottom:7px}section{display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:12px}section div{white-space:nowrap;text-overflow:ellipsis;overflow:hidden;font-size:13px}span{color:#a7b5c0;font:11px monospace}header{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:20px}#query{flex:1}#focus{display:flex;align-items:center;gap:20px;flex-wrap:wrap}#focus img{width:240px}h3{font-size:16px}</style>
<small>ROBOTOPS　 /　 DINOv2</small><h1>비슷한 장면 찾기</h1><p id="summary"></p>
<header><input id="query" placeholder="에피소드 ID 또는 제목 검색"><select id="group"></select><button id="all">전체 보기</button></header><div id="focus"></div><section></section>
<script>
const D=__DATA__, N=__NEIGHBORS__;
const q=document.querySelector('#query'),g=document.querySelector('#group'),box=document.querySelector('section'),hero=document.querySelector('#focus');
document.querySelector('#summary').textContent=new Set(D.map(x=>x.id)).size+'편 · '+D.length+'장　사진을 선택하면 다른 시연에서 가장 가까운 프레임을 찾습니다. 코사인 유사도는 장면 구도와 배경에도 영향을 받습니다.';
g.add(new Option('모든 데이터셋',''));for(const family of new Set(D.map(x=>x.family)))g.add(new Option(family,family));
function make(tag,text){let n=document.createElement(tag);n.textContent=text||'';return n}
function pic(r){const img=make('img');img.loading='lazy';img.src='data:image/jpeg;base64,'+r.thumb;img.alt=r.id;return img}
function card(i,v){let r=D[i],b=make('button');b.append(pic(r),make('b',r.family+(v===undefined?'':' · '+v.toFixed(3))),make('div',r.title),make('span','frame '+r.frame));b.title=r.id;b.onclick=()=>choose(i);box.append(b)}
function choose(i){let r=D[i],desc=make('div');desc.append(make('small','선택한 장면'),make('h3',r.title),make('p',r.id+' · '+r.cam+' · frame '+r.frame));hero.replaceChildren(pic(r),desc);box.replaceChildren();for(let [j,v] of N[i])card(j,v);scrollTo(0,0)}
function browse(){hero.replaceChildren();box.replaceChildren();D.forEach((r,i)=>{if((!g.value||g.value===r.family)&&(r.id+' '+r.title).toLowerCase().includes(q.value.toLowerCase()))card(i)})}
g.onchange=q.oninput=browse;document.querySelector('#all').onclick=()=>{g.value=q.value='';browse()};choose(Math.min(1,D.length-1))
</script></html>"""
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
