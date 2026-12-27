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
        const open = el("button", ui("Open recording"));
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
                info.textContent = ui("Checking…");
                const params = query({ ...reference, id: page.id, offset });
                try {
                    const next = await get("issue-frames?" + params);
                    if (pager.isConnected)
                        draw(next);
                }
                catch (err) {
                    if (pager.isConnected)
                        box.replaceChildren(el("p", String(err) + ui(" · Refresh the list."), "WARN"));
                }
            };
            return b;
        }
        pager.append(control(ui("First"), 0), control(ui("Previous"), start - size), info, control(ui("Next"), start + size), control(ui("Last"), Math.floor((page.count - 1) / size) * size));
        box.append(pager);
    }
    draw(issue);
}
function findingList(area, chosen, items) {
    const tools = el("div", undefined, "issueTools"), q = el("input"), status = el("select"), count = el("small");
    q.id = "issueQuery";
    q.type = "search";
    q.placeholder = ui("Search by ID, title or check");
    q.setAttribute("aria-label", ui("Search review list"));
    status.id = "issueStatus";
    status.setAttribute("aria-label", ui("Check status"));
    for (const [value, name] of [
        ["", ui("All statuses")],
        ["FAIL", ui("Failed")],
        ["WARN", ui("Warnings")],
    ])
        status.add(new Option(name, value));
    count.setAttribute("aria-live", "polite");
    tools.append(q, status, count);
    area.append(tools);
    const entries = items.map((r) => {
        const row = el("div", undefined, "result"), detail = el("div"), buttons = el("div", undefined, "chips");
        detail.append(el("em", r.status, r.status), el("strong", " " + r.title), el("p", r.key + " · " + diagnostic(r.note)), el("small", r.id +
            (r.count
                ? ui("　·　Issues · ") + r.count.toLocaleString() + ui(" rows")
                : "")));
        row.append(detail, buttons);
        area.append(row);
        if (!r.available)
            detail.append(el("p", ui("Missing from catalog"), "WARN"));
        frameLinks(buttons, chosen, r);
        return {
            row,
            status: r.status,
            text: [r.id, r.title, r.key, r.note, diagnostic(r.note)]
                .join(" ")
                .toLowerCase(),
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
        count.textContent = found + " / " + entries.length + (isKorean ? "건" : "");
    }
    q.oninput = filter;
    status.onchange = filter;
    filter();
}
function sourceCheck(area, report, item) {
    const section = el("div", undefined, "auditSources"), button = el("button", ui("Verify sources")), status = el("small", ui("Compare files and validation code with saved inputs"));
    status.setAttribute("aria-live", "polite");
    const detail = el("div", undefined, "auditDifferences");
    const labels = {
        unavailable: ui("Missing from catalog"),
        changed_source: ui("Source changed"),
        changed_rules: ui("Checks changed"),
        changed_source_and_rules: ui("Source and checks changed"),
        unreadable: ui("Inaccessible"),
        legacy_fingerprint: ui("Unknown in legacy format"),
        no_fingerprint: ui("No stored fingerprint"),
    };
    section.append(button, status, detail);
    area.append(section);
    button.onclick = async () => {
        button.disabled = true;
        status.textContent = ui("Verifying sources…");
        detail.replaceChildren();
        try {
            const data = await get("audit-sources?" + new URLSearchParams({ report, rev: item.revision }));
            if (!section.isConnected)
                return;
            const { matched, differences } = data.sources;
            const unknown = differences.filter((d) => !d.reason.startsWith("changed_")).length;
            status.textContent =
                unknown === item.total
                    ? item.total + ui(" unverified")
                    : matched +
                        " / " +
                        item.total +
                        ui(" matched") +
                        (differences.length
                            ? ui(" · Review needed · ") +
                                differences.length +
                                ui(" recordings")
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
                const row = el("details"), summary = el("summary", (labels[reason] || reason) + " · " + ids.length + ui(" recordings"));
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
        block(ui("No saved checks."), ui("Save audit results to the Validation folder and refresh."));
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
            [ui("Recordings checked"), item.completed + " / " + (item.total ?? "…")],
            [ui("Rows checked"), item.rows.toLocaleString()],
            [ui("Failed checks"), item.checks.FAIL || 0],
            [ui("Warning count"), item.checks.WARN || 0],
        ]) {
            let tile = el("div");
            tile.append(el("small", label), el("b", num));
            stats.append(tile);
        }
        area.append(stats);
        const busy = item.state === "running" || item.state === "changed";
        if (item.state === "running")
            area.append(el("p", ui("Audit running. These are the last saved counts. Refresh when complete."), "WARN"));
        if (item.state === "changed")
            area.append(el("p", ui("Results changed during this request. Refresh to continue."), "WARN"));
        if (item.state === "incomplete")
            area.append(el("p", ui("Incomplete. No audit is running. Use --resume with the same folder and mode."), "WARN"));
        if (item.updated === null) {
            area.append(el("p", ui("Waiting for the first summary.")));
            return;
        }
        area.append(el("p", ui("Saved checks · ") +
            new Date(item.updated * 1000).toLocaleString("ko-KR") +
            (busy ? "" : ui("　Select a flagged row to open the recording."))));
        if (busy)
            return;
        area.append(el("p", item.presentation_episodes == null
            ? ui("Older results may predate video timestamp checks.")
            : ui("Recordings checked for video timing · ") +
                item.presentation_episodes +
                ui(" recordings")));
        if (item.unreadable)
            area.append(el("p", ui("Read errors · ") + item.unreadable + ui(" recordings"), "FAIL"));
        if (item.consistent === false)
            area.append(el("p", ui("Details and summary disagree. Check audit status and results."), "FAIL"));
        if (item.html_changed)
            area.append(el("p", ui("The saved HTML changed or is missing. Showing the JSON results."), "FAIL"));
        if (item.without_digest)
            area.append(el("p", ui("Recordings missing a result hash · ") +
                item.without_digest +
                ui(" recordings"), "WARN"));
        if (item.complete && item.revision)
            sourceCheck(area, chosen, item);
        if (!item.issues.length &&
            item.complete !== false &&
            item.consistent !== false &&
            item.completed === item.total)
            area.append(el("p", ui("No failures or warnings in this report.")));
        if (item.issues.length)
            findingList(area, chosen, item.issues);
    }
    for (const [key, r] of entries) {
        const b = el("button", r.deep ? ui("Full decode") : ui("Basic checks"));
        b.dataset.key = key;
        b.onclick = () => draw(key);
        bar.append(b);
    }
    draw(entries[0][0]);
}
const jobNames = {
    running: ui("Running"),
    queued: ui("Queued"),
    failed: ui("Failed"),
    interrupted: ui("Interrupted"),
    cancelled: ui("Cancel"),
    completed: ui("Complete"),
    unreadable: ui("Read error"),
};
let jobFilter = { state: "", q: "", offset: 0 };
function jobPage(next) {
    jobFilter = { ...jobFilter, ...next };
    panel("jobs");
}
function jobTools(obj) {
    jobFilter.offset = obj.offset;
    const form = el("form", undefined, "jobTools"), q = el("input"), status = el("select"), submit = el("button", ui("Search")), reset = el("button", ui("Reset"));
    q.type = "search";
    q.id = "jobQuery";
    q.value = jobFilter.q;
    q.placeholder = ui("Job ID or title");
    q.setAttribute("aria-label", ui("Job ID or title"));
    status.id = "jobState";
    status.setAttribute("aria-label", ui("Job status"));
    status.add(new Option(ui("All states · ") + obj.total, ""));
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
    bar.append(pageButton(ui("Previous jobs"), from - obj.limit), info, pageButton(ui("Next jobs"), from + obj.limit));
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
        b.title = ui("Show ") + jobNames[key] + ui(" only");
        area.append(b);
    }
    $("drawerBody").append(area, form, bar);
}
function renderJobs(obj) {
    if (!obj.total) {
        block(ui("No jobs yet."), ui("Start a job with robotctl submit."));
        return;
    }
    jobTools(obj);
    if (!obj.jobs.length)
        block(ui("No results."), ui("Change the filters or reset the search."));
    for (const j of obj.jobs) {
        if (j.status === "unreadable") {
            block(j.id, ui("Cannot read job status. Check state.json."));
            continue;
        }
        const s = block(j.title || j.id, j.id +
            " · " +
            j.step +
            " / " +
            j.total +
            ui(" steps · ") +
            new Date(j.created).toLocaleString("ko-KR"));
        s.className = "jobCard";
        s.querySelector("h2").prepend(el("span", jobNames[j.status], "jobBadge " + j.status));
        if (j.waiting_for_models)
            s.append(el("p", ui("Missing packages · ") +
                obj.missing_model_packages.join(", ") +
                ui(". Run robotctl worker in the model environment using the same ROBOTOPS_HOME."), "WARN"));
        if (j.error)
            s.append(el("p", j.error, "FAIL"));
        let lastStep;
        for (const m of j.outputs) {
            const available = catalog.some((x) => x.id === m.episode);
            if (lastStep !== m.step) {
                lastStep = m.step;
                s.append(el("small", m.step +
                    1 +
                    ui(" steps · ") +
                    m.episode +
                    " · " +
                    (m.camera || ui("Default camera")) +
                    " · #" +
                    m.frames[0] +
                    ui(" open · inputs ") +
                    m.frames.length +
                    (isKorean ? "개" : ""), "jobInput"));
                if (!available)
                    s.append(el("p", ui("Recording missing from this catalog."), "WARN"));
                if (!m.sealed)
                    s.append(el("p", ui("No verification record for completed steps."), "WARN"));
            }
            const jump = (frame) => goToFrame(m.episode, frame, m.camera, {
                job: j.id,
                step: m.step,
                prediction: m.prediction,
                result: m.result,
                frame,
            });
            const b = el("button", m.task + " · " + m.device + (m.cache_hit ? ui(" · Cache") : "") + " ↗");
            b.title = m.episode + " #" + m.frames[0];
            b.onclick = () => jump(m.frames[0]);
            b.disabled = !available;
            s.append(b);
            if (m.task === "segment" && Array.isArray(m.foreground_pixels)) {
                const pixels = m.foreground_pixels;
                const empty = m.frames.filter((_, k) => pixels[k] === 0);
                if (empty.length) {
                    const open = el("button", ui("Empty masks · ") +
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
    const s = block(ui("Reference frame #") + ref.frame, ref.cam +
        ui(" · Using the nearest indexed frame. Scores use DINOv2 cosine similarity."));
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
            b.replaceChildren(el("strong", ui("Video read failed"), "WARN"), el("div", r.title), el("small", r.cam + " · #" + r.frame), el("p", ui("Refresh results.")));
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
        near: ui("Similar frames"),
        review: ui("Review"),
        jobs: ui("Job history"),
    }[which];
    $("drawerBody").replaceChildren(el("p", ui("Loading…")));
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
            const reset = el("button", ui("Reload all jobs"));
            reset.onclick = () => jobPage({ q: "", state: "", offset: 0 });
            $("drawerBody").append(reset);
        }
    }
}
for (const which of ["review", "jobs", "near"])
    $(which).onclick = () => panel(which);
$("close").onclick = () => $("drawer").close();
$("again").onclick = () => panel(tabName);
