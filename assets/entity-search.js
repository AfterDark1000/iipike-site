/* Local search across both featured and collapsed entities. */
(() => {
  'use strict';
  const input = document.getElementById('entity-filter');
  const status = document.getElementById('entity-filter-status');
  if (!input || !status) return;
  const sections = [...document.querySelectorAll('[data-entity-section]')].map(section => ({
    section,
    featured: section.querySelector('[data-entity-featured]'),
    more: section.querySelector('[data-entity-more]'),
    cards: [...section.querySelectorAll('.entity-tile')],
    wasOpen: false
  }));
  const total = sections.reduce((sum, group) => sum + group.cards.length, 0);
  const normalize = text => (text || '').toLocaleLowerCase('ru-RU').normalize('NFKC').trim();
  let searching = false;
  const update = () => {
    const query = normalize(input.value);
    const active = Boolean(query);
    let shown = 0;
    sections.forEach(group => {
      const {section, featured, more, cards} = group;
      if (more && active && !searching) group.wasOpen = more.open;
      cards.forEach(card => {
        const match = normalize(card.querySelector('strong')?.textContent).includes(query);
        card.hidden = !match;
        if (match) shown++;
      });
      const hasMatch = container => [...container.querySelectorAll('.entity-tile')].some(card => !card.hidden);
      featured.hidden = active && !hasMatch(featured);
      if (more) {
        more.hidden = active && !hasMatch(more);
        if (active) more.open = !more.hidden;
        else if (searching) more.open = group.wasOpen;
      }
      section.hidden = active && !cards.some(card => !card.hidden);
      section.classList.toggle('entity-search-active', active);
    });
    searching = active;
    status.textContent = active ? ('Найдено: ' + shown) : ('В справочнике ' + total + ' названий · поиск по всему каталогу');
  };
  input.addEventListener('input', update);
  input.addEventListener('search', update);
  window.addEventListener('pageshow', update);
  update();
})();
