// Generated from frontend/src/gaussian.ts. Run npm run build in frontend.
"use strict";
// EWA projection of oriented Gaussian ellipsoids, using the DC color.
var Gaussian;
(function (Gaussian) {
    const vertex = `
attribute vec3 center;
attribute vec3 sigma;
attribute vec4 rotationQ;
attribute vec4 tint;
uniform vec2 screenSize;
varying vec2 delta;
varying vec4 color;
vec3 rotateQ(vec3 v) {
  return v + 2.0*cross(rotationQ.xyz,cross(rotationQ.xyz,v)+rotationQ.w*v);
}
void main(){
  vec3 p=(modelViewMatrix*vec4(center,1.)).xyz;
  if(p.z>=-0.0001){ gl_Position=vec4(2.,2.,2.,1.);return; }
  vec4 clip=projectionMatrix*vec4(p,1.);
  vec2 focal=vec2(projectionMatrix[0][0],projectionMatrix[1][1])*screenSize*.5;
  mat3 axes=mat3(modelViewMatrix)*mat3(
    rotateQ(vec3(sigma.x,0.,0.)),
    rotateQ(vec3(0.,sigma.y,0.)),
    rotateQ(vec3(0.,0.,sigma.z)));
  vec3 dx=(vec3(1.,0.,-p.x/p.z)*axes)*(-focal.x/p.z);
  vec3 dy=(vec3(0.,1.,-p.y/p.z)*axes)*(-focal.y/p.z);
  // Cholesky factor of the projected covariance plus a subpixel filter.
  float a=sqrt(dot(dx,dx)+.3);
  float b=dot(dx,dy)/a;
  float c=sqrt(max(.3,dot(dy,dy)+.3-b*b));
  delta=position.xy*3.;
  color=tint;
  clip.xy+=vec2(a*delta.x,b*delta.x+c*delta.y)*2.*clip.w/screenSize;
  gl_Position=clip;
}`;
    const fragment = `
varying vec2 delta;
varying vec4 color;
void main(){
 float r=dot(delta,delta);
 float opacity=color.a*exp(-.5*r);
 if(r>9. || opacity<.0039) discard;
 gl_FragColor=vec4(color.rgb,opacity);
}`;
    function create(rows, parent) {
        const g = new THREE.InstancedBufferGeometry(), screen = new THREE.Vector2();
        g.setAttribute("position", new THREE.Float32BufferAttribute([-1, -1, 0, 1, -1, 0, 1, 1, 0, -1, 1, 0], 3));
        g.setIndex([0, 1, 2, 0, 2, 3]);
        g.instanceCount = rows.length;
        const attributes = [
            ["center", 3],
            ["sigma", 3],
            ["rotationQ", 4],
            ["tint", 4],
        ];
        const buffers = attributes.map(([name, size]) => {
            const attr = new THREE.InstancedBufferAttribute(new Float32Array(rows.length * size), size);
            g.setAttribute(name, attr);
            return attr;
        });
        const material = new THREE.ShaderMaterial({
            vertexShader: vertex,
            fragmentShader: fragment,
            uniforms: { screenSize: { value: screen } },
            transparent: true,
            depthWrite: false,
        });
        const mesh = new THREE.Mesh(g, material);
        mesh.frustumCulled = false;
        mesh.renderOrder = 1;
        mesh.name = "3DGS";
        parent.add(mesh);
        const indices = Uint32Array.from(rows, (_, j) => j), z = new Float32Array(rows.length);
        let last = "";
        return (camera, renderer) => {
            screen.copy(viewportSize).multiplyScalar(renderer.getPixelRatio());
            const m = camera.matrixWorldInverse.elements;
            const key = [m[2], m[6], m[10]].join();
            if (key === last)
                return;
            last = key;
            rows.forEach((v, j) => (z[j] = m[2] * v[0] + m[6] * v[1] + m[10] * v[2]));
            indices.sort((a, b) => z[a] - z[b]);
            indices.forEach((idx, j) => {
                const r = rows[idx];
                buffers[0].setXYZ(j, r[0], r[1], r[2]);
                buffers[1].setXYZ(j, r[3], r[4], r[5]);
                buffers[2].setXYZW(j, r[6], r[7], r[8], r[9]);
                buffers[3].setXYZW(j, r[10], r[11], r[12], r[13]);
            });
            for (const attr of buffers)
                attr.needsUpdate = true;
        };
    }
    Gaussian.create = create;
})(Gaussian || (Gaussian = {}));
