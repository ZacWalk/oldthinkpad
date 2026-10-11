// Geometry regressions used by the offline photographer's --check, not by the viewer.
import * as THREE from 'three';
import { MAT } from '/js/model/components.js';

function expect(condition, message) {
  if (!condition) throw new Error(message);
}
const bounds = (node) => new THREE.Box3().setFromObject(node, true);

function checkInterior(machine) {
  const list = machine.internalParts ?? [];
  const snapshot = () => {
    machine.root.updateMatrixWorld(true);
    const meshes = new Map();
    machine.root.traverseVisible((n) => { if (n.isMesh) meshes.set(n, n.matrixWorld.clone()); });
    return meshes;
  };
  const normal = snapshot();
  machine.setCutaway(true, 0);
  const assembled = snapshot();
  machine.setCutaway(true, 0.5);
  const half = snapshot();
  machine.setCutaway(true, 1);
  const full = snapshot();
  // Stacks separate along their drawing's axis: up for most, front to back for the P70.
  const moved = (from, to) => new THREE.Vector3(to.elements[12] - from.elements[12],
    to.elements[13] - from.elements[13], to.elements[14] - from.elements[14]);
  let maxLift = 0, fixed = false;
  for (const [mesh, m] of assembled) {
    const lift = moved(m, full.get(mesh));
    maxLift = Math.max(maxLift, lift.length());
    if (lift.length() < 0.001) fixed = true;
    expect(moved(m, half.get(mesh)).distanceTo(lift.multiplyScalar(0.5)) < 0.001,
      'Halfway explosion must spread the visible layers proportionally');
  }
  // Tiers move just clear of each other, so a thin machine's stack is short.
  expect(fixed && maxLift >= 8, 'Every cutaway needs a fixed base and moving layers');
  machine.setCutaway(true, 0);
  const reset = snapshot();
  expect([...assembled].every(([mesh, m]) => reset.get(mesh)?.equals(m)), 'Zero must repack every layer');
  const part = (id) => list.find((p) => p.id === id).object;
  for (const { object } of list) {
    const mesh = object.getObjectByProperty('isMesh', true);
    // A part the drawing shows fitted from underneath drops instead of rising.
    expect(moved(assembled.get(mesh), full.get(mesh)).length() > 1, 'Each documented FRU must unpack');
  }
  if (machine.spec.mt === '8543') {
    const hdd = bounds(part('hard-disk')), battery = bounds(part('main-battery')), fd = bounds(part('diskette-unit'));
    const bezel = machine.featureNodes.find((n) => n.userData.meta.id === 'feature:drive-0');
    expect(hdd.max.x < battery.min.x && battery.max.x < fd.min.x && hdd.max.z < 0 && battery.max.z < 0
      && Math.abs(fd.getCenter(new THREE.Vector3()).z - bounds(bezel).getCenter(new THREE.Vector3()).z) < 4,
    'L40 rear bays: disk, battery, diskette; diskette must line up with the right side bezel');
  }
  if (machine.spec.mt === '2630') {
    const pcb = part('bottom-system-board');
    const below = (x, z) => new THREE.Raycaster(new THREE.Vector3(x, 100, z), new THREE.Vector3(0, -1, 0)).intersectObject(pcb).length;
    expect(below(76, -59) && !below(73, 13), '701 bottom PCB must support the card cage but clear the disk bay');
  }
  machine.setCutaway(true, 1);
  machine.setCutaway(false);
  const restored = snapshot();
  expect(normal.size === restored.size && [...normal].every(([mesh, m]) => restored.get(mesh)?.equals(m)),
    'Normal must restore the exact assembled geometry, visibility and lid pose');
}

// Probe the actual triangles from directly above a key, even on a sloping or
// moving plate. A normal map or darker paint on flat keys cannot pass this.
function checkKeyProfiles(machine) {
  const kb = machine.spec.deck.keyboard, pitch = kb.width / kb.units;
  const mesh = machine.root.getObjectByName('keycaps');
  const down = new THREE.Vector3(0, -1, 0).transformDirection(mesh.matrixWorld);
  const depth = kb.rows.reduce((n, r) => n + (r.pitch ?? 1) * pitch, (kb.rearStrip ?? 0) + (kb.frontLip ?? 0));
  const key = (label) => {
    let rear = -depth / 2 + (kb.rearStrip ?? 0);
    for (const r of kb.rows) {
      const size = (r.pitch ?? 1) * pitch, labels = r.legends.split(' ');
      let x = -kb.width / 2;
      for (const width of r.widths) {
        if (width > 0 && labels.shift() === label) return (u, v) => {
          const origin = mesh.localToWorld(new THREE.Vector3(x + (width / 2 + u) * pitch, 40, rear + size / 2 + v * pitch));
          const hit = new THREE.Raycaster(origin, down).intersectObject(mesh)[0];
          return hit ? mesh.worldToLocal(hit.point).y : null;
        };
        x += Math.abs(width) * pitch;
      }
      rear += size;
    }
    throw new Error(`No ${label} key`);
  };
  for (const label of ['D', 'Space']) {
    const sample = key(label), mid = sample(0, 0), back = sample(0, -0.24), front = sample(0, 0.24);
    expect([mid, back, front].every(Number.isFinite), `${label} is missing a finger surface`);
    if (label === 'D') {
      expect(back - front > 0.12 && sample(-0.26, 0) > mid + 0.2 && sample(0.26, 0) > mid + 0.2,
        'Letter key needs both a pitched row and a dished face');
      expect(sample(0.50, 0) === null, 'Adjacent key skirts must not bridge their channel');
    } else {
      expect(mid > (back + front) / 2 + 0.18, 'Spacebar must roll over, not dish in like a letter');
    }
  }
}

// The base's console and posts fill the notches in the display: nothing on the
// display may enter the circle they swing in, and none may leave a gap of sky.
function checkHingeBlocks(machine) {
  const { lid } = machine.spec;
  if (!lid?.blocks) return;
  const assembly = machine.parts.find((p) => p.id === 'lcd-assembly').object;
  const axis = lid.axisHeight ?? lid.thickness / 2, reach = lid.notchRadius - 0.25;
  const toLid = assembly.matrixWorld.clone().invert(), point = new THREE.Vector3();
  const axisZ = lid.thickness / 2 - axis;
  assembly.traverse((mesh) => {
    if (!mesh.isMesh) return;
    const local = toLid.clone().multiply(mesh.matrixWorld), box = new THREE.Box3();
    let nearest = Infinity;
    const at = mesh.geometry.attributes.position;
    for (let i = 0; i < at.count; i++) {
      point.fromBufferAttribute(at, i).applyMatrix4(local);
      box.expandByPoint(point);
      nearest = Math.min(nearest, Math.hypot(point.y, point.z - axisZ));
    }
    // The coves follow the blocks closest; all else, in the bezel's plane or
    // behind it, stays outside the box that the bezel's lower edge clears.
    const cove = mesh.name === 'notch-cove';
    if (!cove) {
      nearest = Math.hypot(Math.max(box.min.y, -box.max.y, 0), Math.max(box.min.z - axisZ, axisZ - box.max.z, 0));
    }
    const across = lid.blocks.filter(([a, b]) => box.min.x + lid.width / 2 < b - 0.1 && box.max.x + lid.width / 2 > a + 0.1);
    const swept = ([, , bank]) => (cove && !bank && lid.postNotchRadius ? lid.postNotchRadius - 0.25 : cove ? reach : lid.panelInset - 0.45);
    expect(across.every((block) => nearest > swept(block)), 'The display swings through the console or posts between its hinges');
  });
  if (lid.barrels) {
    // A barrel swells from the bezel's own plane, with no cover standing on it.
    const arms = assembly.getObjectsByProperty('name', 'hinge-arm');
    const face = lid.thickness / 2 - (lid.skirt?.depth ?? 0);
    expect(arms.length === 2, 'Each side of the console needs one hinge barrel');
    for (const arm of arms) {
      const at = arm.geometry.attributes.position;
      let front = -Infinity;
      for (let i = 0; i < at.count; i++) if (at.getY(i) > 0) front = Math.max(front, at.getZ(i));
      expect(Math.abs(front - face) < 0.5, 'A hinge barrel must run into the bezel at its surface');
    }
  }
  const profiles = [...lid.blockProfile.map((p) => [...p, reach]),
    ...(lid.postProfile ?? []).map((p) => [...p, lid.postNotchRadius - 0.25])];
  // A sloping console's foot may run forward under the bezel, below the closed display's skirt.
  const foot = lid.skirt?.depth ?? 0;
  for (const [z, y, limit] of profiles) {
    // Points behind the circle must also clear the display opened right back.
    const lean = THREE.MathUtils.degToRad((lid.maxAngle ?? 140) - 90), up = y - axis;
    const along = up * Math.cos(lean) - z * Math.sin(lean), out = z * Math.cos(lean) + up * Math.sin(lean);
    expect(Math.hypot(z, up) <= limit + 0.01 || y <= foot || along < lid.panelInset || out < axis - lid.thickness,
      'The console stands where the display opens');
  }
}

// Look at the hinge line as a seated user would, across the whole width. Only
// the L40, as IBM's brochure shows it, is open between its hinges, and a pen
// display stands clear of its feet.
function checkHingeSightlines(machine) {
  const { lid, chassis, mt } = machine.spec;
  if (!lid || lid.penFrame || mt === '8543') return;
  const deck = chassis.height / 2, z = -chassis.depth / 2 + lid.hingeOffset;
  for (const down of [0, 0.3, 0.6]) {
    const direction = new THREE.Vector3(0, -down, -1).normalize();
    for (let u = 0.02; u < 0.99; u += 0.04) {
      for (let y = 0.7; y < lid.thickness + 8; y += 0.7) {
        // The half-millimetre clearance beside a block is not a gap, so try to either side of it.
        const blocked = [0, 0.8].some((dx) => new THREE.Raycaster(
          new THREE.Vector3((u - 0.5) * lid.width + dx, deck + y, z).addScaledVector(direction, -400), direction)
          .intersectObject(machine.root).length);
        expect(blocked,
          `Sky shows between the hinges at ${u.toFixed(2)} across, ${y.toFixed(1)} mm up`);
      }
    }
  }
}

export function checkOpenModel(machine) {
  const { spec, featureNodes } = machine;
  const nodes = new Map(featureNodes.map((node) => [node.userData.meta.id, node]));
  const feature = (id) => {
    const node = nodes.get(`feature:${id}`);
    if (!node) throw new Error(`Missing assembled feature: ${id}`);
    return node;
  };
  expect(nodes.size === featureNodes.length, 'Duplicate feature in resolved configuration');
  machine.root.updateMatrixWorld(true);
  checkInterior(machine);

  if (['2630', '8543', '9552', '2640'].includes(spec.mt)) checkKeyProfiles(machine);
  if (spec.configuration === '700c') {
    const keys = spec.deck.keyboard.rows.reduce((n, row) => n + row.legends.split(' ').length + (row.cursorPad ? 4 : 0), 0);
    expect(keys === 84, '700C must show the documented US 84-key configuration');
    const lid = machine.parts.find((p) => p.id === 'lcd-assembly').object;
    for (const height of [23, 26, 30]) {
      const ray = new THREE.Raycaster(new THREE.Vector3(0, spec.chassis.height / 2 + height, 500), new THREE.Vector3(0, 0, -1));
      expect(ray.intersectObject(lid).length, 'Sky visible between the 700C bezel and fixed status rail');
    }
  }
  if (spec.mt === '2630') {
    const atlas = machine.root.getObjectByName('keycaps').material.map.image;
    const pixels = atlas.getContext('2d').getImageData(0, 0, atlas.width, atlas.height).data;
    const inks = new Set();
    for (let i = 0; i < pixels.length; i += 4) {
      const [r, g, b] = [pixels[i], pixels[i + 1], pixels[i + 2]];
      if (r > 175 && g > 150 && r > b + 55) inks.add('gold');
      if (g > 145 && g > r + 22 && g > b + 16) inks.add('green');
      if (b > 170 && b > r + 45 && b > g + 17) inks.add('blue');
      if (inks.size === 3) break;
    }
    expect(inks.size === 3, 'The rendered 701 key atlas lost its gold, green or blue legends');
    const lid = machine.parts.find((p) => p.id === 'lcd-assembly').object;
    const glass = lid.getObjectByProperty('material', MAT.screen);
    const topGap = spec.lid.height - glass.position.y - glass.geometry.parameters.height / 2;
    const c = spec.configuration === '701c';
    expect((topGap < spec.lid.height * 0.07) === c && nodes.has('feature:model-legend') === c,
      'The CS has a lower aperture and must not carry the C bezel legend');
    const windows = feature('status-indicators'), fixed = windows.matrixWorld.clone();
    const left = machine.root.getObjectByName('trackwrite-left'), right = machine.root.getObjectByName('trackwrite-right');
    const pose = (angle) => {
      machine.setLidAngle(angle); machine.root.updateMatrixWorld(true);
      expect(windows.matrixWorld.equals(fixed), 'Status windows must remain fixed to the shelf throughout opening');
      return [left.position.clone(), right.position.clone()];
    };
    const [l0, r0] = pose(0), [l1, r1] = pose(50), [l2, r2] = pose(spec.lid.defaultAngle);
    expect(l1.x < l0.x && r1.x > r0.x && l2.equals(l1) && r2.x === r1.x && r2.z > r1.z,
      'Only the right keyboard plate should slide forward after the two halves spread');
    for (const [i, [a, b]] of spec.lid.knuckles.spans.entries()) {
      const cover = lid.getObjectByName(`hinge-cover-${i}`);
      const direction = new THREE.Vector3(0, 0, -1).transformDirection(lid.matrixWorld);
      // Look straight into the moulding at several heights, from the pivot
      // up to the bezel. A separate cylinder would miss the upper samples.
      for (const y of [1, 7, 11, 14]) {
        const origin = lid.localToWorld(new THREE.Vector3(a + (b - a) * 0.25 - spec.lid.width / 2, y, 50));
        expect(cover && new THREE.Raycaster(origin, direction).intersectObject(cover).length,
          `701 hinge ${i} does not reach the bezel at ${y} mm`);
      }
    }
  }
  if (spec.mt === '2615') {
    const mono = spec.configuration === '300';
    expect(nodes.has('feature:contrast') === mono && nodes.has('feature:brightness'),
      'The 300 has two bezel controls; the 300C has one');
    expect(!machine.root.getObjectsByProperty('isGroup', true).some((part) => part.userData.partId === 'feature:trackpoint') && !spec.deck.keyboard.trackpoint,
      'The 300 family has no built-in pointing stick');
    expect(feature('bezel-badge').position.x > 0 && bounds(feature('drive-0')).min.x >= spec.chassis.width * 0.49,
      'The 300 badge and diskette drive belong on the right');
  }
  if (spec.mt === '8551') {
    const { legends, slides } = spec.features.find((f) => f.id === 'status').options;
    const n51 = spec.configuration.startsWith('n51');
    expect(slides.length === (n51 ? 3 : 4) && legends === (n51 ? 'symbols' : 'words'),
      'The N51 has three console switches and symbols; the N33 has four and words');
    const external = nodes.has('feature:external-floppy');
    expect(external === (spec.configuration === 'n33-16'), 'Only the pictured N33 configuration includes the separate drive');
    if (external) {
      const drive = bounds(feature('external-floppy'));
      expect(drive.max.x > 0.75 * spec.chassis.width && drive.max.y < spec.chassis.height / 2,
        'The external diskette enclosure should stand beside the chassis on the desk, not in a bay');
    }
  }
  if (spec.exterior?.buttonPocket) {
    const buttons = feature('clicks'), p = spec.exterior.buttonPocket;
    const centre = buttons.getWorldPosition(new THREE.Vector3());
    // In the clear floor beside a button, the first top-facing surface must
    // be below the palm, not a decorative surround laid on top of a solid slab.
    const x = centre.x + (p.width / 2 - p.shoulder - 2);
    const ray = new THREE.Raycaster(new THREE.Vector3(x, centre.y + 10, centre.z + (p.forward ?? 0)), new THREE.Vector3(0, -1, 0));
    const palm = machine.parts.find((part) => part.id === 'base-cover').object;
    const hit = ray.intersectObject(palm)[0];
    expect(hit && Math.abs(hit.point.y - centre.y) < 0.15, 'Pointing buttons are not seated in a dished palm rest');
  }
  if (spec.mt === '8543') {
    const keys = spec.deck.keyboard.rows.flatMap((r) => r.legends.split(' '));
    expect(keys.length === 84 && ['←', '↑', '↓', '→'].every((k) => keys.filter((l) => l === k).length === 1),
      'The L40 US keyboard must have 84 keys, with one distinct key per cursor direction');
    const keyboard = machine.parts.find((p) => p.id === 'keyboard-unit').object;
    const up = new THREE.Vector3(0, 1, 0).transformDirection(keyboard.getObjectByProperty('isMesh', true).matrixWorld);
    expect(Math.abs(THREE.MathUtils.radToDeg(Math.atan2(up.z, up.y)) - 5) < 0.1,
      'The assembled L40 keyboard must slope down five degrees toward the typist');
    const consoleTop = bounds(feature('status')).max.y;
    for (const fraction of [-0.48, -0.34, 0, 0.34, 0.48]) {
      const ray = new THREE.Raycaster(new THREE.Vector3(fraction * spec.chassis.width, consoleTop + 6, 500),
        new THREE.Vector3(0, 0, -1));
      expect(Boolean(ray.intersectObject(machine.root).length) === (Math.abs(fraction) > 0.4),
        'The sightline over the L40 console must pass between the arms, not through a solid lid');
    }
    const drive = bounds(feature('drive-0')), vents = bounds(feature('right-vents'));
    expect(drive.min.x > 0.49 * spec.chassis.width && drive.getCenter(new THREE.Vector3()).z < 0 &&
      drive.min.y > vents.max.y, 'L40 diskette drive must sit on the rear half of the right side, above its vents');
  }
  if (spec.mt === '2635') {
    // Volume 3 pp. 261–262 vs. the XD manual pp. 112–114 (both from outside).
    const late = ['380xd', '385xd', '380z'].includes(spec.configuration);
    const grilles = spec.features.filter((f) => f.face === 'front' && f.type === 'speaker-grille');
    expect(grilles.length === (late ? 2 : 1), 'Wrong number of front speakers');
    if (late) {
      const boxes = grilles.map((f) => bounds(feature(f.id)));
      expect(boxes.some((b) => b.max.x < 0) && boxes.some((b) => b.min.x > 0), 'Front grilles must be separate');
    }
    const audioX = feature('audio').getWorldPosition(new THREE.Vector3()).x;
    expect(late ? audioX < 0 : audioX > 0, 'Audio sockets are on the wrong side');
    const rear = spec.features.filter((f) => f.face === 'rear').sort((a, b) => a.u - b.u);
    expect(rear.map((f) => f.id).join() === (late ? 'video,parallel,serial,usb,power,input'
      : 'video,parallel,serial,power,input'), 'Rear connector bank does not match the inset');
    const optical = spec.features.find((f) => f.type === 'optical');
    expect(Boolean(optical) === !['380', '380e'].includes(spec.configuration), 'Wrong drive configuration');
    if (optical) {
      const floppy = spec.features.find((f) => f.type === 'diskette');
      expect(floppy?.face === 'right' && optical.face === 'right', 'Both drives open on the right');
      const cd = bounds(feature(optical.id)), fd = bounds(feature(floppy.id));
      expect(cd.min.y > fd.max.y && cd.min.z < fd.min.z && cd.max.z > fd.max.z,
        'The wider optical tray must be above the diskette opening, not beside or behind it');
    }
  }
  if (['2603', '2604'].includes(spec.mt)) {
    const buttons = spec.lid.features.filter((f) => f.type === 'button' && f.options?.material === 'blue');
    expect(buttons.length === (spec.mt === '2603' ? 4 : 0), 'Only the 500 has four blue bezel buttons');
    expect(feature('bezel-badge').position.x < 0, 'Badge must be on the left as viewed from the front');
  }
  if (['2620', '9545'].includes(spec.mt)) {
    const pen = ['360p', '360pe', '750p'].includes(spec.configuration);
    for (const id of ['battery-door', 'hdd-door']) {
      expect(spec.features.some((f) => f.id === id && f.face === 'front') === pen,
        `Front ${id} must follow the pen-model figure`);
    }
  }
  checkHingeBlocks(machine);
  checkHingeSightlines(machine);
  return spec.features.filter((f) => ['console-bank', 'indicator-bank', 'ps2-status'].includes(f.type)).map((f) => {
    const node = feature(f.id);
    return { node, open: bounds(node) };
  });
}

export function checkClosedLid(machine, banks, penMode = false) {
  machine.root.updateMatrixWorld(true);
  const lid = machine.parts.find((p) => p.id === 'lcd-assembly').object;
  if (machine.spec.configuration === '700c') {
    const windows = machine.root.getObjectByName('top-status-windows');
    const origin = windows.getWorldPosition(new THREE.Vector3()); origin.y += 100;
    const hit = new THREE.Raycaster(origin, new THREE.Vector3(0, -1, 0)).intersectObject(machine.root)[0]?.object;
    expect(hit?.parent === windows, 'Closed 700C lid must leave the fixed upper windows exposed');
    expect(Math.abs(bounds(machine.root).getSize(new THREE.Vector3()).y - 56) < 0.9,
      'The 700C must still close to its published box height');
  }
  if (machine.spec.mt === '8543') {
    const height = bounds(machine.root).getSize(new THREE.Vector3()).y;
    expect(Math.abs(height - 53.2) < 0.8, `L40 exceeds IBM's approximate closed height: ${height.toFixed(1)} mm`);
  }
  for (const { node, open } of banks) {
    expect(bounds(node).equals(open), 'Hinge indicator moved with the lid');
    // Test individual pieces: a box round the whole lid fills the gap between its feet.
    lid.traverse((piece) => {
      // Pieces that hug the console, whose boxes overlap though they do not touch.
      if (piece.isMesh && !['notch-cove', 'back-lip'].includes(piece.name)) expect(!bounds(piece).intersectsBox(open), 'Closed display overlaps fixed indicators');
    });
  }
  if (penMode) {
    const glass = lid.getObjectByProperty('material', MAT.screen);
    const above = glass.getWorldPosition(new THREE.Vector3());
    above.y += machine.spec.chassis.depth;
    const ray = new THREE.Raycaster(above, new THREE.Vector3(0, -1, 0));
    expect(ray.intersectObject(machine.root)[0]?.object === glass, 'Folded pen screen must be exposed, face up');
  }
}
