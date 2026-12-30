// Generated from frontend/src/preferences.ts. Run npm run build in frontend.
"use strict";
// This panel stays outside the dataset layout and always writes to the local host.
var Preferences;
(function (Preferences) {
    Preferences.canReload = () => true;
    Preferences.button = `<button class="display-toggle" title="${ui("Display settings")}" aria-label="${ui("Display settings")}" aria-controls="displayPanel" aria-expanded="false"><svg aria-hidden="true" width="17" height="17" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M2 5h5m4 0h7M2 15h9m4 0h3"/><circle cx="9" cy="5" r="2.3"/><circle cx="13" cy="15" r="2.3"/></svg>${isKorean ? "화면" : "Display"}</button>`;
    document.querySelector("header").insertAdjacentHTML("beforeend", Preferences.button);
    const panel = el("section");
    panel.id = "displayPanel";
    panel.setAttribute("aria-label", ui("Display settings"));
    panel.hidden = true;
    document.body.append(panel);
    const heading = el("div", undefined, "pref-head"), close = el("button", "×");
    close.ariaLabel = ui("Close");
    heading.append(el("strong", ui("Display settings")), close);
    const status = el("small", undefined, "pref-status");
    status.setAttribute("role", "status");
    panel.append(heading);
    let opener = null;
    function embed(root, signal) {
        if (!panel.hidden)
            show(false);
        root.append(panel);
        panel.hidden = false;
        signal.addEventListener("abort", () => {
            panel.hidden = true;
            document.body.append(panel);
        }, { once: true });
    }
    Preferences.embed = embed;
    function collapse() {
        if (panel.parentElement === document.body && !panel.hidden)
            show(false);
    }
    Preferences.collapse = collapse;
    function show(open) {
        panel.hidden = !open;
        document.body.classList.toggle("preferences-open", open);
        document
            .querySelectorAll(".display-toggle")
            .forEach((b) => b.setAttribute("aria-expanded", String(open)));
        if (open)
            close.focus();
        else
            opener?.focus();
        window.dispatchEvent(new Event("resize"));
    }
    document.addEventListener("click", (ev) => {
        const b = ev.target.closest(".display-toggle");
        if (b) {
            if (panel.hidden)
                Assistant.collapse();
            opener = b;
            show(panel.hidden);
        }
    });
    close.onclick = () => show(false);
    document.addEventListener("keydown", (ev) => {
        if (panel.parentElement === document.body &&
            !panel.hidden &&
            ev.key === "Escape" &&
            !document.querySelector("dialog[open]"))
            show(false);
    });
    // Send only the edited properties. Serializing prevents a slow request from
    // overwriting the most recent color, including while a language reload waits.
    let queue = Promise.resolve(), revision = 0;
    const dirty = new Set();
    function save(...keys) {
        keys.forEach((key) => dirty.add(key));
        const serial = ++revision;
        status.textContent = ui("Saving…");
        queue = queue
            .then(async () => {
            if (serial !== revision)
                return;
            const patch = Object.fromEntries([...dirty].map((k) => [k, appearance[k]]));
            const r = await fetch("preferences", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-RobotOps-Workspace": "1",
                },
                body: JSON.stringify(patch),
                keepalive: true,
            });
            if (!r.ok)
                throw Error();
            if (serial !== revision)
                return;
            dirty.clear();
            status.textContent = ui("Saved locally");
            if ("language" in patch) {
                if (panel.parentElement === document.body)
                    sessionStorage.setItem("robotops.reopenSettings", "1");
                location.reload();
            }
        })
            .catch(() => {
            if (serial !== revision)
                return;
            status.textContent = ui("Save failed. Try again.");
            language.disabled = false;
            language.value = appearance.language =
                document.documentElement.lang === "ko" ? "ko" : "en";
            dirty.delete("language");
        });
    }
    // Reusable sections and labeled controls for additional viewer preferences.
    function group(title) {
        const box = el("div", undefined, "pref-group");
        box.append(el("h3", title));
        panel.append(box);
        return box;
    }
    function row(parent, title, field) {
        const label = el("label", title);
        label.append(field);
        parent.append(label);
    }
    function select(parent, key, title, options) {
        const field = el("select");
        field.id = "pref-" + key;
        for (const [value, name] of Object.entries(options))
            field.add(new Option(name, value));
        field.value = appearance[key];
        field.onchange = () => {
            if (key === "language") {
                if (!Preferences.canReload()) {
                    field.value = appearance.language;
                    status.textContent = ui("Saving. Try again when complete.");
                    return;
                }
                field.disabled = true;
            }
            appearance[key] = field.value;
            if (key === "up")
                restyleScene();
            save(key);
        };
        row(parent, title, field);
        return field;
    }
    const general = group(ui("Interface"));
    const language = select(general, "language", ui("Language"), {
        en: "English",
        ko: "한국어",
    });
    general.append(el("p", ui("Language changes reload the view. Recorded text stays unchanged.")));
    const space = group(ui("World coordinates"));
    const up = select(space, "up", ui("Up axis"), {
        auto: ui("Auto · Dataset"),
        z: "+Z · ROS",
        y: "+Y · OpenGL",
        down: "−Y · OpenCV",
    });
    const sync = [() => (up.value = appearance.up)];
    for (const key of ["grid", "axes"]) {
        const field = el("input");
        field.id = "pref-" + key;
        field.type = "checkbox";
        sync.push(() => (field.checked = appearance[key]));
        field.onchange = () => {
            appearance[key] = field.checked;
            restyleScene();
            save(key);
        };
        row(space, key === "grid" ? ui("Floor grid") : ui("XYZ axes"), field);
    }
    space.append(el("p", ui("Display only. Source coordinates and camera calibration stay unchanged.")), el("p", ui("Camera space uses the camera axes.")));
    function color(parent, key, name, index = 0) {
        const swatch = el("input");
        swatch.type = "color";
        swatch.ariaLabel = name;
        swatch.title = name;
        swatch.id = "pref-" + (key === "traces" ? "trace-" + index : key);
        const controls = el("div", undefined, "pref-swatch");
        const auto = el("button", "Auto");
        auto.title = ui("Original colors");
        if (key === "line" || key === "point") {
            controls.append(auto);
            auto.onclick = () => {
                appearance[key] = "auto";
                refresh();
                restyleScene();
                save(key);
            };
        }
        function refresh() {
            const value = key === "traces" ? appearance.traces[index] : appearance[key];
            swatch.value = value === "auto" ? palette[0] : value;
            auto.setAttribute("aria-pressed", String(value === "auto"));
        }
        sync.push(refresh);
        swatch.oninput = () => {
            if (key === "traces") {
                appearance.traces[index] = swatch.value;
                Signals.recolor();
            }
            else {
                appearance[key] = swatch.value;
                auto.setAttribute("aria-pressed", "false");
                restyleScene();
                if (key === "cloud")
                    document.dispatchEvent(new Event("cloud-style"));
            }
        };
        swatch.onchange = () => save(key);
        if (key === "traces")
            parent.append(swatch);
        else {
            controls.append(swatch);
            const label = el("div", undefined, "pref-row");
            label.append(el("span", name), controls);
            parent.append(label);
        }
    }
    function slider(parent, key, title, min, max, step, unit) {
        const control = el("input"), box = el("span"), value = el("output");
        control.type = "range";
        control.id = "pref-" + key;
        control.ariaLabel = title;
        Object.assign(control, { min, max, step });
        function refresh() {
            control.value = String(appearance[key]);
            value.textContent = control.value + unit;
        }
        sync.push(refresh);
        control.oninput = () => {
            appearance[key] = control.valueAsNumber;
            refresh();
            restyleScene();
            if (key === "size")
                document.dispatchEvent(new Event("cloud-style"));
        };
        control.onchange = () => save(key);
        box.append(control, value);
        row(parent, title, box);
    }
    const lines = group(ui("Paths and markers"));
    color(lines, "line", ui("Lines"));
    color(lines, "point", ui("Points"));
    slider(lines, "markers", ui("Marker size"), 25, 300, 5, "%");
    const cloud = group(ui("Point cloud"));
    color(cloud, "cloud", ui("Point color"));
    slider(cloud, "size", ui("Point size"), 1, 12, 1, " px");
    const traces = group(ui("Trace colors")), strip = el("div", undefined, "pref-traces");
    traces.append(strip, el("p", ui("By series order, across all charts.")));
    appearance.traces.forEach((_, j) => color(strip, "traces", ui("Signals") + " " + (j + 1), j));
    const reset = el("button", ui("Restore display defaults"), "pref-reset");
    panel.append(reset, status);
    reset.onclick = () => {
        const { language: _, traces, ...others } = displayDefaults;
        Object.assign(appearance, others);
        appearance.traces.splice(0, traces.length, ...traces);
        sync.forEach((f) => f());
        restyleScene();
        document.dispatchEvent(new Event("cloud-style"));
        Signals.recolor();
        save("traces", ...Object.keys(others));
    };
    sync.forEach((f) => f());
    if (sessionStorage.getItem("robotops.reopenSettings")) {
        sessionStorage.removeItem("robotops.reopenSettings");
        show(true);
    }
})(Preferences || (Preferences = {}));
