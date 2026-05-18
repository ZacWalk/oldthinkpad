/**
 * Turns a machine spec (web/data/models/<mt>.json) into a rigged Three.js model.
 *
 * Chassis local space: origin at the centre of the footprint on the ground
 * plane. +X right, +Y up, +Z toward the front of the machine (so the hinge is
 * at -Z). All spec dimensions are millimetres.
 */
import * as THREE from 'three';
import { MAT, makeComponent, roundedRectShape, roundedSlab } from './components.js';

const KB_ROWS = [
  { height: 0.72, widths: [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1.5] },
  { widths: [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1.5] },
  { widths: [1.5, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1] },
  { widths: [1.75, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1.75] },
  { widths: [2.25, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1.25, 1] },
  { widths: [1.25, 1, 1.25, 5.5, 1.25, 1.25, 1, 1, 1] },
];
const KB_UNITS = 14.5;

function smoothstep(t) {
  const x = Math.min(1, Math.max(0, t));
  return x * x * (3 - 2 * x);
}

/**
 * Positions and orients a child so its local +Z points out of the named face.
 * u/v are normalised coordinates on that face.
 */
function placeOnFace(obj, face, u, v, dim) {
  const { w, d, h } = dim;
  switch (face) {
    case 'top':
      obj.position.set(-w / 2 + u * w, h, -d / 2 + v * d);
      obj.rotation.x = -Math.PI / 2;
      break;
    case 'bottom':
      obj.position.set(-w / 2 + u * w, 0, -d / 2 + v * d);
      obj.rotation.x = Math.PI / 2;
      break;
    case 'front':
      obj.position.set(-w / 2 + u * w, v * h, d / 2);
      break;
    case 'rear':
      obj.position.set(-w / 2 + u * w, v * h, -d / 2);
      obj.rotation.y = Math.PI;
      break;
    case 'left':
      obj.position.set(-w / 2, v * h, -d / 2 + u * d);
      obj.rotation.y = -Math.PI / 2;
      break;
    case 'right':
      obj.position.set(w / 2, v * h, -d / 2 + u * d);
      obj.rotation.y = Math.PI / 2;
      break;
    default:
      obj.position.set(0, h, 0);
  }
  return obj;
}

function addClickButtons(parent, kb, deckY, frontZ) {
  const n = kb.clickButtons ?? 2;
  const bw = 26;
  for (let i = 0; i < n; i++) {
    const b = new THREE.Mesh(
      roundedSlab(bw, 10, 2.6, 1.2, 0.6),
      n === 3 && i === 1 ? MAT.caseSoft : MAT.red,
    );
    b.position.set((i - (n - 1) / 2) * (bw + 2), deckY - 1.4, frontZ);
    parent.add(b);
  }
}

/**
 * Builds a key field in full-keyboard local space. `side` clips it to one half
 * without moving it, so butterfly halves start in their stowed positions.
 */
function buildKeyField(kb, side = null) {
  const group = new THREE.Group();
  const pitch = kb.keyPitch ?? 19.05;
  const width = kb.width ?? KB_UNITS * pitch;
  const scale = width / (KB_UNITS * pitch);
  const rowDepth = pitch * scale;
  const depth = KB_ROWS.length * rowDepth;

  const placements = [];
  KB_ROWS.forEach((row, r) => {
    const rowH = (row.height ?? 1) * rowDepth * 0.82;
    const z = -depth / 2 + (r + 0.5) * rowDepth;
    let x = -width / 2;
    row.widths.forEach((wu) => {
      const kw = wu * pitch * scale;
      const cx = x + kw / 2;
      if (!side || (side === 'left' ? cx < 0 : cx >= 0)) {
        placements.push({ cx, z, kw, rowH });
      }
      x += kw;
    });
  });

  if (!placements.length) return { group, width, depth };

  const minX = Math.min(...placements.map((p) => p.cx - p.kw / 2));
  const maxX = Math.max(...placements.map((p) => p.cx + p.kw / 2));

  const plateMesh = new THREE.Mesh(
    roundedSlab(maxX - minX + 4, depth + 4, 2.4, 2, 0.7),
    MAT.caseSoft,
  );
  plateMesh.position.x = (minX + maxX) / 2;
  group.add(plateMesh);

  const keys = new THREE.InstancedMesh(new THREE.BoxGeometry(1, 1, 1), MAT.key, placements.length);
  const m = new THREE.Matrix4();
  const q = new THREE.Quaternion();
  const pos = new THREE.Vector3();
  const scl = new THREE.Vector3();
  placements.forEach((p, i) => {
    pos.set(p.cx, 4.0, p.z);
    scl.set(p.kw - 1.6 * scale, 3.2, p.rowH - 1.6 * scale);
    m.compose(pos, q, scl);
    keys.setMatrixAt(i, m);
  });
  keys.instanceMatrix.needsUpdate = true;
  group.add(keys);

  if (kb.trackpoint !== false) {
    const tp = makeComponent('trackpoint');
    tp.rotation.x = -Math.PI / 2;
    tp.position.set(0, 4.6, -depth / 2 + rowDepth * 2.5);
    group.add(tp);
  }
  return { group, width, depth };
}

function buildLid(lid) {
  const group = new THREE.Group();
  const w = lid.width;
  const h = lid.height;
  const t = lid.thickness;

  // Authored flat then stood up so the hinge edge sits at local y = 0.
  const geo = roundedSlab(w, h, t, lid.cornerRadius ?? 5, 1.2);
  geo.rotateX(Math.PI / 2);
  geo.translate(0, h / 2, -t / 2);
  group.add(new THREE.Mesh(geo, MAT.case));

  const bezel = lid.bezel ?? { left: 22, right: 22, top: 16, bottom: 28 };
  const sw = w - bezel.left - bezel.right;
  const sh = h - bezel.top - bezel.bottom;
  const cx = (bezel.left - bezel.right) / -2;
  const cy = h - bezel.top - sh / 2;

  const recess = new THREE.Mesh(
    new THREE.ExtrudeGeometry(roundedRectShape(sw + 5, sh + 5, 3), { depth: 0.8, bevelEnabled: false }),
    MAT.rim,
  );
  recess.position.set(cx, cy, t / 2 + 0.05);
  group.add(recess);

  const screen = new THREE.Mesh(new THREE.PlaneGeometry(sw, sh), MAT.screen);
  screen.position.set(cx, cy, t / 2 + 1.0);
  group.add(screen);

  (lid.features ?? []).forEach((f) => {
    const c = makeComponent(f.type, f.options ?? {});
    c.position.set(-w / 2 + f.u * w, f.v * h, t / 2 + 0.05);
    c.userData.partId = `feature:${f.id}`;
    c.userData.meta = {
      id: `feature:${f.id}`, name: f.label, callout: f.callout,
      view: f.view, placement: f.placement ?? 'estimated', isFeature: true,
    };
    group.add(c);
  });

  return group;
}

function buildBoxPart(part) {
  const [w, h, d] = part.size;
  const mesh = new THREE.Mesh(
    roundedSlab(w, d, h, part.cornerRadius ?? 1.5, Math.min(0.8, h / 3)),
    MAT[part.material] || MAT.caseSoft,
  );
  mesh.position.y = -h / 2;
  const g = new THREE.Group();
  g.add(mesh);
  g.position.set(part.at[0], part.at[1], part.at[2]);
  return g;
}

/**
 * Chassis as a tub: a solid lower body plus a rim wall enclosing the keyboard
 * well, so a recessed key field reads as recessed instead of buried.
 */
function buildChassisTub(dim, chassis) {
  const group = new THREE.Group();
  const radius = chassis.cornerRadius ?? 6;
  const wall = chassis.wallThickness ?? 4;
  const well = Math.min(chassis.wellDepth ?? 11, dim.h - 6);

  group.add(new THREE.Mesh(
    roundedSlab(dim.w, dim.d, dim.h - well, radius, chassis.bevel ?? 1.5),
    MAT.case,
  ));

  const outer = roundedRectShape(dim.w, dim.d, radius);
  outer.holes.push(roundedRectShape(
    dim.w - 2 * wall,
    dim.d - 2 * wall,
    Math.max(radius - wall, 1),
  ));
  const rim = new THREE.ExtrudeGeometry(outer, {
    depth: well, bevelEnabled: false, curveSegments: 8,
  });
  rim.rotateX(-Math.PI / 2);
  rim.translate(0, dim.h - well, 0);
  group.add(new THREE.Mesh(rim, MAT.case));

  return group;
}

export function buildMachine(spec) {
  const root = new THREE.Group();
  const chassis = spec.chassis;
  const dim = { w: chassis.width, d: chassis.depth, h: chassis.height };
  const parts = [];

  const register = (obj, meta) => {
    obj.userData.partId = meta.id;
    obj.userData.meta = meta;
    obj.userData.homePosition = obj.position.clone();
    parts.push({ id: meta.id, object: obj, meta });
    return obj;
  };

  const base = new THREE.Group();
  root.add(base);

  const shell = new THREE.Group();
  shell.add(buildChassisTub(dim, chassis));
  base.add(register(shell, {
    id: 'base-cover',
    name: chassis.label ?? 'Base cover',
    order: 9999,
    fixed: true,
  }));

  const deck = spec.deck ?? {};
  const palmDepth = deck.palmrestDepth ?? 60;
  const palm = new THREE.Mesh(roundedSlab(dim.w - 6, palmDepth, 2.5, 3, 0.8), MAT.caseSoft);
  palm.position.set(0, dim.h - 2.5, dim.d / 2 - palmDepth / 2 - 3);
  base.add(palm);

  // --- keyboard sub-assembly ---------------------------------------------
  const kbSpec = deck.keyboard ?? {};
  const mechanisms = spec.mechanisms ?? [];
  const butterfly = mechanisms.find((m) => m.type === 'butterfly');
  const autoTilt = mechanisms.find((m) => m.type === 'auto-tilt');

  const whole = buildKeyField(kbSpec);
  const kbDepth = whole.depth;
  const kbCentreZ = dim.d / 2 - palmDepth - kbDepth / 2 - 4;

  // Keys sit in the well so the closed lid clears them.
  const kbPivot = new THREE.Group();
  kbPivot.position.set(0, dim.h - (deck.keyboardDrop ?? 6), kbCentreZ + kbDepth / 2);
  base.add(kbPivot);

  const kbGroup = new THREE.Group();
  kbGroup.position.set(0, 0, -kbDepth / 2);
  kbPivot.add(kbGroup);

  let kbHalves = null;
  if (butterfly) {
    kbHalves = {};
    ['left', 'right'].forEach((side) => {
      const holder = new THREE.Group();
      holder.userData.sign = side === 'left' ? -1 : 1;
      holder.add(buildKeyField({ ...kbSpec, trackpoint: side === 'right' }, side).group);
      kbGroup.add(holder);
      kbHalves[side] = holder;
    });
  } else {
    kbGroup.add(whole.group);
  }
  addClickButtons(base, kbSpec, dim.h, kbCentreZ + kbDepth / 2 + 8);

  register(kbPivot, {
    id: kbSpec.id ?? 'keyboard-unit',
    name: kbSpec.label ?? 'Keyboard unit',
    order: kbSpec.order ?? 1070,
    section: kbSpec.section,
    fru: kbSpec.fru,
    explode: kbSpec.explode ?? [0, 1, 0],
    distance: kbSpec.distance ?? 90,
  });

  if (autoTilt) {
    const risers = new THREE.Group();
    [-1, 1].forEach((sign) => {
      const r = new THREE.Mesh(
        new THREE.BoxGeometry(autoTilt.riserWidth ?? 18, autoTilt.riserHeight ?? 10, 6),
        MAT.caseSoft,
      );
      r.position.set(sign * (dim.w / 2 - 40), (autoTilt.riserHeight ?? 10) / 2, 0);
      risers.add(r);
    });
    risers.position.set(0, dim.h - (deck.keyboardDrop ?? 6), kbCentreZ - kbDepth / 2 + 3);
    base.add(risers);
    autoTilt._risers = risers;
  }

  // --- features on the chassis -------------------------------------------
  const featureGroup = new THREE.Group();
  base.add(featureGroup);
  const featureNodes = [];
  (spec.features ?? []).forEach((f) => {
    const c = makeComponent(f.type, f.options ?? {});
    placeOnFace(c, f.face, f.u, f.v, dim);
    c.userData.partId = `feature:${f.id}`;
    c.userData.meta = {
      id: `feature:${f.id}`,
      name: f.label,
      callout: f.callout,
      view: f.view,
      section: f.section,
      placement: f.placement ?? 'estimated',
      isFeature: true,
    };
    featureGroup.add(c);
    featureNodes.push(c);
  });

  // --- internal FRUs ------------------------------------------------------
  (spec.parts ?? []).forEach((part) => {
    base.add(register(buildBoxPart(part), {
      id: part.id,
      name: part.name,
      order: part.order,
      section: part.section,
      fru: part.fru,
      explode: part.explode ?? [0, 1, 0],
      distance: part.distance ?? 80,
      note: part.note,
    }));
  });

  // --- lid ----------------------------------------------------------------
  const lidSpec = spec.lid;
  const hingePivot = new THREE.Group();
  // Closed, the lid must land on top of the base, so the axis sits half a lid
  // thickness above the deck less however far it recesses.
  hingePivot.position.set(
    0,
    dim.h + lidSpec.thickness / 2 - (lidSpec.hingeDrop ?? 0),
    -dim.d / 2 + (lidSpec.hingeOffset ?? 8),
  );
  base.add(hingePivot);

  const lid = buildLid(lidSpec);
  hingePivot.add(lid);
  register(lid, {
    id: 'lcd-assembly',
    name: lidSpec.label ?? 'LCD assembly',
    order: lidSpec.order ?? 1100,
    section: lidSpec.section,
    fru: lidSpec.fru,
    explode: [0, 1, 0],
    distance: 110,
  });

  root.position.set(0, -dim.h / 2, 0);

  const ordered = parts
    .filter((p) => !p.meta.fixed)
    .sort((a, b) => (a.meta.order ?? 0) - (b.meta.order ?? 0));

  let lidAngle = lidSpec.defaultAngle ?? 105;
  let explode = 0;

  function applyLid() {
    hingePivot.rotation.x = THREE.MathUtils.degToRad(90 - lidAngle);
    const openT = smoothstep((lidAngle - 5) / 55);
    if (autoTilt) {
      kbPivot.rotation.x = THREE.MathUtils.degToRad(autoTilt.maxTilt ?? 6) * openT;
      if (autoTilt._risers) autoTilt._risers.scale.y = 0.05 + 0.95 * openT;
    }
    if (kbHalves) {
      // The key field is authored at its DEPLOYED width; closing draws the
      // halves inward until they overlap within the chassis footprint.
      const stow = 1 - openT;
      const dx = (butterfly.stowOffset ?? 24) * stow;
      const dz = (butterfly.stowSlide ?? 6) * stow;
      const twist = THREE.MathUtils.degToRad(butterfly.stowRotate ?? 2.5) * stow;
      ['left', 'right'].forEach((side) => {
        const node = kbHalves[side];
        const sign = node.userData.sign;
        // Halves interleave when stowed; separate them slightly so the
        // overlapping key tops do not z-fight.
        node.position.set(-sign * dx, sign < 0 ? -1.2 * stow : 0, sign * dz);
        node.rotation.y = sign * twist;
      });
    }
  }

  function applyExplode() {
    const n = ordered.length || 1;
    ordered.forEach((p, i) => {
      const local = Math.min(1, Math.max(0, explode * n - i));
      const e = p.meta.explode ?? [0, 1, 0];
      const dist = (p.meta.distance ?? 80) * smoothstep(local);
      const home = p.object.userData.homePosition;
      p.object.position.set(
        home.x + e[0] * dist,
        home.y + e[1] * dist,
        home.z + e[2] * dist,
      );
    });
  }

  applyLid();
  applyExplode();

  return {
    root,
    spec,
    parts,
    ordered,
    featureNodes,
    dimensions: dim,
    setLidAngle(deg) { lidAngle = deg; applyLid(); },
    getLidAngle() { return lidAngle; },
    setExplode(t) { explode = t; applyExplode(); },
    setPartVisible(id, visible) {
      const p = parts.find((x) => x.id === id);
      if (p) p.object.visible = visible;
    },
    setFeaturesVisible(visible) { featureGroup.visible = visible; },
  };
}
