(() => {
  const form = document.getElementById('library-filter');
  const fallback = document.getElementById('library-search-fallback');
  if (!form) return;

  const categories = [...document.querySelectorAll('.library-category')];
  const documents = [...document.querySelectorAll('.library-doc')];
  const jumps = document.querySelector('.library-jumps');
  const empty = document.getElementById('library-empty');

  function showEverything(error) {
    form.hidden = true;
    documents.forEach((item) => { item.hidden = false; });
    categories.forEach((category) => {
      category.hidden = false;
      const count = category.querySelector('.library-category-count');
      if (count) count.textContent = `(${category.querySelectorAll('.library-doc').length})`;
    });
    if (jumps) {
      jumps.hidden = false;
      jumps.querySelectorAll('li').forEach((item) => { item.hidden = false; });
    }
    if (empty) empty.hidden = true;
    if (fallback) fallback.hidden = false;
    console.warn('Document search could not run; every document is listed.', error);
  }

  try {
    const input = document.getElementById('library-search');
    const resultCount = document.getElementById('library-result-count');
    const reset = form.querySelector('[type="reset"]');
    const total = documents.length;
    const noun = (n) => `document${n === 1 ? '' : 's'}`;
    const allShown = `Showing all ${total} ${noun(total)}.`;
    const indexedCategories = categories.map((category) => ({
      category,
      count: category.querySelector('.library-category-count'),
      jump: jumps?.querySelector(`a[href="#${category.id}"]`)?.closest('li'),
      documents: [...category.querySelectorAll('.library-doc')].map((item) => ({
        item,
        text: item.textContent.replace(/\s+/g, ' ').toLocaleLowerCase(),
      })),
    }));

    let announceTimer = 0;
    let addressTimer = 0;

    // Wait for a pause in typing so screen readers hear one result, not every keystroke.
    function announce(message) {
      window.clearTimeout(announceTimer);
      announceTimer = window.setTimeout(() => {
        if (resultCount.textContent !== message) resultCount.textContent = message;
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
        indexedCategories.forEach(({ category, count, jump, documents: entries }) => {
          let inCategory = 0;
          entries.forEach(({ item, text }) => {
            const matches = words.every((word) => text.includes(word));
            item.hidden = !matches;
            inCategory += Number(matches);
          });
          category.hidden = inCategory === 0;
          if (jump) jump.hidden = category.hidden;
          if (count) count.textContent = words.length ? `(${inCategory} of ${entries.length})` : `(${entries.length})`;
          visible += inCategory;
        });
        empty.hidden = visible !== 0;
        if (jumps) jumps.hidden = visible === 0;
        reset.disabled = input.value.length === 0;
        if (!words.length) announce(allShown);
        else if (visible === 0) announce(`No documents match “${query}”.`);
        else announce(`${visible} of ${total} ${noun(total)} ${visible === 1 ? 'matches' : 'match'} “${query}”.`);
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
