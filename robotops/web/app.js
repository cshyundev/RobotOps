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
async function get(path, signal) {
    const r = await fetch(path, { signal }), j = await r.json();
    signal?.throwIfAborted();
    if (!r.ok)
        throw Error(diagnostic(j.error || String(r.status)));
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
const styleScene = [];
function upAxis(family, panel = "scene") {
    const preference = Components.get(panel, "world").up ?? appearance.up;
    if (preference !== "auto")
        return preference;
    return family === "EgoDex" ? "y" : family === "Mobile UMI" ? "down" : "z";
}
const lineColor = (key, panel = "scene") => (panel === "scene" ? Live.color(key) : undefined) ??
    (appearance.line === "auto" ? pathColor(key) : appearance.line);
const markerColor = (key, panel = "scene") => (panel === "scene" ? Live.color(key) : undefined) ??
    (appearance.point === "auto" ? pathColor(key) : appearance.point);
function restyleScene() {
    if (!e)
        return;
    redrawProjections();
    render();
}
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
async function choose(id, at = null, camName = null, reference = null, signal) {
    if (Live.direct)
        Live.detach();
    const tag = ++request;
    stop(false);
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
    $("title").textContent = ui("Loading…");
    try {
        const path = uri("episode", id) + (reference ? "&" + query(reference) : "");
        let obj = await get(path, signal);
        if (tag !== request)
            return;
        if (at === null && obj.workspace) {
            const row = obj.workspace.viewport?.row ?? 0;
            at =
                Number.isSafeInteger(row) && row >= 0 && row < obj.t.length ? row : 0;
        }
        if (at !== null &&
            (!Number.isSafeInteger(at) || at < 0 || at >= obj.t.length))
            throw Error(ui("This row is outside the recording. Select the recording again."));
        if (camName && camName !== "*" && !obj.cameras.includes(camName))
            throw Error(ui("This camera is unavailable. Select the recording again."));
        if (obj.audit_warning)
            $("error").textContent = obj.audit_warning;
        e = obj;
        Images.load(obj);
        Components.load(obj);
        n = e.t.length;
        i = 0;
        $("region").hidden = !e.cameras.length;
        clockOK = obj.t.every((v, k) => v !== null && Number.isFinite(v) && (!k || v > obj.t[k - 1]));
        labelFrames = e.labels.map((l) => labelFrame(l.start_ms));
        $("play").disabled = !clockOK || n < 2;
        $("play").title = clockOK
            ? ui("Play or pause")
            : ui("Invalid timestamps. Step through individual rows.");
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
        $("jump").hidden = $("jump").disabled = !issues.length;
        $("play").closest(".deck").hidden = n < 2;
        $("camera").hidden = e.cameras.length < 2;
        opts("camera", [
            ...(e.cameras.length > 1 ? [["*", ui("All cameras")]] : []),
            ...e.cameras.map((x) => [x, x]),
        ]);
        if (camName && e.cameras.includes(camName))
            $("camera").value = camName;
        let groups = Object.keys(e.signals), pref = [
            "speed_limit_ratio",
            "arm_speed_limit_ratio",
            "reward",
            "leftHand_confidence",
            "hand_action",
            "observation.state",
            "action",
            "clock_delta_ms",
        ];
        groups.sort((x, y) => (pref.indexOf(x) + 1 || 99) - (pref.indexOf(y) + 1 || 99));
        Signals.load(groups);
        checklist();
        cameras();
        sceneInit();
        Dock.recordingChanged?.(e);
        setFrame(at !== null && Number.isFinite(at)
            ? at
            : (issues[0] ?? Math.floor(n * 0.35)));
        if (e.robot && (scene || e.calibration.items.length)) {
            const d = await get(uri("mesh", id) + "&rev=" + e.revision, signal);
            if (tag !== request)
                return;
            rig = d;
            redrawProjections();
            if (!scene)
                return;
            if (d.warnings?.length || !d.parts.length) {
                const msg = d.warnings?.length
                    ? ui("Could not display ") +
                        d.warnings.length +
                        ui(" robot meshes. ") +
                        d.warnings.slice(0, 3).join(" / ")
                    : ui("No visual geometry in the URDF.");
                $("error").textContent = [$("error").textContent, msg]
                    .filter(Boolean)
                    .join("　");
                world.name = d.parts.length
                    ? ui("Robot pose · Missing geometry")
                    : ui("3D paths · No geometry");
                if (!localLens)
                    $("sceneTitle").textContent = world.name;
            }
            const robot = new THREE.Group();
            world.add(robot);
            styleScene.push((panel) => {
                robot.visible =
                    Components.get(panel, "layer", "robot").visible !== false;
            });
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
                robot.add(m);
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
                $("crumb").textContent = ui("Load failed");
                $("facts").replaceChildren();
            }
        }
    }
    finally {
        if (tag === request && e && Live.direct)
            Live.attach(Live.direct);
    }
}
function cameras() {
    const ep = current();
    cancelPhotos();
    const names = ep.cameras.filter(Images.primary);
    $("cameraStatus").textContent = "";
    delete $("photos").dataset.frame;
    $("photos").className = "screen" + (names.length > 1 ? " multi" : "");
    $("photos").replaceChildren();
    const count = names.length +
        Number(Derived.side() && names.includes(Derived.layer().info.camera));
    const cols = Math.min(4, Math.ceil(Math.sqrt(count)) || 1);
    const style = $("photos").style;
    style.setProperty("--cameraCols", String(cols));
    style.setProperty("--cameraRows", String(Math.ceil(count / cols)));
    const compactCols = count === 2 ? 1 : 2;
    style.setProperty("--compactCols", String(compactCols));
    style.setProperty("--compactRows", String(Math.ceil(count / compactCols)));
    photos = Images.names().map((name) => {
        let box = el("div"), im = el("img"), lab = el("span", name);
        const canvas = el("canvas", undefined, "reproject");
        canvas.hidden = true;
        if (ep.streams?.some((s) => s.name === name && s.type === "mask"))
            box.style.imageRendering = "pixelated";
        if (canOverlay(ep, name))
            Components.selectable(lab, { panel: "image", kind: "camera", name });
        box.append(im, canvas, lab);
        if (Images.primary(name))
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
        $("photos").textContent = ui("No cameras");
    Derived.mount();
}
function abortRow(job) {
    if (!job)
        return;
    job.aborted = true;
    clearTimeout(job.replace);
    clearTimeout(job.slow);
    for (const cancel of job.cancel)
        cancel();
}
function cancelAhead() {
    abortRow(photos.ahead);
    photos.ahead = undefined;
}
function cancelPhotos() {
    cancelAhead();
    const job = photos.job;
    if (job) {
        photos.job = null;
        abortRow(job);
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
function cameraImage(p, job, retry, blob) {
    return new Promise((resolve) => {
        const img = new Image();
        const objectUrl = blob && URL.createObjectURL(blob);
        img.alt = p.name + " · " + job.index;
        let done = false;
        function finish(ok) {
            if (done)
                return;
            done = true;
            clearTimeout(timeout);
            img.onload = img.onerror = null;
            if (objectUrl)
                URL.revokeObjectURL(objectUrl);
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
            objectUrl ??
                uri("frame", p.id) +
                    "&rev=" +
                    p.revision +
                    (job.playback ? "&preview=1" : "") +
                    retry +
                    "&cam=" +
                    encodeURIComponent(p.name) +
                    "&i=" +
                    job.index;
    });
}
async function loadRow(group, job, retry) {
    const single = () => Promise.all(group.map((p) => cameraImage(p, job, retry)));
    if (!e?.frame_batch || group.length < 2 || group.length > 8)
        return single();
    const controller = new AbortController();
    job.cancel.push(() => controller.abort());
    const timer = window.setTimeout(() => controller.abort(), 15000);
    const params = query({
        i: job.index,
        rev: group[0].revision,
        preview: Number(job.playback),
    });
    for (const p of group)
        params.append("cam", p.name);
    try {
        const response = await fetch(uri("frames", group[0].id) + "&" + params + retry, { signal: controller.signal });
        if (!response.ok)
            throw Error(String(response.status));
        const data = await response.arrayBuffer();
        if (job.aborted)
            return [];
        const view = new DataView(data);
        let start = 4 * group.length;
        const blobs = group.map((_, k) => {
            const stop = start + view.getUint32(4 * k);
            if (stop > data.byteLength || stop === start)
                throw Error("Incomplete camera batch");
            const bytes = new Uint8Array(data, start, stop - start);
            start = stop;
            return new Blob([bytes], {
                type: bytes[0] === 137 ? "image/png" : "image/jpeg",
            });
        });
        if (start !== data.byteLength)
            throw Error("Unexpected camera bytes");
        return Promise.all(group.map((p, k) => cameraImage(p, job, retry, blobs[k])));
    }
    catch {
        // Isolate a failed camera on explicit seeks. Never retry a cancelled scrub.
        if (job.aborted)
            return [];
        if (job.playback || controller.signal.aborted)
            return group.map(() => null);
        return single();
    }
    finally {
        clearTimeout(timer);
    }
}
function prefetchRow(index) {
    if (!photos.length || photos.job || photos.ahead || document.hidden)
        return;
    const job = { index, playback: true, cancel: [] };
    photos.ahead = job;
    job.images = loadRow(photos, job, "");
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
    const ready = playback && group.ahead?.index === index ? group.ahead : undefined;
    if (ready)
        group.ahead = undefined;
    cancelPhotos();
    const job = ready ?? { index, playback, cancel: [] };
    group.job = job;
    const retry = replace ? "&retry=" + ++photoBatch : "";
    job.slow = setTimeout(() => {
        if (photos === group && group.job === job) {
            $("retryFrame").hidden = false;
            $("cameraStatus").textContent = ui("Row ") + index + ui(" loading");
        }
    }, 1500);
    // Only complete camera groups can replace the currently visible row.
    Promise.all([
        job.images ?? loadRow(group, job, retry),
        Derived.prepare(job),
    ]).then(([images, derived]) => {
        if (photos !== group || group.job !== job)
            return;
        clearTimeout(job.replace);
        clearTimeout(job.slow);
        group.job = null;
        if (group.want === index) {
            const missing = images.filter((x) => !x).length;
            if (missing && job.playback) {
                // Don't place a stale image under another row's pose or label.
                stop(false);
                $("cameraStatus").textContent =
                    ui("Row ") + index + ui(" failed to load");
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
                            p.name + "  ·  " + (images[k] ? "" : ui("Load failed · ")) + index;
            });
            redrawProjections();
            group.preview = job.playback;
            $("photos").dataset.frame = String(index);
            Derived.paint(index, derived, !!missing);
            $("cameraStatus").textContent = missing ? missing + ui(" failed") : "";
            $("cameraStatus").title = missing
                ? ui("Refresh if the source has changed.")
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
        s.append(el("small", diagnostic(c.note)));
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
    $("lensWarning").textContent = notes.map(lensDiagnostic).join(" · ");
}
function lensOptions() {
    const ep = current();
    const names = new Set(photos.filter((p) => Images.primary(p.name)).map((p) => p.name));
    const active = lenses.filter((l) => names.has(l.spec.name));
    const spaces = [];
    const located = active.some((l) => l.spec.poses);
    if (ep.robot || dots.length || located || drawStreams)
        spaces.push(["world", ui("World · Overview")]);
    if (located)
        spaces.push(["follow", ui("World · Follow camera")]);
    for (const l of active)
        spaces.push([String(l.index), ui("Camera · ") + l.spec.name]);
    const previous = $("lensSpace").value;
    opts("lensSpace", spaces);
    if (active.length && !located && !drawStreams)
        $("lensSpace").value = String(active[0].index);
    else if (located && previous === "follow")
        $("lensSpace").value = "follow";
    else if (located && worldRadius > 1 && !previous && !drawStreams)
        $("lensSpace").value = "follow";
    $("lensBar").hidden = !active.length;
    $("lensSpace").disabled = spaces.length < 2;
    const notes = [...(ep.calibration?.warnings || [])];
    if (photos.some((p) => !active.some((l) => l.spec.name === p.name) &&
        !ep.streams?.some((s) => s.name === p.name && !["image", "video"].includes(s.type))) &&
        lenses.length)
        notes.push(ui("Cameras without calibration are omitted."));
    warnLens(notes);
    setSpace();
}
function setSpace() {
    localLens = lenses.find((l) => String(l.index) === $("lensSpace").value);
    world.visible = !localLens;
    $("legend").hidden = !!localLens;
    $("sceneTitle").textContent = localLens ? ui("Camera space") : world.name;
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
function lensMode(panel, name) {
    return (Components.get(panel, "camera", name).mode ??
        (panel !== "scene" ? "image" : $("lensMode").value));
}
function drawLenses(panel) {
    if (!lenses.length || !scene)
        return;
    const secondary = panel !== "scene", local = secondary ? null : localLens;
    const texts = [], unplaced = [];
    const follow = !secondary && $("lensSpace").value === "follow";
    const viewBounds = local || follow ? new THREE.Box3() : null;
    if (!secondary) {
        $("lensMeters").textContent = $("lensDepth").value + " cm";
        $("lensDepth").disabled = $("lensMode").value === "off";
    }
    for (const l of lenses) {
        const spec = l.spec, p = photos.find((p) => p.name === spec.name);
        const style = Components.get(panel, "camera", spec.name);
        const mode = lensMode(panel, spec.name);
        const depth = (style.depth ?? (secondary ? 35 : +$("lensDepth").value)) / 100;
        if (l.obj)
            l.obj.group.visible = false;
        if (!p ||
            (!secondary && !Images.primary(spec.name)) ||
            mode === "off" ||
            (local && l !== local))
            continue;
        const pose = local ? Frustum.localMatrix : Frustum.at(spec.poses, i);
        const K = Frustum.at(spec.K, i);
        if (!local && !spec.poses) {
            unplaced.push(spec.name);
            continue;
        }
        const title = (photos.length > 1 ? spec.name + " · " : "") + Frustum.label(spec);
        if (!pose || (!K && spec.K)) {
            texts.push([title + ui(" · No calibration for this row"), "#ffc17c"]);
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
        image.material.opacity = !local && photos.length > 1 ? 0.43 : 0.72;
        group.visible = true;
        image.userData.component = { kind: "camera", name: spec.name };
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
                (local && !spec.poses ? ui(" · No world pose") : "") +
                (mode === "image" && !matched
                    ? p.frame === i
                        ? ui(" · No image")
                        : ui(" · Waiting for image")
                    : ""),
            l.color,
        ]);
    }
    if (secondary)
        return;
    if (unplaced.length)
        texts.push([
            ui("Missing poses · ") +
                unplaced.length +
                ui(" cameras · Select camera space"),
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
        lines.userData.component = { kind: "hand", name: hand.root };
        const points = new THREE.Points(geometry, new THREE.PointsMaterial({ sizeAttenuation: false }));
        points.frustumCulled = false;
        world.add(points);
        const label = el("span", "● " + hand.root + " · " + ui("Points") + "  ");
        Components.selectable(label, {
            panel: "scene",
            kind: "hand",
            name: hand.root,
        });
        $("legend").append(label);
        styleScene.push((panel) => {
            const style = Components.get(panel, "hand", hand.root);
            points.visible = lines.visible =
                (panel !== "scene" || Live.visible(hand.root)) &&
                    style.visible !== false;
            lines.material.color.set(Components.color(style.color, lineColor(hand.root, panel)));
            points.material.color.set(Components.color(style.point, markerColor(hand.root, panel)));
            points.material.size = style.size ?? (6 * appearance.markers) / 100;
            if (panel === "scene")
                label.style.color = "#" + lines.material.color.getHexString();
        });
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
function drawProjection(photo, lens, panel = "image") {
    const ep = current();
    const projectionStyle = Components.get(panel, "camera", photo.name);
    const { canvas, im, frame } = photo;
    canvas.hidden = true;
    delete canvas.dataset.frame;
    if (frame === undefined)
        return "";
    if (!im.naturalWidth)
        return ui("No image");
    const w = im.naturalWidth, h = im.naturalHeight;
    if (canvas.width !== w)
        canvas.width = w;
    if (canvas.height !== h)
        canvas.height = h;
    canvas.getContext("2d").clearRect(0, 0, w, h);
    const ctx = canvas.getContext("2d"), scale = Math.max(0.6, Math.min(w, h) / 440);
    ctx.lineCap = ctx.lineJoin = "round";
    let count = Streams.boxes(ep.streams || [], photo.name, frame, ctx, scale);
    function show() {
        canvas.hidden = false;
        canvas.dataset.frame = String(frame);
    }
    if (count)
        show();
    if (!lens)
        return count ||
            ep.streams?.some((s) => s.name === photo.name && !["image", "video"].includes(s.type))
            ? ""
            : ui("No calibration");
    if (!lens.poses)
        return count ? "" : ui("No pose");
    const cameraView = Projection.camera(lens, frame);
    if (!cameraView)
        return count ? "" : ui("No calibration at this row");
    show();
    const view = cameraView;
    for (const s of ep.streams || []) {
        if (!Streams.projectable(s) ||
            (s.type === "skeleton" &&
                !(projectionStyle.skeleton ?? $("skeletonOn").checked)))
            continue;
        stroke(Streams.segments(s, frame), s.type === "bbox3d" ? "#ffbb61" : "#63ecca", 1.9, 0.95);
    }
    function point(p, color, r, weak = false) {
        const uv = view.point(p);
        if (!Projection.inside(uv))
            return;
        const x = uv[0] * w, y = uv[1] * h;
        ctx.beginPath();
        ctx.arc(x, y, (r * scale * appearance.markers) / 100, 0, 2 * Math.PI);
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
    const paths = Object.entries(ep.paths).filter(([name, pts]) => Live.visible(name) &&
        pts.length === n &&
        !(name === "camera" && lens.name === "ego"));
    const span = projectionStyle.trail ?? $("trail").value;
    if (span !== "0") {
        const start = span === "all" ? 0 : Math.max(0, frame - Number(span) + 1), end = span === "all" ? n - 1 : frame;
        for (const [name, pts] of paths) {
            const pairs = [];
            for (let k = start + 1; k <= end; k++)
                pairs.push([pts[k - 1], pts[k]]);
            stroke(pairs, lineColor(name), 2.5, 0.85);
        }
    }
    if (projectionStyle.skeleton ?? $("skeletonOn").checked) {
        for (const hand of ep.hands) {
            if (!Live.visible(hand.root))
                continue;
            const color = lineColor(hand.root), joint = (key) => handJoint(hand, key, frame);
            stroke(hand.edges.map(([a, b]) => [joint(a), joint(b)]), color, 1.65, 0.94);
            for (const key of Object.keys(hand.points))
                point(joint(key), markerColor(hand.root), 2.35);
        }
        if (rig) {
            const joints = new Map();
            for (const [name, rows] of Object.entries(rig.matrix)) {
                const m = rows[frame];
                if (m)
                    joints.set(name, [m[3], m[7], m[11]]);
            }
            stroke(rig.edges.map(([a, b]) => [joints.get(a), joints.get(b)]), appearance.line === "auto" ? "#8fdcff" : appearance.line, 2.1, 0.95);
            for (const p of joints.values())
                point(p, appearance.point === "auto" ? "#d2f4ff" : appearance.point, 3.3);
        }
    }
    for (const [name, pts] of paths) {
        const confidence = ep.signals[name + "_confidence"]?.[frame]?.[0];
        point(pts[frame], markerColor(name), 5, confidence !== undefined && !(confidence !== null && confidence >= 0.7));
    }
    return count ? "" : ui("No projected points in view");
}
function canOverlay(ep, name) {
    return !!(ep.streams?.some((s) => s.type === "bbox2d" && s.camera === name) ||
        (ep.calibration.items.some((c) => c.name === name) &&
            (ep.robot ||
                Object.keys(ep.paths).length ||
                ep.streams?.some(Streams.projectable))));
}
function redrawProjections() {
    if (!e)
        return;
    Images.draw();
    const items = e.calibration.items;
    const hasPoints = !!(e.robot || Object.keys(e.paths).length);
    const show = (items.length && (hasPoints || e.streams?.some(Streams.projectable))) ||
        e.streams?.some((s) => s.type === "bbox2d");
    $("projectionBar").hidden = !show;
    const enabled = show &&
        photos.some((p) => Components.get("image", "camera", p.name).overlay ??
            $("overlayOn").checked);
    $("skeletonOn").disabled =
        !enabled ||
            !(e.robot ||
                e.hands.length ||
                e.streams?.some((s) => s.type === "skeleton"));
    $("trail").disabled = !enabled;
    const skipped = [];
    for (const p of photos) {
        if (!Images.primary(p.name))
            continue;
        const active = enabled &&
            (Components.get("image", "camera", p.name).overlay ??
                $("overlayOn").checked);
        const reason = active
            ? drawProjection(p, items.find((c) => c.name === p.name))
            : "";
        if (!active) {
            p.canvas.hidden = true;
            delete p.canvas.dataset.frame;
        }
        p.lab.textContent = p.caption + (reason ? " · " + reason : "");
        p.lab.title =
            !show && hasPoints
                ? ui("Reprojection requires camera calibration.")
                : p.lab.textContent;
        if (reason)
            skipped.push(reason);
    }
    $("projectStatus").textContent = !enabled
        ? ""
        : skipped.length
            ? (photos.length > 1 ? skipped.length + ui(" cameras · ") : "") +
                [...new Set(skipped)].join(" / ")
            : "";
}
for (const id of ["overlayOn", "skeletonOn", "trail"])
    $(id).onchange = redrawProjections;
let drawStreams;
// Detach session data but retain the WebGL renderer and its context.
function leaveRecording() {
    Live.detach();
    ++request;
    stop(false);
    clearTimeout(timer);
    cancelPhotos();
    e = null;
    photos = [];
    n = i = 0;
    clockOK = false;
    issues = [];
    plots = [];
    labelFrames = [];
    rig = null;
    handLines = [];
    markerLayer = null;
    drawStreams = undefined;
    secondaryDrag = null;
    styleScene.length = 0;
    lenses = [];
    localLens = null;
    meshes = [];
    dots = [];
    if (scene) {
        Frustum.dispose(scene);
        if (world !== scene)
            world.clear();
        scene.clear();
        scene = null;
        gl.renderLists.dispose();
        gl.domElement.style.display = "none";
    }
    $("photos").replaceChildren();
    delete $("photos").dataset.frame;
    $("cameraStatus").textContent = "";
    $("error").textContent = "";
}
function sceneInit() {
    drawStreams = undefined;
    const ep = current();
    secondaryDrag = null;
    styleScene.length = 0;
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
        ? ui("Robot pose · URDF")
        : paths.length
            ? ui("3D paths")
            : ep.labels.length
                ? ui("Task intervals")
                : ui("State and action");
    const spatial = ep.streams?.some(Streams.spatial);
    if (spatial)
        $("sceneTitle").textContent = ui("3D scene");
    if (!paths.length && !lenses.length && !ep.cloud?.length && !spatial) {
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
        target.append(el("div", ui("WebGL unavailable. See Signals for coordinates."), "blank"));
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
    world.name =
        spatial || paths.length
            ? $("sceneTitle").textContent
            : ui("Camera frustum");
    const bounds = new THREE.Box3();
    for (const { spec } of lenses) {
        for (const m of spec.poses || [])
            if (m)
                bounds.expandByPoint(new THREE.Vector3(m[3], m[7], m[11]));
    }
    paths.forEach(([name, vals]) => {
        const pts = vals.map((v) => validPoint(v) ? new THREE.Vector3(...v) : null), color = pathColor(name), segments = [];
        const ends = [], through = new Uint32Array(pts.length);
        pts.forEach((p, k) => {
            through[k] = ends.length;
            if (!p)
                return;
            bounds.expandByPoint(p);
            if (k && pts[k - 1]) {
                segments.push(pts[k - 1], p);
                ends.push(k);
                through[k] = ends.length;
            }
        });
        const { strip, uniforms, geo } = pathStrip(segments, ends);
        strip.name = name;
        strip.userData.path = name;
        world.add(strip);
        let dot = new THREE.Mesh(new THREE.SphereGeometry(0.012, 16, 12), new THREE.MeshBasicMaterial({ color }));
        dot.userData.component = { kind: "path", name };
        world.add(dot);
        dots.push([dot, pts, name]);
        let s = el("span", "● " + name + "  ");
        Components.selectable(s, { panel: "scene", kind: "path", name });
        styleScene.push((panel) => {
            const style = Components.get(panel, "path", name);
            const trail = style.trail ?? "all";
            strip.visible =
                (panel !== "scene" || Live.visible(name)) &&
                    style.visible !== false &&
                    trail !== "0" &&
                    ends.length > 0;
            geo.instanceCount = trail === "all" ? ends.length : through[i];
            uniforms.offset.value =
                trail === "all" ? 0 : Math.max(0, i - Number(trail) + 1);
            uniforms.thickness.value = style.width ?? 1;
            uniforms.tint.value.set(Components.color(style.color, lineColor(name, panel)));
            dot.material.color.set(Components.color(style.point, markerColor(name, panel)));
            dot.scale.setScalar((ep.cloud?.length || ep.family === "Scene"
                ? Math.max(1, worldRadius * 0.55)
                : 1) *
                (style.size != null ? style.size / 6 : appearance.markers / 100));
            if (panel === "scene")
                s.style.color = "#" + uniforms.tint.value.getHexString();
        });
        $("legend").append(s);
    });
    if (ep.cloud?.length) {
        const fit = bounds.isEmpty();
        let start = 0;
        for (const part of Components.clouds(ep)) {
            const cloud = ep.cloud
                .slice(start, start + part.count)
                .map((v) => new THREE.Vector3(...v));
            start += part.count;
            const geometry = new THREE.BufferGeometry().setFromPoints(cloud);
            const entry = el("span", "● " + part.name + " · " + part.count + "  ");
            addCloud(world, geometry, part.name, entry);
            if (fit)
                bounds.union(new THREE.Box3().setFromPoints(cloud));
            $("legend").append(entry);
        }
        if (!paths.length)
            world.name = ui("Point cloud");
    }
    if (spatial)
        drawStreams = Streams.attach(ep.streams, world, bounds);
    if (bounds.isEmpty())
        bounds.expandByPoint(new THREE.Vector3());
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
    if (spatial || ep.cloud?.length || ep.family === "Scene") {
        cam.far = Math.max(200, radius * 100);
    }
    makeHands();
    worldRadius = radius;
    worldFocus = viewFocus;
    let g = new THREE.GridHelper(radius * 4, 24, 0x537080, 0x3d505c);
    const axes = new THREE.AxesHelper(radius * 0.38);
    axes.position.copy(worldFocus);
    world.add(g, axes);
    styleScene.push((panel) => {
        const props = Components.get(panel, "world");
        axes.visible = props.axes ?? appearance.axes;
        axes.position.copy(worldFocus);
        if (props.origin === "zero")
            axes.position.set(0, 0, 0);
        g.visible = props.grid ?? appearance.grid;
        g.position.copy(worldFocus);
        const up = upAxis(ep.family, panel);
        g.rotation.x = up === "z" ? Math.PI / 2 : 0;
        if (up === "z")
            g.position.z = floor;
        else if (!bounds.isEmpty())
            g.position.y = up === "y" ? bounds.min.y - 0.03 : bounds.max.y + 0.03;
    });
    lensOptions();
}
function reset() {
    yaw = localLens ? -1.06 : -0.78;
    pitch = 0.35;
    zoom = 1;
    render();
}
// Each pass has its own canvas, projection, orbit and component bindings.
// Geometry, decoded frames, overlays and the timeline share the source.
const sceneCameras = new WeakMap();
const viewportSize = new THREE.Vector2();
let secondaryDrag = null;
// Picking happens only on clicks. Use a CPU line proxy for the extruded path,
// sharing its endpoint buffer so no second set of positions stays allocated.
function pickLayer(screen, panel) {
    let start;
    screen.addEventListener("pointerdown", (ev) => {
        start = [ev.clientX, ev.clientY];
    });
    screen.addEventListener("click", (ev) => {
        if (!start ||
            !scene ||
            Math.hypot(ev.clientX - start[0], ev.clientY - start[1]) > 4)
            return;
        start = undefined;
        const secondary = panel !== "scene", camera = secondary ? sceneCameras.get(screen) : cam;
        const rect = screen.getBoundingClientRect(), ray = new THREE.Raycaster();
        if (secondary)
            drawScene(panel, screen, gl, camera);
        let hit;
        let distance = Infinity;
        try {
            ray.setFromCamera(new THREE.Vector2((2 * (ev.clientX - rect.left)) / rect.width - 1, 1 - (2 * (ev.clientY - rect.top)) / rect.height), camera);
            const tolerance = (9 *
                camera.position.distanceTo(secondary ? worldFocus : viewFocus) *
                Math.tan((camera.fov * Math.PI) / 360)) /
                rect.height;
            ray.params.Points.threshold = ray.params.Line.threshold = tolerance;
            scene.traverseVisible((obj) => {
                let candidate = obj.userData.component;
                let test = obj;
                if (obj instanceof THREE.Mesh && obj.userData.path) {
                    const geo = obj.geometry;
                    const offset = obj.material.uniforms.offset.value;
                    const rows = geo.getAttribute("rowEnd");
                    let begin = 0;
                    while (begin < geo.instanceCount && rows.getX(begin) <= offset)
                        begin++;
                    if (begin === geo.instanceCount)
                        return;
                    const buf = geo.getAttribute("startPoint").array;
                    const lines = new THREE.BufferGeometry();
                    lines.setAttribute("position", new THREE.BufferAttribute(buf, 3));
                    lines.setDrawRange(2 * begin, 2 * (geo.instanceCount - begin));
                    test = new THREE.LineSegments(lines);
                    candidate = { panel, kind: "path", name: obj.userData.path };
                }
                if (!candidate)
                    return;
                const nearest = ray.intersectObject(test, false)[0];
                if (nearest && nearest.distance < distance) {
                    distance = nearest.distance;
                    hit = { ...candidate, panel };
                }
            });
        }
        finally {
            if (secondary)
                render();
        }
        if (hit) {
            ev.stopPropagation();
            Preferences.select(hit);
        }
    });
}
function secondaryPanel(id) {
    const panel = el("section", undefined, "panel"), screen = el("div", undefined, "screen");
    screen.id = id;
    screen.classList.add("scene-screen");
    screen.append(el("canvas"));
    pickLayer(screen, id);
    const bar = el("div", undefined, "bar"), reset = el("button", ui("Reset view"));
    bar.append(el("span", "", "space"), reset);
    panel.append(bar, screen);
    const orbit = () => Components.get(id, "world");
    function move(values) {
        Components.patch([{ panel: id, kind: "world", ...values }]);
        render();
    }
    reset.onclick = () => {
        move({ yaw: -0.78, pitch: 0.35, zoom: 1 });
        Components.save();
    };
    let rotated = false;
    screen.onpointerdown = (event) => {
        rotated = false;
        secondaryDrag = [event.clientX, event.clientY];
        screen.setPointerCapture(event.pointerId);
    };
    screen.onpointermove = (event) => {
        if (!secondaryDrag ||
            (event.clientX === secondaryDrag[0] && event.clientY === secondaryDrag[1]))
            return;
        rotated = true;
        const v = orbit();
        move({
            yaw: ((v.yaw ?? -0.78) - (event.clientX - secondaryDrag[0]) * 0.009) %
                (2 * Math.PI),
            pitch: Math.min(1.48, Math.max(-1.48, (v.pitch ?? 0.35) + (event.clientY - secondaryDrag[1]) * 0.009)),
        });
        secondaryDrag = [event.clientX, event.clientY];
    };
    screen.onlostpointercapture = () => {
        if (secondaryDrag) {
            secondaryDrag = null;
            if (rotated)
                Components.save();
        }
    };
    let scrollTimer = 0;
    screen.onwheel = (ev) => {
        ev.preventDefault();
        move({
            zoom: Math.min(5, Math.max(0.1, (orbit().zoom ?? 1) * Math.exp(ev.deltaY * 0.001))),
        });
        clearTimeout(scrollTimer);
        const source = e;
        scrollTimer = window.setTimeout(() => {
            if (e === source && screen.closest(".ws-pane"))
                Components.save();
        }, 220);
    };
    return panel;
}
// A single WebGL context owns the uploaded buffers, including point clouds.
// Render secondary viewports first and copy only their pixels. The original
// canvas shows the primary viewport directly without a readback or second GL.
function render(force = false) {
    if (!scene || !e)
        return;
    const primary = $("scene");
    const visible = (screen) => screen.clientWidth > 0 &&
        screen.clientHeight > 0 &&
        (force || Dock.inView(screen));
    const extra = [
        ...document.querySelectorAll("#board .scene-screen"),
    ].filter(visible);
    const main = visible(primary);
    if (!main && !extra.length)
        return;
    moveHands();
    for (const [m, v] of meshes) {
        m.matrix.set(...v[i], 0, 0, 0, 1);
        m.matrixWorldNeedsUpdate = true;
    }
    const w = Math.max(main ? primary.clientWidth : 0, ...extra.map((v) => v.clientWidth)), h = Math.max(main ? primary.clientHeight : 0, ...extra.map((v) => v.clientHeight));
    const scale = gl.getPixelRatio();
    if (gl.domElement.width !== Math.floor(w * scale) ||
        gl.domElement.height !== Math.floor(h * scale)) {
        gl.setSize(w, h, true);
    }
    for (const screen of extra) {
        let camera = sceneCameras.get(screen);
        if (!camera) {
            camera = cam.clone();
            sceneCameras.set(screen, camera);
        }
        drawScene(screen.id, screen, gl, camera);
        const out = screen.querySelector("canvas");
        const ww = Math.floor(screen.clientWidth * scale), hh = Math.floor(screen.clientHeight * scale);
        if (out.width !== ww || out.height !== hh) {
            out.width = ww;
            out.height = hh;
        }
        const ctx = out.getContext("2d");
        ctx.globalCompositeOperation = "copy";
        ctx.drawImage(gl.domElement, 0, 0, ww, hh, 0, 0, ww, hh);
    }
    if (main)
        drawScene("scene", primary, gl, cam);
}
function drawScene(panel, screen, renderer, camera) {
    if (!scene || !e)
        return;
    const secondary = panel !== "scene", settings = Components.get(panel, "world");
    world.visible = secondary || !localLens;
    for (const apply of styleScene)
        apply(panel);
    drawLenses(panel);
    const w = screen.clientWidth, h = screen.clientHeight;
    if (!w || !h)
        return;
    viewportSize.set(w, h);
    renderer.setViewport(0, renderer.domElement.height / renderer.getPixelRatio() - h, w, h);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    const a = secondary ? (settings.yaw ?? -0.78) : yaw;
    const b = secondary ? (settings.pitch ?? 0.35) : pitch;
    const d = ((secondary ? worldRadius : radius) *
        3.2 *
        (secondary ? (settings.zoom ?? 1) : zoom)) /
        Math.min(camera.aspect, 1);
    const direction = new THREE.Vector3(Math.cos(a) * Math.cos(b), Math.sin(a) * Math.cos(b), Math.sin(b));
    const up = !secondary && localLens ? "z" : upAxis(e.family, panel);
    camera.up.set(0, 0, 1);
    if (up === "y") {
        direction.set(direction.x, direction.z, -direction.y);
        camera.up.set(0, 1, 0);
    }
    if (up === "down") {
        direction.set(direction.x, -direction.z, direction.y);
        camera.up.set(0, -1, 0);
    }
    const focus = secondary ? worldFocus : viewFocus;
    camera.position.copy(focus).add(direction.multiplyScalar(d));
    camera.lookAt(focus);
    for (const [m, v, name] of dots) {
        const point = v[i];
        m.visible =
            !!point &&
                (panel !== "scene" || Live.visible(name)) &&
                Components.get(panel, "path", name).visible !== false;
        if (point)
            m.position.copy(point);
    }
    if (drawStreams) {
        camera.updateMatrixWorld();
        drawStreams(i, camera, renderer);
    }
    renderer.render(scene, camera);
}
// WebGL line widths are often clamped to one pixel. Extrude each segment
// in screen space, clipping at the near plane before perspective division.
function pathStrip(segments, ends) {
    const geo = new THREE.InstancedBufferGeometry();
    geo.setAttribute("position", new THREE.Float32BufferAttribute([0, -1, 0, 0, 1, 0, 1, -1, 0, 1, 1, 0], 3));
    geo.setIndex([0, 1, 2, 2, 1, 3]);
    const positions = new Float32Array(segments.length * 3);
    segments.forEach((p, j) => p.toArray(positions, 3 * j));
    const buffer = new THREE.InstancedInterleavedBuffer(positions, 6);
    geo.setAttribute("startPoint", new THREE.InterleavedBufferAttribute(buffer, 3, 0));
    geo.setAttribute("endPoint", new THREE.InterleavedBufferAttribute(buffer, 3, 3));
    const uniforms = {
        tint: { value: new THREE.Color() },
        resolution: { value: new THREE.Vector2() },
        thickness: { value: 1 },
        offset: { value: 0 },
    };
    geo.setAttribute("rowEnd", new THREE.InstancedBufferAttribute(new Float32Array(ends), 1));
    const material = new THREE.ShaderMaterial({
        uniforms,
        transparent: true,
        opacity: 0.78,
        side: THREE.DoubleSide,
        vertexShader: `
      attribute vec3 startPoint,endPoint;
      attribute float rowEnd;
      uniform vec2 resolution;
      uniform float thickness,offset;
      void main(){
        vec4 a=projectionMatrix*modelViewMatrix*vec4(startPoint,1.);
        vec4 b=projectionMatrix*modelViewMatrix*vec4(endPoint,1.);
        float da=a.z+a.w,db=b.z+b.w;
        if((da<0. && db<0.) || rowEnd<=offset){gl_Position=vec4(2.,2.,2.,1.);return;}
        if(da<0.)a=mix(a,b,da/(da-db));
        if(db<0.)b=mix(b,a,db/(db-da));
        vec2 delta=(b.xy/b.w-a.xy/a.w)*resolution;
        vec2 normal=vec2(-delta.y,delta.x)/max(length(delta),0.00001);
        vec4 p=mix(a,b,position.x);
        p.xy+=normal*position.y*thickness*p.w/resolution;
        gl_Position=p;
      }`,
        fragmentShader: `uniform vec3 tint;
      void main(){gl_FragColor=vec4(tint,0.78);
      #include <colorspace_fragment>
      }`,
    });
    const strip = new THREE.Mesh(geo, material);
    strip.frustumCulled = false;
    strip.onBeforeRender = () => {
        uniforms.resolution.value.copy(viewportSize);
    };
    return { strip, uniforms, geo };
}
function addCloud(parent, geo, name, entry) {
    const material = new THREE.PointsMaterial({ sizeAttenuation: false });
    const points = new THREE.Points(geo, material);
    points.name = name;
    points.userData.component = { kind: "cloud", name };
    parent.add(points);
    Components.selectable(entry, { panel: "scene", kind: "cloud", name });
    styleScene.push((panel) => {
        const style = Components.get(panel, "cloud", name);
        points.visible = style.visible !== false;
        const rgb = !!geo.getAttribute("color") && (!style.color || style.color === "auto");
        const transparent = (style.opacity ?? 1) < 1;
        if (material.vertexColors !== rgb || material.transparent !== transparent)
            material.needsUpdate = true;
        material.transparent = transparent;
        material.depthWrite = !transparent;
        material.opacity = style.opacity ?? 1;
        material.vertexColors = rgb;
        material.size = style.size ?? appearance.size;
        material.color.set(rgb ? "#ffffff" : Components.color(style.color, appearance.cloud));
        if (panel === "scene")
            entry.style.color = "#" + material.color.getHexString();
    });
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
let markerLayer = null;
function canvas(c) {
    const w = c.clientWidth, h = c.clientHeight;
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
    const [s, w] = canvas($("strip")), x = (k) => 2 + ((w - 4) * k) / Math.max(n - 1, 1);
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
    Signals.draw();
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
    requestPhotos(index, scrubbing && photos.job != null && photos.job.index !== index);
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
    $("time").title = e.time_origin
        ? ui("Relative to first row · ") + e.time_origin + " s"
        : "";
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
                .join("\n\n") || ui("No associated state");
    if (location.pathname.endsWith("/workspace"))
        document.dispatchEvent(new Event("workspace-row"));
    render();
    graph();
}
function stop(restore = true) {
    const refresh = restore && anim && photos.preview;
    cancelAhead();
    if (anim)
        rememberFrame();
    cancelAnimationFrame(anim);
    anim = 0;
    if (photos.job?.playback) {
        cancelPhotos();
        photos.want = i;
        $("cameraStatus").textContent = "";
    }
    if (refresh && !photos.job)
        requestPhotos(i);
    queueLatest();
    $("play").textContent = "▶";
}
function play() {
    if (!e || !clockOK || n < 2 || $("drawer").open)
        return;
    if (anim)
        return stop();
    const [first, last] = Live.bounds();
    if (i < first || i >= last)
        setFrame(first);
    const ep = current();
    const timeAt = (row) => ep.clock === "index" ? row / 15 : ep.t[row];
    const tail = timeAt(last) - timeAt(last - 1);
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
            if (i === last) {
                if (!$("loop").checked)
                    return stop();
                if (elapsed >= due(last) + tail) {
                    k = base = first;
                    start = now;
                }
            }
            else {
                while (k < last && due(k + 1) <= elapsed)
                    k++;
            }
            if (k !== i) {
                if (photos.length)
                    requestPhotos(k, false, true);
                else
                    presentFrame(k, false);
            }
            else if (i < last &&
                due(i + 1) - elapsed <= 0.1 * Number($("speed").value)) {
                prefetchRow(i + 1);
            }
        }
        anim = requestAnimationFrame(step);
    }
    anim = requestAnimationFrame(step);
}
$("loop").checked = new URLSearchParams(location.search).get("loop") === "1";
$("play").onclick = play;
$("prev").onclick = () => {
    stop(false);
    setFrame(i - 1);
};
$("next").onclick = () => {
    stop(false);
    setFrame(i + 1);
};
$("idx").onchange = $("range").oninput = (ev) => {
    stop(false);
    setFrame(+ev.target.value, ev.type === "input");
};
$("range").onchange = rememberFrame;
$("jump").onclick = () => {
    stop(false);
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
Signals.init();
$("family").onchange = $("filter").oninput = list;
pickLayer($("scene"), "scene");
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
        ev.target.closest("#displayPanel, #agentPanel") ||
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
    $("sourceSummary").textContent =
        ui("Source status · ") + items.length + ui(" to review");
    const names = {
        unavailable: ui("Unavailable"),
        inconsistent: ui("Catalog mismatch"),
        partial: ui("Partially available"),
    };
    $("sourceStatus").replaceChildren(...items.map((item) => {
        const count = item.declared != null
            ? item.episodes + " / " + item.declared + ui(" recordings")
            : item.episodes + ui(" recordings");
        const types = {
            file: ui("Single recording"),
            folder: ui("Folder"),
            lerobot: "LeRobot",
        };
        const details = [];
        if (item.expected_kind)
            details.push(ui("Format changed · ") +
                types[item.expected_kind] +
                " → " +
                types[item.kind]);
        if (item.conflicts)
            details.push(ui("ID conflicts · ") + item.conflicts + (isKorean ? "건" : ""));
        if (item.missing)
            details.push(ui("Missing files · ") + item.missing + (isKorean ? "건" : ""));
        if (item.not_local)
            details.push(ui("Unavailable locally · ") + item.not_local + ui(" recordings"));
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
// Wait for the inspector and the live controls before mounting the direct board.
if (!location.pathname.endsWith("/workspace"))
    document.addEventListener("DOMContentLoaded", startDirect, { once: true });
function startDirect() {
    Dock.standalone();
    get("catalog?details=1")
        .then(({ episodes: rows, sources }) => {
        catalog = rows;
        sourceInfo(sources);
        opts("family", [
            ["", ui("All datasets")],
            ...Array.from(new Set(rows.map((x) => x.family)), (f) => [
                f,
                f + "  ·  " + rows.filter((x) => x.family === f).length,
            ]),
        ]);
        list();
        if (!rows.length) {
            recovery(ui("No recordings available"), sources.length
                ? ui("Check the registered paths and reload the catalog.")
                : ui("Register a data path in the terminal and reload the catalog."), "", !sources.length);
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
            $("error").textContent = ui("This recording is not registered. Choose one from the list.");
            $("title").textContent = id;
            return;
        }
        choose(id || rows[0].id, params.has("frame") ? Number(params.get("frame").trim() || NaN) : null, params.get("cam"));
    })
        .catch((err) => recovery(ui("Could not load the catalog"), ui("Check registration errors in the terminal and reload the catalog."), String(err)));
}
// Each extra image view subscribes to the same frame group as the primary
// player. Decode once per camera/row. Only the overlay belongs to the view.
var Images;
(function (Images) {
    const panels = new Map();
    let bindings = {};
    Images.settings = () => ({ ...bindings });
    function detach() {
        panels.clear();
        bindings = {};
    }
    Images.detach = detach;
    function load(ep) {
        detach();
        if (ep.workspace)
            return;
        bindings = { ...ep.view_info?.spec.images };
        try {
            const text = sessionStorage.getItem(storage());
            if (text)
                bindings = JSON.parse(text);
        }
        catch {
            /* tab only */
        }
    }
    Images.load = load;
    function storage() {
        return ("robotops.images:" +
            JSON.stringify([remoteMachine, current().id, current().revision]));
    }
    function saveTab() {
        try {
            sessionStorage.setItem(storage(), JSON.stringify(bindings));
        }
        catch {
            /* optional */
        }
    }
    Images.saveTab = saveTab;
    function restore(value = {}) {
        bindings = { ...value };
        refresh();
    }
    Images.restore = restore;
    function remove(id) {
        delete bindings[id];
    }
    Images.remove = remove;
    function copy(id, from) {
        const list = current().cameras;
        if (!list.length)
            return;
        const value = from === "image" ? $("camera").value : from ? bindings[from] : undefined;
        const choice = value && value !== "*" ? value : list[Dock.ordinal(id) % list.length];
        if (id === "image") {
            $("camera").value = choice;
            cameras();
            if (scene && lenses.length)
                lensOptions();
            requestPhotos(i);
        }
        else
            bindings[id] = choice;
    }
    Images.copy = copy;
    function panel(id) {
        const card = el("section", undefined, "panel"), bar = el("div", undefined, "bar"), screen = el("div", undefined, "screen image-screen"), select = el("select"), pixels = el("canvas"), overlay = el("canvas"), label = el("span");
        screen.id = id;
        pixels.className = "camera-pixels";
        overlay.className = "reproject";
        select.ariaLabel = Dock.title(id);
        for (const name of current().cameras)
            select.add(new Option(name, name));
        bar.append(select);
        screen.append(pixels, overlay, label);
        card.append(bar, screen);
        panels.set(id, { select, pixels, overlay, label });
        select.onchange = () => {
            bindings[id] = select.value;
            refresh();
            Preferences.sync();
            Components.save();
        };
        return card;
    }
    Images.panel = panel;
    function sync(ids) {
        for (const id of panels.keys())
            if (!ids.includes(id))
                panels.delete(id);
        refresh();
    }
    Images.sync = sync;
    function primary(name) {
        return $("camera").value === "*" || $("camera").value === name;
    }
    Images.primary = primary;
    function names() {
        const set = new Set(current().cameras.filter(primary));
        for (const id of panels.keys())
            if (bindings[id])
                set.add(bindings[id]);
        return [...set];
    }
    Images.names = names;
    function refresh() {
        if (!e || !e.cameras.length)
            return;
        for (const [id, v] of panels) {
            if (!e.cameras.includes(bindings[id] ?? ""))
                copy(id);
            v.select.value = bindings[id];
        }
        const wanted = names();
        if (wanted.length !== photos.length ||
            wanted.some((name, j) => name !== photos[j].name)) {
            cameras();
            requestPhotos(i);
        }
        else
            draw();
    }
    function draw(force = false) {
        if (!e)
            return;
        for (const [id, v] of panels) {
            const name = bindings[id];
            const p = photos.find((p) => p.name === name);
            const { pixels, overlay, label } = v;
            if (!force && !Dock.inView(pixels.parentElement))
                continue;
            const valid = p?.im.naturalWidth && p.frame !== undefined;
            if (!valid || !p) {
                pixels.hidden = true;
                overlay.hidden = true;
                label.textContent = name;
                continue;
            }
            pixels.hidden = false;
            if (v.last !== p.im) {
                v.last = p.im;
                if (pixels.width !== p.im.naturalWidth)
                    pixels.width = p.im.naturalWidth;
                if (pixels.height !== p.im.naturalHeight)
                    pixels.height = p.im.naturalHeight;
                const ctx = pixels.getContext("2d");
                ctx.globalCompositeOperation = "copy";
                ctx.drawImage(p.im, 0, 0);
                pixels.dataset.frame = String(p.frame);
            }
            overlay.hidden = true;
            delete overlay.dataset.frame;
            const can = canOverlay(e, name);
            const enabled = Components.get(id, "camera", name).overlay ?? $("overlayOn").checked;
            const reason = can && enabled
                ? drawProjection({ ...p, canvas: overlay }, e.calibration.items.find((c) => c.name === name), id)
                : "";
            label.textContent = p.caption + (reason ? " · " + reason : "");
        }
    }
    Images.draw = draw;
})(Images || (Images = {}));
