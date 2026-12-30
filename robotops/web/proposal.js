// Generated from frontend/src/proposal.ts. Run npm run build in frontend.
"use strict";
// Context is scoped to the provider, owner and recording. Only reviewed plans may run.
var Proposal;
(function (Proposal) {
    const tr = (en, ko) => (isKorean ? ko : en);
    async function post(action, body, signal) {
        const local = action === "propose";
        const reply = await fetch((local ? "assistant/" : "workspace/") + action, {
            method: "POST",
            signal,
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
    Proposal.post = post;
    const sessions = new Map();
    function open(selection) {
        const pane = el("div", undefined, "agent-content proposal");
        pane.id = "agentRequest";
        const top = el("div", undefined, "agent-title"), close = el("button", "×");
        close.ariaLabel = ui("Close");
        close.onclick = () => Assistant.dismiss();
        top.append(el("strong", tr("Agent", "에이전트")), el("span", undefined, "space"), close);
        const model = el("button", [selection.provider, selection.model, selection.effort]
            .filter(Boolean)
            .join(" · "));
        const form = el("section"), scope = el("select"), question = el("textarea"), budget = el("input");
        const box = el("div", undefined, "proposal-inputs");
        const review = el("section"), status = el("p", undefined, "agent-status"), actions = el("div", undefined, "agent-actions");
        status.setAttribute("role", "status");
        const send = el("button", tr("Send", "보내기"), "agent-save");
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
        const source = binding && Derived.source();
        const conversation = el("div", undefined, "conversation"), quick = el("div", undefined, "agent-choices");
        const reset = el("button", tr("New chat", "새 대화"));
        top.insertBefore(reset, close);
        const contextKey = JSON.stringify([
            selection,
            remoteMachine,
            location.hash,
            e?.revision,
            e?.id,
        ]);
        let turns = [];
        function session() {
            return JSON.stringify([contextKey, scope.value, [...selected]]);
        }
        function enter() {
            turns = sessions.get(session()) ?? [];
            conversation.replaceChildren();
            quick.replaceChildren();
            for (const turn of turns)
                bubble(turn);
        }
        function bubble(turn) {
            const row = el("div", turn.text, "turn " + turn.role);
            conversation.append(row);
            conversation.scrollTop = conversation.scrollHeight;
        }
        function say(role, text) {
            const item = { role, text: text.slice(0, 3000) };
            turns.push(item);
            if (turns.length > 16) {
                turns.shift();
                conversation.querySelector(".turn")?.remove();
            }
            sessions.set(session(), turns);
            if (sessions.size > 12)
                sessions.delete(sessions.keys().next().value);
            bubble(item);
        }
        reset.onclick = () => {
            sessions.delete(session());
            enter();
            question.value = "";
            question.focus();
        };
        async function diagram(kind) {
            const line = el("div", undefined, "agent-graph");
            const context = Live.context();
            if (kind === "lineage" &&
                ((source && scope.value === "viewer") ||
                    scope.value === "derive" ||
                    scope.value === "materialize")) {
                const ids = scope.value === "viewer" && source
                    ? [source.release]
                    : [...selected].slice(0, 6);
                const key = session();
                const refs = await Promise.all(ids.map((release) => post("release-info", { release })));
                if (!pane.isConnected || key !== session())
                    return;
                line.append(el("strong", tr("Release lineage", "릴리즈 계보")));
                for (const ref of refs)
                    line.append(el("div", (ref.parents.join(" + ") || tr("Original", "원본")) +
                        " → " +
                        ref.release +
                        " · " +
                        ref.episodes +
                        tr(" recordings", "개 녹화")));
            }
            else if (scope.value === "viewer" && context) {
                line.append(el("strong", context.frames + tr(" frames", " 프레임")));
                const groups = [
                    ["RGB", context.cameras],
                    [tr("Signals", "신호"), Object.keys(context.signals)],
                    ["3D", context.paths],
                ];
                const high = Math.max(1, ...groups.map(([, items]) => items.length));
                for (const [label, items] of groups) {
                    if (!items.length)
                        continue;
                    const bar = el("div", undefined, "diagram-row");
                    const fill = el("i");
                    fill.style.width = (100 * items.length) / high + "%";
                    bar.append(el("b", label), fill, el("strong", items.length), el("small", items.slice(0, 6).join(" · ") + (items.length > 6 ? " …" : "")));
                    line.append(bar);
                }
            }
            else {
                line.append(el("strong", tr("Selected inputs", "선택된 입력")));
                for (const ref of [...selected].slice(0, 10))
                    line.append(el("div", ref));
            }
            conversation.append(line);
            conversation.scrollTop = conversation.scrollHeight;
        }
        function option(label, run, parent = quick) {
            const b = el("button", label);
            b.onclick = run;
            parent.append(b);
            return b;
        }
        question.onkeydown = (event) => {
            if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
                event.preventDefault();
                send.click();
            }
        };
        async function show(result, display = "side", target = Live.binding()) {
            if (!target || target.viewer !== binding?.viewer)
                throw Error("Viewer changed");
            await Live.showResult({ result, display }, target);
            if (!pane.isConnected)
                return;
            say("assistant", tr("Showing result", "결과 표시 중") + " · " + display);
            resume();
        }
        if (binding)
            scope.add(new Option(ui("Viewer"), "viewer"));
        if (location.pathname.endsWith("/workspace")) {
            scope.add(new Option(tr("Register dataset", "원본 데이터셋 등록"), "register"));
            scope.add(new Option(tr("Create release", "릴리즈 생성"), "derive"));
            scope.add(new Option(tr("Store release ZIP", "릴리즈 ZIP 저장"), "materialize"));
            if (!binding && location.hash.startsWith("#data/"))
                scope.value = "derive";
        }
        const inputs = el("section", undefined, "agent-inputs");
        inputs.append(field(tr("Task", "작업") + " · " + (remoteMachine || ui("Local")), scope), box, cap);
        form.className = "agent-composer";
        question.ariaLabel = tr("Request", "요청");
        form.append(question, note);
        actions.append(edit, el("span", undefined, "space"), send, approve);
        const settings = el("div", undefined, "agent-settings");
        settings.append(model, inputs);
        pane.append(top, settings, conversation, quick, review, status, form, actions);
        model.className = "agent-model";
        model.title = tr("Change model", "모델 변경");
        model.onclick = () => Assistant.picker();
        conversation.setAttribute("role", "log");
        question.rows = 2;
        Assistant.mount(pane);
        let seq = 0;
        const selected = new Set();
        function fail(error) {
            if (!pane.isConnected)
                return;
            status.textContent = String(error);
            status.classList.add("attention");
        }
        function stage(ready) {
            inputs.hidden =
                reset.hidden =
                    quick.hidden =
                        form.hidden =
                            send.hidden =
                                ready;
            model.disabled = ready;
            review.hidden = edit.hidden = approve.hidden = !ready;
            status.textContent = "";
            status.classList.remove("attention");
            send.disabled = approve.disabled = false;
        }
        edit.onclick = () => {
            stage(false);
            question.focus();
        };
        let operators = [];
        async function choose() {
            const id = ++seq;
            selected.clear();
            enter();
            box.replaceChildren();
            stage(false);
            const action = scope.value;
            cap.hidden = action !== "materialize";
            question.placeholder =
                action === "viewer"
                    ? tr("Describe the data or show depth beside RGB.", "데이터 구조를 설명하거나 RGB 옆에 깊이를 보여줘.")
                    : action === "derive"
                        ? tr("Use the first 20 seconds. Keep for 7 days.", "앞 20초만 잘라서 7일 보관해줘.")
                        : action === "register"
                            ? tr("Group these recordings under a new dataset ID.", "이 녹화들을 새 데이터셋으로 등록해줘.")
                            : tr("Store the selected release as a ZIP.", "선택한 릴리즈를 ZIP으로 저장해줘.");
            note.textContent =
                action === "viewer"
                    ? tr("Shares recent turns, Viewer settings and available names with this provider. No images.", "최근 대화와 화면 설정, 카메라·신호·연산 이름을 보냅니다. 이미지는 제외합니다.")
                    : tr("Shares your request, recent turns and selected IDs with this provider.", "선택한 제공자에게 요청, 최근 대화와 선택한 ID를 보냅니다.");
            if (!action) {
                send.disabled = true;
                fail(tr("Open a recording first.", "먼저 녹화를 여세요."));
                return;
            }
            if (action === "viewer") {
                if (source) {
                    send.disabled = true;
                    try {
                        const [available, saved] = await Promise.all([
                            post("operators", {
                                limit: 50,
                            }),
                            post("derived-list", source),
                        ]);
                        if (!pane.isConnected || seq !== id)
                            return;
                        operators = available.filter((o) => o.ready).map((o) => o.name);
                        if (saved.length) {
                            const details = el("details");
                            details.append(el("summary", tr("Reuse results", "기존 결과 사용") + " · " + saved.length));
                            for (const r of saved)
                                option(r.operator + " · " + r.camera + " · " + r.samples, () => void show(r.result).catch(fail), details);
                            box.append(details);
                        }
                    }
                    catch (err) {
                        if (seq === id)
                            fail(err);
                    }
                    finally {
                        if (seq === id)
                            send.disabled = false;
                    }
                }
                if (seq === id && pane.contains(document.activeElement))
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
                if (id !== seq || !pane.isConnected)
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
                            enter();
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
        async function watch(id, plan, display, archive) {
            review.replaceChildren(el("strong", plan.estimate.target));
            const progress = el("progress");
            progress.max = 1;
            review.append(progress);
            const link = el("a", tr("View progress", "진행 상황 보기"));
            link.href = "#tasks";
            link.onclick = () => Assistant.dismiss();
            const cancel = el("button", tr("Cancel task", "작업 취소"));
            actions.replaceChildren(link, el("span", undefined, "space"), cancel);
            cancel.onclick = async () => {
                cancel.disabled = true;
                try {
                    await post("cancel-task", { id });
                }
                catch (error) {
                    fail(error);
                }
            };
            let task;
            while (pane.isConnected) {
                task = (await post("tasks", { id })).items[0];
                if (!pane.isConnected)
                    return;
                if (!["running", "finalizing", "cancelling"].includes(task.status))
                    break;
                if (!task.cancellable)
                    cancel.disabled = true;
                status.textContent =
                    task.phase +
                        (task.frames ? " · " + task.frame + " / " + task.frames : "");
                if (task.frames)
                    progress.value = (task.frame ?? 0) / task.frames;
                await new Promise((ok) => setTimeout(ok, 400));
            }
            if (!pane.isConnected)
                return;
            progress.value = 1;
            cancel.remove();
            WorkspaceTasks.refresh();
            if (task.status !== "completed") {
                progress.remove();
                const msg = task.status + " · " + (task.error || task.phase);
                say("assistant", msg);
                fail(msg);
                option(tr("Revise request", "다시 요청"), resume, actions);
                return;
            }
            status.textContent = "";
            const t = task;
            const result = t.result;
            say("assistant", tr("Completed", "완료") +
                " · " +
                plan.estimate.target +
                (result
                    ? " · " +
                        plan.estimate.compute +
                        " · " +
                        t.computed +
                        tr(" computed · ", " 계산 · ") +
                        t.reused +
                        tr(" reused", " 재사용")
                    : ""));
            option(tr("Continue", "이어서 대화"), resume, actions);
            if (result) {
                const img = el("img");
                img.className = "agent-preview";
                img.alt = plan.estimate.compute;
                review.append(img);
                option(tr("Show in Viewer", "뷰어에서 보기"), () => void show(result, display).catch(fail), actions).className = "agent-save";
                const data = await post("derived-frame", {
                    result,
                    frame: plan.estimate.first,
                });
                if (pane.isConnected)
                    img.src = "data:image/png;base64," + data.image;
            }
            else if (t.release) {
                const ref = t.release;
                if (archive) {
                    const sizeInput = el("input");
                    sizeInput.type = "number";
                    sizeInput.min = "1";
                    sizeInput.max = budget.max;
                    sizeInput.value = budget.value;
                    review.append(field(tr("Maximum ZIP size (MiB)", "ZIP 용량 상한 (MiB)"), sizeInput));
                    option(tr("Review ZIP", "ZIP 검토"), async () => {
                        try {
                            if (!sizeInput.reportValidity() || !sizeInput.value)
                                return;
                            const next = await post("op-plan", {
                                operation: "materialize",
                                request: { release: ref },
                                max_output_bytes: sizeInput.valueAsNumber * 1024 ** 2,
                            });
                            review.replaceChildren();
                            AgentReview.summarize(review, next);
                            present(next, undefined, false);
                        }
                        catch (err) {
                            fail(err);
                        }
                    }, actions).className = "agent-save";
                }
                else {
                    const a = el("a", tr("Open release", "릴리즈 열기"));
                    a.href = "#data/" + ref;
                    a.onclick = () => Assistant.dismiss();
                    actions.append(a);
                }
            }
        }
        function buttons() {
            actions.replaceChildren(edit, el("span", undefined, "space"), send, approve);
        }
        function resume() {
            buttons();
            stage(false);
            quick.replaceChildren();
            conversation.scrollTop = conversation.scrollHeight;
            question.focus();
        }
        function present(plan, result, archive = false, target = Live.binding()) {
            buttons();
            stage(true);
            const previous = location.hash;
            edit.disabled = false;
            if (archive)
                review.append(el("p", tr("Create references now. Review ZIP storage after this finishes.", "우선 참조 릴리즈를 만들고 완료 후 ZIP 저장을 검토합니다.")));
            approve.textContent = plan
                ? tr("Start in background", "백그라운드 실행")
                : tr("Apply to Viewer", "뷰어에 적용");
            approve.onclick = async () => {
                edit.disabled = approve.disabled = true;
                try {
                    if (!pane.isConnected ||
                        (location.pathname.endsWith("/workspace") &&
                            location.hash !== previous))
                        throw Error("View changed. Reopen Agent.");
                    if (!plan) {
                        if (!target || !result)
                            throw Error("No active viewer");
                        if (result.operation === "layer") {
                            const layer = Derived.layer();
                            if (!layer)
                                throw Error("No result attached");
                            await show(layer.result, result.request.display, target);
                        }
                        else {
                            await Live.adjust(result.request, target);
                            if (!pane.isConnected)
                                return;
                            say("assistant", tr("Applied to Viewer", "뷰어에 적용됨"));
                            resume();
                        }
                        return;
                    }
                    const task = await post("op-submit", {
                        plan: plan.plan,
                        confirm: plan.confirm,
                    });
                    WorkspaceTasks.refresh();
                    if (!pane.isConnected)
                        return;
                    try {
                        await watch(task.id, plan, result?.display ?? "side", archive);
                    }
                    catch (err) {
                        fail(err);
                        if (!actions.contains(approve))
                            option(tr("Check again", "다시 확인"), () => void watch(task.id, plan, result?.display ?? "side", archive).catch(fail), actions);
                    }
                }
                catch (err) {
                    fail(err);
                    edit.disabled = approve.disabled = false;
                }
            };
        }
        function askFormat(plan, result) {
            say("assistant", tr("How should I store this release? A ZIP requires a second approval.", "릴리즈를 어떻게 저장할까요? ZIP은 별도 승인이 필요해요."));
            function pick(zip) {
                say("user", zip ? "Reference + ZIP" : "Reference");
                quick.replaceChildren();
                review.replaceChildren();
                AgentReview.summarize(review, plan);
                present(plan, result, zip);
            }
            option(tr("References only", "참조만 저장"), () => pick(false));
            option(tr("References + ZIP", "참조 및 ZIP"), () => pick(true));
        }
        send.onclick = async () => {
            const prompt = question.value.trim();
            if (!prompt) {
                question.focus();
                return;
            }
            if (!cap.hidden && !budget.reportValidity())
                return;
            const action = scope.value;
            const requestedView = Live.binding();
            const history = turns.slice(-6);
            say("user", prompt);
            quick.replaceChildren();
            question.value = "";
            model.disabled = reset.disabled = send.disabled = true;
            inputs.inert = form.inert = true;
            status.classList.remove("attention");
            status.textContent = tr("Thinking…", "생각 중…");
            try {
                const layer = Derived.layer();
                const result = await post("propose", {
                    scope: action,
                    selection,
                    prompt,
                    history,
                    ...(action === "viewer"
                        ? {
                            viewer: {
                                ...Live.context(),
                                operators,
                                can_derive: !!source,
                                derived: layer
                                    ? {
                                        operator: layer.info.operator.title,
                                        display: layer.display,
                                    }
                                    : null,
                            },
                        }
                        : { inputs: [...selected] }),
                });
                if (!pane.isConnected)
                    return;
                status.textContent = "";
                if (result.answer || result.clarify) {
                    say("assistant", result.answer || result.clarify);
                    if (result.diagram)
                        await diagram(result.diagram);
                    for (const choice of result.choices ?? [])
                        option(choice, () => {
                            question.value = choice;
                            send.click();
                        });
                    return;
                }
                review.replaceChildren();
                if (result.operation === "viewer" || result.operation === "layer") {
                    review.append(el("strong", tr("Temporary Viewer changes", "뷰어 임시 변경")));
                    const request = result.request;
                    const changes = Object.entries(request).flatMap(([key, val]) => key === "patch" ? Object.keys(val) : [key]);
                    review.append(el("p", result.operation === "layer"
                        ? tr("Display", "표시") + " · " + request.display
                        : changes.join("  ·  ")));
                    AgentReview.details(review, request);
                    present(undefined, result, false, requestedView);
                    return;
                }
                status.textContent = tr("Checking inputs on the owner…", "원본 머신에서 입력 확인 중…");
                const { operation, request } = result;
                if (operation === "compute" && !source)
                    throw Error("Open a registered recording");
                const plan = await post("op-plan", {
                    operation,
                    request: operation === "compute"
                        ? { ...request, ...source }
                        : operation === "derive" && action === "viewer" && source
                            ? {
                                ...request,
                                parents: [source.release],
                                episodes: [source.episode],
                            }
                            : request,
                    ...(cap.hidden
                        ? {}
                        : { max_output_bytes: budget.valueAsNumber * 1024 ** 2 }),
                });
                if (!pane.isConnected)
                    return;
                status.textContent = "";
                if (operation === "derive" && !result.format) {
                    askFormat(plan, result);
                    return;
                }
                AgentReview.summarize(review, plan);
                present(plan, result, result.format === "zip");
            }
            catch (error) {
                fail(error);
                question.value = prompt;
            }
            finally {
                inputs.inert = form.inert = false;
                model.disabled = !review.hidden;
                send.disabled = reset.disabled = false;
                if (pane.isConnected &&
                    !form.hidden &&
                    (pane.contains(document.activeElement) ||
                        document.activeElement === document.body))
                    question.focus();
            }
        };
    }
    Proposal.open = open;
})(Proposal || (Proposal = {}));
