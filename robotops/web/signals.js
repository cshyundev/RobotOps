// Generated from frontend/src/signals.ts. Run npm run build in frontend.
"use strict";
// Chart configuration is stored in source names. Capture timestamps use
// relative seconds only for display, like the viewer's original signal picker.
var Signals;
(function (Signals) {
    const colors = appearance.traces;
    Signals.palette = (index) => colors[index % colors.length];
    let pending = {};
    let windows = {};
    const columns = new Map();
    // A column can be bound to several views. Preserve the integer origin for exact rows.
    function cachedColumn(s, origin) {
        const id = JSON.stringify([s.signal, s.axis, origin?.toString()]);
        const old = columns.get(id);
        if (old)
            return old;
        const result = column(s, origin);
        columns.set(id, result);
        return result;
    }
    function releaseColumns() {
        const used = new Set([...charts.values()].flatMap((c) => c.columns()));
        for (const [k, v] of columns)
            if (!used.has(v))
                columns.delete(k);
    }
    const charts = new Map();
    const display = (key) => key.startsWith("capture_ts_ns.") ? key + " Δs" : key;
    const source = (key) => key.replace(/^(capture_ts_ns\..*) Δs$/, "$1");
    const same = (a, b) => a.signal === b.signal && a.axis === b.axis;
    const label = (s) => display(s.signal) + " [" + s.axis + "]";
    function column(s, origin) {
        const key = display(s.signal);
        const exact = exactRows(key)?.map((row) => row[s.axis]);
        let min = Infinity, max = -Infinity;
        let range = "";
        let data;
        if (exact) {
            let lo = BigInt(exact[0]), hi = lo;
            const offset = origin ?? lo;
            data = exact.map((text) => {
                const value = BigInt(text);
                if (value < lo)
                    lo = value;
                if (value > hi)
                    hi = value;
                return Number(value - offset);
            });
            min = Number(lo - offset);
            max = Number(hi - offset);
            range = "MIN " + lo + "   MAX " + hi;
        }
        else {
            data = current().signals[key].map((row) => row[s.axis]);
            for (const v of data)
                if (v !== null && Number.isFinite(v)) {
                    min = Math.min(min, v);
                    max = Math.max(max, v);
                }
            range = Number.isFinite(min)
                ? "MIN " + numberText(min, 4) + "   MAX " + numberText(max, 4)
                : ui("No valid values");
        }
        return {
            data,
            min,
            max,
            range,
            at: (index) => exact?.[index] ?? numberText(data[index], 5),
        };
    }
    class Chart {
        id;
        panel;
        spec = { series: [], scale: "shared" };
        dispose() {
            if (this.cache)
                this.cache.width = this.cache.height = 0;
            this.cache = null;
            this.lines = [];
        }
        columns() {
            return this.lines;
        }
        channel;
        axis;
        value;
        readout;
        plot;
        legend;
        compare;
        lines = [];
        window;
        rangeButton = el("button", "", "plot-range");
        cache = null;
        bounds = [];
        numbers = [];
        constructor(id, panel) {
            this.id = id;
            this.panel = panel;
            this.channel = panel.querySelector(".channel");
            this.axis = panel.querySelector(".dim");
            this.value = panel.querySelector(".signal-value");
            this.readout = panel.querySelector(".readout");
            this.plot = panel.querySelector(".plot");
            this.legend = panel.querySelector(".trace-legend");
            this.compare = panel.querySelector(".compare");
            this.compare.onclick = () => picker(this);
            this.channel.onchange = () => this.select(0);
            this.axis.onchange = () => this.select(Number(this.axis.value));
            if (location.pathname.endsWith("/workspace")) {
                panel.querySelector(".plot-range")?.remove();
                this.compare.after(this.rangeButton);
                this.rangeButton.onclick = () => this.pickRange();
            }
            this.plot.onclick = (ev) => {
                const { first, last } = this.window ?? { first: 0, last: n - 1 };
                stop();
                setFrame(first +
                    Math.max(0, Math.min(1, (ev.offsetX - 16) / Math.max(1, this.plot.clientWidth - 32))) *
                        (last - first));
            };
        }
        range(value) {
            this.window =
                value &&
                    value.first < value.last &&
                    value.last < n &&
                    (value.first || value.last !== n - 1)
                    ? value
                    : undefined;
            this.cache = null;
            this.rangeButton.disabled = n < 2;
            this.rangeButton.textContent = this.window
                ? `${this.window.first}–${this.window.last}`
                : isKorean
                    ? "범위"
                    : "Range";
            this.rangeButton.title = isKorean
                ? "그래프 표시 구간"
                : "Visible row range";
        }
        pickRange() {
            stop();
            const box = el("dialog", undefined, "dock-dialog"), form = el("form");
            const { first, last } = this.window ?? { first: 0, last: n - 1 };
            const field = (label, v) => {
                const item = el("label", label), input = el("input");
                input.type = "number";
                input.required = true;
                input.min = "0";
                input.max = String(n - 1);
                input.value = String(v);
                item.append(input);
                form.append(item);
                return input;
            };
            const lo = field(isKorean ? "시작 행" : "First row", first), hi = field(isKorean ? "끝 행" : "Last row", last);
            const sync = () => {
                lo.max = String(hi.valueAsNumber - 1);
                hi.min = String(lo.valueAsNumber + 1);
            };
            lo.oninput = hi.oninput = sync;
            sync();
            const apply = el("button", isKorean ? "적용" : "Apply"), all = el("button", isKorean ? "전체" : "All rows");
            const update = (v) => {
                this.range(v);
                this.draw();
                box.close();
                document.dispatchEvent(new Event("viewport-change"));
            };
            form.onsubmit = (ev) => {
                ev.preventDefault();
                update({ first: lo.valueAsNumber, last: hi.valueAsNumber });
            };
            all.type = "button";
            all.onclick = () => update();
            form.append(apply, all);
            box.append(form);
            box.onclose = () => box.remove();
            document.body.append(box);
            box.showModal();
        }
        select(axis) {
            // Replacing the primary trace preserves other comparisons.
            const head = { signal: source(this.channel.value), axis };
            this.set({
                ...this.spec,
                series: [
                    head,
                    ...this.spec.series.slice(1).filter((x) => !same(head, x)),
                ],
            }, true);
        }
        configure(keys, index) {
            this.channel.replaceChildren(...keys.map((key) => new Option(key, key)));
            this.channel.disabled =
                this.axis.disabled =
                    this.compare.disabled =
                        !keys.length;
            this.set({
                series: keys.length
                    ? [{ signal: source(keys[index % keys.length]), axis: 0 }]
                    : [],
                scale: "shared",
            });
        }
        set(spec, save = false) {
            const ep = current();
            for (const s of spec.series) {
                const key = display(s.signal);
                if (!Object.hasOwn(ep.signals, key) ||
                    !Number.isInteger(s.axis) ||
                    s.axis < 0 ||
                    s.axis >= ep.signals[key][0].length)
                    throw Error(ui("Signal or axis unavailable."));
            }
            this.spec = spec;
            this.cache = null;
            const first = spec.series[0];
            this.channel.value = first ? display(first.signal) : "";
            this.axis.replaceChildren(...(first
                ? ep.signals[this.channel.value][0].map((_, k) => new Option("[" + k + "]", String(k)))
                : []));
            this.axis.hidden = this.axis.options.length < 2;
            if (first)
                this.axis.value = String(first.axis);
            const wide = spec.series.map((s) => exactRows(display(s.signal)));
            const mixed = wide.some(Boolean) && !wide.every(Boolean);
            const independent = spec.scale === "independent" || mixed;
            const origin = !independent && wide[0] ? BigInt(wide[0][0][first.axis]) : undefined;
            this.lines = spec.series.map((s) => cachedColumn(s, origin));
            releaseColumns();
            if (this.id === "signal")
                plots = this.lines[0]?.data ?? [];
            const visible = this.lines.filter((_, j) => !spec.series[j].hidden);
            const lo = Math.min(...visible.map((x) => x.min)), hi = Math.max(...visible.map((x) => x.max));
            this.bounds = this.lines.map((line) => independent ? [line.min, line.max] : [lo, hi]);
            const multi = spec.series.length > 1;
            this.legend.replaceChildren();
            this.legend.hidden = !multi;
            this.value.hidden = multi;
            this.numbers = [];
            if (multi) {
                const badge = el("small", independent ? ui("Individual scales") : ui("Shared scale"));
                if (mixed)
                    badge.title = ui("Exact integers and floating point values use separate scales.");
                this.legend.append(badge);
                spec.series.forEach((s, j) => {
                    const toggle = el("button"), number = el("span");
                    toggle.title =
                        label(s) + " · " + this.lines[j].range + ui(" · Click to toggle");
                    toggle.style.color = this.color(j);
                    toggle.setAttribute("aria-pressed", String(!s.hidden));
                    const swatch = el("span", "●", "trace-style");
                    swatch.style.color = this.color(j);
                    swatch.title = ui("Display settings");
                    Components.selectable(swatch, {
                        panel: this.id,
                        kind: "trace",
                        name: s.signal,
                        axis: s.axis,
                    });
                    this.legend.append(swatch);
                    toggle.append(el("b", label(s)), number);
                    this.numbers.push(number);
                    toggle.onclick = () => {
                        if (!s.hidden && visible.length === 1)
                            return;
                        this.set({
                            ...spec,
                            series: spec.series.map((x, k) => j === k ? { ...x, hidden: !x.hidden } : x),
                        }, true);
                    };
                    this.legend.append(toggle);
                });
            }
            this.draw();
            if (save)
                changed();
        }
        style(j) {
            const s = this.spec.series[j];
            return Components.get(this.id, "trace", s.signal, s.axis);
        }
        color(j) {
            return Components.color(this.style(j).color, Signals.palette(j));
        }
        recolor() {
            this.cache = null;
            this.legend
                .querySelectorAll("button,.trace-style")
                .forEach((b, j) => (b.style.color = this.color(Math.floor(j / 2))));
            this.draw();
        }
        draw(force = false) {
            if (!this.panel.closest(".ws-pane") ||
                (!force && !Dock.inView(this.panel)))
                return;
            const [ctx, w, h] = canvas(this.plot);
            const lines = this.lines;
            if (!lines.length) {
                this.value.textContent = ui("No numeric channels");
                this.readout.textContent = ui("Only images and intervals are available");
                return;
            }
            const series = this.spec.series;
            const primary = series.findIndex((s) => !s.hidden);
            const { first, last } = this.window ?? { first: 0, last: n - 1 };
            const x = (k) => 16 + ((w - 32) * (k - first)) / Math.max(1, last - first);
            const y = (v, j) => {
                const [lo, hi] = this.bounds[j], f = Number.isFinite(hi - lo) ? 1 : 0.5;
                return hi === lo
                    ? h / 2
                    : h - 12 - ((v * f - lo * f) / (hi * f - lo * f)) * (h - 26);
            };
            this.cache = paintLayer(ctx, this.cache, (c) => {
                c.strokeStyle = "#303c45";
                for (let k = 0; k <= 4; k++) {
                    c.beginPath();
                    c.moveTo(16, 12 + (k * (h - 24)) / 4);
                    c.lineTo(w - 16, 12 + (k * (h - 24)) / 4);
                    c.stroke();
                }
                lines.forEach((line, j) => {
                    if (series[j].hidden)
                        return;
                    c.strokeStyle = this.color(j);
                    c.lineWidth = this.style(j).width ?? 1.5;
                    c.beginPath();
                    let on = false;
                    // Keep first, extrema and last samples per pixel in temporal order.
                    // Never draw across a missing sample.
                    const point = (k) => {
                        c[on ? "lineTo" : "moveTo"](x(k), y(line.data[k], j));
                        on = true;
                    };
                    const step = Math.max(1, Math.floor((last - first + 1) / Math.max(1, w - 32)));
                    for (let k = first; k <= last;) {
                        const end = Math.min(last + 1, k + step);
                        while (k < end) {
                            if (!Number.isFinite(line.data[k])) {
                                on = false;
                                k++;
                                continue;
                            }
                            const start = k;
                            let low = k, high = k;
                            for (k++; k < end && Number.isFinite(line.data[k]); k++) {
                                if (line.data[k] < line.data[low])
                                    low = k;
                                if (line.data[k] > line.data[high])
                                    high = k;
                            }
                            point(start);
                            const a = Math.min(low, high), b = Math.max(low, high);
                            if (a > start && a < k - 1)
                                point(a);
                            if (b > a && b < k - 1)
                                point(b);
                            if (k - 1 > start)
                                point(k - 1);
                        }
                    }
                    c.stroke();
                    if (j === primary) {
                        c.fillStyle = "#ffb966";
                        // Dense validation markers must not repaint the trace itself.
                        const dense = issues.length * 5 > w;
                        for (const k of issues)
                            if (k >= first && k <= last && Number.isFinite(line.data[k]))
                                if (dense)
                                    c.fillRect(x(k) - 1, h - 6, 2, 3);
                                else
                                    c.fillRect(x(k) - 1, y(line.data[k], j) - 2, 4, 4);
                    }
                });
            });
            ctx.fillStyle = "#e1f5ef";
            if (i >= first && i <= last)
                ctx.fillRect(x(i), 6, 1, h - 12);
            lines.forEach((line, j) => {
                const v = line.data[i];
                if (this.numbers[j])
                    this.numbers[j].textContent = line.at(i);
                if (i < first ||
                    i > last ||
                    series[j].hidden ||
                    v === null ||
                    !Number.isFinite(v))
                    return;
                ctx.fillStyle = this.color(j);
                ctx.beginPath();
                ctx.arc(x(i), y(v, j), 3.5, 0, Math.PI * 2);
                ctx.fill();
            });
            this.value.textContent = lines[primary].at(i);
            const key = display(series[primary].signal);
            this.readout.textContent =
                lines[primary].range +
                    "   ·   " +
                    (lines.length > 1 ? label(series[primary]) : rowText(key, i, 8));
        }
    }
    function picker(chart) {
        const dialog = el("dialog", undefined, "dock-dialog trace-picker");
        let chosen = chart.spec.series.map((s) => ({ ...s }));
        const search = el("input"), selected = el("input"), only = el("label", ui("Selected only")), list = el("div", undefined, "trace-list"), scale = el("select"), status = el("small"), clear = el("button", ui("Clear selection")), ok = el("button", ui("Apply")), cancel = el("button", ui("Cancel"));
        search.type = "search";
        search.placeholder = ui("Search by signal name or axis");
        search.ariaLabel = ui("Find signals");
        selected.type = "checkbox";
        only.prepend(selected);
        scale.add(new Option(ui("Shared scale · Compare values"), "shared"));
        scale.add(new Option(ui("Individual scales · Compare trends"), "independent"));
        scale.ariaLabel = ui("Y-axis scale");
        scale.value = chart.spec.scale;
        const choices = Object.keys(current().signals).flatMap((key) => current().signals[key][0].map((_, axis) => ({
            signal: source(key),
            axis,
        })));
        function counter() {
            status.textContent =
                chosen.length +
                    " / " +
                    choices.length +
                    ui(" selected · First trace is the reference");
            ok.disabled = chosen.length === 0;
        }
        function populate() {
            const q = search.value.trim().toLowerCase();
            list.replaceChildren();
            for (const c of choices) {
                const title = label(c), pick = chosen.find((x) => same(x, c));
                if (!title.toLowerCase().includes(q) || (selected.checked && !pick))
                    continue;
                const row = el("label", title), box = el("input");
                box.type = "checkbox";
                box.checked = !!pick;
                box.onchange = () => {
                    if (box.checked) {
                        chosen.push(c);
                    }
                    else
                        chosen = chosen.filter((x) => !same(x, c));
                    if (selected.checked)
                        populate();
                    else
                        counter();
                };
                row.prepend(box);
                list.append(row);
            }
            if (!list.childElementCount)
                list.append(el("small", ui("No matching signals.")));
            counter();
        }
        search.oninput = selected.onchange = populate;
        clear.onclick = () => {
            chosen = [];
            selected.checked = false;
            populate();
        };
        cancel.onclick = () => dialog.close();
        ok.onclick = () => {
            if (!chosen.length)
                return;
            if (chosen.every((s) => s.hidden))
                chosen[0].hidden = false;
            chart.set({
                series: chosen,
                scale: scale.value === "shared" ? "shared" : "independent",
            }, true);
            dialog.close();
        };
        ok.className = "apply";
        const row = el("div", undefined, "trace-actions");
        row.append(only, clear);
        dialog.append(el("h2", ui("Compare & filter signals")), search, row, list, status, scale, ok, cancel);
        dialog.onclose = () => dialog.remove();
        document.body.append(dialog);
        populate();
        dialog.showModal();
    }
    let template;
    function init() {
        template = $("signalPanel").cloneNode(true);
        template.querySelectorAll("[id]").forEach((n) => n.removeAttribute("id"));
        charts.set("signal", new Chart("signal", $("signalPanel")));
    }
    Signals.init = init;
    function panel(id) {
        const known = charts.get(id);
        if (known)
            return known.panel;
        const node = template.cloneNode(true);
        node.id = id + "Panel";
        const chart = new Chart(id, node);
        charts.set(id, chart);
        chart.configure(keys, Dock.ordinal(id) % Math.max(1, keys.length));
        if (pending[id])
            chart.set(pending[id]);
        chart.range(windows[id]);
        delete windows[id];
        delete pending[id];
        return node;
    }
    Signals.panel = panel;
    function retain(ids) {
        const keep = new Set(ids);
        for (const [id, c] of charts) {
            if (id === "signal" || keep.has(id))
                continue;
            if (c.spec.series.length)
                pending[id] = c.spec;
            if (c.window)
                windows[id] = c.window;
            c.dispose();
            charts.delete(id);
            c.panel.remove();
        }
        releaseColumns();
    }
    Signals.retain = retain;
    function remove(id) {
        if (id !== "signal") {
            charts.get(id)?.dispose();
            charts.delete(id);
        }
        delete pending[id];
        delete windows[id];
        releaseColumns();
    }
    Signals.remove = remove;
    function copy(id, from) {
        delete pending[id];
        delete windows[id];
        if (id === "signal") {
            const c = charts.get("signal");
            const src = from ? charts.get(from) : undefined;
            if (src)
                c.set(structuredClone(src.spec));
            else
                c.configure(keys, 0);
            c.range(src?.window);
            return;
        }
        if (!from)
            return;
        const c = charts.get(from);
        if (!c)
            return;
        pending[id] = structuredClone(c.spec);
        if (c.window)
            windows[id] = { ...c.window };
    }
    Signals.copy = copy;
    function ranges() {
        return {
            ...windows,
            ...Object.fromEntries([...charts]
                .filter(([, c]) => c.window)
                .map(([id, c]) => [id, c.window])),
        };
    }
    Signals.ranges = ranges;
    function restoreRanges(values = {}) {
        windows = { ...values };
        charts.forEach((c, id) => {
            c.range(values[id]);
            delete windows[id];
        });
    }
    Signals.restoreRanges = restoreRanges;
    function dimensions() {
        const ep = current();
        return Object.fromEntries(keys.map((key) => [source(key), ep.signals[key][0].length]));
    }
    Signals.dimensions = dimensions;
    function settings() {
        return {
            ...pending,
            ...Object.fromEntries([...charts]
                .filter(([, c]) => c.spec.series.length)
                .map(([id, c]) => [id, c.spec])),
        };
    }
    Signals.settings = settings;
    const storageKey = () => "robotops.graphs:" +
        (current().view_info
            ? JSON.stringify([remoteMachine, current().id, current().revision])
            : current().id);
    function fromTab(fallback) {
        try {
            const saved = sessionStorage.getItem(storageKey());
            if (saved) {
                restore(JSON.parse(saved));
                return;
            }
        }
        catch {
            /* stale tab settings */
        }
        restore(fallback);
    }
    Signals.fromTab = fromTab;
    function saveTab() {
        try {
            sessionStorage.setItem(storageKey(), JSON.stringify(settings()));
        }
        catch {
            /* optional */
        }
    }
    Signals.saveTab = saveTab;
    function changed() {
        Preferences.sync();
        if (Live.temporary())
            return;
        if (current().workspace)
            document.dispatchEvent(new Event("signal-settings"));
        else
            saveTab();
    }
    let keys = [];
    function load(sorted) {
        retain([]);
        pending = {};
        columns.clear();
        keys = sorted;
        restoreRanges();
        charts.get("signal").configure(keys, 0);
        if (!location.pathname.endsWith("/workspace"))
            fromTab({});
    }
    Signals.load = load;
    function restore(config, signal, axis = 0) {
        pending = { ...config };
        charts.forEach((chart, id) => {
            delete pending[id];
            const index = Dock.ordinal(id);
            const spec = config[id] ??
                (id === "signal" && signal
                    ? { series: [{ signal, axis }], scale: "shared" }
                    : null);
            if (!spec)
                chart.configure(keys, index % Math.max(1, keys.length));
            else if (!spec.series.length || spec.series.every((s) => s.hidden))
                throw Error(ui("Invalid signal settings"));
            else if (JSON.stringify(spec) !== JSON.stringify(chart.spec) ||
                chart.panel.querySelector("select").options.length !== keys.length) {
                chart.configure(keys, index);
                chart.set(spec);
            }
        });
    }
    Signals.restore = restore;
    function recolor() {
        for (const c of charts.values())
            c.recolor();
    }
    Signals.recolor = recolor;
    function draw(force = false) {
        for (const c of charts.values())
            c.draw(force);
    }
    Signals.draw = draw;
})(Signals || (Signals = {}));
