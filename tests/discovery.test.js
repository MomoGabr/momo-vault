const test = require('node:test');
const assert = require('node:assert/strict');
const D = require('../docs/discovery.js');

const film = (id, fields = {}) => ({
  imdb_id: id, category: 'movie', genres: ['Drama'], creators: [], runtime: 90,
  ch_flatrate: [{name: 'Prime', link: 'https://example.org/prime'}], ...fields,
});

test('la prima pagina include film senza stima e generi poco visti; il catalogo resta completo', () => {
  const group = (n, name, data) => Array.from({length: n}, (_, i) => film(name + i, data));
  const history = group(150, 'seen', {watched: true});
  const choices = [
    ...group(120, 'match', {personal_score: 114, creators: ['Criticker', 'MovieLens']}),
    ...group(40, 'gem', {creators: ['Critico A', 'Critico B']}),
    ...group(100, 'explore', {genres: ['Documentary'], creators: ['Critico C']}),
  ];
  D.prepare([...history, ...choices], 'test');
  const ordered = D.rank(choices);
  const page = ordered.slice(0, 20);
  assert.equal(page.filter(m => m.personal_score).length, 12);
  assert.equal(page.filter(m => m.critic_count === 2).length, 5);
  assert.equal(page.filter(m => m.genres.includes('Documentary')).length, 3);
  assert.equal(new Set(ordered).size, choices.length);
  const sparse = choices.filter(m => m.personal_score);
  assert.equal(new Set(D.rank(sparse)).size, sparse.length);
});

test('modelli e recensioni ripetute non sono critici in più; la ricerca è blind fino alla visione', () => {
  const m = film('film', {it_title: 'Titolo', directors: ['Regista Segreto'],
    creators: ['MovieLens', 'Criticker', 'A', 'A'], recommendations: [{video_title: 'Recensione Segreta'}]});
  D.prepare([m]);
  assert.equal(m.critic_count, 1);
  assert.match(D.searchText(m, 'Drammatico'), /Titolo.*Drammatico/);
  assert.doesNotMatch(D.searchText(m), /Segret/);
  m.watched = true;
  assert.match(D.searchText(m), /Regista Segreto.*Recensione Segreta/);
});

test('Stasera non allarga il paese, il servizio, la durata o il genere per riempire tre posti', () => {
  const movie = film('match');
  const list = [movie, film('seen', {watched: true}), film('slow', {runtime: 91}),
    film('no-time', {runtime: null}), film('series', {category: 'show'}), film('wrong-mood', {genres: ['Horror']}),
    film('extra', {ch_flatrate: [{name: 'Prime Channel', link: 'https://example.org/add-on'}]}),
    film('other', {ch_flatrate: [], it_flatrate: movie.ch_flatrate}),
    film('missing', {ch_flatrate: [{name: 'Prime', link: ''}]})];
  const opts = {country: 'CH', subscriptions: new Set(['Prime']), minutes: 90, mood: 'thoughtful', skipped: {match: 200}};
  const scaryComedy = film('horror', {genres: ['Comedy', 'Horror']});
  assert.deepEqual(D.eligible([scaryComedy], {...opts, mood: 'light'}), []);
  assert.deepEqual(D.eligible(list, opts, 199), []);
  assert.deepEqual(D.draw(D.eligible(list, opts, 200)), [movie]);
  opts.country = 'IT';
  assert.deepEqual(D.eligible(list, opts, 201).map(m => m.imdb_id), ['other']);
});

test('la seconda terna cambia senza ripetizioni e riutilizza solo film ancora disponibili', () => {
  const movies = Array.from({length: 6}, (_, i) => film(i, {personal_score: 100 + i, creators: ['A']}));
  D.prepare(movies);
  const first = D.draw(movies);
  const next = D.draw(movies, first);
  assert.equal(new Set([...first, ...next]).size, 6);
  const narrowed = D.draw([first[1], next[0]], first);
  assert.deepEqual(new Set(narrowed), new Set([first[1], next[0]]));
});

test('evita lo stesso cast o regista anche dopo uno scarto, senza svuotare una ricerca per attore', () => {
  const a = film('a', {cast: 'A, B', personal_score: 110});
  const b = film('b', {cast: 'B, C', creators: ['Critico']});
  const c = film('c', {directors: ['D'], creators: ['Critico']});
  const d = film('d', {directors: ['D']});
  const e = film('e', {cast: 'E'});
  const list = [a, b, c, d, e];
  D.prepare(list);
  assert.deepEqual(new Set(D.draw(list)), new Set([a, c, e]));
  assert.deepEqual(D.draw(list, [], [a, d]), [e]);
  assert.deepEqual(new Set(D.draw([a, b])), new Set([a, b]));
});

test('errore assoluto su 10 con denominatori separati, senza voti storici o importati in ritardo', () => {
  const rated = film('a', {watched: true, my_rating: 9, forecast: {at: 10, ml: 4, psi: 70}});
  const second = film('b', {watched: true, my_rating: 5, forecast: {at: 10, ml: 4, psi: null}});
  const skipped = [{watched: false}, {firstEvent: 9999}, {my_rating: null}, {forecast: null}, {category: 'show'}];
  const stats = D.accuracy([rated, second, ...skipped.map(extra => ({...rated, ...extra}))]);
  assert.deepEqual(stats, [{name: 'MovieLens', n: 2, mae: 2}, {name: 'Criticker', n: 1, mae: 2}]);
  assert.equal(D.comparisons(second)[0].delta, -3);
});
