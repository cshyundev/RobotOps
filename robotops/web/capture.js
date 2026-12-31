// Generated from frontend/src/capture.ts. Run npm run build in frontend.
"use strict";
// Compose only the player's own pixels. Never copy a document, iframe or desktop.
var Capture;
(function (Capture) {
    async function take(q, check) {
        const board = document.getElementById("board");
        const panes = [...board.querySelectorAll(".ws-pane")].filter((p) => p.clientWidth &&
            p.clientHeight &&
            (q.panel === "board" || p.dataset.panel === q.panel));
        if (!panes.length)
            throw Error("Panel not visible");
        const needsPhotos = panes.some((p) => Dock.isImage(p.dataset.panel) ||
            (Dock.isScene(p.dataset.panel) &&
                lenses.some((l) => lensMode(p.dataset.panel, l.spec.name) ===
                    "image")));
        while (needsPhotos &&
            photos.length &&
            $("photos").dataset.frame !== String(i)) {
            check();
            if (!photos.job)
                throw Error("Camera frame unavailable");
            await new Promise((ok) => setTimeout(ok, 30));
        }
        check();
        if (needsPhotos && photos.some((p) => !p.im.naturalWidth || p.frame !== i))
            throw Error("Missing camera frame");
        Signals.draw(true);
        Images.draw(true);
        render(true);
        const area = (q.panel === "board" ? board : panes[0]).getBoundingClientRect();
        const canvas = el("canvas"), ctx = canvas.getContext("2d");
        const width = q.panel === "board" ? board.scrollWidth : area.width;
        const height = q.panel === "board" ? board.scrollHeight : area.height;
        const scale = Math.min(q.width / width, 1600 / height, 2);
        canvas.width = Math.round(width * scale);
        canvas.height = Math.round(height * scale);
        ctx.fillStyle = "#101418";
        ctx.fillRect(0, 0, canvas.width, canvas.height);
        ctx.scale(scale, scale);
        ctx.translate(-area.x + (q.panel === "board" ? board.scrollLeft : 0), -area.y + (q.panel === "board" ? board.scrollTop : 0));
        const included = [], omitted = [];
        function draw(node, contain = false) {
            const box = node.getBoundingClientRect();
            if (!box.width || !box.height)
                return false;
            const w = node instanceof HTMLImageElement ? node.naturalWidth : node.width;
            const h = node instanceof HTMLImageElement ? node.naturalHeight : node.height;
            if (!w || !h)
                return false;
            const fit = Math.min(box.width / w, box.height / h);
            const width = contain ? w * fit : box.width, height = contain ? h * fit : box.height;
            ctx.drawImage(node, box.x + (box.width - width) / 2, box.y + (box.height - height) / 2, width, height);
            return true;
        }
        for (const pane of panes) {
            const key = pane.dataset.panel, box = pane.getBoundingClientRect();
            ctx.save();
            ctx.beginPath();
            ctx.rect(box.x, box.y, box.width, box.height);
            ctx.clip();
            ctx.fillStyle = "#182127";
            ctx.fillRect(box.x, box.y, box.width, box.height);
            let drawn = false, label = key;
            if (key === "image") {
                for (const photo of photos.filter((p) => Images.primary(p.name))) {
                    drawn = draw(photo.im, true) || drawn;
                    if (!photo.canvas.hidden)
                        draw(photo.canvas, true);
                }
                label = photos
                    .filter((p) => Images.primary(p.name))
                    .map((p) => p.name)
                    .join(" · ");
                const layer = Derived.layer();
                const prediction = pane.querySelector("#derivedImage");
                if (layer && prediction?.dataset.frame === String(i)) {
                    ctx.save();
                    ctx.globalAlpha =
                        layer.display === "overlay" ? Number(prediction.style.opacity) : 1;
                    if (draw(prediction, true))
                        label += " · " + layer.info.operator.title;
                    ctx.restore();
                }
            }
            else if (Dock.isImage(key)) {
                drawn = draw(pane.querySelector(".camera-pixels"), true);
                const overlay = pane.querySelector(".reproject");
                if (!overlay.hidden)
                    draw(overlay, true);
                label = Images.settings()[key] ?? key;
            }
            else if (Dock.isScene(key) && scene) {
                drawn = draw(pane.querySelector("canvas"));
                label =
                    "3D · " +
                        Object.keys(current().paths)
                            .filter((name) => (key !== "scene" || Live.visible(name)) &&
                            Components.get(key, "path", name).visible !== false)
                            .join(" · ");
            }
            else if (key.startsWith("signal")) {
                drawn = draw(pane.querySelector("canvas.plot"));
                label =
                    Signals.settings()[key]?.series.filter((s) => !s.hidden)
                        .map((s) => s.signal + " [" + s.axis + "]")
                        .join(" · ") || key;
            }
            (drawn ? included : omitted).push(key);
            ctx.fillStyle = "#d9e6ef";
            ctx.font = "13px monospace";
            ctx.fillText((drawn ? label : key + " · omitted") + "    #" + i, box.x + 12, box.y + 22, box.width - 24);
            if (drawn && key.startsWith("signal")) {
                let x = box.x + 12, y = box.y + 45;
                for (const badge of pane.querySelectorAll('.trace-legend:not([hidden]) button[aria-pressed="true"]')) {
                    const text = badge.innerText.replace(/\s+/g, " ");
                    const w = ctx.measureText(text).width + 18;
                    if (x + w > box.right && x > box.x + 12) {
                        x = box.x + 12;
                        y += 18;
                    }
                    if (y > box.y + 90)
                        break;
                    ctx.fillStyle = badge.style.color;
                    ctx.fillText(text, x, y, box.right - x - 8);
                    x += w;
                }
            }
            ctx.restore();
        }
        if (!included.length)
            throw Error("Capture supports camera, 3D and signal panels");
        const jpeg = canvas.toDataURL("image/jpeg", 0.9).split(",")[1];
        if (!jpeg || jpeg.length > 3800000)
            throw Error("Reduce capture width");
        return {
            jpeg,
            included,
            omitted,
            width: canvas.width,
            height: canvas.height,
        };
    }
    Capture.take = take;
})(Capture || (Capture = {}));
