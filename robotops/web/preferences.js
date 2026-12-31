// Generated from frontend/src/preferences.ts. Run npm run build in frontend.
"use strict";
// One sparse override per (panel, kind, source, axis). Stored data never changes.
var Components;
(function (Components) {
    const styles = new Map();
    const key = (item) => JSON.stringify([item.panel, item.kind, item.name ?? "", item.axis ?? 0]);
    Components.settings = () => [...styles.values()];
    Components.get = (panel, kind, name = "", axis = 0) => styles.get(key({ panel, kind, name, axis })) ??
        { panel, kind, name, axis };
    Components.color = (value, base) => !value || value === "auto" ? base : value;
    function clouds(ep) {
        if (!ep.cloud?.length)
            return [];
        return ep.cloud_parts?.length
            ? ep.cloud_parts
            : [{ name: "map", count: ep.cloud.length }];
    }
    Components.clouds = clouds;
    Components.cloudStream = (s) => "stream:" + s.name;
    function available(ep) {
        return {
            layer: [
                ...(ep.robot ? ["robot"] : []),
                ...(ep.streams ?? [])
                    .filter(Streams.isLayer)
                    .map((s) => "stream:" + s.name),
            ],
            cloud: [
                ...clouds(ep).map((v) => v.name),
                ...(ep.streams ?? [])
                    .filter((s) => s.type === "point_cloud")
                    .map(Components.cloudStream),
            ],
            hand: ep.hands.map((v) => v.root),
            skeleton: (ep.streams ?? [])
                .filter((s) => s.type === "skeleton")
                .map((s) => s.name),
            camera: ep.calibration.items.map((c) => c.name),
        };
    }
    Components.available = available;
    function validate(items, panels) {
        const ep = current(), names = available(ep);
        for (const s of items) {
            const name = s.name ?? "";
            if (!Dock.supports(panels, s.panel) ||
                !(s.kind === "world" ||
                    (s.kind === "trace"
                        ? (Signals.dimensions()[name] ?? 0) > (s.axis ?? 0)
                        : s.kind === "path"
                            ? Object.hasOwn(ep.paths, name)
                            : s.kind === "camera" && Dock.isImage(s.panel)
                                ? ep.cameras.includes(name)
                                : names[s.kind].includes(name))))
                throw Error("Unknown component in this view");
        }
    }
    Components.validate = validate;
    function patch(items, restore = false) {
        const next = restore ? new Map() : new Map(styles);
        for (const item of items) {
            const id = key(item);
            const values = Object.fromEntries(Object.entries(item).filter(([, v]) => v != null));
            if (Object.keys(values).every((k) => ["kind", "panel", "name", "axis"].includes(k)))
                next.delete(id);
            else
                next.set(id, { ...next.get(id), ...values });
        }
        if (next.size > 256)
            throw Error("Too many styled components");
        styles.clear();
        next.forEach((v, k) => styles.set(k, v));
    }
    Components.patch = patch;
    function copy(target, from) {
        const next = Components.settings().filter((s) => s.panel !== target);
        if (from) {
            for (const s of Components.settings())
                if (s.panel === from) {
                    const item = { ...s, panel: target };
                    if (target === "scene") {
                        delete item.yaw;
                        delete item.pitch;
                        delete item.zoom;
                    }
                    next.push(item);
                }
            if (from === "scene" && target !== "scene") {
                let world = next.find((s) => s.panel === target && s.kind === "world");
                if (!world) {
                    world = { panel: target, kind: "world" };
                    next.push(world);
                }
                Object.assign(world, { yaw, pitch, zoom });
            }
        }
        patch(next, true);
    }
    Components.copy = copy;
    const storage = () => "robotops.styles:" +
        JSON.stringify([remoteMachine, current().id, current().revision]);
    function load(ep) {
        Preferences.collapse();
        styles.clear();
        if (ep.workspace)
            return;
        try {
            const value = sessionStorage.getItem(storage());
            if (value) {
                patch(JSON.parse(value), true);
                return;
            }
        }
        catch {
            /* local tab storage may be disabled */
        }
        patch(ep.view_info?.spec.styles ?? [], true);
    }
    Components.load = load;
    function save() {
        if (Live.temporary())
            return;
        if (current().workspace)
            document.dispatchEvent(new Event("signal-settings"));
        else
            try {
                Images.saveTab();
                sessionStorage.setItem(storage(), JSON.stringify(Components.settings()));
            }
            catch {
                /* in memory */
            }
    }
    Components.save = save;
    function refresh() {
        Signals.recolor();
        restyleScene();
    }
    Components.refresh = refresh;
    function options(panel) {
        if (!e)
            return [];
        const ep = current(), names = available(ep);
        if (Dock.isImage(panel))
            return photos
                .filter((p) => (panel === "image"
                ? Images.primary(p.name)
                : Images.settings()[panel] === p.name) && canOverlay(ep, p.name))
                .map((p) => ({ panel, kind: "camera", name: p.name }));
        if (Dock.isScene(panel)) {
            const layer = (kind, list) => list.map((name) => ({ panel, kind, name }));
            return [
                { panel, kind: "world" },
                ...layer("cloud", names.cloud),
                ...layer("layer", names.layer),
                ...layer("path", Object.keys(ep.paths)),
                ...layer("hand", names.hand),
                ...layer("skeleton", names.skeleton),
                ...layer("camera", names.camera),
            ];
        }
        if (Dock.isSignal(panel))
            return (Signals.settings()[panel]?.series ?? []).map((s) => ({
                panel,
                kind: "trace",
                name: s.signal,
                axis: s.axis,
            }));
        return [];
    }
    Components.options = options;
    function selectable(element, target) {
        element.classList.add("component-label");
        element.tabIndex = 0;
        element.setAttribute("role", "button");
        element.onpointerdown = (ev) => ev.stopPropagation();
        element.onclick = (ev) => {
            ev.stopPropagation();
            Preferences.select(target);
        };
        element.onkeydown = (ev) => {
            if (ev.key === "Enter" || ev.key === " ") {
                ev.preventDefault();
                ev.stopPropagation();
                element.click();
            }
        };
    }
    Components.selectable = selectable;
})(Components || (Components = {}));
// Language belongs to this installation. The Inspector edits one selected target.
var Preferences;
(function (Preferences) {
    Preferences.canReload = () => true;
    const tr = (en, ko) => (isKorean ? ko : en);
    function embed(root, signal) {
        const language = el("select"), group = el("div", undefined, "pref-group"), label = el("label", ui("Language")), status = el("small");
        language.id = "pref-language";
        language.add(new Option("English", "en"));
        language.add(new Option("한국어", "ko"));
        language.value = appearance.language;
        label.append(language);
        group.append(label, el("p", ui("Language changes reload the view. Recorded text stays unchanged.")), status);
        root.append(group);
        language.onchange = async () => {
            if (!Preferences.canReload()) {
                language.value = appearance.language;
                status.textContent = ui("Saving. Try again when complete.");
                return;
            }
            language.disabled = true;
            try {
                const reply = await fetch("preferences", {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json",
                        "X-RobotOps-Workspace": "1",
                    },
                    body: JSON.stringify({ language: language.value }),
                    signal,
                });
                if (!reply.ok)
                    throw Error();
                location.reload();
            }
            catch {
                language.disabled = false;
                language.value = appearance.language;
                status.textContent = ui("Save failed. Try again.");
            }
        };
    }
    Preferences.embed = embed;
    const rail = el("section");
    rail.id = "displayPanel";
    rail.setAttribute("aria-label", tr("Properties", "속성"));
    rail.hidden = true;
    document.body.append(rail);
    let selected;
    function collapse() {
        selected = undefined;
        if (rail.hidden)
            return;
        rail.hidden = true;
        rail.replaceChildren();
        document.body.classList.remove("preferences-open");
        document
            .querySelectorAll(".inspecting")
            .forEach((el) => el.classList.remove("inspecting"));
        window.dispatchEvent(new Event("resize"));
    }
    Preferences.collapse = collapse;
    document.addEventListener("keydown", (ev) => {
        if (ev.key === "Escape" && !document.querySelector("dialog[open]"))
            collapse();
    });
    document.addEventListener("click", (ev) => {
        if (!rail.hidden &&
            !ev.target.closest("#displayPanel, .component-label, .ws-handle, dialog, .agent-button"))
            collapse();
    });
    const kinds = {
        world: ui("World coordinates"),
        cloud: ui("Point cloud"),
        layer: tr("Layer", "레이어"),
        path: tr("Trajectory", "궤적"),
        hand: tr("Hand skeleton", "손 골격"),
        skeleton: tr("Skeleton", "골격"),
        camera: ui("Camera"),
        trace: ui("Signals"),
    };
    function open(panel) {
        if (selected?.panel === panel && selected.kind === "world")
            return collapse();
        const first = Components.options(panel)[0];
        if (first)
            select(first);
    }
    Preferences.open = open;
    function sync() {
        if (!selected)
            return;
        const target = selected;
        if (!document.querySelector('#board [data-panel="' + target.panel + '"]'))
            return collapse();
        const list = Components.options(target.panel);
        const next = list.find((t) => t.kind === target.kind &&
            t.name === target.name &&
            t.axis === target.axis) ?? list[0];
        if (next)
            select(next);
        else
            collapse();
    }
    Preferences.sync = sync;
    function select(target) {
        const { panel, kind, name, axis } = target;
        const choices = Components.options(panel);
        const index = choices.findIndex((t) => t.kind === kind && t.name === name && t.axis === axis);
        if (index < 0)
            return;
        selected = target;
        Assistant.collapse();
        const bar = el("div", undefined, "pref-head"), close = el("button", "×");
        close.ariaLabel = ui("Close");
        close.onclick = collapse;
        bar.append(el("strong", Dock.title(panel)), close);
        const group = el("div", undefined, "pref-group"), picker = el("select");
        picker.id = "componentPick";
        picker.ariaLabel = tr("Component", "구성 요소");
        choices.forEach((t, j) => picker.add(new Option(kinds[t.kind] +
            (t.name ? " · " + t.name : "") +
            (t.axis != null ? " [" + t.axis + "]" : ""), String(j))));
        picker.selectedIndex = index;
        picker.onchange = () => select(choices[picker.selectedIndex]);
        group.append(picker);
        const style = Components.get(panel, kind, name, axis);
        function change(update, persist = true) {
            Components.patch([{ ...target, ...update }]);
            Components.refresh();
            if (persist)
                Components.save();
        }
        function row(key, title, control) {
            control.id = "pref-" + key;
            const label = el("label", title);
            label.append(control);
            group.append(label);
        }
        function check(key, title, fallback) {
            const field = el("input");
            field.type = "checkbox";
            field.checked = style[key] ?? fallback;
            field.onchange = () => change({ [key]: field.checked });
            row(key, title, field);
        }
        function range(key, title, base, min, max, step = 1) {
            const field = el("input"), box = el("span"), value = el("output");
            Object.assign(field, {
                type: "range",
                min,
                max,
                step,
                value: style[key] ?? base,
            });
            field.id = "pref-" + key;
            value.value = field.value;
            field.oninput = () => {
                value.value = field.value;
                change({ [key]: field.valueAsNumber }, false);
            };
            field.onchange = () => change({ [key]: field.valueAsNumber });
            box.append(field, value);
            row(key + "-row", title, box);
        }
        function choice(key, title, base, choices) {
            const field = el("select");
            for (const [k, v] of Object.entries(choices))
                field.add(new Option(v, k));
            field.value = style[key] ?? base;
            field.onchange = () => change({ [key]: field.value });
            row(key, title, field);
        }
        function color(key, title, base) {
            const field = el("input");
            field.type = "color";
            field.value = Components.color(style[key], base);
            field.oninput = () => change({ [key]: field.value }, false);
            field.onchange = () => change({ [key]: field.value });
            row(key, title, field);
        }
        const trail = (base) => choice("trail", ui("Trail"), base, {
            "0": ui("Off"),
            "30": ui("Last 30 rows"),
            "90": ui("Last 90 rows"),
            all: ui("All"),
        });
        if (kind === "world") {
            choice("up", ui("Up axis"), appearance.up, {
                auto: ui("Auto · Dataset"),
                z: "+Z · ROS",
                y: "+Y · OpenGL",
                down: "−Y · OpenCV",
            });
            check("grid", ui("Floor grid"), appearance.grid);
            check("axes", ui("XYZ axes"), appearance.axes);
            choice("origin", tr("Axes origin", "축 원점"), "center", {
                center: tr("Scene center", "장면 중심"),
                zero: tr("World origin", "월드 원점"),
            });
            group.append(el("p", ui("Display only. Source coordinates and camera calibration stay unchanged.")));
        }
        else if (kind === "camera") {
            if (Dock.isImage(panel)) {
                check("overlay", ui("Reproject"), $("overlayOn").checked);
                check("skeleton", tr("Skeleton", "골격"), $("skeletonOn").checked);
                trail($("trail").value);
            }
            else {
                choice("mode", ui("Camera frustum"), panel !== "scene" ? "image" : $("lensMode").value, {
                    image: ui("Image + outline"),
                    wire: ui("Outline only"),
                    off: ui("Off"),
                });
                range("depth", tr("Depth (cm)", "깊이 (cm)"), panel !== "scene" ? 35 : +$("lensDepth").value, 5, 100, 5);
            }
        }
        else if (kind === "layer") {
            check("visible", tr("Visible", "표시"), true);
        }
        else if (kind === "trace") {
            color("color", tr("Color", "색상"), Signals.palette(index));
            range("width", tr("Line width", "선 굵기"), 1.5, 1, 10, 0.5);
        }
        else {
            check("visible", tr("Visible", "표시"), true);
            if (kind === "cloud") {
                color("color", ui("Point color"), appearance.cloud);
                range("size", ui("Point size"), appearance.size, 1, 24);
                range("opacity", tr("Opacity", "불투명도"), 1, 0, 1, 0.05);
            }
            else {
                const base = kind === "skeleton" ? "#63ecca" : pathColor(name);
                color("color", ui("Lines"), Components.color(appearance.line, base));
                color("point", ui("Points"), Components.color(appearance.point, kind === "skeleton" ? "#ffcb76" : base));
                range("size", ui("Marker size"), (6 * appearance.markers) / 100, 1, 24);
                if (kind === "path") {
                    range("width", tr("Line width", "선 굵기"), 1, 1, 10);
                    trail("all");
                }
            }
        }
        const reset = el("button", tr("Reset this component", "이 항목 초기화"), "pref-reset");
        reset.onclick = () => {
            change({});
            select(target);
        };
        rail.replaceChildren(bar, group, reset);
        document
            .querySelectorAll(".inspecting")
            .forEach((el) => el.classList.remove("inspecting"));
        document
            .querySelector('#board [data-panel="' + panel + '"]')
            ?.classList.add("inspecting");
        rail.hidden = false;
        document.body.classList.add("preferences-open");
        window.dispatchEvent(new Event("resize"));
    }
    Preferences.select = select;
})(Preferences || (Preferences = {}));
