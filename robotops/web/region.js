// Generated from frontend/src/region.ts. Run npm run build in frontend.
"use strict";
// A single-frame CPU preview. No queue access from the browser.
(() => {
    const modal = $("roi"), canvas = $("roiCanvas"), ctx = canvas.getContext("2d");
    let image = null, overlay = null, box = null, disk = null, anchor = null;
    let step;
    let revision, busy = false, version = 0, active = null, stale = false;
    const message = (text, good = false) => {
        $("roiStatus").textContent = text;
        $("roiStatus").classList.toggle("good", good);
    };
    function update() {
        $("roiSave").disabled = $("roiRun").disabled =
            stale || !box || busy || !!anchor;
        $("roiReset").disabled = stale || !image || busy;
        $("roiClear").disabled = stale || !disk || busy;
        $("roiCamera").disabled = stale;
        $("roiRetry").hidden = busy || stale || !!image;
        $("roiCoords").textContent = box
            ? "BOX " + box.join(" ") + (disk ? " · FG " + disk.join(" ") : "")
            : "";
        $("roiGuide").textContent =
            box && !anchor
                ? "사각형 안에서 물체의 중심을 누르면 주황색 원을 전경으로 고정합니다."
                : "물체와 주변 배경을 함께 포함하도록 사각형을 그리세요.";
    }
    function draw() {
        update();
        if (!image)
            return;
        ctx.drawImage(image, 0, 0);
        if (overlay)
            ctx.drawImage(overlay, 0, 0);
        if (!box)
            return;
        const [x, y, w, h] = box;
        ctx.lineWidth = Math.max(0.6, canvas.width / 380);
        ctx.strokeStyle = "#6bffe2";
        ctx.strokeRect(x, y, w, h);
        if (disk) {
            ctx.strokeStyle = "#ff992f";
            ctx.beginPath();
            ctx.arc(...disk, 0, Math.PI * 2);
            ctx.stroke();
        }
    }
    function reset() {
        anchor = disk = box = overlay = null;
        message("");
        draw();
    }
    function discard() {
        ++version;
        active?.abort();
        active = null;
        busy = false;
        image?.close();
        image = overlay = box = disk = anchor = null;
        canvas.width = canvas.height = 1;
    }
    async function load(region) {
        if (stale || !modal.open || (region && (!box || busy || !image)))
            return;
        if (!region) {
            discard();
            step.camera = $("roiCamera").value;
        }
        const ticket = ++version, controller = new AbortController();
        active = controller;
        busy = true;
        overlay = null;
        draw();
        message(region ? "GrabCut 계산 중…" : "원본 불러오는 중…");
        const params = new URLSearchParams({
            id: step.id,
            cam: step.camera,
            i: String(step.frames[0]),
            rev: revision,
        });
        if (region) {
            params.set("box", box.join(","));
            if (disk)
                params.set("disk", disk.join(","));
        }
        const timeout = setTimeout(() => controller.abort(), 30000);
        let bitmap;
        try {
            const r = await fetch("region?" + params, {
                headers: { "X-RobotOps-Preview": "1" },
                signal: controller.signal,
            });
            if (!r.ok) {
                const reason = await r.json();
                if (ticket !== version)
                    return;
                stale = reason.stale === true;
                throw Error(reason.error || "원본을 읽지 못했습니다.");
            }
            bitmap = await createImageBitmap(await r.blob());
            if (ticket !== version || !modal.open)
                return;
            const { width, height } = bitmap;
            if (region) {
                if (!image || width !== image.width || height !== image.height) {
                    stale = true;
                    throw Error("원본 크기가 바뀌었습니다. 새로고침 후 다시 확인하세요.");
                }
                const mask = document.createElement("canvas");
                mask.width = width;
                mask.height = height;
                const c = mask.getContext("2d");
                c.drawImage(bitmap, 0, 0);
                const rgba = c.getImageData(0, 0, width, height), data = rgba.data;
                for (let k = 0; k < data.length; k += 4) {
                    data[k + 3] = data[k] ? 145 : 0;
                    data[k] = 35;
                    data[k + 1] = 255;
                    data[k + 2] = 170;
                }
                c.putImageData(rgba, 0, 0);
                overlay = mask;
                const count = Number(r.headers.get("X-RobotOps-Pixels"));
                message(count
                    ? "민트색 마스크 · " +
                        count.toLocaleString("ko-KR") +
                        " px · 화면의 " +
                        ((100 * count) / (width * height)).toFixed(2) +
                        "%"
                    : "빈 마스크입니다. 사각형 안에서 물체를 눌러 전경점을 지정하세요.", !!count);
            }
            else {
                image = bitmap;
                bitmap = null;
                canvas.width = width;
                canvas.height = height;
                canvas.style.width = "min(100%, " + (48 * width) / height + "dvh)";
                canvas.style.height = "auto";
                message("원본 " + width + " × " + height + " px");
            }
        }
        catch (error) {
            if (ticket !== version)
                return;
            const detail = controller.signal.aborted
                ? "응답 시간이 초과됐습니다."
                : error instanceof TypeError
                    ? "연결을 확인하고 다시 시도하세요."
                    : error instanceof Error
                        ? error.message
                        : String(error);
            message((region ? "마스크 확인 실패 · " : "원본 읽기 실패 · ") + detail);
        }
        finally {
            clearTimeout(timeout);
            bitmap?.close();
            if (ticket === version) {
                active = null;
                busy = false;
                draw();
            }
        }
    }
    function position(event) {
        const rect = canvas.getBoundingClientRect();
        const px = (v, n) => Math.max(0, Math.min(n - 1, Math.floor(v * n)));
        return [
            px((event.clientX - rect.left) / rect.width, canvas.width),
            px((event.clientY - rect.top) / rect.height, canvas.height),
        ];
    }
    function dragBox(event) {
        if (!anchor)
            return;
        const [x, y] = position(event), [a, b] = anchor;
        box = [
            Math.min(a, x),
            Math.min(b, y),
            Math.abs(x - a) + 1,
            Math.abs(y - b) + 1,
        ];
        draw();
    }
    canvas.onpointerdown = (event) => {
        if (!image || busy || stale || !event.isPrimary || event.button !== 0)
            return;
        const [x, y] = position(event);
        if (box && !anchor) {
            const [a, b, w, h] = box;
            const radius = Math.min(Math.max(1, Math.round(Math.min(w, h) * 0.08)), x - a, y - b, a + w - x - 1, b + h - y - 1);
            if (radius < 1) {
                message("사각형 테두리보다 안쪽을 눌러 주세요.");
                return;
            }
            disk = [x, y, radius];
            overlay = null;
            message("전경점을 바꿨습니다. 마스크를 다시 확인하세요.");
            draw();
        }
        else {
            anchor = [x, y];
            canvas.setPointerCapture(event.pointerId);
            message("");
            dragBox(event);
        }
    };
    canvas.onpointermove = (event) => {
        if (anchor && event.isPrimary)
            dragBox(event);
    };
    canvas.onpointerup = (event) => {
        if (!anchor || !event.isPrimary)
            return;
        dragBox(event);
        anchor = null;
        if (!box)
            return;
        const area = box[2] * box[3];
        if (Math.min(box[2], box[3]) < 3 ||
            canvas.width * canvas.height - area < 5) {
            reset();
            message("너비와 높이를 3픽셀 이상으로 잡고 바깥 배경을 남겨 주세요.");
        }
        else
            draw();
    };
    canvas.onlostpointercapture = () => {
        if (anchor)
            reset();
    };
    $("region").onclick = () => {
        if (!e || e.demo || !e.cameras.length)
            return;
        stop();
        stale = false;
        revision = e.revision;
        step = {
            task: "infer",
            id: e.id,
            camera: e.cameras[0],
            models: ["segment"],
            frames: [i],
            device: "cpu",
        };
        opts("roiCamera", e.cameras.map((name) => [name, name]));
        if ($("camera").value !== "*")
            $("roiCamera").value = $("camera").value;
        $("roiFrame").textContent = e.id + "  /  #" + i;
        modal.showModal();
        load(false);
    };
    $("roiClose").onclick = () => modal.close();
    modal.onclose = () => {
        if (!modal.open)
            discard();
    };
    $("roiRetry").onclick = () => load(false);
    $("roiCamera").onchange = () => load(false);
    $("roiReset").onclick = reset;
    $("roiClear").onclick = () => {
        disk = overlay = null;
        message("");
        draw();
    };
    $("roiRun").onclick = () => load(true);
    $("roiSave").onclick = () => {
        if (!box || busy || stale || anchor)
            return;
        const spec = {
            title: step.id + " · GrabCut #" + step.frames[0],
            steps: [{ ...step, box, ...(disk ? { foreground_disks: [disk] } : {}) }],
        };
        const link = el("a");
        link.href = URL.createObjectURL(new Blob([JSON.stringify(spec, null, 2)], { type: "application/json" }));
        link.download = "segment-" + step.id + "-" + step.frames[0] + ".json";
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    };
})();
