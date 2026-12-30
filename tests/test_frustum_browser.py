"""Exercise real WebGL geometry and the same async frame path as the viewer."""

import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from robotops.util import write

WEB = Path(__file__).resolve().parents[1] / "robotops/web"


@pytest.fixture(scope="module")
def browser():
    sync = pytest.importorskip("playwright.sync_api")
    with sync.sync_playwright() as p:
        if not Path(p.chromium.executable_path).is_file():
            pytest.skip("no local Chromium")
        b = p.chromium.launch(args=["--enable-unsafe-swiftshader"])
        try:
            yield b
        finally:
            b.close()


def test_rays_and_panorama_seam(browser):
    page = browser.new_page()
    page.add_script_tag(path=WEB / "frustum.js")

    def patch(**spec):
        m = page.evaluate("s=>Frustum.surface(s,s.K)", spec)
        xyz = np.array(m["vertices"]).reshape(-1, 3)
        uv = np.array(m["uv"]).reshape(-1, 2)
        assert np.isfinite(xyz).all() and uv.min() >= -1e-7 and uv.max() <= 1 + 1e-7
        return xyz, uv

    k = np.array([[80, 4, 81], [0, 95, 41], [0, 0, 1]])
    xyz, uv = patch(model="pinhole", K=k.ravel().tolist(), size=[200, 100])
    np.testing.assert_allclose(
        (xyz @ k.T)[:, :2], [[0, 0], [200, 0], [0, 100], [200, 100]], atol=1e-8
    )
    assert uv.tolist() == [[0, 1], [1, 1], [0, 0], [1, 0]]
    for fov, fx, d in [(220, 20, [0] * 4), (180, 57, [0.04, -0.012, 0.001, 0.0001])]:
        xyz, uv = patch(
            model="fisheye",
            size=[128, 96],
            K=[fx, 0, 64, 0, fx, 48, 0, 0, 1],
            D=d,
            fov_deg=fov,
        )
        np.testing.assert_allclose(np.linalg.norm(xyz, axis=1), 1)
        theta = np.arccos(xyz[:, 2])
        if fov > 180:
            assert xyz[:, 2].min() < 0 and np.degrees(theta.max()) == pytest.approx(110)
        else:
            assert uv[:, 1].min() == pytest.approx(0, abs=1e-6)
        r = theta + sum(c * theta ** (3 + 2 * j) for j, c in enumerate(d))
        px = (uv - [0.5, 0.5]) * [128, -96]
        np.testing.assert_allclose(np.linalg.norm(px, axis=1), fx * r, atol=1e-6)
    xyz, uv = patch(model="equirectangular")
    p = xyz.reshape(49, 97, 3)
    np.testing.assert_allclose(p[:, 0], p[:, -1], atol=1e-8)
    np.testing.assert_allclose(
        p[24, ::24],
        [[0, 0, -1], [-1, 0, 0], [0, 0, 1], [1, 0, 0], [0, 0, -1]],
        atol=1e-8,
    )
    np.testing.assert_allclose(p[[0, -1], 48], [[0, -1, 0], [0, 1, 0]], atol=1e-8)
    assert uv[0, 0] == 0 and uv[96, 0] == 1
    page.close()


def test_projection_switch_and_frame_alignment(browser, tmp_path):
    imgs = np.zeros((5, 64, 128, 3), dtype=np.uint8)
    imgs[:, 0:32, :, 0] = 240
    imgs[:, 32:, :, 2] = 240
    T = np.tile(np.eye(4), (5, 1, 1))
    T[:, 0, 3] = np.arange(5) * 0.01
    T[2, 1, 1] = -1
    K = np.tile([[42, 0, 64], [0, 42, 32], [0, 0, 1]], (5, 1, 1))
    K[3, 0, 0] = 75
    np.savez(
        tmp_path / "rig.npz",
        pin=imgs,
        xyz=np.array(
            [[-0.5, 0, 1], [0.01, 0, 1], [0.02, 0, 1], [0.03, 0, 1], [0.04, 0, 1]]
        ),
        fish=imgs,
        pano=imgs,
        **{"pin/T_world_camera": T, "pin/K": K},
    )
    write(
        tmp_path / "rig.cameras.json",
        dict(
            cameras=dict(
                fish=dict(model="wide-fisheye", K=K[0].tolist()),
                pano=dict(model="360", T_world_camera=np.eye(4).tolist()),
            )
        ),
    )
    write(tmp_path / "state/sources.json", dict(rig=str(tmp_path / "rig.npz")))
    env = {
        **os.environ,
        "PYTHONPATH": str(WEB.parents[1]),
        "ROBOTOPS_HOME": str(tmp_path / "state"),
        "ROBOTOPS_REPORTS": str(tmp_path / "reports"),
        "ROBOTOPS_WORKSPACE": str(tmp_path / "none"),
        "ROBOTOPS_BENCH": str(tmp_path / "none"),
    }
    proc = subprocess.Popen(
        [sys.executable, "-u", "-m", "robotops.cli", "view", "--no-open"],
        cwd=tmp_path,
        env=env,
        text=True,
        stdout=subprocess.PIPE,
    )
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.set_default_timeout(6000)
    try:
        page.goto(proc.stdout.readline().strip() + "#rig?frame=1&cam=*")
        page.wait_for_selector('#photos[data-frame="1"]')
        assert page.evaluate(
            "lenses.length===3 && lenses.filter(l=>l.obj?.image.visible).length===2 && !gl.getContext().getError()"
        )
        assert page.evaluate("photos.map(p=>p.canvas.hidden)") == [False, True, False]
        assert "No pose" in page.locator("#photos span").nth(1).inner_text()
        assert page.locator("html").get_attribute("lang") == "en"
        assert page.locator("#review").inner_text() == "Review"
        scene_data = "JSON.stringify([e.paths,e.calibration,e.labels,e.signals])"
        original = page.evaluate(scene_data)
        page.click("[data-panel=image] .panel-title")
        page.select_option("#componentPick", label="Camera · pin")
        page.uncheck("#pref-overlay")
        assert page.evaluate("photos.map(p=>p.canvas.hidden)") == [True, True, False]
        assert page.evaluate("lenses[0].obj.group.visible")
        page.click(".pref-reset")
        assert page.evaluate("photos.map(p=>p.canvas.hidden)") == [False, True, False]
        page.click("[data-panel=scene] .panel-title")
        page.check("#pref-axes")
        page.uncheck("#pref-grid")
        for up, vector in [("y", [0, 1, 0]), ("down", [0, -1, 0]), ("z", [0, 0, 1])]:
            page.select_option("#pref-up", up)
            assert page.evaluate("cam.up.toArray()") == vector
        assert page.evaluate(
            "world.children.some(x=>x instanceof THREE.AxesHelper && x.visible)"
        )
        assert page.evaluate(
            "world.children.some(x=>x instanceof THREE.GridHelper && !x.visible)"
        )
        page.select_option("#componentPick", label="Trajectory · xyz")
        for key in ("color", "point"):
            page.locator("#pref-" + key).evaluate("""el=>{
              el.value='#fa2288';
              for(const type of ['input','change'])el.dispatchEvent(new Event(type));
            }""")
        assert page.evaluate("dots[0][0].material.color.getHexString()") == "fa2288"
        assert (
            page.evaluate(
                "scene.getObjectByName('xyz').material.uniforms.tint.value.getHexString()"
            )
            == "fa2288"
        )
        assert page.evaluate("appearance.traces[0]") != "#fa2288"
        assert page.evaluate(scene_data) == original
        page.reload()
        page.wait_for_selector('#photos[data-frame="1"]')
        assert page.evaluate("dots[0][0].material.color.getHexString()") == "fa2288"
        page.click("[data-panel=scene] .panel-title")
        page.click(".pref-reset")
        assert page.evaluate("Components.get('scene','world').up===undefined")
        assert page.evaluate("dots[0][0].material.color.getHexString()") == "fa2288"
        assert page.evaluate(scene_data) == original
        page.keyboard.press("Escape")
        assert (
            page.evaluate(
                "photos[0].canvas.getContext('2d').getImageData(64,32,1,1).data[3]"
            )
            == 255
        )
        assert (
            page.evaluate(
                "photos[0].canvas.getContext('2d').getImageData(49,32,1,1).data[3]"
            )
            > 0
        )
        page.select_option("#trail", "0")
        assert (
            page.evaluate(
                "photos[0].canvas.getContext('2d').getImageData(49,32,1,1).data[3]"
            )
            == 0
        )
        page.uncheck("#overlayOn")
        assert page.evaluate("photos.every(p=>p.canvas.hidden)")
        page.check("#overlayOn")
        page.select_option("#camera", "pin")
        page.wait_for_selector('#photos[data-frame="1"]')
        assert page.evaluate(
            "lenses[0].obj.group.matrix.elements[12]"
        ) == pytest.approx(0.01)
        assert (
            page.evaluate(
                'lenses[0].obj.texture.image.getContext("2d").getImageData(50,8,1,1).data[0]'
            )
            > 200
        )
        page.evaluate("setFrame(2)")
        assert not page.evaluate("lenses[0].obj.group.visible")
        page.wait_for_selector('#photos[data-frame="2"]')
        assert page.evaluate("photos[0].canvas.hidden")
        assert page.evaluate("()=>{setFrame(3);return !lenses[0].obj.image.visible}")
        page.wait_for_selector('#photos[data-frame="3"]')
        assert page.evaluate(
            "lenses[0].obj.image.geometry.attributes.position.getX(0)"
        ) == pytest.approx(-64 / 75)
        page.select_option("#camera", "fish")
        page.wait_for_selector('#photos[data-frame="3"]')
        assert page.evaluate(
            "!world.visible && localLens.obj.image.visible && !gl.getContext().getError()"
        )
        page.select_option("#lensMode", "wire")
        assert not page.evaluate("localLens.obj.image.visible")
        page.select_option("#camera", "pano")
        page.wait_for_selector('#photos[data-frame="3"]')
        page.select_option("#lensMode", "image")
        page.select_option("#lensSpace", "follow")
        page.locator("#lensDepth").fill("55")
        assert page.evaluate(
            "world.visible && lenses[2].obj.image.visible && !gl.getContext().getError()"
        )
        assert page.evaluate("lenses[2].obj.group.matrix.elements[0]") == pytest.approx(
            0.55
        )
        # Force slow decoding. The live image, playhead and frustum must match
        # on every animation tick, including the boundary between repeats.
        page.check("#loop")
        page.evaluate("""() => {
            const decode = HTMLImageElement.prototype.decode;
            HTMLImageElement.prototype.decode = async function () {
                await decode.call(this);
                await new Promise(r=>setTimeout(r,75));
            };
            window.samples = [];
            const tick = () => {
                const p = photos[0];
                samples.push([i,p.frame,p.im.naturalWidth,lenses[2].obj.image.visible,
                              p.canvas.dataset.frame,document.querySelector("#cameraStatus").textContent]);
                if (anim) requestAnimationFrame(tick);
            };
            play();
            requestAnimationFrame(tick);
        }""")
        for _ in range(120):
            if page.evaluate(
                "samples.filter((a,k)=>a[0]===0 && samples[k-1]?.[0]===4).length>=2"
            ):
                break
            page.wait_for_timeout(50)
        else:
            pytest.fail("Did not wrap twice")
        page.uncheck("#loop")
        page.wait_for_selector('#photos[data-frame="4"]')
        page.get_by_role("button", name="▶", exact=True).wait_for()
        assert page.evaluate("!anim && i===4")
        assert page.evaluate(
            "samples.every(([k,row,w,visible,overlay,status])=>k===row && w===128 && visible && String(row)===overlay && !status)"
        )
        page.select_option("#lensMode", "off")
        assert not page.evaluate("lenses.some(l=>l.obj?.group.visible)")
        page.set_viewport_size(dict(width=390, height=850))
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        assert not errors
    finally:
        page.close()
        proc.terminate()
        proc.wait(timeout=5)


def test_example_uses_actual_lenses(browser):
    import json

    examples = WEB.parents[1] / "examples"
    specs = json.loads((examples / "rig.cameras.json").read_text())["cameras"]
    page = browser.new_page()
    try:
        page.goto((examples / "frustum.html").as_uri())
        assert page.evaluate(
            "views.length===3 && views.every(v=>v.obj.image.visible && !v.gl.getContext().getError())"
        )
        assert page.evaluate("lenses[1].fov_deg") == specs["wrist"]["fov_deg"]
        page.locator("#side").click()
        assert page.evaluate("height===0 && angle===0")
        page.locator("canvas").first.press("ArrowLeft")
        assert page.evaluate("angle>0")
        page.uncheck("#show")
        assert page.evaluate("views.every(v=>!v.obj.image.visible)")
    finally:
        page.close()


def test_forward_reprojection(browser):
    page = browser.new_page()
    try:
        for asset in ["frustum.js", "projection.js"]:
            page.add_script_tag(path=WEB / asset)
        K = [100, 4, 150, 0, 100, 125, 0, 0, 1]
        T = np.eye(4)
        T[:3, :3] = [[0, -1, 0], [1, 0, 0], [0, 0, 1]]
        T[:3, 3] = [1, 2, 3]
        pin = dict(model="pinhole", size=[300, 250], K=[K], poses=[T.ravel().tolist()])
        assert page.evaluate(
            "l=>Projection.camera(l,0).point([.5,3,5])", pin
        ) == pytest.approx([201 / 300, 150 / 250])
        for point in ([1, 2, 3], [1, 2, 2], [None, 2, 4]):
            assert (
                page.evaluate("([l,p])=>Projection.camera(l,0).point(p)", [pin, point])
                is None
            )
        pin["poses"] = [np.eye(4).ravel().tolist()]
        fish = {
            **pin,
            "model": "fisheye",
            "K": [[55, 0, 150, 0, 55, 125, 0, 0, 1]],
            "D": [0.01, -0.001, 0, 0],
            "fov_deg": 220,
        }
        pano = dict(model="equirectangular", poses=pin["poses"])
        for lens in [pin, fish, pano]:
            err = page.evaluate(
                """l=>{
             const m=Frustum.surface(l,l.K?.[0]),v=Projection.camera(l,0);
             let max=0;
             for(let j=0;j<m.vertices.length;j+=3){
              const p=m.vertices.slice(j,j+3);
              if(l.model==='equirectangular'&&Math.abs(p[1])>.9999999)continue;
              const [u,w]=v.point(p);
              max=Math.max(max,Math.abs(u-m.uv[2*j/3]),Math.abs(w+m.uv[2*j/3+1]-1))
             }
             return max
            }""",
                lens,
            )
            assert err < 1e-6
        assert (
            page.evaluate("l=>Projection.camera(l,0).point([1,0,-.2])", fish)[0] > 0.5
        )
        assert page.evaluate("l=>Projection.camera(l,0).point([1,0,-1])", fish) is None

        def segments(lens, a, b):
            return page.evaluate(
                """([l,a,b])=>{
             const pieces=[];
             Projection.camera(l,0).segment(a,b,(x,y)=>pieces.push([x,y]));
             return pieces
            }""",
                [lens, a, b],
            )

        lines = segments(pano, [0.1, 0, -1], [-0.1, 0, -1])
        assert lines and all(abs(a[0] - b[0]) < 0.1 for a, b in lines)
        assert any(a[0] == 0 or b[0] == 0 for a, b in lines)
        assert any(a[0] == 1 or b[0] == 1 for a, b in lines)
        assert not segments(pano, [0, 0, 1], [0, 0, -2])
        assert not segments(pin, [0, 0, -1], [1, 2, -3])
        assert not segments(pin, [None, 0, 1], [0, 0, 1])
        np.testing.assert_allclose(
            segments(pin, [-4, 0, 1], [4, 0, 1])[0], [[0, 0.5], [1, 0.5]], atol=1e-12
        )
    finally:
        page.close()
