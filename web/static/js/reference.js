(() => {
  const scrollRegions = [...document.querySelectorAll('.table-scroll, .page-body pre')];
  const updateScrollRegion = element => {
    if (element.clientWidth > 0 && element.scrollWidth > element.clientWidth + 1) {
      const heading = element.closest('.doc-section')?.querySelector('.doc-section-title');
      const name = heading?.textContent.replace(/\s*#\s*$/, '').trim() || 'Service reference';
      element.tabIndex = 0;
      element.setAttribute('role', 'region');
      element.setAttribute('aria-label', `${name}: scrollable ${element.tagName === 'PRE' ? 'text' : 'table'}`);
    } else {
      element.removeAttribute('tabindex');
      element.removeAttribute('role');
      element.removeAttribute('aria-label');
    }
  };
  const refreshScrollRegions = () => scrollRegions.forEach(updateScrollRegion);
  if ('ResizeObserver' in window) {
    const observer = new ResizeObserver(entries => {
      for (const entry of entries) updateScrollRegion(entry.target);
    });
    scrollRegions.forEach(element => observer.observe(element));
  } else {
    window.addEventListener('resize', refreshScrollRegions);
  }
  document.addEventListener('load', event => {
    if (event.target instanceof HTMLImageElement) {
      const region = event.target.closest('.table-scroll, pre');
      if (region) updateScrollRegion(region);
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
})();
