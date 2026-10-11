import * as THREE from 'three';

export const LENS = 26;

// An original studio panorama, used for reflections only. The wide diffuser
// and narrow strip reflect differently in satin keys, LCD glass and metal.
function softboxes() {
  const w = 256, h = 128, data = new Uint16Array(w * h * 4);
  const rect = (x, y) => 1 - THREE.MathUtils.smoothstep(Math.max(Math.abs(x), Math.abs(y)), 0.68, 1);
  for (let j = 0; j < h; j++) for (let i = 0; i < w; i++) {
    const u = (i + 0.5) / w, v = (j + 0.5) / h;
    const key = 1.75 * rect((u - 0.82) / 0.105, (v - 0.67) / 0.18);
    const strip = 1.35 * rect((u - 0.35) / 0.043, (v - 0.62) / 0.23);
    const sky = 0.018 + 0.10 * v ** 2;
    const n = 4 * (j * w + i);
    [sky + key + strip * 0.91, sky + key * 0.98 + strip, sky + key * 0.95 + strip * 1.04, 1]
      .forEach((val, k) => { data[n + k] = THREE.DataUtils.toHalfFloat(val); });
  }
  const map = new THREE.DataTexture(data, w, h, THREE.RGBAFormat, THREE.HalfFloatType);
  map.mapping = THREE.EquirectangularReflectionMapping;
  map.needsUpdate = true;
  return map;
}

// Both the workbench and the catalogue photographer use the same lighting and framing.
export function lightStudio(scene) {
  scene.environment = softboxes();
  scene.add(new THREE.HemisphereLight(0xf0f2f3, 0xc6c3bc, 0.8));
  // A bounce card below the turntable lights the underside during an orbit
  // without increasing exposure on the keys or the face of the LCD.
  [[0xfffaf3, 1.3, -320, 420, 340], [0xe0e9f3, 0.66, 360, 185, 210], [0xffffff, 0.94, 140, 220, -450],
    [0xfffdfa, 1.55, -20, -400, 55]]
    .forEach(([colour, intensity, x, y, z]) => {
      const light = new THREE.DirectionalLight(colour, intensity);
      light.position.set(x, y, z);
      scene.add(light);
    });
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 192;
  const ctx = canvas.getContext('2d');
  const contact = ctx.createImageData(192, 192);
  for (let y = 0; y < 192; y++) for (let x = 0; x < 192; x++) {
    const dx = Math.abs(x - 96) - 53, dy = Math.abs(y - 96) - 52;
    const outside = Math.max(0, Math.hypot(Math.max(dx, 0), Math.max(dy, 0)) + Math.min(Math.max(dx, dy), 0) - 10);
    contact.data[(y * 192 + x) * 4 + 3] = 67 * Math.exp(-((outside / 5) ** 2)) + 32 * Math.exp(-((outside / 17) ** 2));
  }
  ctx.putImageData(contact, 0, 0);
  const shadow = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.MeshBasicMaterial({
    map: new THREE.CanvasTexture(canvas), transparent: true, depthWrite: false,
  }));
  shadow.rotation.x = -Math.PI / 2;
  shadow.visible = false;
  scene.add(shadow);
  return shadow;
}

export function groundShadow(shadow, machine) {
  const { width, depth } = machine.spec.chassis;
  const extra = machine.spec.exterior?.externalFloppy;
  const overhang = extra ? extra.width + extra.gap : 0;
  shadow.scale.set((width + overhang) * 1.45, depth * 1.5, 1);
  shadow.position.x = overhang / 2;
  shadow.position.y = machine.root.position.y - 2.1;
  shadow.visible = true;
}

export function orbitStep(camera, controls, azimuth = 0, polar = 0, zoom = 1) {
  const s = new THREE.Spherical().setFromVector3(camera.position.clone().sub(controls.target));
  s.theta += azimuth;
  s.phi = THREE.MathUtils.clamp(s.phi + polar, 0.05, Math.PI - 0.05);
  s.radius = THREE.MathUtils.clamp(s.radius * zoom, controls.minDistance, controls.maxDistance);
  camera.position.copy(controls.target).add(new THREE.Vector3().setFromSpherical(s));
  controls.update();
}

// Depth precision depends on the near plane. Fixed at 1 mm it resolves only about 0.1 mm at
// arm's length, coarser than the hinge joints, which then flicker as the view turns.
export function setDepthRange(camera, target) {
  const near = Math.max(1, camera.position.distanceTo(target) / 20);
  if (Math.abs(near - camera.near) < near * 0.01) return;
  camera.near = near;
  camera.updateProjectionMatrix();
}

export function fitCamera(camera, machine, study = false, cutaway = false, orbitDirection) {
  // An exploded stack is seen from lower down than the assembled machine, so its gaps
  // read; a spec whose parts separate front to back gives its own direction.
  const exploded = machine.spec.explodeView ?? [0.55, 0.42, 1];
  const direction = (orbitDirection ?? new THREE.Vector3(...(cutaway ? exploded : study ? [0, 1, 0.15] : machine.spec.viewDirection ?? [0.7, 0.6, 1]))).normalize();
  const right = new THREE.Vector3().crossVectors(camera.up, direction).normalize();
  const up = new THREE.Vector3().crossVectors(direction, right);
  const basis = new THREE.Matrix4().makeBasis(right, up, direction);
  const toView = basis.clone().transpose();
  const bounds = new THREE.Box3();
  const points = [];
  machine.root.updateMatrixWorld(true);
  machine.root.traverseVisible((node) => {
    if (!node.isMesh) return;
    const shape = node.isInstancedMesh ? node : node.geometry;
    if (!shape.boundingBox) shape.computeBoundingBox();
    const { min, max } = shape.boundingBox;
    for (const x of [min.x, max.x]) for (const y of [min.y, max.y]) for (const z of [min.z, max.z]) {
      const point = new THREE.Vector3(x, y, z).applyMatrix4(node.matrixWorld).applyMatrix4(toView);
      bounds.expandByPoint(point);
      points.push(point);
    }
  });
  const centre = bounds.getCenter(new THREE.Vector3());
  const tan = Math.tan(THREE.MathUtils.degToRad(camera.fov) / 2);
  const fit = points.reduce((distance, p) => {
    p.sub(centre);
    return Math.max(distance, p.z + Math.max(Math.abs(p.x) / camera.aspect, Math.abs(p.y)) * (study ? 1.24 : 1.12) / tan);
  }, 60);
  centre.applyMatrix4(basis);
  camera.position.copy(centre).addScaledVector(direction, fit);
  camera.lookAt(centre);
  setDepthRange(camera, centre);
  return centre;
}
