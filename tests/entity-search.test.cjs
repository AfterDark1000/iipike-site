const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const script = fs.readFileSync(path.join(__dirname, '../assets/entity-search.js'), 'utf8');

function fixture() {
  const card = name => ({hidden: false, querySelector: () => ({textContent: name})});
  const group = (popular, rare) => {
    const featuredCards = popular.map(card), moreCards = rare.map(card);
    const featured = {hidden: false, querySelectorAll: () => featuredCards};
    const more = rare.length ? {hidden: false, open: false, querySelectorAll: () => moreCards} : null;
    const section = {hidden: false, classList: {toggle() {}},
      querySelector: key => key === '[data-entity-featured]' ? featured : more,
      querySelectorAll: () => [...featuredCards, ...moreCards]};
    return {section, featured, more, featuredCards, moreCards};
  };
  const companies = group(['OpenAI', 'Google'], ['ASML', 'Яндекс']);
  const products = group(['Claude'], ['GigaChat']);
  const events = {};
  const input = {value: '', addEventListener: (event, callback) => {events[event] = callback;}};
  const status = {textContent: ''};
  vm.runInNewContext(script, {
    document: {getElementById: id => id === 'entity-filter' ? input : status,
      querySelectorAll: () => [companies.section, products.section]},
    window: {addEventListener() {}}
  });
  return {companies, products, status, search(value) {input.value = value; events.input();}};
}

test('closed rare cards are searchable, and clearing restores initial state', () => {
  const {companies, products, status, search} = fixture();
  assert.equal(companies.more.open, false);
  search('  яНДЕКС  ');
  assert.equal(companies.more.open, true);
  assert.equal(companies.featured.hidden, true);
  assert.equal(companies.moreCards[0].hidden, true);
  assert.equal(companies.moreCards[1].hidden, false);
  assert.equal(products.section.hidden, true);
  assert.equal(status.textContent, 'Найдено: 1');
  search('');
  assert.equal(companies.more.open, false);
  assert.equal(products.section.hidden, false);
  assert.equal(companies.moreCards[0].hidden, false);
  assert.match(status.textContent, /6 названий/);
});

test('search preserves independently expanded lists and handles zero results', () => {
  const {companies, products, status, search} = fixture();
  companies.more.open = true;
  search('claude');
  assert.equal(companies.section.hidden, true);
  assert.equal(products.featured.hidden, false);
  assert.equal(products.more.hidden, true);
  search('нет такого');
  assert.equal(status.textContent, 'Найдено: 0');
  assert.equal(products.section.hidden, true);
  search('');
  assert.equal(companies.more.open, true);
  assert.equal(products.more.open, false);
});
