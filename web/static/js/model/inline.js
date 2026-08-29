// Reference pages use the same rig and light as the poster. Nothing moves
// until the reader moves it, and the service document never depends on WebGL.
async function mount(stage) {
  const figure = stage.closest('figure');
  const tools = figure.querySelector('.mt-orbit-tools');
  const hint = figure.querySelector('.mt-orbit-hint');
  const fold = tools.querySelector('[data-view="fold"]');
  const explode = tools.querySelector('[data-view="explode"]');
  const events = new AbortController();
  let renderer, scene, machine, controls, observer, frame = 0;

  // Buttons only work on the live model; a workbench link stays with the still render.
  function showControls(on) {
    tools.querySelectorAll('button').forEach((button) => { button.hidden = !on; });
    tools.hidden = !on && !tools.querySelector('a');
  }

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
    showControls(false);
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
    const fit = (direction) => {
      controls.target.copy(studio.fitCamera(camera, machine, false, exploded, direction));
      controls.update();
    };
    const resize = () => {
      const { width, height } = stage.getBoundingClientRect();
      if (!(width && height)) return;
      renderer.setSize(Math.round(width), Math.round(height), false);
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
    };
    // Movements run one after another, each easing from 0 to 1.
    let steps = [];
    function animate(list) {
      steps = list;
      if (matchMedia('(prefers-reduced-motion: reduce)').matches) {
        while (steps.length) { const s = steps.shift(); s.apply(1); s.done?.(); }
      }
      invalidate();
    }
    function draw(now) {
      frame = 0;
      const step = steps[0];
      if (step) {
        step.start ??= now;
        const t = Math.min(1, (now - step.start) / step.duration);
        step.apply(t * t * (3 - 2 * t));
        if (t >= 1) { steps.shift(); step.done?.(); }
        if (steps.length) invalidate();
      }
      renderer.render(scene, camera);
    }
    function invalidate() { if (!frame) frame = requestAnimationFrame(draw); }
    const lidTo = (to) => {
      let from;
      return { duration: 650, apply: (e) => { from ??= machine.getLidAngle(); machine.setLidAngle(from + (to - from) * e); } };
    };
    const view = () => camera.position.clone().sub(controls.target);
    function label(button, pressed, text) {
      button.setAttribute('aria-pressed', String(pressed));
      button.setAttribute('aria-label', text);
      button.title = text;
    }
    let exploded = false, openAngle = spec.lid?.defaultAngle, before = null;
    function setExploded(on) {
      label(explode, on, on ? 'Assemble the parts' : 'Explode the parts');
      if (fold) fold.disabled = on;
      if (on) {
        openAngle = spec.lid ? machine.getLidAngle() : undefined;
        before = view();
        // Keep the reader's bearing but look from lower down, so the gaps between tiers read;
        // a machine whose parts separate front to back is seen from its side.
        const direction = view();
        const across = Math.hypot(direction.x, direction.z) || 1;
        direction.set(direction.x / across, 0.4, direction.z / across);
        if (spec.explodeView) direction.set(...spec.explodeView);
        // Frame the finished stack first, so that nothing leaves the view as it rises.
        exploded = true;
        machine.setCutaway(true, 1); fit(direction); machine.setCutaway(false);
        animate([...(spec.lid && openAngle > 0 ? [lidTo(0)] : []),
          { duration: 900, apply: (e) => machine.setCutaway(true, e) }]);
      } else {
        const reopen = spec.lid && openAngle > 0;
        animate([{ duration: 700, apply: (e) => machine.setCutaway(true, 1 - e),
          done: () => {
            machine.setCutaway(false);
            exploded = false;
            // Frame the machine as it will stand once the display is open again.
            if (reopen) machine.setLidAngle(openAngle);
            fit(before ?? undefined);
            if (reopen) machine.setLidAngle(0);
          } },
        ...(reopen ? [lidTo(openAngle)] : [])]);
      }
    }
    const reset = () => {
      steps = [];
      if (exploded) {
        machine.setCutaway(false);
        exploded = false;
        label(explode, false, 'Explode the parts');
        if (fold) fold.disabled = false;
      }
      if (spec.lid) machine.setLidAngle(spec.lid.defaultAngle);
      if (fold) label(fold, false, 'Fold keyboard');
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
      if (action === 'explode') setExploded(explode.getAttribute('aria-pressed') !== 'true');
      if (action === 'fold' && !exploded) {
        const close = fold.getAttribute('aria-pressed') !== 'true';
        animate([lidTo(close ? 0 : spec.lid.defaultAngle)]);
        label(fold, close, close ? 'Unfold keyboard' : 'Fold keyboard');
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
    showControls(true);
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
