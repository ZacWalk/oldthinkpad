(() => {
  const scrollRegions = [...document.querySelectorAll('.table-scroll, .page-body pre')];
  // Batch all geometry reads before DOM writes to avoid forced synchronous reflows.
  const updateScrollRegions = elements => {
    const measurements = elements.map(element => ({
      element,
      scrollable: element.clientWidth > 0 && element.scrollWidth > element.clientWidth + 1,
    }));
    for (const { element, scrollable } of measurements) {
      if (scrollable) {
        if (element.getAttribute('role') !== 'region') {
          const heading = element.closest('.doc-section')?.querySelector('.doc-section-title');
          const name = heading?.textContent.replace(/\s*#\s*$/, '').trim() || 'Service reference';
          element.tabIndex = 0;
          element.setAttribute('role', 'region');
          element.setAttribute('aria-label', `${name}: scrollable ${element.tagName === 'PRE' ? 'text' : 'table'}`);
        }
      } else if (
        element.hasAttribute('tabindex') ||
        element.hasAttribute('role') ||
        element.hasAttribute('aria-label')
      ) {
        element.removeAttribute('tabindex');
        element.removeAttribute('role');
        element.removeAttribute('aria-label');
      }
    }
  };
  const refreshScrollRegions = () => updateScrollRegions(scrollRegions);
  if ('ResizeObserver' in window) {
    const observer = new ResizeObserver(entries => {
      updateScrollRegions(entries.map(entry => entry.target));
    });
    scrollRegions.forEach(element => observer.observe(element));
  } else {
    window.addEventListener('resize', refreshScrollRegions);
  }
  document.addEventListener('load', event => {
    if (event.target instanceof HTMLImageElement) {
      const region = event.target.closest('.table-scroll, pre');
      if (region) updateScrollRegions([region]);
    }
  }, true);
  window.addEventListener('load', refreshScrollRegions);
  refreshScrollRegions();

  // A PSREF chip links to its sheet; where popovers work the sheet opens over the page.
  if (typeof HTMLElement.prototype.showPopover === 'function') {
    document.addEventListener('click', event => {
      const link = event.target.closest('a[data-sheet]');
      if (!link || event.defaultPrevented || event.button !== 0 ||
          event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) {
        return;
      }
      const sheet = document.getElementById(link.dataset.sheet);
      if (!sheet) return;
      event.preventDefault();
      const restore = toggle => {
        if (toggle.newState !== 'closed') return;
        sheet.removeEventListener('toggle', restore);
        link.focus({ preventScroll: true });
      };
      sheet.addEventListener('toggle', restore);
      sheet.showPopover();
      sheet.querySelector('button')?.focus({ preventScroll: true });
    });
  }

  const find = document.querySelector('.mt-find');
  const manual = document.querySelector('.mt-doc');
  if (find && manual) findSections(find, manual);

  // "Find a section": a combobox whose popup lists the manual's headings that
  // match every typed word. Enter or a click goes to the section.
  function findSections(box, root) {
    const input = box.querySelector('input');
    const list = box.querySelector('[role="listbox"]');
    const status = box.querySelector('[role="status"]');
    const foldChar = ch => ch.toLocaleLowerCase().normalize('NFKD').replace(/[\u0300-\u036f]/g, '');
    const fold = text => Array.from(text, foldChar).join('');
    const clean = text => text.replace(/\s+/g, ' ').replace(/\s*#$/, '').trim();
    const heading = node => {
      if (node.matches('.doc-manual')) return node.querySelector(':scope > .doc-content-heading');
      if (node.matches('section, article')) return node.querySelector(':scope > .doc-section-title');
      if (node.matches('p')) return node.querySelector('strong, b');
      return node;
    };
    const titleOf = node => clean(heading(node)?.textContent ?? '').replace(/:$/, '');
    const manuals = root.querySelectorAll('.doc-manual').length;
    let entries = null;
    let shown = [];
    let active = -1;

    const index = () => {
      const nodes = root.querySelectorAll('.doc-manual[id], section[id], article[id], .doc-minor[id], p[id]');
      entries = [...nodes].map((node, order) => {
        const title = titleOf(node);
        const trail = [];
        for (let up = node.parentElement?.closest('section[id], article[id]'); up && root.contains(up);
          up = up.parentElement?.closest('section[id], article[id]')) {
          if (up.matches('.doc-manual')) {
            if (manuals > 1) trail.unshift(titleOf(up));
            break;
          }
          trail.unshift(titleOf(up));
        }
        const context = trail.slice(-2).join(' › ');
        return { node, order, title, context, key: fold(title), extra: fold(context) };
      }).filter(entry => entry.title);
    };

    const startsWord = (text, at) => at === 0 || /[^\p{L}\p{N}]/u.test(text[at - 1]);
    const search = query => {
      const terms = fold(query).split(/\s+/).filter(Boolean);
      if (!terms.length) return [];
      const hits = [];
      for (const entry of entries) {
        let score = entry.key.startsWith(terms[0]) ? 2 : 0;
        for (const term of terms) {
          const at = entry.key.indexOf(term);
          if (at >= 0) score += startsWord(entry.key, at) ? 3 : 2;
          else if (entry.extra.includes(term)) score += 1;
          else { score = -1; break; }
        }
        if (score >= 0) hits.push([score, entry]);
      }
      hits.sort((a, b) => b[0] - a[0] || a[1].order - b[1].order);
      return hits.slice(0, 40).map(([, entry]) => entry);
    };

    // Lookups for an error code or a FRU number that no heading names.
    const lookups = query => {
      const text = query.trim();
      const out = [];
      if (/^(\d{2}[A-Z]\d{4}|\d{7})$/i.test(text)) {
        out.push({ title: `Look up FRU ${text.toUpperCase()}`, context: 'Every machine that lists this part',
          href: `/fru?q=${encodeURIComponent(text.toUpperCase())}` });
      }
      if (/\d/.test(text) && text.length <= 16) {
        out.push({ title: `Look up error code ${text}`, context: 'This machine’s error codes',
          href: `/error-codes?${new URLSearchParams({ q: text, mt: box.dataset.mt ?? '' })}` });
      }
      return out;
    };

    const mark = (target, text, query) => {
      const terms = fold(query).split(/\s+/).filter(Boolean);
      // Folding can lengthen a character (™ becomes "tm"), so keep where each folded one came from.
      let folded = '';
      const source = [];
      let offset = 0;
      for (const ch of text) {
        const piece = foldChar(ch);
        for (let k = 0; k < piece.length; k++) source.push(offset);
        folded += piece;
        offset += ch.length;
      }
      const hits = new Array(text.length).fill(false);
      for (const term of terms) {
        for (let at = folded.indexOf(term); at >= 0; at = folded.indexOf(term, at + 1)) {
          const end = at + term.length < source.length ? source[at + term.length] : text.length;
          for (let i = source[at]; i < Math.max(end, source[at] + 1); i++) hits[i] = true;
        }
      }
      let i = 0;
      while (i < text.length) {
        let j = i;
        while (j < text.length && hits[j] === hits[i]) j++;
        const piece = text.slice(i, j);
        if (hits[i]) {
          const strong = document.createElement('mark');
          strong.textContent = piece;
          target.append(strong);
        } else {
          target.append(piece);
        }
        i = j;
      }
    };

    const setActive = next => {
      const options = list.querySelectorAll('[role="option"]');
      if (!options.length) return;
      active = Math.max(0, Math.min(next, options.length - 1));
      options.forEach((option, i) => option.setAttribute('aria-selected', String(i === active)));
      input.setAttribute('aria-activedescendant', options[active].id);
      options[active].scrollIntoView({ block: 'nearest' });
    };

    const close = () => {
      list.hidden = true;
      active = -1;
      input.setAttribute('aria-expanded', 'false');
      input.removeAttribute('aria-activedescendant');
    };

    const render = () => {
      if (!entries) index();
      const query = input.value;
      shown = [...search(query), ...lookups(query)];
      list.replaceChildren();
      active = -1;
      input.removeAttribute('aria-activedescendant');
      if (!query.trim()) {
        close();
        status.textContent = '';
        return;
      }
      shown.forEach((entry, i) => {
        const option = document.createElement('li');
        option.id = `section-result-${i}`;
        option.setAttribute('role', 'option');
        option.setAttribute('aria-selected', 'false');
        const title = document.createElement('span');
        title.className = 'mt-find-title';
        mark(title, entry.title, entry.href ? '' : query);
        option.append(title);
        if (entry.context) {
          const context = document.createElement('span');
          context.className = 'mt-find-context';
          context.textContent = entry.context;
          option.append(context);
        }
        list.append(option);
      });
      if (!shown.some(entry => entry.node)) {
        const empty = document.createElement('li');
        empty.className = 'mt-find-empty';
        empty.setAttribute('role', 'presentation');
        empty.textContent = 'No section has that name. Try another word.';
        list.prepend(empty);
      }
      list.hidden = false;
      input.setAttribute('aria-expanded', 'true');
      const sections = shown.filter(entry => entry.node).length;
      status.textContent = sections === 0 ? 'No matching sections.'
        : `${sections} matching section${sections === 1 ? '' : 's'}. Use the arrow keys to choose one.`;
    };

    const go = entry => {
      if (!entry) return;
      close();
      if (entry.href) {
        window.location.assign(entry.href);
        return;
      }
      const target = entry.node;
      if (window.location.hash !== `#${target.id}`) window.location.hash = target.id;
      else target.scrollIntoView();
      target.tabIndex = -1;
      target.focus({ preventScroll: true });
    };

    input.addEventListener('input', render);
    input.addEventListener('focus', () => { if (input.value.trim()) render(); });
    input.addEventListener('keydown', event => {
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault();
        if (list.hidden) render();
        setActive(active + (event.key === 'ArrowDown' ? 1 : (active < 0 ? shown.length : -1)));
      } else if (event.key === 'Enter') {
        if (!input.value.trim()) return;
        event.preventDefault();
        if (list.hidden) render();
        go(shown[Math.max(active, 0)]);
      } else if (event.key === 'Escape') {
        if (!list.hidden) {
          event.preventDefault();
          close();
        }
      }
    });
    input.addEventListener('blur', () => setTimeout(() => {
      if (document.activeElement !== input) close();
    }, 0));
    // Keep focus in the box while choosing with the pointer.
    list.addEventListener('pointerdown', event => event.preventDefault());
    list.addEventListener('click', event => {
      const option = event.target.closest('[role="option"]');
      if (option) go(shown[[...list.querySelectorAll('[role="option"]')].indexOf(option)]);
    });
    box.hidden = false;
  }

  // -------------------------------------------------------------------------
  // True-vector diagram zoom/pan host + fullscreen lightbox + callout sync.
  // Zooming updates the SVG viewBox directly (never CSS transform scaling on
  // a rasterized <img>), so line art and text stay crisp at any zoom level.
  // -------------------------------------------------------------------------
  const svgCache = new Map();
  const fetchSvgText = url => {
    if (!svgCache.has(url)) {
      svgCache.set(url, fetch(url).then(res => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.text();
      }).catch(error => {
        svgCache.delete(url); // let the next attempt retry
        throw error;
      }));
    }
    return svgCache.get(url);
  };

  // Callout labels in a drawing's text node: "7", "2A", or neighbours sharing one node, "2 3".
  // tools/partsgen/render.py lists the same labels in each figure's data-callouts.
  const CALLOUT_TEXT = /^(?:\d{1,3}[A-Za-z]?|[A-Za-z]\d{0,2})(?:\s+(?:\d{1,3}[A-Za-z]?|[A-Za-z]\d{0,2}))*$/;
  const calloutLabels = node => {
    const text = node.textContent.trim();
    return CALLOUT_TEXT.test(text) ? text.split(/\s+/) : [];
  };
  function calloutBox(node, label) {
    const labels = calloutLabels(node);
    if (labels.length < 2) return node.getBBox();
    const at = [...node.textContent.matchAll(/\S+/g)].find(m => m[0] === label).index;
    const first = node.getExtentOfChar(at);
    const last = node.getExtentOfChar(at + label.length - 1);
    return { x: first.x, y: first.y, width: last.x + last.width - first.x, height: first.height };
  }

  function parseSvgElement(markup) {
    const doc = new DOMParser().parseFromString(markup, 'image/svg+xml');
    const svgEl = doc.documentElement;
    if (!svgEl || svgEl.tagName.toLowerCase() !== 'svg') return null;
    svgEl.querySelectorAll('script').forEach(node => node.remove());
    return document.importNode(svgEl, true);
  }

  function createVectorCanvas(stage, svgEl, onZoomChange, options = {}) {
    const inline = Boolean(options.inline);
    const initialMode = options.initialMode || 'fit'; // 'fit' | 'width'
    const vbAttr = (svgEl.getAttribute('viewBox') || '').trim().split(/[\s,]+/).map(Number);
    const origW = vbAttr.length === 4 && vbAttr[2] > 0 ? vbAttr[2] : 200;
    const origH = vbAttr.length === 4 && vbAttr[3] > 0 ? vbAttr[3] : 200;
    const origX = vbAttr.length === 4 ? vbAttr[0] : 0;
    const origY = vbAttr.length === 4 ? vbAttr[1] : 0;

    svgEl.removeAttribute('width');
    svgEl.removeAttribute('height');
    svgEl.setAttribute('preserveAspectRatio', 'xMidYMid meet');

    // Wrap children in a rotation group so 90° rotation stays pure vector SVG.
    const ns = 'http://www.w3.org/2000/svg';
    const rotGroup = document.createElementNS(ns, 'g');
    while (svgEl.firstChild) rotGroup.appendChild(svgEl.firstChild);
    svgEl.appendChild(rotGroup);

    const overlayGroup = document.createElementNS(ns, 'g');
    rotGroup.appendChild(overlayGroup);

    const track = document.createElement('div');
    track.className = 'diagram-scroll-track';
    track.hidden = true;
    const thumb = document.createElement('div');
    thumb.className = 'diagram-scroll-thumb';
    track.append(thumb);

    stage.tabIndex = 0;
    stage.setAttribute('aria-label', `${svgEl.getAttribute('aria-label') || 'Diagram'} — drag to pan, arrow keys to pan, + and - to zoom`);
    stage.replaceChildren(svgEl, track);

    let rotation = 0;
    let baseX = origX;
    let baseY = origY;
    let baseW = origW;
    let baseH = origH;
    let vx = baseX;
    let vy = baseY;
    let vw = baseW;
    let vh = baseH;
    const MAX_ZOOM = 16;

    const stageAspect = () => {
      const rect = stage.getBoundingClientRect();
      return rect.width > 0 && rect.height > 0 ? rect.width / rect.height : baseW / baseH;
    };

    // ViewBox width that shows the entire diagram inside the stage.
    const fitAllWidth = () => Math.max(baseW, baseH * stageAspect());
    const currentZoom = () => fitAllWidth() / vw;

    const updateIndicator = () => {
      if (vh >= baseH - 0.5) {
        track.hidden = true;
        return;
      }
      track.hidden = false;
      const fracH = Math.max(0.1, Math.min(1, vh / baseH));
      const fracTop = Math.max(0, Math.min(1 - fracH, (vy - baseY) / baseH));
      thumb.style.top = `${(fracTop * 100).toFixed(1)}%`;
      thumb.style.height = `${(fracH * 100).toFixed(1)}%`;
    };

    const clamp = () => {
      const aspect = stageAspect();
      const maxVw = fitAllWidth();
      const minVw = Math.min(baseW, maxVw) / MAX_ZOOM;
      vw = Math.max(minVw, Math.min(maxVw, vw));
      vh = vw / aspect;

      if (vw >= baseW - 0.5) {
        vx = baseX - (vw - baseW) / 2;
      } else {
        const padX = Math.min(baseW * 0.04, vw * 0.08);
        vx = Math.max(baseX - padX, Math.min(baseX + baseW - vw + padX, vx));
      }
      if (vh >= baseH - 0.5) {
        vy = baseY - (vh - baseH) / 2;
      } else {
        const padY = Math.min(baseH * 0.02, vh * 0.06);
        vy = Math.max(baseY - padY, Math.min(baseY + baseH - vh + padY, vy));
      }
    };

    const apply = () => {
      clamp();
      svgEl.setAttribute('viewBox', `${vx.toFixed(2)} ${vy.toFixed(2)} ${vw.toFixed(2)} ${vh.toFixed(2)}`);
      updateIndicator();
      onZoomChange?.(currentZoom());
    };

    const fitAll = () => {
      vw = fitAllWidth();
      vh = vw / stageAspect();
      vx = baseX - (vw - baseW) / 2;
      vy = baseY - (vh - baseH) / 2;
      apply();
    };

    const fitWidth = () => {
      vw = baseW;
      vh = vw / stageAspect();
      vx = baseX;
      vy = baseY;
      apply();
    };

    const reset = () => {
      if (initialMode === 'width') fitWidth();
      else fitAll();
    };

    const clientToSvg = (clientX, clientY) => {
      const rect = svgEl.getBoundingClientRect();
      if (!rect.width || !rect.height) return { x: vx + vw / 2, y: vy + vh / 2 };
      const scale = Math.min(rect.width / vw, rect.height / vh);
      const drawW = vw * scale;
      const drawH = vh * scale;
      const offX = rect.left + (rect.width - drawW) / 2;
      const offY = rect.top + (rect.height - drawH) / 2;
      return {
        x: vx + (clientX - offX) / scale,
        y: vy + (clientY - offY) / scale,
      };
    };

    const zoomBy = (factor, focal) => {
      const targetZoom = Math.max(1, Math.min(MAX_ZOOM, currentZoom() * factor));
      const newW = fitAllWidth() / targetZoom;
      const newH = newW / stageAspect();
      const pt = focal || { x: vx + vw / 2, y: vy + vh / 2 };
      const rx = (pt.x - vx) / vw;
      const ry = (pt.y - vy) / vh;
      vw = newW;
      vh = newH;
      vx = pt.x - rx * vw;
      vy = pt.y - ry * vh;
      apply();
    };

    const panByPixels = (dxPx, dyPx) => {
      const rect = svgEl.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      const scale = Math.min(rect.width / vw, rect.height / vh);
      vx -= dxPx / scale;
      vy -= dyPx / scale;
      apply();
    };

    const rotate = () => {
      rotation = (rotation + 90) % 360;
      const cx = origX + origW / 2;
      const cy = origY + origH / 2;
      if (rotation === 0) {
        rotGroup.removeAttribute('transform');
        baseX = origX; baseY = origY; baseW = origW; baseH = origH;
      } else {
        rotGroup.setAttribute('transform', `rotate(${rotation} ${cx} ${cy})`);
        if (rotation === 90 || rotation === 270) {
          baseW = origH;
          baseH = origW;
          baseX = cx - baseW / 2;
          baseY = cy - baseH / 2;
        } else {
          baseX = origX; baseY = origY; baseW = origW; baseH = origH;
        }
      }
      fitAll();
    };

    const highlightCallout = label => {
      overlayGroup.replaceChildren();
      const want = label.trim();
      if (!want) return false;
      const matches = [...rotGroup.querySelectorAll('text')].filter(t => calloutLabels(t).includes(want));
      if (!matches.length) return false;
      if (rotation !== 0) {
        rotation = 0;
        rotGroup.removeAttribute('transform');
        baseX = origX; baseY = origY; baseW = origW; baseH = origH;
      }
      let focusBox = null;
      for (const node of matches) {
        const box = calloutBox(node, want);
        const cx = box.x + box.width / 2;
        const cy = box.y + box.height / 2;
        const r = Math.max(box.width, box.height, 8) * 0.95;
        const ring = document.createElementNS(ns, 'circle');
        ring.setAttribute('class', 'diagram-callout-ring');
        ring.setAttribute('cx', cx.toFixed(2));
        ring.setAttribute('cy', cy.toFixed(2));
        ring.setAttribute('r', r.toFixed(2));
        overlayGroup.appendChild(ring);
        if (!focusBox) focusBox = { cx, cy };
      }
      const targetVw = Math.min(baseW * 0.75, Math.max(baseW * 0.35, 110));
      vw = targetVw;
      vh = vw / stageAspect();
      vx = focusBox.cx - vw / 2;
      vy = focusBox.cy - vh / 2;
      apply();
      return true;
    };

    // Draggable vertical scroll thumb on the right edge for tall/zoomed views.
    let scrubbing = false;
    const scrubTo = clientY => {
      const rect = track.getBoundingClientRect();
      if (!rect.height || vh >= baseH) return;
      const frac = Math.max(0, Math.min(1, (clientY - rect.top) / rect.height));
      vy = baseY + frac * (baseH - vh);
      apply();
    };
    track.addEventListener('pointerdown', event => {
      if (event.button !== 0 && event.pointerType === 'mouse') return;
      event.stopPropagation();
      scrubbing = true;
      track.classList.add('is-scrubbing');
      track.setPointerCapture(event.pointerId);
      scrubTo(event.clientY);
    });
    track.addEventListener('pointermove', event => {
      if (!scrubbing) return;
      event.stopPropagation();
      scrubTo(event.clientY);
    });
    const endScrub = event => {
      if (!scrubbing) return;
      event.stopPropagation();
      scrubbing = false;
      track.classList.remove('is-scrubbing');
    };
    track.addEventListener('pointerup', endScrub);
    track.addEventListener('pointercancel', endScrub);

    // Pointer pan + pinch-to-zoom + click-on-callout detection (bidirectional sync).
    const pointers = new Map();
    let lastPinchDist = null;
    let lastPinchMid = null;
    let dragStart = null;
    let downOrigin = null;
    let dragged = false;

    const onCalloutSelect = typeof options.onCalloutSelect === 'function' ? options.onCalloutSelect : null;
    const knownCallouts = options.knownCallouts instanceof Set ? options.knownCallouts : null;
    if (onCalloutSelect && knownCallouts?.size) {
      for (const t of rotGroup.querySelectorAll('text')) {
        if (calloutLabels(t).some(label => knownCallouts.has(label))) {
          t.classList.add('is-callout-target');
        }
      }
    }

    stage.addEventListener('pointerdown', event => {
      if (event.button !== 0 && event.pointerType === 'mouse') return;
      stage.setPointerCapture(event.pointerId);
      pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
      if (pointers.size === 1) {
        dragStart = { x: event.clientX, y: event.clientY };
        downOrigin = { x: event.clientX, y: event.clientY };
        dragged = false;
        stage.classList.add('is-dragging');
      } else {
        dragStart = null;
        downOrigin = null;
        lastPinchDist = null;
      }
    });

    stage.addEventListener('pointermove', event => {
      if (!pointers.has(event.pointerId)) return;
      pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
      if (pointers.size === 2) {
        const [a, b] = [...pointers.values()];
        const dist = Math.hypot(a.x - b.x, a.y - b.y);
        const mid = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
        if (lastPinchDist && dist > 0) {
          panByPixels(mid.x - lastPinchMid.x, mid.y - lastPinchMid.y);
          zoomBy(dist / lastPinchDist, clientToSvg(mid.x, mid.y));
        }
        lastPinchDist = dist;
        lastPinchMid = mid;
        dragged = true;
      } else if (dragStart) {
        if (downOrigin && Math.hypot(event.clientX - downOrigin.x, event.clientY - downOrigin.y) > 4) {
          dragged = true;
        }
        panByPixels(event.clientX - dragStart.x, event.clientY - dragStart.y);
        dragStart = { x: event.clientX, y: event.clientY };
      }
    });

    const releasePointer = event => {
      // The browser cancels the pointer when it takes a touch over to scroll the page.
      const wasClick = event.type === 'pointerup' && !dragged && pointers.size === 1 && downOrigin !== null;
      pointers.delete(event.pointerId);
      if (pointers.size < 2) lastPinchDist = null;
      if (pointers.size === 0) {
        dragStart = null;
        downOrigin = null;
        stage.classList.remove('is-dragging');
      }
      if (wasClick && onCalloutSelect && knownCallouts?.size) {
        const pt = clientToSvg(event.clientX, event.clientY);
        let best = null;
        let bestDist = 14;
        for (const t of rotGroup.querySelectorAll('text.is-callout-target')) {
          for (const label of calloutLabels(t).filter(l => knownCallouts.has(l))) {
            const box = calloutBox(t, label);
            const cx = box.x + box.width / 2;
            const cy = box.y + box.height / 2;
            const d = Math.hypot(pt.x - cx, pt.y - cy);
            if (d < bestDist) {
              bestDist = d;
              best = label;
            }
          }
        }
        if (best) {
          highlightCallout(best);
          onCalloutSelect(best);
        }
      }
    };
    stage.addEventListener('pointerup', releasePointer);
    stage.addEventListener('pointercancel', releasePointer);

    // Inline diagrams let normal wheel scroll the page unless Ctrl/Cmd is held;
    // the fullscreen lightbox always zooms directly on wheel.
    stage.addEventListener('wheel', event => {
      if (inline && !event.ctrlKey && !event.metaKey) return;
      event.preventDefault();
      const factor = event.deltaY < 0 ? 1.22 : 1 / 1.22;
      zoomBy(factor, clientToSvg(event.clientX, event.clientY));
    }, { passive: false });

    stage.addEventListener('dblclick', event => {
      event.preventDefault();
      if (currentZoom() > 3.5) reset();
      else zoomBy(2.0, clientToSvg(event.clientX, event.clientY));
    });

    if (inline) {
      stage.addEventListener('keydown', event => {
        if (event.ctrlKey || event.metaKey || event.altKey) return;
        if (event.key === '+' || event.key === '=') {
          event.preventDefault(); zoomBy(1.3);
        } else if (event.key === '-' || event.key === '_') {
          event.preventDefault(); zoomBy(1 / 1.3);
        } else if (event.key === '0') {
          event.preventDefault(); fitAll();
        } else if (event.key === 'ArrowLeft') {
          event.preventDefault(); panByPixels(60, 0);
        } else if (event.key === 'ArrowRight') {
          event.preventDefault(); panByPixels(-60, 0);
        } else if (event.key === 'ArrowUp') {
          event.preventDefault(); panByPixels(0, 60);
        } else if (event.key === 'ArrowDown') {
          event.preventDefault(); panByPixels(0, -60);
        }
      });
    }

    if ('ResizeObserver' in window) {
      const ro = new ResizeObserver(() => {
        if (stage.isConnected) apply();
      });
      ro.observe(stage);
    }

    if (initialMode === 'width') fitWidth();
    else fitAll();
    return { zoomBy, fitAll, fitWidth, reset, rotate, panByPixels, highlightCallout, getZoom: currentZoom };
  }

  // Full-viewport lightbox shared across every diagram on the page.
  let lightbox = null;
  let lightboxController = null;
  let lightboxTrigger = null;
  let lightboxRequest = 0; // identifies the newest open, so a slower earlier load is ignored

  function ensureLightbox() {
    if (lightbox) return lightbox;
    const dialog = document.createElement('dialog');
    dialog.className = 'diagram-lightbox';
    dialog.setAttribute('aria-label', 'Vector diagram viewer');
    dialog.innerHTML =
      '<div class="diagram-lightbox-bar">' +
        '<p class="diagram-lightbox-title"></p>' +
        '<div class="diagram-lightbox-controls">' +
          '<button type="button" data-act="out" aria-label="Zoom out">−</button>' +
          '<span class="diagram-zoom-readout" aria-live="off">100%</span>' +
          '<button type="button" data-act="in" aria-label="Zoom in">+</button>' +
          '<button type="button" data-act="reset">Fit</button>' +
          '<button type="button" data-act="rotate" aria-label="Rotate 90 degrees">Rotate</button>' +
          '<a class="diagram-bar-link" target="_blank" rel="noopener">Open SVG</a>' +
          '<button type="button" data-act="close" aria-label="Close diagram viewer">Close</button>' +
        '</div>' +
      '</div>' +
      '<div class="diagram-stage"></div>' +
      '<div class="diagram-lightbox-foot">' +
        '<span>Scroll or pinch to zoom · Drag to pan · Double-click to zoom in</span>' +
        '<span>Keys: + / − zoom · Arrows pan · R rotate · 0 fit · Esc close</span>' +
      '</div>';
    document.body.append(dialog);

    const readout = dialog.querySelector('.diagram-zoom-readout');
    dialog.addEventListener('click', event => {
      if (event.target === dialog) {
        dialog.close();
        return;
      }
      const btn = event.target.closest('button[data-act]');
      if (!btn) return;
      const act = btn.dataset.act;
      if (act === 'close') dialog.close();
      else if (act === 'in') lightboxController?.zoomBy(1.35);
      else if (act === 'out') lightboxController?.zoomBy(1 / 1.35);
      else if (act === 'reset') lightboxController?.reset();
      else if (act === 'rotate') lightboxController?.rotate();
    });

    dialog.addEventListener('keydown', event => {
      if (!lightboxController || event.ctrlKey || event.metaKey || event.altKey) return;
      if (event.key === '+' || event.key === '=') {
        event.preventDefault(); lightboxController.zoomBy(1.3);
      } else if (event.key === '-' || event.key === '_') {
        event.preventDefault(); lightboxController.zoomBy(1 / 1.3);
      } else if (event.key === '0') {
        event.preventDefault(); lightboxController.reset();
      } else if (event.key === 'r' || event.key === 'R') {
        event.preventDefault(); lightboxController.rotate();
      } else if (event.key === 'ArrowLeft') {
        event.preventDefault(); lightboxController.panByPixels(60, 0);
      } else if (event.key === 'ArrowRight') {
        event.preventDefault(); lightboxController.panByPixels(-60, 0);
      } else if (event.key === 'ArrowUp') {
        event.preventDefault(); lightboxController.panByPixels(0, 60);
      } else if (event.key === 'ArrowDown') {
        event.preventDefault(); lightboxController.panByPixels(0, -60);
      }
    });

    dialog.addEventListener('close', () => {
      lightboxRequest += 1;
      lightboxController = null;
      dialog.querySelector('.diagram-stage').replaceChildren();
      lightboxTrigger?.focus?.({ preventScroll: true });
      lightboxTrigger = null;
    });

    dialog._readout = readout;
    lightbox = dialog;
    return dialog;
  }

  async function openDiagramLightbox(src, title, trigger, callout) {
    const dialog = ensureLightbox();
    const request = ++lightboxRequest;
    lightboxController = null;
    lightboxTrigger = trigger || null;
    dialog.querySelector('.diagram-lightbox-title').textContent = title || 'Service drawing';
    dialog.querySelector('a.diagram-bar-link').href = src;
    dialog._readout.textContent = '100%';
    const stage = dialog.querySelector('.diagram-stage');
    stage.textContent = '';
    if (!dialog.open) dialog.showModal();
    try {
      const markup = await fetchSvgText(src);
      if (request !== lightboxRequest) return;
      const svgEl = parseSvgElement(markup);
      if (!svgEl) throw new Error('Invalid SVG');
      lightboxController = createVectorCanvas(stage, svgEl, zoom => {
        dialog._readout.textContent = `${Math.round(zoom * 100)}%`;
      });
      if (callout) lightboxController.highlightCallout(callout);
    } catch {
      if (request !== lightboxRequest) return;
      window.open(src, '_blank', 'noopener');
      dialog.close();
    }
  }

  // Lazy auto-activation queue for tall diagrams inside split panes so users
  // can pan immediately without clicking to zoom first.
  const autoActivateObserver = 'IntersectionObserver' in window
    ? new IntersectionObserver(entries => {
        for (const entry of entries) {
          if (!entry.isIntersecting) continue;
          autoActivateObserver.unobserve(entry.target);
          entry.target._autoActivate?.();
        }
      }, { rootMargin: '400px 0px' })
    : null;

  function enhanceFigure(figure) {
    if (figure.dataset.diagramEnhanced) return;
    const link = figure.querySelector(':scope > a.img-full');
    const img = link?.querySelector('img');
    if (!link || !img) return;
    figure.dataset.diagramEnhanced = '1';
    figure.classList.add('diagram-host');

    const src = link.getAttribute('href');
    const title = figure.dataset.diagramTitle || img.alt || 'Service drawing';
    const isTallInSplit = figure.classList.contains('figure-tall') &&
      Boolean(figure.closest('.callout-explorer, .figure-parts-art, .figure-legend, .figure-legend-art'));

    const bar = document.createElement('div');
    bar.className = 'diagram-bar';
    bar.innerHTML =
      '<span class="diagram-bar-hint">Click to inspect vector</span>' +
      '<div class="diagram-bar-controls">' +
        '<button type="button" data-act="out" aria-label="Zoom out" hidden>−</button>' +
        '<span class="diagram-zoom-readout" hidden>100%</span>' +
        '<button type="button" data-act="in" aria-label="Zoom in">Zoom +</button>' +
        '<button type="button" data-act="fit" hidden>Fit</button>' +
        '<button type="button" data-act="expand" aria-label="Open full-screen diagram viewer">Expand</button>' +
      '</div>';
    figure.prepend(bar);

    const hint = bar.querySelector('.diagram-bar-hint');
    const btnOut = bar.querySelector('[data-act="out"]');
    const btnIn = bar.querySelector('[data-act="in"]');
    const btnFit = bar.querySelector('[data-act="fit"]');
    const readout = bar.querySelector('.diagram-zoom-readout');

    let inlineCanvas = null;
    let inlineStage = null;
    let activating = null;

    const activateInline = async (initialMode = 'fit') => {
      if (inlineCanvas) return inlineCanvas;
      if (activating) return activating;
      activating = (async () => {
        const markup = await fetchSvgText(src);
        const svgEl = parseSvgElement(markup);
        if (!svgEl) return null;
        inlineStage = document.createElement('div');
        inlineStage.className = 'diagram-stage';
        link.hidden = true;
        figure.classList.add('is-live-canvas');
        figure.append(inlineStage);
        inlineCanvas = createVectorCanvas(inlineStage, svgEl, zoom => {
          readout.textContent = `${Math.round(zoom * 100)}%`;
        }, {
          inline: true,
          initialMode,
          knownCallouts: figure._knownCallouts,
          onCalloutSelect: figure._onCalloutSelect,
        });
        hint.textContent = 'Drag to pan · Ctrl+scroll to zoom';
        btnOut.hidden = false;
        readout.hidden = false;
        btnFit.hidden = false;
        btnIn.textContent = '+';
        return inlineCanvas;
      })().finally(() => { activating = null; });
      return activating;
    };

    const deactivateInline = () => {
      if (!inlineStage) return;
      inlineStage.remove();
      inlineStage = null;
      inlineCanvas = null;
      figure.classList.remove('is-live-canvas');
      link.hidden = false;
      hint.textContent = 'Click to inspect vector';
      btnOut.hidden = true;
      readout.hidden = true;
      btnFit.hidden = true;
      btnIn.textContent = 'Zoom +';
    };

    figure._locateCallout = async num => {
      try {
        const canvas = await activateInline(isTallInSplit ? 'width' : 'fit');
        if (canvas && canvas.highlightCallout(num)) return true;
      } catch {
        // Fall back quietly if offline or SVG fails to fetch.
      }
      return false;
    };

    if (isTallInSplit) {
      figure._autoActivate = () => {
        activateInline('width').catch(() => {});
      };
      if (autoActivateObserver) autoActivateObserver.observe(figure);
      else figure._autoActivate();
    }

    link.addEventListener('click', event => {
      if (event.defaultPrevented || event.button !== 0 ||
          event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) {
        return;
      }
      event.preventDefault();
      openDiagramLightbox(src, title, link);
    });

    bar.addEventListener('click', async event => {
      const btn = event.target.closest('button[data-act]');
      if (!btn) return;
      const act = btn.dataset.act;
      if (act === 'expand') {
        openDiagramLightbox(src, title, btn);
      } else if (act === 'in') {
        const wasActive = Boolean(inlineCanvas);
        const canvas = await activateInline(isTallInSplit ? 'width' : 'fit');
        if (canvas) canvas.zoomBy(wasActive ? 1.35 : 1.8);
      } else if (act === 'out') {
        inlineCanvas?.zoomBy(1 / 1.35);
      } else if (act === 'fit') {
        if (!inlineCanvas) return;
        if (isTallInSplit) {
          if (inlineCanvas.getZoom() > 1.05) inlineCanvas.fitAll();
          else inlineCanvas.fitWidth();
        } else if (inlineCanvas.getZoom() > 1.05) {
          inlineCanvas.fitAll();
        } else {
          deactivateInline();
        }
      }
    });
  }

  document.querySelectorAll('[data-diag-flow]').forEach(enhanceFlowchart);
  document.querySelectorAll('figure.hmm-figure[data-diagram-title]').forEach(enhanceFigure);

  // Unified Callout Explorer controller for every diagram + numbered reference
  // across the site (Parts Listings, FRU Removals, Location Views, Pinout Tables).
  function enhanceCalloutExplorer(group) {
    const art = group.querySelector(':scope > .explorer-art');
    const slides = art ? [...art.querySelectorAll(':scope > .explorer-slide')] : [];
    let activeSlide = 0;

    const selectSlide = idx => {
      if (!slides.length) return;
      activeSlide = Math.max(0, Math.min(idx, slides.length - 1));
      slides.forEach((slide, i) => {
        slide.hidden = i !== activeSlide;
      });
      art.querySelectorAll(':scope > .explorer-tabs button').forEach((btn, i) => {
        btn.setAttribute('aria-selected', String(i === activeSlide));
      });
      const fig = slides[activeSlide].querySelector('figure.hmm-figure[data-diagram-title]');
      if (fig?.classList.contains('figure-tall')) fig._autoActivate?.();
    };

    if (slides.length > 1) {
      art.classList.add('is-tabbed');
      const tabs = document.createElement('div');
      tabs.className = 'explorer-tabs';
      tabs.setAttribute('role', 'tablist');
      tabs.setAttribute('aria-label', 'Diagram views');
      slides.forEach((slide, i) => {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.setAttribute('role', 'tab');
        btn.setAttribute('aria-selected', String(i === 0));
        btn.textContent = slide.dataset.slideLabel || `View ${i + 1}`;
        btn.addEventListener('click', () => selectSlide(i));
        tabs.append(btn);
      });
      art.prepend(tabs);
      selectSlide(0);
    }

    const figures = [...group.querySelectorAll('figure.hmm-figure[data-diagram-title]')];
    const entries = [...group.querySelectorAll('tr[data-callout], ol.callout-legend > li[data-callout]')];
    if (!figures.length || !entries.length) return;

    const knownCallouts = new Set(entries.map(el => el.dataset.callout).filter(Boolean));
    const drawnCallouts = fig => (fig.dataset.callouts || '').split(' ');
    const locatable = new Set(figures.flatMap(drawnCallouts));
    const highlightEntry = (num, scroll) => {
      let first = null;
      for (const el of entries) {
        const match = el.dataset.callout === num;
        el.classList.toggle('callout-active', match);
        if (match && !first) first = el;
      }
      if (first && scroll) first.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    };

    for (const fig of figures) {
      fig._knownCallouts = knownCallouts;
      fig._onCalloutSelect = num => highlightEntry(num, true);
    }

    for (const entry of entries) {
      const num = entry.dataset.callout;
      // Many IBM drawings outline their numbers as shapes, leaving no text to find.
      if (!num || !locatable.has(num)) continue;
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'callout-badge';
      btn.textContent = num;
      btn.title = `Locate callout ${num} in the diagram`;
      btn.setAttribute('aria-label', `Locate callout ${num} in the diagram`);

      if (entry.tagName === 'TR') {
        const cell = entry.querySelector('td:first-child');
        if (!cell) continue;
        cell.replaceChildren(btn);
      } else {
        const badge = entry.querySelector(':scope > .callout-num');
        if (!badge) continue;
        badge.replaceWith(btn);
      }

      btn.addEventListener('click', async () => {
        highlightEntry(num, false);
        for (const fig of figures) {
          if (drawnCallouts(fig).includes(num)) {
            if (slides.length > 1) {
              const slideIdx = slides.findIndex(s => s.contains(fig));
              if (slideIdx >= 0) selectSlide(slideIdx);
            }
            if (fig._locateCallout && await fig._locateCallout(num)) {
              fig.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
              return;
            }
          }
        }
      });
    }
  }

  document.querySelectorAll('[data-callout-explorer], .figure-legend, .figure-legend-group, .figure-parts').forEach(el => {
    if (el.dataset.explorerEnhanced) return;
    el.dataset.explorerEnhanced = '1';
    enhanceCalloutExplorer(el);
  });

  // -------------------------------------------------------------------------
  // Interactive diagnostic troubleshooter for parsed IBM MAP flowcharts.
  // Progressively enhances [data-diag-flow] while keeping the full semantic
  // step list and original diagram 1 click away.
  // -------------------------------------------------------------------------
  function enhanceFlowchart(root) {
    const toolbar = root.querySelector(':scope > .diag-toolbar');
    const wizard = root.querySelector(':scope > .diag-wizard');
    const stepsList = root.querySelector(':scope > ol.diag-steps');
    const original = root.querySelector(':scope > details.diag-original');
    if (!toolbar || !wizard || !stepsList) return;

    const steps = new Map();
    for (const li of stepsList.querySelectorAll(':scope > li.diag-step')) {
      const num = li.dataset.step;
      if (!num) continue;
      steps.set(num, {
        num,
        li,
        yes: li.dataset.yes || null,
        no: li.dataset.no || null,
        goto: li.dataset.goto || null,
        redirect: li.dataset.redirect === '1',
        question: li.querySelector(':scope > .diag-question')?.textContent?.trim() || '',
        bodyHtml: li.querySelector(':scope > .diag-step-body')?.innerHTML || '',
      });
    }
    const startNum = root.dataset.start;
    if (!startNum || !steps.has(startNum)) return;

    let mode = 'guided';
    // History entries: { num, choice: 'Yes'|'No'|'Jump'|null, via: string[] }
    let history = [{ num: startNum, choice: null, via: [] }];

    const setMode = next => {
      mode = next;
      toolbar.querySelectorAll('[data-diag-mode]').forEach(btn => {
        btn.setAttribute('aria-selected', String(btn.dataset.diagMode === mode));
      });
      wizard.hidden = mode !== 'guided';
      stepsList.hidden = mode !== 'all';
      if (original) {
        original.hidden = mode !== 'diagram';
        if (mode === 'diagram') original.open = true;
      }
    };

    const resolveTarget = targetNum => {
      const via = [];
      let cur = targetNum;
      const seen = new Set();
      while (cur && steps.has(cur) && !seen.has(cur)) {
        seen.add(cur);
        const st = steps.get(cur);
        if (st.redirect && st.goto && steps.has(st.goto)) {
          via.push(cur);
          cur = st.goto;
        } else {
          break;
        }
      }
      return { num: cur, via };
    };

    const advance = (targetNum, choiceLabel) => {
      const resolved = resolveTarget(targetNum);
      if (!steps.has(resolved.num)) return;
      history[history.length - 1] = { ...history[history.length - 1], choice: choiceLabel };
      history.push({ num: resolved.num, choice: null, via: resolved.via });
      renderWizard(true);
    };

    const renderWizard = focusCard => {
      const entry = history[history.length - 1];
      const st = steps.get(entry.num);
      if (!st) return;
      const isOutcome = !st.yes && !st.no && !st.goto;

      const trailItems = history.map((item, idx) => {
        const isLast = idx === history.length - 1;
        const viaNote = item.via.length ? ` (via ${item.via.join('→')})` : '';
        if (isLast) {
          return `<li><span class="diag-trail-current">Step ${item.num}</span>${viaNote ? `<span class="diag-trail-choice">${viaNote}</span>` : ''}</li>`;
        }
        return `<li><button type="button" data-rewind="${idx}">Step ${item.num}</button>` +
          (item.choice ? `<span class="diag-trail-choice">${item.choice}</span>` : '') + '</li>';
      }).join('');

      let decisionHtml = '';
      if (st.yes && st.no) {
        const yesFinal = resolveTarget(st.yes).num;
        const noFinal = resolveTarget(st.no).num;
        decisionHtml =
          `<div class="diag-decision">` +
            `<p class="diag-question">${st.question || 'Select the result:'}</p>` +
            `<div class="diag-choice-row">` +
              `<button type="button" class="diag-choice-btn is-yes" data-choose="Yes" data-next="${st.yes}">` +
                `<span>Yes</span><span class="diag-branch-target">Step ${yesFinal}</span>` +
              `</button>` +
              `<button type="button" class="diag-choice-btn is-no" data-choose="No" data-next="${st.no}">` +
                `<span>No</span><span class="diag-branch-target">Step ${noFinal}</span>` +
              `</button>` +
            `</div>` +
          `</div>`;
      } else if (st.goto && steps.has(st.goto)) {
        decisionHtml =
          `<div class="diag-decision">` +
            `<div class="diag-choice-row">` +
              `<button type="button" class="diag-choice-btn is-goto" data-choose="Continue" data-next="${st.goto}">` +
                `<span>Continue to Step ${st.goto}</span>` +
              `</button>` +
            `</div>` +
          `</div>`;
      } else {
        decisionHtml =
          `<div class="diag-outcome-foot">` +
            `<span>End of this diagnostic branch.</span>` +
            `<div class="diag-choice-row">` +
              (history.length > 1 ? '<button type="button" data-act="back">Back one step</button>' : '') +
              '<button type="button" data-act="restart">Start over</button>' +
            `</div>` +
          `</div>`;
      }

      const viaBadge = entry.via.length
        ? `<span class="diag-badge-via">Followed redirect from Step ${entry.via.join(', ')}</span>`
        : '';

      wizard.innerHTML =
        `<div class="diag-trail-bar">` +
          `<ol class="diag-trail" aria-label="Steps taken">${trailItems}</ol>` +
          `<div class="diag-trail-actions">` +
            `<button type="button" data-act="back"${history.length <= 1 ? ' disabled' : ''}>Back</button>` +
            `<button type="button" data-act="restart"${history.length <= 1 ? ' disabled' : ''}>Restart</button>` +
          `</div>` +
        `</div>` +
        `<div class="diag-card${isOutcome ? ' is-outcome' : ''}" tabindex="-1">` +
          `<div class="diag-card-head">` +
            `<span class="diag-step-num">Step ${st.num}</span>` +
            (isOutcome ? '<span class="diag-badge-outcome">Diagnosis / Action</span>' : '') +
            viaBadge +
          `</div>` +
          `<div class="diag-card-body">${st.bodyHtml}</div>` +
          decisionHtml +
        `</div>`;

      // Enhance any embedded mini-diagram inside this active step.
      wizard.querySelectorAll('figure.hmm-figure[data-diagram-title]').forEach(enhanceFigure);

      if (focusCard) {
        wizard.querySelector('.diag-card')?.focus({ preventScroll: true });
      }
    };

    wizard.addEventListener('click', event => {
      const choiceBtn = event.target.closest('button[data-next]');
      if (choiceBtn) {
        advance(choiceBtn.dataset.next, choiceBtn.dataset.choose || 'Next');
        return;
      }
      const rewindBtn = event.target.closest('button[data-rewind]');
      if (rewindBtn) {
        const idx = Number(rewindBtn.dataset.rewind);
        if (idx >= 0 && idx < history.length) {
          history = history.slice(0, idx + 1);
          history[history.length - 1].choice = null;
          renderWizard(true);
        }
        return;
      }
      const actBtn = event.target.closest('button[data-act]');
      if (actBtn) {
        if (actBtn.dataset.act === 'back' && history.length > 1) {
          history.pop();
          history[history.length - 1].choice = null;
          renderWizard(true);
        } else if (actBtn.dataset.act === 'restart') {
          history = [{ num: startNum, choice: null, via: [] }];
          renderWizard(true);
        }
        return;
      }
      const stepLink = event.target.closest('a[data-goto-step]');
      if (stepLink && steps.has(stepLink.dataset.gotoStep)) {
        event.preventDefault();
        advance(stepLink.dataset.gotoStep, `Step ${stepLink.dataset.gotoStep}`);
      }
    });

    toolbar.addEventListener('click', event => {
      const tab = event.target.closest('button[data-diag-mode]');
      if (tab) setMode(tab.dataset.diagMode);
    });

    // Respect direct URL hash to a specific step inside this flowchart.
    const matchHash = () => {
      const prefix = `#${root.id}-step-`;
      if (window.location.hash.startsWith(prefix)) {
        const num = window.location.hash.slice(prefix.length);
        if (steps.has(num)) {
          history = [{ num, choice: null, via: [] }];
          setMode('guided');
          renderWizard(true);
        }
      }
    };
    window.addEventListener('hashchange', matchHash);

    toolbar.hidden = false;
    renderWizard(false);
    setMode('guided');
    matchHash();
  }
})();
