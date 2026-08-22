/**
 * Progressive-enhancement workbench for the local, approximate ThinkPad models.
 * The service-reference links in the page remain usable if rendering fails.
 */
const el = (id) => document.getElementById(id);
const viewport = el('viewport');
const machineSelect = el('machine');
const status = el('viewer-status');
const placeholder = el('viewer-placeholder');
const retry = el('viewer-retry');

let THREE;
let buildMachine;
let studio;
let renderer;
let scene;
let camera;
let controls;
let grid;
let shadow;
let machine = null;
let reloadRequired = false;
let loadGeneration = 0;
let pendingRequest = null;
let loadedSpec = null;
let retrySelection;
let pointerStart = null;
const activePointers = new Set();
const highlighted = new Set();
const selectable = new Map();

function textElement(tag, text, className) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
}

// A link whose arrow is decorative, so screen readers hear only the words.
function arrowLink(text, href) {
  const link = document.createElement('a');
  link.href = href;
  const arrow = textElement('span', ' →');
  arrow.setAttribute('aria-hidden', 'true');
  link.append(text, arrow);
  return link;
}

// The site's canonical machine name, from the option the page rendered.
function machineName(spec) {
  return machineSelect.selectedOptions[0]?.dataset.name || spec?.model || 'This model';
}

function enableModelControls(enabled) {
  el('rig-controls').disabled = !enabled || !machine?.spec.lid;
  el('view-controls').disabled = !enabled;
  el('service-controls').disabled = !enabled || !machine?.ordered.length;
  el('configuration').disabled = !enabled;
  if (controls) controls.enabled = enabled;
  document.querySelectorAll('#part-list input, #part-list button, #feature-list button')
    .forEach((control) => { control.disabled = !enabled; });
}

function showPoster() {
  const option = machineSelect.selectedOptions[0];
  const image = placeholder.querySelector('img');
  const small = new URL(`${option.value}-360.webp`, image.src);
  const large = new URL(`${option.value}-720.webp`, image.src);
  image.srcset = `${small} 360w, ${large} 720w`;
  image.src = small;
  image.alt = `Reference reconstruction of the ${option.dataset.pictured}`;
  el('poster-caption').textContent = `Pictured: ${option.dataset.pictured}.`;
  el('poster-reference').href = `/parts/${option.value}`;
  el('poster-reference').textContent = `Service reference for ${option.dataset.name}`;
  placeholder.hidden = false;
  renderer?.domElement.setAttribute('aria-hidden', 'true');
}

function reportFailure(message, error, fatal = false) {
  if (fatal) {
    reloadRequired = true;
    loadGeneration += 1;
    pendingRequest?.abort();
    renderer?.setAnimationLoop(null);
    machineSelect.disabled = true;
  }
  enableModelControls(false);
  resetDetails();
  el('spec-meta').replaceChildren(textElement('p', 'Model details are unavailable.', 'mw-note'));
  viewport.setAttribute('aria-busy', 'false');
  status.textContent = message;
  showPoster();
  retry.hidden = false;
  retry.textContent = fatal ? 'Reload viewer' : 'Try again';
  if (error) console.warn('ThinkPad viewer:', error);
}

function setHighlight(object, on) {
  object.traverse((node) => {
    if (!node.isMesh) return;
    if (on) {
      node.userData.originalMaterial = node.material;
      node.material = node.material.clone();
      node.material.color.lerp(new THREE.Color(0x2f7fd0), 0.65);
      node.material.emissive.setHex(0x1b4f88);
      node.material.emissiveIntensity = 0.6;
    } else if (node.userData.originalMaterial) {
      node.material.dispose();
      node.material = node.userData.originalMaterial;
      delete node.userData.originalMaterial;
    }
  });
}

function clearHighlights() {
  highlighted.forEach((object) => setHighlight(object, false));
  highlighted.clear();
}

function disposeMachine() {
  clearHighlights();
  selectable.clear();
  if (!machine) return;
  scene.remove(machine.root);
  const geometries = new Set();
  machine.root.traverse((node) => {
    if (node.geometry) geometries.add(node.geometry);
  });
  geometries.forEach((geometry) => geometry.dispose());
  machine.disposeFinish();
  shadow.visible = false;
  machine = null;
}

function frameModel() {
  if (!machine) return;
  controls.target.copy(studio.fitCamera(camera, machine, el('keyboard-view').checked));
  controls.update();
}

function moveCamera(azimuth = 0, polar = 0, zoom = 1) {
  if (!machine || !controls.enabled) return;
  studio.orbitStep(camera, controls, azimuth, polar, zoom);
}

function updateLocation(partId = '') {
  if (!machine) return;
  const url = new URL(window.location.href);
  url.searchParams.set('mt', machine.spec.mt);
  if (machine.spec.configuration !== loadedSpec.configurations[0].id) url.searchParams.set('variant', machine.spec.configuration);
  else url.searchParams.delete('variant');
  if (partId) url.searchParams.set('part', partId);
  else url.searchParams.delete('part');
  try {
    window.history.replaceState(null, '', url);
  } catch (error) {
    // The viewer can still work in a context that disallows history updates.
    console.warn('The model selection could not be added to the address.', error);
  }
}

function describe(meta) {
  const info = el('selection');
  info.closest('section').hidden = !meta;
  info.replaceChildren();
  if (!meta) {
    info.append(textElement('p', 'Select a part or feature in the model or the lists.', 'mw-note'));
    return;
  }
  const rows = [
    ['Name', meta.name],
    meta.order != null ? ['Removal order', meta.order] : null,
    meta.callout != null ? ['Callout', `${meta.view ?? ''} #${meta.callout}`.trim()] : null,
    meta.fru ? ['FRU', meta.fru] : null,
    meta.placement ? ['Placement', meta.placement] : null,
    meta.note ? ['Note', meta.note] : null,
  ].filter(Boolean);
  const details = document.createElement('dl');
  rows.forEach(([label, value]) => {
    details.append(textElement('dt', label), textElement('dd', value));
  });
  info.append(details);
  const source = document.createElement('p');
  if (meta.section) {
    source.append(arrowLink(
      `Service section for ${meta.name}`,
      `/parts/${encodeURIComponent(machine.spec.mt)}#${encodeURIComponent(meta.section)}`,
    ));
  } else {
    source.className = 'mw-note';
    source.textContent = 'No service section is linked for this selection.';
  }
  info.append(source);
  // The callout's own drawing, when it is not already the linked section.
  if (meta.legend && meta.legend !== meta.section) {
    const drawing = document.createElement('p');
    drawing.append(arrowLink(
      `${meta.view ? `${meta.view[0].toUpperCase()}${meta.view.slice(1)} view` : 'Location'} drawing, callout ${meta.callout}`,
      `/parts/${encodeURIComponent(machine.spec.mt)}#${encodeURIComponent(meta.legend)}`,
    ));
    info.append(drawing);
  }
}

function selectPart(id) {
  const part = selectable.get(id);
  if (!part || !machine) return false;
  clearHighlights();
  setHighlight(part.object, true);
  highlighted.add(part.object);
  describe(part.meta);
  document.querySelectorAll('#part-list li, #feature-list li').forEach((row) => {
    const selected = row.dataset.partId === id;
    row.classList.toggle('selected', selected);
    row.querySelector('button')?.setAttribute('aria-pressed', String(selected));
  });
  updateLocation(id);
  return true;
}

function selectionButton(part) {
  const name = textElement('button', part.meta.name || part.id, 'part-name');
  name.type = 'button';
  name.setAttribute('aria-pressed', 'false');
  name.setAttribute('aria-controls', 'selection');
  if (part.meta.order != null) {
    name.setAttribute('aria-label', `${part.meta.name}; removal order ${part.meta.order}`);
  }
  name.addEventListener('click', () => selectPart(part.id));
  return name;
}

function setPartVisible(id, visible) {
  machine.setPartVisible(id, visible);
  if (id === 'lcd-assembly') {
    el('keyboard-view').checked = !visible;
    const entry = el('part-list').querySelector('li[data-part-id="lcd-assembly"] input');
    if (entry) entry.checked = visible;
    frameModel();
  }
}

function renderPartLists() {
  const list = el('part-list');
  const features = el('feature-list');
  list.replaceChildren();
  features.replaceChildren();
  machine.root.traverse((object) => {
    if (object.userData.partId && object.userData.meta) {
      selectable.set(object.userData.partId, {
        id: object.userData.partId,
        object,
        meta: object.userData.meta,
      });
    }
  });
  machine.ordered.forEach((part) => {
    const row = document.createElement('li');
    row.dataset.partId = part.id;
    const checkbox = document.createElement('input');
    checkbox.type = 'checkbox';
    checkbox.checked = part.object.visible;
    checkbox.setAttribute('aria-label', `Show ${part.meta.name}`);
    checkbox.addEventListener('change', () => {
      if (machine) setPartVisible(part.id, checkbox.checked);
    });
    const order = textElement('span', part.meta.order ?? '', 'part-order');
    order.setAttribute('aria-hidden', 'true');
    row.append(checkbox, selectionButton(part), order);
    list.append(row);
  });
  const featureParts = [...selectable.values()].filter((part) => part.meta.isFeature);
  featureParts.forEach((part) => {
    const row = document.createElement('li');
    row.dataset.partId = part.id;
    row.append(selectionButton(part));
    features.append(row);
  });
  if (!machine.ordered.length) list.append(textElement('li', 'No removable parts are listed.', 'mw-list-placeholder'));
  if (!featureParts.length) features.append(textElement('li', 'No selectable features are listed.', 'mw-list-placeholder'));
  el('part-count').textContent = machine.ordered.length;
  el('feature-count').textContent = featureParts.length;
}

function applyWireframe() {
  if (!machine) return;
  machine.root.traverse((node) => {
    if (!node.isMesh) return;
    [node.material, node.userData.originalMaterial].filter(Boolean).forEach((material) => {
      const materials = Array.isArray(material) ? material : [material];
      materials.forEach((item) => { item.wireframe = el('wireframe').checked; });
    });
  });
}

function applyFeatures() {
  if (!machine) return;
  const visible = el('show-features').checked;
  machine.setFeaturesVisible(visible);
  selectable.forEach((part) => {
    if (part.meta.isFeature && !part.meta.structural) part.object.visible = visible;
  });
}

function showSpec(spec) {
  const info = el('spec-meta');
  const heading = document.createElement('p');
  heading.append(textElement('strong', spec.shownAs));
  const dimensions = textElement('p', `Model chassis: ${spec.chassis.width} × ${spec.chassis.depth} × ${spec.chassis.height} mm (approximate).`);
  const closed = spec.lid && (spec.exteriorOnly ? +(spec.chassis.height + spec.lid.thickness).toFixed(1) : spec.calibration?.published?.heightClosed);
  if (closed && closed !== spec.chassis.height) {
    dimensions.textContent = `Model chassis: ${spec.chassis.width} × ${spec.chassis.depth} × ${spec.chassis.height} mm, ${closed} mm with the lid closed (approximate).`;
  }
  const confidence = textElement(
    'p',
    `Chassis data: ${(spec.confidence?.chassis ?? 'unknown').replaceAll('-', ' ')}. Feature placement: ${(spec.confidence?.featurePlacement ?? 'unknown').replaceAll('-', ' ')}.`,
    'mw-note',
  );
  const source = document.createElement('p');
  source.append(arrowLink(`Service reference for ${machineName(spec)}`, `/parts/${encodeURIComponent(spec.mt)}`));
  info.replaceChildren(heading, dimensions);
  const screen = (spec.lid ?? spec.slate).screen;
  if (screen) {
    info.append(textElement('p', `Screen in model: ${screen.diagonalIn ?? 'unknown'}″ ${screen.type ?? ''}`.trim()));
  }
  info.append(confidence, source);
  const references = el('model-sources');
  references.closest('section').hidden = false;
  references.replaceChildren();
  (spec.sources ?? []).filter((s) => ['drawing', 'patent', 'web'].includes(s.kind)
    || (s.kind === 'pdf' && (spec.exterior || spec.slate))).forEach((s) => {
    const p = document.createElement('p');
    p.append(arrowLink(s.note, s.ref));
    references.append(p);
  });
  el('lid-spread').hidden = !spec.mechanisms?.some((m) => m.type === 'butterfly');
  el('rig-controls').hidden = !spec.lid;
  el('pen-pose').hidden = !spec.lid?.penFrame;
  el('service-controls').hidden = !machine.ordered.length;
  el('removable-parts').hidden = !machine.ordered.length;
  el('service-summary').textContent = machine.ordered.length ? 'Parts and disassembly' : 'Exterior features';
  el('pictured').textContent = `Showing: ${spec.shownAs}.`;
  el('pictured').hidden = false;
  el('service-tools').hidden = false;
  el('viewer-instructions').hidden = false;
}

function showLid(angle, pen = false) {
  if (pen) machine.setPenMode(true);
  else machine.setLidAngle(angle);
  el('pen-pose').setAttribute('aria-pressed', String(pen));
  const value = machine.getLidAngle();
  el('lid').value = value;
  el('lid-value').textContent = `${value}°`;
  el('lid').setAttribute('aria-valuetext', `${value} degrees`);
  const mechanisms = machine.spec.mechanisms ?? [];
  const butterfly = mechanisms.find((m) => m.type === 'butterfly');
  let help = mechanisms.some((m) => m.type === 'auto-tilt')
    ? 'Opening the lid raises the back of the keyboard and palm rest together.'
    : 'Move the slider to open and close the display.';
  if (butterfly) {
    if (value <= butterfly.spreadAngles[0]) help = 'Stowed: both stepped plates fit inside the case, with the right one two rows farther back.';
    else if (value < butterfly.spreadAngles[1]) help = 'Spreading: the two plates slide sideways. The right plate stays toward the hinge.';
    else if (value < butterfly.slideAngles[1]) help = 'Aligning: the left plate is in place. The right plate slides toward the typist to mesh the rows.';
    else help = 'Deployed: the rows mesh into a full-width keyboard that overhangs both sides. The TrackPoint and its buttons ride on the left plate.';
  }
  el('lid-help').textContent = pen ? 'Pen position: the panel is reversed on its horizontal pivots and folded face-up over the keyboard.' : help;
}

function resetDetails() {
  el('spec-meta').replaceChildren(textElement('p', 'Loading model details…', 'mw-note'));
  el('part-list').replaceChildren(textElement('li', 'Parts appear when the model loads.', 'mw-list-placeholder'));
  el('feature-list').replaceChildren(textElement('li', 'Features appear when the model loads.', 'mw-list-placeholder'));
  el('part-count').textContent = '0';
  el('feature-count').textContent = '0';
  el('model-sources').replaceChildren();
  el('model-sources').closest('section').hidden = true;
  el('pictured').hidden = true;
  el('configuration-picker').hidden = true;
  el('service-tools').hidden = true;
  el('rig-controls').hidden = true;
  el('viewer-instructions').hidden = true;
  el('keyboard-view').checked = false;
  el('lid-spread').hidden = true;
  el('lid-help').textContent = 'Opening the lid drives the keyboard mechanism.';
  describe(null);
}

async function load(mt, requestedPart = null, notice = '', variant = null) {
  const generation = ++loadGeneration;
  retrySelection = { mt, requestedPart, notice, variant };
  pendingRequest?.abort();
  const request = new AbortController();
  pendingRequest = request;
  let timedOut = false;
  const timeout = window.setTimeout(() => {
    timedOut = true;
    request.abort();
  }, 15000);
  enableModelControls(false);
  viewport.setAttribute('aria-busy', 'true');
  retry.hidden = true;
  status.textContent = `Loading model for MT ${mt}…`;
  showPoster();
  disposeMachine();
  resetDetails();
  try {
    let spec = loadedSpec;
    if (spec?.mt !== mt) {
      const response = await fetch(`/api/models/${encodeURIComponent(mt)}.json`, { signal: request.signal });
      if (!response.ok) throw new Error(`Model request returned HTTP ${response.status}.`);
      spec = await response.json();
    }
    if (generation !== loadGeneration) return;
    if (String(spec.mt) !== String(mt) || !spec.chassis || (!spec.lid && !spec.slate) || !spec.configurations?.length) {
      throw new Error('The model data is incomplete or belongs to another machine.');
    }
    loadedSpec = spec;
    const picker = el('configuration');
    picker.replaceChildren(...spec.configurations.map((c) => new Option(c.label, c.id)));
    if (variant && spec.configurations.some((c) => c.id === variant)) picker.value = variant;
    else if (variant) notice += ' The requested configuration is unavailable; showing the reference configuration.';
    el('configuration-picker').hidden = spec.configurations.length < 2;
    machine = buildMachine(spec, picker.value);
    scene.add(machine.root);
    showSpec(machine.spec);
    renderPartLists();
    if (machine.spec.lid) {
      el('lid').max = String(machine.maxLidAngle);
      showLid(machine.getLidAngle());
    }
    grid.position.y = machine.root.position.y - 2;
    studio.groundShadow(shadow, machine);
    el('explode').value = '0';
    el('explode-value').textContent = '0%';
    el('explode').setAttribute('aria-valuetext', 'Assembled, 0 percent');
    applyWireframe();
    applyFeatures();
    frameModel();
    const name = machineName(spec);
    renderer.domElement.setAttribute('aria-label', `3D model of the ${machine.spec.shownAs}. Use the view controls to rotate or zoom.`);
    renderer.domElement.removeAttribute('aria-hidden');
    enableModelControls(true);
    viewport.setAttribute('aria-busy', 'false');
    placeholder.hidden = true;
    status.textContent = `${name} loaded. ${notice}`.trim();
    if (requestedPart && !selectPart(requestedPart)) {
      status.textContent += ' The linked part was not found in this model.';
      updateLocation();
    } else if (!requestedPart) {
      updateLocation();
    }
  } catch (error) {
    if (generation !== loadGeneration) return;
    disposeMachine();
    reportFailure(
      `${timedOut ? 'The request timed out' : `Could not load MT ${mt}`}. Try again, choose another machine, or use a service reference below.`,
      error,
    );
  } finally {
    window.clearTimeout(timeout);
    if (pendingRequest === request) pendingRequest = null;
  }
}

function resize() {
  const width = viewport.clientWidth;
  const height = viewport.clientHeight;
  if (!width || !height) return;
  renderer.setSize(width, height, false);
  camera.aspect = width / height;
  camera.updateProjectionMatrix();
}

function pickPart(event) {
  if (!machine || !controls.enabled) return;
  const rect = renderer.domElement.getBoundingClientRect();
  const pointer = new THREE.Vector2(
    ((event.clientX - rect.left) / rect.width) * 2 - 1,
    -((event.clientY - rect.top) / rect.height) * 2 + 1,
  );
  const raycaster = new THREE.Raycaster();
  raycaster.setFromCamera(pointer, camera);
  const hit = raycaster.intersectObject(machine.root, true).find(({ object }) => {
    for (let node = object; node; node = node.parent) {
      if (!node.visible) return false;
    }
    return true;
  });
  if (!hit) return;
  let node = hit.object;
  while (node && !node.userData.partId) node = node.parent;
  if (node) selectPart(node.userData.partId);
}

function bindControls() {
  machineSelect.addEventListener('change', () => load(machineSelect.value));
  el('configuration').addEventListener('change', (event) => load(machineSelect.value, null, '', event.target.value));
  el('lid').addEventListener('input', (event) => showLid(Number(event.target.value)));
  el('lid-closed').addEventListener('click', () => showLid(0));
  el('lid-spread').addEventListener('click', () =>
    showLid(machine.spec.mechanisms.find((m) => m.type === 'butterfly').spreadAngles[1]));
  el('lid-typing').addEventListener('click', () => showLid(machine.spec.lid.defaultAngle ?? 105));
  el('pen-pose').addEventListener('click', () => {
    const enter = el('pen-pose').getAttribute('aria-pressed') !== 'true';
    if (el('keyboard-view').checked) setPartVisible('lcd-assembly', true);
    showLid(machine.spec.lid.defaultAngle ?? 105, enter);
    frameModel();
  });
  el('keyboard-view').addEventListener('change', (event) => setPartVisible('lcd-assembly', !event.target.checked));
  el('explode').addEventListener('input', (event) => {
    if (!machine) return;
    const value = Number(event.target.value);
    machine.setExplode(value / 100);
    el('explode-value').textContent = `${value}%`;
    el('explode').setAttribute('aria-valuetext', value ? `${value} percent separated` : 'Assembled, 0 percent');
  });
  el('wireframe').addEventListener('change', applyWireframe);
  el('show-features').addEventListener('change', applyFeatures);
  el('grid').addEventListener('change', (event) => { grid.visible = event.target.checked; });
  el('reframe').addEventListener('click', frameModel);
  el('rotate-left').addEventListener('click', () => moveCamera(-Math.PI / 8));
  el('rotate-right').addEventListener('click', () => moveCamera(Math.PI / 8));
  el('tilt-up').addEventListener('click', () => moveCamera(0, -Math.PI / 12));
  el('tilt-down').addEventListener('click', () => moveCamera(0, Math.PI / 12));
  el('zoom-in').addEventListener('click', () => moveCamera(0, 0, 0.8));
  el('zoom-out').addEventListener('click', () => moveCamera(0, 0, 1.25));

  const canvas = renderer.domElement;
  canvas.addEventListener('pointerdown', (event) => {
    activePointers.add(event.pointerId);
    pointerStart = activePointers.size === 1 && event.button === 0
      ? { id: event.pointerId, x: event.clientX, y: event.clientY }
      : null;
  });
  canvas.addEventListener('pointerup', (event) => {
    activePointers.delete(event.pointerId);
    if (pointerStart?.id === event.pointerId
        && Math.hypot(event.clientX - pointerStart.x, event.clientY - pointerStart.y) < 5) {
      pickPart(event);
    }
    pointerStart = null;
  });
  canvas.addEventListener('pointercancel', (event) => {
    activePointers.delete(event.pointerId);
    pointerStart = null;
  });
  canvas.addEventListener('webglcontextlost', (event) => {
    event.preventDefault();
    reportFailure('The browser lost its graphics context. Reload the viewer, or use the service references below.', null, true);
  });
}

async function initialise() {
  status.textContent = 'Preparing the 3D viewer…';
  viewport.setAttribute('aria-busy', 'true');
  const modules = await Promise.all([
    import('three'),
    import('../vendor/OrbitControls.js'),
    import('./generator.js'),
    import('./studio.js'),
  ]);
  THREE = modules[0];
  const { OrbitControls } = modules[1];
  ({ buildMachine } = modules[2]);
  studio = modules[3];
  renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.domElement.setAttribute('role', 'img');
  renderer.domElement.setAttribute('aria-label', 'Interactive ThinkPad model preview');
  renderer.domElement.setAttribute('aria-describedby', 'viewer-instructions');
  viewport.append(renderer.domElement);

  scene = new THREE.Scene();
  camera = new THREE.PerspectiveCamera(studio.LENS, 1, 1, 5000);
  camera.position.set(360, 260, 430);
  controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = !window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  controls.dampingFactor = 0.08;
  controls.minDistance = 60;
  controls.maxDistance = 3500;
  controls.target.set(0, 20, 0);
  controls.enabled = false;

  shadow = studio.lightStudio(scene);
  grid = new THREE.GridHelper(900, 30, 0x3a4048, 0x24282d);
  grid.position.y = -30;
  grid.visible = el('grid').checked;
  scene.add(grid);

  bindControls();
  window.addEventListener('resize', resize);
  if ('ResizeObserver' in window) new ResizeObserver(resize).observe(viewport);
  resize();
  renderer.setAnimationLoop(() => {
    try {
      controls.update();
      renderer.render(scene, camera);
    } catch (error) {
      reportFailure('The graphics preview stopped working. Reload the viewer, or use the service references below.', error, true);
    }
  });
  machineSelect.disabled = false;
  const params = new URLSearchParams(window.location.search);
  const requestedMachine = params.get('mt');
  const available = [...machineSelect.options].some((option) => option.value === requestedMachine);
  if (available) machineSelect.value = requestedMachine;
  const notice = requestedMachine && !available ? 'The requested machine type is unavailable; showing the default model.' : '';
  await load(machineSelect.value, available || !requestedMachine ? params.get('part') : null, notice, available ? params.get('variant') : null);
}

retry.addEventListener('click', () => {
  if (reloadRequired) window.location.reload();
  else {
    const { mt, requestedPart, notice, variant } = retrySelection;
    load(mt, requestedPart, notice, variant);
  }
});

initialise().catch((error) => {
  reportFailure(
    'The 3D viewer could not start. WebGL may be unavailable, or a required local file could not load. The service references below are still available.',
    error,
    true,
  );
});
