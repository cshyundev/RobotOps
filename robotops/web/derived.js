// Generated from frontend/src/derived.ts. Run npm run build in frontend.
"use strict";
// Results live on the data owner. Render only the row committed by the RGB player.
var Derived;
(function (Derived) {
    let active, image, caption;
    function source() {
        if (!e?.id.startsWith("ws:"))
            return;
        const [, release, episode] = e.id.split(":");
        return { release, episode };
    }
    Derived.source = source;
    function layer() {
        return active;
    }
    Derived.layer = layer;
    function side() {
        return active?.display === "side";
    }
    Derived.side = side;
    function set(value) {
        image = undefined;
        caption = undefined;
        active = value;
    }
    Derived.set = set;
    async function resolve(q) {
        const info = await Proposal.post("derived-info", { id: q.result });
        if (e?.id !== "ws:" + info.release + ":" + info.episode ||
            info.digest !== e.revision ||
            !e.cameras.includes(info.camera))
            throw Error("Open the matching recording and revision first.");
        if (q.display === "overlay" && info.operator.output === "embedding")
            throw Error("Feature vectors need side by side display.");
        return { ...q, info };
    }
    Derived.resolve = resolve;
    function mount() {
        image = undefined;
        caption = undefined;
        if (!active)
            return;
        const owner = photos.find((p) => p.name === active?.info.camera)?.im
            .parentElement;
        if (!owner)
            return;
        const box = side() ? el("div") : owner;
        image = el("img");
        image.id = "derivedImage";
        image.alt = active.info.operator.title;
        caption = el("span", active.info.operator.title);
        caption.className = "derived-title";
        if (side()) {
            $("photos").classList.add("multi");
            $("photos").append(box);
        }
        else {
            image.style.opacity = "0.52";
            image.style.pointerEvents = "none";
            caption.style.top = "32px";
        }
        box.append(image, caption);
    }
    Derived.mount = mount;
    // Decode off screen alongside RGB. The group commit decides whether this
    // sample is still current, including during scrub, camera changes and undo.
    async function prepare(job) {
        const frame = job.index, current = active;
        if (!current || !image || !current.info.available.includes(frame))
            return;
        const request = new AbortController();
        job.cancel.push(() => request.abort());
        try {
            const data = await Proposal.post("derived-frame", { result: current.result, frame }, request.signal);
            const decoded = new Image();
            decoded.src = "data:image/png;base64," + data.image;
            await decoded.decode();
            return decoded;
        }
        catch (err) {
            return String(err);
        }
    }
    Derived.prepare = prepare;
    function paint(frame, sample, missing) {
        if (!image || !caption || !active)
            return;
        const text = active.info.operator.title + " · " + frame;
        if (missing || !sample || typeof sample === "string") {
            image.removeAttribute("src");
            delete image.dataset.frame;
            caption.textContent = missing
                ? "RGB unavailable"
                : typeof sample === "string"
                    ? sample
                    : text + (isKorean ? " · 미계산" : " · Not sampled");
            return;
        }
        sample.style.cssText = image.style.cssText;
        sample.alt = image.alt;
        sample.id = image.id;
        sample.dataset.frame = String(frame);
        image.replaceWith(sample);
        image = sample;
        caption.textContent = text;
    }
    Derived.paint = paint;
})(Derived || (Derived = {}));
