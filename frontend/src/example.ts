const views: {
  scene: THREE.Scene;
  gl: THREE.WebGLRenderer;
  cam: THREE.PerspectiveCamera;
  obj: FrustumObject;
}[] = [];
let angle = -0.62,
  height = 0.32;
(() => {
  let drag: Vec2 | null = null;
  const lenses: (Optics & { K?: number[] })[] = [
    {
      model: "pinhole",
      K: [360, 0, 320, 0, 360, 200, 0, 0, 1],
      size: [640, 400],
    },
    {
      model: "fisheye",
      K: [170, 0, 320, 0, 170, 320, 0, 0, 1],
      size: [640, 640],
      fov_deg: 210,
      D: [0, 0, 0, 0],
    },
    { model: "equirectangular" },
  ];
  // Keep the example calibration inspectable from the console.
  Object.assign(window, { lenses });
  function render() {
    for (const { scene, gl, cam, obj } of views) {
      const canvas = gl.domElement,
        w = canvas.clientWidth,
        h = canvas.clientHeight;
      gl.setSize(w, h, false);
      cam.aspect = w / h;
      cam.updateProjectionMatrix();
      cam.position
        .set(
          Math.cos(angle) * Math.cos(height),
          Math.sin(angle) * Math.cos(height),
          Math.sin(height),
        )
        .multiplyScalar(3.8 / Math.min(1, w / h));
      cam.lookAt(0, 0, 0);
      obj.image.visible = (
        document.getElementById("show") as HTMLInputElement
      ).checked;
      gl.render(scene, cam);
    }
  }
  document.querySelectorAll("canvas").forEach((canvas, i) => {
    const gl = new THREE.WebGLRenderer({
        canvas,
        antialias: true,
        alpha: true,
      }),
      scene = new THREE.Scene();
    gl.setPixelRatio(Math.min(2, devicePixelRatio));
    const cam = new THREE.PerspectiveCamera(39, 1, 0.01, 40);
    cam.up.set(0, 0, 1);
    const lens = lenses[i],
      obj = Frustum.build(lens, lens.K, "#8fe9ff");
    obj.group.matrix.set(...Frustum.localMatrix);
    scene.add(obj.group);
    const center = new THREE.Mesh(
      new THREE.SphereGeometry(0.042, 24, 16),
      new THREE.MeshBasicMaterial({
        color: "#ffae60",
        depthTest: false,
        transparent: true,
      }),
    );
    center.renderOrder = 6;
    scene.add(center);
    if (!i) {
      scene.position.y = -0.5;
    }
    const c = document.createElement("canvas"),
      ctx = c.getContext("2d")!;
    const [w, h] = lens.size || [960, 480];
    c.width = w;
    c.height = h;
    const fill = ctx.createLinearGradient(0, 0, w, h);
    fill.addColorStop(0, "#21788f");
    fill.addColorStop(0.52, "#265279");
    fill.addColorStop(1, "#489f89");
    ctx.fillStyle = fill;
    ctx.fillRect(0, 0, w, h);
    for (let y = 0; y < 8; y++)
      for (let x = 0; x < 12; x++) {
        ctx.fillStyle = (x + y) % 2 ? "#b9ffea40" : "#030b1724";
        ctx.fillRect((x * w) / 12, (y * h) / 8, w / 12, h / 8);
      }
    ctx.strokeStyle = "#ffda8b";
    ctx.lineWidth = 4;
    ctx.beginPath();
    ctx.moveTo(0, h / 2);
    ctx.lineTo(w, h / 2);
    ctx.stroke();
    obj.texture.image = c;
    obj.texture.needsUpdate = true;
    views.push({ scene, gl, cam, obj });
    canvas.onpointerdown = (e) => {
      canvas.setPointerCapture(e.pointerId);
      drag = [e.clientX, e.clientY];
    };
    canvas.onlostpointercapture = () => (drag = null);
    canvas.onpointermove = (e) => {
      if (!drag) return;
      angle -= (e.clientX - drag[0]) * 0.012;
      height = Math.max(
        -1.5,
        Math.min(1.5, height + (e.clientY - drag[1]) * 0.012),
      );
      drag = [e.clientX, e.clientY];
      render();
    };
    canvas.onkeydown = (e) => {
      if (!e.key.startsWith("Arrow")) return;
      e.preventDefault();
      angle +=
        e.key === "ArrowLeft" ? 0.12 : e.key === "ArrowRight" ? -0.12 : 0;
      height = Math.max(
        -1.5,
        Math.min(
          1.5,
          height +
            (e.key === "ArrowUp" ? 0.12 : e.key === "ArrowDown" ? -0.12 : 0),
        ),
      );
      render();
    };
  });
  document.getElementById("side")!.onclick = () => {
    angle = height = 0;
    render();
  };
  document.getElementById("reset")!.onclick = () => {
    angle = -0.62;
    height = 0.32;
    render();
  };
  document.getElementById("show")!.onchange = window.onresize = render;
  render();
})();
