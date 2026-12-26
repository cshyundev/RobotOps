"""Local visual index. Similarity ranks frames for review, never deletes or relabels."""

import base64
import io
import json
import os
from pathlib import Path

import numpy as np

from .data import catalog, load
from .hub import Hub
from .util import write


def search_index(out, count=3, device="auto"):
    if not 1 <= count <= 12:
        raise ValueError("samples must be 1..12")
    out = Path(out)
    out.mkdir(exist_ok=True, parents=True)
    hub = Hub(device=device)
    rows = []
    features = []
    errors = []
    sources = catalog()
    for number, src in enumerate(sources.values()):
        try:
            e = load(src)
            if not e.cameras:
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
            result = hub.run("embedding", ims, batch=4)
            for i, im, v in zip(indexes, ims, result, strict=True):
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
                features.append(v)
            print(number + 1, len(sources), src.id, hub.last["device"], flush=True)
        except Exception as ex:
            errors.append(dict(id=src.id, error=str(ex)[:250]))
            print("Skipped", src.id, errors[-1], flush=True)
        if features and ((number + 1) % 25 == 0 or number + 1 == len(sources)):
            save(out, rows, features, hub.last, errors, len(sources))
    hub.unload()
    if not features:
        raise RuntimeError(str(errors[:1]))
    return dict(frames=len(rows), episodes=len(sources) - len(errors), errors=errors)


def save(out, rows, features, model, errors, total):
    x = np.stack(features)
    x = x / np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-10)
    np.save(out / "embeddings.npy", x)
    info = dict(
        revision=model["revision"],
        device=model["device"],
        source_count=total,
        sampled_episodes=len({r["id"] for r in rows}),
        rows=[{k: v for k, v in r.items() if k != "thumb"} for r in rows],
        errors=errors,
    )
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
