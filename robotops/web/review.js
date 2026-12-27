// Generated from frontend/src/review.ts. Run npm run build in frontend.
"use strict";
let tabName = "review", panelRequest = 0;
function goToFrame(id, k, cam, reference) {
    $("drawer").close();
    $("filter").value = "";
    $("family").value = "";
    choose(id, k, cam, reference);
    document.querySelector("main").scrollIntoView({ block: "start" });
}
function block(label, desc) {
    const node = el("section");
    node.append(el("h2", label));
    if (desc)
        node.append(el("p", desc));
    $("drawerBody").append(node);
    return node;
}
function frameLinks(box, report, issue) {
    const size = 12;
    const reference = issue.revision
        ? { report, key: issue.key, result: issue.revision }
        : null;
    if (!issue.count) {
        const open = el("button", "시연 열기");
        open.disabled = !issue.available;
        open.onclick = () => goToFrame(issue.id, null, null, reference);
        box.append(open);
        return;
    }
    function draw(page) {
        const links = el("div", undefined, "frameLinks");
        for (const frame of page.frames) {
            const b = el("button", "#" + frame);
            b.disabled = !page.available;
            b.onclick = () => goToFrame(page.id, frame, null, reference);
            links.append(b);
        }
        box.replaceChildren(links);
        if (page.count <= size || !page.revision)
            return;
        const start = page.frame_offset, end = start + page.frames.length;
        const pager = el("div", undefined, "framePager");
        const info = el("small", start + 1 + "–" + end + " / " + page.count);
        info.setAttribute("aria-live", "polite");
        function control(label, offset) {
            const b = el("button", label);
            b.disabled = offset < 0 || offset >= page.count || offset === start;
            b.onclick = async () => {
                for (const btn of pager.querySelectorAll("button"))
                    btn.disabled = true;
                info.textContent = "조회 중…";
                const params = query({ ...reference, id: page.id, offset });
                try {
                    const next = await get("issue-frames?" + params);
                    if (pager.isConnected)
                        draw(next);
                }
                catch (err) {
                    if (pager.isConnected)
                        box.replaceChildren(el("p", String(err) + " · 목록을 새로고침하세요.", "WARN"));
                }
            };
            return b;
        }
        pager.append(control("처음", 0), control("이전", start - size), info, control("다음", start + size), control("마지막", Math.floor((page.count - 1) / size) * size));
        box.append(pager);
    }
    draw(issue);
}
function findingList(area, chosen, items) {
    const tools = el("div", undefined, "issueTools"), q = el("input"), status = el("select"), count = el("small");
    q.id = "issueQuery";
    q.type = "search";
    q.placeholder = "시연 ID·제목·검사명 검색";
    q.setAttribute("aria-label", "검토 목록 검색");
    status.id = "issueStatus";
    status.setAttribute("aria-label", "검사 상태");
    for (const [value, name] of [
        ["", "모든 상태"],
        ["FAIL", "실패"],
        ["WARN", "경고"],
    ])
        status.add(new Option(name, value));
    count.setAttribute("aria-live", "polite");
    tools.append(q, status, count);
    area.append(tools);
    const entries = items.map((r) => {
        const row = el("div", undefined, "result"), detail = el("div"), buttons = el("div", undefined, "chips");
        detail.append(el("em", r.status, r.status), el("strong", " " + r.title), el("p", r.key + " · " + r.note), el("small", r.id + (r.count ? "　·　문제 " + r.count.toLocaleString() + "행" : "")));
        row.append(detail, buttons);
        area.append(row);
        if (!r.available)
            detail.append(el("p", "현재 목록에 없음", "WARN"));
        frameLinks(buttons, chosen, r);
        return {
            row,
            status: r.status,
            text: [r.id, r.title, r.key, r.note].join(" ").toLowerCase(),
        };
    });
    function filter() {
        const query = q.value.trim().toLowerCase();
        let found = 0;
        for (const entry of entries) {
            entry.row.hidden =
                (status.value !== "" && entry.status !== status.value) ||
                    !entry.text.includes(query);
            if (!entry.row.hidden)
                found++;
        }
        count.textContent = found + " / " + entries.length + "건";
    }
    q.oninput = filter;
    status.onchange = filter;
    filter();
}
function sourceCheck(area, report, item) {
    const section = el("div", undefined, "auditSources"), button = el("button", "원본 대조"), status = el("small", "저장된 입력 정보와 현재 파일·검사 코드 비교");
    status.setAttribute("aria-live", "polite");
    const detail = el("div", undefined, "auditDifferences");
    const labels = {
        unavailable: "현재 목록에 없음",
        changed_source: "원본 변경",
        changed_rules: "검사 코드 변경",
        changed_source_and_rules: "원본과 검사 코드 변경",
        unreadable: "접근 실패",
        legacy_fingerprint: "이전 형식이라 구분 불가",
        no_fingerprint: "저장된 지문 없음",
    };
    section.append(button, status, detail);
    area.append(section);
    button.onclick = async () => {
        button.disabled = true;
        status.textContent = "원본 대조 중…";
        detail.replaceChildren();
        try {
            const data = await get("audit-sources?" + new URLSearchParams({ report, rev: item.revision }));
            if (!section.isConnected)
                return;
            const { matched, differences } = data.sources;
            const unknown = differences.filter((d) => !d.reason.startsWith("changed_")).length;
            status.textContent =
                unknown === item.total
                    ? item.total + "편 대조 불가"
                    : matched +
                        " / " +
                        item.total +
                        "편 일치" +
                        (differences.length
                            ? " · 확인 필요 " + differences.length + "편"
                            : "");
            if (!differences.length)
                return;
            const groups = new Map();
            for (const d of differences) {
                if (!groups.has(d.reason))
                    groups.set(d.reason, []);
                groups.get(d.reason).push(d.id);
            }
            for (const [reason, ids] of groups) {
                const row = el("details"), summary = el("summary", (labels[reason] || reason) + " · " + ids.length + "편");
                row.open = differences.length <= 6;
                row.append(summary, el("p", ids.join(", ")));
                detail.append(row);
            }
        }
        catch (err) {
            if (section.isConnected)
                status.textContent = String(err);
        }
        finally {
            button.disabled = false;
        }
    };
}
function renderReview(obj) {
    const entries = Object.entries(obj.reports);
    if (!entries.length) {
        block("저장된 검사가 없습니다.", "Validation 폴더에 audit 결과를 저장한 다음 새로고침하세요.");
        return;
    }
    const bar = el("div", undefined, "switch");
    $("drawerBody").append(bar);
    const area = el("div");
    $("drawerBody").append(area);
    function draw(chosen) {
        area.replaceChildren();
        [...bar.querySelectorAll("button")].forEach((b) => b.classList.toggle("current", b.dataset.key === chosen));
        const item = obj.reports[chosen], stats = el("div", undefined, "stats");
        for (const [label, num] of [
            ["검사한 시연", item.completed + " / " + (item.total ?? "…")],
            ["검사한 행", item.rows.toLocaleString()],
            ["실패 항목", item.checks.FAIL || 0],
            ["경고 항목", item.checks.WARN || 0],
        ]) {
            let tile = el("div");
            tile.append(el("small", label), el("b", num));
            stats.append(tile);
        }
        area.append(stats);
        const busy = item.state === "running" || item.state === "changed";
        if (item.state === "running")
            area.append(el("p", "검사 진행 중 · 마지막으로 저장된 수치입니다. 검사가 끝난 뒤 새로고침하세요.", "WARN"));
        if (item.state === "changed")
            area.append(el("p", "조회 중 검사 결과가 바뀌었습니다. 새로고침하세요.", "WARN"));
        if (item.state === "incomplete")
            area.append(el("p", "미완료 · 현재 실행 중인 검사가 없습니다. 같은 폴더와 검사 모드로 --resume을 지정하면 이어 갈 수 있습니다.", "WARN"));
        if (item.updated === null) {
            area.append(el("p", "첫 요약이 아직 저장되지 않았습니다."));
            return;
        }
        area.append(el("p", "저장된 결과 · " +
            new Date(item.updated * 1000).toLocaleString("ko-KR") +
            (busy ? "" : "　 문제 행을 누르면 해당 시연으로 이동합니다.")));
        if (busy)
            return;
        area.append(el("p", item.presentation_episodes == null
            ? "이전 검사 기록입니다. 영상 표시 시각 검사가 추가되기 전 결과일 수 있습니다."
            : "영상 표시 시각으로 검사한 시연 " +
                item.presentation_episodes +
                "편"));
        if (item.unreadable)
            area.append(el("p", "읽기 실패 " + item.unreadable + "편", "FAIL"));
        if (item.consistent === false)
            area.append(el("p", "세부 결과와 요약이 일치하지 않습니다. 검사 진행 상태와 결과 파일을 확인하세요.", "FAIL"));
        if (item.html_changed)
            area.append(el("p", "저장된 HTML이 없거나 바뀌었습니다. 화면은 JSON에서 읽은 결과입니다.", "FAIL"));
        if (item.without_digest)
            area.append(el("p", "저장된 결과 해시가 없는 시연 " + item.without_digest + "편", "WARN"));
        if (item.complete && item.revision)
            sourceCheck(area, chosen, item);
        if (!item.issues.length &&
            item.complete !== false &&
            item.consistent !== false &&
            item.completed === item.total)
            area.append(el("p", "현재 기록에 실패나 경고가 없습니다."));
        if (item.issues.length)
            findingList(area, chosen, item.issues);
    }
    for (const [key, r] of entries) {
        const b = el("button", r.deep ? "전체 디코딩" : "기본 검사");
        b.dataset.key = key;
        b.onclick = () => draw(key);
        bar.append(b);
    }
    draw(entries[0][0]);
}
const jobNames = {
    running: "실행 중",
    queued: "대기",
    failed: "실패",
    interrupted: "중단",
    cancelled: "취소",
    completed: "완료",
    unreadable: "읽기 실패",
};
let jobFilter = { state: "", q: "", offset: 0 };
function jobPage(next) {
    jobFilter = { ...jobFilter, ...next };
    panel("jobs");
}
function jobTools(obj) {
    jobFilter.offset = obj.offset;
    const form = el("form", undefined, "jobTools"), q = el("input"), status = el("select"), submit = el("button", "검색"), reset = el("button", "초기화");
    q.type = "search";
    q.id = "jobQuery";
    q.value = jobFilter.q;
    q.placeholder = "작업 ID 또는 제목";
    q.setAttribute("aria-label", "작업 ID 또는 제목");
    status.id = "jobState";
    status.setAttribute("aria-label", "작업 상태");
    status.add(new Option("전체 상태 · " + obj.total, ""));
    for (const [k, v] of Object.entries(jobNames))
        status.add(new Option(v + " · " + (obj.states[k] || 0), k));
    status.value = jobFilter.state;
    reset.id = "jobReset";
    reset.type = "button";
    reset.onclick = () => jobPage({ state: "", q: "", offset: 0 });
    form.onsubmit = (event) => {
        event.preventDefault();
        jobPage({ state: status.value, q: q.value.trim(), offset: 0 });
    };
    status.onchange = () => form.requestSubmit();
    form.append(q, submit, status, reset);
    const bar = el("div", undefined, "framePager jobPages");
    const from = obj.offset, end = from + obj.jobs.length;
    const info = el("small", obj.matched ? from + 1 + "–" + end + " / " + obj.matched : "0 / 0");
    info.setAttribute("aria-live", "polite");
    function pageButton(label, offset) {
        const b = el("button", label);
        b.disabled = offset < 0 || offset >= obj.matched || offset === from;
        b.onclick = () => jobPage({ offset });
        return b;
    }
    bar.append(pageButton("이전 작업", from - obj.limit), info, pageButton("다음 작업", from + obj.limit));
    const area = el("div", undefined, "jobSummary");
    const counts = obj.states;
    for (const key of [
        "running",
        "queued",
        "failed",
        "interrupted",
        "unreadable",
    ]) {
        if (!counts[key])
            continue;
        const b = el("button", jobNames[key] + " " + counts[key], key === status.value ? "current" : "");
        b.onclick = () => jobPage({ q: "", state: key, offset: 0 });
        b.title = "전체 작업에서 " + jobNames[key] + "만 보기";
        area.append(b);
    }
    $("drawerBody").append(area, form, bar);
}
function renderJobs(obj) {
    if (!obj.total) {
        block("아직 실행한 작업이 없습니다.", "robotctl submit으로 작업을 시작할 수 있습니다.");
        return;
    }
    jobTools(obj);
    if (!obj.jobs.length)
        block("검색 결과가 없습니다.", "상태나 검색어를 바꾸거나 초기화를 누르세요.");
    for (const j of obj.jobs) {
        if (j.status === "unreadable") {
            block(j.id, "작업 상태를 읽을 수 없습니다. state.json 파일을 확인하세요.");
            continue;
        }
        const s = block(j.title || j.id, j.id +
            " · " +
            j.step +
            " / " +
            j.total +
            " 단계 · " +
            new Date(j.created).toLocaleString("ko-KR"));
        s.className = "jobCard";
        s.querySelector("h2").prepend(el("span", jobNames[j.status], "jobBadge " + j.status));
        if (j.waiting_for_models)
            s.append(el("p", "이 뷰어 환경에는 " +
                obj.missing_model_packages.join(", ") +
                " 패키지가 없습니다. 모델 환경에서 같은 ROBOTOPS_HOME으로 robotctl worker를 실행하세요.", "WARN"));
        if (j.error)
            s.append(el("p", j.error, "FAIL"));
        let lastStep;
        for (const m of j.outputs) {
            const available = catalog.some((x) => x.id === m.episode);
            if (lastStep !== m.step) {
                lastStep = m.step;
                s.append(el("small", m.step +
                    1 +
                    "단계 · " +
                    m.episode +
                    " · " +
                    (m.camera || "기본 카메라") +
                    " · #" +
                    m.frames[0] +
                    " 열기 · 입력 " +
                    m.frames.length +
                    "개", "jobInput"));
                if (!available)
                    s.append(el("p", "현재 목록에 없는 시연입니다.", "WARN"));
                if (!m.sealed)
                    s.append(el("p", "완료된 단계의 검증 기록이 없습니다.", "WARN"));
            }
            const jump = (frame) => goToFrame(m.episode, frame, m.camera, {
                job: j.id,
                step: m.step,
                prediction: m.prediction,
                result: m.result,
                frame,
            });
            const b = el("button", m.task + " · " + m.device + (m.cache_hit ? " · 캐시" : "") + " ↗");
            b.title = m.episode + " #" + m.frames[0];
            b.onclick = () => jump(m.frames[0]);
            b.disabled = !available;
            s.append(b);
            if (m.task === "segment" && Array.isArray(m.foreground_pixels)) {
                const pixels = m.foreground_pixels;
                const empty = m.frames.filter((_, k) => pixels[k] === 0);
                if (empty.length) {
                    const open = el("button", "빈 마스크 " +
                        empty.length +
                        " / " +
                        m.frames.length +
                        " · #" +
                        empty[0] +
                        " ↗", "WARN");
                    open.disabled = b.disabled;
                    open.onclick = () => jump(empty[0]);
                    s.append(open);
                }
            }
        }
    }
}
function renderNear(obj) {
    const ref = obj.reference;
    const s = block("기준 프레임 #" + ref.frame, ref.cam +
        " · 현재 위치에서 가장 가까운 색인 프레임을 사용합니다. 점수는 DINOv2 코사인 유사도입니다.");
    for (const note of obj.warnings || [])
        s.append(el("p", note, "WARN"));
    const cards = el("div", undefined, "similar");
    s.append(cards);
    for (const r of obj.results) {
        const b = el("button"), im = el("img");
        im.alt = r.title;
        im.loading = "lazy";
        im.onerror = () => {
            b.disabled = true;
            b.replaceChildren(el("strong", "영상 읽기 실패", "WARN"), el("div", r.title), el("small", r.cam + " · #" + r.frame), el("p", "결과를 새로고침하세요."));
        };
        im.src =
            uri("frame", r.id) +
                "&cam=" +
                encodeURIComponent(r.cam) +
                "&i=" +
                r.frame +
                "&rev=" +
                r.revision;
        b.append(im, el("strong", r.family + " · " + r.similarity.toFixed(3)), el("div", r.title), el("small", r.cam + " · #" + r.frame));
        b.onclick = () => goToFrame(r.id, r.frame, r.cam, { rev: r.revision });
        cards.append(b);
    }
}
async function panel(which) {
    if (which === "near" && !e)
        return;
    stop();
    tabName = which;
    const seq = ++panelRequest;
    $("drawerName").textContent = {
        near: "비슷한 장면",
        review: "검토 목록",
        jobs: "실험 기록",
    }[which];
    $("drawerBody").replaceChildren(el("p", "불러오는 중…"));
    if (!$("drawer").open)
        $("drawer").showModal();
    try {
        async function show(path, render) {
            const obj = await get(path);
            if (seq !== panelRequest)
                return;
            $("drawerBody").replaceChildren();
            $("drawerBody").scrollTop = 0;
            for (const note of obj.errors || [])
                $("drawerBody").append(el("p", note, "WARN"));
            render(obj);
        }
        if (which === "near") {
            const ep = current();
            await show(uri("neighbors", ep.id) + "&i=" + i + "&rev=" + ep.revision, renderNear);
        }
        else if (which === "jobs")
            await show("job-history?" + query(jobFilter), renderJobs);
        else
            await show("overview?reports_only=1", renderReview);
    }
    catch (err) {
        if (seq !== panelRequest)
            return;
        $("drawerBody").replaceChildren(el("p", String(err), "WARN"));
        if (which === "jobs") {
            const reset = el("button", "전체 작업 다시 불러오기");
            reset.onclick = () => jobPage({ q: "", state: "", offset: 0 });
            $("drawerBody").append(reset);
        }
    }
}
for (const which of ["review", "jobs", "near"])
    $(which).onclick = () => panel(which);
$("close").onclick = () => $("drawer").close();
$("again").onclick = () => panel(tabName);
