// Catalogue exteriors share key tooling, not one rescaled laptop. Dimensions
// are in mm; the active glass is calculated from the specified panel diagonal.
const row = (widths, legends, pitch = 1) => ({ widths, legends, pitch });
const ones = (n) => Array(n).fill(1);
const letters = [
  row([...ones(13), 2], '` 1 2 3 4 5 6 7 8 9 0 - = Backspace'),
  row([1.5, ...ones(12), 1.5], 'Tab Q W E R T Y U I O P [ ] \\'),
  row([1.75, ...ones(11), 2.25], "Caps A S D F G H J K L ; ' Enter"),
  row([2.25, ...ones(10), 2.75], 'Shift Z X C V B N M , . / Shift'),
];
const bottomRow = { ...row([1.25, 1.5, 1.5, 5.5, 1.25, 1], 'Fn Ctrl Alt Space Alt Ctrl'), cursorPad: true };
const classic = [
  row([1, -8.3, 0.9, 0.9, 0.9, -0.3, 0.9, 0.9, 0.9], 'Esc PrtSc ScrLk Pause Ins Home PgUp', 0.65),
  row([...ones(4), -0.2, ...Array(4).fill(0.95), -0.2, ...Array(4).fill(0.95), -0.3, 0.9, 0.9, 0.9],
    'F1 F2 F3 F4 F5 F6 F7 F8 F9 F10 F11 F12 Del End PgDn', 0.75),
  ...letters, bottomRow,
];
const compact = [
  row([1, ...ones(12).map(() => 0.92), -0.96, 1, 1],
    'Esc F1 F2 F3 F4 F5 F6 F7 F8 F9 F10 F11 F12 Ins Del', 0.78),
  ...letters, bottomRow,
];
const ps2 = [
  row([1, -0.6, ...ones(12).map(() => 0.95), 1, 1], 'Esc F1 F2 F3 F4 F5 F6 F7 F8 F9 F10 F11 F12 Ins Del', 0.85),
  ...letters, row([1.4, 1.4, 7.2, 1.4, -0.6, 1, 1, 1], 'Ctrl Alt Space Alt ← ↓ →'),
];
// The CL57 has a separate editing/cursor bank at the right.
const wide = ps2.map((r, i) => ({
  ...r, widths: [...r.widths, -0.35, 1, 1],
  legends: `${r.legends} ${['PrtSc Pause', 'Home PgUp', 'End PgDn', 'Ins Del', '↑ Home', '← →'][i]}`,
}));
// US L40 SX: three function groups, two editing columns and a full-height inverted T.
const functionGroup = Array(4).fill(0.9375);
const l40 = [
  { ...row([1, -0.9, ...functionGroup, -0.25, ...functionGroup, -0.25, ...functionGroup, -0.35, 1, 1, 1],
    'Esc F1 F2 F3 F4 F5 F6 F7 F8 F9 F10 F11 F12 PrtSc ScrLk Pause', 1.12), height: 0.9 },
  row([...ones(13), 1.75, -0.25, 1, 1], '` 1 2 3 4 5 6 7 8 9 0 - = Backspace Home PgUp'),
  row([1.5, ...ones(12), 1.25, -0.25, 1, 1], 'Tab Q W E R T Y U I O P [ ] \\ End PgDn'),
  row([1.75, ...ones(11), 2, -0.25, 1, 1], "Caps A S D F G H J K L ; ' Enter Ins Del"),
  row([2.25, ...ones(10), 1.5, -1.25, 1], 'Shift Z X C V B N M , . / Shift ↑'),
  row([1, -2, 1, 6.65, 1, 1, -1.35, 1, 1, 1], 'Ctrl Alt Space Alt Ctrl ← ↓ →'),
];
const early700 = [...classic.slice(0, -1),
  { ...row([1.5, -1, 1.4, 5.35, 1.25, 1.5], 'Ctrl Alt Space Alt Ctrl'), cursorPad: true }];
// The PS/2 Notes' arrows drop below the space bar's row into a cutout in the
// palm rest. IBM fitted two bottom rows, with the right Ctrl beside AltGr or
// beyond the arrows; `cursorPad` gives the arrows' first column and their drop.
const noteTop = (first) => [
  row(first, classic[0].legends, 0.75), { ...classic[1], pitch: 0.8 }, ...letters];
const noteCtrlLast = [...noteTop([1, -7.2, 0.9, 0.9, 0.9, -1.4, 0.9, 0.9, 0.9]),
  { ...row([1.5, -1, 1.4, 5.6, 1.25, -3, 1.25], 'Ctrl Alt Space Alt Ctrl'), cursorPad: { at: 10.75, drop: 0.35 } }];
const noteCtrlFirst = [...noteTop(classic[0].widths),
  { ...early700[early700.length - 1], cursorPad: { at: 12, drop: 0.35 } }];
// A full desktop layout (the P70's keyboard): editing block and numeric keypad.
// The keypad's tall + and Enter keys take their upper row; the space below is a gap.
const full = [
  { ...row([1, -1, ...ones(4), -0.5, ...ones(4), -0.5, ...ones(4), -0.5, 1, 1, 1, -4.5],
    'Esc F1 F2 F3 F4 F5 F6 F7 F8 F9 F10 F11 F12 PrtSc ScrLk Pause', 1.5), height: 1 },
  row([...ones(13), 2, -0.5, 1, 1, 1, -0.5, ...ones(4)], '` 1 2 3 4 5 6 7 8 9 0 - = Backspace Ins Home PgUp Num / * -'),
  row([1.5, ...ones(12), 1.5, -0.5, 1, 1, 1, -0.5, ...ones(4)], 'Tab Q W E R T Y U I O P [ ] \\ Del End PgDn 7 8 9 +'),
  row([1.75, ...ones(11), 2.25, -4, 1, 1, 1, -1], "Caps A S D F G H J K L ; ' Enter 4 5 6"),
  row([2.25, ...ones(10), 2.75, -1.5, 1, -1.5, 1, 1, 1, -1], 'Shift Z X C V B N M , . / Shift ↑ 1 2 3'),
  row([1.5, -1, 1.5, 7, 1.5, -1, 1.5, -0.5, 1, 1, 1, -0.5, 2, 1, -1], 'Ctrl Alt Space Alt Ctrl ← ↓ → 0 .'),
];
const layouts = { classic, compact, ps2, wide, l40, early700, noteCtrlLast, noteCtrlFirst, full };
const layoutUnits = { wide: 17.35, l40: 17, full: 23 };

/** A key tooling's rows and its row width in keys. */
export function keyTooling(name) {
  const rows = layouts[name];
  if (!rows) throw new Error(`Unknown keyboard tooling: ${name}`);
  return { rows, units: layoutUnits[name] ?? 15 };
}

const glass = { mono: '#65746b', blue: '#3e536a', dstn: '#505459', tft: '#403e43' };
const panelNames = { mono: 'monochrome LCD', blue: 'monochrome LCD', dstn: 'dual-scan colour LCD', tft: 'TFT colour LCD' };
const feature = (id, label, type, face, u, v, options = {}) =>
  ({ id, label, type, face, u, v, options, placement: 'estimated' });

function screenFor(diagonalIn, panel, aspect = [4, 3]) {
  return { diagonalIn, type: panelNames[panel], glass: glass[panel], aspect };
}

function bezelFor(lid, topShare = 0.4, offset = 0) {
  const { aspect: [x, y], diagonalIn } = lid.screen;
  const unit = diagonalIn * 25.4 / Math.hypot(x, y);
  const sides = lid.width - unit * x;
  const ends = lid.height - unit * y;
  return { left: sides / 2 + offset, right: sides / 2 - offset,
    top: ends * topShare, bottom: ends * (1 - topShare) };
}

function drives(list) {
  return list.map(([type, face, u, v = 0.5], i) => feature(`drive-${i}`,
    type === 'diskette' ? '3½-inch diskette drive' : 'Optical drive tray', type, face, u, v));
}

/**
 * Mouldings on the base that stand between the display's hinges: the console
 * and any corner posts, given as fractions of the width. The display is notched
 * round them, so they stay inside the circle its notch sweeps about the hinge
 * axis, and within that are as tall as the shut display. An axis nearer the
 * deck (`lid.axisHeight`) lets the console stand forward of the open display.
 *
 * `consoleFoot` runs a sloping console's face on, under the bezel, to a foot
 * that far forward of the axis. The bezel then stops short of the foot, while
 * the back of the display still follows the console's top round. Posts beside
 * such a console keep an upright front.
 */
function fitHingeBlocks(spec, e, lid) {
  const axis = lid.axisHeight ?? lid.thickness / 2;
  const above = lid.thickness - axis - 0.2;
  const foot = e.consoleFoot;
  const reach = above + 0.55;
  lid.panelInset = foot ? foot + 1 : reach + 0.45;
  const chord = (d, r = reach) => Math.sqrt(r ** 2 - d ** 2);
  const top = axis + above, front = foot ?? reach * 0.93, rear = lid.hingeOffset - 0.2;
  // Behind the swept circle, a deep console falls away below the open display.
  const lean = ((lid.maxAngle ?? 140) - 90) * Math.PI / 180;
  const back = Math.min(top - 1, rear < front ? axis + chord(rear)
    : axis + (reach - rear * Math.sin(lean)) / Math.cos(lean));
  lid.blockProfile = [[-rear, 0], [front, 0], [front, e.consoleSlope ? 2 : Math.min(axis + chord(front), top - 1)],
    [chord(above), top], [-Math.min(chord(above), rear - 0.5), top], [-rear, back]];
  lid.notchRadius = reach + 0.25;
  if (foot) {
    // As far forward as leaves no slot between a post and the display's back.
    const post = Math.min(foot, Math.hypot(above, above - 0.5)), face = post * 0.93;
    lid.postProfile = [[-rear, 0], [face, 0], [face, axis + chord(face, post)],
      [chord(above, post), top], [-Math.min(chord(above, post), rear - 0.5), top], [-rear, back]];
    lid.postNotchRadius = post + 0.25;
  }
  const bank = spec.features.find((f) => f.type === 'console-bank');
  const [a, b] = e.console.map((x) => x * lid.width);
  lid.blocks = [...(e.posts ?? []).map((p) => [p[0] * lid.width, p[1] * lid.width, false]), [a, b, Boolean(bank)]]
    .sort((p, q) => p[0] - q[0]);
  if (bank) {
    spec.features = spec.features.map((f) => (f === bank ? { ...f,
      u: 0.5 + ((a + b) / 2 - lid.width / 2) / spec.chassis.width, v: lid.hingeOffset / spec.chassis.depth,
      options: { ...f.options, width: b - a, profile: lid.blockProfile } } : f));
  }
}

/** Resolve one retail configuration without mutating the spec (or other models). */
export function resolveConfiguration(source, id = source.configurations[0].id) {
  const config = source.configurations.find((c) => c.id === id);
  if (!config) throw new Error(`Unknown configuration ${id} for MT ${source.mt}`);
  const chassis = { ...source.chassis, ...config.chassis };
  const spec = { ...source, chassis, viewDirection: config.viewDirection ?? source.viewDirection, configuration: id, shownAs: config.label,
    exteriorOnly: Boolean(source.exterior || source.slate),
    interior: source.interiors?.find((layout) => !layout.variants || layout.variants.includes(id)) };
  if (source.slate || source.unit) return spec;
  const e = source.exterior && { ...source.exterior, ...config.exterior };
  const lid = { ...source.lid, ...config.lid };
  if (config.closed != null) chassis.height = config.closed - lid.thickness;
  if (config.depth) chassis.depth = config.depth;
  if (config.width) chassis.width = config.width;
  if (e || config.panel) {
    const [inches, type, aspect] = config.panel ?? e.panel;
    lid.screen = screenFor(inches, type, aspect);
  }
  if (e || config.depth || config.width) {
    lid.width = chassis.width - (e?.lidInset ?? 0);
    // Far enough in that the display's rounded hinge end stays over the base when shut.
    lid.hingeOffset = e?.hingeOffset ?? lid.hingeOffset ?? Math.max(8, (lid.thickness ?? 0) / 2);
    lid.height = chassis.depth - lid.hingeOffset - (e?.lidFrontInset ?? 2);
  }
  if (e || config.panel || config.depth || config.width) {
    lid.bezel = config.lid?.bezel ?? bezelFor(lid, e?.topShare ?? 0.4, e?.screenOffset ?? 0);
  }
  spec.lid = lid;
  if (lid.features) lid.features = lid.features.filter((f) => !f.configurations || f.configurations.includes(id));
  if (!e) {
    // The 760 service rig is documented for the reference configuration. Its
    // other exteriors keep the tilt mechanism, not a conjectural removal order.
    if (config !== source.configurations[0] && source.mt === '9546') {
      spec.exteriorOnly = true;
      spec.parts = [];
      if (config.floppy) spec.features = source.features.filter((f) => f.id !== 'cd-rom-eject-button')
        .map((f) => f.id === 'drive-bay' ? { ...f, type: 'diskette', label: 'Diskette drive' } : f);
    }
    return spec;
  }
  spec.exterior = e;
  lid.penFrame = e.penFrame;
  lid.projector = e.projector;
  lid.barrels = e.barrels;
  const width = lid.width;
  lid.knuckles = { radius: lid.thickness / 2,
    spans: (e.hinges ?? [[0.035, 0.15], [0.85, 0.965]]).map(([a, b]) => [a * width, b * width]) };
  const rows = layouts[e.keys];
  if (!rows) throw new Error(`Unknown keyboard tooling: ${e.keys}`);
  const units = layoutUnits[e.keys] ?? 15;
  const stick = e.point === 'stick';
  const drop = rows[rows.length - 1].cursorPad?.drop ?? 0;
  const keyboard = { width: e.keyWidth, frontLip: drop && drop * e.keyWidth / units, surround: e.keySurround, profile: e.keyProfile, rows, units, trackpoint: stick
    ? { x: 6.75, row: rows.findIndex((r) => r.legends.startsWith('Shift Z')), label: 'TrackPoint', section: e.section, placement: 'estimated' } : false };
  spec.deck = { keyboard, palmrestDepth: e.palm, keyboardDrop: 5.8 };
  const groups = (source.featureGroups ?? []).filter((g) => g.variants.includes(id));
  spec.features = [...(source.features ?? []), ...groups.flatMap((g) => g.features ?? []),
    ...(config.features ?? []), ...drives(e.drives ?? [])];
  if (e.console) fitHingeBlocks(spec, e, lid);
  if (stick) {
    const fromKeys = e.buttonPocket ? 1 + e.buttonPocket.depth / 2 - (e.buttonPocket.forward ?? 0) : 8;
    const v = 1 - Math.max(7, e.palm - fromKeys) / chassis.depth;
    if (['split', 'lip', 'red-lip'].includes(e.buttons)) {
      const lip = e.buttons !== 'split', red = e.buttons === 'red-lip';
      for (const [i, x] of (lip ? [0.44, 0.53] : [0.40, 0.53]).entries()) {
        spec.features.push(feature(`click-${i}`, `${i ? 'Right' : 'Left'} pointing-stick button`,
          'button', 'front', x, lip ? 0.85 : 0.51, { width: red ? 26 : 24, height: 5, depth: 1.4, material: red ? 'red' : 'caseSoft' }));
      }
    } else {
      const oval = e.buttons === 'oval';
      const scroll = oval || e.buttons === 'three';
      spec.features.push(feature('clicks', 'TrackPoint buttons', 'click-buttons', 'top', oval ? 0.5 : 0.47, v,
        { width: oval ? 31 : scroll ? 24 : 29, depth: oval ? 14 : 10,
          stripe: e.buttons === 'plain' ? 0 : 1.8, scroll, oval }));
    }
  }
  if (e.point === 'ball') spec.features.push(feature('trackball', 'Integrated trackball', 'trackball', 'top', 0.91, e.ballV));
  const badge = e.badge ?? 'badge';
  if (e.palmBadge) spec.features.push(feature('palm-badge', 'Case badge', badge, 'top', 0.91, 0.92, { width: 17 }));
  lid.features = [...(lid.features ?? []), ...groups.flatMap((g) => g.lidFeatures ?? [])];
  if (!lid.features.some((f) => f.id === 'cover-badge')) {
    lid.features.push(feature('cover-badge', 'Outer lid badge', badge, 'back', 0.11, 0.86, { width: 19 }));
  }
  if (e.bezelBadge) lid.features.push(feature('bezel-badge', 'Bezel badge', badge, 'front',
    ...e.bezelBadge, { width: badge === 'ps2-badge' ? 21 : 15, angle: badge === 'ps2-badge' ? 0 : 20 }));
  if (e.penFrame) lid.features.push(feature('pen', 'Digitizer pen in the display frame', 'stylus',
    'front', 0.047, 0.47, { length: 109 }));
  if (e.projector) lid.features.push(feature('projection-cover', 'Removable projection back',
    'projection-cover', 'back', 0.5, 0.5, { width: width - 24, height: lid.height - 17 }));
  return spec;
}
