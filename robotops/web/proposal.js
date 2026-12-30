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
    async function findInputs(prompt) {
        const [catalog, releases] = await Promise.all([
            get(ownerPath("catalog?details=1")).catch(() => ({ episodes: [] })),
            post("release-list", {}).catch(() => []),
        ]);
        const terms = prompt
            .toLowerCase()
            .split(/[^\p{L}\p{N}_@-]+/u)
            .filter((t) => t.length > 1);
        function rank(items) {
            return items
                .map((item) => {
                const name = (item.id + " " + item.title).toLowerCase();
                const score = terms.reduce((n, t) => n + (t === item.id.toLowerCase() ? 20 : name.includes(t) ? 1 : 0), 0);
                return { item, score };
            })
                .sort((a, b) => b.score - a.score)
                .filter(({ score }, index, all) => score > 0 || (all[0].score === 0 && index < 6))
                .slice(0, 10)
                .map(({ item }) => ({ ...item, title: item.title.slice(0, 100) }));
        }
        return {
            recordings: rank(catalog.episodes
                .filter((x) => x.id.length <= 256)
                .map(({ id, title }) => ({ id, title: title || id }))),
            releases: rank(releases.map(({ release, title, source, bytes }) => ({
                id: release,
                title,
                can_zip: !source && !bytes,
            }))),
        };
    }
    async function readFile(file) {
        const name = file.name.slice(0, 128);
        if (["image/png", "image/jpeg", "image/webp"].includes(file.type)) {
            if (file.size > 12 * 1024 ** 2)
                throw Error(tr("Choose an image below 12 MiB.", "12 MiB 이하 이미지를 선택하세요."));
            const img = await createImageBitmap(file);
            try {
                const scale = Math.min(1, 1600 / Math.max(img.width, img.height));
                const canvas = el("canvas");
                canvas.width = Math.max(1, Math.round(img.width * scale));
                canvas.height = Math.max(1, Math.round(img.height * scale));
                const ctx = canvas.getContext("2d");
                ctx.fillStyle = "white";
                ctx.fillRect(0, 0, canvas.width, canvas.height);
                ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
                return {
                    name,
                    kind: "image",
                    data: canvas.toDataURL("image/jpeg", 0.88).split(",")[1],
                };
            }
            finally {
                img.close();
            }
        }
        if (file.size > 24000)
            throw Error(tr("Choose a UTF-8 file up to 24 KB or a PNG, JPEG or WebP image.", "24 KB 이하 UTF-8 파일이나 PNG, JPEG, WebP 이미지를 선택하세요."));
        const data = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
        if (!data.trim() || data.includes("\0"))
            throw Error(tr("Choose a nonempty text file.", "내용이 있는 텍스트 파일을 선택하세요."));
        return { name, kind: "text", data };
    }
    function attachments(form, question, fail) {
        const input = el("input"), add = el("button", "＋"), chips = el("div", undefined, "chat-files");
        input.hidden = true;
        input.type = "file";
        input.multiple = true;
        input.id = "chatFiles";
        input.accept =
            "image/png,image/jpeg,image/webp,text/*,.md,.csv,.json,.log,.py,.yaml,.yml,.toml";
        add.title = add.ariaLabel = tr("Attach images or text files", "이미지 또는 텍스트 파일 첨부");
        add.onclick = () => input.click();
        let items = [], loading = false;
        function render() {
            chips.replaceChildren(input);
            items.forEach((item, index) => {
                const chip = el("button", item.name + " ×");
                chip.title = tr("Remove ", "제거 ") + item.name;
                if (item.kind === "image") {
                    const thumbnail = el("img");
                    thumbnail.src = "data:image/jpeg;base64," + item.data;
                    thumbnail.alt = "";
                    chip.prepend(thumbnail);
                }
                chip.onclick = () => {
                    items.splice(index, 1);
                    render();
                };
                chips.append(chip);
            });
        }
        async function attach(files) {
            if (loading || form.inert || form.hidden)
                return;
            loading = add.disabled = true;
            try {
                if (items.length + files.length > 4)
                    throw Error(tr("Up to four files per message.", "한 번에 파일 4개까지 첨부하세요."));
                const next = [...items, ...(await Promise.all(files.map(readFile)))];
                if (next.reduce((size, item) => size + item.data.length, 0) > 2500000)
                    throw Error(tr("Attachments too large.", "첨부 용량을 줄여 주세요."));
                items = next;
                render();
                question.focus();
            }
            catch (error) {
                fail(error);
            }
            finally {
                loading = add.disabled = false;
            }
        }
        input.onchange = () => {
            void attach(Array.from(input.files || []));
            input.value = "";
        };
        question.onpaste = (ev) => {
            if (ev.clipboardData?.files.length) {
                ev.preventDefault();
                void attach(Array.from(ev.clipboardData.files));
            }
        };
        form.ondragover = (ev) => ev.preventDefault();
        form.ondrop = (ev) => {
            ev.preventDefault();
            void attach(Array.from(ev.dataTransfer?.files || []));
        };
        render();
        return {
            chips,
            add,
            read: () => (loading ? null : items),
            clear: () => {
                items = [];
                render();
            },
        };
    }
    function open() {
        const pane = el("div", undefined, "agent-content proposal");
        pane.id = "agentRequest";
        const top = el("div", undefined, "agent-title"), close = el("button", "×");
        close.ariaLabel = ui("Close");
        close.onclick = () => Assistant.dismiss();
        top.append(el("strong", tr("Chat", "대화")), el("span", undefined, "space"), close);
        const form = el("section"), question = el("textarea"), budget = el("input");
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
        question.id = "agentPrompt";
        question.rows = 3;
        question.maxLength = 3000;
        budget.type = "number";
        budget.min = "1";
        budget.max = "8388607";
        budget.value = "1024";
        let binding = Live.binding(), source = binding && Derived.source(), selection;
        const conversation = el("div", undefined, "conversation"), quick = el("div", undefined, "agent-choices");
        const reset = el("button", tr("New chat", "새 대화"));
        top.insertBefore(reset, close);
        const contextKey = JSON.stringify([
            remoteMachine,
            location.hash,
            e?.revision,
            e?.id,
        ]);
        let turns = [];
        function session() {
            return JSON.stringify([
                contextKey,
                selection?.provider,
                selection?.model,
            ]);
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
            files.clear();
            enter();
            question.value = "";
            question.focus();
        };
        async function diagram(kind) {
            const line = el("div", undefined, "agent-graph");
            const context = Live.context();
            if (kind === "lineage" && (source || selected.size)) {
                const ids = source ? [source.release] : [...selected].slice(0, 6);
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
            else if (context) {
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
                if (!selected.size)
                    return;
                line.append(el("strong", tr("Related releases", "관련 릴리즈")));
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
        form.className = "agent-composer";
        question.ariaLabel = tr("Message", "메시지");
        question.placeholder = tr("What would you like to explore?", "궁금한 점이나 할 일을 입력하세요");
        const files = attachments(form, question, fail);
        const controls = Assistant.controls(({ model, provider }) => {
            if (!pane.isConnected)
                return;
            if (selection?.model !== model || selection.provider !== provider) {
                selection = { model, provider, effort: null };
                enter();
            }
        });
        note.textContent = tr("Sends recent chat, attachments and relevant dataset or Viewer details to the selected model.", "최근 대화, 첨부와 관련 데이터셋 또는 뷰어 정보를 선택한 모델에 보냅니다.");
        const toolbar = el("div", undefined, "chat-tools");
        send.title = send.ariaLabel = send.textContent;
        send.textContent = "↑";
        toolbar.append(files.add, controls.content, send);
        form.append(files.chips, question, toolbar);
        question.onfocus = () => controls.focus();
        actions.append(edit, el("span", undefined, "space"), approve);
        pane.append(top, box, conversation, quick, review, status, form, note, actions);
        conversation.setAttribute("role", "log");
        Assistant.mount(pane);
        const selected = new Set();
        function fail(error) {
            if (!pane.isConnected)
                return;
            status.textContent = String(error);
            status.classList.add("attention");
        }
        function stage(ready) {
            box.hidden =
                reset.hidden =
                    quick.hidden =
                        form.hidden =
                            note.hidden =
                                ready;
            actions.hidden = !ready;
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
        async function connect() {
            if (!pane.isConnected)
                return;
            binding = Live.binding();
            source = binding && Derived.source();
            if (!binding && (Live.direct || e)) {
                send.disabled = true;
                status.textContent = tr("Connecting to Viewer…", "뷰어 연결 중…");
                document.addEventListener("viewer-ready", () => void connect(), {
                    once: true,
                });
                return;
            }
            status.textContent = "";
            send.disabled = false;
            if (source) {
                send.disabled = true;
                try {
                    const [available, saved] = await Promise.all([
                        post("operators", {
                            limit: 50,
                        }),
                        post("derived-list", source),
                    ]);
                    if (!pane.isConnected)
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
                    fail(err);
                }
                finally {
                    send.disabled = false;
                }
            }
        }
        stage(false);
        question.focus();
        void connect();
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
            actions.replaceChildren(edit, el("span", undefined, "space"), approve);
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
            const attached = files.read();
            if (!attached)
                return;
            const prompt = question.value.trim() ||
                (attached.length
                    ? tr("Describe the attachments.", "첨부 내용을 설명해 줘.")
                    : "");
            if (!prompt) {
                question.focus();
                return;
            }
            const action = binding ? "viewer" : "auto";
            const requestedView = Live.binding();
            reset.disabled = send.disabled = form.inert = box.inert = true;
            status.classList.remove("attention");
            status.textContent = tr("Thinking…", "생각 중…");
            try {
                const chosen = await controls.selection();
                if (!pane.isConnected)
                    return;
                const layer = Derived.layer(), history = turns.slice(-6);
                const candidates = binding
                    ? undefined
                    : await findInputs([...history.map((t) => t.text), prompt].join(" "));
                if (!pane.isConnected)
                    return;
                selected.clear();
                candidates?.releases.forEach((r) => selected.add(r.id));
                quick.replaceChildren();
                question.value = "";
                say("user", [prompt, ...attached.map((a) => "＋ " + a.name)].join("\n"));
                const draft = source && typeof Workspace !== "undefined"
                    ? Workspace.currentDraft(source)
                    : undefined;
                const result = await post("propose", {
                    scope: action,
                    selection: chosen,
                    attachments: attached,
                    prompt,
                    history,
                    ...(action === "viewer"
                        ? {
                            viewer: {
                                ...Live.context(),
                                operators,
                                can_derive: !!source,
                                has_draft: draft !== undefined,
                                derived: layer
                                    ? {
                                        operator: layer.info.operator.title,
                                        display: layer.display,
                                    }
                                    : null,
                            },
                        }
                        : { candidates }),
                });
                if (!pane.isConnected)
                    return;
                status.textContent = "";
                files.clear();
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
                const { operation } = result;
                const { use_draft, ...request } = result.request;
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
                                ...(use_draft
                                    ? { drafts: { [source.episode]: draft } }
                                    : {}),
                            }
                            : request,
                    ...(operation !== "materialize"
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
                box.inert = form.inert = false;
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
