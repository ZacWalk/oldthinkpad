/**
 * Turns a machine spec (web/data/models/<mt>.json) into a rigged Three.js model.
 *
 * Chassis local space: origin at the centre of the footprint on the ground
 * plane. +X right, +Y up, +Z toward the front of the machine (so the hinge is
 * at -Z). All spec dimensions are millimetres.
 *
 * Feature u/v coordinates follow the HMM location drawings, which show each
 * face in true elevation from outside the machine:
 *   front, rear, left, right  u runs left to right as the face is seen from
 *                             outside: rear to front on the left face, front
 *                             to rear on the right face and from the machine's
 *                             right to its left on the rear face. v runs from
 *                             the bottom edge (0) to the top (1).
 *   top                       seen from above with the hinge at the top of the
 *                             view: u left to right, v rear (0) to front (1).
 *   bottom                    same machine-space u/v as the top. Looking up at
 *                             the underside with the rear at the top reverses X.
 *   keyboard                  the key field seen from above: u across its
 *                             width, v from the plate's rear edge (0) to its
 *                             front edge (1). These features move with it.
 *   hinge-bar                 the front of a keyboard shelf's hinge rail: u
 *                             left to right across the chassis, v from the
 *                             shelf (0) to the top of the rail's flat face (1).
 *   lid features              the open lid seen from the front: u left to
 *                             right, v from the hinge (0) to the top edge (1).
 *                             Face 'top' puts one on the lid's top edge, v
 *                             running from the back (0) to the front (1).
 *
 * A feature that names a `part` travels with that removable part.
 */
import * as THREE from 'three';
import { MAT, makeComponent, roundedRectShape, roundedSlab } from './components.js';
import { KEY_HEIGHT, capProfile, keycaps, keyFinish } from './keycaps.js';
import { resolveConfiguration, keyTooling } from './exteriors.js';

const KB_ROWS = [
  { height: 0.72, widths: [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1.5] },
  { widths: [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1.5] },
  { widths: [1.5, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1] },
  { widths: [1.75, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1.75] },
  { widths: [2.25, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1.25, 1] },
  { widths: [1.25, 1, 1.25, 5.5, 1.25, 1.25, 1, 1, 1] },
];
const KB_UNITS = 14.5;
// The TrackPoint stick sits where G, H and B meet: half a key left of centre,
// on the line between the home row and the row below it.
const TRACKPOINT_X_UNITS = -0.5;
const TRACKPOINT_ROW_LINE = 4;
function smoothstep(t) {
  const x = Math.min(1, Math.max(0, t));
  return x * x * (3 - 2 * x);
}

/**
 * Each face as [where u = v = 0 sits, the full u extent, the full v extent,
 * the component's local +X, its local +Y]. Local +Z (x cross y) points out of
 * the face, so a component's own left-to-right matches the drawing's.
 */
const FACES = {
  front: (w, d, h) => [[-w / 2, 0, d / 2], [w, 0, 0], [0, h, 0], [1, 0, 0], [0, 1, 0]],
  rear: (w, d, h) => [[w / 2, 0, -d / 2], [-w, 0, 0], [0, h, 0], [-1, 0, 0], [0, 1, 0]],
  left: (w, d, h) => [[-w / 2, 0, -d / 2], [0, 0, d], [0, h, 0], [0, 0, 1], [0, 1, 0]],
  right: (w, d, h) => [[w / 2, 0, d / 2], [0, 0, -d], [0, h, 0], [0, 0, -1], [0, 1, 0]],
  top: (w, d, h) => [[-w / 2, h, -d / 2], [w, 0, 0], [0, 0, d], [1, 0, 0], [0, 0, -1]],
  bottom: (w, d, h) => [[-w / 2, 0, -d / 2], [w, 0, 0], [0, 0, d], [1, 0, 0], [0, 0, 1]],
};

function orient(obj, xAxis, yAxis) {
  const x = new THREE.Vector3(...xAxis);
  const y = new THREE.Vector3(...yAxis);
  obj.quaternion.setFromRotationMatrix(
    new THREE.Matrix4().makeBasis(x, y, new THREE.Vector3().crossVectors(x, y)),
  );
}

/** Positions and orients a component on a chassis face; see the module notes. */
function placeOnFace(obj, face, u, v, dim) {
  const make = FACES[face];
  if (!make) {
    obj.position.set(0, dim.h, 0);
    return obj;
  }
  const [o, du, dv, x, y] = make(dim.w, dim.d, dim.h);
  obj.position.set(
    o[0] + u * du[0] + v * dv[0],
    o[1] + u * du[1] + v * dv[1],
    o[2] + u * du[2] + v * dv[2],
  );
  orient(obj, x, y);
  return obj;
}

/** Positions a component on the keyboard plate, in key-field coordinates. */
function placeOnKeyboard(obj, u, v, layout) {
  obj.position.set(-layout.width / 2 + u * layout.width, layout.pan, -layout.depth / 2 + v * layout.depth);
  orient(obj, [1, 0, 0], [0, 0, -1]);
  return obj;
}

/** Selection metadata for a feature, linking its callout to the location drawing. */
function featureMeta(spec, f) {
  return {
    id: `feature:${f.id}`,
    name: f.label,
    callout: f.callout,
    view: f.view,
    legend: f.view ? spec.legends?.[f.view] : undefined,
    section: f.section,
    placement: f.placement ?? 'estimated',
    note: f.note,
    isFeature: true,
  };
}

function tagFeature(obj, meta) {
  obj.userData.partId = meta.id;
  obj.userData.meta = meta;
  return obj;
}

/**
 * A flat-topped block over [x0, x1] x [z0, z1] from y0 to y1, rounding only
 * the corners named in `r` (rl = rear-left, rr, fl, fr).
 */
function deckBlock(x0, x1, z0, z1, y0, y1, r = {}, dropAt, pocket) {
  // Shape space y is world -Z, so rotating -90 degrees about X lands it in place.
  const front = -z1;
  const rear = -z0;
  const fl = r.fl ?? 0;
  const fr = r.fr ?? 0;
  const rl = r.rl ?? 0;
  const rr = r.rr ?? 0;
  const s = new THREE.Shape();
  s.moveTo(x0 + fl, front);
  s.lineTo(x1 - fr, front);
  if (fr) s.quadraticCurveTo(x1, front, x1, front + fr);
  s.lineTo(x1, rear - rr);
  if (rr) s.quadraticCurveTo(x1, rear, x1 - rr, rear);
  s.lineTo(x0 + rl, rear);
  if (rl) s.quadraticCurveTo(x0, rear, x0, rear - rl);
  s.lineTo(x0, front + fl);
  if (fl) s.quadraticCurveTo(x0, front, x0 + fl, front);
  if (pocket) s.holes.push(roundedRectShape(pocket.width, pocket.depth, pocket.depth * 0.46, pocket.x, -pocket.z));
  const geo = new THREE.ExtrudeGeometry(s, { depth: y1 - y0, bevelEnabled: false, curveSegments: 8 });
  geo.rotateX(-Math.PI / 2);
  geo.translate(0, y0, 0);
  if (dropAt) {
    const p = geo.attributes.position;
    for (let i = 0; i < p.count; i++) {
      if (p.getY(i) > (y0 + y1) / 2) p.setY(i, y1 - dropAt(p.getZ(i)));
    }
    geo.computeVertexNormals();
  }
  return geo;
}

/**
 * Key-field dimensions. `depth` spans the whole plate: an optional strip
 * behind the keys (rearStrip) and a lip in front of them (frontLip). Field
 * coordinates put the plate's centre at z = 0 and its underside at y = 0.
 * A spec may give its own `rows` and `units` (the row width, in keys): each
 * row's `widths` are in keys, negative for a gap, and its `pitch` (default 1)
 * is the row's depth in keys.
 */
function keyboardLayout(kb) {
  const rows = kb.rows ?? KB_ROWS;
  const units = kb.units ?? KB_UNITS;
  const pitch = kb.keyPitch ?? 19.05;
  const width = kb.width ?? units * pitch;
  const scale = width / (units * pitch);
  const rowDepth = pitch * scale;
  // Where each row starts, in keys back from the rear row; the last is the total.
  const rowStarts = [0];
  rows.forEach((row) => rowStarts.push(rowStarts[rowStarts.length - 1] + (row.pitch ?? 1)));
  const rear = kb.rearStrip ?? 0;
  const depth = rear + rowStarts[rows.length] * rowDepth + (kb.frontLip ?? 0);
  const plate = kb.plateThickness ?? 2.4;
  const profile = capProfile(kb.profile);
  return {
    rows, units, rowStarts, pitch, width, scale, rowDepth, depth,
    plate, pan: plate - profile.relief, profile,
    keysZ0: -depth / 2 + rear,
  };
}

/**
 * Spans of x covered by the rear row's keys; keys less than a key apart share
 * one. `keep` picks keys by their centre, as a butterfly half does.
 */
function rearRowRuns(layout, keep = () => true) {
  const runs = [];
  const key = layout.pitch * layout.scale;
  let x = -layout.width / 2;
  layout.rows[0].widths.forEach((wu) => {
    const kw = Math.abs(wu) * key;
    const last = runs[runs.length - 1];
    if (wu > 0 && keep(x + kw / 2)) {
      if (last && x - last[1] < key) last[1] = x + kw;
      else runs.push([x, x + kw]);
    }
    x += kw;
  });
  return runs;
}

/**
 * The plate's rear edge between x0 and x1, in field coordinates, as
 * [from, to, z] spans: `margin` behind the rear row where it has keys, and
 * just behind the second row where the rear row leaves a gap, as the 701's
 * top row does.
 */
function plateRearEdge(layout, x0, x1, margin = 2, runs = rearRowRuns(layout)) {
  const full = -layout.depth / 2 - margin;
  const notch = layout.keysZ0 + layout.rowStarts[1] * layout.rowDepth - margin / 2;
  const spans = [];
  let x = x0;
  runs.forEach(([a, b]) => {
    let from = Math.max(a - margin, x);
    const to = Math.min(b + margin, x1);
    if (to <= from + 0.01) return;
    if (from - x < 0.01) from = x;
    else spans.push([x, from, notch]);
    spans.push([from, to, full]);
    x = to;
  });
  if (x1 - x > 0.01) spans.push([x, x1, notch]);
  else if (spans.length) spans[spans.length - 1][1] = x1;
  return spans;
}

/**
 * A rectilinear outline of [x, z] points round a band whose rear and front
 * edges are given as [from, to, z] spans, left to right over the same width.
 */
function bandOutline(rear, front) {
  const pts = [];
  rear.forEach(([a, b, z]) => pts.push([a, z], [b, z]));
  [...front].reverse().forEach(([a, b, z]) => pts.push([b, z], [a, z]));
  // Drop repeated points, then the middles of straight runs.
  const distinct = pts.filter((p, i) => {
    const q = pts[(i + pts.length - 1) % pts.length];
    return Math.abs(p[0] - q[0]) > 1e-6 || Math.abs(p[1] - q[1]) > 1e-6;
  });
  return distinct.filter((p, i) => {
    const a = distinct[(i + distinct.length - 1) % distinct.length];
    const b = distinct[(i + 1) % distinct.length];
    return Math.abs((p[0] - a[0]) * (b[1] - p[1]) - (p[1] - a[1]) * (b[0] - p[0])) > 1e-6;
  });
}

/**
 * Extrudes an outline of [x, z] points from y = 0 to `height`. The outline is
 * inset by the bevel first, so the bevelled sides land back on it.
 */
function extrudeOutline(points, height, bevel = 0.7) {
  const b = Math.min(bevel, height / 3);
  // Shape space y is world -Z, as in deckBlock.
  const flat = points.map(([x, z]) => new THREE.Vector2(x, -z));
  const area = flat.reduce((sum, p, i) => {
    const q = flat[(i + 1) % flat.length];
    return sum + p.x * q.y - q.x * p.y;
  }, 0);
  const sign = area > 0 ? 1 : -1;
  const normals = flat.map((p, i) => {
    const d = flat[(i + 1) % flat.length].clone().sub(p).normalize();
    return new THREE.Vector2(-d.y * sign, d.x * sign);
  });
  // Each corner moves in along both of its edges' inward normals.
  const inset = flat.map((p, i) => {
    const n1 = normals[(i + flat.length - 1) % flat.length];
    const n2 = normals[i];
    return p.clone().add(n1.clone().add(n2).multiplyScalar(b / (1 + n1.dot(n2))));
  });
  const geo = new THREE.ExtrudeGeometry(new THREE.Shape(inset), {
    depth: height - 2 * b,
    bevelEnabled: true,
    bevelThickness: b,
    bevelSize: b,
    bevelSegments: 2,
    curveSegments: 4,
  });
  geo.rotateX(-Math.PI / 2);
  geo.translate(0, b, 0);
  return geo;
}

/**
 * Where a butterfly keyboard parts. `split` gives, for each row, how many keys
 * from the field's left edge go to the left half, so the seam can step across
 * the keyboard as the 701's does. Returns the seam's x for each row, the half
 * a point in field coordinates belongs to, and each half's plate outline: the
 * plates meet along the seam and keep the full plate's margin elsewhere.
 */
function butterflySplit(layout, split) {
  const key = layout.pitch * layout.scale;
  const xs = split.map((s) => -layout.width / 2 + s * key);
  const rowZ = (k) => layout.keysZ0 + layout.rowStarts[k] * layout.rowDepth;
  const rowAt = (z) => {
    const r = layout.rowStarts.findIndex((_, k) => k > 0 && z < rowZ(k));
    return r < 0 ? layout.rows.length - 1 : Math.max(r - 1, 0);
  };
  const sideAt = (x, z) => (x < xs[rowAt(z)] ? 'left' : 'right');
  const outer = layout.width / 2 + 2;
  const front = layout.depth / 2 + 2;
  const last = xs[xs.length - 1];
  // Below the second row each step of the seam is the left half's rear edge
  // and the right half's front edge.
  const stairs = xs.slice(2).map((x, i) => [xs[i + 1], x, rowZ(i + 2)]);
  const runs = (side) => rearRowRuns(layout, (cx) => (cx < xs[0]) === (side === 'left'));
  return {
    xs,
    sideAt,
    outlines: {
      left: bandOutline([...plateRearEdge(layout, -outer, xs[1], 2, runs('left')), ...stairs],
        [[-outer, last, front]]),
      right: bandOutline(plateRearEdge(layout, xs[1], outer, 2, runs('right')),
        [...stairs, [last, outer, front]]),
    },
  };
}

function keyPlacements(layout) {
  const { width, rowDepth, scale } = layout;
  const placements = [];
  layout.rows.forEach((row, r) => {
    const rowPitch = row.pitch ?? 1;
    const rowH = (row.height ?? rowPitch) * rowDepth - 1.2 * scale;
    const z = layout.keysZ0 + (layout.rowStarts[r] + rowPitch / 2) * rowDepth;
    let x = -width / 2;
    let index = 0;
    const labels = row.legends?.split(' ');
    row.widths.forEach((wu) => {
      const span = Math.abs(wu) * rowDepth;
      if (wu > 0) {
        placements.push({ cx: x + span / 2, z, kw: span - 1.3 * scale, rowH, label: labels?.[index], row: r });
        index++;
      }
      x += span;
    });
    if (row.cursorPad) {
      // The inverted T shares one row with the spacebar, or drops a little below it.
      const { at, drop = 0 } = row.cursorPad;
      const half = rowDepth * (1 + drop) / 2, left = at === undefined ? x : at * rowDepth - width / 2;
      for (const [col, line, label] of [[1, 0, '↑'], [0, 1, '←'], [1, 1, '↓'], [2, 1, '→']]) {
        placements.push({ cx: left + (col + 0.5) * rowDepth, z: z - rowDepth / 2 + (line + 0.5) * half,
          kw: rowDepth - 1.3 * scale, rowH: half - 1.2 * scale, label, row: r });
      }
    }
  });
  return placements;
}

function buildKeyField(layout, placements, finish, outline, surround = MAT.rim) {
  const group = new THREE.Group();
  const geometry = outline ? extrudeOutline(outline, layout.pan, 0.7)
    : roundedSlab(layout.width + 4, layout.depth + 4, layout.pan, 2, 0.7);
  group.add(new THREE.Mesh(geometry, surround), keycaps(layout, placements, finish));
  return group;
}

/**
 * The palm rest's edge up to the bottom row, either side of the cutout that
 * dropped cursor keys sit in. In field coordinates, up to the deck at `top`.
 */
function cursorSurround(layout, top) {
  const { at, drop } = layout.rows[layout.rows.length - 1].cursorPad;
  const group = new THREE.Group();
  const key = layout.rowDepth, x0 = -layout.width / 2;
  const z1 = layout.depth / 2 + 4, z0 = layout.depth / 2 - drop * key;
  for (const [a, b] of [[x0 - 4, x0 + at * key], [x0 + (at + 3) * key, layout.width / 2 + 4]]) {
    if (b - a > 5) group.add(new THREE.Mesh(deckBlock(a, b, z0, z1, layout.pan, top), MAT.case));
  }
  return group;
}

function buildTrackpoint(spec, tpSpec, layout) {
  const tp = makeComponent('trackpoint');
  tp.rotation.x = -Math.PI / 2;
  // A spec can give the spot in keys from the field's left edge (x) and the
  // row whose rear edge it sits on (row).
  const xUnits = tpSpec?.x != null ? tpSpec.x - layout.units / 2 : TRACKPOINT_X_UNITS;
  const row = tpSpec?.row ?? TRACKPOINT_ROW_LINE;
  tp.position.set(
    xUnits * layout.pitch * layout.scale,
    layout.plate + 2.2,
    layout.keysZ0 + layout.rowStarts[row] * layout.rowDepth,
  );
  if (tpSpec?.label) {
    // Listed with the features, but part of the keyboard: never hidden with them.
    tagFeature(tp, { ...featureMeta(spec, { id: 'trackpoint', ...tpSpec }), structural: true });
  }
  return tp;
}

/** Where the hinge axis crosses the lid's thickness, in the lid's own frame. */
function lidAxisZ(lid) {
  if (lid.hinge) return lid.thickness / 2 - (lid.hinge.height ?? 0);
  return lid.axisHeight == null ? 0 : lid.thickness / 2 - lid.axisHeight;
}

// Profile in lid-local (y,z): the barrel rolls about the pin, but its skin
// continues back into the bezel. Only the left 701 cover has a diagonal joint.
function hingeShoe(width, r, axisZ, faceZ, { shoulder, split }) {
  const root = new THREE.Group(), profile = new THREE.Shape();
  profile.moveTo(shoulder, faceZ - 1.4);
  profile.lineTo(shoulder, faceZ + 0.18);
  if (split) {
    profile.bezierCurveTo(shoulder - 4, faceZ + 0.25, r, axisZ - r * 0.68, r, axisZ);
  } else {
    profile.lineTo(r + 1, faceZ + 0.18);
    profile.quadraticCurveTo(r, faceZ + 0.18, r, faceZ + 1.5);
    profile.lineTo(r, axisZ);
  }
  profile.absarc(0, axisZ, r, 0, Math.PI * 1.5, false);
  profile.lineTo(0, faceZ - 1.4);
  profile.closePath();
  const pieces = split ? [[0, 0.5], [0.5, 1]] : [[0, 1]];
  for (const [a, b] of pieces) {
    const bevel = 0.32, joint = 0.3;
    const start = a * width + (a ? joint : 0), end = b * width - (b < 1 ? joint : 0);
    const geo = new THREE.ExtrudeGeometry(profile, { depth: end - start - 2 * bevel,
      bevelThickness: bevel, bevelSize: bevel, bevelSegments: 3, curveSegments: 12 });
    // Extrusion axis -> machine X; move the internal joint, not the two end faces.
    const pos = geo.attributes.position;
    for (let i = 0; i < pos.count; i++) {
      const y = pos.getX(i), z = pos.getY(i), along = pos.getZ(i) + bevel;
      const mix = along / (end - start);
      const shift = split ? THREE.MathUtils.clamp((axisZ - z + y * 0.3) / r, -1, 1) * width * 0.18 : 0;
      pos.setXYZ(i, start + along + shift * (a ? 1 - mix : mix), y, z);
    }
    geo.computeVertexNormals();
    root.add(new THREE.Mesh(geo, split ? MAT.hingeSkin : MAT.case));
  }
  return root;
}

function mouldedReveal(outerW, outerH, innerW, innerH, radius, depth, material) {
  const outer = roundedRectShape(outerW, outerH, radius).getPoints(5);
  const inner = roundedRectShape(innerW, innerH, radius * 0.65).getPoints(5);
  const pos = [], index = [];
  for (let i = 0; i < outer.length; i++) {
    pos.push(outer[i].x, outer[i].y, 0, inner[i].x, inner[i].y, -depth);
    if (i) { const j = i * 2; index.push(j - 2, j, j + 1, j - 2, j + 1, j - 1); }
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  geo.setIndex(index); geo.computeVertexNormals();
  return new THREE.Mesh(geo, material);
}

/**
 * Where a lid whose `hinge.recess` is set is cut back round the hinge axis:
 * across its width, clear of its rounded corners, except at the knuckles.
 * Returns x spans in the lid's frame, left to right.
 */
function hingeRecessSpans(lid) {
  const edge = lid.width / 2 - (lid.cornerRadius ?? 5) - 2;
  const spans = [];
  let x = -edge;
  (lid.knuckles?.spans ?? [])
    .map(([a, b]) => [a - lid.width / 2, b - lid.width / 2])
    .sort((p, q) => p[0] - q[0])
    .forEach(([a, b]) => {
      if (a > x) spans.push([x, Math.min(a, edge)]);
      x = Math.max(x, b);
    });
  if (x < edge) spans.push([x, edge]);
  return spans.filter(([a, b]) => b - a > 1);
}

// A side elevation, swept across X. The 700C's upper and lower housings
// have complementary mitres; only the upper piece can turn with the display.
function crossSection(points, x0, x1) {
  const shape = new THREE.Shape(points.map(([y, z]) => new THREE.Vector2(y, z)));
  return sweepX(shape, x0, x1);
}

/** Extrudes a profile drawn in the (y, z) plane across X from x0 to x1. */
function sweepX(shape, x0, x1, material = MAT.case, bevel = 0) {
  const geo = new THREE.ExtrudeGeometry(shape, { depth: x1 - x0 - 2 * bevel, bevelEnabled: bevel > 0,
    bevelThickness: bevel, bevelSize: bevel, bevelSegments: 2, curveSegments: 20 });
  geo.rotateX(Math.PI / 2); geo.rotateZ(Math.PI / 2); geo.translate(x0 + bevel, 0, 0);
  return new THREE.Mesh(geo, material);
}

/**
 * The hinge end of a display, in the lid's (y, z) frame: the full thickness
 * from `top` down to the axis at (axisY, axisZ), finished as a half-round
 * about the axis so that it rolls on the deck as the display turns. About an
 * axis nearer the bezel, the round runs out in a slope up to the back, which
 * clears the deck to 140 degrees. `inset` shrinks the outline for a bevel to
 * grow back. With `face`, the round carries on until it meets that plane.
 */
function hingeEndProfile(t, axisY, axisZ, top, inset = 0, face = t / 2) {
  const r = t / 2 - axisZ - inset;
  const back = -t / 2 + inset, front = Math.min(face - inset, axisZ + r);
  const end = Math.asin(Math.min(1, (front - axisZ) / r));
  const s = new THREE.Shape();
  s.moveTo(top - inset, back);
  if (axisZ > 0.01) {
    const lean = THREE.MathUtils.degToRad(50);
    const y = axisY - r * Math.cos(lean), z = axisZ - r * Math.sin(lean);
    s.lineTo(y + (z - back) * Math.tan(lean), back);
    s.lineTo(y, z);
    s.absarc(axisY, axisZ, r, Math.PI + lean, end, true);
  } else {
    s.lineTo(axisY, back);
    s.absarc(axisY, axisZ, r, Math.PI * 1.5, end, true);
  }
  s.lineTo(top - inset, front);
  s.closePath();
  return s;
}

function mitredHousing(lid, a, b, fixed) {
  const { mitre, inset } = lid.hinge;
  const { run, height } = mitre, t = lid.thickness;
  const end = inset + lid.panelInset;
  // Coordinates are easiest to fit closed: forward from the rear, up from
  // the base's deck. Fixed pieces are placed at the deck by the caller.
  const profile = fixed ? [[0.4, 0], [0.4, height + 0.8], [run - 0.5, 0]]
    : [[0.6, t - 0.12], [end + 0.8, t - 0.12], [end + 0.8, 0.85], [run, 0.85], [0.6, height + 1]];
  const points = profile.map(([d, y]) => fixed ? [y, d] : [d - end, t / 2 - y]);
  return crossSection(points, a - lid.width / 2, b - lid.width / 2);
}

/**
 * roundedRectShape with rectangular notches cut up into its bottom edge, each
 * [from, to, depth] in the shape's x and measured in from that edge.
 */
function notchedRectShape(w, h, r, notches, cx = 0, cy = 0) {
  const x0 = cx - w / 2;
  const x1 = cx + w / 2;
  const y0 = cy - h / 2;
  const y1 = cy + h / 2;
  const rad = Math.min(r, w / 2, h / 2);
  const s = new THREE.Shape();
  s.moveTo(x0 + rad, y0);
  [...notches].sort((p, q) => p[0] - q[0]).forEach(([a, b, depth]) => {
    s.lineTo(a, y0);
    s.lineTo(a, y0 + depth);
    s.lineTo(b, y0 + depth);
    s.lineTo(b, y0);
  });
  s.lineTo(x1 - rad, y0);
  s.quadraticCurveTo(x1, y0, x1, y0 + rad);
  s.lineTo(x1, y1 - rad);
  s.quadraticCurveTo(x1, y1, x1 - rad, y1);
  s.lineTo(x0 + rad, y1);
  s.quadraticCurveTo(x0, y1, x0, y1 - rad);
  s.lineTo(x0, y0 + rad);
  s.quadraticCurveTo(x0, y0, x0 + rad, y0);
  return s;
}

/** roundedSlab with notches in the edge at shape y = -depth / 2, as notchedRectShape. */
function notchedSlab(width, depth, height, radius, bevel, notches) {
  const b = Math.min(bevel, height / 3);
  // Inset by the bevel, which then grows the outline back out to size.
  const shape = notchedRectShape(width - 2 * b, depth - 2 * b, Math.max(radius - b, 0.5),
    notches.map(([x0, x1, d]) => [x0 - b, x1 + b, d]));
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

// On the L40 the whole side, from the round hinge end to the cap at the
// free end, is one moulding. Its deeper front half closes round the sloping keys.
function steppedLidRim(lid, from, grade) {
  const g = new THREE.Group();
  const { width: w, height: h, thickness: t, panelInset, skirt } = lid;
  const half = t / 2, face = half - skirt.depth, wall = skirt.wall;
  const tip = half + (h - from) * grade, knee = from + skirt.stepRun, radius = 3;
  const span = (shape, a, b) => {
    const geo = new THREE.ExtrudeGeometry(shape, { depth: b - a, bevelEnabled: false, curveSegments: 12 });
    geo.rotateX(Math.PI / 2); geo.rotateZ(Math.PI / 2);
    geo.translate(a, -panelInset, 0);
    g.add(new THREE.Mesh(geo, MAT.case));
  };
  // Profile coordinates: along the lid from the pivot, then out towards the user.
  const side = new THREE.Shape();
  side.moveTo(0, -half); side.lineTo(h - radius, -half);
  side.quadraticCurveTo(h, -half, h, -half + radius);
  side.lineTo(h, tip - radius); side.quadraticCurveTo(h, tip, h - radius, tip);
  side.lineTo(knee, half + (knee - from) * grade);
  side.lineTo(from, face + 0.8); side.lineTo(panelInset, face + 0.8); side.lineTo(0, half);
  side.absarc(0, 0, half, Math.PI / 2, 3 * Math.PI / 2, false);
  side.closePath();
  span(side, -w / 2, -w / 2 + wall);
  span(side, w / 2 - wall, w / 2);

  const brow = new THREE.Shape(), lower = h - skirt.topWall;
  brow.moveTo(lower, face - 0.2); brow.lineTo(h, face - 0.2);
  brow.lineTo(h, tip - radius); brow.quadraticCurveTo(h, tip, h - radius, tip);
  brow.lineTo(lower + 3, tip - skirt.topWall * grade);
  brow.quadraticCurveTo(lower, tip - 2, lower, face + 1); brow.closePath();
  span(brow, -w / 2 + wall, w / 2 - wall);
  const cap = makeComponent('round-button', { radius: 4.6, material: 'caseSoft' });
  cap.rotation.y = Math.PI / 2; cap.scale.z = 0.45;
  cap.position.set(w / 2, h - panelInset - 10, -half + 11);
  g.add(cap);
  return g;
}

/**
 * The display's hinge end where it turns on plain knuckles. With a raised
 * panel (`rise`), the display still comes down to the deck everywhere except
 * round the base's `lid.blocks`, or only at its knuckles where it has none, as
 * on the L40. Without one, the whole lower edge is rounded about the axis.
 * Either way the end rolls on the deck instead of standing on it as a separate
 * barrel, and each knuckle beside a block or on a plain edge is a fitted cover.
 *
 * With `lid.barrels` the arms are themselves the hinge covers, as on the PS/2
 * Notes: flush with the bezel, then swelling into a plain round barrel.
 */
function addHingeEnds(group, lid, spans, { w, t, rise, axisZ, bevel, top = t / 2 - axisZ + 1 }) {
  if (rise > 0) {
    const edge = 0.6;
    const arms = lid.blocks ? lidArmSpans(lid)
      : spans.map(([a, b]) => [a < 0.2 * w ? 0 : a, b > 0.8 * w ? w : b]);
    arms.forEach(([a, b]) => {
      const profile = lid.barrels ? hingeEndProfile(t, -rise, axisZ, 1.2, edge, t / 2 - (lid.skirt?.depth ?? 0))
        : hingeEndProfile(t, -rise, axisZ, top, edge);
      const arm = sweepX(profile, a - w / 2, b - w / 2, MAT.case, edge);
      arm.name = 'hinge-arm';
      group.add(arm);
    });
    if (!lid.blocks) return;
    if (!lid.penFrame) {
      const gap = lid.barrels ? hingeGap(lid) : 0;
      lid.blocks.forEach(([a, b, bank]) => group.add(notchCove(lid, a - gap - w / 2, b + gap - w / 2, axisZ,
        bank ? lid.notchRadius : lid.postNotchRadius)));
    }
    if (lid.barrels) return;
  } else {
    const end = sweepX(hingeEndProfile(t, 0, axisZ, top, bevel / 2), -w / 2, w / 2, MAT.case, bevel / 2);
    end.name = 'hinge-end';
    group.add(end);
  }
  const capTop = lid.skirt ? top : Math.min(top + 5, lid.bezel.bottom - rise - 3);
  spans.forEach(([a, b]) => {
    const x0 = Math.max(a, 1) - w / 2, x1 = Math.min(b, w - 1) - w / 2;
    // A dark joint, then the cover a hair prouder inside it.
    group.add(sweepX(hingeEndProfile(t + 0.12, -rise, axisZ, capTop), x0, x1, MAT.recess));
    const cap = sweepX(hingeEndProfile(t + 0.3, -rise, axisZ, capTop - 0.6), x0 + 0.5, x1 - 0.5);
    cap.name = 'hinge-cap';
    group.add(cap);
  });
}

/**
 * The upper edge of a notch, behind the axis: hollowed about it so that the
 * back of the display follows the base's block round, with no slot to see through.
 */
function notchCove(lid, x0, x1, axisZ, r = lid.notchRadius) {
  const { panelInset: rise, thickness: t } = lid;
  const sweep = Math.asin(Math.min(0.97, (axisZ + t / 2) / r));
  const s = new THREE.Shape();
  s.moveTo(1.5, -t / 2);
  s.lineTo(1.5, axisZ);
  s.lineTo(r - rise, axisZ);
  s.absarc(-rise, axisZ, r, 0, -sweep, true);
  s.lineTo(r * Math.cos(sweep) - rise, -t / 2);
  s.closePath();
  const cove = sweepX(s, x0, x1);
  cove.name = 'notch-cove';
  return cove;
}

/** Working clearance beside the base's blocks: a barrel turns closer than a square-ended arm. */
const hingeGap = (lid) => (lid.barrels ? 0.2 : 0.5);

/** Where the display reaches the deck: its width less the base's blocks, with working clearance. */
function lidArmSpans(lid) {
  const gap = hingeGap(lid), spans = [];
  let x = 0;
  [...lid.blocks, [lid.width + gap, lid.width + gap]].forEach(([a, b]) => {
    if (a - gap - x > 2) spans.push([x, a - gap]);
    x = b + gap;
  });
  return spans;
}

/**
 * The lid, built in its own frame: the hinge edge at y = 0, the back at
 * z = -t/2 and the face that meets the base at z = +t/2. A `skirt` stands
 * proud of the bezel round the top and sides, so the bezel lies `skirt.depth`
 * below that face; `knuckles` replace the full-width barrel with knuckles at
 * the given spans (mm from the left edge as seen from the front), and a
 * `hinge.recess` cuts the hinge end back to that radius round the axis
 * between them, so that a rail on the base can stand above the lid's face.
 */
function buildLid(spec, featureNodes, slopedRim) {
  const lid = spec.lid;
  const group = new THREE.Group();
  const w = lid.width;
  // Notched for the base's console and posts; arms beside those reach the axis.
  const rise = lid.panelInset ?? 0;
  const h = lid.height - rise;
  const t = lid.thickness;
  const r = lid.cornerRadius ?? 5;
  const bevel = 1.2;
  const skirt = lid.skirt;
  const skirtDepth = skirt?.depth ?? 0;
  const sideWall = slopedRim ? skirt.wall : 0;
  const shellWidth = w - 2 * sideWall;
  const faceZ = t / 2 - skirtDepth;
  // A back shell carrying a bezel frame, so the panel sits below the bezel.
  const frameDepth = Math.min(2, (t - skirtDepth) / 4);
  const axisZ = lidAxisZ(lid);
  const inset = lid.hinge?.inset ?? 0;

  // The recess takes notches out of the hinge end, as far up as the recess
  // reaches along the face; profile pieces then fill each notch back in
  // outside the recess radius.
  const recess = lid.hinge?.recess;
  const recessSpans = recess ? hingeRecessSpans(lid) : [];
  const reach = recess ? Math.sqrt(recess ** 2 - (axisZ - faceZ) ** 2) : 0;
  const notches = recessSpans.map(([a, b]) => [a, b, reach]);

  // Authored flat then stood up so the hinge edge sits at local y = 0.
  const slabDepth = t - skirtDepth - frameDepth;
  const geo = notches.length
    ? notchedSlab(w, h, slabDepth, r, bevel, notches)
    : roundedSlab(shellWidth, h, slabDepth, r, bevel);
  geo.rotateX(Math.PI / 2);
  geo.translate(0, h / 2, -t / 2);
  group.add(new THREE.Mesh(geo, MAT.case));

  if (lid.knuckles) {
    // Knuckles turn about the hinge axis; between them the hinge edge is open.
    // A span may give its own radius as a third value.
    const plain = [];
    lid.knuckles.spans.forEach(([a, b, radius], index) => {
      if (sideWall) { a = Math.max(a, sideWall); b = Math.min(b, w - sideWall); }
      if (lid.hinge?.mitre) {
        const heel = mitredHousing(lid, a, b, false);
        heel.name = `lid-heel-${index}`;
        group.add(heel);
        return;
      }
      const kr = radius ?? lid.knuckles.radius ?? t / 2;
      const cover = lid.knuckles.covers?.[index];
      if (cover) {
        const shoe = hingeShoe(b - a, kr, axisZ, faceZ, cover);
        shoe.position.set(a - w / 2, -rise, 0);
        shoe.name = `hinge-cover-${index}`;
        group.add(shoe);
        return;
      }
      plain.push([a, b]);
    });
    if (plain.length || lid.blocks) addHingeEnds(group, lid, plain, { w, t, rise, axisZ, bevel });
    if (lid.hinge?.mitre) {
      // The back skin returns over the sloping face of the fixed rail. The
      // rear windows stay exposed when shut; open, there is no slot of sky.
      const start = lid.hinge.mitre.returnFromRear - (inset + rise);
      const [left, right] = lid.knuckles.spans;
      const lip = crossSection([[start, -t / 2 + 0.10], [0.7, -t / 2 + 0.10],
        [0.7, -t / 2 + 0.54], [start, -t / 2 + 0.54]], left[1] - w / 2, right[0] - w / 2);
      lip.name = 'back-lip';
      group.add(lip);
    }
  } else {
    // The bottom edge is rounded about the hinge axis, so the open lid meets
    // the deck rather than floating a half-thickness above it.
    const barrel = new THREE.Mesh(
      new THREE.CylinderGeometry(t / 2, t / 2, w - 2 * r, 24),
      MAT.case,
    );
    barrel.rotation.z = Math.PI / 2;
    group.add(barrel);
  }

  // A hinge set in from the rear edge leaves the back to reach over the gap,
  // chamfered underneath so that it swings clear of the base.
  if (inset > 0 && !lid.hinge.mitre) {
    // Shape x is local -z and shape y is local y, extruded across the width.
    const s = new THREE.Shape();
    s.moveTo(-faceZ, 0);
    s.lineTo(t / 2, 0);
    s.lineTo(t / 2, -inset);
    s.lineTo(t / 2 - (t - skirtDepth) * 0.55, -inset);
    s.closePath();
    // Runs between the corners except where a recess piece takes its place;
    // the pieces reach a bevel's width past their notches, so it stops there.
    let x = -w / 2 + r;
    [...recessSpans, [w / 2 - r + bevel, w / 2 - r]].forEach(([a, b]) => {
      if (a - bevel - x > 0.01) {
        const wedge = new THREE.ExtrudeGeometry(s, { depth: a - bevel - x, bevelEnabled: false });
        wedge.rotateY(Math.PI / 2);
        wedge.translate(x, 0, 0);
        group.add(new THREE.Mesh(wedge, MAT.case));
      }
      x = b + bevel;
    });
  }

  if (recess) {
    // The hinge end across a notch: the full thickness, and the wedge behind
    // the axis, less everything within `recess` of the axis. Shape x is local
    // -z and shape y local y, as for the wedge. Each piece fills its notch and
    // the slab's bevels round it, so its back runs flush into the slab's; on
    // the face it stays a hair behind the bezel frame, which overlaps it.
    const face = -faceZ + 0.05;
    const meet = Math.sqrt(recess ** 2 - (axisZ + face) ** 2);
    const s = new THREE.Shape();
    s.moveTo(t / 2, -inset);
    s.lineTo(t / 2, reach + bevel);
    s.lineTo(face, reach + bevel);
    s.lineTo(face, meet);
    s.absarc(-axisZ, 0, recess, Math.atan2(meet, axisZ + face),
      Math.atan2(-inset, Math.sqrt(recess ** 2 - inset ** 2)), true);
    s.closePath();
    recessSpans.forEach(([a, b]) => {
      const piece = new THREE.ExtrudeGeometry(s, { depth: b - a + 2 * bevel, bevelEnabled: false, curveSegments: 24 });
      piece.rotateY(Math.PI / 2);
      piece.translate(a - bevel, 0, 0);
      group.add(new THREE.Mesh(piece, MAT.case));
    });
  }

  if (slopedRim) {
    group.add(steppedLidRim(lid, slopedRim.from, slopedRim.grade));
  } else if (skirt) {
    const wall = skirt.wall ?? 3;
    // A cut lowers one side's wall by `depth` for `length` up from the hinge.
    const cuts = skirt.cuts ?? [];
    const y0 = Math.max(0, ...cuts.map((c) => c.length));
    const ri = Math.max(r - wall, 0.5);
    const u = new THREE.Shape();
    u.moveTo(-w / 2, y0);
    u.lineTo(-w / 2, h - r);
    u.quadraticCurveTo(-w / 2, h, -w / 2 + r, h);
    u.lineTo(w / 2 - r, h);
    u.quadraticCurveTo(w / 2, h, w / 2, h - r);
    u.lineTo(w / 2, y0);
    u.lineTo(w / 2 - wall, y0);
    u.lineTo(w / 2 - wall, h - wall - ri);
    u.quadraticCurveTo(w / 2 - wall, h - wall, w / 2 - wall - ri, h - wall);
    u.lineTo(-w / 2 + wall + ri, h - wall);
    u.quadraticCurveTo(-w / 2 + wall, h - wall, -w / 2 + wall, h - wall - ri);
    u.lineTo(-w / 2 + wall, y0);
    u.closePath();
    const walls = new THREE.ExtrudeGeometry(u, { depth: skirtDepth, bevelEnabled: false, curveSegments: 8 });
    walls.translate(0, 0, faceZ);
    group.add(new THREE.Mesh(walls, MAT.case));
    ['left', 'right'].forEach((side) => {
      const cut = cuts.find((c) => c.side === side);
      const len = cut?.length ?? 0;
      [[0, len, skirtDepth - (cut?.depth ?? 0)], [len, y0, skirtDepth]].forEach(([from, to, depth]) => {
        if (to - from <= 0 || depth <= 0) return;
        const seg = new THREE.Mesh(new THREE.BoxGeometry(wall, to - from, depth), MAT.case);
        seg.position.set((side === 'left' ? -1 : 1) * (w / 2 - wall / 2), (from + to) / 2, faceZ + depth / 2);
        group.add(seg);
      });
    });
  }

  const bezel = lid.bezel ?? { left: 22, right: 22, top: 16, bottom: 28 };
  const sw = w - bezel.left - bezel.right;
  const sh = lid.height - bezel.top - bezel.bottom;
  // Seen from the front, a wider left border moves the screen to the right.
  const cx = (bezel.left - bezel.right) / 2;
  const cy = h - bezel.top - sh / 2;

  const frameRadius = Math.max(r - bevel, 0.5);
  const frameShape = notches.length
    ? notchedRectShape(w - 2 * bevel, h - 2 * bevel, frameRadius,
      notches.map(([a, b, d]) => [a, b, d - bevel]), 0, h / 2)
    : roundedRectShape(shellWidth - 2 * bevel, h - 2 * bevel, frameRadius, 0, h / 2);
  const lip = lid.apertureLip ?? [2, 2];
  frameShape.holes.push(roundedRectShape(sw + 2 * lip[0], sh + 2 * lip[1], 2, cx, cy));
  const frame = new THREE.ExtrudeGeometry(frameShape, { depth: frameDepth, bevelEnabled: false, curveSegments: 8 });
  frame.translate(0, 0, faceZ - frameDepth);
  group.add(new THREE.Mesh(frame, MAT.case));

  // A dark margin, then the panel, both below the bezel face.
  const margin = new THREE.Mesh(new THREE.PlaneGeometry(sw + 2 * lip[0], sh + 2 * lip[1]), MAT.rim);
  margin.position.set(cx, cy, faceZ - frameDepth + 0.05);
  group.add(margin);
  const reveal = mouldedReveal(sw + 2 * lip[0], sh + 2 * lip[1], sw + 0.8, sh + 0.8, 2, frameDepth - 0.25, MAT.caseSoft);
  reveal.position.set(cx, cy, faceZ);
  group.add(reveal);

  // The machine pages show unlit LCDs, with a broad reflection rather than a backlight.
  const glass = new THREE.PlaneGeometry(sw, sh, 16, 12);
  const tint = new THREE.Color(spec.exterior?.palette?.glass ?? lid.screen?.glass ?? '#302f30');
  const colors = [], uv = glass.attributes.uv;
  for (let i = 0; i < uv.count; i++) {
    const u = uv.getX(i), v = uv.getY(i);
    const lift = Math.exp(-(((u - 0.22 + (1 - v) * 0.25) / 0.56) ** 2 + ((v - 1.08) / 0.8) ** 2));
    const n = 0.62 + v * 0.22 + lift * 1.05;
    colors.push(tint.r * n, tint.g * n, tint.b * (n + lift * 0.08));
  }
  glass.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3));
  const screen = new THREE.Mesh(glass, MAT.screen);
  screen.position.set(cx, cy, faceZ - frameDepth + 0.4);
  group.add(screen);

  if (lid.cornerCaps) {
    for (const [x, y] of lid.cornerCaps) {
      const seat = new THREE.Mesh(new THREE.CircleGeometry(2.1, 20), MAT.recess);
      seat.position.set(x - w / 2, y, faceZ + 0.1);
      const plug = new THREE.Mesh(new THREE.SphereGeometry(1.65, 16, 8), MAT.caseSoft);
      plug.scale.z = 0.28;
      seat.add(plug);
      group.add(seat);
    }
  }
  (lid.features ?? []).forEach((f) => {
    const c = makeComponent(f.type, f.options ?? {});
    if (f.face === 'top') {
      // On the top edge, facing up while the lid is open.
      c.position.set(-w / 2 + f.u * w, h, -t / 2 + f.v * t);
      orient(c, [1, 0, 0], [0, 0, -1]);
    } else if (f.face === 'back') {
      c.rotation.y = Math.PI;
      c.position.set((0.5 - f.u) * w, f.v * h, -t / 2 - 0.05);
    } else {
      c.position.set(-w / 2 + f.u * w, f.v * h, faceZ + 0.05);
    }
    if (f.turn) c.rotateZ(THREE.MathUtils.degToRad(f.turn));
    tagFeature(c, featureMeta(spec, f));
    group.add(c);
    featureNodes.push(c);
  });

  if (!rise) return group;
  const mount = new THREE.Group();
  group.position.y = rise;
  return mount.add(group);
}

function buildInternalPart(part) {
  const [w, h, d] = part.size;
  const g = new THREE.Group();
  const slab = (width, depth, height, radius, mat, x, y, z) => {
    const mesh = new THREE.Mesh(roundedSlab(width, depth, height, radius, Math.min(0.7, height / 3)), mat);
    mesh.position.set(x, y, z);
    g.add(mesh);
  };
  const metalLid = part.form === 'hdd' || part.form === 'diskette';
  const cage = part.form === 'card-cage';
  const bodyHeight = cage ? 0.8 : metalLid ? h - 1 : h;
  const geo = part.outline
    ? extrudeOutline(part.outline.map(([u, v]) => [(u - 0.5) * w, (v - 0.5) * d]), h, 0.18)
    : roundedSlab(w, d, bodyHeight, part.cornerRadius ?? 1.5, Math.min(0.8, bodyHeight / 3));
  // A part without a stated finish is casework, such as a connector door.
  const body = new THREE.Mesh(geo, metalLid ? MAT.rim : MAT[part.material] ?? MAT.case);
  body.position.y = -h / 2;
  g.add(body);
  if (cage) {
    // PC Cards slide along X. Leave the mouth open through the full depth
    // of the cage rather than drawing slots on a solid metal block.
    slab(w, d, 0.8, 1, MAT.drive, 0, h / 2 - 0.8, 0);
    for (const side of [-1, 1]) slab(w, 1.4, h - 1.6, 0.4, MAT.rim, 0, -h / 2 + 0.8, side * (d / 2 - 0.7));
    if (part.slots === 2) slab(w, d, 0.6, 1, MAT.drive, 0, -0.3, 0);
  }
  if (metalLid) {
    slab(w - 1, d - 1, 1, 2, MAT.drive, 0, h / 2 - 1, 0);
    if (part.form === 'hdd') {
      const cover = new THREE.Mesh(new THREE.CylinderGeometry(d * 0.30, d * 0.31, 0.45, 32), MAT.drive);
      cover.position.set(0, h / 2 + 0.2, 0);
      g.add(cover);
    }
    for (const x of [-1, 1]) for (const z of [-1, 1]) {
      const screw = new THREE.Mesh(new THREE.CylinderGeometry(1.4, 1.4, 0.3, 8), MAT.rim);
      screw.position.set(x * (w / 2 - 4), h / 2 + 0.1, z * (d / 2 - 4));
      g.add(screw);
    }
  }
  if (part.form === 'speaker') {
    const cone = new THREE.Mesh(new THREE.ConeGeometry(Math.min(w, d) * 0.42, 0.7, 28), MAT.recess);
    cone.position.y = h / 2;
    g.add(cone);
  }
  for (const [u, v, width, depth] of part.packages ?? []) {
    slab(width, depth, 1.2, 0.6, MAT.rim, (u - 0.5) * w, h / 2, (v - 0.5) * d);
  }
  for (const [u, v, width, depth] of part.sockets ?? []) {
    const shape = roundedRectShape(width, depth, 0.7);
    shape.holes.push(roundedRectShape(width - 2, depth - 2, 0.3));
    const socket = new THREE.Mesh(new THREE.ExtrudeGeometry(shape, { depth: 2.3, bevelEnabled: false }), MAT.rim);
    socket.rotation.x = -Math.PI / 2;
    socket.position.set((u - 0.5) * w, h / 2, (v - 0.5) * d);
    g.add(socket);
  }
  g.position.set(...part.at);
  return g;
}

function partMeta(p, defaults) {
  return {
    id: p.id ?? defaults.id,
    name: p.name ?? p.label ?? defaults.name,
    order: p.order ?? defaults.order,
    section: p.section,
    fru: p.fru,
    explode: p.explode ?? [0, 1, 0],
    distance: p.distance ?? defaults.distance ?? 80,
    note: p.note,
  };
}

/**
 * The base: a solid lower body, with the deck built up around the keyboard
 * well. The well is open toward the front or sides wherever the keyboard
 * reaches that edge. Returns the deck behind the well (`rear`) and in front
 * of it (`front`, the palm rest) separately, so a spec can make them parts.
 * Without a well (wellDepth 0) the base is a flat-topped tray, and the
 * keyboard and any shelf stand on it, as on the 701.
 */
function buildBase(dim, chassis, well, buttonWell) {
  const W = dim.w / 2;
  const D = dim.d / 2;
  const r = chassis.cornerRadius ?? 6;
  const body = new THREE.Group();
  if (!(well.depth > 0)) {
    const slab = new THREE.Mesh(roundedSlab(dim.w, dim.d, dim.h, r, chassis.bevel ?? 1.5), MAT.case);
    slab.name = 'base-body';
    body.add(slab);
    return { body, rear: null, front: null, floor: dim.h };
  }
  const drop = well.dropAt;
  const floor = dim.h - well.depth - (drop ? drop(D) : 0);
  const slab = new THREE.Mesh(roundedSlab(dim.w, dim.d, floor, r, chassis.bevel ?? 1.5), MAT.case);
  slab.name = 'base-body';
  body.add(slab);

  const openLeft = well.x0 <= -W;
  const openRight = well.x1 >= W;
  const openFront = well.z1 >= D;
  const z0 = Math.max(well.z0, -D + r);
  const rear = new THREE.Mesh(deckBlock(-W, W, -D, z0, floor, dim.h, { rl: r, rr: r }), MAT.case);
  let front = null;
  if (!openFront) {
    front = new THREE.Group();
    const block = (a, b, corners) => front.add(new THREE.Mesh(
      deckBlock(a, b, well.z1, D, floor, dim.h, corners, drop), MAT.caseSoft));
    if (buttonWell) {
      // The palm rest's shallow central scoop in the 760EL page photograph.
      const half = buttonWell.width / 2;
      const flat = half - buttonWell.shoulder;
      const y = dim.h, low = y - buttonWell.drop;
      block(-W, -half, { fl: r });
      block(half, W, { fr: r });
      const profile = new THREE.Shape();
      profile.moveTo(-half, floor);
      profile.lineTo(half, floor);
      profile.lineTo(half, y);
      profile.bezierCurveTo((half + flat) / 2, y, (half + flat) / 2, low, flat, low);
      profile.lineTo(-flat, low);
      profile.bezierCurveTo(-(half + flat) / 2, low, -(half + flat) / 2, y, -half, y);
      profile.closePath();
      const centre = new THREE.ExtrudeGeometry(profile, { depth: D - well.z1, bevelEnabled: false });
      centre.translate(0, 0, well.z1);
      front.add(new THREE.Mesh(centre, MAT.caseSoft));
    } else if (well.pocket) {
      const p = well.pocket, radius = p.depth * 0.46;
      front.add(new THREE.Mesh(deckBlock(-W, W, well.z1, D, floor, dim.h, { fl: r, fr: r }, drop, p), MAT.caseSoft));
      const w = p.width - p.shoulder * 2, d = p.depth - 4;
      const sides = mouldedReveal(p.width, p.depth, w, d, radius, p.drop, MAT.caseSoft);
      sides.rotation.x = -Math.PI / 2; sides.position.set(p.x, dim.h, p.z);
      const bed = new THREE.Mesh(new THREE.ShapeGeometry(roundedRectShape(w, d, radius * 0.65)), MAT.caseSoft);
      bed.position.z = -p.drop;
      sides.add(bed); front.add(sides);
    } else {
      block(-W, W, { fl: r, fr: r });
    }
  }
  const sideEnd = openFront ? D : well.z1;
  if (!openLeft) {
    body.add(new THREE.Mesh(
      deckBlock(-W, well.x0, z0, sideEnd, floor, dim.h, openFront ? { fl: r } : {}, drop), MAT.case));
  }
  if (!openRight) {
    body.add(new THREE.Mesh(
      deckBlock(well.x1, W, z0, sideEnd, floor, dim.h, openFront ? { fr: r } : {}, drop), MAT.case));
  }
  return { body, rear, front, floor };
}

/**
 * A shelf standing on the base behind the keyboard, like the 701's keyboard
 * shelf: a panel whose front edge steps round the deployed keyboard's rear
 * row, with a rail along the hinge that breaks where the lid's knuckles turn.
 * With `overKeys` the panel stands that far above the key tops (`keyTop`),
 * carried by the rail, so that the stowing keyboard slides under it.
 * `fieldZ` is the key field's centre. Returns the group and the rail's flat
 * front face above the panel, where 'hinge-bar' features sit.
 */
function buildShelf(dim, layout, fieldZ, shelf, lid, keyTop) {
  const group = new THREE.Group();
  const top = dim.h;
  const half = dim.w / 2 - (shelf.inset ?? 3);
  const gap = shelf.gap ?? 1.5;
  const thickness = shelf.thickness ?? 1.5;
  const rearZ = -dim.d / 2;
  const rail = shelf.rail ?? {};
  const railHeight = rail.height ?? 10;
  const railFront = rearZ + (rail.depth ?? 18);
  const round = Math.min(rail.radius ?? 3, railHeight / 2);
  const rearRound = Math.min(rail.rearRadius ?? 0, railHeight / 2, railFront - rearZ - round);
  const raised = shelf.overKeys != null;
  const panelY = raised ? keyTop + shelf.overKeys : top;

  // The keyboard's rear edge less a clearance. Where it steps, the deeper side
  // gives way so that the corners clear too.
  const front = plateRearEdge(layout, -half, half).map(([a, b, z]) => [a, b, z + fieldZ - gap]);
  for (let i = 0; i + 1 < front.length; i++) {
    const shift = front[i][2] > front[i + 1][2] ? -gap : gap;
    front[i][1] += shift;
    front[i + 1][0] += shift;
  }

  // On the base the panel runs under the rail; raised, it starts at the rail's
  // front. Either way it stops short of the knuckles.
  const knuckles = lid.knuckles;
  const gaps = (knuckles?.spans ?? [])
    .map(([a, b, radius]) => [
      -lid.width / 2 + a - 1,
      -lid.width / 2 + b + 1,
      radius ?? knuckles.radius ?? lid.thickness / 2,
    ])
    .sort((p, q) => p[0] - q[0]);
  const axisZ = rearZ + (lid.hinge?.inset ?? lid.hingeOffset ?? 8);
  const back = raised ? railFront : rearZ;
  const rear = [];
  let x = -half;
  gaps.forEach(([a, b, radius]) => {
    if (a > x) rear.push([x, a, back]);
    rear.push([Math.max(a, x), Math.min(b, half), Math.max(back, axisZ + radius + 0.5)]);
    x = Math.min(b, half);
  });
  if (x < half) rear.push([x, half, back]);
  const panel = new THREE.Mesh(extrudeOutline(bandOutline(rear, front), thickness, 0.5), MAT.caseSoft);
  panel.position.y = panelY;
  group.add(panel);
  if (shelf.insert) {
    const outline = (border) => {
      const edge = half - shelf.insert.side - border;
      const step = front.map(([a, b, z]) => [Math.max(a, -edge), Math.min(b, edge), z - 1.2 - border])
        .filter(([a, b]) => b > a);
      return bandOutline([[-edge, edge, rearZ + shelf.insert.fromRear + border]], step)
        .map(([u, v]) => new THREE.Vector2(u, -v));
    };
    const groove = new THREE.Shape(outline(0));
    groove.holes.push(new THREE.Path(outline(0.75)));
    const trim = new THREE.Mesh(new THREE.ShapeGeometry(groove), MAT.rim);
    trim.rotation.x = -Math.PI / 2; trim.position.y = panelY + thickness + 0.08;
    group.add(trim);
  }

  // The rail's profile, with its front top edge rounded and optionally its
  // rear one. Shape x is world -Z and shape y the height above the base.
  const profile = new THREE.Shape();
  profile.moveTo(-rearZ, 0);
  profile.lineTo(-railFront, 0);
  profile.lineTo(-railFront, railHeight - round);
  profile.absarc(-railFront + round, railHeight - round, round, Math.PI, Math.PI / 2, true);
  if (rearRound > 0) {
    profile.lineTo(-rearZ - rearRound, railHeight);
    profile.absarc(-rearZ - rearRound, railHeight - rearRound, rearRound, Math.PI / 2, 0, true);
  } else {
    profile.lineTo(-rearZ, railHeight);
  }
  profile.closePath();

  let spans = [];
  let from = -half;
  [...gaps, [half, half]].forEach(([a, b]) => {
    const to = Math.min(a, half);
    if (to - from > 1) spans.push([from, to]);
    from = Math.max(from, b);
  });
  if (lid.hinge?.recess) {
    // A rail standing above the lid's face must keep within its recess.
    spans = spans.flatMap(([a, b]) => hingeRecessSpans(lid)
      .map(([c, d]) => [Math.max(a, c + 1), Math.min(b, d - 1)])
      .filter(([c, d]) => d - c > 1));
  }
  spans.forEach(([a, b]) => {
    const segment = new THREE.ExtrudeGeometry(profile, { depth: b - a, bevelEnabled: false, curveSegments: 8 });
    segment.rotateY(Math.PI / 2);
    segment.translate(a, top, 0);
    group.add(new THREE.Mesh(segment, MAT.case));
  });

  return { group, railFace: { z: railFront, y0: panelY + thickness, y1: top + railHeight - round } };
}

function buildPenDisplay(spec, nodes) {
  const lid = spec.lid, w = lid.width, h = lid.height, t = lid.thickness;
  const carrier = new THREE.Group();
  const pivot = new THREE.Group();
  const pinY = (h + (lid.panelInset ?? 0)) / 2;
  pivot.position.y = pinY;
  const panel = buildLid({ ...spec, lid: { ...lid, width: w - 16, blocks: null, knuckles: { spans: [] },
    bezel: { ...lid.bezel, left: lid.bezel.left - 8, right: lid.bezel.right - 8 } } }, nodes);
  panel.position.y = -pinY;
  pivot.add(panel);
  carrier.add(pivot);
  for (const sign of [-1, 1]) {
    const arm = new THREE.Mesh(new THREE.BoxGeometry(7.5, pinY + 6, t * 0.82), MAT.caseSoft);
    arm.position.set(sign * (w / 2 - 4), pinY / 2, 0);
    const pin = new THREE.Mesh(new THREE.CylinderGeometry(5, 5, 9, 16), MAT.rim);
    pin.rotation.z = Math.PI / 2;
    pin.position.set(arm.position.x, pinY, 0);
    carrier.add(arm, pin);
  }
  if (lid.blocks) {
    // The frame's feet stop short of the panel, which turns over between its arms.
    const feet = new THREE.Group();
    addHingeEnds(feet, lid, [], { w, t, rise: lid.panelInset, axisZ: 0, top: -0.8 });
    feet.position.y = lid.panelInset;
    carrier.add(feet);
  }
  return { carrier, pivot };
}

// Keep the first layer fixed. Compute every offset from the assembled pose so
// scrubbing the slider or switching modes can never accumulate displacement.
function layerSpread(layers, travel) {
  const heights = layers.map((node) => node.position.y);
  return (fraction) => {
    const step = travel * THREE.MathUtils.clamp(fraction, 0, 1) / (layers.length - 1);
    layers.forEach((node, i) => { node.position.y = heights[i] + step * i; });
  };
}

/** A case wall: the rounded outline less an inner one, from y0 up to y1. */
function caseWall(w, d, radius, wall, y0, y1, material = MAT.case) {
  const ring = roundedRectShape(w, d, radius);
  ring.holes.push(roundedRectShape(w - 2 * wall, d - 2 * wall, Math.max(0.6, radius - wall)));
  const mesh = new THREE.Mesh(new THREE.ExtrudeGeometry(ring, { depth: y1 - y0, bevelEnabled: false }), material);
  mesh.rotation.x = -Math.PI / 2;
  mesh.position.y = y0;
  return mesh;
}

/** World-space bounds of the visible meshes under the given nodes. */
function visibleBounds(nodes) {
  const box = new THREE.Box3();
  const piece = new THREE.Box3();
  nodes.forEach((node) => node.traverseVisible((mesh) => {
    if (!mesh.isMesh) return;
    const shape = mesh.isInstancedMesh ? mesh : mesh.geometry;
    if (!shape.boundingBox) shape.computeBoundingBox();
    box.union(piece.copy(shape.boundingBox).applyMatrix4(mesh.matrixWorld));
  }));
  return box;
}

/**
 * Lifts for an exploded stack listed top first, along the stack's axis. The
 * `anchor` tier holds still; each tier above rises to clear the one below it
 * by `gap`, and each tier listed after the anchor drops clear of the one above
 * it, as a drawing shows a part fitted from underneath. Every tier moves at
 * least `gap` more than its neighbour nearer the anchor. A span is a tier's
 * extent along the axis, or null when it has nothing to show.
 */
function stackLifts(spans, anchor, gap) {
  const lifts = spans.map(() => 0);
  for (let k = anchor - 1; k >= 0; k--) {
    const below = spans[k + 1], here = spans[k];
    const clear = below && here ? below.max + lifts[k + 1] + gap - here.min : 0;
    lifts[k] = Math.max(lifts[k + 1] + gap, clear);
  }
  for (let k = anchor + 1; k < spans.length; k++) {
    const above = spans[k - 1], here = spans[k];
    const clear = above && here ? above.min + lifts[k - 1] - gap - here.max : 0;
    lifts[k] = Math.min(lifts[k - 1] - gap, clear);
  }
  return lifts;
}

/** A box's extent along a direction, or null for an empty box. */
function spanAlong(box, axis) {
  if (box.isEmpty()) return null;
  let min = Infinity, max = -Infinity;
  for (const x of [box.min.x, box.max.x]) for (const y of [box.min.y, box.max.y]) for (const z of [box.min.z, box.max.z]) {
    const d = x * axis.x + y * axis.y + z * axis.z;
    min = Math.min(min, d); max = Math.max(max, d);
  }
  return { min, max };
}

/**
 * Moves tiers of nodes apart along `axis` (top first, as the drawing lists
 * them), the anchor tier holding still. Measured once, from the pose of the
 * first call, so scrubbing can never accumulate displacement.
 */
function explodeStack(root, tiers, tierNodes, anchor, axis, gap) {
  let stack = null;
  return (fraction) => {
    if (!stack) {
      root.updateMatrixWorld(true);
      const nodes = tiers.map((ids) => ids.flatMap((id) => tierNodes[id]));
      stack = { nodes, origin: nodes.map((group) => group.map((node) => node.position.clone())),
        lifts: stackLifts(nodes.map((group) => spanAlong(visibleBounds(group), axis)), anchor, gap) };
    }
    const f = THREE.MathUtils.clamp(fraction, 0, 1);
    stack.nodes.forEach((group, k) => group.forEach((node, i) => {
      node.position.copy(stack.origin[k][i]).addScaledVector(axis, stack.lifts[k] * f);
    }));
  };
}

function buildSlate(spec) {
  const { width: w, depth: d, height: h, cornerRadius: r } = spec.chassis;
  const s = spec.slate, root = new THREE.Group(), featureNodes = [];
  const bottom = new THREE.Mesh(roundedSlab(w - 1, d - 1, h * 0.50, r, 2.6), MAT.caseSoft);
  const top = new THREE.Mesh(roundedSlab(w, d, h * 0.50, r, 2.3), MAT.case);
  top.position.y = h / 2;
  const lower = tagFeature(new THREE.Group(), { id: 'base-cover', name: 'Lower housing' });
  const upper = tagFeature(new THREE.Group(), { id: 'upper-cover', name: 'Upper housing' });
  const display = tagFeature(new THREE.Group(), { id: 'display', name: 'Display assembly' });
  root.add(lower, upper, display);
  lower.add(bottom); upper.add(top);
  const sw = s.screen.diagonalIn * 25.4 * 0.8, sd = sw * 0.75;
  if (s.faceInset) {
    const { width, depth, z } = s.faceInset;
    const outline = roundedRectShape(width, depth, 3);
    outline.holes.push(roundedRectShape(width - 1.4, depth - 1.4, 2.5));
    const seam = new THREE.Mesh(new THREE.ShapeGeometry(outline), MAT.rim);
    seam.rotation.x = -Math.PI / 2;
    seam.position.set(0, h + 0.12, z);
    upper.add(seam);
  }
  const frame = new THREE.Mesh(roundedSlab(sw + 6, sd + 6, 1.4, 2), MAT.rim);
  frame.position.set(s.screenX, h - 0.6, s.screenZ);
  const glass = new THREE.PlaneGeometry(sw, sd);
  const tint = new THREE.Color(s.screen.glass);
  glass.setAttribute('color', new THREE.Float32BufferAttribute(
    [1.35, 0.92, 0.9, 0.64].flatMap((n) => tint.clone().multiplyScalar(n).toArray()), 3));
  const panel = new THREE.Mesh(glass, MAT.screen);
  panel.rotation.x = -Math.PI / 2;
  panel.position.set(s.screenX, h + 0.85, s.screenZ);
  display.add(frame, panel);
  for (const f of spec.features) {
    const item = makeComponent(f.type, f.options ?? {});
    placeOnFace(item, f.face, f.u, f.v, { w, d, h });
    if (f.turn) item.rotateZ(THREE.MathUtils.degToRad(f.turn));
    const owner = f.face === 'top' || (f.face !== 'bottom' && f.v >= 0.5) ? upper : lower;
    owner.add(tagFeature(item, featureMeta(spec, f)));
    featureNodes.push(item);
  }
  root.position.y = -h / 2;
  const spread = layerSpread([lower, upper, display], d * 0.75);
  return { root, spec, featureNodes, disposeFinish() {},
    setCutaway(on, fraction = 0) { spread(on ? fraction : 0); },
    setFeaturesVisible(visible) { featureNodes.forEach((node) => { node.visible = visible; }); } };
}

/**
 * The exploded stack's tiers, top first. A spec gives the order of its
 * parts-list drawing; anything it leaves out takes its usual place: the
 * display, keyboard and deck panels on top, the case above the internal
 * parts (grouped by assembled height, highest first) and the bottom cover
 * underneath, holding still.
 */
function explodeTiers(order, nodes, internalParts, deck) {
  const present = (id) => Boolean(nodes[id]);
  const tiers = (order ?? []).map((ids) => ids.filter(present)).filter((ids) => ids.length);
  const listed = new Set(tiers.flat());
  const missing = (ids) => ids.filter((id) => present(id) && !listed.has(id));
  const inside = [];
  internalParts.filter((p) => !listed.has(p.id))
    .sort((a, b) => b.object.position.y - a.object.position.y)
    .forEach((p) => {
      const tier = inside[inside.length - 1];
      if (tier && Math.abs(tier.y - p.object.position.y) <= 6) tier.ids.push(p.id);
      else inside.push({ y: p.object.position.y, ids: [p.id] });
    });
  const head = missing(deck).map((id) => [id]);
  const insideAt = tiers.findIndex((ids) => ids.some((id) => internalParts.some((p) => p.id === id)));
  const body = [...tiers];
  const caseTier = missing(['base-cover']).map((id) => [id]);
  body.splice(insideAt < 0 ? body.length : insideAt, 0, ...caseTier);
  const bottom = body.findIndex((ids) => ids.includes('bottom-cover'));
  body.splice(bottom < 0 ? body.length : bottom, 0, ...inside.map((t) => t.ids));
  return [...head, ...body, ...missing(['bottom-cover']).map((id) => [id])];
}

// Separate cased accessory resting on the desk, not an internal bay or FRU.
function externalFloppy({ width, depth, height, gap }) {
  const g = new THREE.Group();
  const lower = new THREE.Mesh(roundedSlab(width - 0.7, depth - 0.7, 3, 2), MAT.rim);
  const upper = new THREE.Mesh(roundedSlab(width, depth, height - 3.6, 2.4), MAT.case);
  upper.position.y = 3.6;
  const drive = makeComponent('diskette', { width: width - 7, height: 12, thumbCut: true });
  drive.position.set(0, height / 2, depth / 2);
  const badge = makeComponent('badge', { width: 15, angle: 23, dark: true, oval: true });
  badge.rotation.x = -Math.PI / 2;
  badge.position.set(width * 0.32, height, depth * 0.39);
  const plug = new THREE.Mesh(new THREE.BoxGeometry(gap + 1, 3.4, 14), MAT.rim);
  plug.position.set(-(width + gap) / 2, height * 0.55, -depth * 0.39);
  return g.add(lower, upper, drive, badge, plug);
}

/**
 * A machine made of blocks rather than a base and lid: the P70 luggable and
 * the docks. Each block is a part. `box` gives its width, height and depth
 * and `at` the centre of its underside; `corners` rounds chosen plan corners
 * (rl, rr, fl, fr) and `radius` all four; a `profile` of [z, y] points is a
 * side elevation swept across the block's width (faces still use the box);
 * a `keyboard` block carries a key field of the named tooling. Features name
 * the block whose faces carry them. Exploded, the blocks and the interior's
 * parts separate along its `axis`, the direction its parts-list drawing
 * shows as up, in the drawing's order, its `anchor` holding still.
 */
function buildUnit(spec) {
  const root = new THREE.Group(), parts = [], featureNodes = [];
  const register = (obj, meta) => {
    obj.userData.partId = meta.id;
    obj.userData.meta = meta;
    parts.push({ id: meta.id, object: obj, meta });
    return obj;
  };
  const blocks = new Map();
  const finishes = [];
  const footprint = new THREE.Box2();
  for (const block of spec.unit.blocks) {
    const [w, h, d] = block.box;
    const group = new THREE.Group();
    const material = MAT[block.material ?? 'case'];
    if (block.keyboard) {
      const { rows, units } = keyTooling(block.keyboard.keys);
      const layout = keyboardLayout({ rows, units, width: block.keyboard.width, profile: block.keyboard.profile });
      const keys = keyPlacements(layout);
      const finish = keyFinish(layout, keys, spec.unit.palette);
      finishes.push(finish);
      group.add(new THREE.Mesh(roundedSlab(w, d, h, block.radius ?? 4, 1.5), material));
      const field = buildKeyField(layout, keys, finish, null, MAT.rim);
      field.position.set(0, h - layout.pan + 0.4, block.keyboard.forward ?? 0);
      group.add(field);
    } else if (block.profile) {
      group.add(sweepX(new THREE.Shape(block.profile.map(([z, y]) => new THREE.Vector2(y, z))), -w / 2, w / 2, material));
    } else if (block.corners) {
      group.add(new THREE.Mesh(deckBlock(-w / 2, w / 2, -d / 2, d / 2, 0, h, block.corners), material));
    } else {
      group.add(new THREE.Mesh(roundedSlab(w, d, h, block.radius ?? 4, block.bevel ?? 1.5), material));
    }
    group.position.set(...block.at);
    footprint.expandByPoint(new THREE.Vector2(block.at[0] - w / 2, block.at[2] - d / 2));
    footprint.expandByPoint(new THREE.Vector2(block.at[0] + w / 2, block.at[2] + d / 2));
    blocks.set(block.id, { group, w, h, d });
    root.add(register(group, { id: block.id, name: block.name, fru: block.fru, callout: block.index,
      view: block.index == null ? undefined : 'Catalog', section: block.section ?? spec.interior?.section }));
  }
  for (const f of spec.features ?? []) {
    const block = blocks.get(f.block);
    if (!block) throw new Error(`Feature ${f.id} names an unknown block`);
    const c = makeComponent(f.type, f.options ?? {});
    placeOnFace(c, f.face, f.u, f.v, { w: block.w, d: block.d, h: block.h });
    if (f.turn) c.rotateZ(THREE.MathUtils.degToRad(f.turn));
    // Out of the face, for a feature set on a raised panel.
    if (f.lift) c.translateZ(f.lift);
    block.group.add(tagFeature(c, featureMeta(spec, f)));
    featureNodes.push(c);
  }

  const interior = spec.interior;
  const internal = new THREE.Group();
  internal.visible = false;
  root.add(internal);
  const internalParts = (interior?.parts ?? []).map((part) => {
    const meta = { ...partMeta(part, { distance: 80 }), section: part.section ?? interior.section,
      callout: part.index, view: part.index ? 'Catalog' : undefined };
    const object = register(buildInternalPart(part), meta);
    internal.add(object);
    return { id: meta.id, object, meta };
  });

  // Centre the whole footprint, keyboard included, for the shadow and framing.
  const centre = footprint.getCenter(new THREE.Vector2()), size = footprint.getSize(new THREE.Vector2());
  const height = Math.max(...spec.unit.blocks.map((b) => b.at[1] + b.box[1]));
  root.position.set(-centre.x, -height / 2, -centre.y);
  spec.chassis = { ...spec.chassis, width: size.x, depth: size.y };

  const tierNodes = {};
  parts.forEach((p) => { tierNodes[p.id] = [p.object]; });
  const listed = (interior?.tiers ?? []).map((ids) => ids.filter((id) => tierNodes[id])).filter((ids) => ids.length);
  const missing = parts.map((p) => p.id).filter((id) => !listed.flat().includes(id)).map((id) => [id]);
  const tiers = [...listed, ...missing];
  const anchor = tiers.findIndex((ids) => ids.includes(interior?.anchor));
  const axis = new THREE.Vector3(...(interior?.axis ?? [0, 1, 0]));
  const spread = explodeStack(root, tiers, tierNodes, anchor < 0 ? tiers.length - 1 : anchor, axis,
    Math.max(10, Math.min(size.x, size.y) * 0.09));
  let exploded = false;
  const colours = new Map();
  for (const [key, color] of Object.entries(spec.unit.palette ?? {})) {
    if (!MAT[key]?.isMaterial) continue;
    const material = MAT[key].clone();
    material.color.set(color);
    colours.set(MAT[key], material);
  }
  if (colours.size) root.traverse((node) => {
    if (colours.has(node.material)) node.material = colours.get(node.material);
  });
  return {
    root, spec, parts, internalParts, featureNodes, dimensions: { w: size.x, d: size.y, h: height },
    setCutaway(on, fraction = 0) {
      internal.visible = on;
      if (on || exploded) spread(on ? fraction : 0);
      exploded = on;
    },
    disposeFinish() {
      finishes.forEach((finish) => { finish.map.dispose(); finish.dispose(); });
      colours.forEach((material) => material.dispose());
    },
    setFeaturesVisible(visible) { featureNodes.forEach((node) => { node.visible = visible; }); },
  };
}

export function buildMachine(source, configuration) {
  const spec = resolveConfiguration(source, configuration);
  if (spec.slate) return buildSlate(spec);
  if (spec.unit) return buildUnit(spec);
  const root = new THREE.Group();
  const chassis = spec.chassis;
  const dim = { w: chassis.width, d: chassis.depth, h: chassis.height };
  const parts = [];

  const register = (obj, meta) => {
    obj.userData.partId = meta.id;
    obj.userData.meta = meta;
    parts.push({ id: meta.id, object: obj, meta });
    return obj;
  };

  const base = new THREE.Group();
  root.add(base);
  const featureNodes = [];

  // --- keyboard layout and the well it sits in ----------------------------
  const deck = spec.deck ?? {};
  const kbSpec = deck.keyboard ?? {};
  const layout = keyboardLayout(kbSpec);
  const keys = keyPlacements(layout);
  const palette = spec.exterior?.palette ?? spec.palette;
  const finish = keyFinish(layout, keys, palette);
  const mechanisms = spec.mechanisms ?? [];
  const butterfly = mechanisms.find((m) => m.type === 'butterfly');
  const autoTilt = mechanisms.find((m) => m.type === 'auto-tilt');

  const palmDepth = deck.palmrestDepth ?? 60;
  // Front edge of the key field, lip included; the plate overhangs it by 2 mm.
  const kbFrontZ = dim.d / 2 - palmDepth - (deck.keyboardGap ?? 4);
  const margin = deck.wellMargin ?? 2;
  const well = {
    x0: -layout.width / 2 - 2 - margin,
    x1: layout.width / 2 + 2 + margin,
    z0: kbFrontZ - layout.depth - 2 - margin,
    z1: kbFrontZ + 2 + margin,
    depth: Math.min(chassis.wellDepth ?? 11, dim.h - 6),
  };
  const keyAngle = THREE.MathUtils.degToRad(chassis.keyboardSlope ?? 0);
  const grade = Math.tan(keyAngle);
  if (grade) well.dropAt = (z) => Math.max(0, z - well.z0) * grade;
  const pocket = spec.exterior?.buttonPocket;
  if (pocket) {
    const clicks = spec.features.find((f) => f.id === 'clicks');
    well.pocket = { ...pocket, x: (clicks.u - 0.5) * dim.w,
      z: (clicks.v - 0.5) * dim.d + (pocket.forward ?? 0) };
  }
  const keyboardDrop = deck.keyboardDrop ?? 6;

  const buttonWell = deck.palmrest?.buttonWell;
  const { body, rear, front, floor } = buildBase(dim, chassis, well, buttonWell);
  const shell = new THREE.Group();
  shell.add(body);
  if (spec.lid.hinge?.mitre) {
    for (const [i, [a, b]] of spec.lid.knuckles.spans.entries()) {
      const shoulder = mitredHousing(spec.lid, a, b, true);
      shoulder.name = `base-shoulder-${i}`;
      shoulder.position.set(0, dim.h, -dim.d / 2);
      shell.add(shoulder);
    }
  }
  // Corner posts, and a console without lamps of its own (a bank draws its own).
  (spec.lid.blocks ?? []).filter(([, , bank]) => !bank).forEach(([a, b]) => {
    const block = makeComponent('hinge-block', { width: b - a, profile: spec.lid.postProfile ?? spec.lid.blockProfile });
    block.name = 'hinge-block';
    block.position.set((a + b - spec.lid.width) / 2, dim.h, -dim.d / 2 + spec.lid.hingeOffset);
    orient(block, [1, 0, 0], [0, 0, -1]);
    shell.add(block);
  });
  base.add(register(shell, {
    id: 'base-cover',
    name: chassis.label ?? 'Base cover',
    order: 9999,
    fixed: true,
  }));

  // The deck behind the keyboard belongs to the base unless the spec makes it
  // a removable part, as the 760's top cover is. On a base without a well, the
  // part is a shelf standing on it, as the 701's keyboard shelf is.
  let rearDeck = null;
  let railFace = null;
  if (deck.topCover) {
    rearDeck = new THREE.Group();
    if (deck.topCover.shelf) {
      const keyTop = dim.h - keyboardDrop + layout.plate + KEY_HEIGHT;
      const shelf = buildShelf(dim, layout, kbFrontZ - layout.depth / 2, deck.topCover.shelf, spec.lid, keyTop);
      rearDeck.add(shelf.group);
      railFace = shelf.railFace;
    } else if (rear) {
      rearDeck.add(rear);
    }
    base.add(register(rearDeck, partMeta(deck.topCover, { id: 'top-cover', name: 'Top cover', distance: 120 })));
  } else if (rear) {
    shell.add(rear);
  }

  // --- keyboard unit ------------------------------------------------------
  const kbUnit = new THREE.Group();
  base.add(kbUnit);
  // Keys sit in the well so the closed lid clears them. The auto-tilt
  // mechanism raises the rear about the unit's front edge: the key field's,
  // or the palm rest's top edge when the palm rest is part of the keyboard unit.
  const palmInUnit = Boolean(front && deck.palmrest?.parent === 'keyboard');
  const pivotZ = palmInUnit ? dim.d / 2 : kbFrontZ;
  const keyboardY = dim.h - keyboardDrop - (well.dropAt?.(kbFrontZ) ?? 0);
  const pivotY = palmInUnit ? dim.h : keyboardY;
  const kbPivot = new THREE.Group();
  kbPivot.position.set(0, pivotY, pivotZ);
  kbPivot.rotation.x = keyAngle;
  kbUnit.add(kbPivot);

  const kbGroup = new THREE.Group();
  kbGroup.position.set(0, keyboardY - pivotY, kbFrontZ - pivotZ - layout.depth / 2);
  kbPivot.add(kbGroup);

  let kbHalves = null;
  const split = butterfly ? butterflySplit(layout, butterfly.split) : null;
  if (butterfly) {
    kbHalves = {};
    ['left', 'right'].forEach((side) => {
      const holder = buildKeyField(layout, keys.filter((p) => split.sideAt(p.cx, p.z) === side),
        finish, split.outlines[side]);
      holder.name = `trackwrite-${side}`;
      kbGroup.add(holder);
      kbHalves[side] = holder;
    });
  } else {
    kbGroup.add(buildKeyField(layout, keys, finish, null, MAT[kbSpec.surround]));
  }

  if (layout.rows[layout.rows.length - 1].cursorPad?.drop) kbGroup.add(cursorSurround(layout, keyboardDrop));

  const tpSpec = kbSpec.trackpoint;
  if (tpSpec !== false) {
    const tp = buildTrackpoint(spec, tpSpec, layout);
    (kbHalves ? kbHalves[tpSpec?.side ?? split.sideAt(tp.position.x, tp.position.z)] : kbGroup).add(tp);
  }

  register(kbUnit, partMeta(kbSpec, { id: 'keyboard-unit', name: 'Keyboard unit', order: 1070, distance: 90 }));

  // The palm rest is the deck in front of the well. As a part it can belong to
  // the keyboard unit (the 760's comes out and tilts with it) or to the base.
  let palmNode = null;
  if (front) {
    if (deck.palmrest) {
      palmNode = new THREE.Group();
      palmNode.add(front);
      // Under the pivot, offset back so its base-space geometry stays put.
      if (palmInUnit) palmNode.position.set(0, -pivotY, -pivotZ);
      (palmInUnit ? kbPivot : base)
        .add(register(palmNode, partMeta(deck.palmrest, { id: 'palm-rest', name: 'Palm rest', distance: 80 })));
    } else {
      shell.add(front);
    }
  }

  let risers = null;
  let riserGap = 0;
  let riserRise = 0;
  if (autoTilt) {
    // Risers stand on the well floor under the plate's rear corners and grow
    // to meet it as the lid opens and the keyboard tilts.
    const riserZ = kbFrontZ - layout.depth + 3;
    riserGap = well.depth - keyboardDrop;
    riserRise = autoTilt.riserHeight
      ?? (pivotZ - riserZ) * Math.sin(THREE.MathUtils.degToRad(autoTilt.maxTilt ?? 6));
    const height = riserGap + riserRise;
    risers = new THREE.Group();
    [-1, 1].forEach((sign) => {
      const r = new THREE.Mesh(new THREE.BoxGeometry(autoTilt.riserWidth ?? 10, height, 6), MAT.caseSoft);
      r.position.set(sign * (layout.width / 2 - (autoTilt.riserInset ?? 30)), height / 2, 0);
      risers.add(r);
    });
    risers.position.set(0, floor, riserZ);
    kbUnit.add(risers);
    if (autoTilt.risers?.label) {
      tagFeature(risers, {
        ...featureMeta(spec, { id: 'keyboard-risers', ...autoTilt.risers }),
        structural: true,
      });
    }
  }

  // --- internal FRUs ------------------------------------------------------
  const layoutParts = spec.interior?.parts ?? spec.parts ?? [];
  const internal = new THREE.Group();
  root.add(internal);
  internal.visible = !spec.interior?.parts;
  const internalParts = layoutParts.map((part) => {
    const meta = { ...partMeta(part, { distance: 80 }), section: part.section ?? spec.interior?.section,
      callout: part.index, view: part.index ? 'Catalog' : undefined };
    const object = register(buildInternalPart(part), meta);
    internal.add(object);
    return { id: meta.id, object, meta };
  });
  // The intact base is solid. Exploded, it opens at a parting line into the
  // bottom cover, which keeps each FRU in its assembled place, and the upper
  // case, whose walls replace the solid body under the deck.
  let tub = null, walls = null;
  const solid = shell.getObjectByName('base-body');
  if (internalParts.length && solid) {
    const radius = chassis.cornerRadius ?? 6;
    const parting = Math.max(3, Math.min(dim.h * 0.4, floor - 1));
    tub = new THREE.Group();
    tub.add(new THREE.Mesh(roundedSlab(dim.w, dim.d, 1.2, radius), MAT.caseSoft));
    tub.add(caseWall(dim.w, dim.d, radius, 1.6, 1.2, parting));
    tub.visible = false;
    root.add(register(tub, { id: 'bottom-cover', name: 'Bottom cover' }));
    walls = caseWall(dim.w, dim.d, radius, 1.6, parting, floor);
    walls.visible = false;
    shell.add(walls);
  }

  // --- features -----------------------------------------------------------
  const chassisFeatures = new THREE.Group();
  base.add(chassisFeatures);
  const floppy = spec.exterior?.externalFloppy;
  if (floppy) {
    const drive = externalFloppy(floppy);
    drive.position.set(dim.w / 2 + floppy.gap + floppy.width / 2, 0, (dim.d - floppy.depth) / 2);
    chassisFeatures.add(tagFeature(drive, featureMeta(spec, { id: 'external-floppy', label: 'External diskette drive', placement: 'photo' })));
    featureNodes.push(drive);
  }
  (spec.features ?? []).forEach((f) => {
    const c = makeComponent(f.type, f.options ?? {});
    let parent = chassisFeatures;
    if (f.face === 'keyboard') {
      placeOnKeyboard(c, f.u, f.v, layout);
      parent = kbHalves ? kbHalves[split.sideAt(c.position.x, c.position.z)] : kbGroup;
    } else if (f.face === 'shelf' && railFace) {
      placeOnFace(c, 'top', f.u, f.v, { ...dim, h: railFace.y0 });
      parent = rearDeck;
    } else if (f.face === 'hinge-bar' && railFace) {
      c.position.set(-dim.w / 2 + f.u * dim.w, railFace.y0 + f.v * (railFace.y1 - railFace.y0), railFace.z);
      parent = rearDeck;
    } else {
      placeOnFace(c, f.face, f.u, f.v, dim);
      if (well.pocket && f.id === 'clicks') c.position.y -= well.pocket.drop;
      // A feature on a removable deck panel travels with it.
      if (f.face === 'top' && palmNode && c.position.z > well.z1) {
        parent = palmNode;
        if (buttonWell && Math.abs(c.position.x) <= buttonWell.width / 2 - buttonWell.shoulder) {
          c.position.y -= buttonWell.drop;
        }
      }
      if (f.face === 'top' && rearDeck && c.position.z < well.z0) parent = rearDeck;
    }
    // So does one on a removable part, such as a drive's bezel.
    const owner = f.part && parts.find((p) => p.id === f.part);
    if (owner) {
      c.position.sub(owner.object.position);
      parent = owner.object;
    }
    tagFeature(c, featureMeta(spec, f));
    parent.add(c);
    featureNodes.push(c);
  });

  // --- lid ----------------------------------------------------------------
  const lidSpec = spec.lid;
  const hingePivot = new THREE.Group();
  if (lidSpec.hinge) {
    // An axis `height` above the deck and `inset` from the rear edge, with the
    // lid's frame shifted so that the axis lands on the pivot.
    hingePivot.position.set(0, dim.h + (lidSpec.hinge.height ?? 0), -dim.d / 2 + (lidSpec.hinge.inset ?? 0));
  } else {
    // Closed, the lid must land on top of the base, so the axis sits half a lid
    // thickness above the deck less however far it recesses.
    hingePivot.position.set(
      0,
      dim.h + (lidSpec.axisHeight ?? lidSpec.thickness / 2) - (lidSpec.hingeDrop ?? 0),
      -dim.d / 2 + (lidSpec.hingeOffset ?? 8),
    );
  }
  base.add(hingePivot);

  const penDisplay = lidSpec.penFrame && buildPenDisplay(spec, featureNodes);
  const slopedRim = lidSpec.skirt?.stepRun && { from: well.z0 - hingePivot.position.z, grade };
  const lid = penDisplay ? penDisplay.carrier : buildLid(spec, featureNodes, slopedRim);
  lid.position.z = -lidAxisZ(lidSpec);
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

  if (spec.exteriorOnly) parts.forEach((p) => { delete p.meta.order; });

  // --- exploded view ----------------------------------------------------------
  // Tiers stack top first, in the order of the machine page's parts-list
  // drawing (`interior.tiers`), each lifted to clear the one below. Move the
  // hinge pivot, not the rotating lid. Where no internal layout is documented,
  // the case, keyboard and display separate.
  const roleId = (node) => node && parts.find((p) => p.object === node)?.id;
  const deckIds = [roleId(lid), roleId(kbUnit), roleId(rearDeck), palmInUnit ? null : roleId(palmNode)];
  const tierNodes = { 'base-cover': [shell, chassisFeatures] };
  [[hingePivot], [kbUnit], [rearDeck], [palmNode]].forEach((nodes, i) => {
    if (deckIds[i]) tierNodes[deckIds[i]] = nodes;
  });
  if (tub) tierNodes['bottom-cover'] = [tub];
  internalParts.forEach((p) => { tierNodes[p.id] = [p.object]; });
  const tiers = explodeTiers(spec.interior?.tiers, tierNodes, internalParts, deckIds.filter(Boolean));
  // In the exploded view the case above the bottom cover is the upper case.
  const assemblies = { ...(tub ? { 'base-cover': { name: 'Upper case' } } : {}), ...spec.interior?.assemblies };
  // The bottom cover, or the solid case without one, holds still.
  const fixed = tiers.findIndex((ids) => ids.includes(tub ? 'bottom-cover' : 'base-cover'));
  const spread = explodeStack(root, tiers, tierNodes, fixed < 0 ? tiers.length - 1 : fixed,
    new THREE.Vector3(0, 1, 0), Math.max(10, dim.d * 0.09));
  let exploded = false;
  let lidBeforeExplode = null;
  const savedMeta = new Map();

  function showExploded(on) {
    if (tub) {
      solid.visible = !on;
      walls.visible = on;
      tub.visible = on;
      internal.visible = on || !spec.interior?.parts;
    }
    for (const [id, meta] of Object.entries(assemblies)) {
      const node = parts.find((p) => p.id === id)?.object;
      if (!node) continue;
      if (on && !savedMeta.has(node)) {
        savedMeta.set(node, node.userData.meta);
        node.userData.meta = { ...node.userData.meta, name: meta.name ?? node.userData.meta.name,
          fru: meta.fru, callout: meta.index, view: meta.index == null ? undefined : 'Catalog',
          section: meta.index == null ? node.userData.meta.section : spec.interior?.section };
      } else if (!on && savedMeta.has(node)) {
        node.userData.meta = savedMeta.get(node);
        savedMeta.delete(node);
      }
    }
  }

  // The hinge's travel; a spec can stop the lid short of the slider's 140.
  const maxLidAngle = lidSpec.maxAngle ?? 140;
  const clampLid = (deg) => Math.min(Math.max(deg, 0), maxLidAngle);
  let lidAngle = clampLid(lidSpec.defaultAngle ?? 105);

  function applyLid() {
    hingePivot.rotation.x = THREE.MathUtils.degToRad(90 - lidAngle);
    const openT = smoothstep((lidAngle - 5) / 55);
    if (autoTilt) {
      kbPivot.rotation.x = THREE.MathUtils.degToRad(autoTilt.maxTilt ?? 6) * openT;
      if (risers) risers.scale.y = (riserGap + riserRise * openT) / (riserGap + riserRise);
    }
    if (kbHalves) {
      // IBM US5543787A, figs. 2A-C, 3A-E: the left guide is straight.
      // Only the right guide turns toward the typist after the steps clear.
      const progress = ([from, to]) => smoothstep((lidAngle - from) / (to - from));
      const dx = butterfly.stowOffset * (1 - progress(butterfly.spreadAngles));
      kbHalves.left.position.x = dx;
      kbHalves.right.position.set(-dx, 0, -butterfly.stowSlide * (1 - progress(butterfly.slideAngles)));
    }
  }

  applyLid();

  const colours = new Map();
  for (const [key, color] of Object.entries(palette ?? {})) {
    if (!MAT[key]) continue;
    const material = MAT[key].clone();
    material.color.set(color);
    colours.set(MAT[key], material);
  }
  if (colours.size) root.traverse((node) => {
    if (colours.has(node.material)) node.material = colours.get(node.material);
  });
  return {
    root,
    spec,
    parts,
    internalParts,
    setCutaway(on, fraction = 0) {
      if (on && lidBeforeExplode == null) {
        lidBeforeExplode = lidAngle;
        if (penDisplay) penDisplay.pivot.rotation.x = 0;
        lidAngle = 0; applyLid();
        showExploded(true);
        exploded = true;
      } else if (!on && lidBeforeExplode != null) {
        spread(0);
        showExploded(false);
        lidAngle = lidBeforeExplode; lidBeforeExplode = null; applyLid();
        exploded = false;
        return;
      }
      if (exploded) spread(on ? fraction : 0);
    },
    featureNodes,
    dimensions: dim,
    maxLidAngle,
    disposeFinish() {
      finish.map.dispose(); finish.dispose();
      colours.forEach((material) => material.dispose());
    },
    setPenMode(on) {
      if (!penDisplay) return;
      penDisplay.pivot.rotation.x = on ? Math.PI : 0;
      lidAngle = on ? 0 : clampLid(lidSpec.defaultAngle ?? 105);
      applyLid();
    },
    setLidAngle(deg) {
      if (penDisplay) penDisplay.pivot.rotation.x = 0;
      lidAngle = clampLid(deg); applyLid();
    },
    getLidAngle() { return lidAngle; },
    setFeaturesVisible(visible) {
      featureNodes.forEach((node) => { node.visible = visible; });
    },
  };
}
