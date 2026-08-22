import * as THREE from 'three';

export const KEY_HEIGHT = 3.2;

// Relief is cut into the carrier, not added above the closed-lid envelope.
const profiles = {
  early:   { relief: 1.55, taper: 2.45, dish: 1.12, pitch: 1.10 },
  classic: { relief: 1.10, taper: 2.10, dish: 0.90, pitch: 0.90 },
  low:     { relief: 0.55, taper: 1.75, dish: 0.72, pitch: 0.73 },
};
export function capProfile(name = 'classic') {
  if (!Object.hasOwn(profiles, name)) throw new Error(`Unknown keycap profile: ${name}`);
  return profiles[name];
}

// The ink is laid out in deployed keyboard coordinates. Both moving plates
// sample the same sheet, but only the surfaces of their own keys carry ink.
export function keyFinish(layout, keys, palette = {}) {
  const sheet = document.createElement('canvas');
  sheet.width = 2048;
  sheet.height = 1024;
  const ctx = sheet.getContext('2d');
  ctx.fillStyle = palette.keys ?? '#38393c';
  ctx.fillRect(0, 0, sheet.width, sheet.height);
  ctx.setTransform(sheet.width / layout.width, 0, 0, sheet.height / layout.depth,
    sheet.width / 2, sheet.height / 2);
  ctx.textBaseline = 'top';
  const tones = new Map(Object.entries(palette.keyTones ?? {})
    .flatMap(([colour, legends]) => legends.split(' ').map((legend) => [legend, colour])));
  const inks = new Map(Object.entries(palette.legendInks ?? {})
    .flatMap(([colour, legends]) => legends.split(' ').map((legend) => [legend, colour])));
  const shifted = { 1: '!', 2: '@', 3: '#', 4: '$', 5: '%', 6: '^', 7: '&', 8: '*', 9: '(', 0: ')' };
  keys.forEach(({ cx, z, kw, rowH, label }) => {
    if (tones.has(label)) {
      ctx.fillStyle = tones.get(label);
      ctx.fillRect(cx - kw / 2, z - rowH / 2, kw, rowH);
    }
    if (!label || label === 'Space') return;
    const x = cx - kw / 2 + 3.7;
    const y = z - rowH / 2 + 2.2;
    const small = label.length > 1 || rowH < 15;
    ctx.font = `bold ${small ? 3.3 : 4.8}px Arial, sans-serif`;
    ctx.fillStyle = inks.get(label) ?? (label === 'Fn' ? '#86afd4' : palette.ink ?? '#e4e2d9');
    ctx.fillText(label, x, y, kw - 7);
    if (shifted[label]) {
      ctx.font = '2.7px Arial, sans-serif';
      ctx.fillText(shifted[label], x + 5.2, y, kw - 12);
    }
  });
  const map = new THREE.CanvasTexture(sheet);
  map.colorSpace = THREE.SRGBColorSpace;
  map.anisotropy = 4;
  return new THREE.MeshStandardMaterial({ map, vertexColors: true, roughness: 0.56 });
}

// Separate solid crowns, batched into a single draw call per moving pallet.
export function keycaps(layout, keys, material) {
  const positions = [], normals = [], uvs = [], shades = [], indices = [];
  const { relief, taper, dish, pitch } = layout.profile;
  const home = layout.rows.findIndex((r) => r.legends?.includes('A S D F'));
  const vertex = (x, y, z, shade, nx, ny, nz, inkX = x, inkZ = z) => {
    positions.push(x, layout.pan + y, z);
    const length = Math.hypot(nx, ny, nz);
    normals.push(nx / length, ny / length, nz / length);
    uvs.push(0.5 + inkX / layout.width, 0.5 - inkZ / layout.depth);
    shades.push(shade, shade, shade);
    return positions.length / 3 - 1;
  };
  keys.forEach(({ cx, z, kw, rowH, label, row }) => {
    const w = kw / 2, d = rowH / 2;
    const space = label === 'Space';
    const short = rowH < layout.rowDepth * 0.78;
    const inset = Math.min(taper * (short ? 0.72 : 1), d * 0.30, w * 0.35);
    const cw = w - inset, cd = d - inset, radius = Math.min(short ? 1.05 : 1.55, cw * 0.26, cd * 0.4);
    const rx = radius / cw, setback = short ? 0.38 : inset * 0.42;
    const cuts = [-1, -1 + rx * 0.3, -1 + rx, -0.55, 0, 0.55, 1 - rx, 1 - rx * 0.3, 1];
    const sections = [-1, -0.55, 0, 0.55, 1];
    const peak = KEY_HEIGHT + relief - (short ? 0.42 : 0) - (space ? 0.16 : 0);
    const tilt = pitch * (space ? 0.26 : THREE.MathUtils.clamp(0.68 + (home - row) * 0.25, 0.12, 1.2));
    const bowl = dish * (short ? 0.48 : 1);
    const rim = Math.min(cw, layout.rowDepth * 0.44);
    // On a wide modifier the trough levels out in the middle; on a space
    // bar it rolls over toward the typist instead of dishing inwards.
    const section = (u, v) => {
      const k = Math.sign(u) * Math.max(0, Math.abs(u) * cw - (cw - rim)) / rim;
      const scoop = space ? dish * (0.9 * v * v + 0.12 * u ** 8)
        : bowl * (1 - k * k + 0.24 * (1 - v * v));
      return peak - (v + 1) * tilt / 2 - scoop;
    };
    const halfDepth = (u, width, depth) => {
      const corner = Math.max(0, Math.abs(u) * width - (width - radius));
      return depth - radius + Math.sqrt(Math.max(0, radius * radius - corner * corner));
    };
    const ends = sections.slice(1, -1);
    const boundary = [...ends.map((v) => [-1, v]), ...cuts.map((u) => [u, 1]),
      ...ends.slice().reverse().map((v) => [1, v]), ...cuts.slice().reverse().map((u) => [u, -1])];
    const ring = (fraction, heightAt, shade, ny) => boundary.map(([u, v]) => {
      const ww = w - inset * fraction, dd = d - inset * fraction;
      const atCorner = Math.max(0, (Math.abs(u) * cw - (cw - radius)) / radius);
      const nx = Math.sign(u) * atCorner, nz = Math.sign(v) * Math.sqrt(Math.max(0, 1 - atCorner * atCorner));
      // Flanks sample unprinted plastic; the legends stay on the finger faces.
      return vertex(cx + u * ww, heightAt(u, v), z + v * halfDepth(u, ww, dd) - setback * fraction,
        shade, nx, ny, nz, cx, z + rowH * 0.30);
    });
    const foot = ring(0, () => 0, 0.28, 0.18);
    const lip = ring(0.08, () => 0.64, 0.48, 0.34);
    const shoulder = ring(0.80, (u, v) => section(u, v) - 0.40, 0.88, 0.95);
    const grid = sections.map((v) => cuts.map((u) => {
      const dx = (section(u + 0.002, v) - section(u - 0.002, v)) / (0.004 * cw);
      const dv = halfDepth(u, cw, cd);
      const dz = (section(u, v + 0.002) - section(u, v - 0.002)) / (0.004 * dv);
      return vertex(cx + u * cw, section(u, v), z + v * dv - setback, 1, -dx, 1, -dz);
    }));
    const crown = boundary.map(([u, v]) => grid[sections.indexOf(v)][cuts.indexOf(u)]);
    const connect = (a, b) => {
      for (let i = 0; i < a.length; i++) {
        const j = (i + 1) % a.length;
        indices.push(a[i], a[j], b[j], a[i], b[j], b[i]);
      }
    };
    connect(foot, lip); connect(lip, shoulder); connect(shoulder, crown);
    for (let v = 0; v < sections.length - 1; v++) for (let u = 0; u < cuts.length - 1; u++) {
      indices.push(grid[v][u], grid[v + 1][u], grid[v + 1][u + 1],
        grid[v][u], grid[v + 1][u + 1], grid[v][u + 1]);
    }
  });
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geo.setAttribute('normal', new THREE.Float32BufferAttribute(normals, 3));
  geo.setAttribute('uv', new THREE.Float32BufferAttribute(uvs, 2));
  geo.setAttribute('color', new THREE.Float32BufferAttribute(shades, 3));
  geo.setIndex(indices);
  const mesh = new THREE.Mesh(geo, material);
  mesh.name = 'keycaps';
  return mesh;
}
