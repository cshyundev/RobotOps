// Generated from frontend/src/proposal.ts. Run npm run build in frontend.
"use strict";
// A proposal never grants authority. Bind the selected provider, owner and
// input IDs before the call, then review the validated result before applying.
var Proposal;
(function (Proposal) {
    const tr = (en, ko) => (isKorean ? ko : en);
    function size(bytes) {
        if (bytes < 1024)
            return bytes + " B";
        const units = ["B", "KiB", "MiB", "GiB", "TiB", "PiB"];
        let k = 0;
        while (bytes >= 1024 && k < units.length - 1) {
            k++;
            bytes /= 1024;
        }
        return bytes.toFixed(1) + " " + units[k];
    }
    async function post(action, body) {
        const local = action === "propose";
        const reply = await fetch((local ? "assistant/" : "workspace/") + action, {
            method: "POST",
            headers: {
                "X-RobotOps-Workspace": "1",
                "Content-Type": "application/json",
                ...(!local && remoteMachine
                    ? { "X-RobotOps-Machine": remoteMachine }
                    : {}),
            },
            body: JSON.stringify(body),
        });
        const data = await reply.json();
        if (!reply.ok)
            throw Error(data.error || "Request failed");
        return data;
    }
    function open(selection) {
        const modal = el("dialog", undefined, "agent-dialog proposal");
        modal.id = "agentRequest";
        const top = el("div", undefined, "agent-title"), close = el("button", "×");
        close.ariaLabel = ui("Close");
        close.onclick = () => modal.close();
        top.append(el("strong", tr("Plan a task", "작업 계획")), el("span", undefined, "space"), close);
        const model = el("p", [selection.provider, selection.model, selection.effort]
            .filter(Boolean)
            .join(" · "));
        const form = el("section"), scope = el("select"), question = el("textarea"), budget = el("input");
        const box = el("div", undefined, "proposal-inputs");
        const review = el("section"), status = el("p", undefined, "agent-status"), actions = el("div", undefined, "agent-actions");
        status.setAttribute("role", "status");
        const send = el("button", tr("Generate plan", "계획 생성"), "agent-save");
        send.id = "agentGenerate";
        const edit = el("button", tr("Edit request", "요청 수정")), approve = el("button", undefined, "agent-save");
        approve.id = "agentApprove";
        const note = el("p");
        function field(title, input) {
            const label = el("label", title);
            label.append(input);
            return label;
        }
        scope.id = "agentScope";
        question.id = "agentPrompt";
        question.rows = 3;
        question.maxLength = 3000;
        budget.type = "number";
        budget.min = "1";
        budget.max = "8388607";
        budget.value = "1024";
        const cap = field(tr("Maximum ZIP size (MiB)", "ZIP 용량 상한 (MiB)"), budget);
        const binding = Live.binding();
        if (binding)
            scope.add(new Option(ui("Viewer"), "viewer"));
        if (location.pathname.endsWith("/workspace")) {
            scope.add(new Option(tr("Register dataset", "원본 데이터셋 등록"), "register"));
            scope.add(new Option(tr("Create release", "릴리즈 생성"), "derive"));
            scope.add(new Option(tr("Store release ZIP", "릴리즈 ZIP 저장"), "materialize"));
            if (!binding && location.hash.startsWith("#data/"))
                scope.value = "derive";
        }
        form.append(field(tr("Task", "작업") + " · " + (remoteMachine || ui("Local")), scope), box, cap, field(tr("Request", "요청"), question), note);
        actions.append(edit, el("span", undefined, "space"), send, approve);
        modal.append(top, model, form, review, status, actions);
        document.body.append(modal);
        modal.onclose = () => modal.remove();
        modal.showModal();
        let seq = 0;
        const selected = new Set();
        function fail(error) {
            status.textContent = String(error);
            status.classList.add("attention");
        }
        function stage(ready) {
            form.hidden = send.hidden = ready;
            review.hidden = edit.hidden = approve.hidden = !ready;
            status.textContent = "";
            status.classList.remove("attention");
            send.disabled = approve.disabled = false;
        }
        edit.onclick = () => stage(false);
        async function choose() {
            const id = ++seq;
            selected.clear();
            box.replaceChildren();
            stage(false);
            const action = scope.value;
            cap.hidden = action !== "materialize";
            question.placeholder =
                action === "viewer"
                    ? tr("Loop rows 40–80 at half speed.", "40~80 프레임을 0.5배속으로 반복해줘.")
                    : action === "derive"
                        ? tr("Use the first 20 seconds. Keep for 7 days.", "앞 20초만 잘라서 7일 보관해줘.")
                        : action === "register"
                            ? tr("Group these recordings under a new dataset ID.", "이 녹화들을 새 데이터셋으로 등록해줘.")
                            : tr("Store the selected release as a ZIP.", "선택한 릴리즈를 ZIP으로 저장해줘.");
            note.textContent =
                action === "viewer"
                    ? tr("Sends your request and current display settings, camera and signal names to the selected provider. No images.", "요청과 현재 화면 설정, 카메라·신호 이름을 선택한 제공자에 보냅니다. 이미지는 제외합니다.")
                    : tr("Only your request and checked IDs are sent to the selected provider. Review the plan before starting work.", "선택한 제공자에 요청과 체크한 ID만 보냅니다. 실행 전 계획을 검토하세요.");
            if (!action) {
                send.disabled = true;
                fail(tr("Open a recording first.", "먼저 녹화를 여세요."));
                return;
            }
            if (action === "viewer") {
                question.focus();
                return;
            }
            send.disabled = true;
            status.textContent = ui("Loading…");
            try {
                const choices = action === "register"
                    ? (await get(ownerPath("catalog?details=1"))).episodes
                    : (await post("release-list", {}))
                        .filter((r) => action !== "materialize" || (!r.source && !r.bytes))
                        .map((r) => ({ id: r.release, title: r.title }));
                if (id !== seq || !modal.open)
                    return;
                if (!choices.length)
                    throw Error(tr("No eligible inputs on this machine.", "이 머신에 사용할 입력이 없습니다."));
                const search = el("input"), list = el("div", undefined, "proposal-options"), count = el("small");
                search.type = "search";
                search.placeholder = tr("Find inputs", "입력 검색");
                box.append(search, list, count);
                function update() {
                    count.textContent = selected.size + tr(" selected", "개 선택");
                    send.disabled = !selected.size;
                }
                function draw() {
                    list.replaceChildren();
                    const term = search.value.toLowerCase();
                    let shown = 0;
                    for (const item of choices) {
                        if (!(item.id + " " + item.title).toLowerCase().includes(term))
                            continue;
                        if (++shown > 80) {
                            list.append(el("small", tr("Filter to see more.", "검색으로 범위를 좁혀 주세요.")));
                            break;
                        }
                        const line = el("label"), check = el("input");
                        check.type = "checkbox";
                        check.checked = selected.has(item.id);
                        check.onchange = () => {
                            if (check.checked) {
                                if (selected.size >= 64) {
                                    check.checked = false;
                                    fail(tr("Select up to 64 IDs.", "최대 64개를 선택하세요."));
                                    return;
                                }
                                selected.add(item.id);
                            }
                            else
                                selected.delete(item.id);
                            update();
                        };
                        line.append(check, el("span", item.id + " · " + item.title));
                        list.append(line);
                    }
                    update();
                }
                search.oninput = draw;
                status.textContent = "";
                draw();
            }
            catch (error) {
                if (id === seq)
                    fail(error);
            }
        }
        scope.onchange = () => void choose();
        void choose();
        send.onclick = async () => {
            if (!question.value.trim()) {
                question.focus();
                return;
            }
            if (!cap.hidden && !budget.reportValidity())
                return;
            const action = scope.value;
            const previous = location.hash;
            send.disabled = true;
            form.inert = true;
            status.classList.remove("attention");
            status.textContent = tr("Preparing proposal…", "계획 생성 중…");
            try {
                const result = await post("propose", {
                    scope: action,
                    selection,
                    prompt: question.value.trim(),
                    ...(action === "viewer"
                        ? { viewer: Live.context() }
                        : { inputs: [...selected] }),
                });
                if (!modal.open)
                    return;
                if (result.clarify) {
                    status.textContent = result.clarify;
                    return;
                }
                review.replaceChildren();
                let plan;
                if (action !== "viewer") {
                    status.textContent = tr("Checking inputs on the owner…", "원본 머신에서 입력 확인 중…");
                    plan = await post("op-plan", {
                        ...result,
                        ...(cap.hidden
                            ? {}
                            : { max_output_bytes: budget.valueAsNumber * 1024 ** 2 }),
                    });
                    if (!modal.open)
                        return;
                    const est = plan.estimate;
                    review.append(el("strong", est.target + " · " + (remoteMachine || ui("Local"))), el("p", est.episodes +
                        tr(" recordings · ", "개 녹화 · ") +
                        est.files +
                        tr(" files · ", "개 파일 · ") +
                        size(est.source_bytes) +
                        tr(" to hash", " 해시 검사")), el("p", est.max_output_bytes
                        ? tr("Decode and compress. ZIP limit ", "디코딩 및 압축. ZIP 상한 ") +
                            size(est.max_output_bytes) +
                            " · " +
                            size(est.free_bytes) +
                            tr(" free", " 여유")
                        : tr("Reference only. Original media stays in place.", "참조로 저장합니다. 원본 미디어는 그대로 유지됩니다.")));
                }
                review.append(el("pre", JSON.stringify(plan?.request ?? result.request, null, 2)));
                stage(true);
                approve.textContent = plan
                    ? tr("Start in background", "백그라운드 실행")
                    : tr("Apply to Viewer", "뷰어에 적용");
                approve.onclick = async () => {
                    approve.disabled = edit.disabled = true;
                    try {
                        if (location.hash !== previous)
                            throw Error(tr("View changed. Reopen Agent.", "화면이 바뀌었습니다. 에이전트를 다시 여세요."));
                        if (!plan && binding) {
                            modal.close();
                            try {
                                await Live.adjust(result.request, binding);
                            }
                            catch (error) {
                                $("error").textContent = String(error);
                            }
                            return;
                        }
                        if (!plan)
                            throw Error("No active viewer");
                        const task = await post("op-submit", {
                            plan: plan.plan,
                            confirm: plan.confirm,
                        });
                        WorkspaceTasks.refresh();
                        review.replaceChildren(el("strong", tr("Background task started", "백그라운드 작업 시작")), el("p", plan.estimate.target));
                        const link = el("a", tr("View progress", "진행 상황 보기"), "agent-save");
                        link.href = "#tasks";
                        link.onclick = () => modal.close();
                        actions.replaceChildren(link);
                        status.textContent = task.id;
                    }
                    catch (error) {
                        fail(error);
                        approve.disabled = edit.disabled = false;
                    }
                };
            }
            catch (error) {
                fail(error);
            }
            finally {
                form.inert = false;
                send.disabled = false;
            }
        };
    }
    Proposal.open = open;
})(Proposal || (Proposal = {}));
