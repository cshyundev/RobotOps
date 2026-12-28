// Generated from frontend/src/frustum.ts. Run npm run build in frontend.
"use strict";
// Optical coordinates are +X right, +Y down, +Z forward. UVs refer to the
// full uncropped image (the viewer JPEG can be smaller than the calibration).
const Frustum = (() => {
    const pi = Math.PI, origin = [0, 0, 0];
    const at = (series, i) => series?.[series.length === 1 ? 0 : i];
    const radial = (t, [a, b, c, d]) => {
        const s = t * t;
        return t * (1 + s * (a + s * (b + s * (c + s * d))));
    };
    function invert(r, max, D) {
        if (r >= radial(max, D))
            return max;
        let lo = 0, hi = max;
        for (let j = 0; j < 26; j++) {
            const mid = (lo + hi) / 2;
            if (radial(mid, D) < r)
                lo = mid;
            else
                hi = mid;
        }
        return (lo + hi) / 2;
    }
    // At scale 1 the pinhole image plane is at z=1. Other models use
    // unit range so that rays at and behind the horizon remain finite.
    function surface(lens, K) {
        const vertices = [], uv = [], faces = [], edges = [], grid = [];
        const add = (p, u, v) => {
            vertices.push(...p);
            uv.push(u, 1 - v);
        };
        const line = (a, b, to = edges) => to.push(...a, ...b);
        function patch(nx, ny, sample, lines) {
            for (let j = 0; j <= ny; j++) {
                for (let i = 0; i <= nx; i++) {
                    const p = sample(i / nx, j / ny, i);
                    const k = vertices.length / 3 - 1;
                    if (i && j)
                        faces.push(k - nx - 2, k - nx - 1, k, k - nx - 2, k, k - 1);
                    const before = (id) => vertices.slice(id * 3, id * 3 + 3);
                    if (i)
                        lines(p, before(k - 1), true, i, j);
                    if (j)
                        lines(p, before(k - nx - 1), false, i, j);
                }
            }
        }
        if (lens.model === "equirectangular") {
            patch(96, 48, (u, v) => {
                const yaw = (u - 0.5) * 2 * pi, lat = (v - 0.5) * pi;
                const p = [
                    Math.sin(yaw) * Math.cos(lat),
                    Math.sin(lat),
                    Math.cos(yaw) * Math.cos(lat),
                ];
                add(p, u, v);
                return p;
            }, (p, q, h, i, j) => {
                if (h ? j === 24 : i === 48)
                    line(p, q);
                else if (h ? j % 8 === 0 : i > 0 && i % 8 === 0)
                    line(p, q, grid);
            });
        }
        else {
            if (!K)
                throw Error("Missing intrinsics");
            const [w, h] = lens.size, [fx, skew, cx, , fy, cy] = K;
            if (lens.model === "pinhole") {
                patch(1, 1, (u, v) => {
                    const y = (v * h - cy) / fy, x = (u * w - cx - skew * y) / fx, p = [x, y, 1];
                    add(p, u, v);
                    line(origin, p);
                    return p;
                }, (p, q) => line(p, q));
            }
            else {
                // Sweep azimuth in the normalised lens plane. Each spoke stops at
                // either the calibrated angular limit or the first image edge.
                const extent = (center, span, step) => step > 0
                    ? (span - center) / step
                    : step < 0
                        ? -center / step
                        : Infinity;
                const max = (lens.fov_deg * pi) / 360;
                const spokes = Array.from({ length: 129 }, (_, i) => {
                    const a = (2 * pi * i) / 128, x = Math.cos(a), y = Math.sin(a), du = fx * x + skew * y, dv = fy * y;
                    const r = Math.min(extent(cx, w, du), extent(cy, h, dv));
                    return { x, y, du, dv, theta: invert(r, max, lens.D) };
                });
                patch(128, 32, (u, v, i) => {
                    const { x, y, du, dv, theta } = spokes[i], t = v * theta, s = Math.sin(t);
                    const p = [x * s, y * s, Math.cos(t)], r = radial(t, lens.D);
                    add(p, (cx + du * r) / w, (cy + dv * r) / h);
                    if (v === 1 && i % 16 === 0 && i)
                        line(origin, p);
                    return p;
                }, (p, q, h, i, j) => {
                    if (h && j === 32)
                        line(p, q);
                    else if (h ? j % 8 === 0 : i > 0 && i % 16 === 0)
                        line(p, q, grid);
                });
            }
        }
        // Optical axis, arrowhead, and tick pointing to the top of the image.
        line(origin, [0, 0, 1]);
        line([-0.045, 0, 0.89], [0, 0, 1]);
        line([0.045, 0, 0.89], [0, 0, 1]);
        line([0, 0, 0], [0, -0.17, 0]);
        return { vertices, uv, faces, edges, grid };
    }
    const attr = (data, n) => new THREE.Float32BufferAttribute(data, n);
    function build(lens, K, color) {
        const { vertices, uv, faces, edges, grid } = surface(lens, K);
        const group = new THREE.Group();
        group.name = lens.name ?? "";
        group.matrixAutoUpdate = false;
        for (const [v, opacity] of [
            [edges, 0.96],
            [grid, 0.38],
        ]) {
            if (!v.length)
                continue;
            const g = new THREE.BufferGeometry().setAttribute("position", attr(v, 3));
            const m = new THREE.LineBasicMaterial({
                color,
                transparent: true,
                opacity,
                depthWrite: false,
            });
            const line = new THREE.LineSegments(g, m);
            line.renderOrder = 3;
            group.add(line);
        }
        const texture = new THREE.Texture();
        texture.colorSpace = THREE.SRGBColorSpace;
        texture.generateMipmaps = false;
        texture.minFilter = THREE.LinearFilter;
        const plane = new THREE.BufferGeometry();
        plane.setAttribute("position", attr(vertices, 3));
        plane.setAttribute("uv", attr(uv, 2));
        plane.setIndex(faces);
        const material = new THREE.MeshBasicMaterial({
            map: texture,
            transparent: true,
            opacity: 0.68,
            depthWrite: false,
            side: THREE.DoubleSide,
        });
        const image = new THREE.Mesh(plane, material);
        image.visible = false;
        image.renderOrder = 2;
        group.add(image);
        return { group, image, texture };
    }
    function dispose(group) {
        group.traverse((x) => {
            if (x instanceof THREE.Mesh ||
                x instanceof THREE.Line ||
                x instanceof THREE.Points) {
                x.geometry.dispose();
                const materials = Array.isArray(x.material)
                    ? x.material
                    : [x.material];
                for (const m of materials) {
                    if (m instanceof THREE.MeshBasicMaterial)
                        m.map?.dispose();
                    m.dispose();
                }
            }
        });
    }
    const label = (l) => l.model === "pinhole"
        ? "Pinhole"
        : l.model === "fisheye"
            ? l.D.some((k) => k !== 0)
                ? ui("Fisheye KB4")
                : ui("Fisheye ") + l.fov_deg + "°"
            : ui("360° equirectangular");
    const localMatrix = [1, 0, 0, 0, 0, 0, 1, 0, 0, -1, 0, 0, 0, 0, 0, 1];
    return { surface, at, radial, build, dispose, label, localMatrix };
})();
