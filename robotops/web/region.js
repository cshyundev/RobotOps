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
                ? ui("Click inside the box to mark the object as foreground with an orange circle.")
                : ui("Draw a box that includes the object and some background.");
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
        message(region ? ui("Running GrabCut…") : ui("Loading original…"));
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
                throw Error(diagnostic(reason.error) || ui("Could not read the original."));
            }
            bitmap = await createImageBitmap(await r.blob());
            if (ticket !== version || !modal.open)
                return;
            const { width, height } = bitmap;
            if (region) {
                if (!image || width !== image.width || height !== image.height) {
                    stale = true;
                    throw Error(ui("The original size changed. Refresh to check again."));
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
                    ? ui("Mint mask · ") +
                        count.toLocaleString("ko-KR") +
                        ui(" px · share of image ") +
                        ((100 * count) / (width * height)).toFixed(2) +
                        "%"
                    : ui("Empty mask. Click inside the object to mark foreground."), !!count);
            }
            else {
                image = bitmap;
                bitmap = null;
                canvas.width = width;
                canvas.height = height;
                canvas.style.width = "min(100%, " + (48 * width) / height + "dvh)";
                canvas.style.height = "auto";
                message(ui("Original ") + width + " × " + height + " px");
            }
        }
        catch (error) {
            if (ticket !== version)
                return;
            const detail = controller.signal.aborted
                ? ui("Request timed out.")
                : error instanceof TypeError
                    ? ui("Check the connection and try again.")
                    : error instanceof Error
                        ? error.message
                        : String(error);
            message((region
                ? ui("Mask preview failed · ")
                : ui("Original image failed · ")) + detail);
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
                message(ui("Click inside the rectangle."));
                return;
            }
            disk = [x, y, radius];
            overlay = null;
            message(ui("Foreground updated. Preview the mask again."));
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
            message(ui("Use at least 3 pixels per side and leave some background outside."));
        }
        else
            draw();
    };
    canvas.onlostpointercapture = () => {
        if (anchor)
            reset();
    };
    $("region").onclick = () => {
        if (!e || !e.cameras.length)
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
