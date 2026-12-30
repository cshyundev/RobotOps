// Generated from frontend/src/tasks.ts. Run npm run build in frontend.
"use strict";
// Poll the owner of the open workspace. No submissions or retries here.
var WorkspaceTasks;
(function (WorkspaceTasks) {
    const tr = (en, ko) => (isKorean ? ko : en);
    const labels = {
        waiting: tr("Waiting for data worker", "데이터 작업 대기"),
        checking: tr("Checking inputs", "입력 확인"),
        publishing: tr("Preparing release", "릴리즈 준비"),
        running: tr("Running", "진행 중"),
        preparing: tr("Preparing", "준비 중"),
        cancelling: tr("Cancelling", "취소 중"),
        cancelled: tr("Cancelled", "취소됨"),
        completed: tr("Completed", "완료"),
        failed: tr("Failed", "실패"),
        interrupted: tr("Interrupted", "중단됨"),
        finalizing: tr("Finalizing", "마무리 중"),
        archive: tr("Writing ZIP", "ZIP 작성 중"),
        compute: tr("Run operator", "추론 실행"),
        inference: tr("Computing", "추론 중"),
        hashing: tr("Hashing", "해시 계산 중"),
        checksum: tr("Checking ZIP", "ZIP 검증 중"),
        verify: tr("Verify", "검증"),
        register: tr("Register", "등록"),
        refresh: tr("Refresh", "갱신"),
        derive: tr("Create release", "릴리스 생성"),
        recreate: tr("Recreate", "다시 생성"),
        materialize: tr("Store ZIP", "ZIP 저장"),
        "export-copy": tr("Export ZIP", "ZIP 내보내기"),
        "release-export": tr("Export", "내보내기"),
    };
    const label = (v) => (Object.hasOwn(labels, v) ? labels[v] : v);
    const active = (v) => ["running", "cancelling", "finalizing"].includes(v.status);
    const fmt = (n) => n.toLocaleString();
    WorkspaceTasks.title = tr("Tasks", "작업");
    WorkspaceTasks.heading = tr("Workspace tasks", "워크스페이스 작업");
    WorkspaceTasks.description = tr("Progress is shown for each stage. Keep the app or CLI running. Cancellation takes effect at the next safe point before finalization.", "진행률은 단계별로 표시됩니다. 작업을 실행한 앱이나 CLI를 종료하지 마세요. 취소는 마무리 단계 전, 다음 안전한 시점에 적용됩니다.");
    let update = () => { };
    function refresh() {
        update();
    }
    WorkspaceTasks.refresh = refresh;
    function attach(signal, api, bytes, fail) {
        const link = document.querySelector("#taskLink");
        const list = document.querySelector("#taskList");
        let timer = 0, busy = false;
        const later = (ms) => {
            clearTimeout(timer);
            if (!signal.aborted)
                timer = window.setTimeout(poll, ms);
        };
        function row(t) {
            const box = el("article", undefined, "ws-box task-row");
            const top = el("div", undefined, "ws-row");
            const status = el("span", label(t.status), "ws-chip");
            box.dataset.status = t.status;
            top.append(el("strong", label(t.action) + " · " + t.target), status);
            const detail = el("small", new Date(t.started * 1000).toLocaleString() + " · " + t.id);
            if (t.cancellable) {
                const stop = el("button", tr("Cancel", "취소"));
                stop.onclick = async () => {
                    stop.disabled = true;
                    try {
                        await api("cancel-task", { id: t.id });
                    }
                    catch (e) {
                        fail(e);
                    }
                    later(0);
                };
                top.append(stop);
            }
            box.append(top, detail);
            if (active(t)) {
                const bar = el("progress");
                const fields = [label(t.phase)];
                if (t.total_files !== undefined)
                    fields.push(fmt(t.files ?? 0) +
                        " / " +
                        fmt(t.total_files) +
                        tr(" files", "개 파일"));
                if (t.episodes)
                    fields.push(tr("Episode ", "에피소드 ") + t.episode + " / " + t.episodes);
                if (t.cameras)
                    fields.push(tr("Camera ", "카메라 ") + t.camera + " / " + t.cameras);
                if (t.frames)
                    fields.push(fmt(t.frame ?? 0) +
                        " / " +
                        fmt(t.frames) +
                        tr(" frames", " 프레임"));
                if (t.bytes !== undefined)
                    fields.push(bytes(t.bytes) +
                        (t.total_bytes ? " / " + bytes(t.total_bytes) : ""));
                if (t.total_bytes || t.frames) {
                    bar.max = t.total_bytes || t.frames || 1;
                    bar.value = t.total_bytes ? (t.bytes ?? 0) : (t.frame ?? 0);
                    fields.push(Math.floor(100 * bar.position) + "%");
                }
                bar.setAttribute("aria-label", fields.join(" · "));
                box.append(bar, el("div", fields.join(" · ")));
            }
            else {
                if (t.verification || t.error || t.name || t.release)
                    box.append(el("div", [t.verification, t.error, t.name, t.release]
                        .filter(Boolean)
                        .join(" · ")));
                if (t.name && t.sha256)
                    box.append(el("small", t.sha256));
                if (t.release &&
                    ["register", "refresh", "derive", "recreate"].includes(t.action)) {
                    const open = el("a", tr("Open viewer", "Viewer 열기"));
                    open.href =
                        "#data/" + encodeURIComponent(t.release).replace("%40", "@");
                    box.append(open);
                }
            }
            return box;
        }
        let last = "";
        async function poll() {
            if (!link.isConnected || signal.aborted || busy)
                return;
            busy = true;
            let delay = list ? 3000 : 15000;
            try {
                const { items } = await api("tasks", {
                    limit: list ? 40 : 20,
                });
                if (signal.aborted)
                    return;
                const count = items.filter(active).length;
                if (count)
                    delay = list ? 500 : 1200;
                link.hidden = !!list || !count;
                link.textContent = "◷　" + WorkspaceTasks.title + (count ? " · " + count : "");
                link.classList.toggle("busy", !!count);
                if (list && JSON.stringify(items) !== last) {
                    last = JSON.stringify(items);
                    list.replaceChildren(...items.map(row));
                    if (!items.length)
                        list.append(el("p", tr("No recent tasks.", "최근 작업이 없습니다.")));
                }
            }
            catch (e) {
                if (!signal.aborted && list) {
                    last = "";
                    list.textContent = String(e);
                }
            }
            finally {
                busy = false;
                later(delay);
            }
        }
        update = () => later(100);
        signal.addEventListener("abort", () => clearTimeout(timer), { once: true });
        void poll();
    }
    WorkspaceTasks.attach = attach;
})(WorkspaceTasks || (WorkspaceTasks = {}));
