// Generated from frontend/src/projection.ts. Run npm run build in frontend.
"use strict";
// World points go through the inverse of the very same T_world_camera
// used to draw a frustum. Results are fractions of the source image.
const Projection = (() => {
    const finite = (p) => Array.isArray(p) && p.length === 3 && p.every(Number.isFinite);
    function optical(p, T) {
        if (!finite(p) || !T)
            return null;
        const x = p[0] - T[3], y = p[1] - T[7], z = p[2] - T[11];
        return [
            T[0] * x + T[4] * y + T[8] * z,
            T[1] * x + T[5] * y + T[9] * z,
            T[2] * x + T[6] * y + T[10] * z,
        ];
    }
    function project(p, lens, K) {
        if (!finite(p))
            return null;
        let [x, y, z] = p;
        const r = Math.hypot(x, y);
        if (Math.hypot(r, z) < 1e-7)
            return null;
        if (lens.model === "equirectangular") {
            return [
                0.5 + Math.atan2(x, z) / (2 * Math.PI),
                0.5 + Math.atan2(y, Math.hypot(x, z)) / Math.PI,
            ];
        }
        if (!K)
            return null;
        if (lens.model === "fisheye") {
            const t = Math.atan2(r, z);
            if (t > (lens.fov_deg * Math.PI) / 360 + 1e-10 || (!r && z < 0))
                return null;
            const scale = r ? Frustum.radial(t, lens.D) / r : 1;
            x *= scale;
            y *= scale;
        }
        else {
            if (z <= 1e-7)
                return null;
            x /= z;
            y /= z;
        }
        const uv = [
            (K[0] * x + K[1] * y + K[2]) / lens.size[0],
            (K[4] * y + K[5]) / lens.size[1],
        ];
        return uv.every(Number.isFinite) ? uv : null;
    }
    const inside = (v) => !!v && v[0] >= 0 && v[1] >= 0 && v[0] <= 1 && v[1] <= 1;
    function camera(lens, index) {
        const T = Frustum.at(lens.poses, index), K = Frustum.at(lens.K, index);
        if (!T || (lens.K && !K))
            return null;
        const point = (p) => project(optical(p, T), lens, K);
        function clip([x, y], [u, v], draw) {
            const dx = u - x, dy = v - y;
            let lo = 0, hi = 1;
            for (const [pos, d] of [
                [x, dx],
                [y, dy],
            ]) {
                if (d === 0) {
                    if (pos < 0 || pos > 1)
                        return;
                    continue;
                }
                const a = -pos / d, b = (1 - pos) / d;
                lo = Math.max(lo, Math.min(a, b));
                hi = Math.min(hi, Math.max(a, b));
            }
            if (hi >= lo)
                draw([x + lo * dx, y + lo * dy], [x + hi * dx, y + hi * dy]);
        }
        const wrap = lens.model === "equirectangular";
        function segment(start, end, draw) {
            const a = optical(start, T), b = optical(end, T);
            if (!a || !b)
                return;
            // A ray through the optical centre has no continuous 2D segment.
            const length = Math.hypot(...a) * Math.hypot(...b);
            if (!length ||
                a[0] * b[0] + a[1] * b[1] + a[2] * b[2] <= -length * (1 - 1e-12))
                return;
            const pixel = (p) => project(p, lens, K);
            function part(p, q, u, v, level) {
                if (!u && !v && lens.model === "pinhole")
                    return;
                const m = p.map((x, j) => (x + q[j]) / 2);
                if (Math.hypot(...m) < 1e-7)
                    return;
                const mid = pixel(m);
                if (!u && !v && !mid)
                    return;
                const seam = wrap && u && v && Math.abs(u[0] - v[0]) > 0.5;
                const split = !mid ||
                    !u ||
                    !v ||
                    seam ||
                    (lens.model !== "pinhole" &&
                        Math.hypot(mid[0] - (u[0] + v[0]) / 2, mid[1] - (u[1] + v[1]) / 2) >
                            0.001);
                if (split && level < 9) {
                    part(p, m, u, mid, level + 1);
                    part(m, q, mid, v, level + 1);
                    return;
                }
                if (!u || !v || !mid)
                    return;
                if (seam) {
                    const sign = u[0] < v[0] ? -1 : 1;
                    clip(u, [v[0] + sign, v[1]], draw);
                    clip([u[0] - sign, u[1]], v, draw);
                }
                else
                    clip(u, v, draw);
            }
            part(a, b, pixel(a), pixel(b), 0);
        }
        return { point, segment };
    }
    return { camera, inside, project, optical, finite };
})();
