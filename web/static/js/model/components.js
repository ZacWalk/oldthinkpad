/**
 * Reusable mechanical components for the ThinkPad model generator.
 *
 * Every component is authored in its own local space: +X = width, +Y = height,
 * +Z = outward from the face it is mounted on. The mounting plane is z = 0, so
 * a component can be dropped onto any face by orienting its +Z to the normal.
 *
 * Openings are faked with a dark plate sitting just proud of the surface rather
 * than a boolean subtraction - deterministic, cheap, and reads correctly at the
 * scales this viewer uses.
 */
import * as THREE from 'three';

export const MAT = {
  case: new THREE.MeshStandardMaterial({ color: 0x1b1b1d, roughness: 0.62, metalness: 0.04 }),
  caseSoft: new THREE.MeshStandardMaterial({ color: 0x252528, roughness: 0.78 }),
  recess: new THREE.MeshStandardMaterial({ color: 0x08080a, roughness: 0.95 }),
  rim: new THREE.MeshStandardMaterial({ color: 0x121214, roughness: 0.7 }),
  metal: new THREE.MeshStandardMaterial({ color: 0x9298a0, roughness: 0.34, metalness: 0.85 }),
  key: new THREE.MeshStandardMaterial({ color: 0x202023, roughness: 0.82 }),
  red: new THREE.MeshStandardMaterial({ color: 0xbe1622, roughness: 0.45 }),
  screen: new THREE.MeshStandardMaterial({
    color: 0x0c1a28, roughness: 0.12, emissive: 0x1b4a72, emissiveIntensity: 0.55,
  }),
  led: new THREE.MeshStandardMaterial({
    color: 0x0e3a1c, emissive: 0x36d15c, emissiveIntensity: 0.9,
  }),
  lcdStrip: new THREE.MeshStandardMaterial({
    color: 0x5e6b52, roughness: 0.3, emissive: 0x2c3a24, emissiveIntensity: 0.4,
  }),
  board: new THREE.MeshStandardMaterial({ color: 0x1d4d33, roughness: 0.72 }),
  drive: new THREE.MeshStandardMaterial({ color: 0x8b9099, roughness: 0.42, metalness: 0.6 }),
  battery: new THREE.MeshStandardMaterial({ color: 0x2b2b30, roughness: 0.72 }),
  ghost: new THREE.MeshStandardMaterial({
    color: 0x4b7fb5, roughness: 0.6, transparent: true, opacity: 0.35,
  }),
};

export function roundedRectShape(w, h, r) {
  const x = -w / 2;
  const y = -h / 2;
  const rad = Math.min(r, w / 2, h / 2);
  const s = new THREE.Shape();
  s.moveTo(x + rad, y);
  s.lineTo(x + w - rad, y);
  s.quadraticCurveTo(x + w, y, x + w, y + rad);
  s.lineTo(x + w, y + h - rad);
  s.quadraticCurveTo(x + w, y + h, x + w - rad, y + h);
  s.lineTo(x + rad, y + h);
  s.quadraticCurveTo(x, y + h, x, y + h - rad);
  s.lineTo(x, y + rad);
  s.quadraticCurveTo(x, y, x + rad, y);
  return s;
}

/** D-subminiature shell outline (wide bottom, narrower top). */
function dSubShape(w, h, taper) {
  const s = new THREE.Shape();
  s.moveTo(-w / 2, -h / 2);
  s.lineTo(w / 2, -h / 2);
  s.lineTo(w / 2 - taper, h / 2);
  s.lineTo(-w / 2 + taper, h / 2);
  s.closePath();
  return s;
}

function plate(shape, thickness, material, z = 0) {
  const g = new THREE.ExtrudeGeometry(shape, { depth: thickness, bevelEnabled: false, curveSegments: 8 });
  g.translate(0, 0, z);
  return new THREE.Mesh(g, material);
}

function box(w, h, d, material, x = 0, y = 0, z = 0) {
  const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), material);
  m.position.set(x, y, z + d / 2);
  return m;
}

/**
 * Extrudes a rounded rectangle into a slab lying in the XZ plane with its
 * underside at y = 0. Used for chassis and lid shells.
 */
export function roundedSlab(width, depth, height, radius, bevel = 1.2) {
  const b = Math.min(bevel, height / 3);
  const shape = roundedRectShape(width - 2 * b, depth - 2 * b, Math.max(radius - b, 0.5));
  const geo = new THREE.ExtrudeGeometry(shape, {
    depth: height - 2 * b,
    bevelEnabled: true,
    bevelThickness: b,
    bevelSize: b,
    bevelSegments: 3,
    curveSegments: 8,
  });
  geo.rotateX(-Math.PI / 2);
  geo.translate(0, b, 0);
  return geo;
}

/** A recessed opening: dark inner plate plus a slightly larger rim. */
function opening(shape, material = MAT.recess) {
  const g = new THREE.Group();
  g.add(plate(shape, 0.6, MAT.rim, 0.05));
  g.add(plate(shape, 0.4, material, 0.7));
  return g;
}

const BUILDERS = {
  'port-serial': () => connector(30.8, 12.5, 3.0),
  'port-parallel': () => connector(53.0, 16.2, 3.6),
  'port-video': () => connector(30.8, 12.5, 3.0),
  'port-midi': () => connector(38.0, 13.0, 3.0),
  'port-fdd': () => connector(38.0, 13.0, 3.0),

  'port-expansion': ({ width = 104, height = 11 }) => {
    const g = new THREE.Group();
    g.add(opening(roundedRectShape(width, height, 1.5)));
    for (let i = 0; i < 2; i++) {
      g.add(box(3, height + 4, 2.4, MAT.case, (i ? 1 : -1) * (width / 2 + 3.5), 0, 0));
    }
    return g;
  },

  'jack-audio': () => jack(3.6),
  'jack-power': () => jack(5.4, true),

  'pcmcia-slot': ({ count = 1 }) => {
    const g = new THREE.Group();
    const slotH = 5.6;
    const pitch = 8.4;
    for (let i = 0; i < count; i++) {
      const y = (i - (count - 1) / 2) * pitch;
      const s = new THREE.Group();
      s.add(opening(roundedRectShape(57, slotH, 0.8)));
      s.position.y = y;
      g.add(s);
    }
    // Eject levers sit outboard of the stack.
    g.add(box(4, 9, 2.2, MAT.caseSoft, 34, 0, 0));
    return g;
  },

  'ir-window': ({ width = 22, height = 8 }) => {
    const g = new THREE.Group();
    g.add(plate(roundedRectShape(width, height, 2), 0.8, MAT.rim, 0.05));
    g.add(plate(roundedRectShape(width - 2.5, height - 2.5, 1.5), 0.5,
      new THREE.MeshStandardMaterial({ color: 0x2a1418, roughness: 0.25 }), 0.85));
    return g;
  },

  'led-panel': ({ width = 62, height = 10, count = 7 }) => {
    const g = new THREE.Group();
    g.add(plate(roundedRectShape(width, height, 1.2), 0.6, MAT.rim, 0.05));
    const pitch = width / (count + 1);
    for (let i = 0; i < count; i++) {
      const led = new THREE.Mesh(new THREE.CircleGeometry(1.5, 12), MAT.led);
      led.position.set(-width / 2 + pitch * (i + 1), 0, 0.75);
      g.add(led);
    }
    return g;
  },

  'lcd-strip': ({ width = 60, height = 18 }) => {
    const g = new THREE.Group();
    g.add(plate(roundedRectShape(width, height, 1.5), 0.6, MAT.rim, 0.05));
    g.add(plate(roundedRectShape(width - 4, height - 4, 1), 0.4, MAT.lcdStrip, 0.75));
    return g;
  },

  'speaker-grille': ({ width = 34, height = 26, pitch = 3.2 }) => {
    const g = new THREE.Group();
    const cols = Math.floor(width / pitch);
    const rows = Math.floor(height / pitch);
    const geo = new THREE.CylinderGeometry(0.85, 0.85, 1.2, 6);
    geo.rotateX(Math.PI / 2);
    const mesh = new THREE.InstancedMesh(geo, MAT.recess, cols * rows);
    const m = new THREE.Matrix4();
    let n = 0;
    for (let r = 0; r < rows; r++) {
      for (let c = 0; c < cols; c++) {
        m.makeTranslation(
          (c - (cols - 1) / 2) * pitch,
          (r - (rows - 1) / 2) * pitch,
          0.3,
        );
        mesh.setMatrixAt(n++, m);
      }
    }
    g.add(mesh);
    return g;
  },

  vent: ({ width = 40, height = 12, slots = 7 }) => {
    const g = new THREE.Group();
    const pitch = width / slots;
    for (let i = 0; i < slots; i++) {
      g.add(plate(roundedRectShape(pitch * 0.45, height, 0.8), 0.5, MAT.recess,
        0.1).translateX(-width / 2 + pitch * (i + 0.5)));
    }
    return g;
  },

  latch: ({ width = 14, height = 5 }) => {
    const g = new THREE.Group();
    g.add(box(width, height, 2.2, MAT.caseSoft));
    g.add(box(width - 5, 1.4, 2.8, MAT.rim, 0, 0, 0));
    return g;
  },

  keyhole: () => {
    const g = new THREE.Group();
    g.add(plate(roundedRectShape(7, 3.4, 1.6), 0.6, MAT.rim, 0.05));
    g.add(plate(roundedRectShape(4.5, 1.8, 0.9), 0.4, MAT.recess, 0.7));
    return g;
  },

  switch: ({ width = 12, height = 6 }) => {
    const g = new THREE.Group();
    g.add(plate(roundedRectShape(width + 3, height + 3, 1.5), 0.5, MAT.rim, 0.05));
    g.add(box(width, height, 2.0, MAT.caseSoft, 0, 0, 0.5));
    return g;
  },

  button: ({ width = 8, height = 5, material = 'caseSoft' }) => {
    const g = new THREE.Group();
    g.add(box(width, height, 1.8, MAT[material] || MAT.caseSoft));
    return g;
  },

  bay: ({ width = 105, height = 15 }) => {
    const g = new THREE.Group();
    g.add(plate(roundedRectShape(width, height, 1.2), 0.8, MAT.rim, 0.05));
    g.add(plate(roundedRectShape(width - 3, height - 3, 0.8), 0.5, MAT.caseSoft, 0.9));
    g.add(box(7, 3.5, 1.6, MAT.caseSoft, width / 2 - 9, -height / 2 + 3.5, 0.9));
    return g;
  },

  door: ({ width = 60, height = 20 }) => {
    const g = new THREE.Group();
    g.add(plate(roundedRectShape(width, height, 1.5), 1.0, MAT.caseSoft, 0.05));
    g.add(box(10, 1.6, 1.6, MAT.rim, 0, -height / 2 + 3, 1.05));
    return g;
  },

  trackpoint: () => {
    const g = new THREE.Group();
    const cap = new THREE.Mesh(new THREE.CylinderGeometry(3.4, 3.9, 2.6, 20), MAT.red);
    cap.rotation.x = Math.PI / 2;
    cap.position.z = 1.3;
    g.add(cap);
    return g;
  },
};

function connector(w, h, taper) {
  const g = new THREE.Group();
  g.add(plate(dSubShape(w + 3.5, h + 3.5, taper), 1.0, MAT.metal, 0.05));
  g.add(plate(dSubShape(w, h, taper), 0.8, MAT.recess, 1.1));
  return g;
}

function jack(radius, pin = false) {
  const g = new THREE.Group();
  const ring = new THREE.Mesh(new THREE.CylinderGeometry(radius + 1.2, radius + 1.2, 1.0, 20), MAT.rim);
  ring.rotation.x = Math.PI / 2;
  ring.position.z = 0.5;
  g.add(ring);
  const hole = new THREE.Mesh(new THREE.CylinderGeometry(radius, radius, 1.6, 20), MAT.recess);
  hole.rotation.x = Math.PI / 2;
  hole.position.z = 0.9;
  g.add(hole);
  if (pin) {
    const p = new THREE.Mesh(new THREE.CylinderGeometry(0.9, 0.9, 3.0, 10), MAT.metal);
    p.rotation.x = Math.PI / 2;
    p.position.z = 1.4;
    g.add(p);
  }
  return g;
}

export function makeComponent(type, opts = {}) {
  const builder = BUILDERS[type];
  if (!builder) {
    // Unknown component: a visible magenta marker beats a silent omission.
    const g = new THREE.Group();
    g.add(box(8, 8, 1.5, new THREE.MeshStandardMaterial({ color: 0xff00aa })));
    g.userData.unknownComponent = type;
    return g;
  }
  return builder(opts);
}

export const COMPONENT_TYPES = Object.keys(BUILDERS);
