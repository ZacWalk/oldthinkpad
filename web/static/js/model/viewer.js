/**
 * Manual test harness for the ThinkPad model generator.
 *
 * Loads a machine spec, builds it, and exposes every rig parameter as a control
 * so generated geometry can be checked against the reference diagrams by eye.
 */
import * as THREE from 'three';
import { OrbitControls } from '../vendor/OrbitControls.js';
import { buildMachine } from './generator.js';

const el = (id) => document.getElementById(id);
const viewport = el('viewport');

const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
renderer.outputColorSpace = THREE.SRGBColorSpace;
viewport.appendChild(renderer.domElement);

const scene = new THREE.Scene();
scene.background = new THREE.Color(0x15171a);

const camera = new THREE.PerspectiveCamera(38, 1, 1, 5000);
camera.position.set(360, 260, 430);

const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
controls.dampingFactor = 0.08;
controls.target.set(0, 20, 0);

scene.add(new THREE.HemisphereLight(0xdfe8f5, 0x232323, 1.5));
const key = new THREE.DirectionalLight(0xffffff, 2.1);
key.position.set(320, 480, 380);
scene.add(key);
const fill = new THREE.DirectionalLight(0xbcd2ff, 0.7);
fill.position.set(-380, 200, -260);
scene.add(fill);
const rim = new THREE.DirectionalLight(0xffffff, 0.5);
rim.position.set(0, 120, -520);
scene.add(rim);

const grid = new THREE.GridHelper(900, 30, 0x3a4048, 0x24282d);
grid.position.y = -30;
scene.add(grid);

const raycaster = new THREE.Raycaster();
const pointer = new THREE.Vector2();
let machine = null;
let wireframe = false;
const highlighted = new Set();

function disposeMachine() {
  if (!machine) return;
  scene.remove(machine.root);
  machine.root.traverse((o) => {
    if (o.geometry) o.geometry.dispose();
  });
  machine = null;
}

function frameModel() {
  const boxHelper = new THREE.Box3().setFromObject(machine.root);
  const size = boxHelper.getSize(new THREE.Vector3());
  const centre = boxHelper.getCenter(new THREE.Vector3());
  const radius = Math.max(size.x, size.y, size.z);
  const fit = radius / (2 * Math.tan(THREE.MathUtils.degToRad(camera.fov) / 2));
  controls.target.copy(centre);
  camera.position.copy(centre).add(
    new THREE.Vector3(fit * 0.85, fit * 0.65, fit * 1.15),
  );
  controls.update();
}

function renderPartList() {
  const list = el('part-list');
  list.innerHTML = '';
  machine.ordered.forEach((p) => {
    const row = document.createElement('li');
    row.dataset.partId = p.id;

    const cb = document.createElement('input');
    cb.type = 'checkbox';
    cb.checked = true;
    cb.addEventListener('change', () => machine.setPartVisible(p.id, cb.checked));

    const name = document.createElement('button');
    name.type = 'button';
    name.className = 'part-name';
    name.textContent = p.meta.name;
    name.addEventListener('click', () => selectPart(p.id));

    const order = document.createElement('span');
    order.className = 'part-order';
    order.textContent = p.meta.order ?? '';

    row.append(cb, name, order);
    list.appendChild(row);
  });
  el('part-count').textContent = machine.ordered.length;
}

function setHighlight(object, on) {
  object.traverse((o) => {
    if (!o.isMesh) return;
    if (on) {
      if (!o.userData._mat) o.userData._mat = o.material;
      o.material = new THREE.MeshStandardMaterial({
        color: 0x2f7fd0, emissive: 0x1b4f88, emissiveIntensity: 0.6, roughness: 0.4,
      });
    } else if (o.userData._mat) {
      o.material = o.userData._mat;
      delete o.userData._mat;
    }
  });
}

function clearHighlights() {
  highlighted.forEach((o) => setHighlight(o, false));
  highlighted.clear();
}

function describe(meta) {
  const info = el('selection');
  if (!meta) {
    info.innerHTML = '<p class="muted">Click a part in the viewport or the list.</p>';
    return;
  }
  const rows = [
    ['Name', meta.name],
    ['Id', meta.id],
    meta.order != null ? ['Removal order', meta.order] : null,
    meta.callout != null ? ['Callout', `${meta.view ?? ''} #${meta.callout}`] : null,
    meta.fru ? ['FRU', meta.fru] : null,
    meta.placement ? ['Placement', meta.placement] : null,
    meta.note ? ['Note', meta.note] : null,
  ].filter(Boolean);

  const mt = machine.spec.mt;
  const link = meta.section
    ? `<p><a href="/parts/${mt}#${meta.section}" target="_blank" rel="noopener">Open service section &rarr;</a></p>`
    : '';
  info.innerHTML = `<dl>${rows
    .map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`)
    .join('')}</dl>${link}`;
}

function selectPart(id) {
  clearHighlights();
  const p = machine.parts.find((x) => x.id === id);
  const node = p ? p.object : machine.featureNodes.find((f) => f.userData.partId === id);
  if (!node) return;
  setHighlight(node, true);
  highlighted.add(node);
  describe(p ? p.meta : node.userData.meta);
  document.querySelectorAll('#part-list li').forEach((li) => {
    li.classList.toggle('selected', li.dataset.partId === id);
  });
}

function onPointerDown(event) {
  const rect = renderer.domElement.getBoundingClientRect();
  pointer.x = ((event.clientX - rect.left) / rect.width) * 2 - 1;
  pointer.y = -((event.clientY - rect.top) / rect.height) * 2 + 1;
  raycaster.setFromCamera(pointer, camera);
  const hits = raycaster.intersectObject(machine.root, true);
  if (!hits.length) return;
  let node = hits[0].object;
  while (node && !node.userData.partId) node = node.parent;
  if (node) selectPart(node.userData.partId);
}

function applyWireframe() {
  machine.root.traverse((o) => {
    if (o.isMesh && o.material) o.material.wireframe = wireframe;
  });
}

async function load(mt) {
  const res = await fetch(`/api/models/${mt}.json`);
  if (!res.ok) {
    el('spec-meta').textContent = `No spec for MT ${mt}`;
    return;
  }
  const spec = await res.json();
  disposeMachine();
  clearHighlights();
  machine = buildMachine(spec);
  scene.add(machine.root);

  el('spec-meta').innerHTML = `
    <strong>${spec.model}</strong> &middot; MT ${spec.mt} &middot; ${spec.year}<br>
    ${spec.chassis.width} &times; ${spec.chassis.depth} &times; ${spec.chassis.height} mm
    &middot; ${spec.lid.screen?.diagonalIn ?? '?'}&Prime; ${spec.lid.screen?.type ?? ''}<br>
    <span class="muted">chassis: ${spec.confidence?.chassis ?? 'unknown'} &middot;
    placement: ${spec.confidence?.featurePlacement ?? 'unknown'}</span>
    <br><a href="${spec.page}" target="_blank" rel="noopener">Service reference &rarr;</a>`;

  const mech = spec.mechanisms ?? [];
  el('mechanisms').textContent = mech.length
    ? mech.map((m) => `${m.type} (driven by ${m.driver})`).join(', ')
    : 'none';

  el('lid').value = machine.getLidAngle();
  el('lid-value').textContent = `${machine.getLidAngle()}\u00b0`;
  el('explode').value = 0;
  el('explode-value').textContent = '0%';

  renderPartList();
  describe(null);
  applyWireframe();
  frameModel();
}

el('machine').addEventListener('change', (e) => load(e.target.value));
el('lid').addEventListener('input', (e) => {
  const v = Number(e.target.value);
  machine.setLidAngle(v);
  el('lid-value').textContent = `${v}\u00b0`;
});
el('explode').addEventListener('input', (e) => {
  const v = Number(e.target.value);
  machine.setExplode(v / 100);
  el('explode-value').textContent = `${v}%`;
});
el('wireframe').addEventListener('change', (e) => {
  wireframe = e.target.checked;
  applyWireframe();
});
el('show-features').addEventListener('change', (e) => {
  machine.setFeaturesVisible(e.target.checked);
});
el('grid').addEventListener('change', (e) => { grid.visible = e.target.checked; });
el('reframe').addEventListener('click', frameModel);
renderer.domElement.addEventListener('pointerdown', onPointerDown);

function resize() {
  const w = viewport.clientWidth;
  const h = viewport.clientHeight;
  renderer.setSize(w, h, false);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
}
window.addEventListener('resize', resize);
resize();

renderer.setAnimationLoop(() => {
  controls.update();
  renderer.render(scene, camera);
});

load(el('machine').value);
