// Generated from frontend/src/assistant.ts. Run npm run build in frontend.
"use strict";
// Selection lives on the controller, even when the visible source is remote.
var Assistant;
(function (Assistant) {
    const tr = (en, ko) => (isKorean ? ko : en);
    const label = tr("Chat with RobotOps", "RobotOps와 대화");
    Assistant.button = `<button class="agent-button" title="${label}" aria-label="${label}" aria-controls="agentPanel" aria-expanded="false"><svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 3H7a5 5 0 0 0-5 5v6a5 5 0 0 0 5 5v3l5-3h5a5 5 0 0 0 5-5v-4"/><path d="M11 6q.7 4.3 5 5-4.3.7-5 5-.7-4.3-5-5 4.3-.7 5-5Z" fill="currentColor"/><path d="M19 2v5m-2.5-2.5h5"/></svg></button>`;
    if (!location.pathname.endsWith("/workspace"))
        document.querySelector("header").insertAdjacentHTML("beforeend", Assistant.button);
    const names = [
        ["codex", "Codex"],
        ["claude", "Claude Code"],
        ["ollama", "Ollama"],
    ];
    async function api(action, body) {
        const response = await fetch("assistant/" + action, {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "X-RobotOps-Workspace": "1",
            },
            body: JSON.stringify(body),
        });
        if (!response.ok)
            throw Error(tr("Selection changed. Refresh and choose again.", "목록을 새로고침한 후 다시 선택하세요."));
        return response.json();
    }
    // Keep one nonmodal rail outside the recording and its saved layout.
    const rail = el("section");
    rail.id = "agentPanel";
    rail.setAttribute("aria-label", tr("Agent", "에이전트"));
    rail.hidden = true;
    document.body.append(rail);
    let opener;
    function visible(open) {
        if (open)
            Preferences.collapse();
        if (open === !rail.hidden)
            return;
        rail.hidden = !open;
        document.body.classList.toggle("agent-open", open);
        opener?.setAttribute("aria-expanded", String(open));
        window.dispatchEvent(new Event("resize"));
    }
    function mount(content) {
        rail.replaceChildren(content);
        visible(true);
        rail.scrollTop = 0;
        content
            .querySelector(".agent-title button:last-child")
            ?.focus({ preventScroll: true });
    }
    Assistant.mount = mount;
    function collapse() {
        visible(false);
    }
    Assistant.collapse = collapse;
    function dismiss(restoreFocus = true) {
        Proposal.stop();
        collapse();
        rail.replaceChildren();
        if (restoreFocus)
            opener?.focus({ preventScroll: true });
    }
    Assistant.dismiss = dismiss;
    function controls(changed) {
        const content = el("details", undefined, "chat-options"), summary = el("summary", tr("Checking models…", "모델 확인 중…")), menu = el("div", undefined, "chat-menu");
        content.append(summary, menu);
        function field(label, id) {
            const box = el("label", label), control = el("select");
            control.id = id;
            box.append(control);
            return { box, control };
        }
        const m = field(tr("Model", "모델"), "agentModel"), f = field(tr("Effort", "추론 강도"), "agentEffort");
        const model = m.control, effort = f.control;
        const status = el("p", undefined, "agent-status");
        status.setAttribute("role", "status");
        const providerField = field(tr("Provider", "제공자"), "agentProvider");
        const providers = providerField.control;
        for (const [key, name] of names)
            providers.add(new Option(name, key));
        const refresh = el("button", tr("Refresh", "새로고침")), handoff = el("button", tr("Copy context", "맥락 복사"));
        refresh.id = "agentRefresh";
        handoff.id = "agentCopy";
        const actions = el("div", undefined, "agent-detail");
        actions.append(handoff, refresh);
        menu.append(providerField.box, m.box, f.box, status, actions);
        let provider = "", seq = 0, rows = [], saved = null, ready = false;
        const choice = () => ({
            provider,
            model: model.value,
            effort: effort.value || null,
        });
        function sync() {
            summary.textContent = [
                model.value || tr("Choose a model", "모델 선택"),
                effort.value,
            ]
                .filter(Boolean)
                .join(" · ");
            summary.title = provider + " · " + summary.textContent;
            changed(choice());
        }
        async function save() {
            const next = choice();
            if (!ready || JSON.stringify(saved) === JSON.stringify(next))
                return;
            providers.disabled =
                model.disabled =
                    effort.disabled =
                        refresh.disabled =
                            true;
            ready = false;
            try {
                await api("select", next);
                saved = next;
                ready = true;
            }
            catch (error) {
                warn(String(error));
            }
            finally {
                providers.disabled = model.disabled = refresh.disabled = false;
                effort.disabled = !rows.find((row) => row.id === model.value)?.efforts
                    .length;
                sync();
            }
        }
        function levels(preferred, allowDefault = true) {
            const options = rows.find((row) => row.id === model.value)?.efforts || [];
            effort.replaceChildren(new Option(tr("Provider default", "공급자 기본값"), ""));
            options.forEach((key) => effort.add(new Option(key, key)));
            effort.disabled = !model.value || !options.length;
            if (preferred && options.includes(preferred))
                effort.value = preferred;
            if (!allowDefault) {
                effort.selectedIndex = -1;
                effort.disabled = false;
            }
            ready = !!model.value && allowDefault;
            sync();
        }
        function warn(message) {
            status.textContent = message;
            status.classList.add("attention");
            content.open = true;
        }
        async function load(key, preferred, level) {
            const id = ++seq;
            ready = false;
            providers.disabled =
                refresh.disabled =
                    model.disabled =
                        effort.disabled =
                            true;
            status.classList.remove("attention");
            status.textContent = "";
            try {
                const data = await api("list", {
                    provider: key,
                    model: preferred || undefined,
                });
                if (seq !== id || !content.isConnected)
                    return;
                provider = data.provider;
                providers.value = provider;
                rows = data.models;
                saved = data.selection;
                const previous = saved?.provider === provider ? saved : null;
                const requested = preferred || previous?.model || rows[0]?.id;
                if (provider === "ollama" && !preferred && !previous && requested)
                    return void load(provider, requested);
                const chosen = rows.find((v) => v.id === requested);
                model.replaceChildren(new Option(tr("Select a model", "모델 선택"), ""));
                for (const row of rows) {
                    const option = new Option(row.name.toLowerCase() === row.id.toLowerCase()
                        ? row.id
                        : row.name + " · " + row.id, row.id);
                    model.add(option);
                }
                model.value = chosen?.id || "";
                model.disabled = !rows.length;
                const prior = level ?? (previous?.model === chosen?.id ? previous?.effort : null);
                const missing = !!chosen && !!prior && !chosen.efforts.includes(prior);
                levels(prior, !missing);
                if (data.state === "unavailable")
                    warn(provider === "ollama"
                        ? tr("Ollama is unavailable at 127.0.0.1:11434.", "로컬 Ollama에 연결할 수 없습니다.")
                        : tr("No readable model cache. Open the provider CLI, then refresh.", "공급자의 CLI를 실행한 후 새로고침하세요."));
                else if (requested && !chosen)
                    warn(requested +
                        tr(" is no longer listed. Choose a replacement.", " 모델이 목록에 없습니다. 다시 선택하세요."));
                else if (missing)
                    warn(tr("Effort is no longer supported. Choose again.", "지원이 종료된 추론 강도입니다. 다시 선택하세요."));
                else if (!rows.length)
                    warn(tr("No models found.", "사용 가능한 모델이 없습니다."));
                else if (key)
                    await save();
            }
            catch (err) {
                if (id === seq && content.isConnected) {
                    warn(String(err));
                }
            }
            finally {
                if (seq === id)
                    providers.disabled = refresh.disabled = false;
            }
        }
        providers.onchange = () => void load(providers.value);
        model.onchange = () => {
            status.textContent = "";
            status.classList.remove("attention");
            if (provider === "ollama" && model.value)
                void load(provider, model.value);
            else {
                levels();
                void save();
            }
        };
        effort.onchange = () => {
            status.textContent = "";
            ready = true;
            sync();
            void save();
        };
        refresh.onclick = () => void load(provider, model.value, effort.selectedIndex < 0 ? undefined : effort.value);
        handoff.onclick = async () => {
            const path = location.pathname.endsWith("/workspace")
                ? location.hash.split("?")[0].slice(1)
                : "recording";
            const payload = {
                selection: choice(),
                machine: remoteMachine || "local",
                route: path,
                live: Live.binding(),
                recording: e?.id,
                row: e ? i : undefined,
                revision: e?.revision,
                camera: e ? $("camera").value || undefined : undefined,
                view: e?.view_info
                    ? {
                        ...e.view_info.spec,
                        camera: $("camera").value || null,
                        charts: Signals.settings(),
                    }
                    : undefined,
                charts: e && !e.view_info ? Signals.settings() : undefined,
            };
            try {
                await navigator.clipboard.writeText(JSON.stringify(payload));
                status.classList.remove("attention");
                status.textContent = tr("Context copied", "맥락 복사 완료");
            }
            catch {
                warn(tr("Clipboard unavailable.", "클립보드를 사용할 수 없습니다."));
            }
        };
        void load();
        return {
            content,
            selection: async () => {
                if (ready)
                    await save();
                if (!ready) {
                    content.open = true;
                    throw Error(tr("Check the selected model.", "모델 설정을 확인하세요."));
                }
                content.open = false;
                return choice();
            },
            focus: () => (content.open = false),
        };
    }
    Assistant.controls = controls;
    document.addEventListener("click", (ev) => {
        if (!(ev.target instanceof Element))
            return;
        const button = ev.target.closest(".agent-button");
        if (!button)
            return;
        opener = button;
        if (!rail.hidden)
            collapse();
        else if (rail.childElementCount)
            visible(true);
        else
            Proposal.open();
        if (!rail.hidden)
            rail.querySelector("textarea")?.focus();
    });
    document.addEventListener("keydown", (ev) => {
        if (!rail.hidden &&
            ev.key === "Escape" &&
            !ev.isComposing &&
            !ev.defaultPrevented &&
            !document.querySelector("dialog[open]")) {
            ev.preventDefault();
            const menu = rail.querySelector("details.chat-options[open]");
            if (menu)
                menu.removeAttribute("open");
            else
                dismiss();
        }
    });
})(Assistant || (Assistant = {}));
