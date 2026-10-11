// Workbench only. The inline portraits have a separate interaction model.
const el = (id) => document.getElementById(id);
const bench = el('workbench'), viewport = el('viewport'), rail = el('machine-rail');
const placeholder = el('viewer-placeholder'), tools = el('model-tools'), tip = el('part-tip');
let active = rail.querySelector('[aria-current]');
let THREE, studio, buildMachine, scene, camera, renderer, controls, shadow, raycaster;
let machine, source, request, retryLoad, fatal = false, cutaway = false;
let selected, hover, pointerStart;
const pointers = new Set();
const nodes = new Map();
const pressed = (id, on) => el(id).setAttribute('aria-pressed', String(on));
const message = (text) => { el('viewer-status').textContent = text; };

function showPoster() {
  const image = placeholder.querySelector('img'), thumb = active.querySelector('img');
  image.srcset = thumb.srcset;
  image.src = thumb.src;
  image.alt = `Reference reconstruction of ${active.dataset.pictured}`;
  el('poster-caption').textContent = el('pictured').textContent = active.dataset.pictured;
  el('poster-reference').href = active.dataset.page;
  updateServiceLink(null);
  placeholder.hidden = false;
  if (renderer) renderer.domElement.hidden = true;
}

// The service page for the machine, opened at the selected part's section when it has one.
function updateServiceLink(node) {
  const link = el('service-page'), machineName = active.getAttribute('aria-label');
  const meta = node?.userData.meta;
  let label = `Open the ${machineName} service page`;
  if (meta?.section) {
    link.href = `${active.dataset.page}#${encodeURIComponent(meta.section)}`;
    link.dataset.part = meta.id;
    label = `Open ${meta.name} in the ${machineName} service page`;
  } else {
    link.href = active.dataset.page;
    delete link.dataset.part;
  }
  link.setAttribute('aria-label', label);
  link.title = label;
}

function updateLocation() {
  const url = new URL(location.href);
  url.searchParams.set('mt', machine.spec.mt);
  if (machine.spec.configuration !== source.configurations[0].id) url.searchParams.set('variant', machine.spec.configuration);
  else url.searchParams.delete('variant');
  if (selected) url.searchParams.set('part', selected.userData.partId);
  else url.searchParams.delete('part');
  try { history.replaceState(null, '', url); }
  catch (error) { console.warn('Cannot update the workbench link:', error); }
}

function clearSelection() {
  if (selected) selected.traverse((node) => {
    if (!node.userData.originalMaterial) return;
    node.material.dispose();
    node.material = node.userData.originalMaterial;
    delete node.userData.originalMaterial;
  });
  selected = hover = null;
  tip.hidden = true;
  updateServiceLink(null);
}

function visible(node) {
  for (let n = node; n; n = n.parent) if (!n.visible) return false;
  return true;
}

function showTip(node, x = 12, y = viewport.clientHeight - 80) {
  if (!node) { tip.hidden = true; return; }
  const meta = node.userData.meta;
  tip.replaceChildren(document.createTextNode(meta.name));
  const detail = [meta.callout != null && `${meta.view ?? 'Item'} #${meta.callout}`, meta.fru && `FRU ${meta.fru}`].filter(Boolean);
  if (detail.length) {
    const line = document.createElement('small');
    line.textContent = detail.join(' · ');
    tip.append(line);
  }
  tip.hidden = false;
  positionTip(x, y);
}

function positionTip(x, y) {
  tip.style.left = `${Math.max(4, Math.min(x + 12, viewport.clientWidth - tip.offsetWidth - 5))}px`;
  tip.style.top = `${Math.max(4, Math.min(y + 14, viewport.clientHeight - tip.offsetHeight - 5))}px`;
}

function select(node, x, y) {
  clearSelection();
  if (node) {
    selected = node;
    node.traverse((mesh) => {
      if (!mesh.isMesh) return;
      mesh.userData.originalMaterial = mesh.material;
      mesh.material = mesh.material.clone();
      mesh.material.emissive.setHex(0x19446d);
    });
    showTip(node, x, y);
  }
  updateServiceLink(selected);
  updateLocation();
}

function disposeMachine() {
  clearSelection();
  nodes.clear();
  if (!machine) return;
  scene.remove(machine.root);
  const geometries = new Set();
  machine.root.traverse((node) => { if (node.geometry) geometries.add(node.geometry); });
  geometries.forEach((g) => g.dispose());
  machine.disposeFinish();
  shadow.visible = false;
  machine = null;
}

function frameModel(preserveDirection = false) {
  if (!machine) return;
  const direction = preserveDirection === true ? camera.position.clone().sub(controls.target) : undefined;
  controls.target.copy(studio.fitCamera(camera, machine, false, cutaway, direction));
  controls.update();
}

function resize() {
  const w = viewport.clientWidth, h = viewport.clientHeight;
  if (!w || !h) return;
  renderer.setSize(w, h, false);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
  frameModel();
}

function setLid(value) {
  machine.setLidAngle(value);
  const angle = machine.getLidAngle();
  el('lid').value = angle;
  el('lid-value').textContent = `${angle}°`;
  el('lid').setAttribute('aria-valuetext', `${angle} degrees`);
}

function setExplodeValue(percent) {
  el('explode').value = String(percent);
  el('explode-value').textContent = `${percent}%`;
  el('explode').setAttribute('aria-valuetext', `${percent} percent separated`);
}

function setCutaway(on) {
  clearSelection();
  cutaway = on;
  // The exploded view opens fully separated, like the parts-list drawing.
  if (on) setExplodeValue(100);
  machine.setCutaway(on, Number(el('explode').value) / 100);
  pressed('normal-view', !on);
  pressed('interior-view', on);
  el('lid-tool').hidden = on || !machine.spec.lid;
  el('explode-tool').hidden = !on;
  frameModel();
}

function prepareTools() {
  machine.root.traverse((node) => { if (node.userData.meta) nodes.set(node.userData.partId, node); });
  el('variant-list').hidden = source.configurations.length < 2;
  el('variant-list').replaceChildren(...source.configurations.map((c) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.textContent = c.id.toUpperCase();
    b.title = c.label;
    b.setAttribute('aria-label', c.label);
    b.setAttribute('aria-pressed', String(c.id === machine.spec.configuration));
    b.addEventListener('click', () => {
      if (c.id !== machine.spec.configuration) load(active, c.id);
    });
    return b;
  }));
  setExplodeValue(0);
  if (machine.spec.lid) {
    el('lid').max = machine.maxLidAngle;
    setLid(machine.getLidAngle());
  }
  setCutaway(cutaway);
}

function fail(text, error, permanent = false) {
  fatal = permanent;
  if (permanent) {
    request?.abort();
    renderer?.setAnimationLoop(null);
  }
  if (controls) controls.enabled = false;
  tools.hidden = true;
  clearSelection(); showPoster();
  viewport.setAttribute('aria-busy', 'false');
  message(text);
  el('viewer-retry').textContent = permanent ? 'Reload viewer' : 'Try again';
  el('viewer-retry').hidden = false;
  console.warn('ThinkPad workbench:', error);
}

async function load(link, variant = null, partId = null, notice = '') {
  request?.abort();
  const current = new AbortController();
  request = current;
  retryLoad = () => load(link, variant, partId, notice);
  const timer = setTimeout(() => current.abort(), 15000);
  active.removeAttribute('aria-current');
  active = link;
  active.setAttribute('aria-current', 'true');
  active.scrollIntoView({ block: 'nearest' });
  controls.enabled = false;
  tools.hidden = true;
  disposeMachine(); showPoster();
  viewport.setAttribute('aria-busy', 'true');
  el('viewer-retry').hidden = true;
  message('Loading model…');
  try {
    const mt = active.dataset.mt;
    if (source?.mt !== mt) {
      const response = await fetch(`/api/models/${encodeURIComponent(mt)}.json`, { signal: current.signal });
      if (!response.ok) throw new Error(`Model request returned HTTP ${response.status}`);
      const data = await response.json();
      if (current !== request || fatal) return;
      if (data.mt !== mt || !data.configurations?.length) throw new Error('Unexpected model specification');
      source = data;
    }
    if (variant && !source.configurations.some((c) => c.id === variant)) {
      variant = null;
      notice = 'Configuration unavailable. Showing the reference model.';
    }
    machine = buildMachine(source, variant ?? source.configurations[0].id);
    scene.add(machine.root);
    studio.groundShadow(shadow, machine);
    prepareTools();
    el('pictured').textContent = machine.spec.shownAs;
    renderer.domElement.setAttribute('aria-label', `3D model of ${machine.spec.shownAs}`);
    renderer.domElement.hidden = false;
    placeholder.hidden = true;
    viewport.setAttribute('aria-busy', 'false');
    tools.hidden = false;
    controls.enabled = true;
    if (variant) el('variant-list').querySelector('[aria-pressed="true"]').focus({ preventScroll: true });
    el('variant-list').querySelector('[aria-pressed="true"]').scrollIntoView({ block: 'nearest', inline: 'nearest' });
    if (partId && machine.internalParts?.some((p) => p.id === partId)) setCutaway(true);
    if (partId && !nodes.has(partId)) notice = 'The linked part was not found in this model.';
    if (partId && nodes.has(partId) && !visible(nodes.get(partId))) setCutaway(false);
    select(nodes.get(partId));
    message(notice);
  } catch (error) {
    if (request !== current || fatal) return;
    disposeMachine();
    fail(current.signal.aborted ? 'Model request timed out. Try again or choose another machine.'
      : 'Could not load this model. Try again or choose another machine.', error);
  } finally { clearTimeout(timer); }
}

function hitAt(x, y, rect) {
  raycaster.setFromCamera({ x: 2 * x / rect.width - 1, y: 1 - 2 * y / rect.height }, camera);
  const hit = raycaster.intersectObject(machine.root).find(({ object }) => visible(object));
  let node = hit?.object;
  while (node && !node.userData.meta) node = node.parent;
  return node;
}

function bindCanvas(canvas) {
  let pending, frame = 0;
  const hideHover = () => {
    pending = hover = null;
    showTip(selected);
  };
  const inspect = (event, pin) => {
    if (!controls.enabled || !machine) return;
    const rect = canvas.getBoundingClientRect(), x = event.clientX - rect.left, y = event.clientY - rect.top;
    const node = hitAt(x, y, rect);
    if (pin) select(node, x, y);
    else if (node !== hover) { hover = node; showTip(node ?? selected, x, y); }
    else if (node) positionTip(x, y);
  };
  canvas.addEventListener('pointermove', (event) => {
    if (event.pointerType === 'touch' || pointers.size || event.buttons || !controls.enabled) return;
    pending = event;
    if (!frame) frame = requestAnimationFrame(() => { frame = 0; if (pending) inspect(pending, false); });
  });
  canvas.addEventListener('pointerleave', hideHover);
  canvas.addEventListener('pointerdown', (event) => {
    hideHover();
    pointers.add(event.pointerId);
    pointerStart = pointers.size === 1 && event.button === 0 ? event : null;
  });
  canvas.addEventListener('pointerup', (event) => {
    pointers.delete(event.pointerId);
    if (pointerStart?.pointerId === event.pointerId &&
        Math.hypot(event.clientX - pointerStart.clientX, event.clientY - pointerStart.clientY) < 5) inspect(event, true);
    pointerStart = null;
  });
  canvas.addEventListener('pointercancel', (event) => { pointers.delete(event.pointerId); pointerStart = null; hideHover(); });
  canvas.addEventListener('keydown', (e) => {
    if (e.altKey || e.ctrlKey || e.metaKey || !controls.enabled) return;
    const step = Math.PI / 8;
    const moves = { ArrowLeft: [-step], ArrowRight: [step], ArrowUp: [0, -step / 2], ArrowDown: [0, step / 2],
      '+': [0, 0, 0.85], '=': [0, 0, 0.85], '-': [0, 0, 1.18] };
    if (e.key === 'Home') frameModel();
    else if (Object.hasOwn(moves, e.key)) studio.orbitStep(camera, controls, ...moves[e.key]);
    else return;
    e.preventDefault(); hideHover();
  });
  controls.addEventListener('start', hideHover);
  canvas.addEventListener('webglcontextlost', (e) => {
    e.preventDefault(); fail('The graphics context was lost. Reload to restart 3D.', e, true);
  });
}

function bindTools() {
  rail.addEventListener('click', (e) => {
    const link = e.target.closest('[data-mt]');
    if (!link || fatal || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    load(link);
  });
  el('lid').addEventListener('input', (e) => { setLid(Number(e.target.value)); });
  el('explode').addEventListener('input', (e) => {
    machine.setCutaway(true, Number(e.target.value) / 100);
    setExplodeValue(Number(e.target.value));
    frameModel(true);
  });
  for (const [id, on] of [['normal-view', false], ['interior-view', true]]) {
    el(id).addEventListener('click', () => { if (cutaway !== on) { setCutaway(on); updateLocation(); } });
  }
  el('reframe').addEventListener('click', () => frameModel());
}

async function initialise() {
  message('Preparing the 3D viewer…');
  viewport.setAttribute('aria-busy', 'true');
  const modules = await Promise.all([import('three'), import('../vendor/OrbitControls.js'), import('./generator.js'), import('./studio.js')]);
  THREE = modules[0];
  ({ buildMachine } = modules[2]);
  studio = modules[3];
  renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 2));
  const canvas = renderer.domElement;
  canvas.tabIndex = 0;
  canvas.setAttribute('role', 'img');
  canvas.setAttribute('aria-describedby', 'viewer-instructions');
  viewport.append(canvas);
  scene = new THREE.Scene();
  camera = new THREE.PerspectiveCamera(studio.LENS, 1, 1, 5000);
  camera.position.set(360, 260, 430);
  controls = new modules[1].OrbitControls(camera, canvas);
  controls.enableDamping = !matchMedia('(prefers-reduced-motion: reduce)').matches;
  controls.minDistance = 60;
  controls.maxDistance = 3500;
  raycaster = new THREE.Raycaster();
  shadow = studio.lightStudio(scene);
  bindTools(); bindCanvas(canvas);
  new ResizeObserver(resize).observe(viewport);
  resize();
  renderer.setAnimationLoop(() => {
    try { controls.update(); studio.setDepthRange(camera, controls.target); renderer.render(scene, camera); }
    catch (error) { fail('The graphics preview stopped. Reload to restart 3D.', error, true); }
  });
  const params = new URLSearchParams(location.search);
  const valid = !params.has('mt') || params.get('mt') === active.dataset.mt;
  await load(active, valid && params.get('variant'), valid && params.get('part'), valid ? '' : 'Machine unavailable. Showing the default model.');
}

document.addEventListener('keydown', (e) => {
  if (e.key !== 'Escape') return;
  if (machine) select(null);
});
const full = el('fullscreen');
full.hidden = !document.fullscreenEnabled;
full.addEventListener('click', async () => {
  try {
    if (document.fullscreenElement === bench) await document.exitFullscreen();
    else await bench.requestFullscreen();
  } catch (error) {
    message('Full screen is unavailable in this window.'); console.warn('Workbench fullscreen:', error);
  }
});
document.addEventListener('fullscreenchange', () => {
  const on = document.fullscreenElement === bench;
  pressed('fullscreen', on);
  full.title = on ? 'Exit full screen' : 'Full screen';
  full.setAttribute('aria-label', full.title);
});
el('viewer-retry').addEventListener('click', () => { if (fatal) location.reload(); else retryLoad(); });
initialise().catch((error) => fail('Interactive 3D is unavailable. Browse the still models or reload to try again.', error, true));
