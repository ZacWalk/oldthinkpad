// Reference pages use the same rig and light as the poster. Nothing moves
// until the reader moves it, and the service document never depends on WebGL.
async function mount(stage) {
  const figure = stage.closest('figure');
  const tools = figure.querySelector('.mt-orbit-tools');
  const hint = figure.querySelector('.mt-orbit-hint');
  const fold = tools.querySelector('[data-view="fold"]');
  const events = new AbortController();
  let renderer, scene, machine, controls, observer, frame = 0, transition;

  function release() {
    events.abort();
    observer?.disconnect();
    cancelAnimationFrame(frame);
    controls?.dispose();
    if (scene) {
      const geometries = new Set();
      scene.traverse((node) => { if (node.geometry) geometries.add(node.geometry); });
      geometries.forEach((g) => g.dispose());
      scene.environment?.dispose();
    }
    machine?.disposeFinish();
    renderer?.dispose();
    renderer?.domElement.remove();
    tools.hidden = true;
    delete stage.dataset.live;
  }

  function unavailable(reason) {
    console.warn('Inline ThinkPad model:', reason);
    release();
    hint.textContent = 'Showing the still render. Interactive 3D is unavailable.';
  }

  try {
    const mt = stage.dataset.mt;
    const [T, { OrbitControls }, { buildMachine }, studio, response] = await Promise.all([
      import('three'), import('../vendor/OrbitControls.js'), import('./generator.js'), import('./studio.js'),
      fetch(`/api/models/${encodeURIComponent(mt)}.json`, { signal: events.signal }),
    ]);
    if (!response.ok) throw new Error(`Model request returned ${response.status}`);
    const spec = await response.json();
    if (spec.mt !== mt) throw new Error('Unexpected machine reference');
    renderer = new T.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    scene = new T.Scene();
    machine = buildMachine(spec);
    scene.add(machine.root);
    studio.groundShadow(studio.lightStudio(scene), machine);
    const camera = new T.PerspectiveCamera(studio.LENS, 1.5, 1, 5000);
    const canvas = renderer.domElement;
    canvas.tabIndex = 0;
    canvas.setAttribute('role', 'img');
    canvas.setAttribute('aria-label', `Interactive model of ${machine.spec.shownAs}`);
    canvas.setAttribute('aria-describedby', hint.id);
    controls = new OrbitControls(camera, canvas);
    // Let ordinary scrolling and browser pinch zoom pass through the model.
    controls.enablePan = controls.enableZoom = false;
    canvas.style.touchAction = 'pan-y pinch-zoom';
    controls.minDistance = 80;
    controls.maxDistance = 2500;
    const fit = () => { controls.target.copy(studio.fitCamera(camera, machine)); controls.update(); };
    const resize = () => {
      const { width, height } = stage.getBoundingClientRect();
      if (!(width && height)) return;
      renderer.setSize(Math.round(width), Math.round(height), false);
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
    };
    function draw(now) {
      frame = 0;
      if (transition) {
        const { start, from, to } = transition;
        const t = Math.min(1, (now - start) / 650);
        machine.setLidAngle(from + (to - from) * t * t * (3 - 2 * t));
        if (t < 1) invalidate();
        else transition = null;
      }
      renderer.render(scene, camera);
    }
    function invalidate() { if (!frame) frame = requestAnimationFrame(draw); }
    const reset = () => {
      transition = null;
      if (fold) {
        machine.setLidAngle(spec.lid.defaultAngle);
        fold.textContent = 'Fold keyboard';
        fold.setAttribute('aria-pressed', 'false');
      }
      fit(); invalidate();
    };
    const step = Math.PI / 8;
    const turn = (x, y = 0, zoom = 1) => studio.orbitStep(camera, controls, x, y, zoom);
    const keys = { ArrowLeft: () => turn(-step), ArrowRight: () => turn(step), ArrowUp: () => turn(0, -step / 2),
      ArrowDown: () => turn(0, step / 2), '+': () => turn(0, 0, 0.85), '-': () => turn(0, 0, 1 / 0.85), Home: reset };
    canvas.addEventListener('keydown', (e) => {
      if (Object.hasOwn(keys, e.key) && !e.altKey && !e.ctrlKey && !e.metaKey) { e.preventDefault(); keys[e.key](); }
    }, { signal: events.signal });
    tools.addEventListener('click', (e) => {
      const action = e.target.closest('button')?.dataset.view;
      if (action === 'left' || action === 'right') turn(action === 'left' ? -step : step);
      if (action === 'reset') reset();
      if (action === 'fold') {
        const close = fold.getAttribute('aria-pressed') !== 'true';
        const to = close ? 0 : spec.lid.defaultAngle;
        transition = { from: machine.getLidAngle(), to, start: performance.now() };
        if (matchMedia('(prefers-reduced-motion: reduce)').matches) { transition = null; machine.setLidAngle(to); }
        fold.setAttribute('aria-pressed', String(close));
        fold.textContent = close ? 'Unfold keyboard' : 'Fold keyboard';
        invalidate();
      }
    }, { signal: events.signal });
    canvas.addEventListener('webglcontextlost', (e) => {
      e.preventDefault(); unavailable('WebGL context lost');
    }, { once: true, signal: events.signal });
    resize(); fit(); renderer.render(scene, camera);
    controls.addEventListener('change', invalidate);
    if ('ResizeObserver' in window) {
      observer = new ResizeObserver(() => { resize(); invalidate(); });
      observer.observe(stage);
    } else window.addEventListener('resize', () => { resize(); invalidate(); }, { signal: events.signal });
    window.addEventListener('pagehide', (e) => { if (!e.persisted) release(); }, { signal: events.signal });
    stage.append(canvas);
    stage.dataset.live = '';
    tools.hidden = false;
    hint.textContent = 'Drag to rotate, or focus the model and use the arrow keys.';
  } catch (error) { unavailable(error); }
}

const stage = document.querySelector('.mt-turntable');
if (stage && 'IntersectionObserver' in window) {
  const visibility = new IntersectionObserver(([entry]) => {
    if (entry.isIntersecting) { visibility.disconnect(); mount(stage); }
  }, { rootMargin: '120px' });
  visibility.observe(stage);
} else if (stage) mount(stage);
