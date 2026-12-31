// Generated from frontend/src/live.ts. Run npm run build in frontend.
"use strict";
// Live commands operate on one mounted player. No polling or command traffic per frame.
var Live;
(function (Live) {
    let surface;
    Live.choices = () => surface?.available ?? [];
    const workspace = location.pathname.endsWith("/workspace");
    const layers = new Map();
    Live.visible = (name) => layers.get(name)?.visible !== false;
    Live.color = (name) => layers.get(name)?.color;
    let range;
    Live.bounds = () => range ?? [0, n - 1];
    let revision = 0, last = "", tab = "", viewer = "", changing = false, moving = "";
    const stack = [];
    const delay = (ms) => new Promise((ok) => window.setTimeout(ok, ms));
    Live.temporary = () => !!stack.length || changing;
    function binding() {
        if (!viewer || !surface || !e)
            return;
        return { viewer, expected_revision: summary().revision };
    }
    Live.binding = binding;
    function controls() {
        return {
            mode: $("lensMode").value,
            depth: +$("lensDepth").value,
            trail: $("trail").value,
            overlay: $("overlayOn").checked,
            skeleton: $("skeletonOn").checked,
        };
    }
    function settings() {
        return {
            tree: surface.tree(),
            camera: $("camera").value,
            charts: Signals.settings(),
            ranges: Signals.ranges(),
            yaw,
            pitch,
            zoom,
            space: $("lensSpace").value,
            ...controls(),
            layers: Object.fromEntries(layers),
            images: Images.settings(),
            styles: Components.settings(),
        };
    }
    function playback() {
        return {
            playing: !!anim,
            loop: $("loop").checked,
            speed: +$("speed").value,
            range,
        };
    }
    function snapshot() {
        return structuredClone({
            source: current().id,
            digest: current().revision,
            hash: location.hash,
            frame: i,
            display: settings(),
            derived: Derived.layer(),
            playback: playback(),
        });
    }
    function summary() {
        const source = current().id;
        const value = JSON.stringify([
            source,
            Derived.layer()?.result,
            Derived.layer()?.display,
            current().revision,
            surface.layout?.(),
            Array.from(document.querySelectorAll("#board .ws-pane"), (p) => p.dataset.panel),
            settings(),
            playback(),
            anim ? null : i,
        ]);
        if (last !== value) {
            revision++;
            last = value;
        }
        return {
            source,
            revision,
            machine: remoteMachine || "local",
            focused: document.hasFocus(),
        };
    }
    function state(inspect = false) {
        const ep = current();
        const info = {
            ...summary(),
            frame: i,
            time: ep.clock === "index" ? null : ep.t[i],
            ...playback(),
            undo: stack.length,
        };
        if (!inspect)
            return info;
        return {
            ...info,
            frames: n,
            clock: ep.clock,
            valid_clock: clockOK,
            digest: ep.revision,
            derived: Derived.layer()
                ? { result: Derived.layer().result, display: Derived.layer().display }
                : null,
            time_bounds: ep.clock === "index" || !clockOK ? null : [ep.t[0], ep.t[n - 1]],
            display: settings(),
            available: [
                ...new Set([...surface.available, ...Dock.leaves(surface.tree())]),
            ],
            repeatable: surface.available.filter((id) => Dock.isImage(id) || Dock.isSignal(id) || Dock.isScene(id)),
            layout: surface.layout?.(),
            can_apply: workspace,
            signals: Signals.dimensions(),
            paths: Object.keys(ep.paths),
            components: Components.available(ep),
            cameras: ep.cameras,
            spaces: [...$("lensSpace").options].map((o) => ({
                value: o.value,
                label: o.text,
            })),
            scene: !!scene,
            calibrated: ep.calibration.items.map((c) => c.name),
            spec: ep.view_info
                ? {
                    ...ep.view_info.spec,
                    images: Images.settings(),
                    styles: Components.settings(),
                    tree: surface.tree(),
                    charts: Signals.settings(),
                    camera: $("camera").value || null,
                }
                : undefined,
            image_frame: $("photos").dataset.frame === undefined
                ? null
                : Number($("photos").dataset.frame),
        };
    }
    function check(deadline, expected) {
        if (Date.now() > deadline)
            throw Error("Expired viewer command");
        if (!surface ||
            !e ||
            surface.busy?.() ||
            drag ||
            secondaryDrag ||
            document.querySelector("dialog[open]"))
            throw Error("Viewer busy. Inspect again");
        if ((workspace && mountedHash !== location.hash) ||
            (expected != null && summary().revision !== expected))
            throw Error("Viewer revision conflict. Inspect again");
    }
    function feedback() {
        const button = document.getElementById("liveUndo") ?? el("button");
        button.id = "liveUndo";
        surface?.status?.(Live.temporary());
        if (!stack.length) {
            button.remove();
            return;
        }
        button.textContent =
            (isKorean ? "↶ 실행 취소" : "↶ Undo") +
                (range ? " · " + range.join("–") : "");
        button.title = isKorean
            ? "임시 뷰 변경 취소"
            : "Undo the last temporary Viewer change";
        button.onclick = async () => {
            if (changing)
                return;
            try {
                await change({
                    action: "undo",
                    deadline: Date.now() + 14000,
                    request: {},
                });
            }
            catch (err) {
                $("error").textContent = String(err);
            }
        };
        $("time").after(button);
    }
    function toggles(d) {
        if (d.mode !== undefined)
            $("lensMode").value = d.mode;
        if (d.depth !== undefined)
            $("lensDepth").value = String(d.depth);
        if (d.trail !== undefined)
            $("trail").value = d.trail;
        if (d.overlay !== undefined)
            $("overlayOn").checked = d.overlay;
        if (d.skeleton !== undefined)
            $("skeletonOn").checked = d.skeleton;
    }
    function validate(d) {
        if (d.styles)
            Components.validate(d.styles, surface.available);
        if (d.tree) {
            const ids = Dock.leaves(d.tree);
            if (new Set(ids).size !== ids.length ||
                ids.some((id) => !Dock.supports(surface.available, id)))
                throw Error("Duplicate or unavailable panel");
        }
        if (d.camera !== undefined &&
            ![...$("camera").options].some((o) => o.value === d.camera))
            throw Error("Unknown camera");
        if (d.images &&
            Object.values(d.images).some((name) => !name || !current().cameras.includes(name)))
            throw Error("Unknown image camera");
        if (d.charts) {
            const dimensions = Signals.dimensions();
            for (const chart of Object.values(d.charts))
                for (const item of chart?.series ?? [])
                    if (!Object.hasOwn(dimensions, item.signal) ||
                        item.axis >= dimensions[item.signal])
                        throw Error("Unknown signal or axis");
        }
        for (const r of Object.values(d.ranges ?? {}))
            if (r && r.last >= n)
                throw Error("Chart range outside recording");
        for (const key of Object.keys(d.layers ?? {}))
            if (!Object.hasOwn(current().paths, key))
                throw Error("Unknown path");
        if (!scene &&
            [d.yaw, d.pitch, d.zoom, d.space, d.depth, d.mode].some((v) => v !== undefined))
            throw Error("No 3D scene");
        if (d.space !== undefined &&
            ![...$("lensSpace").options].some((o) => o.value === d.space))
            throw Error("Unknown frustum space");
    }
    function display(d, restore = false) {
        // Remove temporary panels first. Otherwise they repopulate their bindings
        // while the previous snapshot is being restored.
        if (restore &&
            d.tree &&
            JSON.stringify(d.tree) !== JSON.stringify(surface.tree()))
            surface.update(d.tree);
        if (d.styles)
            Components.patch(d.styles, restore);
        if (d.images)
            Images.restore(restore ? d.images : { ...Images.settings(), ...d.images });
        if (restore)
            layers.clear();
        for (const [name, value] of Object.entries(d.layers ?? {})) {
            const next = { ...layers.get(name), ...value };
            if (next.color === "auto")
                delete next.color;
            layers.set(name, next);
        }
        if (d.camera !== undefined && d.camera !== $("camera").value) {
            $("camera").value = d.camera;
            cameras();
            if (scene && lenses.length)
                lensOptions();
            requestPhotos(i);
        }
        if (d.space && d.space !== $("lensSpace").value) {
            $("lensSpace").value = d.space;
            if (!$("lensSpace").value)
                throw Error("Space unavailable for camera");
            setSpace();
        }
        if (!restore && d.mode === "off" && localLens)
            throw Error("Choose world space to hide frustums");
        toggles(d);
        if (d.charts)
            Signals.restore(restore ? d.charts : { ...Signals.settings(), ...d.charts });
        if (d.ranges)
            Signals.restoreRanges(d.ranges);
        yaw = d.yaw ?? yaw;
        pitch = d.pitch ?? pitch;
        zoom = d.zoom ?? zoom;
        if (!restore && d.tree)
            surface.update(d.tree);
        Components.refresh();
        Preferences.sync();
    }
    function seek(frame, time) {
        const ep = current();
        if (frame !== undefined) {
            if (frame >= n)
                throw Error("Frame outside recording");
            return frame;
        }
        if (time === undefined ||
            !clockOK ||
            ep.clock === "index" ||
            time < ep.t[0] ||
            time > ep.t[n - 1])
            throw Error("Timestamp unavailable or outside recording");
        const row = labelFrame(time * 1000);
        return row > 0 && time - ep.t[row - 1] <= ep.t[row] - time
            ? row - 1
            : row;
    }
    function configure(speed, loop) {
        $("speed").value = String(speed).replace(/^0\./, ".");
        $("loop").checked = loop;
    }
    function transport(q, run) {
        if (q.end !== undefined && q.end >= n)
            throw Error("Playback range outside recording");
        if (run && (!clockOK || n < 2))
            throw Error("Playback unavailable");
        stop();
        if (q.clear_range)
            range = undefined;
        if (q.start !== undefined && q.end !== undefined)
            range = [q.start, q.end];
        configure(q.speed ?? +$("speed").value, q.loop ?? $("loop").checked);
        if (range && (i < range[0] || i > range[1]))
            setFrame(range[0]);
        if (run)
            play();
    }
    let failed = false;
    function loadError() {
        if (moving === location.hash)
            failed = true;
    }
    Live.loadError = loadError;
    async function move(hash, deadline) {
        failed = false;
        moving = hash;
        try {
            location.hash = hash;
            do {
                await delay(25);
                if (failed)
                    throw Error("Could not load view");
                if (location.hash !== hash)
                    throw Error("Navigation interrupted");
                if (Date.now() > deadline)
                    throw Error("View load timed out. Inspect again");
            } while (!surface || mountedHash !== hash);
        }
        finally {
            moving = "";
        }
    }
    async function restore(prev, deadline) {
        if (workspace && location.hash !== prev.hash)
            await move(prev.hash, deadline);
        if (current().id !== prev.source || current().revision !== prev.digest)
            throw Error("Source changed. Inspect again");
        stop(false);
        const remount = !!Derived.layer() || !!prev.derived;
        Derived.set(prev.derived);
        display(prev.display, true);
        if (remount)
            cameras();
        range = prev.playback.range;
        configure(prev.playback.speed, prev.playback.loop);
        setFrame(prev.frame);
        if (prev.playback.playing)
            play();
    }
    function context() {
        if (!surface || !e)
            return;
        return {
            frame: i,
            frames: n,
            clock: e.clock,
            signals: Signals.dimensions(),
            cameras: e.cameras,
            paths: Object.keys(e.paths),
            components: Components.available(e),
            available: surface.available,
            display: settings(),
        };
    }
    Live.context = context;
    async function showResult(request, target) {
        if (viewer !== target.viewer)
            throw Error("Viewer changed");
        await change({
            action: "derived",
            request,
            expected_revision: target.expected_revision,
            deadline: Date.now() + 12000,
        });
    }
    Live.showResult = showResult;
    async function adjust(request, target) {
        if (viewer !== target.viewer)
            throw Error("Viewer changed. Request a new plan.");
        await change({
            action: "adjust",
            request,
            expected_revision: target.expected_revision,
            deadline: Date.now() + 3000,
        });
    }
    Live.adjust = adjust;
    async function change(cmd) {
        check(cmd.deadline, cmd.expected_revision);
        if (changing)
            throw Error("Viewer busy");
        if (cmd.action === "inspect")
            return state(true);
        if (cmd.action === "capture") {
            const image = await Capture.take(cmd.request, () => check(cmd.deadline, cmd.expected_revision));
            return { ...state(), ...image };
        }
        const prev = snapshot();
        changing = true;
        try {
            switch (cmd.action) {
                case "seek": {
                    const row = seek(cmd.request.frame, cmd.request.time);
                    stop(false);
                    setFrame(row);
                    break;
                }
                case "pause":
                    stop();
                    break;
                case "play":
                case "playback":
                    transport(cmd.request, cmd.action === "play" || !!anim);
                    break;
                case "derived": {
                    const next = await Derived.resolve(cmd.request);
                    check(cmd.deadline, cmd.expected_revision);
                    const tree = surface.tree();
                    const patch = { camera: next.info.camera };
                    if (!Dock.leaves(tree).includes("image"))
                        patch.tree = {
                            direction: "x",
                            ratio: 0.5,
                            first: "image",
                            second: tree,
                        };
                    validate(patch);
                    stop(false);
                    try {
                        Derived.set(next);
                        display(patch);
                        cameras();
                        setFrame(next.info.available.includes(i) ? i : next.info.available[0]);
                    }
                    catch (err) {
                        await restore(prev, cmd.deadline);
                        throw err;
                    }
                    break;
                }
                case "adjust": {
                    const q = cmd.request;
                    if (q.patch)
                        validate(q.patch);
                    const row = q.seek ? seek(q.seek.frame, q.seek.time) : undefined;
                    try {
                        if (q.patch)
                            display(q.patch);
                        if (row !== undefined) {
                            stop(false);
                            setFrame(row);
                        }
                        if (q.playback || q.transport)
                            transport(q.playback ?? {}, q.transport ? q.transport === "play" : !!anim);
                    }
                    catch (err) {
                        await restore(prev, cmd.deadline);
                        throw err;
                    }
                    break;
                }
                case "patch":
                    validate(cmd.request);
                    try {
                        display(cmd.request);
                    }
                    catch (error) {
                        await restore(prev, cmd.deadline);
                        throw error;
                    }
                    break;
                case "apply": {
                    if (!workspace)
                        throw Error("Apply needs a workspace Viewer");
                    const hash = await Views.prepare(cmd.request);
                    check(cmd.deadline, cmd.expected_revision);
                    try {
                        await move(hash, cmd.deadline);
                    }
                    catch (err) {
                        if (failed && location.hash === hash && Date.now() < cmd.deadline)
                            await restore(prev, cmd.deadline);
                        throw err;
                    }
                    break;
                }
                case "undo": {
                    const entry = stack.at(-1);
                    if (!entry)
                        throw Error("Nothing to undo");
                    await restore(entry, cmd.deadline);
                    stack.pop();
                    break;
                }
            }
            if (cmd.action !== "undo") {
                if (stack.length >= 20)
                    stack.splice(1, 1);
                stack.push(prev);
            }
            last = "";
        }
        finally {
            changing = false;
            feedback();
        }
        return state();
    }
    function send(action, body) {
        return fetch("live/" + action, {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "X-RobotOps-Workspace": "1",
            },
            body: JSON.stringify(body),
            keepalive: action === "leave",
        });
    }
    async function receive(id) {
        while (tab === id && surface && e) {
            try {
                const reply = await send("poll", { tab: id, state: summary() });
                if (!reply.ok)
                    throw Error("Live polling unavailable");
                const cmd = await reply.json();
                if (tab !== id)
                    return;
                if (cmd.viewer && viewer !== cmd.viewer) {
                    viewer = cmd.viewer;
                    document.dispatchEvent(new Event("viewer-ready"));
                }
                if (!cmd.id)
                    continue;
                let result, error;
                try {
                    result = await change(cmd);
                }
                catch (err) {
                    error = String(err).slice(0, 500);
                }
                if (tab !== id)
                    return;
                await send("ack", {
                    tab: id,
                    id: cmd.id,
                    state: surface && e ? summary() : undefined,
                    result,
                    error,
                });
                if (!surface && tab === id)
                    leave();
            }
            catch {
                await delay(1500);
            }
        }
    }
    let mountedHash = "";
    function attach(next) {
        surface = next;
        mountedHash = location.hash;
        if (!tab) {
            tab = crypto.randomUUID().replaceAll("-", "");
            void receive(tab);
        }
    }
    Live.attach = attach;
    function reset() {
        if (moving && moving === location.hash)
            return;
        const first = stack[0];
        if (first) {
            Images.restore(first.display.images);
            Components.patch(first.display.styles, true);
            toggles(first.display);
            configure(first.playback.speed, first.playback.loop);
            if (Live.direct)
                Live.direct.update(first.display.tree);
        }
        stack.length = 0;
        layers.clear();
        range = undefined;
        last = "";
        document.getElementById("liveUndo")?.remove();
        if (first && scene && e)
            restyleScene();
    }
    Live.reset = reset;
    function leave() {
        if (tab)
            void send("leave", { tab }).catch(() => { });
        viewer = tab = "";
    }
    function detach() {
        // Invalidate pending proposals before another episode can take its place.
        if (typeof Assistant !== "undefined")
            Assistant.dismiss(false);
        Derived.set();
        if (!moving || moving !== location.hash) {
            reset();
            leave();
        }
        layers.clear();
        range = undefined;
        last = "";
        surface = undefined;
    }
    Live.detach = detach;
    window.addEventListener("pagehide", leave);
    window.addEventListener("pageshow", () => {
        if (surface && !tab)
            attach(surface);
    });
})(Live || (Live = {}));
