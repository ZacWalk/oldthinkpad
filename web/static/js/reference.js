(() => {
  const sidebar = document.querySelector('.mt-toc-side');
  const disclosure = sidebar?.querySelector('details');
  const toggle = disclosure?.querySelector('summary');
  const navigation = disclosure?.querySelector('.mt-toc-nav');
  if (!navigation || !toggle) {
    console.error('The service reference is missing its contents navigation.');
    return;
  }

  navigation.id = 'reference-contents';
  const filter = document.createElement('div');
  filter.className = 'toc-filter';
  const label = document.createElement('label');
  label.htmlFor = 'reference-search';
  label.textContent = 'Find a section';
  const row = document.createElement('div');
  row.className = 'toc-filter-row';
  const input = document.createElement('input');
  input.id = label.htmlFor;
  input.type = 'search';
  input.placeholder = 'e.g. battery or memory';
  input.autocomplete = 'off';
  input.setAttribute('aria-controls', navigation.id);
  const clear = document.createElement('button');
  clear.type = 'button';
  clear.textContent = 'Clear';
  clear.setAttribute('aria-label', 'Clear section search');
  const status = document.createElement('p');
  status.className = 'toc-filter-status';
  status.setAttribute('role', 'status');
  status.setAttribute('aria-live', 'polite');
  status.setAttribute('aria-atomic', 'true');
  row.append(input, clear);
  filter.append(label, row, status);
  navigation.querySelector('.mt-toc-heading').after(filter);

  const groups = [...navigation.querySelectorAll('.toc-block')].map(group => ({
    element: group,
    items: [...group.querySelectorAll('li')].map(item => ({
      element: item,
      text: item.textContent.toLocaleLowerCase(),
    })),
  }));
  const total = groups.reduce((count, group) => count + group.items.length, 0);
  const filterContents = () => {
    const terms = input.value.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);
    let visible = 0;
    for (const group of groups) {
      let matches = 0;
      for (const item of group.items) {
        item.element.hidden = !terms.every(term => item.text.includes(term));
        matches += Number(!item.element.hidden);
      }
      group.element.hidden = matches === 0;
      visible += matches;
    }
    clear.disabled = input.value.length === 0;
    const noun = total === 1 ? 'section' : 'sections';
    if (terms.length === 0) {
      status.textContent = `${total} ${noun}`;
    } else {
      status.textContent = visible === 0
        ? 'No matching sections. Try another term or clear the search.'
        : `${visible} of ${total} ${noun}`;
    }
  };
  input.addEventListener('input', filterContents);
  clear.addEventListener('click', () => {
    input.value = '';
    filterContents();
    input.focus();
  });
  filterContents();

  const mobile = window.matchMedia('(max-width: 900px)');
  const updateLayout = () => {
    toggle.hidden = !mobile.matches;
    if (mobile.matches && navigation.contains(document.activeElement)) {
      toggle.focus();
    }
    disclosure.open = !mobile.matches;
  };
  if (mobile.addEventListener) mobile.addEventListener('change', updateLayout);
  else mobile.addListener(updateLayout);
  updateLayout();

  const links = [...navigation.querySelectorAll('a[href^="#"]')];
  const updateCurrent = () => {
    for (const link of links) {
      if (link.hash === window.location.hash) {
        link.setAttribute('aria-current', 'location');
      } else {
        link.removeAttribute('aria-current');
      }
    }
  };
  navigation.addEventListener('click', event => {
    const link = event.target.closest('a[href^="#"]');
    if (!link || event.defaultPrevented || event.button !== 0 ||
        event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) {
      return;
    }
    const section = document.getElementById(decodeURIComponent(link.hash.slice(1)));
    if (section) {
      section.tabIndex = -1;
      section.focus({ preventScroll: true });
      if (mobile.matches) disclosure.open = false;
    }
  });
  window.addEventListener('hashchange', updateCurrent);
  updateCurrent();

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
})();
