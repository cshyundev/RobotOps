// Generated from frontend/src/assistant.ts. Run npm run build in frontend.
"use strict";
// Selection lives on the controller, even when the visible source is remote.
// The model picker hands off to a separate review step for explicit requests.
var Assistant;
(function (Assistant) {
    const tr = (en, ko) => (isKorean ? ko : en);
    Assistant.button = `<button class="agent-button" aria-controls="agentPanel" aria-expanded="false"><svg viewBox="0 0 20 20" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.55" stroke-linejoin="round" aria-hidden="true"><path d="M8 3Q9 10 15 11Q9 12 8 18Q7 12 1 11Q7 10 8 3Z"/><path d="M15 1v6 M12 4h6"/></svg>${tr("Agent", "에이전트")}</button>`;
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
        collapse();
        rail.replaceChildren();
        if (restoreFocus)
            opener?.focus({ preventScroll: true });
    }
    Assistant.dismiss = dismiss;
    // Video can render before the live viewer has received its tab identity.
    function syncStart() {
        const plan = rail.querySelector("#agentPlan");
        const save = rail.querySelector("#agentSave");
        if (!plan || !save)
            return;
        const waiting = (Live.direct || e) && !Live.binding();
        plan.disabled = save.disabled || !!waiting;
        plan.textContent = waiting
            ? tr("Connecting to Viewer…", "뷰어 연결 중…")
            : tr("Start conversation", "대화 시작");
    }
    document.addEventListener("viewer-ready", syncStart);
    function picker() {
        const content = el("div", undefined, "agent-content agent-picker");
        content.setAttribute("aria-labelledby", "agentTitle");
        const bar = el("div", undefined, "agent-title"), title = el("strong", tr("Agent", "에이전트")), close = el("button", "×");
        title.id = "agentTitle";
        close.ariaLabel = ui("Close");
        close.onclick = () => dismiss();
        bar.append(title, el("span", undefined, "space"), close);
        const note = el("p", tr("Choose a model to start a conversation or copy context for another agent.", "대화할 모델을 선택하거나 다른 에이전트에 전달할 맥락을 복사하세요."));
        const tabs = el("div", undefined, "agent-providers");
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
        const actions = el("div", undefined, "agent-actions"), refresh = el("button", tr("Refresh", "새로고침")), reset = el("button", tr("Reset", "초기화")), save = el("button", tr("Save selection", "선택 저장"), "agent-save");
        save.id = "agentSave";
        refresh.id = "agentRefresh";
        reset.id = "agentReset";
        const handoff = el("button", tr("Copy context", "맥락 복사"));
        handoff.id = "agentCopy";
        handoff.title = tr("Copy selected agent, IDs, row and view settings. No media or private URLs.", "모델, ID, 행, 뷰 설정을 복사합니다. 미디어와 비공개 URL은 제외합니다.");
        const plan = el("button", undefined, "agent-save");
        plan.id = "agentPlan";
        plan.hidden = !location.pathname.endsWith("/workspace") && !Live.direct;
        save.classList.remove("agent-save");
        actions.append(reset, el("span", undefined, "space"), handoff, save, plan);
        const detail = el("div", undefined, "agent-detail"), source = el("small");
        detail.append(source, refresh);
        content.append(bar, note, tabs, m.box, f.box, detail, status, actions);
        mount(content);
        let provider = "", seq = 0, rows = [], saved = null;
        for (const [key, name] of names) {
            const b = el("button", name);
            b.dataset.provider = key;
            b.onclick = () => void load(key);
            tabs.append(b);
        }
        function disabled(state) {
            save.disabled = handoff.disabled = state || !model.value;
            syncStart();
            refresh.disabled = state;
            reset.hidden = !saved;
            reset.disabled = state;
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
            disabled(false);
            if (!allowDefault)
                plan.disabled = save.disabled = handoff.disabled = true;
        }
        function warn(message) {
            status.textContent = message;
            status.classList.add("attention");
        }
        async function load(key, preferred, level) {
            const id = ++seq;
            disabled(true);
            model.disabled = effort.disabled = true;
            source.textContent = tr("Checking models…", "모델 확인 중…");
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
                for (const tab of tabs.children)
                    tab.setAttribute("aria-pressed", String(tab.dataset.provider === provider));
                rows = data.models;
                saved = data.selection;
                const previous = saved?.provider === provider ? saved : null;
                const requested = preferred || previous?.model;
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
                source.textContent =
                    (data.source === "cache"
                        ? tr("Local CLI cache", "로컬 CLI 캐시")
                        : tr("Local Ollama", "로컬 Ollama")) +
                        " · " +
                        rows.length;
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
                else if (chosen && !chosen.efforts.length)
                    status.textContent = tr("No selectable effort advertised.", "선택 가능한 추론 강도 정보가 없습니다.");
                else if (saved)
                    status.textContent =
                        tr("Saved · ", "저장됨 · ") +
                            [saved.provider, saved.model, saved.effort]
                                .filter(Boolean)
                                .join(" / ");
            }
            catch (err) {
                if (id === seq && content.isConnected) {
                    warn(String(err));
                    refresh.disabled = false;
                }
            }
        }
        model.onchange = () => {
            status.textContent = "";
            status.classList.remove("attention");
            if (provider === "ollama" && model.value)
                void load(provider, model.value);
            else
                levels();
        };
        effort.onchange = () => {
            status.textContent = "";
            disabled(false);
        };
        refresh.onclick = () => void load(provider, model.value, effort.selectedIndex < 0 ? undefined : effort.value);
        const choice = () => ({
            provider,
            model: model.value,
            effort: effort.value || null,
        });
        plan.onclick = () => {
            const selected = choice();
            Proposal.open(selected);
        };
        reset.onclick = async () => {
            try {
                disabled(true);
                await api("reset", {});
                await load(provider);
            }
            catch (err) {
                warn(String(err));
                disabled(false);
            }
        };
        save.onclick = async () => {
            try {
                disabled(true);
                await api("select", choice());
                if (content.isConnected)
                    dismiss();
            }
            catch (err) {
                warn(String(err));
                refresh.disabled = false;
                model.disabled = false;
                effort.disabled = true;
            }
        };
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
                if (payload.live)
                    window.setTimeout(() => {
                        if (content.isConnected &&
                            status.textContent === tr("Context copied", "맥락 복사 완료"))
                            dismiss();
                    }, 750);
            }
            catch {
                warn(tr("Clipboard unavailable.", "클립보드를 사용할 수 없습니다."));
            }
        };
        void load();
    }
    Assistant.picker = picker;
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
            picker();
    });
    document.addEventListener("keydown", (ev) => {
        if (!rail.hidden &&
            ev.key === "Escape" &&
            !ev.isComposing &&
            !ev.defaultPrevented &&
            !document.querySelector("dialog[open]")) {
            ev.preventDefault();
            dismiss();
        }
    });
})(Assistant || (Assistant = {}));
