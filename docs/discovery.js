// Regole comuni al catalogo e a Stasera. Nessuna dipendenza dal browser.
const Discovery = (() => {
  const models = new Set(['MovieLens', 'Criticker']);
  const moods = {
    light: ['Comedy', 'Romance', 'Animation', 'Family', 'Musical'],
    thoughtful: ['Drama', 'Documentary', 'Biography', 'History', 'War'],
    strange: ['Sci-Fi', 'Science-Fiction', 'Fantasy', 'Horror', 'Mystery', 'Anime'],
  };

  function searchText(m, translatedGenres) {
    const fields = [m.it_title, m.orig_title, m.year, m.cast, ...(m.genres || []), translatedGenres];
    if (m.watched) {
      fields.push(...(m.directors || []), ...(m.recommendations || []).map(r => r.video_title));
    }
    return fields.join(' ');
  }

  // Stabile durante la giornata: un cambio di filtro non rimescola tutti i pareggi.
  function dailyOrder(key) {
    let n = 2166136261;
    for (const c of key) n = Math.imul(n ^ c.charCodeAt(0), 16777619);
    return (n >>> 0) / 4294967296;
  }

  function prepare(items, day = new Date().toDateString()) {
    const frequencies = new Map();
    let movies = 0, watched = 0;
    for (const m of items) {
      m.critic_count = new Set(m.creators.filter(name => !models.has(name))).size;
      if (m.category !== 'movie') continue;
      movies++;
      if (m.watched) watched++;
      for (const genre of m.genres || []) {
        if (!frequencies.has(genre)) frequencies.set(genre, {total: 0, seen: 0});
        const freq = frequencies.get(genre);
        freq.total++;
        if (m.watched) freq.seen++;
      }
    }
    for (const m of items) {
      if (m.category !== 'movie') continue;
      m._day = dailyOrder(`${m.imdb_id || m.it_title}:${day}`);
      // Confronta il peso del genere nello storico con il suo peso nel catalogo.
      // Un genere raro in assoluto non è per forza una scoperta per questa persona.
      const novelty = (m.genres || []).map(g => {
        const {total, seen} = frequencies.get(g);
        const expected = total * watched / movies;
        return (expected + 1) / (expected + seen + 2);
      });
      const mean = novelty.length ? novelty.reduce((a, b) => a + b, 0) / novelty.length : 0.5;
      m._explore = mean + 0.25 * m._day;
    }
  }

  function pools(films) {
    const scored = m => Number.isFinite(m.personal_score);
    const byDay = (a, b) => b._day - a._day;
    const affinity = films.filter(scored).sort((a, b) =>
      b.personal_score - a.personal_score || b.critic_count - a.critic_count || byDay(a, b));
    const critics = films.filter(m => m.critic_count > 0).sort((a, b) =>
      Number(b.critic_count >= 2) - Number(a.critic_count >= 2) ||
      Number(scored(a)) - Number(scored(b)) || b.critic_count - a.critic_count || byDay(a, b));
    const exploration = films.slice().sort((a, b) => b._explore - a._explore);
    return [affinity, critics, exploration];
  }

  // 12 affinità, 5 critica, 3 esplorazione. L'ultima lista include anche tutti i
  // candidati rimasti: nessuna perdita se un filtro svuota una delle altre due.
  const pattern = [0, 1, 0, 2, 0, 0, 1, 0, 0, 2, 1, 0, 0, 1, 0, 0, 2, 0, 1, 0];
  function rank(films) {
    const lists = pools(films);
    const next = [0, 0, 0];
    const result = new Set();
    for (let i = 0; i < films.length; i++) {
      const slot = pattern[i % pattern.length];
      for (const j of [slot, 0, 1, 2]) {
        const list = lists[j];
        while (next[j] < list.length && result.has(list[next[j]])) next[j]++;
        if (next[j] < list.length) {
          result.add(list[next[j]++]);
          break;
        }
      }
    }
    return [...result];
  }

  function playableOffers(m, country, subscriptions) {
    const offers = m[`${country.toLowerCase()}_flatrate`] || [];
    return offers.filter(p => /^https?:\/\//i.test(p.link) &&
      (!subscriptions.size || subscriptions.has(p.name)));
  }

  function eligible(films, {country, subscriptions, minutes, mood, skipped}, now = Date.now()) {
    return films.filter(m => {
      if (m.category !== 'movie' || m.watched || skipped[m.imdb_id || m.detail_key] > now) return false;
      if (minutes && !(m.runtime > 0 && m.runtime <= minutes)) return false;
      if (moods[mood] && !(m.genres || []).some(g => moods[mood].includes(g))) return false;
      if (mood === 'light' && m.genres.some(g => ['Horror', 'Thriller', 'War'].includes(g))) return false;
      return playableOffers(m, country, subscriptions).length > 0;
    });
  }

  function draw(films, previous = [], kept = [], random = Math.random) {
    const count = 3 - kept.length;
    const picks = [];
    const people = m => [...(m.directors || []), ...(m.cast || '').split(',')]
      .map(name => name.trim().toLowerCase()).filter(Boolean);
    const used = new Set(kept.flatMap(people));
    const repeats = m => people(m).some(name => used.has(name));
    const pick = m => {
      picks.push(m);
      for (const name of people(m)) used.add(name);
    };
    const fresh = films.filter(m => !previous.includes(m) && !kept.includes(m));
    // Un titolo per percorso, senza rivelare quale. Solo se necessario riusa
    // qualche carta della mano precedente, mai un film escluso dai filtri.
    for (const pool of [fresh, previous.filter(m => films.includes(m) && !kept.includes(m))]) {
      if (picks.length >= count || !pool.length) continue;
      for (const list of pools(pool)) {
        if (picks.length >= count) break;
        const top = [];
        for (const m of list) {
          if (!picks.includes(m) && !repeats(m)) top.push(m);
          if (top.length === 12) break;
        }
        if (top.length) pick(top[Math.floor(random() * top.length)]);
      }
      // Titoli con cast o regista in comune restano validi se non ci sono alternative
      // (ad esempio quando si sta cercando proprio un attore).
      for (const diverse of [true, false]) {
        for (const m of pool) {
          if (picks.length >= count) break;
          if (!picks.includes(m) && (!diverse || !repeats(m))) pick(m);
        }
      }
    }
    for (let i = picks.length - 1; i > 0; i--) {
      const j = Math.floor(random() * (i + 1));
      [picks[i], picks[j]] = [picks[j], picks[i]];
    }
    return picks;
  }

  function hasPrewatch(m) {
    return m.category === 'movie' && !!m.watched && !!m.forecast &&
      (m.firstEvent ?? Infinity) > m.forecast.at * 1000;
  }

  function comparisons(m) {
    if (!hasPrewatch(m) || !Number.isInteger(m.my_rating) || m.my_rating < 1 || m.my_rating > 10) return [];
    const f = m.forecast;
    const pairs = [];
    if (f.ml > 0 && f.ml <= 5) pairs.push(['MovieLens', f.ml * 2]);
    if (f.psi > 0 && f.psi <= 100) pairs.push(['Criticker', f.psi / 10]);
    return pairs.map(([name, expected]) => ({name, expected, delta: m.my_rating - expected}));
  }

  function accuracy(films) {
    const stats = {};
    for (const m of films) {
      for (const {name, delta} of comparisons(m)) {
        if (!stats[name]) stats[name] = {n: 0, error: 0};
        stats[name].n++;
        stats[name].error += Math.abs(delta);
      }
    }
    return Object.entries(stats).map(([name, {n, error}]) => ({name, n, mae: error / n}));
  }

  return {searchText, prepare, rank, playableOffers, eligible, draw, hasPrewatch, comparisons, accuracy};
})();

if (typeof module !== 'undefined') module.exports = Discovery;
