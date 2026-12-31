// Generated from frontend/src/streams.ts. Run npm run build in frontend.
"use strict";
var Streams;
(function (Streams) {
    Streams.isLayer = (s) => ["gaussians", "mesh", "pose", "bbox3d"].includes(s.type);
    Streams.spatial = (s) => ["skeleton", "pose", "bbox3d", "point_cloud", "mesh", "gaussians"].includes(s.type);
    Streams.projectable = (s) => s.type === "skeleton" || s.type === "bbox3d";
    function selected(s, row) {
        return s.rows?.[s.lookup?.[row] ?? 0];
    }
    Streams.selected = selected;
    function points(s, row) {
        return selected(s, row) ?? [];
    }
    function boxes(streams, camera, row, ctx, scale) {
        let count = 0;
        for (const s of streams) {
            if (s.type !== "bbox2d" || s.camera !== camera)
                continue;
            ctx.save();
            ctx.lineWidth = 2 * scale;
            ctx.strokeStyle = ctx.fillStyle = "#52ffc1";
            ctx.font = `bold ${14 * scale}px system-ui`;
            const shape = streams.find((v) => v.name === camera)?.shape;
            const sx = shape ? ctx.canvas.width / shape[1] : 1, sy = shape ? ctx.canvas.height / shape[0] : 1;
            points(s, row).forEach(([x, y, r, b], index) => {
                x *= sx;
                r *= sx;
                y *= sy;
                b *= sy;
                ctx.strokeRect(x, y, r - x, b - y);
                const label = s.labels?.[index];
                if (label)
                    ctx.fillText(label, x + 3, Math.max(15 * scale, y - 4));
                count++;
            });
            ctx.restore();
        }
        return count;
    }
    Streams.boxes = boxes;
    const V = THREE.Vector3;
    function corners(b) {
        const q = new THREE.Quaternion().fromArray(b, 6);
        return Array.from({ length: 8 }, (_, j) => new V((j & 1 ? 0.5 : -0.5) * b[3], (j & 2 ? 0.5 : -0.5) * b[4], (j & 4 ? 0.5 : -0.5) * b[5])
            .applyQuaternion(q)
            .add(new V().fromArray(b))
            .toArray());
    }
    function segments(s, row) {
        const r = points(s, row);
        if (!r.length)
            return [];
        if (s.type === "skeleton")
            return s.edges.map(([a, b]) => [r[a], r[b]]);
        const out = [];
        for (const b of r) {
            const pts = corners(b);
            for (let j = 0; j < 8; j++)
                for (const mask of [1, 2, 4])
                    if (!(j & mask))
                        out.push([pts[j], pts[j | mask]]);
        }
        return out;
    }
    Streams.segments = segments;
    function attach(streams, root, bounds) {
        const updates = [];
        const extend = (v) => bounds.expandByPoint(new V().fromArray(v));
        for (const s of streams.filter(Streams.spatial)) {
            const r = points(s, 0);
            const tag = el("span", "● " + s.name);
            $("legend").append(tag);
            let parent = root;
            if (Streams.isLayer(s)) {
                const name = "stream:" + s.name;
                parent = new THREE.Group();
                root.add(parent);
                Components.selectable(tag, { panel: "scene", kind: "layer", name });
                styleScene.push((panel) => {
                    parent.visible =
                        Components.get(panel, "layer", name).visible !== false;
                });
            }
            if (s.type === "pose") {
                const axes = new THREE.AxesHelper(1);
                parent.add(axes);
                updates.push((row) => {
                    const p = selected(s, row);
                    axes.visible = !!p;
                    if (p) {
                        axes.position.fromArray(p);
                        axes.quaternion.fromArray(p, 3);
                        axes.scale.setScalar(worldRadius * 0.2);
                    }
                });
                continue;
            }
            if (Streams.projectable(s)) {
                const skeleton = s.type === "skeleton", size = skeleton ? s.edges.length : 12 * s.shape[0];
                for (const row of s.rows)
                    for (const item of row) {
                        if (skeleton)
                            extend(item);
                        else
                            corners(item).forEach(extend);
                    }
                const pos = new THREE.BufferAttribute(new Float32Array(6 * size), 3);
                const geo = new THREE.BufferGeometry().setAttribute("position", pos);
                const lines = new THREE.LineSegments(geo, new THREE.LineBasicMaterial());
                lines.frustumCulled = false;
                parent.add(lines);
                const joints = new THREE.Points(new THREE.BufferGeometry().setAttribute("position", new THREE.Float32BufferAttribute(new Float32Array(3 * s.shape[0]), 3)), new THREE.PointsMaterial({ sizeAttenuation: false }));
                joints.frustumCulled = false;
                if (skeleton)
                    parent.add(joints);
                if (skeleton)
                    Components.selectable(tag, {
                        panel: "scene",
                        kind: "skeleton",
                        name: s.name,
                    });
                if (skeleton)
                    lines.userData.component = { kind: "skeleton", name: s.name };
                let hasData = false;
                styleScene.push((panel) => {
                    const style = skeleton
                        ? Components.get(panel, "skeleton", s.name)
                        : undefined;
                    lines.material.color.set(Components.color(style?.color, Components.color(appearance.line, skeleton ? "#63ecca" : "#ffbb61")));
                    if (panel === "scene")
                        tag.style.color = "#" + lines.material.color.getHexString();
                    joints.material.color.set(Components.color(style?.point, Components.color(appearance.point, "#ffcb76")));
                    joints.material.size = style?.size ?? (6 * appearance.markers) / 100;
                    lines.userData.visible = style?.visible !== false;
                    lines.visible = joints.visible = hasData && lines.userData.visible;
                });
                let last = -1;
                updates.push((row) => {
                    if (row === last)
                        return;
                    last = row;
                    const pairs = segments(s, row);
                    hasData = !!pairs.length;
                    lines.visible = joints.visible =
                        hasData && lines.userData.visible !== false;
                    if (!pairs.length)
                        return;
                    geo.setDrawRange(0, pairs.length * 2);
                    pos.set(pairs.flat(2));
                    pos.needsUpdate = true;
                    if (skeleton) {
                        points(s, row).forEach(([x, y, z], idx) => joints.geometry.attributes.position.setXYZ(idx, x, y, z));
                        joints.geometry.attributes.position.needsUpdate = true;
                    }
                });
                continue;
            }
            r.forEach(extend);
            tag.textContent +=
                " " + r.length.toLocaleString() + " / " + s.shape[0].toLocaleString();
            if (s.type === "gaussians") {
                const update = Gaussian.create(r, parent);
                updates.push((_, camera, renderer) => {
                    if (parent.visible)
                        update(camera, renderer);
                });
                continue;
            }
            const geo = new THREE.BufferGeometry().setFromPoints(r.map((v) => new V().fromArray(v)));
            if (s.type === "mesh") {
                geo.setIndex(s.faces.flat());
                geo.computeVertexNormals();
                parent.add(new THREE.Mesh(geo, new THREE.MeshStandardMaterial({
                    color: 0xa8c7dd,
                    side: THREE.DoubleSide,
                })));
            }
            else {
                const rgb = r[0].length === 6;
                if (rgb)
                    geo.setAttribute("color", new THREE.Float32BufferAttribute(r.flatMap((v) => new THREE.Color(v[3] / 255, v[4] / 255, v[5] / 255)
                        .convertSRGBToLinear()
                        .toArray()), 3));
                addCloud(parent, geo, Components.cloudStream(s), tag);
            }
        }
        return (row, camera, renderer) => updates.forEach((f) => f(row, camera, renderer));
    }
    Streams.attach = attach;
})(Streams || (Streams = {}));
(function (Streams) {
    function inspector(panel, streams, count, request) {
        panel.replaceChildren();
        if (!streams.length) {
            panel.append(el("div", ui("No typed streams")));
            return undefined;
        }
        const picker = el("select"), meta = el("div", undefined, "streamMeta"), ref = el("input"), label = el("label", ui("Reference row") + " "), body = el("div"), bar = el("div", undefined, "ws-tools");
        picker.setAttribute("aria-label", ui("Streams"));
        streams.forEach((s, k) => picker.add(new Option(s.name + " · " + s.type, String(k))));
        picker.value = String(Math.max(0, streams.findIndex((s) => ["matrix", "embedding"].includes(s.type))));
        ref.type = "number";
        ref.min = "0";
        ref.max = String(count - 1);
        ref.value = "0";
        label.append(ref);
        bar.append(picker, label);
        panel.append(bar, meta, body);
        let active = 0, generation = 0, rendered = "";
        const update = (row) => {
            active = row;
            const s = streams[+picker.value];
            // A decoded camera frame can arrive after a user has requested a raw
            // slice. Only a new selection should invalidate an in-flight request.
            const key = [picker.value, row, ref.value].join("/");
            if (key === rendered)
                return;
            rendered = key;
            const token = ++generation;
            label.hidden = s.type !== "embedding";
            const reference = label.hidden
                ? undefined
                : Math.max(0, Math.min(count - 1, Math.trunc(ref.valueAsNumber || 0)));
            meta.textContent = [
                s.dtype,
                s.shape.join(" × "),
                s.sync,
                s.unit,
                s.range?.join(" … "),
                s.missing ? s.missing + " gaps" : "",
                s.labels?.join(", "),
            ]
                .filter(Boolean)
                .join("   ·   ");
            body.replaceChildren();
            function display(values, total, cosine) {
                if (token !== generation)
                    return;
                body.replaceChildren();
                if (!values) {
                    body.append(el("div", ui("No sample")));
                    return;
                }
                if (cosine !== undefined)
                    body.append(el("strong", "cos θ   " + (cosine?.toFixed(6) ?? "—")));
                if (s.type === "text") {
                    body.append(el("p", String(values[0])));
                    return;
                }
                const numbers = values.map(Number);
                if (s.type === "embedding" || s.type === "matrix") {
                    const width = Math.min(numbers.length, s.type === "embedding"
                        ? Math.ceil(Math.sqrt(numbers.length))
                        : s.shape[1]);
                    const heat = el("canvas"), c = heat.getContext("2d");
                    heat.width = width;
                    heat.height = Math.ceil(numbers.length / width);
                    let low = Infinity, high = -Infinity;
                    for (const v of numbers) {
                        low = Math.min(low, v);
                        high = Math.max(high, v);
                    }
                    numbers.forEach((v, k) => {
                        const u = (v - low) / (high - low || 1);
                        c.fillStyle = `hsl(${218 - 65 * u} 72% ${18 + 51 * u}%)`;
                        c.fillRect(k % width, Math.floor(k / width), 1, 1);
                    });
                    heat.onmousemove = (ev) => {
                        const x = Math.floor((ev.offsetX / heat.clientWidth) * width), y = Math.floor((ev.offsetY / heat.clientHeight) * heat.height);
                        const index = y * width + x;
                        heat.title =
                            index >= numbers.length
                                ? ""
                                : (s.type === "matrix" ? `[${y}, ${x}]` : `[${index}]`) +
                                    "  " +
                                    numbers[index];
                    };
                    body.append(heat, el("small", low.toPrecision(5) + "  →  " + high.toPrecision(5)));
                }
                const step = Math.min(16, s.shape.at(-1) || 1);
                const lines = [];
                for (let j = 0; j < Math.min(values.length, 256); j += step)
                    lines.push(numbers
                        .slice(j, j + step)
                        .map((v) => Number(v.toPrecision(6)))
                        .join("   "));
                if (total > 256)
                    lines.push("… " + total.toLocaleString());
                body.append(el("pre", lines.join("\n")));
            }
            if (!s.rows || ["gaussians", "mesh", "point_cloud"].includes(s.type)) {
                if (s.extent) {
                    const count = Streams.selected(s, 0).length;
                    const summary = el("div", undefined, "geoStats");
                    const line = (name, value) => {
                        const div = el("div");
                        div.append(el("small", name), el("b", value));
                        summary.append(div);
                    };
                    line(ui("Displayed"), count.toLocaleString() + " / " + s.shape[0].toLocaleString());
                    if (s.triangles)
                        line(ui("Triangles"), s.faces.length.toLocaleString() +
                            " / " +
                            s.triangles.toLocaleString());
                    s.extent.forEach(([min, max], k) => line("XYZ"[k], min.toPrecision(5) + "  …  " + max.toPrecision(5)));
                    body.append(summary);
                    if (s.type === "gaussians")
                        body.append(el("small", "3DGS · XYZ / σ XYZ / XYZW / RGBA · DC"));
                }
                const button = el("button", ui("Load values"));
                button.onclick = () => {
                    button.disabled = true;
                    request(s, row, reference)
                        .then((v) => display(v.values, v.total, v.cosine))
                        .catch((error) => {
                        if (token === generation)
                            body.textContent = String(error);
                    });
                };
                body.append(button);
                return;
            }
            const sample = Streams.selected(s, row);
            if (sample === undefined) {
                display(null, 0);
                return;
            }
            const values = [sample].flat(2);
            let cosine;
            if (reference !== undefined) {
                const v = Streams.selected(s, reference);
                cosine = null;
                if (v) {
                    let x = 0, y = 0, xy = 0;
                    v.forEach((a, k) => {
                        const b = Number(values[k]);
                        x += a * a;
                        y += b * b;
                        xy += a * b;
                    });
                    if (x && y)
                        cosine = xy / Math.sqrt(x * y);
                }
            }
            display(values, values.length, cosine);
        };
        const initial = picker.value;
        const settings = () => ({
            stream: streams[+picker.value].name,
            reference: Math.max(0, Math.min(count - 1, Math.trunc(ref.valueAsNumber || 0))),
        });
        picker.onchange = ref.onchange = () => {
            ref.value = String(settings().reference);
            update(active);
            panel.dispatchEvent(new Event("stream-settings"));
        };
        return {
            update,
            settings,
            restore(name, reference = 0) {
                const index = streams.findIndex((s) => s.name === name);
                picker.value = index < 0 ? initial : String(index);
                ref.value = String(reference);
                update(active);
            },
        };
    }
    Streams.inspector = inspector;
})(Streams || (Streams = {}));
