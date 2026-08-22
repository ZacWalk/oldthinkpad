// Geometry regressions used by the offline photographer's --check, not by the viewer.
import * as THREE from 'three';
import { MAT } from '/js/model/components.js';

function expect(condition, message) {
  if (!condition) throw new Error(message);
}
const bounds = (node) => new THREE.Box3().setFromObject(node, true);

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
  return spec.features.filter((f) => f.type === 'indicator-bank' || f.type === 'ps2-status').map((f) => {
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
      if (piece.isMesh) expect(!bounds(piece).intersectsBox(open), 'Closed display overlaps fixed indicators');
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
