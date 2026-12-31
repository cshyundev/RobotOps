// Generated from frontend/src/directory.ts. Run npm run build in frontend.
"use strict";
// Discovery never changes the authority of a record. Only its own workspace
// can resolve an exact release, render a report or accept a write.
var Directory;
(function (Directory) {
    const tr = (en, ko) => (isKorean ? ko : en);
    Directory.current = remoteMachine || "local";
    const name = (id) => (id === "local" ? ui("Local") : id);
    function href(machine, path) {
        if (machine === Directory.current)
            return "#" + path;
        return ("workspace" +
            (machine === "local" ? "" : "?machine=" + encodeURIComponent(machine)) +
            "#" +
            path);
    }
    Directory.href = href;
    function status(profiles) {
        const line = document.getElementById("machineStatus");
        if (!line)
            return;
        const remotes = profiles.filter((p) => p.machine !== "local");
        const online = remotes.filter((p) => p.connected);
        const active = remotes.find((p) => p.machine === Directory.current);
        const text = remoteMachine
            ? (active?.connected ? "SSH · " : tr("Cached · ", "캐시 · ")) + Directory.current
            : ui("Local") +
                (remotes.length
                    ? " · " + online.length + tr(" connected", "대 연결")
                    : "");
        line.textContent = text;
        line.title = remotes
            .map((p) => p.machine +
            " · " +
            (p.connected
                ? tr("Connected", "연결됨")
                : p.enabled
                    ? tr("On demand", "필요 시 연결")
                    : tr("Disconnected", "연결 끊김")))
            .join("\n");
        line.classList.toggle("inactive", !!remoteMachine && !active?.connected);
    }
    Directory.status = status;
    const limit = 40;
    const dirty = new Set();
    function changed() {
        if (remoteMachine)
            dirty.add(remoteMachine);
    }
    Directory.changed = changed;
    async function open(kind, api, signal, fail) {
        const [route, args] = location.hash.slice(1).split("?");
        const path = route || (kind === "project" ? "projects" : "datasets");
        const params = new URLSearchParams(args);
        const selected = params.get("scope") || "";
        let archived = kind === "project" && !!history.state?.directory?.archived;
        let query = history.state?.directory?.query || "", offset = history.state?.directory?.offset || 0;
        const read = () => api("machine/browse", {
            kind,
            sources: path === "sources",
            archived: archived || undefined,
            machine: selected || undefined,
            query,
            offset,
            limit,
        });
        let data = await read();
        const multi = data.machines.length > 1;
        const suffix = multi ? " · " + name(Directory.current) : "";
        function mount(root, empty, actions) {
            const header = el("div", undefined, "directory-head");
            const search = el("input");
            search.id = "directoryQuery";
            search.type = "search";
            search.value = query;
            search.maxLength = 256;
            search.placeholder =
                kind === "project"
                    ? tr("Search projects", "프로젝트 검색")
                    : tr("Search datasets", "데이터셋 검색");
            search.ariaLabel = search.placeholder;
            const picker = el("select");
            picker.id = "directoryMachine";
            picker.ariaLabel = tr("Machine", "머신");
            function options() {
                picker.replaceChildren(new Option(tr("All machines", "모든 머신"), ""));
                for (const m of data.machines)
                    picker.add(new Option(name(m.machine) +
                        (m.enabled ? "" : tr(" · Offline", " · 오프라인")), m.machine));
                picker.value = selected;
                picker.hidden = data.machines.length <= 1;
            }
            picker.onchange = () => {
                const scope = picker.value;
                const dest = data.machines.find((m) => m.machine === scope);
                const target = dest?.enabled && !dest.error ? scope : "local";
                location.assign(href(target, path + (scope ? "?scope=" + encodeURIComponent(scope) : "")));
            };
            const sync = el("button", tr("Sync", "동기화"));
            sync.id = "directorySync";
            const note = el("div", undefined, "directory-note");
            note.setAttribute("role", "status");
            const list = el("div");
            list.id = "directoryRows";
            const pages = el("div", undefined, "directory-pages");
            const prev = el("button", tr("Previous", "이전")), next = el("button", tr("Next", "다음")), count = el("span");
            pages.append(prev, count, next);
            const toggle = el("button");
            toggle.id = "toggleArchived";
            toggle.onclick = () => {
                archived = !archived;
                offset = 0;
                void reload();
            };
            header.append(search, picker, toggle, sync);
            root.append(header, note, list, pages);
            const failed = new Set();
            let busy = false, seq = 0, timer = 0;
            function row(item, scope) {
                const offline = !scope.enabled || !!scope.error || failed.has(scope.machine);
                const card = offline ? el("div") : el("a");
                card.className = "ws-item directory-row" + (offline ? " offline" : "");
                card.dataset.machine = scope.machine;
                if (card instanceof HTMLAnchorElement)
                    card.href = href(scope.machine, kind === "project"
                        ? "project/" + encodeURIComponent(item.id)
                        : "data/" + item.release);
                const body = el("div");
                const desc = kind === "project"
                    ? [archived ? tr("Archived", "보관됨") : "", item.goal]
                    : [
                        item.source === undefined
                            ? ""
                            : item.source
                                ? tr("Source", "원본")
                                : tr("Derived release", "파생 릴리스"),
                        ...(item.families || []).filter((f) => f !== item.title),
                        item.episodes +
                            tr(item.episodes === 1 ? " recording" : " recordings", "개 녹화"),
                    ];
                body.append(el("b", item.title));
                if (desc.some(Boolean))
                    body.append(el("small", desc.filter(Boolean).join(" · ")));
                const host = el("span", name(item.machine), "directory-host");
                host.classList.toggle("on-demand", !offline && !scope.connected);
                if (scope.synced) {
                    const stamp = tr("Last synced ", "마지막 동기화 ") +
                        new Date(scope.synced).toLocaleString();
                    host.title = stamp;
                    host.append(el("small", offline
                        ? tr("Offline · Cached", "오프라인 · 캐시")
                        : (scope.connected
                            ? tr("Synced ", "동기화 ")
                            : tr("Cached ", "캐시 ")) +
                            new Date(scope.synced).toLocaleString(undefined, {
                                month: "short",
                                day: "numeric",
                                hour: "2-digit",
                                minute: "2-digit",
                            })));
                }
                card.append(body);
                if (multi)
                    card.append(host);
                card.append(el("span", item.release ??
                    item.runs + tr(item.runs === 1 ? " run" : " runs", "회 실행"), "ws-chip"));
                if (!offline)
                    card.append(el("span", kind === "project" ? "›" : ui("Open viewer　›")));
                return card;
            }
            function participants() {
                return data.machines.filter((m) => m.machine !== "local" && (!selected || m.machine === selected));
            }
            function draw() {
                toggle.hidden = !archived && !data.has_archived;
                toggle.textContent = archived
                    ? tr("Active projects", "진행 중인 프로젝트")
                    : tr("Archived", "보관함");
                options();
                status(data.machines);
                const scopes = new Map(data.machines.map((m) => [m.machine, m]));
                const unavailable = participants().filter((m) => !m.enabled || m.error || failed.has(m.machine));
                sync.hidden = !participants().some((m) => m.enabled);
                note.replaceChildren();
                if (unavailable.length) {
                    const settings = el("a", tr("Manage connections", "연결 관리") + " ›");
                    settings.href = "workspace#machines";
                    note.append(el("span", unavailable.map((m) => m.machine).join(", ") +
                        tr(" · Offline or out of sync. Cached results only.", " · 연결 또는 동기화 필요. 캐시만 표시합니다.")), settings);
                }
                const active = scopes.get(Directory.current);
                actions.hidden =
                    !active?.enabled ||
                        !!active.error ||
                        (!!selected && selected !== Directory.current) ||
                        failed.has(Directory.current);
                if (!actions.childElementCount)
                    actions.hidden = true;
                list.replaceChildren(...data.items.map((item) => row(item, scopes.get(item.machine))));
                if (!data.total) {
                    if (!query && !unavailable.length && path !== "sources")
                        list.innerHTML = archived
                            ? tr("No archived projects.", "보관된 프로젝트가 없습니다.")
                            : empty;
                    else if (query) {
                        const clear = el("button", tr("Clear search", "검색 지우기"));
                        clear.onclick = () => {
                            search.value = "";
                            search.dispatchEvent(new Event("input"));
                            search.focus();
                        };
                        list.append(el("p", tr("No matches.", "검색 결과가 없습니다.")), clear);
                    }
                    else
                        list.append(el("p", ui("Nothing to display.")));
                }
                prev.disabled = offset === 0;
                next.disabled = offset + limit >= data.total;
                count.textContent = `${offset + 1}–${offset + data.items.length} / ${data.total}`;
                pages.hidden = data.total <= limit;
            }
            async function reload() {
                const id = ++seq;
                prev.disabled = next.disabled = true;
                try {
                    const result = await read();
                    if (signal.aborted || id !== seq)
                        return;
                    if (offset && offset >= result.total) {
                        offset = 0;
                        await reload();
                        return;
                    }
                    data = result;
                    history.replaceState({ ...history.state, directory: { offset, query, archived } }, "");
                    draw();
                }
                catch (e) {
                    if (id === seq && !signal.aborted)
                        fail(e);
                }
            }
            async function refresh(force) {
                if (busy || signal.aborted)
                    return;
                const waiting = participants().filter((m) => m.enabled &&
                    (force ||
                        dirty.has(m.machine) ||
                        !m.synced ||
                        Date.now() - Date.parse(m.synced) > 60000));
                if (!waiting.length)
                    return;
                busy = true;
                sync.disabled = true;
                sync.textContent = tr("Syncing…", "동기화 중…");
                async function worker() {
                    while (waiting.length && !signal.aborted) {
                        const m = waiting.shift();
                        try {
                            await api("machine/sync", { machine: m.machine, summary: true });
                            failed.delete(m.machine);
                            dirty.delete(m.machine);
                        }
                        catch {
                            if (!signal.aborted)
                                failed.add(m.machine);
                        }
                        if (!signal.aborted)
                            await reload();
                    }
                }
                await Promise.all([worker(), worker()]);
                busy = false;
                sync.disabled = false;
                sync.textContent = tr("Sync", "동기화");
            }
            document.addEventListener("inventory-changed", () => void reload(), {
                signal,
            });
            search.oninput = () => {
                ++seq;
                query = search.value;
                offset = 0;
                clearTimeout(timer);
                timer = window.setTimeout(() => void reload(), 140);
            };
            prev.onclick = () => {
                offset = Math.max(0, offset - limit);
                void reload();
            };
            next.onclick = () => {
                offset += limit;
                void reload();
            };
            sync.onclick = () => void refresh(true);
            // The CLI can also sync or disconnect a machine while this view is open.
            const monitor = window.setInterval(() => {
                if (!document.hidden && !busy && multi)
                    void reload();
            }, 30000);
            signal.addEventListener("abort", () => {
                clearTimeout(timer);
                clearInterval(monitor);
            }, {
                once: true,
            });
            if (offset && !data.items.length) {
                offset = 0;
                void reload();
            }
            draw();
            void refresh(false);
        }
        return { mount, suffix };
    }
    Directory.open = open;
})(Directory || (Directory = {}));
