const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const Discovery = require('../docs/discovery.js');

test('la build di Pages conserva lo storico e sblocca recensioni e stime anche dopo un aggiornamento live', () => {
  const read = file => fs.readFileSync(path.join(__dirname, '..', file), 'utf8');
  const db = JSON.parse(read('cine_db.json'));
  const seen = new Set(db.watched_imdb);
  const context = vm.createContext({window: {}, Discovery});
  const load = file => vm.runInContext(read('docs/' + file), context, {filename: file});
  const html = read('docs/index.html');
  for (const [, source] of html.matchAll(/<script>([\s\S]*?)<\/script>/g)) new vm.Script(source);
  for (const [, asset] of html.matchAll(/(?:src|href)="\.\/([\w.-]+\.(?:js|css))"/g)) assert.ok(read('docs/' + asset));
  load('catalog.js');
  load('vault.js');
  const vault = vm.runInContext('VaultData', context);
  const items = vault.items;
  const originals = new Map(Object.entries(db.items)
    .filter(([, m]) => ['movie', 'show'].includes(m.category || 'movie'))
    .map(([key, m]) => [m.imdb_id || key, m]));
  assert.ok(items.length > 0);
  assert.equal(items.length, originals.size);
  for (const m of items) {
    m.category ||= 'movie';
    const key = m.imdb_id || m.detail_key;
    assert.equal(!!m.watched, seen.has(key));
    assert.equal(m.my_rating, db.ratings_imdb[key]);
    assert.equal(m.recommendations, undefined);
    assert.equal(m.forecast, undefined);
    assert.ok((m.sim || []).every(i => items[i] && items[i] !== m));
  }
  load('reviews.js');
  vault.loadWatched(() => {});
  for (const m of items) {
    if (!m.watched) {
      assert.equal(m.recommendations, undefined);
      assert.equal(m.forecast, undefined);
      continue;
    }
    const src = originals.get(m.imdb_id || m.detail_key);
    assert.equal(m.recommendations.length, src.recommendations.length);
  }
  const fresh = items.find(m => !m.watched && db.prewatch_imdb[m.imdb_id]);
  assert.ok(fresh);
  fresh.watched = true;
  fresh.my_rating = 8;
  vault.loadWatched(() => {});
  assert.equal(fresh.forecast.ml, db.prewatch_imdb[fresh.imdb_id].ml);
  assert.ok(fresh.hasForecast);
});
