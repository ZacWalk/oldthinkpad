(() => {
  const form = document.getElementById('catalog-filter');
  const fallback = document.getElementById('catalog-search-fallback');
  if (!form) return;

  const groups = [...document.querySelectorAll('.home-catalog .machine-group')];
  const cards = [...document.querySelectorAll('.home-catalog .machine-card')];
  const jumps = document.querySelector('.catalog-jumps');
  const empty = document.getElementById('catalog-empty');

  function showEverything(error) {
    form.hidden = true;
    groups.forEach((group) => { group.hidden = false; });
    cards.forEach((card) => { card.hidden = false; });
    if (jumps) {
      jumps.hidden = false;
      jumps.querySelectorAll('li').forEach((item) => { item.hidden = false; });
    }
    if (empty) empty.hidden = true;
    if (fallback) fallback.hidden = false;
    console.warn('Machine search could not run; every machine is listed.', error);
  }

  // "1993–95" also matches searches for 1994.
  function expandYears(text) {
    const match = /(\d{4})(?:\s*[–-]\s*(\d{2,4}))?/.exec(text);
    if (!match) return '';
    const first = Number(match[1]);
    let last = match[2] ? Number(match[2]) : first;
    if (last < 100) last += Math.floor(first / 100) * 100;
    const years = [];
    for (let year = first; year <= last && years.length < 20; year += 1) years.push(year);
    return years.join(' ');
  }

  try {
    const input = document.getElementById('catalog-search');
    const count = document.getElementById('catalog-result-count');
    const reset = form.querySelector('[type="reset"]');
    const emptyQuery = document.getElementById('catalog-empty-query');
    const libraryLink = document.getElementById('catalog-library-link');
    const total = cards.length;
    const allShown = `Showing all ${total} machine references.`;
    const indexedGroups = groups.map((group) => ({
      group,
      jump: jumps?.querySelector(`a[href="#${group.id}"]`)?.closest('li'),
      cards: [...group.querySelectorAll('.machine-card')].map((card) => ({
        card,
        text: [
          card.textContent,
          card.dataset.keywords ?? '',
          expandYears(card.querySelector('.machine-card-era')?.textContent ?? ''),
        ].join(' ').replace(/\s+/g, ' ').toLocaleLowerCase(),
      })),
    }));

    let announceTimer = 0;
    let addressTimer = 0;

    // Wait for a pause in typing so screen readers hear one result, not every keystroke.
    function announce(message) {
      window.clearTimeout(announceTimer);
      announceTimer = window.setTimeout(() => {
        if (count.textContent !== message) count.textContent = message;
      }, 400);
    }

    function rememberQuery(query) {
      window.clearTimeout(addressTimer);
      addressTimer = window.setTimeout(() => {
        try {
          const url = new URL(window.location.href);
          if (query) url.searchParams.set('q', query);
          else url.searchParams.delete('q');
          if (url.href !== window.location.href) window.history.replaceState(window.history.state, '', url);
        } catch (error) {
          // The search still works if the address cannot be updated.
        }
      }, 400);
    }

    function filter() {
      try {
        const query = input.value.trim();
        const words = query.toLocaleLowerCase().split(/\s+/).filter(Boolean);
        let visible = 0;
        indexedGroups.forEach(({ group, jump, cards: entries }) => {
          let inGroup = 0;
          entries.forEach(({ card, text }) => {
            const matches = words.every((word) => text.includes(word));
            card.hidden = !matches;
            inGroup += Number(matches);
          });
          group.hidden = inGroup === 0;
          if (jump) jump.hidden = group.hidden;
          visible += inGroup;
        });
        empty.hidden = visible !== 0;
        if (jumps) jumps.hidden = visible === 0;
        reset.disabled = input.value.length === 0;
        if (visible === 0) {
          emptyQuery.textContent = `“${query}”`;
          libraryLink.href = `/library?q=${encodeURIComponent(query)}`;
        }
        if (!words.length) announce(allShown);
        else if (visible === 0) announce(`No machine references match “${query}”.`);
        else announce(`${visible} of ${total} machine references ${visible === 1 ? 'matches' : 'match'} “${query}”.`);
        rememberQuery(query);
      } catch (error) {
        showEverything(error);
      }
    }

    form.addEventListener('submit', (event) => {
      event.preventDefault();
      filter();
    });
    form.addEventListener('reset', (event) => {
      event.preventDefault();
      input.value = '';
      filter();
      input.focus();
    });
    input.addEventListener('input', filter);

    const initial = new URLSearchParams(window.location.search).get('q');
    if (initial) input.value = initial;
    form.hidden = false;
    if (fallback) fallback.hidden = true;
    filter();
  } catch (error) {
    showEverything(error);
  }
})();
