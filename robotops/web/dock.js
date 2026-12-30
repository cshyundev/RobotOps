// Generated from frontend/src/dock.ts. Run npm run build in frontend.
"use strict";
// One movable panel tree for the standalone viewer and versioned workspaces.
var Dock;
(function (Dock) {
    Dock.names = {
        image: ui("Camera"),
        scene: ui("3D scene"),
        signal: ui("Signals"),
        signal2: ui("Signals 2"),
        signal3: ui("Signals 3"),
        checks: ui("Validation"),
        notes: ui("Text annotations"),
        streams: ui("Streams"),
        values: ui("Values"),
    };
    Dock.leaves = (t) => typeof t === "string" ? [t] : [...Dock.leaves(t.first), ...Dock.leaves(t.second)];
    Dock.split = (first, second, direction = "x", ratio = 0.5) => ({ first, second, direction, ratio });
    function substitute(t, p, replace) {
        if (typeof t === "string")
            return t === p ? replace : t;
        let first = substitute(t.first, p, replace), second = substitute(t.second, p, replace);
        return first && second ? { ...t, first, second } : first || second;
    }
    Dock.substitute = substitute;
    // Project stored layouts onto the current recording without editing their revisions.
    function visibleTree(tree, panels) {
        if (!tree)
            return null;
        if (typeof tree === "string")
            return panels.includes(tree) ? tree : null;
        const first = visibleTree(tree.first, panels);
        const second = visibleTree(tree.second, panels);
        return first && second ? { ...tree, first, second } : (first ?? second);
    }
    Dock.visibleTree = visibleTree;
    function available(ep, annotations = false) {
        const out = [];
        if (ep.cameras.length)
            out.push("image");
        if (ep.cloud?.length ||
            ep.robot ||
            ep.calibration?.items.length ||
            ep.streams?.some(Streams.spatial) ||
            Object.values(ep.paths).some((points) => points.some(Projection.finite)))
            out.push("scene");
        if (Object.keys(ep.signals).length)
            out.push("signal", "signal2", "signal3", "values");
        if (ep.streams?.length)
            out.push("streams");
        if (annotations)
            out.push("notes");
        if (ep.checks.length)
            out.push("checks");
        return out;
    }
    Dock.available = available;
    function autoLayout(panels) {
        const primary = panels.filter((p) => !["signal2", "signal3", "values", "checks"].includes(p));
        if (!primary.length) {
            if (panels.includes("checks"))
                return "checks";
            throw Error(isKorean
                ? "표시할 데이터가 없습니다."
                : "No displayable data in this recording.");
        }
        function grid(items, axis) {
            if (items.length === 1)
                return items[0];
            const mid = Math.ceil(items.length / 2);
            const other = axis === "x" ? "y" : "x";
            return Dock.split(grid(items.slice(0, mid), other), grid(items.slice(mid), other), axis, mid / items.length);
        }
        if (primary.length === 3 && primary[2] === "signal")
            return Dock.split(Dock.split(primary[0], primary[1]), "signal", "y", 0.66);
        return grid(primary, "x");
    }
    Dock.autoLayout = autoLayout;
    const resize = new ResizeObserver(() => {
        if (e) {
            graph();
            render();
        }
    });
    function unmount() {
        resize.disconnect();
    }
    Dock.unmount = unmount;
    function mount(root, tree, panels, stash, commit, follow = () => { }, labels = Dock.names) {
        let expanded = null;
        function dock(src, target, zone) {
            if (src === target)
                return;
            function swap(t) {
                if (typeof t === "string")
                    return t === src ? target : t === target ? src : t;
                return { ...t, first: swap(t.first), second: swap(t.second) };
            }
            if (zone === "center")
                return commit(swap(tree));
            const rest = substitute(tree, src, null);
            const dir = zone === "top" || zone === "bottom" ? "y" : "x";
            return commit(substitute(rest, target, zone === "left" || zone === "top"
                ? Dock.split(src, target, dir)
                : Dock.split(target, src, dir)));
        }
        function paint() {
            resize.disconnect();
            const pieces = Dock.leaves(tree);
            stash.append(...Object.values(panels));
            function build(t) {
                if (typeof t === "string") {
                    const card = el("section", undefined, "ws-pane"), bar = el("div", undefined, "ws-handle");
                    card.dataset.panel = t;
                    card.style.minWidth = "260px";
                    card.style.minHeight = "176px";
                    if (pieces.length === 1)
                        bar.style.cursor = "default";
                    if (pieces.length > 1)
                        bar.title = ui("Drag to the center to swap or to an edge to split");
                    bar.ondblclick = (ev) => {
                        if (pieces.length > 1 && !(ev.target instanceof HTMLButtonElement))
                            zoom.click();
                    };
                    bar.append(el("strong", (pieces.length > 1 ? "⠿　" : "") + (labels[t] ?? t)), el("span", undefined, "space"));
                    const zoom = el("button", expanded ? ui("Restore") : "⛶");
                    zoom.title = expanded ? ui("Restore layout") : ui("Expand panel");
                    zoom.onclick = () => {
                        expanded = expanded ? null : t;
                        paint();
                    };
                    if (pieces.length > 1) {
                        bar.append(zoom);
                        const close = el("button", "×");
                        close.title = ui("Close panel");
                        close.onclick = () => void commit(substitute(tree, t, null));
                        bar.append(close);
                    }
                    bar.onpointerdown = (ev) => {
                        if (pieces.length === 1 ||
                            expanded ||
                            ev.button ||
                            ev.target instanceof HTMLButtonElement)
                            return;
                        ev.preventDefault();
                        bar.setPointerCapture(ev.pointerId);
                        let over = null, zone = "";
                        bar.onpointermove = (v) => {
                            over?.removeAttribute("data-drop");
                            over =
                                document
                                    .elementFromPoint(v.clientX, v.clientY)
                                    ?.closest(".ws-pane") ?? null;
                            if (!over || over === card)
                                return;
                            const rect = over.getBoundingClientRect(), x = (v.clientX - rect.left) / rect.width, y = (v.clientY - rect.top) / rect.height, dist = [x, 1 - x, y, 1 - y, 0.26];
                            zone = ["left", "right", "top", "bottom", "center"][dist.indexOf(Math.min(...dist))];
                            over.dataset.drop = zone;
                        };
                        bar.onpointerup = () => {
                            const target = over?.dataset.panel;
                            if (target && target !== t)
                                void dock(t, target, zone);
                        };
                        bar.onlostpointercapture = () => {
                            over?.removeAttribute("data-drop");
                            bar.onpointermove = null;
                            bar.onpointerup = null;
                        };
                    };
                    card.append(bar, panels[t]);
                    resize.observe(card);
                    return card;
                }
                const group = el("div", undefined, "ws-split " + t.direction), a = build(t.first), grip = el("div", undefined, "ws-grip"), b = build(t.second);
                // Canvas backing pixels and long check lists must not set split sizes.
                for (const key of ["minWidth", "minHeight"]) {
                    const along = (key === "minWidth") === (t.direction === "x");
                    const left = parseFloat(a.style[key]), right = parseFloat(b.style[key]);
                    group.style[key] =
                        (along ? left + right + 10 : Math.max(left, right)) + "px";
                }
                const set = (n) => {
                    a.style.flex = String(n);
                    b.style.flex = String(1 - n);
                };
                set(t.ratio);
                group.append(a, grip, b);
                grip.title = ui("Drag to resize");
                grip.onpointerdown = (ev) => {
                    ev.preventDefault();
                    grip.setPointerCapture(ev.pointerId);
                    const box = group.getBoundingClientRect();
                    let r = t.ratio;
                    grip.onpointermove = (v) => {
                        r = Math.min(0.9, Math.max(0.1, t.direction === "x"
                            ? (v.clientX - box.left) / box.width
                            : (v.clientY - box.top) / box.height));
                        set(r);
                    };
                    grip.onpointerup = () => {
                        function resized(branch) {
                            if (typeof branch === "string")
                                return branch;
                            if (branch === t)
                                return { ...branch, ratio: r };
                            return {
                                ...branch,
                                first: resized(branch.first),
                                second: resized(branch.second),
                            };
                        }
                        if (r !== t.ratio)
                            void commit(resized(tree));
                    };
                    grip.onpointercancel = () => set(t.ratio);
                    grip.onlostpointercapture = () => {
                        grip.onpointermove = null;
                        grip.onpointerup = null;
                    };
                };
                return group;
            }
            root.replaceChildren(build(expanded ?? tree));
            follow();
        }
        paint();
    }
    Dock.mount = mount;
})(Dock || (Dock = {}));
// A directly opened file has no release to write to. Keep its layout in this
// browser tab only. Workspace layouts use the revisioned store instead.
(function (Dock) {
    const direct = [
        "image",
        "scene",
        "signal",
        "checks",
        "signal2",
        "signal3",
    ];
    function valid(value, seen = new Set(), depth = 0) {
        if (typeof value === "string") {
            if (!direct.includes(value) || seen.has(value))
                return false;
            seen.add(value);
            return true;
        }
        if (!value || typeof value !== "object" || depth >= direct.length - 1)
            return false;
        const b = value;
        return ((b.direction === "x" || b.direction === "y") &&
            typeof b.ratio === "number" &&
            b.ratio >= 0.05 &&
            b.ratio <= 0.95 &&
            valid(b.first, seen, depth + 1) &&
            valid(b.second, seen, depth + 1));
    }
    function surface() {
        const panels = {
            image: $("imagePanel"),
            scene: $("three"),
            signal: $("signalPanel"),
            ...Signals.panels(),
            checks: $("checksPanel"),
            notes: el("section", undefined, "panel notes"),
            streams: el("section", undefined, "panel streams"),
            values: el("section", undefined, "panel values"),
        };
        const board = el("div"), stash = el("div"), tools = el("div", undefined, "dock-tools");
        board.id = "board";
        stash.hidden = true;
        return {
            panels,
            board,
            stash,
            tools,
            deck: document.querySelector(".deck"),
        };
    }
    Dock.surface = surface;
    function standalone() {
        const { panels, board, stash, tools } = surface();
        document.body.append(stash);
        const main = document.querySelector("main");
        main.querySelector(".stage").before(board);
        main.querySelector(".title").append(tools);
        document.querySelector(".subtitle").textContent =
            ui("Viewer") + " · " + ui("Recording");
        const presets = new Map([
            [
                ui("Default layout"),
                Dock.split(Dock.split("image", "scene"), Dock.split("signal", "checks", "x", 0.61), "y", 0.59),
            ],
            [
                ui("Camera focus"),
                Dock.split("image", Dock.split("scene", "signal", "y", 0.58), "x", 0.64),
            ],
            [
                ui("3D focus"),
                Dock.split("scene", Dock.split("image", "checks", "y", 0.6), "x", 0.68),
            ],
            [
                ui("Signal focus"),
                Dock.split("signal", Dock.split("image", "checks"), "y", 0.62),
            ],
        ]);
        const layout = el("select"), reset = el("button", "↺");
        layout.id = "layoutPick";
        layout.ariaLabel = ui("Layout");
        reset.id = "resetLayout";
        reset.title = ui("Reset layout");
        for (const name of presets.keys())
            layout.add(new Option(name, name));
        const custom = new Option(ui("Custom layout"), "custom");
        custom.disabled = true;
        layout.add(custom);
        tools.append(layout, reset);
        const key = "robotops.viewer.dock.v1";
        let tree = presets.get(ui("Default layout"));
        try {
            const stored = JSON.parse(sessionStorage.getItem(key) ?? "null");
            if (valid(stored))
                tree = stored;
        }
        catch {
            /* Viewing still works when browser storage is disabled. */
        }
        let choices = direct;
        let preferred = tree;
        function update(next, loading = false) {
            if (!loading && !Live.temporary())
                preferred = next;
            tree = Dock.visibleTree(next, choices) ?? Dock.autoLayout(choices);
            layout.value =
                [...presets].find(([, v]) => JSON.stringify(v) === JSON.stringify(next))?.[0] ?? "custom";
            Dock.mount(board, tree, panels, stash, update);
            tools.querySelector("#addPanel")?.remove();
            panelButton(tools, () => tree, choices, update);
            if (loading || Live.temporary())
                return;
            try {
                sessionStorage.setItem(key, JSON.stringify(tree));
            }
            catch {
                /* tab only */
            }
        }
        reset.onclick = () => update(presets.get(ui("Default layout")));
        layout.onchange = () => update(presets.get(layout.value));
        update(tree, true);
        Live.direct = {
            tree: () => tree,
            update,
            get available() {
                return choices;
            },
        };
        Dock.recordingChanged = (ep) => {
            const present = Dock.available(ep);
            // The direct viewer also renders interval labels in its scene pane.
            if (ep.labels.length)
                present.push("scene");
            choices = direct.filter((p) => present.includes(p));
            if (!choices.length) {
                board.replaceChildren(el("p", isKorean
                    ? "표시할 데이터가 없습니다."
                    : "No displayable data in this recording."));
                tools.hidden = true;
                return;
            }
            tools.hidden = false;
            update(preferred, true);
        };
        main.querySelectorAll(".stage").forEach((stage) => stage.remove());
    }
    Dock.standalone = standalone;
    function panelButton(tools, current, available, update, labels = Dock.names) {
        if (available.every((p) => Dock.leaves(current()).includes(p)))
            return;
        const add = el("button", ui("＋ Add panel"));
        add.id = "addPanel";
        tools.append(add);
        add.onclick = () => {
            const tree = current();
            const visible = Dock.leaves(tree);
            const unused = available.filter((p) => !visible.includes(p));
            const dialog = el("dialog", undefined, "dock-dialog");
            const close = el("button", ui("Close"));
            close.onclick = () => dialog.close();
            dialog.append(el("h2", ui("Add panel")));
            if (!unused.length) {
                dialog.append(el("p", ui("All panels are open. Drag a title to move a panel or use Compare & filter to overlay signals.")), close);
            }
            else {
                function select(id, label, choices) {
                    const field = el("label", label), input = el("select");
                    input.id = id;
                    for (const [id, text] of choices)
                        input.add(new Option(text, id));
                    field.append(input);
                    dialog.append(field);
                    return input;
                }
                const item = select("newPanel", ui("Panel"), unused.map((k) => [k, labels[k] ?? k]));
                const target = select("anchor", ui("Relative to"), visible.map((k) => [k, labels[k] ?? k]));
                const dir = select("dir", ui("Position"), [
                    ["x", ui("Right")],
                    ["y", ui("Below")],
                    ["left", ui("Left")],
                    ["top", ui("Above")],
                ]);
                const confirm = el("button", ui("Add"));
                confirm.id = "confirm";
                confirm.onclick = () => {
                    const a = target.value, b = item.value;
                    const axis = dir.value === "x" || dir.value === "left" ? "x" : "y";
                    const branch = dir.value === "left" || dir.value === "top"
                        ? Dock.split(b, a, axis)
                        : Dock.split(a, b, axis);
                    update(Dock.substitute(tree, a, branch));
                    dialog.close();
                };
                dialog.append(close, confirm);
            }
            dialog.onclose = () => dialog.remove();
            document.body.append(dialog);
            dialog.showModal();
        };
    }
    Dock.panelButton = panelButton;
})(Dock || (Dock = {}));
