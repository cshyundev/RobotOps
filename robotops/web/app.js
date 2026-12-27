// Generated from frontend/src/app.ts. Run npm run build in frontend.
"use strict";
const $ = (id) => document.getElementById(id);
const el = (tag, txt, cl) => {
    const x = document.createElement(tag);
    if (txt !== undefined)
        x.textContent = String(txt);
    if (cl)
        x.className = cl;
    return x;
};
const opts = (id, items) => $(id).replaceChildren(...items.map(([k, v]) => new Option(String(v), String(k))));
function query(fields) {
    return new URLSearchParams(Object.entries(fields).map(([k, v]) => [k, String(v)]));
}
async function get(path) {
    const r = await fetch(path), j = await r.json();
    if (!r.ok)
        throw Error(j.error || String(r.status));
    return j;
}
let catalog = [], e = null, i = 0, n = 0, issues = [], photos = [], nextId = "", timer = 0, anim = 0, plots = [];
let scene = null, gl, cam, viewFocus, radius;
let meshes = [], dots = [], yaw = -0.78, pitch = 0.35, zoom = 1, drag = null, request = 0;
let labelFrames = [], clockOK = false, photoBatch = 0;
function current() {
    if (!e)
        throw Error("No active episode");
    return e;
}
function labelFrame(ms) {
    const ep = current();
    if (ep.clock === "index" || !clockOK || !Number.isFinite(ms))
        return -1;
    let lo = 0, hi = n;
    while (lo < hi) {
        const mid = Math.floor((lo + hi) / 2);
        if (ep.t[mid] * 1000 < ms)
            lo = mid + 1;
        else
            hi = mid;
    }
    return lo < n ? lo : -1;
}
const palette = ["#6be2bd", "#ffb060", "#84aaff", "#ff7799"];
const remoteMachine = location.pathname.endsWith("/workspace")
    ? new URLSearchParams(location.search).get("machine") || ""
    : "";
const ownerPath = (path) => remoteMachine
    ? path +
        (path.includes("?") ? "&" : "?") +
        "machine=" +
        encodeURIComponent(remoteMachine)
    : path;
const uri = (route, id) => ownerPath(route + "?id=" + encodeURIComponent(id));
function list() {
    const q = $("filter").value.toLowerCase(), fam = $("family").value;
    const rows = catalog.filter((x) => (!fam || x.family == fam) &&
        [x.title, x.family, x.id].join(" ").toLowerCase().includes(q));
    $("total").textContent = rows.length + " EP";
    $("clearFilters").hidden = rows.length > 0 || catalog.length === 0;
    $("list").replaceChildren(...rows.map((x) => {
        let b = el("button");
        b.title = x.id;
        b.append(el("small", x.family), document.createTextNode(x.title));
        if (x.id === nextId)
            b.className = "chosen";
        b.onclick = () => choose(x.id);
        return b;
    }));
}
async function choose(id, at = null, camName = null, reference = null) {
    const tag = ++request;
    stop();
    clearTimeout(timer);
    $("region").hidden = true;
    cancelPhotos();
    e = null;
    photos = [];
    drag = null;
    rig = null;
    handLines = [];
    const main = document.querySelector("main");
    main.classList.add("loading");
    main.setAttribute("aria-busy", "true");
    delete $("photos").dataset.frame;
    $("idx").value = "";
    $("cameraStatus").textContent = "";
    $("photos").replaceChildren();
    $("facts").replaceChildren();
    $("crumb").textContent = id;
    $("save").disabled = $("near").disabled = true;
    nextId = id;
    list();
    $("error").textContent = "";
    $("title").textContent = "불러오는 중…";
    try {
        const path = uri("episode", id) + (reference ? "&" + query(reference) : "");
        let obj = await get(path);
        if (tag !== request)
            return;
        if (at !== null &&
            (!Number.isSafeInteger(at) || at < 0 || at >= obj.t.length))
            throw Error("요청한 위치가 현재 시연의 행 범위를 벗어납니다. 시연을 다시 선택하세요.");
        if (camName && camName !== "*" && !obj.cameras.includes(camName))
            throw Error("현재 시연에 요청한 카메라가 없습니다. 시연을 다시 선택하세요.");
        if (obj.audit_warning)
            $("error").textContent = obj.audit_warning;
        e = obj;
        n = e.t.length;
        i = 0;
        $("region").hidden = !e.cameras.length;
        clockOK = obj.t.every((v, k) => v !== null && Number.isFinite(v) && (!k || v > obj.t[k - 1]));
        labelFrames = e.labels.map((l) => labelFrame(l.start_ms));
        $("play").disabled = !clockOK || n < 2;
        $("play").title = clockOK
            ? "재생 또는 정지"
            : "시각 오류가 있어 행 단위로만 이동할 수 있습니다";
        main.classList.remove("loading");
        main.setAttribute("aria-busy", "false");
        $("save").disabled = $("near").disabled = false;
        $("title").textContent = e.title;
        $("crumb").textContent = e.family.toUpperCase() + "  /  " + e.id;
        $("facts").replaceChildren(...[n + " frames", e.clock, e.cameras.length + " cam"].map((v) => el("span", v)));
        $("range").max = $("idx").max = String(n - 1);
        $("end").textContent = "/ " + (n - 1);
        markerLayer = null;
        issues = Array.from(new Set(e.checks.flatMap((x) => x.frames)))
            .filter((k) => k < n)
            .sort((a, b) => a - b);
        $("jump").disabled = !issues.length;
        opts("camera", [
            ...(e.cameras.length > 1 ? [["*", "모든 카메라"]] : []),
            ...e.cameras.map((x) => [x, x]),
        ]);
        if (camName && e.cameras.includes(camName))
            $("camera").value = camName;
        let groups = Object.keys(e.signals), pref = [
            "speed_limit_ratio",
            "arm_speed_limit_ratio",
            "reward",
            "clock_delta_ms",
            "leftHand_confidence",
            "hand_action",
            "observation.state",
            "action",
        ];
        groups.sort((x, y) => (pref.indexOf(x) + 1 || 99) - (pref.indexOf(y) + 1 || 99));
        opts("channel", groups.map((x) => [x, x]));
        dims();
        checklist();
        cameras();
        sceneInit();
        setFrame(at !== null && Number.isFinite(at)
            ? at
            : (issues[0] ?? Math.floor(n * 0.35)));
        if (e.robot && (scene || e.calibration.items.length)) {
            const d = await get(uri("mesh", id) + "&rev=" + e.revision);
            if (tag !== request)
                return;
            rig = d;
            redrawProjections();
            if (!scene)
                return;
            if (d.warnings?.length || !d.parts.length) {
                const msg = d.warnings?.length
                    ? "로봇 형상 " +
                        d.warnings.length +
                        "개를 표시하지 못했습니다. " +
                        d.warnings.slice(0, 3).join(" / ")
                    : "URDF에 표시할 외형이 없습니다.";
                $("error").textContent = [$("error").textContent, msg]
                    .filter(Boolean)
                    .join("　");
                world.name = d.parts.length
                    ? "로봇 자세 · 일부 형상 누락"
                    : "3D 궤적 · 형상 없음";
                if (!localLens)
                    $("sceneTitle").textContent = world.name;
            }
            for (const part of d.parts) {
                const g = new THREE.BufferGeometry();
                g.setAttribute("position", new THREE.Float32BufferAttribute(part.v, 3));
                g.setIndex(part.f);
                g.computeVertexNormals();
                const dark = /link0|hand|rubber|ankle|wrist|knee|elbow|finger/.test(part.link);
                const m = new THREE.Mesh(g, new THREE.MeshStandardMaterial({
                    color: dark ? 0x506575 : 0xdce5eb,
                    metalness: 0.16,
                    roughness: 0.54,
                    side: THREE.DoubleSide,
                }));
                m.matrixAutoUpdate = false;
                world.add(m);
                meshes.push([m, d.matrix[part.link]]);
            }
            render();
        }
    }
    catch (err) {
        if (tag === request) {
            main.setAttribute("aria-busy", "false");
            $("error").textContent = String(err);
            if (e?.id !== id) {
                e = null;
                photos = [];
                $("title").textContent = id;
                $("crumb").textContent = "불러오기 실패";
                $("facts").replaceChildren();
            }
        }
    }
}
function cameras() {
    const ep = current();
    cancelPhotos();
    const names = $("camera").value === "*"
        ? ep.cameras
        : [$("camera").value].filter(Boolean);
    $("cameraStatus").textContent = "";
    delete $("photos").dataset.frame;
    $("photos").className = "screen" + (names.length > 1 ? " multi" : "");
    $("photos").replaceChildren();
    const cols = Math.min(4, Math.ceil(Math.sqrt(names.length)) || 1);
    const style = $("photos").style;
    style.setProperty("--cameraCols", String(cols));
    style.setProperty("--cameraRows", String(Math.ceil(names.length / cols)));
    const compactCols = names.length === 2 ? 1 : 2;
    style.setProperty("--compactCols", String(compactCols));
    style.setProperty("--compactRows", String(Math.ceil(names.length / compactCols)));
    photos = names.map((name) => {
        let box = el("div"), im = el("img"), lab = el("span", name);
        const canvas = el("canvas", undefined, "reproject");
        canvas.hidden = true;
        box.append(im, canvas, lab);
        $("photos").append(box);
        return {
            name,
            im,
            lab,
            canvas,
            caption: name,
            id: ep.id,
            revision: ep.revision,
        };
    });
    redrawProjections();
    if (!photos.length)
        $("photos").textContent = "연결된 카메라 없음";
}
function cancelPhotos() {
    const job = photos.job;
    if (job) {
        photos.job = null;
        clearTimeout(job.replace);
        clearTimeout(job.slow);
        for (const cancel of job.cancel)
            cancel();
    }
    $("retryFrame").hidden = true;
    $("cameraStatus").title = "";
}
function queueLatest() {
    const group = photos, job = group.job;
    if (!job || anim || job.index === group.want || job.replace)
        return;
    // Once scrubbing or playback stops, a stalled earlier row must not block the final row.
    job.replace = setTimeout(() => {
        job.replace = 0;
        if (group === photos &&
            job === group.job &&
            !anim &&
            job.index !== group.want)
            requestPhotos(group.want, true);
    }, 120);
}
function cameraImage(p, job, retry) {
    return new Promise((resolve) => {
        const img = new Image();
        img.alt = p.name + " · " + job.index;
        let done = false;
        function finish(ok) {
            if (done)
                return;
            done = true;
            clearTimeout(timeout);
            img.onload = img.onerror = null;
            if (!ok)
                img.removeAttribute("src");
            resolve(ok ? img : null);
        }
        const timeout = setTimeout(() => finish(false), 15000);
        job.cancel.push(() => finish(false));
        // A load event alone can precede decoding. Keep the displayed pixels
        // until every camera in the new row is ready for the compositor.
        img.onload = () => {
            img.decode().then(() => finish(true), () => finish(false));
        };
        img.onerror = () => finish(false);
        img.src =
            uri("frame", p.id) +
                "&rev=" +
                p.revision +
                retry +
                "&cam=" +
                encodeURIComponent(p.name) +
                "&i=" +
                job.index;
    });
}
function requestPhotos(index, replace = false, playback = false) {
    const group = photos;
    if (!group.length)
        return;
    group.want = index;
    if (group.job && !replace) {
        queueLatest();
        return;
    }
    cancelPhotos();
    const job = { index, playback, cancel: [] };
    group.job = job;
    const retry = replace ? "&retry=" + ++photoBatch : "";
    job.slow = setTimeout(() => {
        if (photos === group && group.job === job) {
            $("retryFrame").hidden = false;
            $("cameraStatus").textContent = "행 " + index + " 불러오는 중";
        }
    }, 1500);
    // Only complete camera groups can replace the currently visible row.
    Promise.all(group.map((p) => cameraImage(p, job, retry))).then((images) => {
        if (photos !== group || group.job !== job)
            return;
        clearTimeout(job.replace);
        clearTimeout(job.slow);
        group.job = null;
        if (group.want === index) {
            const missing = images.filter((x) => !x).length;
            if (missing && job.playback) {
                // Don't place a stale image under another row's pose or label.
                stop();
                $("cameraStatus").textContent = "행 " + index + " 읽기 실패";
                $("retryFrame").hidden = false;
                group.want = index;
                return;
            }
            group.forEach((p, k) => {
                const im = images[k] || new Image();
                p.im.replaceWith(im);
                p.im = im;
                p.frame = index;
                p.caption =
                    p.lab.title =
                        p.lab.textContent =
                            p.name + "  ·  " + (images[k] ? "" : "읽기 실패 · ") + index;
            });
            redrawProjections();
            $("photos").dataset.frame = String(index);
            $("cameraStatus").textContent = missing ? missing + "개 읽기 실패" : "";
            $("cameraStatus").title = missing
                ? "원본이 바뀌었다면 새로고침하세요."
                : "";
            $("retryFrame").hidden = !missing;
            if (job.playback)
                presentFrame(index, false);
            else if (lenses.length && i === index && scene)
                render();
        }
        if (group.want !== index)
            requestPhotos(group.want);
    });
}
$("retryFrame").onclick = () => {
    if (e) {
        stop();
        const retry = photos.want ?? i;
        if (retry !== i)
            presentFrame(retry, false);
        requestPhotos(retry, true);
    }
};
function checklist() {
    const ep = current();
    const order = ["FAIL", "WARN", "PASS", "SKIP"];
    $("counts").replaceChildren(...order.map((k) => el("em", k + " " + ep.checks.filter((c) => c.status === k).length, k)));
    $("checks").replaceChildren(...ep.checks
        .slice()
        .sort((a, b) => order.indexOf(a.status) - order.indexOf(b.status))
        .map((c) => {
        let b = el("button"), s = el("span", c.key);
        s.append(el("small", c.note));
        b.append(el("em", c.status, c.status), s);
        if (c.count) {
            b.append(el("strong", c.count + " ↗", c.status));
            b.onclick = () => {
                stop();
                setFrame(c.frames.find((k) => k > i) ?? c.frames[0]);
            };
        }
        return b;
    }));
}
// Display only a matching decoded frame. Camera pose and K follow the
// timeline even while the thumbnail decoder is behind during playback.
let lenses = [], world, worldFocus, worldRadius, localLens = null;
function warnLens(notes) {
    $("lensWarning").hidden = !notes.length;
    $("lensWarning").textContent = notes.join(" · ");
}
function lensOptions() {
    const ep = current();
    const names = new Set(photos.map((p) => p.name));
    const active = lenses.filter((l) => names.has(l.spec.name));
    const spaces = [];
    const located = active.some((l) => l.spec.poses);
    if (ep.robot || dots.length || located)
        spaces.push(["world", "월드 · 전체"]);
    if (located)
        spaces.push(["follow", "월드 · 시야 중심"]);
    for (const l of active)
        spaces.push([String(l.index), "카메라 · " + l.spec.name]);
    const previous = $("lensSpace").value;
    opts("lensSpace", spaces);
    if (active.length && !located)
        $("lensSpace").value = String(active[0].index);
    else if (located && previous === "follow")
        $("lensSpace").value = "follow";
    else if (located && worldRadius > 1 && !previous)
        $("lensSpace").value = "follow";
    $("lensBar").hidden = !active.length;
    $("lensSpace").disabled = spaces.length < 2;
    const notes = [...(ep.calibration?.warnings || [])];
    if (active.length < photos.length && lenses.length)
        notes.push("보정 정보가 없는 영상은 시야에서 제외");
    warnLens(notes);
    setSpace();
}
function setSpace() {
    localLens = lenses.find((l) => String(l.index) === $("lensSpace").value);
    world.visible = !localLens;
    $("legend").hidden = !!localLens;
    $("sceneTitle").textContent = localLens ? "카메라 기준" : world.name;
    if (localLens) {
        viewFocus = new THREE.Vector3();
        radius = 0.38;
    }
    else {
        viewFocus = worldFocus;
        radius = worldRadius;
    }
    $("lensMode").querySelector('[value="off"]').disabled =
        !!localLens;
    if (localLens && $("lensMode").value === "off")
        $("lensMode").value = "wire";
    reset();
}
function drawLenses() {
    if (!lenses.length || !scene)
        return;
    const texts = [], unplaced = [], mode = $("lensMode").value, depth = +$("lensDepth").value / 100;
    const follow = $("lensSpace").value === "follow";
    const viewBounds = localLens || follow ? new THREE.Box3() : null;
    $("lensMeters").textContent = Math.round(depth * 100) + " cm";
    $("lensDepth").disabled = mode === "off";
    for (const l of lenses) {
        const spec = l.spec, p = photos.find((p) => p.name === spec.name);
        if (l.obj)
            l.obj.group.visible = false;
        if (!p || mode === "off" || (localLens && l !== localLens))
            continue;
        const pose = localLens ? Frustum.localMatrix : Frustum.at(spec.poses, i);
        const K = Frustum.at(spec.K, i);
        if (!localLens && !spec.poses) {
            unplaced.push(spec.name);
            continue;
        }
        const title = (photos.length > 1 ? spec.name + " · " : "") + Frustum.label(spec);
        if (!pose || (!K && spec.K)) {
            texts.push([title + " · 이 행의 보정값 없음", "#ffc17c"]);
            continue;
        }
        if (!l.obj || l.K !== K) {
            if (l.obj) {
                scene.remove(l.obj.group);
                Frustum.dispose(l.obj.group);
            }
            l.K = K;
            l.obj = Frustum.build(spec, K, l.color);
            scene.add(l.obj.group);
        }
        const { group, image, texture } = l.obj;
        image.material.opacity = !localLens && photos.length > 1 ? 0.43 : 0.72;
        group.visible = true;
        group.matrix.set(...pose).scale(new THREE.Vector3(depth, depth, depth));
        group.matrixWorldNeedsUpdate = true;
        if (viewBounds) {
            if (!image.geometry.boundingBox)
                image.geometry.computeBoundingBox();
            viewBounds.union(image.geometry.boundingBox.clone().applyMatrix4(group.matrix));
            viewBounds.expandByPoint(new THREE.Vector3().setFromMatrixPosition(group.matrix));
        }
        const matched = p.frame === i && p.im.naturalWidth > 0;
        image.visible = mode === "image" && matched;
        if (image.visible && l.obj.frameImage !== p.im) {
            // WebGL must allocate the decoded dimensions, not the CSS layout of the
            // on-screen <img>. Keep only one staging canvas per active camera.
            const frame = texture.image || document.createElement("canvas");
            if (frame.width !== p.im.naturalWidth ||
                frame.height !== p.im.naturalHeight) {
                if (texture.image)
                    texture.dispose();
                frame.width = p.im.naturalWidth;
                frame.height = p.im.naturalHeight;
            }
            frame.getContext("2d").drawImage(p.im, 0, 0);
            texture.image = frame;
            texture.needsUpdate = true;
            l.obj.frameImage = p.im;
        }
        texts.push([
            title +
                (localLens && !spec.poses ? " · 월드 자세 없음" : "") +
                (mode === "image" && !matched
                    ? p.frame === i
                        ? " · 영상 없음"
                        : " · 영상 대기"
                    : ""),
            l.color,
        ]);
    }
    if (unplaced.length)
        texts.push([
            "자세 없음 " + unplaced.length + "대 · 카메라 기준 선택",
            "#ffc17c",
        ]);
    if (viewBounds && !viewBounds.isEmpty()) {
        viewFocus = viewBounds.getCenter(new THREE.Vector3());
        radius = Math.max(0.05, viewBounds.getSize(new THREE.Vector3()).length() * 0.56);
    }
    else if (follow) {
        viewFocus = worldFocus;
        radius = worldRadius;
    }
    $("lensInfo").hidden = !texts.length;
    const message = JSON.stringify(texts);
    if ($("lensInfo").dataset.message !== message) {
        $("lensInfo").dataset.message = message;
        $("lensInfo").replaceChildren(...texts.map(([name, color]) => {
            const tag = el("span", "● " + name);
            tag.style.color = color;
            return tag;
        }));
    }
}
$("lensSpace").onchange = () => {
    if (e && scene)
        setSpace();
};
$("lensMode").onchange = () => {
    if (e)
        render();
};
$("lensDepth").oninput = () => {
    if (e)
        render();
};
// Skeleton and image layers are indexed by the displayed camera row.
// A late JPEG must never inherit a newer row's overlay.
let handLines = [], rig = null;
function makeHands() {
    handLines = current().hands.map((hand) => {
        const geometry = new THREE.BufferGeometry();
        geometry.setAttribute("position", new THREE.BufferAttribute(new Float32Array(hand.edges.length * 6), 3));
        const color = pathColor(hand.root);
        const lines = new THREE.LineSegments(geometry, new THREE.LineBasicMaterial({ color }));
        lines.frustumCulled = false;
        world.add(lines);
        return { hand, lines };
    });
}
function pathColor(key) {
    const ep = current();
    return palette[Object.keys(ep.paths).indexOf(key) % palette.length];
}
function handJoint(hand, key, row) {
    const ep = current();
    return key === hand.root ? ep.paths[key][row] : hand.points[key][row];
}
function moveHands() {
    for (const { hand, lines } of handLines) {
        const buf = lines.geometry.attributes.position;
        let k = 0;
        for (const [a, b] of hand.edges) {
            const p = handJoint(hand, a, i), q = handJoint(hand, b, i);
            if (!Projection.finite(p) || !Projection.finite(q))
                continue;
            buf.setXYZ(k++, ...p);
            buf.setXYZ(k++, ...q);
        }
        lines.geometry.setDrawRange(0, k);
        buf.needsUpdate = true;
    }
}
function drawProjection(photo, lens) {
    const ep = current();
    const { canvas, im, frame } = photo;
    canvas.hidden = true;
    delete canvas.dataset.frame;
    if (!lens)
        return "보정 없음";
    if (!lens.poses)
        return "자세 없음";
    if (frame === undefined)
        return "";
    if (!im.naturalWidth)
        return "영상 없음";
    const cameraView = Projection.camera(lens, frame);
    if (!cameraView)
        return "이 행 보정 없음";
    const view = cameraView;
    const w = im.naturalWidth, h = im.naturalHeight;
    if (canvas.width !== w)
        canvas.width = w;
    if (canvas.height !== h)
        canvas.height = h;
    canvas.getContext("2d").clearRect(0, 0, w, h);
    canvas.hidden = false;
    canvas.dataset.frame = String(frame);
    const ctx = canvas.getContext("2d"), scale = Math.max(0.6, Math.min(w, h) / 440);
    ctx.lineCap = ctx.lineJoin = "round";
    let count = 0;
    function point(p, color, r, weak = false) {
        const uv = view.point(p);
        if (!Projection.inside(uv))
            return;
        const x = uv[0] * w, y = uv[1] * h;
        ctx.beginPath();
        ctx.arc(x, y, r * scale, 0, 2 * Math.PI);
        ctx.fillStyle = weak ? "#08141b" : color;
        ctx.fill();
        ctx.strokeStyle = weak ? color : "#071117";
        ctx.lineWidth = 1.6 * scale;
        ctx.stroke();
        count++;
    }
    function stroke(pairs, color, width, opacity) {
        ctx.beginPath();
        for (const [p, q] of pairs)
            view.segment(p, q, (a, b) => {
                ctx.moveTo(a[0] * w, a[1] * h);
                ctx.lineTo(b[0] * w, b[1] * h);
                count++;
            });
        ctx.globalAlpha = opacity;
        ctx.strokeStyle = "#071117";
        ctx.lineWidth = (width + 1.8) * scale;
        ctx.stroke();
        ctx.strokeStyle = color;
        ctx.lineWidth = width * scale;
        ctx.stroke();
        ctx.globalAlpha = 1;
    }
    const paths = Object.entries(ep.paths).filter(([name, pts]) => pts.length === n && !(name === "camera" && lens.name === "ego"));
    const span = $("trail").value;
    if (span !== "0") {
        const start = span === "all" ? 0 : Math.max(0, frame - Number(span) + 1), end = span === "all" ? n - 1 : frame;
        for (const [name, pts] of paths) {
            const pairs = [];
            for (let k = start + 1; k <= end; k++)
                pairs.push([pts[k - 1], pts[k]]);
            stroke(pairs, pathColor(name), 2.5, 0.85);
        }
    }
    if ($("skeletonOn").checked) {
        for (const hand of ep.hands) {
            const color = pathColor(hand.root), joint = (key) => handJoint(hand, key, frame);
            stroke(hand.edges.map(([a, b]) => [joint(a), joint(b)]), color, 1.65, 0.94);
            for (const key of Object.keys(hand.points))
                point(joint(key), color, 2.35);
        }
        if (rig) {
            const joints = new Map();
            for (const [name, rows] of Object.entries(rig.matrix)) {
                const m = rows[frame];
                if (m)
                    joints.set(name, [m[3], m[7], m[11]]);
            }
            stroke(rig.edges.map(([a, b]) => [joints.get(a), joints.get(b)]), "#8fdcff", 2.1, 0.95);
            for (const p of joints.values())
                point(p, "#d2f4ff", 3.3);
        }
    }
    for (const [name, pts] of paths) {
        const confidence = ep.signals[name + "_confidence"]?.[frame]?.[0];
        point(pts[frame], pathColor(name), 5, confidence !== undefined && !(confidence !== null && confidence >= 0.7));
    }
    return count ? "" : "화면 내 투영점 없음";
}
function redrawProjections() {
    if (!e)
        return;
    const items = e.calibration.items;
    const hasPoints = !!(e.robot || Object.keys(e.paths).length);
    const show = items.length && hasPoints;
    $("projectionBar").hidden = !show;
    const enabled = show && $("overlayOn").checked;
    $("skeletonOn").disabled = !enabled || !(e.robot || e.hands.length);
    $("trail").disabled = !enabled;
    const skipped = [];
    for (const p of photos) {
        const reason = enabled
            ? drawProjection(p, items.find((c) => c.name === p.name))
            : "";
        if (!enabled) {
            p.canvas.hidden = true;
            delete p.canvas.dataset.frame;
        }
        p.lab.textContent = p.caption + (reason ? " · " + reason : "");
        p.lab.title =
            !show && hasPoints
                ? "재투영에 필요한 카메라 보정 정보가 없습니다."
                : p.lab.textContent;
        if (reason)
            skipped.push(reason);
    }
    $("projectStatus").textContent = !enabled
        ? ""
        : skipped.length
            ? (photos.length > 1 ? skipped.length + "대 · " : "") +
                [...new Set(skipped)].join(" / ")
            : "";
}
for (const id of ["overlayOn", "skeletonOn", "trail"])
    $(id).onchange = redrawProjections;
function sceneInit() {
    const ep = current();
    if (scene)
        Frustum.dispose(scene);
    $("lensInfo").hidden = $("lensBar").hidden = true;
    $("lensSpace").replaceChildren();
    localLens = null;
    warnLens(ep.calibration?.warnings || []);
    lenses = (ep.calibration?.items || []).map((spec, index) => ({
        spec,
        index,
        color: ["#77d9ff", "#ffbe76", "#ceafff", "#92f5c7"][index % 4],
    }));
    meshes = [];
    dots = [];
    scene = null;
    let target = $("scene");
    target.querySelectorAll(".blank").forEach((x) => x.remove());
    if (gl)
        gl.domElement.style.display = "none";
    $("legend").replaceChildren();
    $("reset").disabled = false;
    const validPoint = Projection.finite;
    let paths = Object.entries(ep.paths).filter(([, vals]) => vals.length === n && vals.some(validPoint));
    $("sceneTitle").textContent = ep.robot
        ? "로봇 자세 · URDF"
        : paths.length
            ? "3D 궤적"
            : ep.labels.length
                ? "작업 구간"
                : "상태와 행동";
    if (!paths.length && !lenses.length && !ep.cloud?.length) {
        $("reset").disabled = true;
        let box = el("div", undefined, "blank");
        box.id = "detail";
        target.append(box);
        for (const [k, l] of ep.labels.entries()) {
            const target = labelFrames[k], b = el("button", (ep.time_origin ? "Δ " : "") +
                numberText(l.start_ms / 1000, 2) +
                "s  ·  " +
                l.label);
            b.disabled = target < 0;
            b.onclick = () => {
                stop();
                setFrame(target);
            };
            box.append(b, el("br"));
        }
        return;
    }
    try {
        gl = gl || new THREE.WebGLRenderer({ alpha: true, antialias: true });
    }
    catch (err) {
        target.append(el("div", "WebGL 사용 불가 · 신호 탭에서 좌표 확인", "blank"));
        return;
    }
    gl.domElement.style.display = "block";
    target.append(gl.domElement);
    gl.setPixelRatio(Math.min(2, devicePixelRatio));
    scene = new THREE.Scene();
    cam = new THREE.PerspectiveCamera(38, 1, 0.005, 200);
    cam.up.set(0, 0, 1);
    scene.add(new THREE.HemisphereLight(0xfaffff, 0x9cb1ca, 1.85));
    for (const [x, y, z, p] of [
        [3, -2, 5, 2.9],
        [-2, 4, 1, 1.6],
    ]) {
        let l = new THREE.DirectionalLight(0xffffff, p);
        l.position.set(x, y, z);
        scene.add(l);
    }
    world = lenses.length ? new THREE.Group() : scene;
    if (world !== scene)
        scene.add(world);
    world.name = paths.length ? $("sceneTitle").textContent : "카메라 시야";
    const bounds = new THREE.Box3();
    for (const { spec } of lenses) {
        for (const m of spec.poses || [])
            if (m)
                bounds.expandByPoint(new THREE.Vector3(m[3], m[7], m[11]));
    }
    paths.forEach(([name, vals], idx) => {
        const pts = vals.map((v) => validPoint(v) ? new THREE.Vector3(...v) : null), color = palette[idx % 4], segments = [];
        pts.forEach((p, k) => {
            if (!p)
                return;
            bounds.expandByPoint(p);
            if (k && pts[k - 1])
                segments.push(pts[k - 1], p);
        });
        let line = new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(segments), new THREE.LineBasicMaterial({ color, transparent: true, opacity: 0.78 }));
        world.add(line);
        let dot = new THREE.Mesh(new THREE.SphereGeometry(0.012, 16, 12), new THREE.MeshBasicMaterial({ color }));
        world.add(dot);
        dots.push([dot, pts]);
        let s = el("span", "● " + name + "  ");
        s.style.color = color;
        $("legend").append(s);
    });
    if (ep.cloud?.length) {
        const cloud = ep.cloud.map((v) => new THREE.Vector3(...v));
        const geometry = new THREE.BufferGeometry().setFromPoints(cloud);
        world.add(new THREE.Points(geometry, new THREE.PointsMaterial({
            size: 3,
            color: 0x88bfff,
            sizeAttenuation: false,
        })));
        // Follow the camera track even if a few distant landmarks dwarf it.
        if (bounds.isEmpty())
            bounds.setFromPoints(cloud);
        const entry = el("span", "● PLY " + cloud.length + " / " + ep.point_count);
        entry.style.color = "#88bfff";
        $("legend").append(entry);
        if (!paths.length)
            world.name = "포인트 클라우드";
    }
    viewFocus = bounds.getCenter(new THREE.Vector3());
    radius = Math.max(0.16, bounds.getSize(new THREE.Vector3()).length() * 0.6);
    let floor = bounds.min.z - 0.03;
    if (ep.family === "G1") {
        viewFocus.set(0, 0, -0.14);
        radius = 0.86;
        floor = -0.77;
    }
    if (ep.family === "UMI") {
        viewFocus.set(0.24, 0, 0.34);
        radius = 0.58;
        floor = 0;
    }
    if (lenses.length) {
        radius = Math.max(0.42, radius + 0.15);
        if (!Number.isFinite(floor))
            floor = -0.2;
    }
    if (ep.cloud?.length || ep.family === "Scene") {
        cam.far = Math.max(200, radius * 100);
        for (const [dot] of dots)
            dot.scale.setScalar(Math.max(1, radius * 0.55));
    }
    makeHands();
    worldRadius = radius;
    worldFocus = viewFocus;
    let g = new THREE.GridHelper(radius * 4, 24, 0x537080, 0x3d505c);
    g.position.copy(viewFocus);
    if (ep.family === "EgoDex")
        g.position.y = bounds.min.y - 0.03;
    else if (ep.family === "Mobile UMI")
        g.position.y = bounds.max.y + 0.03;
    else {
        g.rotation.x = Math.PI / 2;
        g.position.z = floor;
    }
    world.add(g);
    lensOptions();
}
function reset() {
    yaw = localLens ? -1.06 : -0.78;
    pitch = 0.35;
    zoom = 1;
    render();
}
function render() {
    if (!scene || !e)
        return;
    const ep = current();
    moveHands();
    drawLenses();
    let w = $("scene").clientWidth, h = $("scene").clientHeight;
    if (gl.domElement.width !== Math.floor(w * gl.getPixelRatio()) ||
        gl.domElement.height !== Math.floor(h * gl.getPixelRatio()))
        gl.setSize(w, h, false);
    if (!w || !h)
        return;
    cam.aspect = w / h;
    cam.updateProjectionMatrix();
    let d = (radius * 3.2 * zoom) / Math.min(cam.aspect, 1);
    const direction = new THREE.Vector3(Math.cos(yaw) * Math.cos(pitch), Math.sin(yaw) * Math.cos(pitch), Math.sin(pitch));
    cam.up.set(0, 0, 1);
    if (!localLens && ep.family === "EgoDex") {
        direction.set(direction.x, direction.z, -direction.y);
        cam.up.set(0, 1, 0);
    }
    if (!localLens && ep.family === "Mobile UMI") {
        direction.set(direction.x, -direction.z, direction.y);
        cam.up.set(0, -1, 0);
    }
    cam.position.copy(viewFocus).add(direction.multiplyScalar(d));
    cam.lookAt(viewFocus);
    for (const [m, v] of meshes) {
        m.matrix.set(...v[i], 0, 0, 0, 1);
        m.matrixWorldNeedsUpdate = true;
    }
    for (const [m, v] of dots) {
        const point = v[i];
        m.visible = !!point;
        if (point)
            m.position.copy(point);
    }
    gl.render(scene, cam);
}
function dims() {
    const ep = current();
    const a = ep.signals[$("channel").value];
    opts("dim", a ? a[0].map((v, k) => [k, "[" + k + "]"]) : []);
    plotData();
}
function numberText(value, digits) {
    if (value === null || !Number.isFinite(value))
        return "—";
    if (value !== 0 && Math.abs(value) < 10 ** -digits)
        return value.toExponential(4);
    return value.toFixed(digits);
}
function exactRows(key) {
    const ep = current();
    return Object.hasOwn(ep.exact_integers || {}, key)
        ? ep.exact_integers[key]
        : null;
}
function rowText(key, row, count) {
    const ep = current();
    const exact = exactRows(key);
    return exact
        ? exact[row].slice(0, count).join("  ")
        : ep.signals[key][row]
            .slice(0, count)
            .map((v) => numberText(v, 3))
            .join("  ");
}
let plotMin, plotMax, rangeText, exactColumn;
function plotData() {
    const ep = current();
    plotLayer = null;
    const key = $("channel").value, a = ep.signals[key], dim = +$("dim").value, exact = exactRows(key);
    plotMin = Infinity;
    plotMax = -Infinity;
    exactColumn = null;
    if (exact) {
        // Subtract the common origin before converting 64-bit values to canvas coordinates.
        exactColumn = exact.map((v) => v[dim]);
        const origin = BigInt(exactColumn[0]);
        let min = origin, max = origin;
        plots = exactColumn.map((text) => {
            const x = BigInt(text);
            if (x < min)
                min = x;
            if (x > max)
                max = x;
            return Number(x - origin);
        });
        plotMin = Number(min - origin);
        plotMax = Number(max - origin);
        rangeText = "MIN " + min + "   MAX " + max;
    }
    else {
        plots = a ? a.map((v) => v[dim]) : [];
        for (const v of plots)
            if (v !== null && Number.isFinite(v)) {
                plotMin = Math.min(plotMin, v);
                plotMax = Math.max(plotMax, v);
            }
        rangeText =
            "MIN " + numberText(plotMin, 4) + "   MAX " + numberText(plotMax, 4);
    }
}
// Only the playhead moves between samples. Rasterize each full-resolution trace
// once at the current size and discard it when the channel or axis changes.
let plotLayer = null, markerLayer = null;
function canvas(id) {
    const c = $(id), w = c.clientWidth, h = c.clientHeight;
    if (c.width !== w * 2 || c.height !== h * 2) {
        c.width = w * 2;
        c.height = h * 2;
    }
    const ctx = c.getContext("2d");
    ctx.setTransform(2, 0, 0, 2, 0, 0);
    ctx.clearRect(0, 0, w, h);
    return [ctx, w, h];
}
function paintLayer(target, layer, paint) {
    const { width, height } = target.canvas;
    if (!width || !height)
        return null;
    if (!layer || layer.width !== width || layer.height !== height) {
        layer = document.createElement("canvas");
        layer.width = width;
        layer.height = height;
        const context = layer.getContext("2d");
        context.scale(2, 2);
        paint(context);
    }
    target.drawImage(layer, 0, 0, width / 2, height / 2);
    return layer;
}
function graph() {
    const [s, w] = canvas("strip"), x = (k) => 2 + ((w - 4) * k) / Math.max(n - 1, 1);
    s.fillStyle = "#334049";
    s.fillRect(2, 9, w - 4, 11);
    s.fillStyle = "#3f967e";
    s.fillRect(2, 9, x(i) - 2, 11);
    markerLayer = paintLayer(s, markerLayer, (ctx) => {
        ctx.fillStyle = "#89aaf5";
        for (const k of labelFrames)
            if (k >= 0)
                ctx.fillRect(x(k), 4, 2, 19);
        ctx.fillStyle = "#ffb966";
        for (const k of issues)
            ctx.fillRect(x(k) - 1, 6, 3, 17);
    });
    const [c, W, H] = canvas("plot"), a = plots;
    if (!a.length) {
        $("value").textContent = "수치 채널 없음";
        $("readout").textContent = "영상과 구간 정보만 제공";
        return;
    }
    const lo = plotMin, hi = plotMax;
    if (!Number.isFinite(lo)) {
        $("value").textContent = "—";
        $("readout").textContent = "선택한 축에 유효한 값이 없습니다.";
        return;
    }
    const scale = Number.isFinite(hi - lo) ? 1 : 0.5;
    const px = (k) => 16 + ((W - 32) * k) / Math.max(n - 1, 1), py = (v) => H -
        12 -
        ((v * scale - lo * scale) / (hi * scale - lo * scale || 1)) * (H - 26);
    plotLayer = paintLayer(c, plotLayer, (ctx) => {
        ctx.strokeStyle = "#303c45";
        for (let k = 0; k <= 4; k++) {
            ctx.beginPath();
            ctx.moveTo(16, 12 + (k * (H - 24)) / 4);
            ctx.lineTo(W - 16, 12 + (k * (H - 24)) / 4);
            ctx.stroke();
        }
        ctx.strokeStyle = "#6be2bd";
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        let on = false;
        a.forEach((v, k) => {
            if (v === null) {
                on = false;
                return;
            }
            ctx[on ? "lineTo" : "moveTo"](px(k), py(v));
            on = true;
        });
        ctx.stroke();
        ctx.fillStyle = "#ffb966";
        for (const k of issues)
            if (Number.isFinite(a[k]))
                ctx.fillRect(px(k) - 1, py(a[k]) - 2, 4, 4);
    });
    c.fillStyle = "#e1f5ef";
    c.fillRect(px(i), 6, 1, H - 12);
    if (Number.isFinite(a[i])) {
        c.beginPath();
        c.arc(px(i), py(a[i]), 4, 0, Math.PI * 2);
        c.fill();
    }
    $("value").textContent = exactColumn ? exactColumn[i] : numberText(a[i], 5);
    $("readout").textContent =
        rangeText + "    ·    " + rowText($("channel").value, i, 8);
}
function rememberFrame() {
    if (location.pathname.endsWith("/workspace"))
        return;
    clearTimeout(timer);
    if (!e)
        return;
    const hash = "#" +
        encodeURIComponent(e.id) +
        "?frame=" +
        i +
        "&cam=" +
        encodeURIComponent($("camera").value);
    if (location.hash !== hash)
        history.replaceState(null, "", hash);
}
function setFrame(k, scrubbing = false) {
    if (!e || !Number.isFinite(k))
        return;
    const index = Math.max(0, Math.min(n - 1, Math.round(k)));
    requestPhotos(index);
    presentFrame(index, scrubbing);
}
function presentFrame(index, scrubbing) {
    if (!e)
        return;
    i = index;
    clearTimeout(timer);
    if (anim || scrubbing)
        timer = setTimeout(rememberFrame, 140);
    else
        rememberFrame();
    $("idx").value = $("range").value = String(i);
    $("time").textContent =
        e.clock === "index"
            ? "#" + i
            : (e.time_origin ? "Δ " : "") +
                numberText(e.t[i], 3) +
                " / " +
                numberText(e.t[n - 1], 2) +
                " s";
    $("time").title = e.time_origin ? "첫 행 기준 · " + e.time_origin + " s" : "";
    const ms = e.t[i] * 1000;
    let l = clockOK && e.clock !== "index"
        ? e.labels.find((x) => x.start_ms <= ms && x.end_ms > ms)
        : undefined;
    $("sub").textContent =
        [
            l?.label,
            ...e.checks.filter((x) => x.frames.includes(i)).map((x) => "⚠ " + x.key),
        ]
            .filter(Boolean)
            .join("  ·  ") || "Frame " + i + "   /   " + e.clock;
    const detail = document.getElementById("detail");
    if (detail && !e.labels.length)
        detail.innerText =
            Object.entries(e.signals)
                .slice(0, 8)
                .map(([k]) => k + "\n" + rowText(k, i, 6))
                .join("\n\n") || "연결된 상태 없음";
    if (location.pathname.endsWith("/workspace"))
        document.dispatchEvent(new Event("workspace-row"));
    render();
    graph();
}
function stop() {
    if (anim)
        rememberFrame();
    cancelAnimationFrame(anim);
    anim = 0;
    if (photos.job?.playback) {
        cancelPhotos();
        photos.want = i;
        $("cameraStatus").textContent = "";
    }
    queueLatest();
    $("play").textContent = "▶";
}
function play() {
    if (!e || !clockOK || n < 2 || $("drawer").open)
        return;
    if (anim)
        return stop();
    if (i === n - 1)
        setFrame(0);
    const ep = current();
    const timeAt = (row) => ep.clock === "index" ? row / 15 : ep.t[row];
    const tail = timeAt(n - 1) - timeAt(n - 2);
    let start = performance.now(), base = i;
    $("play").textContent = "Ⅱ";
    function step(now) {
        if (e !== ep)
            return stop();
        // Only advance the playhead once the image group is decoded. The clock
        // still selects the latest due row, skipping intermediate rows under load.
        if (!photos.job) {
            const elapsed = ((now - start) * Number($("speed").value)) / 1000;
            const due = (row) => timeAt(row) - timeAt(base);
            let k = i;
            if (i === n - 1) {
                if (!$("loop").checked)
                    return stop();
                if (elapsed >= due(n - 1) + tail) {
                    k = base = 0;
                    start = now;
                }
            }
            else {
                while (k < n - 1 && due(k + 1) <= elapsed)
                    k++;
            }
            if (k !== i) {
                if (photos.length)
                    requestPhotos(k, false, true);
                else
                    presentFrame(k, false);
            }
        }
        anim = requestAnimationFrame(step);
    }
    anim = requestAnimationFrame(step);
}
$("loop").checked = new URLSearchParams(location.search).get("loop") === "1";
$("play").onclick = play;
$("prev").onclick = () => {
    stop();
    setFrame(i - 1);
};
$("next").onclick = () => {
    stop();
    setFrame(i + 1);
};
$("idx").onchange = $("range").oninput = (ev) => {
    stop();
    setFrame(+ev.target.value, ev.type === "input");
};
$("range").onchange = rememberFrame;
$("jump").onclick = () => {
    stop();
    setFrame(issues.find((k) => k > i) ?? issues[0]);
};
$("camera").onchange = () => {
    if (e) {
        cameras();
        if (scene && lenses.length)
            lensOptions();
        setFrame(i);
    }
};
$("speed").onchange = () => {
    if (anim) {
        stop();
        play();
    }
};
$("channel").onchange = () => {
    dims();
    graph();
};
$("dim").onchange = () => {
    plotData();
    graph();
};
$("plot").onclick = (ev) => {
    stop();
    setFrame(((ev.offsetX - 16) / ($("plot").clientWidth - 32)) * (n - 1));
};
$("family").onchange = $("filter").oninput = list;
$("scene").onpointerdown = (ev) => {
    if (!scene)
        return;
    drag = [ev.clientX, ev.clientY];
    $("scene").setPointerCapture(ev.pointerId);
};
$("scene").onpointermove = (ev) => {
    if (drag) {
        yaw -= (ev.clientX - drag[0]) * 0.009;
        pitch = Math.min(1.48, Math.max(-1.48, pitch + (ev.clientY - drag[1]) * 0.009));
        drag = [ev.clientX, ev.clientY];
        render();
    }
};
$("scene").onlostpointercapture = () => (drag = null);
$("reset").onclick = reset;
$("scene").onwheel = (ev) => {
    if (scene) {
        ev.preventDefault();
        zoom = Math.min(5, Math.max(0.1, zoom * Math.exp(ev.deltaY * 0.001)));
        render();
    }
};
window.onresize = () => {
    if (e) {
        graph();
        render();
    }
};
document.onkeydown = (ev) => {
    if (document.querySelector("dialog[open]") ||
        ["INPUT", "SELECT"].includes(ev.target.tagName))
        return;
    let b = { Space: "play", ArrowLeft: "prev", ArrowRight: "next" }[ev.code];
    if (b) {
        ev.preventDefault();
        $(b).click();
    }
};
$("save").onclick = () => {
    if (!e)
        return;
    let a = el("a");
    a.href = URL.createObjectURL(new Blob([
        JSON.stringify({ episode: e.id, clock: e.clock, checks: e.checks }, null, 2),
    ], { type: "application/json" }));
    a.download = e.id + ".json";
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 500);
};
function sourceInfo(items) {
    $("sourceInfo").hidden = !items.length;
    $("sourceSummary").textContent = "등록 상태 · " + items.length + "건 확인";
    const names = {
        unavailable: "접근 불가",
        inconsistent: "목록 불일치",
        partial: "일부만 사용 가능",
    };
    $("sourceStatus").replaceChildren(...items.map((item) => {
        const count = item.declared != null
            ? item.episodes + " / " + item.declared + "편"
            : item.episodes + "편";
        const types = {
            file: "단일 데이터",
            folder: "일반 폴더",
            lerobot: "LeRobot",
        };
        const details = [];
        if (item.expected_kind)
            details.push("형식 변경 · " + types[item.expected_kind] + " → " + types[item.kind]);
        if (item.conflicts)
            details.push("ID 충돌 " + item.conflicts + "건");
        if (item.missing)
            details.push("등록 파일 누락 " + item.missing + "건");
        if (item.not_local)
            details.push("로컬에 없는 시연 " + item.not_local + "편");
        const line = el("p");
        line.append(el("b", item.name), el("br"), document.createTextNode((names[item.status] || item.status) + " · " + count));
        if (details.length)
            line.append(el("br"), document.createTextNode(details.join(" · ")));
        return line;
    }));
}
function recovery(title, guide, reason = "", fresh = false) {
    document.querySelector("aside").classList.add("empty");
    $("recovery").querySelector("code").textContent = fresh
        ? "robotctl add sample /path/to/data"
        : "robotctl sources";
    document.querySelector("main").classList.add("loading");
    $("title").textContent = title;
    $("error").textContent = reason;
    $("guide").textContent = guide;
    $("recovery").hidden = false;
}
$("reloadCatalog").onclick = () => location.reload();
$("clearFilters").onclick = () => {
    $("family").value = $("filter").value = "";
    list();
    $("filter").focus();
};
$("save").disabled = $("near").disabled = true;
if (!location.pathname.endsWith("/workspace")) {
    Dock.standalone();
    get("catalog?details=1")
        .then(({ episodes: rows, sources }) => {
        catalog = rows;
        sourceInfo(sources);
        opts("family", [
            ["", "전체 데이터셋"],
            ...Array.from(new Set(rows.map((x) => x.family)), (f) => [
                f,
                f + "  ·  " + rows.filter((x) => x.family === f).length,
            ]),
        ]);
        list();
        if (!rows.length) {
            recovery("열 수 있는 시연이 없습니다", sources.length
                ? "등록 상태를 확인하고 경로를 복구한 다음 목록을 다시 읽으세요."
                : "터미널에서 데이터 경로를 등록한 다음 목록을 다시 읽으세요.", "", !sources.length);
            return;
        }
        const [slug, args] = location.hash.slice(1).split("?"), params = new URLSearchParams(args);
        let id = slug;
        try {
            id = decodeURIComponent(slug);
        }
        catch { }
        if (id && !rows.some((x) => x.id === id)) {
            document.querySelector("main").classList.add("loading");
            $("error").textContent =
                "등록되지 않은 에피소드입니다. 목록에서 다시 선택하세요.";
            $("title").textContent = id;
            return;
        }
        choose(id || rows[0].id, params.has("frame") ? Number(params.get("frame").trim() || NaN) : null, params.get("cam"));
    })
        .catch((err) => recovery("시연 목록을 읽지 못했습니다", "터미널에서 등록 오류를 확인하고 수정한 다음 목록을 다시 읽으세요.", String(err)));
}
