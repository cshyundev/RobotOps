// Generated from frontend/src/lineage.ts. Run npm run build in frontend.
"use strict";
// Direct edges only. Never resolve a pin through the project's current defaults.
var Lineage;
(function (Lineage) {
    const tr = (en, ko) => (isKorean ? ko : en);
    const labels = {
        release: tr("Release", "릴리스"),
        run: tr("Run", "실험"),
        report: tr("Report", "보고서"),
        artifact: tr("Artifact", "아티팩트"),
    };
    function slot(kind, id, project = "") {
        const region = el("section", undefined, "flow");
        region.ariaLabel = ui("Lineage");
        Object.assign(region.dataset, { kind, id, project });
        return region.outerHTML;
    }
    Lineage.slot = slot;
    function card(v, name, current = false) {
        const path = v.kind === "release"
            ? "lineage/" + v.id
            : "project/" + v.project + "/" + v.kind + "s/" + v.id;
        const item = current || v.deleted ? el("div") : el("a");
        if (item instanceof HTMLAnchorElement)
            item.href = "#" + path;
        item.className = "flow-node " + v.kind + (current ? " current" : "");
        const project = v.project ? name(v.project) : "";
        const desc = v.kind === "artifact" || (v.kind !== "release" && v.id.length > 24)
            ? project
            : [project, v.id].filter(Boolean).join(" / ");
        item.append(el("small", labels[v.kind] + (v.deleted ? tr(" · Deleted", " · 삭제됨") : "")), el("b", v.label));
        if (desc)
            item.append(el("span", desc));
        return item;
    }
    function attach(root, api, projectName) {
        for (const box of root.querySelectorAll(".flow")) {
            const { kind, id, project } = box.dataset;
            const key = [kind, project, id].join("/");
            const saved = history.state?.lineage;
            let before = saved?.key === key ? saved.before : 0, after = saved?.key === key ? saved.after : 0, started = false;
            const limit = 4;
            function side(page, incoming) {
                const col = el("div", undefined, "flow-side");
                const offset = incoming ? before : after;
                const title = incoming ? tr("Inputs", "입력") : tr("Used in", "사용처");
                const header = el("div", undefined, "flow-heading");
                header.append(el("strong", title + " · " + page.total));
                col.append(header);
                if (page.total > limit) {
                    header.append(el("span", `${1 + offset}–${offset + page.items.length}`));
                    for (const step of [-limit, limit]) {
                        const b = el("button", step < 0 ? "‹" : "›");
                        b.ariaLabel =
                            title +
                                " " +
                                (step < 0 ? tr("previous", "이전") : tr("next", "다음"));
                        b.disabled = offset + step < 0 || offset + step >= page.total;
                        b.onclick = () => {
                            if (box.ariaBusy === "true")
                                return;
                            if (incoming)
                                before += step;
                            else
                                after += step;
                            history.replaceState({ ...history.state, lineage: { key, before, after } }, "");
                            void load();
                        };
                        header.append(b);
                    }
                }
                if (page.total)
                    col.append(...page.items.map((v) => card(v, projectName)));
                else
                    col.append(el("p", tr("None recorded", "기록 없음")));
                return col;
            }
            async function load() {
                started = true;
                box.ariaBusy = "true";
                if (!box.childElementCount)
                    box.textContent = ui("Lineage") + "…";
                try {
                    const data = await api("lineage", {
                        kind,
                        id,
                        project: project || undefined,
                        before,
                        after,
                        limit,
                    });
                    if (!box.isConnected)
                        return;
                    const map = el("div", undefined, "flow-map");
                    map.append(side(data.upstream, true), card(data.center, projectName, true), side(data.downstream, false));
                    box.replaceChildren(el("h2", ui("Lineage")), map);
                }
                catch (error) {
                    if (!box.isConnected ||
                        (error instanceof DOMException && error.name === "AbortError"))
                        return;
                    const retry = el("button", tr("Retry", "다시 시도"));
                    retry.onclick = () => void load();
                    box.replaceChildren(el("p", ui("Lineage") + " · " + String(error)), retry);
                }
                finally {
                    box.ariaBusy = "false";
                }
            }
            const parent = box.closest("details");
            if (!parent || parent.open)
                void load();
            else
                parent.addEventListener("toggle", () => {
                    if (parent.open && !started)
                        void load();
                });
        }
    }
    Lineage.attach = attach;
})(Lineage || (Lineage = {}));
