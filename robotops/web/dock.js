// Generated from frontend/src/dock.ts. Run npm run build in frontend.
"use strict";
// One movable panel tree for the standalone viewer and versioned workspaces.
var Dock;
(function (Dock) {
    Dock.names = {
        image: "카메라",
        scene: "3D 장면",
        signal: "신호",
        signal2: "신호 2",
        signal3: "신호 3",
        checks: "검증 결과",
        notes: "텍스트 주석",
        values: "관측값",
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
    const resize = new ResizeObserver(() => {
        if (e) {
            graph();
            render();
        }
    });
    function mount(root, tree, panels, stash, commit, follow = () => { }) {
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
                    bar.title = "제목을 끌어 중앙에서 교환하거나 가장자리에서 분할";
                    bar.ondblclick = (ev) => {
                        if (!(ev.target instanceof HTMLButtonElement))
                            zoom.click();
                    };
                    bar.append(el("strong", "⠿　" + Dock.names[t]), el("span", undefined, "space"));
                    const zoom = el("button", expanded ? "복귀" : "⛶");
                    zoom.title = expanded ? "배치로 돌아가기" : "패널 확대";
                    zoom.onclick = () => {
                        expanded = expanded ? null : t;
                        paint();
                    };
                    bar.append(zoom);
                    if (pieces.length > 1) {
                        const close = el("button", "×");
                        close.title = "패널 닫기";
                        close.onclick = () => void commit(substitute(tree, t, null));
                        bar.append(close);
                    }
                    bar.onpointerdown = (ev) => {
                        if (expanded || ev.button || ev.target instanceof HTMLButtonElement)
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
                grip.title = "끌어서 크기 조절";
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
    function standalone() {
        const panels = {
            image: $("imagePanel"),
            scene: $("three"),
            signal: $("signalPanel"),
            ...Signals.panels(),
            checks: $("checksPanel"),
        };
        const board = el("div"), stash = el("div"), tools = el("div", undefined, "dock-tools");
        board.id = "board";
        stash.hidden = true;
        document.body.append(stash);
        const main = document.querySelector("main");
        main.querySelector(".stage").before(board);
        main.querySelector(".title").append(tools);
        const presets = new Map([
            [
                "기본 배치",
                Dock.split(Dock.split("image", "scene"), Dock.split("signal", "checks", "x", 0.61), "y", 0.59),
            ],
            [
                "카메라 중심",
                Dock.split("image", Dock.split("scene", "signal", "y", 0.58), "x", 0.64),
            ],
            [
                "3D 중심",
                Dock.split("scene", Dock.split("image", "checks", "y", 0.6), "x", 0.68),
            ],
            ["신호 중심", Dock.split("signal", Dock.split("image", "checks"), "y", 0.62)],
        ]);
        const layout = el("select"), add = el("button", "＋ 패널 추가"), reset = el("button", "↺");
        layout.id = "layoutPick";
        layout.ariaLabel = "화면 배치";
        add.id = "addPanel";
        reset.id = "resetLayout";
        reset.title = "기본 배치로 초기화";
        for (const name of presets.keys())
            layout.add(new Option(name, name));
        const custom = new Option("사용자 배치", "custom");
        custom.disabled = true;
        layout.add(custom);
        tools.append(layout, reset, add);
        const key = "robotops.viewer.dock.v1";
        let tree = presets.get("기본 배치");
        try {
            const stored = JSON.parse(sessionStorage.getItem(key) ?? "null");
            if (valid(stored))
                tree = stored;
        }
        catch {
            /* Viewing still works when browser storage is disabled. */
        }
        function update(next) {
            tree = next;
            layout.value =
                [...presets].find(([, v]) => JSON.stringify(v) === JSON.stringify(next))?.[0] ?? "custom";
            Dock.mount(board, tree, panels, stash, update);
            try {
                sessionStorage.setItem(key, JSON.stringify(tree));
            }
            catch {
                /* tab only */
            }
        }
        reset.onclick = () => update(presets.get("기본 배치"));
        layout.onchange = () => update(presets.get(layout.value));
        add.onclick = () => {
            const visible = Dock.leaves(tree);
            const unused = direct.filter((p) => !visible.includes(p));
            const dialog = el("dialog", undefined, "dock-dialog");
            const close = el("button", "닫기");
            close.onclick = () => dialog.close();
            dialog.append(el("h2", "패널 추가"));
            if (!unused.length) {
                dialog.append(el("p", "모든 패널이 열려 있습니다. 제목을 끌어 위치를 바꾸거나 신호 패널의 비교에서 그래프를 겹쳐 보세요."), close);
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
                const item = select("newPanel", "추가할 패널", unused.map((k) => [k, Dock.names[k]]));
                const target = select("anchor", "기준 패널", visible.map((k) => [k, Dock.names[k]]));
                const dir = select("dir", "위치", [
                    ["x", "오른쪽"],
                    ["y", "아래"],
                    ["left", "왼쪽"],
                    ["top", "위"],
                ]);
                const confirm = el("button", "추가");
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
        update(tree);
        main.querySelectorAll(".stage").forEach((stage) => stage.remove());
    }
    Dock.standalone = standalone;
})(Dock || (Dock = {}));
