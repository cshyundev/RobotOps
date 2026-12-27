// Generated from frontend/src/signals.ts. Run npm run build in frontend.
"use strict";
// Chart configuration is stored in source names. Capture timestamps use
// relative seconds only for display, like the viewer's original signal picker.
var Signals;
(function (Signals) {
    const colors = [
        "#6be2bd",
        "#ffb060",
        "#84aaff",
        "#ff7799",
        "#c6a4ff",
        "#f4e477",
        "#5bd9ff",
        "#e99bcb",
    ];
    const ids = ["signal", "signal2", "signal3"];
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
                : "유효한 값 없음";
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
        channel;
        axis;
        value;
        readout;
        plot;
        legend;
        compare;
        lines = [];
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
            this.plot.onclick = (ev) => {
                stop();
                setFrame(((ev.offsetX - 16) / Math.max(1, this.plot.clientWidth - 32)) *
                    (n - 1));
            };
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
                    throw Error("요청한 신호 또는 축이 없습니다.");
            }
            this.spec = spec;
            this.cache = null;
            const first = spec.series[0];
            this.channel.value = first ? display(first.signal) : "";
            this.axis.replaceChildren(...(first
                ? ep.signals[this.channel.value][0].map((_, k) => new Option("[" + k + "]", String(k)))
                : []));
            if (first)
                this.axis.value = String(first.axis);
            const wide = spec.series.map((s) => exactRows(display(s.signal)));
            const mixed = wide.some(Boolean) && !wide.every(Boolean);
            const independent = spec.scale === "independent" || mixed;
            const origin = !independent && wide[0] ? BigInt(wide[0][0][first.axis]) : undefined;
            this.lines = spec.series.map((s) => column(s, origin));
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
                const badge = el("small", independent ? "축별 범위" : "공통 범위");
                if (mixed)
                    badge.title = "정밀 정수와 일반 수치는 각각의 범위로 표시합니다.";
                this.legend.append(badge);
                spec.series.forEach((s, j) => {
                    const toggle = el("button"), number = el("span");
                    toggle.title =
                        label(s) + " · " + this.lines[j].range + " · 눌러 표시 전환";
                    toggle.style.color = colors[j];
                    toggle.setAttribute("aria-pressed", String(!s.hidden));
                    toggle.append(el("b", "● " + label(s)), number);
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
        draw() {
            if (!this.panel.closest(".ws-pane"))
                return;
            const [ctx, w, h] = canvas(this.plot);
            const lines = this.lines;
            if (!lines.length) {
                this.value.textContent = "수치 채널 없음";
                this.readout.textContent = "영상과 구간 정보만 제공";
                return;
            }
            const series = this.spec.series;
            const primary = series.findIndex((s) => !s.hidden);
            const x = (k) => 16 + ((w - 32) * k) / Math.max(1, n - 1);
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
                    c.strokeStyle = colors[j];
                    c.lineWidth = 1.5;
                    c.beginPath();
                    let on = false;
                    line.data.forEach((v, k) => {
                        if (v === null || !Number.isFinite(v)) {
                            on = false;
                            return;
                        }
                        c[on ? "lineTo" : "moveTo"](x(k), y(v, j));
                        on = true;
                    });
                    c.stroke();
                    if (j === primary) {
                        c.fillStyle = "#ffb966";
                        for (const k of issues)
                            if (Number.isFinite(line.data[k]))
                                c.fillRect(x(k) - 1, y(line.data[k], j) - 2, 4, 4);
                    }
                });
            });
            ctx.fillStyle = "#e1f5ef";
            ctx.fillRect(x(i), 6, 1, h - 12);
            lines.forEach((line, j) => {
                const v = line.data[i];
                if (this.numbers[j])
                    this.numbers[j].textContent = line.at(i);
                if (series[j].hidden || v === null || !Number.isFinite(v))
                    return;
                ctx.fillStyle = colors[j];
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
        const search = el("input"), selected = el("input"), only = el("label", "선택만 보기"), list = el("div", undefined, "trace-list"), scale = el("select"), status = el("small"), clear = el("button", "선택 해제"), ok = el("button", "적용"), cancel = el("button", "취소");
        search.type = "search";
        search.placeholder = "신호 이름 또는 축 검색";
        search.ariaLabel = "신호 검색";
        selected.type = "checkbox";
        only.prepend(selected);
        scale.add(new Option("공통 범위 · 같은 단위 비교", "shared"));
        scale.add(new Option("축별 범위 · 변화 비교", "independent"));
        scale.ariaLabel = "Y축 범위";
        scale.value = chart.spec.scale;
        const choices = Object.keys(current().signals).flatMap((key) => current().signals[key][0].map((_, axis) => ({
            signal: source(key),
            axis,
        })));
        function counter() {
            status.textContent =
                chosen.length + " / " + colors.length + "개 선택 · 첫 번째가 기준 신호";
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
                        if (chosen.length === colors.length) {
                            box.checked = false;
                            status.textContent =
                                "한 그래프에 최대 8개까지 추가할 수 있습니다.";
                            return;
                        }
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
                list.append(el("small", "일치하는 신호가 없습니다."));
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
        dialog.append(el("h2", "신호 비교 · 필터"), search, row, list, status, scale, ok, cancel);
        dialog.onclose = () => dialog.remove();
        document.body.append(dialog);
        populate();
        dialog.showModal();
    }
    function init() {
        for (const id of ids) {
            const panel = id === "signal"
                ? $("signalPanel")
                : $("signalPanel").cloneNode(true);
            if (id !== "signal") {
                panel.id = id + "Panel";
                panel
                    .querySelectorAll("[id]")
                    .forEach((node) => node.removeAttribute("id"));
            }
            charts.set(id, new Chart(id, panel));
        }
    }
    Signals.init = init;
    function panels() {
        return {
            signal2: charts.get("signal2").panel,
            signal3: charts.get("signal3").panel,
        };
    }
    Signals.panels = panels;
    function settings() {
        return Object.fromEntries([...charts]
            .filter(([, c]) => c.spec.series.length)
            .map(([id, c]) => [id, c.spec]));
    }
    Signals.settings = settings;
    const storageKey = () => "robotops.graphs:" + current().id;
    function changed() {
        if (location.pathname.endsWith("/workspace"))
            document.dispatchEvent(new Event("signal-settings"));
        else
            try {
                sessionStorage.setItem(storageKey(), JSON.stringify(settings()));
            }
            catch {
                /* tab only */
            }
    }
    let keys = [];
    function load(sorted) {
        keys = sorted;
        ids.forEach((id, index) => charts.get(id).configure(keys, index));
        if (!location.pathname.endsWith("/workspace")) {
            try {
                const saved = sessionStorage.getItem(storageKey());
                if (saved)
                    restore(JSON.parse(saved));
                return;
            }
            catch {
                restore({});
            }
        }
    }
    Signals.load = load;
    function restore(config, signal, axis = 0) {
        ids.forEach((id, index) => {
            const chart = charts.get(id);
            const spec = config[id] ??
                (id === "signal" && signal
                    ? { series: [{ signal, axis }], scale: "shared" }
                    : null);
            if (!spec)
                chart.configure(keys, index);
            else if (!spec.series.length ||
                spec.series.length > colors.length ||
                spec.series.every((s) => s.hidden))
                throw Error("잘못된 신호 구성");
            else if (JSON.stringify(spec) !== JSON.stringify(chart.spec) ||
                chart.panel.querySelector("select").options.length !== keys.length) {
                chart.configure(keys, index);
                chart.set(spec);
            }
        });
    }
    Signals.restore = restore;
    function draw() {
        for (const c of charts.values())
            c.draw();
    }
    Signals.draw = draw;
})(Signals || (Signals = {}));
