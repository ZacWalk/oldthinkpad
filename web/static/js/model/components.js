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
  case: new THREE.MeshStandardMaterial({ color: 0x26282a, roughness: 0.61 }),
  caseSoft: new THREE.MeshStandardMaterial({ color: 0x303235, roughness: 0.76 }),
  hingeSkin: new THREE.MeshStandardMaterial({ color: 0x323337, roughness: 0.39 }),
  windowGlass: new THREE.MeshStandardMaterial({ color: 0x35433e, roughness: 0.23 }),
  recess: new THREE.MeshStandardMaterial({ color: 0x08080a, roughness: 0.95 }),
  rim: new THREE.MeshStandardMaterial({ color: 0x121214, roughness: 0.7 }),
  metal: new THREE.MeshStandardMaterial({ color: 0x9298a0, roughness: 0.34, metalness: 0.85 }),
  key: new THREE.MeshStandardMaterial({ color: 0x202023, roughness: 0.82 }),
  red: new THREE.MeshStandardMaterial({ color: 0xbe1622, roughness: 0.45 }),
  stick: new THREE.MeshStandardMaterial({ color: 0xb01725, roughness: 0.94 }),
  blue: new THREE.MeshStandardMaterial({ color: 0x547899, roughness: 0.6 }),
  legend: new THREE.MeshStandardMaterial({ color: 0xd8d8d2, roughness: 0.7 }),
  ball: new THREE.MeshStandardMaterial({ color: 0x85888a, roughness: 0.5 }),
  screen: new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.30 }),
  led: new THREE.MeshStandardMaterial({ color: 0x364336, roughness: 0.34 }),
  lcdStrip: new THREE.MeshStandardMaterial({ color: 0x868779, roughness: 0.4 }),
  palmTrim: new THREE.MeshStandardMaterial({ color: 0x373639, roughness: 0.88 }),
  board: new THREE.MeshStandardMaterial({ color: 0x1d4d33, roughness: 0.72 }),
  drive: new THREE.MeshStandardMaterial({ color: 0x8b9099, roughness: 0.42, metalness: 0.6 }),
  battery: new THREE.MeshStandardMaterial({ color: 0x2b2b30, roughness: 0.72 }),
  ghost: new THREE.MeshStandardMaterial({
    color: 0x4b7fb5, roughness: 0.6, transparent: true, opacity: 0.35,
  }),
};

export function roundedRectShape(w, h, r, cx = 0, cy = 0) {
  const x = cx - w / 2;
  const y = cy - h / 2;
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

function thinkPadBadge({ width = 20, angle = 26, oval = false, dark = false }) {
  const name = oval ? (dark ? 'blackOvalBadge' : 'ovalBadge') : 'badge';
  if (!MAT[name]) {
    const canvas = document.createElement('canvas');
    canvas.width = 128;
    canvas.height = 64;
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = oval && !dark ? '#596469' : '#252526';
    if (oval) {
      ctx.beginPath(); ctx.ellipse(64, 32, 63, 31, 0, 0, Math.PI * 2); ctx.fill();
    } else ctx.fillRect(0, 0, 128, 64);
    ctx.font = 'bold 50px Georgia, serif';
    let x = oval ? 17 : 6;
    ['I', 'B', 'M'].forEach((letter, i) => {
      ctx.fillStyle = ['#ce5553', '#76a76f', '#7299cb'][i];
      ctx.fillText(letter, x, 41);
      x += ctx.measureText(letter).width;
    });
    ctx.fillStyle = '#e6e4db';
    ctx.font = 'bold 18px Arial, sans-serif';
    ctx.fillText('ThinkPad', 43, oval ? 54 : 60);
    const map = new THREE.CanvasTexture(canvas);
    map.colorSpace = THREE.SRGBColorSpace;
    MAT[name] = new THREE.MeshStandardMaterial({ map, alphaTest: oval ? 0.45 : 0, roughness: 0.55 });
  }
  const g = new THREE.Group();
  const badge = new THREE.Mesh(new THREE.PlaneGeometry(width, width * (oval ? 0.68 : 0.5)), MAT[name]);
  badge.rotation.z = THREE.MathUtils.degToRad(angle);
  badge.position.z = 0.18;
  g.add(badge);
  return g;
}

// The PS/2 Notes' oval: a striped blue IBM, with the model's name below it.
function noteBadge({ width = 26, height = width * 0.72, model }) {
  const name = `noteBadge ${model}`;
  if (!MAT[name]) {
    const c = document.createElement('canvas'); c.width = 256; c.height = 184;
    const ctx = c.getContext('2d');
    ctx.beginPath(); ctx.ellipse(128, 92, 125, 89, 0, 0, 2 * Math.PI);
    ctx.fillStyle = '#1c1c1f'; ctx.fill();
    ctx.lineWidth = 3; ctx.strokeStyle = '#4a4a4e'; ctx.stroke();
    ctx.fillStyle = '#4a72d8'; ctx.font = 'bold 92px Georgia, serif'; ctx.textAlign = 'center';
    ctx.fillText('IBM', 122, 104, 184);
    ctx.fillStyle = '#1c1c1f';
    for (let y = 43; y < 104; y += 9) ctx.fillRect(20, y, 210, 3);
    ctx.fillStyle = '#e4e4e0'; ctx.font = 'bold 25px Arial, sans-serif';
    ctx.fillText('PS/2 note', 152, 132); ctx.fillText(model, 152, 158);
    const map = new THREE.CanvasTexture(c); map.colorSpace = THREE.SRGBColorSpace;
    MAT[name] = new THREE.MeshStandardMaterial({ map, transparent: true, roughness: 0.6 });
  }
  const badge = new THREE.Mesh(new THREE.PlaneGeometry(width, height), MAT[name]);
  badge.position.z = 0.18;
  return new THREE.Group().add(badge);
}

// The legends printed on a PS/2 Note's console: symbols on the N51, words on
// the N33. Positions are fractions of the console's width.
function consoleLegends(width, height, style) {
  const name = `console ${style}`;
  if (!MAT[name]) {
    const c = document.createElement('canvas'), k = 2048 / width;
    c.width = 2048; c.height = Math.round(height * k);
    const ctx = c.getContext('2d');
    // Millimetres from the middle of the console, y down from the top of its face.
    ctx.scale(k, k);
    ctx.fillStyle = ctx.strokeStyle = '#c9c9c4'; ctx.lineWidth = 0.38;
    const upper = height * 0.33, lower = height * 0.58;
    const at = (t, y, draw) => { ctx.save(); ctx.translate(t * width, y); ctx.beginPath(); draw(); ctx.restore(); };
    const path = (points) => points.forEach(([x, y], i) => ctx[i ? 'lineTo' : 'moveTo'](x, y));
    const words = (t, y, text, size = 2.5) => at(t, y, () => {
      ctx.font = `${size}px Arial, sans-serif`; ctx.textAlign = 'center';
      text.split('/').forEach((line, i, all) => ctx.fillText(line, 0, (i - (all.length - 1) / 2) * size + size * 0.36));
    });
    const boxed = (t, solid) => at(t, lower, () => {
      ctx.rect(-1.6, -1.6, 3.2, 3.2); ctx[solid ? 'fill' : 'stroke']();
      ctx.fillStyle = solid ? '#1c1c1f' : '#c9c9c4';
      ctx.font = 'bold 3.2px Arial, sans-serif'; ctx.textAlign = 'center'; ctx.fillText('a', 0, 1);
    });
    at(0.108, lower, () => {
      path([[-1.7, -0.8], [-0.4, -0.8], [1.6, -2.1], [1.6, 2.1], [-0.4, 0.8], [-1.7, 0.8]]); ctx.closePath(); ctx.stroke();
    });
    at(0.17, upper - 0.6, () => { path([[-3, 0.7], [3, 0.7], [3, -0.9]]); ctx.fill(); });
    boxed(0.278, true); boxed(0.372, false);
    if (style === 'words') {
      words(0.402, lower, 'Auto'); words(0.488, lower, 'Man');
      words(0.53, upper, 'Battery'); words(0.58, upper, 'Charge');
      words(0.704, upper, 'Num/Lock'); words(0.75, upper, 'Caps/Lock'); words(0.794, upper, 'Scroll/Lock');
      words(0.808, lower, 'Off'); words(0.892, lower, 'Resume/On');
    } else {
      at(0.408, upper, () => {
        ctx.rect(-3, -1.5, 6, 3); ctx.rect(3, -0.6, 0.6, 1.2); path([[0.8, 0], [2.4, 0]]); path([[1.6, -0.8], [1.6, 0.8]]); ctx.stroke();
      });
      at(0.44, upper, () => { path([[-1.2, 0], [1.1, -1.5], [1.1, 1.5]]); ctx.closePath(); ctx.stroke(); });
      at(0.473, upper, () => {
        ctx.ellipse(0, -1.2, 1.2, 0.6, 0, 0, 2 * Math.PI); path([[-1.2, -1.2], [-1.2, 1.4], [1.2, 1.4], [1.2, -1.2]]); ctx.stroke();
      });
      at(0.51, upper, () => { ctx.rect(-1.6, -1.6, 3.2, 3.2); ctx.rect(-0.8, -1.6, 1.6, 1.1); ctx.rect(-0.9, 0.2, 1.8, 1.4); ctx.stroke(); });
      for (const t of [0.583, 0.628]) at(t, upper, () => {
        path([[-0.8, 1.6], [-0.8, 0], [-1.9, 0], [0, -1.8], [1.9, 0], [0.8, 0], [0.8, 1.6]]); ctx.closePath(); ctx.stroke();
      });
      at(0.674, upper, () => { ctx.rect(-1.7, -1.6, 3.4, 3.2); path([[0, -1.2], [0, 1.2]]); path([[-0.7, 0.5], [0, 1.2], [0.7, 0.5]]); ctx.stroke(); });
      at(0.741, upper, () => { ctx.arc(0, 0, 1.7, 0, 2 * Math.PI); path([[-1.1, -0.4], [0, 0.7], [1.1, -0.4]]); ctx.stroke(); });
      at(0.779, lower, () => { ctx.arc(0, 0, 1.6, 0, 2 * Math.PI); ctx.stroke(); });
      at(0.892, lower, () => { path([[0, -1.6], [0, 1.6]]); ctx.stroke(); });
    }
    const map = new THREE.CanvasTexture(c); map.colorSpace = THREE.SRGBColorSpace; map.anisotropy = 4;
    MAT[name] = new THREE.MeshStandardMaterial({ map, transparent: true, depthWrite: false, roughness: 0.8 });
  }
  return new THREE.Mesh(new THREE.PlaneGeometry(width, height).translate(0, 0, 0.12), MAT[name]);
}

const BUILDERS = {
  badge: thinkPadBadge,
  'note-badge': noteBadge,
  'status-marks': ({ width }) => {
    if (!MAT.statusMarks) {
      const c = document.createElement('canvas'); c.width = 288; c.height = 32;
      const ctx = c.getContext('2d');
      ctx.strokeStyle = ctx.fillStyle = '#bcc1ba'; ctx.lineWidth = 2;
      ctx.strokeRect(10, 9, 21, 13); ctx.fillRect(31, 13, 3, 5);
      ctx.strokeRect(58, 9, 12, 14);
      ctx.beginPath(); ctx.ellipse(64, 9, 6, 3, 0, 0, Math.PI * 2); ctx.stroke();
      for (const [i, glyph] of ['1', 'A', '↓'].entries()) {
        const x = 105 + i * 48;
        ctx.beginPath(); ctx.moveTo(x, 14); ctx.lineTo(x + 10, 4); ctx.lineTo(x + 20, 14);
        ctx.lineTo(x + 18, 24); ctx.lineTo(x + 2, 24); ctx.closePath(); ctx.stroke();
        ctx.font = 'bold 13px sans-serif'; ctx.textAlign = 'center'; ctx.fillText(glyph, x + 10, 21);
      }
      ctx.beginPath(); ctx.arc(260, 16, 9, 0, 2 * Math.PI); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(263, 9); ctx.lineTo(257, 17); ctx.lineTo(262, 17); ctx.lineTo(257, 23); ctx.stroke();
      const map = new THREE.CanvasTexture(c); map.colorSpace = THREE.SRGBColorSpace;
      MAT.statusMarks = new THREE.MeshStandardMaterial({ map, transparent: true, depthWrite: false, roughness: 0.87 });
    }
    const decal = new THREE.PlaneGeometry(width, width / 9).translate(0, 0, 0.12);
    return new THREE.Mesh(decal, MAT.statusMarks);
  },
  '701c-legend': () => {
    if (!MAT.legend701) {
      const canvas = document.createElement('canvas');
      canvas.width = 128; canvas.height = 48;
      const ctx = canvas.getContext('2d');
      ctx.font = 'bold 40px Arial, sans-serif'; ctx.textAlign = 'center';
      ctx.fillStyle = '#c4c2b8'; ctx.fillText('701C', 64, 39);
      const map = new THREE.CanvasTexture(canvas);
      map.colorSpace = THREE.SRGBColorSpace;
      MAT.legend701 = new THREE.MeshStandardMaterial({ map, transparent: true, depthWrite: false });
    }
    return new THREE.Mesh(new THREE.PlaneGeometry(10.8, 4.1), MAT.legend701);
  },
  'ps2-badge': ({ width = 17, height = width / 2 }) => {
    if (!MAT.ps2Badge) {
      const canvas = document.createElement('canvas');
      canvas.width = 128;
      canvas.height = 64;
      const ctx = canvas.getContext('2d');
      ctx.fillStyle = '#a5a5a2';
      ctx.beginPath();
      ctx.ellipse(64, 32, 63, 31, 0, 0, 2 * Math.PI);
      ctx.fill();
      ctx.fillStyle = '#253849';
      ctx.font = 'bold 46px Georgia, serif';
      ctx.fillText('IBM', 13, 48);
      const map = new THREE.CanvasTexture(canvas);
      map.colorSpace = THREE.SRGBColorSpace;
      MAT.ps2Badge = new THREE.MeshStandardMaterial({ map, transparent: true, roughness: 0.7 });
    }
    const badge = new THREE.Mesh(new THREE.PlaneGeometry(width, height), MAT.ps2Badge);
    badge.position.z = 0.18;
    return new THREE.Group().add(badge);
  },
  trackball: () => {
    const group = new THREE.Group();
    group.add(plate(roundedRectShape(26, 19, 8), 1.0, MAT.rim));
    const ball = new THREE.Mesh(new THREE.SphereGeometry(7.2, 24, 14), MAT.ball);
    ball.scale.z = 0.72;
    group.add(ball);
    for (const x of [-10, 10]) group.add(box(4, 13, 2, MAT.caseSoft, x));
    return group;
  },
  'pen-controls': ({ count, pitch = 9, blue = false, stagger = 0 }) => row((i) => {
    const g = new THREE.Group();
    const mark = new THREE.Shape();
    mark.moveTo(-2.5, -1.5); mark.lineTo(0, 2); mark.lineTo(2.5, -1.5); mark.closePath();
    if (blue) g.add(plate(roundedRectShape(10, 13, 1), 0.3, MAT.caseSoft));
    const symbol = plate(mark, 0.18, blue ? MAT.blue : MAT.ball, 0.35);
    symbol.rotation.z = i % 2 ? Math.PI : 0;
    if (stagger) {
      symbol.scale.set(1.75, 2.1, 1);
      symbol.position.y = (i % 2 ? 0.5 : -0.5) * stagger;
    }
    g.add(symbol);
    return g;
  }, count, pitch),
  stylus: ({ length = 119 }) => {
    const group = new THREE.Group();
    const barrel = new THREE.Mesh(new THREE.CylinderGeometry(2.7, 3, length - 10, 16), MAT.caseSoft);
    const tip = new THREE.Mesh(new THREE.ConeGeometry(2.7, 10, 16), MAT.metal);
    tip.position.y = length / 2;
    group.add(barrel, tip);
    group.position.z = 2.6;
    return new THREE.Group().add(group);
  },
  'projection-cover': ({ width, height }) => {
    const group = new THREE.Group();
    group.add(plate(roundedRectShape(width, height, 3), 0.5, MAT.rim),
      plate(roundedRectShape(width - 2, height - 2, 3), 0.6, MAT.caseSoft, 0.51));
    for (const x of [-0.37, 0.37]) group.add(box(12, 3, 1.7, MAT.case, width * x, -height / 2 + 6));
    return group;
  },
  diskette: ({ width = 102, height = 14, thumbCut = false, uprightEject = false }) => {
    const group = new THREE.Group();
    group.add(plate(roundedRectShape(width, height, 1.5), 0.45, MAT.rim),
      plate(roundedRectShape(width - 2, height - 1.6, 1), 0.5, MAT.caseSoft, 0.46),
      box(width - 8, 3.2, 0.4, MAT.recess, 0, 1, 0.97));
    if (uprightEject) {
      group.add(box(width * 0.29, height * 0.42, 0.45, MAT.recess, -3, -height * 0.10, 1.0),
        box(width * 0.27, 1.2, 0.3, MAT.rim, -3, -height * 0.15, 1.47),
        box(4.8, 11.6, 0.5, MAT.rim, width / 2 - 4.8, -1.6, 1.0),
        box(2.6, 8.4, 0.85, MAT.blue, width / 2 - 4.8, -1.6, 1.52));
    } else if (thumbCut) {
      group.add(box(width * 0.26, height - 2.6, 0.43, MAT.recess, 0, 0, 0.99),
        box(15, 5.5, 0.4, MAT.rim, width / 2 - 14, -3.5, 0.98),
        box(10.5, 4.0, 1, MAT.blue, width / 2 - 14, -3.5, 1.39));
    } else {
      group.add(box(11, 3.2, 1.7, MAT.key, width / 2 - 9, -3.5, 0.97));
    }
    return group;
  },
  optical: ({ width = 126, height = 15 }) => {
    const group = new THREE.Group();
    group.add(plate(roundedRectShape(width, height, 1.4), 0.5, MAT.rim),
      plate(roundedRectShape(width - 2.4, height - 2.4, 1), 0.6, MAT.caseSoft, 0.51),
      box(10, 2.5, 0.7, MAT.key, width / 2 - 18, -2.5, 1.12),
      box(4, 1, 0.4, MAT.led, width / 2 - 30, -2.5, 1.12));
    return group;
  },
  'port-serial': ({ height = 12.5 } = {}) => connector(30.8, height, 3.0),
  'port-parallel': ({ height = 16.2 } = {}) => connector(53.0, height, 3.6),
  'port-video': ({ height = 12.5 } = {}) => connector(30.8, height, 3.0),
  'port-midi': ({ height = 13 } = {}) => connector(38.0, height, 3.0),
  'port-fdd': () => connector(38.0, 13.0, 3.0),
  'port-usb': () => {
    const g = opening(roundedRectShape(13, 5.4, 0.8));
    g.add(box(10.8, 1.3, 0.3, MAT.caseSoft, 0, 0.7, 1.15));
    return g;
  },

  'port-expansion': ({ width = 104, height = 11 }) => {
    const g = new THREE.Group();
    g.add(opening(roundedRectShape(width, height, 1.5)));
    for (let i = 0; i < 2; i++) {
      g.add(box(3, height + 4, 2.4, MAT.case, (i ? 1 : -1) * (width / 2 + 3.5), 0, 0));
    }
    return g;
  },

  'jack-audio': ({ count = 1, pitch = 11 }) => row(() => jack(3.6), count, pitch),
  'jack-power': () => jack(5.4, true),
  // Round mini-DIN style connector (external input device, mouse, keyboard).
  'port-round': ({ radius = 4.5 }) => jack(radius),
  // RJ-11 modem socket: a square opening with the latch notch at the top.
  'port-modular': ({ width = 9.5, height = 8 }) => {
    const g = new THREE.Group();
    g.add(opening(roundedRectShape(width, height, 0.6)));
    g.add(plate(roundedRectShape(width * 0.4, 2, 0.4), 0.5, MAT.recess, 0.7)
      .translateY(height / 2 + 0.6));
    return g;
  },
  // A pinhole: built-in microphones and recessed reset or shutdown switches.
  hole: ({ radius = 1.5 }) => jack(radius),
  'round-button': ({ radius = 3.8, material = 'palmTrim' }) => {
    const g = new THREE.Group();
    g.add(plate(roundedRectShape(radius * 2 + 1.5, radius * 2 + 1.5, radius + 0.75), 0.45, MAT.rim));
    g.add(plate(roundedRectShape(radius * 2, radius * 2, radius), 1.0, MAT[material], 0.46));
    return g;
  },
  indicator: ({ radius = 2 }) => {
    const lens = new THREE.Mesh(new THREE.CircleGeometry(radius, 20), MAT.led);
    lens.position.z = 0.55;
    return new THREE.Group().add(lens);
  },

  'pcmcia-slot': ({ count = 1, eject = 'right' }) => {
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
    // Eject buttons sit outboard of the stack, on whichever end the drawing shows.
    if (eject !== 'none') {
      g.add(box(4, Math.max(slotH, count * pitch - 3.4), 2.2, MAT.caseSoft, eject === 'left' ? -34 : 34, 0, 0));
    }
    return g;
  },

  'ir-window': ({ width = 22, height = 8 }) => {
    const g = new THREE.Group();
    g.add(plate(roundedRectShape(width, height, 2), 0.8, MAT.rim, 0.05));
    g.add(plate(roundedRectShape(width - 2.5, height - 2.5, 1.5), 0.5,
      new THREE.MeshStandardMaterial({ color: 0x2a1418, roughness: 0.25 }), 0.85));
    return g;
  },

  'led-panel': ({ width = 62, height = 10, count = 7, windows = false }) => {
    const g = new THREE.Group();
    g.add(plate(roundedRectShape(width, height, 1.2), 0.6, MAT.rim, 0.05));
    const pitch = width / (count + 1);
    for (let i = 0; i < count; i++) {
      const led = windows
        ? new THREE.Mesh(new THREE.ShapeGeometry(roundedRectShape(pitch * 0.79, height * 0.67, 0.35)), MAT.windowGlass)
        : new THREE.Mesh(new THREE.CircleGeometry(1.5, 12), MAT.led);
      led.position.set(-width / 2 + pitch * (i + 1), 0, 0.75);
      g.add(led);
    }
    return g;
  },
  // A moulding on the base that fills a notch in the display. Profile points are
  // [forward of the hinge axis, above the deck], from the rear foot round the front.
  'hinge-block': ({ width, profile }) => {
    const bevel = 0.5, mid = (profile[0][0] + profile[1][0]) / 2;
    const shape = new THREE.Shape(profile.map(([z, y]) =>
      new THREE.Vector2(z - Math.sign(z - mid) * bevel, y > 0 ? y - bevel : bevel)));
    const geo = new THREE.ExtrudeGeometry(shape, { depth: width - 2 * bevel,
      bevelThickness: bevel, bevelSize: bevel, bevelSegments: 2 });
    // Shape x is towards the user (-y on the top face) and shape y is up.
    geo.applyMatrix4(new THREE.Matrix4().set(0, 0, -1, width / 2 - bevel, -1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 1));
    return new THREE.Group().add(new THREE.Mesh(geo, MAT.case));
  },
  // The console between the hinges: lamp windows on its front bevel (and, with
  // `wrap`, over its top edge, so that they still show with the display shut).
  // A console with `legends` has printed symbols or words and ribbed slide
  // switches, each `at` a fraction of its width, instead of a strip of lamps.
  'console-bank': ({ width, profile, legends, slides = [], count = 7, lampWidth = width - 8, offset = 0, wrap = false, lcd = false, topLcd, switchPositions = [] }) => {
    const g = BUILDERS['hinge-block']({ width, profile });
    const [, , [zf, yf], [zt, top], [zb]] = profile;
    const facet = Math.hypot(zf - zt, top - yf);
    const onFace = (node, x) => {
      node.rotation.x = Math.atan2(top - yf, zf - zt);
      node.position.set(x, -(zf + zt) / 2, (yf + top) / 2);
      g.add(node);
    };
    if (legends) {
      onFace(consoleLegends(width, facet - 1, legends), 0);
      for (const { at, travel = 13, knob = 0.5, mark } of slides) {
        const slide = new THREE.Group(), x = (knob - 0.5) * (travel - 7.5), y = (facet - 1) * -0.08;
        slide.add(box(travel, 6, 0.2, MAT.recess, 0, y, 0.1), box(7, 5.2, 1.1, MAT.caseSoft, x, y, 0.3));
        for (let i = -2; i <= 2; i++) slide.add(box(0.5, 5.2, 0.35, MAT.rim, x + i * 1.2, y, 1.4));
        if (mark) slide.add(box(0.8, 5.2, 0.45, MAT[mark], x - 3.1, y, 1.4));
        onFace(slide, (at - 0.5) * width);
      }
      return g;
    }
    onFace(lcd ? BUILDERS['lcd-strip']({ width: lampWidth, height: Math.min(9, facet - 1) })
      : BUILDERS['led-panel']({ width: lampWidth, height: Math.min(6, facet - 1), count, windows: wrap }), offset);
    for (const x of switchPositions) onFace(BUILDERS.switch({ width: 7, height: 3.6 }), x);
    if (wrap) {
      const depth = Math.min(4, (zt - zb) * 0.4);
      const lenses = BUILDERS['led-panel']({ width: lampWidth, height: depth, count, windows: true });
      lenses.name = 'top-status-windows';
      lenses.position.set(offset, depth / 2 + 0.2 - zt, top);
      g.add(lenses);
    }
    if (topLcd) {
      const strip = BUILDERS['lcd-strip']({ width: topLcd.width, height: (zt - zb) * 0.75 });
      strip.position.set(topLcd.offset, -(zt + zb) / 2, top);
      g.add(strip);
    }
    return g;
  },
  // A base-mounted bank between the hinge knuckles, not lights on the flat deck or moving LCD.
  'indicator-bank': ({ width, height = 5.6, depth = 7, count = 7, lampWidth = width - 4, offset = 0, wrap = false, lcd = false, switchPositions = [] }) => {
    const g = new THREE.Group(), section = new THREE.Shape();
    const run = depth * (wrap ? 0.40 : 0.65);
    section.moveTo(-depth / 2, 0); section.lineTo(depth / 2, 0);
    section.lineTo(depth / 2, height);
    if (wrap) {
      // A bead along the rear edge, flush with the shut lid, meets the open lid's returned skin.
      section.lineTo(depth / 2 - 0.6, height + 1.35); section.lineTo(depth / 2 - 2, height + 1.35);
      section.lineTo(depth / 2 - 2.4, height);
    }
    section.lineTo(run - depth / 2, height); section.closePath();
    const rail = new THREE.ExtrudeGeometry(section, { depth: width, bevelEnabled: false });
    rail.rotateX(Math.PI / 2); rail.rotateZ(Math.PI / 2); rail.translate(-width / 2, 0, 0);
    g.add(new THREE.Mesh(rail, MAT.caseSoft));
    const face = lcd ? BUILDERS['lcd-strip']({ width: lampWidth, height: 9 }) :
      BUILDERS['led-panel']({ width: lampWidth, height: wrap ? 5 : Math.hypot(run, height) - 1, count, windows: wrap });
    face.rotation.x = Math.atan2(height, run);
    face.position.set(offset, (run - depth) / 2, height / 2);
    for (const x of switchPositions) {
      const slider = BUILDERS.switch({ width: 7, height: 3.6 });
      slider.rotation.copy(face.rotation);
      slider.position.set(x, face.position.y, face.position.z);
      g.add(slider);
    }
    if (wrap) {
      const vents = BUILDERS.vent({ width: 60, height: 3.1, slots: 25 });
      vents.position.set(-width / 2 + 34, run / 2, height);
      const lenses = BUILDERS['led-panel']({ width: lampWidth, height: 3, count, windows: true });
      lenses.name = 'top-status-windows';
      lenses.position.set(offset, run / 2, height);
      g.add(vents, lenses);
    }
    return g.add(face);
  },
  'ps2-status': () => {
    const g = new THREE.Group(), profile = new THREE.Shape();
    const width = 293, depth = 46, height = 23.2, run = 16;
    profile.moveTo(-depth / 2, 0);
    profile.lineTo(depth / 2, 0);
    profile.lineTo(depth / 2, height - 11);
    profile.quadraticCurveTo(depth / 2, height, depth / 2 - 11, height);
    profile.lineTo(-depth / 2 + run, height);
    profile.closePath();
    const hood = new THREE.ExtrudeGeometry(profile, { depth: width, bevelEnabled: false });
    hood.rotateX(Math.PI / 2); hood.rotateZ(Math.PI / 2); hood.translate(-width / 2, 0, 0);
    g.add(new THREE.Mesh(hood, MAT.case));
    for (const x of [-83, 83]) {
      const grille = BUILDERS.vent({ width: 68, height: 13, slots: 15 });
      grille.position.set(x, 3, height);
      g.add(grille);
    }
    const controls = new THREE.Group();
    controls.rotation.x = Math.atan2(height, run);
    controls.position.set(0, (run - depth) / 2, height / 2);
    for (const [x, w] of [[-115, 16], [-77, 6.4], [-67, 6.4], [-43, 23], [-23, 6.5], [-15, 4],
      [8, 17], [49, 10], [62, 10], [75, 10], [114, 16]]) {
      controls.add(box(w, 8, 0.5, MAT.rim, x));
      if (x === -115 || x === 114) {
        controls.add(box(w - 2, 6.7, 1.2, x < 0 ? MAT.blue : MAT.case, x, 0, 0.52));
      } else if (x === -43) {
        controls.add(box(19, 5.2, 0.3, MAT.lcdStrip, x, 0, 0.52),
          box(8, 2.7, 0.2, MAT.rim, x + 1, 0, 0.84));
      } else {
        controls.add(box(w - 1.2, 6.5, 0.2, MAT.recess, x, 0, 0.52));
      }
    }
    controls.add(jack(3.4).translateX(91));
    return g.add(controls);
  },
  'ps2-rear-bay': ({ width, height, battery = false }) => {
    const g = new THREE.Group();
    g.add(box(width, height, 0.24, MAT.rim),
      box(width - 2, height - 1.5, 0.25, battery ? MAT.caseSoft : MAT.drive, 0, 0, 0.25));
    if (battery) {
      g.add(box(width - 5, 0.9, 0.4, MAT.rim, 0, 0, 0.52),
        box(7, 6, 0.4, MAT.rim, -width / 2 + 6, height / 2 - 4.5, 0.52));
    }
    // Show the connector doors folded down, as in IBM's rear port key.
    g.add(box(width - 1, 1.5, height - 1, MAT.caseSoft, 0, -height / 2 + 0.7, 0.5),
      box(13, 1.4, 2.5, MAT.case, 0, -height / 2 + 2, height - 4));
    return g;
  },
  'd-sub': ({ rows, pitch, width }) => {
    const g = connector(width, 7, 1.6);
    rows.forEach((n, i) => {
      const pins = row(() => box(0.85, 0.85, 0.2, MAT.drive), n, pitch);
      pins.position.set(0, (i - (rows.length - 1) / 2) * 2, 1.92);
      g.add(pins);
    });
    for (const x of [-1, 1]) g.add(jack(1.2).translateX(x * (width / 2 + 3.8)));
    return g;
  },

  'lcd-strip': ({ width = 60, height = 18 }) => {
    const g = new THREE.Group();
    g.add(plate(roundedRectShape(width, height, 1.5), 0.6, MAT.rim, 0.05));
    g.add(plate(roundedRectShape(width - 4, height - 4, 1), 0.4, MAT.lcdStrip, 0.75));
    return g;
  },

  'speaker-grille': ({ width = 34, height = 26, pitch = 3.2, oval = false, panel = false }) => {
    const g = new THREE.Group();
    if (panel) g.add(plate(roundedRectShape(width, height, 1), 0.45, MAT.palmTrim));
    const cols = Math.floor(width / pitch);
    const rows = Math.floor(height / pitch);
    const geo = new THREE.CylinderGeometry(0.85, 0.85, 0.4, 6);
    geo.rotateX(Math.PI / 2);
    const mesh = new THREE.InstancedMesh(geo, MAT.recess, cols * rows);
    const m = new THREE.Matrix4();
    let n = 0;
    for (let r = 0; r < rows; r++) {
      for (let c = 0; c < cols; c++) {
        const x = (c - (cols - 1) / 2) * pitch, y = (r - (rows - 1) / 2) * pitch;
        if (oval && (2 * x / width) ** 2 + (2 * y / height) ** 2 > 1) continue;
        m.makeTranslation(x, y, panel ? 0.57 : 0.12);
        mesh.setMatrixAt(n++, m);
      }
    }
    mesh.count = n;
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

  keyhole: ({ width = 7, height = 3.4 }) => {
    const g = new THREE.Group();
    g.add(plate(roundedRectShape(width, height, Math.min(width, height) / 2), 0.6, MAT.rim, 0.05));
    g.add(plate(roundedRectShape(width - 2.5, height - 1.6, Math.min(width - 2.5, height - 1.6) / 2),
      0.4, MAT.recess, 0.7));
    return g;
  },

  // A slide control in a slot; `knob` is the knob's position along the slot (0-1).
  // `ribbed` is the PS/2 Notes' long flat slide, which nearly fills its channel.
  slider: ({ width = 5, height = 40, knob = 0.5, material = 'caseSoft', symbol, edgeMark = false, ribbed = false }) => {
    const g = new THREE.Group();
    if (ribbed) {
      const length = height * 0.7, y = (knob - 0.5) * (height - length);
      g.add(box(width, height, 0.2, MAT.recess, 0, 0, 0.1), box(width - 1, length, 0.9, MAT.caseSoft, 0, y, 0.3),
        box(width - 1, 1.5, 0.25, MAT.blue, 0, y + length / 2 - 0.9, 1.15));
      for (let i = 2; i < length - 1; i += 1.3) g.add(box(width - 1.4, 0.5, 0.2, MAT.rim, 0, y + length / 2 - i - 1, 1.15));
      return g;
    }
    if (symbol) {
      const y = (knob - 0.5) * (height - 8);
      g.add(box(width, height, 0.42, MAT.rim), box(width - 0.6, height - 0.7, 0.42, MAT.blue, 0, 0, 0.43),
        box(width - 0.4, 8, 1.0, MAT.blue, 0, y, 0.86));
      for (const dy of [-2, 0, 2]) g.add(box(width - 1, 0.48, 0.16, MAT.rim, 0, y + dy, 1.88));
      const icon = new THREE.Group();
      icon.position.set(0, height / 2 + 6, 0.18);
      icon.add(new THREE.Mesh(new THREE.RingGeometry(2, 2.5, 24), MAT.rim));
      if (symbol === 'contrast') {
        icon.add(new THREE.Mesh(new THREE.CircleGeometry(2, 12, 0, Math.PI), MAT.rim));
      } else {
        for (let i = 0; i < 8; i++) {
          const a = Math.PI * i / 4, tick = box(1.3, 0.45, 0.12, MAT.rim, 3.5 * Math.cos(a), 3.5 * Math.sin(a));
          tick.rotation.z = a; icon.add(tick);
        }
      }
      g.add(icon);
      return g;
    }
    g.add(opening(roundedRectShape(width, height, width / 2)));
    const travel = Math.max(height - 8, 0);
    const y = (knob - 0.5) * travel;
    g.add(box(width - 1, 6, 1.4, MAT[material], 0, y, 0.75));
    if (edgeMark) g.add(box(width - 1.4, 0.95, 0.15, MAT.blue, 0, y + 1.8, 2.17));
    return g;
  },

  // A thumbwheel showing just its rim above the surface.
  wheel: ({ width = 10, diameter = 8 }) => {
    const g = new THREE.Group();
    g.add(opening(roundedRectShape(width + 3, 5, 2)));
    const r = diameter / 2;
    const geo = new THREE.CylinderGeometry(r, r, width, 20);
    geo.rotateZ(Math.PI / 2);
    const wheelMesh = new THREE.Mesh(geo, MAT.key);
    wheelMesh.position.z = 1.6 - r;
    g.add(wheelMesh);
    return g;
  },

  // Pointing-device buttons, laid out side by side along the face's u axis and
  // set into the surface so they stand only slightly proud of it.
  'click-buttons': ({ count = 2, width = 26, depth = 10, gap = 1, stripe = 1, scroll = false, oval = false, capMaterial = 'key' }) => {
    const g = new THREE.Group();
    if (oval) {
      // The 390's textured oval runs up to, but not under, the key field.
      const well = new THREE.Shape();
      well.moveTo(-59, 7.5);
      well.lineTo(59, 7.5);
      well.bezierCurveTo(62, -15, 33, -37, 0, -37);
      well.bezierCurveTo(-33, -37, -62, -15, -59, 7.5);
      g.add(plate(well, 0.18, MAT.palmTrim));
    }
    g.add(plate(roundedRectShape((width + gap) * count + 2, depth + 2.6, 2), 0.3, MAT.recess));
    for (let i = 0; i < count; i++) {
      const x = (i - (count - 1) / 2) * (width + gap);
      const cap = new THREE.Mesh(roundedSlab(width, depth, 2.1, 1.5, 0.6), MAT[capMaterial]);
      cap.rotation.x = Math.PI / 2;
      cap.position.set(x, 0, 0.25);
      g.add(cap);
      if (stripe) g.add(plate(roundedRectShape(width - 3, stripe, stripe / 3), 0.12, MAT.red, 2.36)
        .translateX(x).translateY(-depth / 2 + stripe / 2 + 1));
    }
    if (scroll) {
      const span = oval ? width * 1.9 : width + 5;
      const h = oval ? 10 : 6;
      g.add(plate(roundedRectShape(span, h, 2), 1.5, MAT.key, 0.25).translateY(-(depth + h) / 2 - 1));
      g.add(box(span - 6, 0.9, 0.2, MAT.blue, 0, -depth / 2 - h + 0.2, 1.76));
    }
    return g;
  },

  switch: ({ width = 12, height = 6 }) => {
    const g = new THREE.Group();
    g.add(plate(roundedRectShape(width + 3, height + 3, 1.5), 0.5, MAT.rim, 0.05));
    g.add(box(width, height, 2.0, MAT.caseSoft, 0, 0, 0.5));
    return g;
  },

  button: ({ width = 8, height = 5, depth = 1.8, material = 'caseSoft' }) => {
    const g = new THREE.Group();
    g.add(box(width, height, depth, MAT[material] || MAT.caseSoft));
    return g;
  },

  bay: ({ width = 105, height = 15, eject = 'right' }) => {
    const g = new THREE.Group();
    g.add(plate(roundedRectShape(width, height, 1.2), 0.8, MAT.rim, 0.05));
    g.add(plate(roundedRectShape(width - 3, height - 3, 0.8), 0.5, MAT.caseSoft, 0.9));
    if (eject !== 'none') {
      const side = eject === 'left' ? -1 : 1;
      g.add(box(7, 3.5, 1.6, MAT.caseSoft, side * (width / 2 - 9), -height / 2 + 3.5, 0.9));
    }
    return g;
  },

  door: ({ width = 60, height = 20, seam = false, grip = true, gripWidth = 10, gripY = -height / 2 + 3 }) => {
    const g = new THREE.Group();
    if (seam) {
      g.add(plate(roundedRectShape(width, height, 1.5), 0.45, MAT.recess, 0.05),
        plate(roundedRectShape(width - 2.2, height - 2.2, 1), 0.54, MAT.caseSoft, 0.51));
    } else {
      g.add(plate(roundedRectShape(width, height, 1.5), 1.0, MAT.caseSoft, 0.05));
    }
    if (grip) g.add(box(gripWidth, 1.6, 1.6, MAT.rim, 0, gripY, 1.05));
    return g;
  },

  trackpoint: () => {
    const g = new THREE.Group();
    const profile = [[3.5, -1.3], [3.8, -0.75], [3.75, 0.15], [3.38, 0.8], [2.55, 1.14], [0, 1.3]];
    const cap = new THREE.Mesh(new THREE.LatheGeometry(profile.map(([r, y]) => new THREE.Vector2(r, y)), 24), MAT.stick);
    cap.rotation.x = Math.PI / 2;
    cap.position.z = 1.3;
    g.add(cap);
    return g;
  },

  // A flat panel display set in a dark frame, unlit: a broad reflection rather than a glow.
  // Satin rather than the lids' gloss, so an upright panel does not mirror the studio.
  screen: ({ width = 200, height = 150, border = 5, glass = '#302f30' }) => {
    MAT.panel ??= new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.62 });
    const g = new THREE.Group();
    g.add(plate(roundedRectShape(width + 2 * border, height + 2 * border, 2), 0.6, MAT.rim, 0.05));
    const geo = new THREE.PlaneGeometry(width, height, 12, 9);
    const tint = new THREE.Color(glass), colors = [], uv = geo.attributes.uv;
    for (let i = 0; i < uv.count; i++) {
      const u = uv.getX(i), v = uv.getY(i);
      const lift = Math.exp(-(((u - 0.25 + (1 - v) * 0.25) / 0.56) ** 2 + ((v - 1.05) / 0.8) ** 2));
      const n = 0.62 + v * 0.22 + lift * 1.05;
      colors.push(tint.r * n, tint.g * n, tint.b * n);
    }
    geo.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3));
    const pane = new THREE.Mesh(geo, MAT.panel);
    pane.position.z = 0.7;
    g.add(pane);
    return g;
  },

  // A carrying handle standing out of the face: two posts and a round grip.
  handle: ({ width = 180, height = 40, radius = 7, post = 9 }) => {
    const g = new THREE.Group();
    for (const side of [-1, 1]) {
      g.add(box(post * 1.6, post, height - radius, MAT.case, side * width / 2));
    }
    const grip = new THREE.Mesh(new THREE.CylinderGeometry(radius, radius, width + post * 1.6, 20), MAT.caseSoft);
    grip.rotation.z = Math.PI / 2;
    grip.position.z = height - radius;
    g.add(grip);
    return g;
  },
};

/** `count` copies of a component spaced `pitch` apart along local X. */
function row(build, count, pitch) {
  if (count <= 1) return build(0);
  const g = new THREE.Group();
  for (let i = 0; i < count; i++) {
    g.add(build(i).translateX((i - (count - 1) / 2) * pitch));
  }
  return g;
}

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
