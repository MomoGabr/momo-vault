// Le tabelle di decodifica viaggiano insieme ai dati generati da cine_dashboard.py.
const VaultData = (() => {
  const {keys, prefixes, sources, genres, rubrics, items: packed, updated} = window.VAULT_CATALOG;
  const expand = (list, x) => typeof x === 'number' ? list[x] : x;
  const url = u => u && u[0] === '^' && prefixes[u[1]] ? prefixes[u[1]] + u.slice(2) : u;

  const items = packed.map(row => {
    const movie = {};
    for (const [k, v] of Object.entries(row)) {
      const key = keys[k] || k;
      if (k === 'p' || k === 'u') movie[key] = url(v);
      else if (k === 'ch' || k === 'it' || k === 'no') {
        movie[key] = v.map(([name, link]) => ({name, link: url(link || '')}));
      } else if (k === 'gn') movie[key] = v.map(g => expand(genres, g));
      else if (k === 'cr') movie[key] = v.map(c => expand(sources, c));
      else if (k === 'ru') movie[key] = v.map(r => expand(rubrics, r));
      else if (k === 'w') movie[key] = Boolean(v);
      else movie[key] = v;
    }
    return movie;
  });
  delete window.VAULT_CATALOG;

  function review([source, external, id, title, timestamp, seconds]) {
    const creator = expand(sources, source);
    return external
      ? {creator, external_rec_url: url(id), timestamp: title}
      : {creator, video_id: id, video_title: title, timestamp, seconds};
  }

  let status = 'idle';
  function loadWatched(reindex, rerender) {
    if (window.VAULT_REVIEWS) {
      for (const m of items) {
        if (!m.watched) continue;
        if (!m.recommendations) {
          const detail = window.VAULT_REVIEWS[m.imdb_id || m.detail_key];
          m.recommendations = (detail?.r || []).map(review);
          m.forecast = detail?.forecast;
          reindex(m);
        }
        m.hasForecast = Discovery.hasPrewatch(m);
      }
      return 'ready';
    }
    if (status === 'idle') {
      status = 'loading';
      const script = document.createElement('script');
      script.src = './reviews.js';
      script.onload = () => rerender();
      script.onerror = () => {
        status = 'offline';
        window.addEventListener('online', () => { status = 'idle'; rerender(); }, {once: true});
        rerender();
      };
      document.head.appendChild(script);
    }
    return status;
  }

  return {items, updated, loadWatched};
})();
