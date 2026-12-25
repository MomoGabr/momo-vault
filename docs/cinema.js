// Stasera usa la selezione del catalogo, ma mantiene durata e atmosfera locali.
const Tonight = (() => {
  const panel = document.getElementById('tonight');
  const trigger = document.getElementById('btnRoulette');
  const grid = document.getElementById('nightGrid');
  const blind = document.getElementById('nightBlind');
  const restore = document.getElementById('nightRestore');
  const roll = document.getElementById('nightRoll');
  const status = document.getElementById('nightStatus');
  const key = m => m.imdb_id || m.detail_key;
  const clock = new Intl.DateTimeFormat('it-IT', {hour: '2-digit', minute: '2-digit'});
  const countries = new Map();
  let films = [], picks = [], pool = [];
  let country, subscriptions, timer;

  function readLocal(name, fallback) {
    try { return JSON.parse(localStorage.getItem(name)) ?? fallback; }
    catch { return fallback; }
  }

  function saveLocal(name, value) {
    try { localStorage.setItem(name, JSON.stringify(value)); } catch { /* solo sessione */ }
  }

  let skipped = readLocal('momo_vault_not_tonight', {});
  blind.checked = readLocal('momo_vault_blind', false) === true;

  function setOpen(open) {
    panel.hidden = !open;
    document.body.classList.toggle('tonight-mode', open);
    trigger.setAttribute('aria-expanded', String(open));
    clearInterval(timer);
    if (open) timer = setInterval(updateClock, 30000);
  }

  function resetFilters() {
    panel.querySelector('[name="minutes"][value="0"]').checked = true;
    panel.querySelector('[name="mood"][value="any"]').checked = true;
  }

  function updateClock() {
    const now = new Date();
    grid.querySelectorAll('[data-runtime]').forEach(el => {
      const end = new Date(now.getTime() + Number(el.dataset.runtime) * 60000);
      const tomorrow = end.toDateString() !== now.toDateString();
      el.textContent = `Fine ${clock.format(end)}${tomorrow ? ' (+1)' : ''}`;
    });
  }

  // Il paese del film è facoltativo e distinto da quello del catalogo streaming.
  function productionCountry(m) {
    if (!m.imdb_id || !Intl.DisplayNames) return Promise.resolve('');
    if (!countries.has(m.imdb_id)) {
      const result = fetch(`https://api.trakt.tv/movies/${m.imdb_id}?extended=full`, {headers: TRAKT_HEADERS})
        .then(r => r.ok ? r.json() : null)
        .then(data => /^[a-z]{2}$/i.test(data?.country)
          ? new Intl.DisplayNames(['it'], {type: 'region'}).of(data.country.toUpperCase()) : '')
        .catch(() => '');
      countries.set(m.imdb_id, result);
    }
    return countries.get(m.imdb_id);
  }

  function card(m, index) {
    const number = String(index + 1).padStart(2, '0');
    const title = blind.checked ? `Sala ${number}` : escapeHtmlStr(m.it_title);
    const poster = !blind.checked && m.poster_url
      ? `<img src="${escapeHtmlStr(m.poster_url)}" alt="" onerror="this.remove()">` : '';
    const ticket = `<span class="night-ticket" aria-hidden="true">${number}</span>${poster}`;
    const cover = blind.checked ? `<div class="night-poster">${ticket}</div>`
      : `<button type="button" class="night-poster" data-plot="${index}" aria-label="Trama: ${title}">${ticket}</button>`;
    const offers = Discovery.playableOffers(m, country, subscriptions);
    const links = offers.map((p, i) => {
      const action = i ? '' : blind.checked ? 'Mi fido · ' : 'Guarda su ';
      return `<a href="${escapeHtmlStr(p.link)}" target="_blank" rel="noopener noreferrer">${action}${escapeHtmlStr(shortProvName(p.name))} ↗</a>`;
    });
    const info = [!blind.checked && m.year, formatRuntime(m.runtime), formatGenresIt(m.genres)].filter(Boolean);
    return `<article class="night-card">
      ${cover}
      <div class="night-copy">
        ${m.runtime ? `<span class="night-end" data-runtime="${m.runtime}"></span>` : ''}
        <h2>${title}</h2>
        <p>${escapeHtmlStr(info.join(' · '))}<span class="night-country"></span></p>
        <div class="night-play">${links[0]}${links.length > 1 ? `<details><summary>Altre piattaforme (${links.length - 1})</summary>${links.slice(1).join('')}</details>` : ''}</div>
        <div class="night-card-actions">
          ${blind.checked ? '' : `<button type="button" data-plot="${index}">Trama</button>`}
          <button type="button" data-skip="${index}" title="Escludi per 24 ore da Stasera">Non stasera</button>
        </div>
      </div>
    </article>`;
  }

  function paint() {
    grid.innerHTML = picks.map(card).join('') || `<div class="night-empty">
      <h2>Nessun film disponibile con queste scelte</h2>
      <p>Prova un'altra durata o atmosfera, controlla le piattaforme o rimuovi un filtro.</p>
      <button type="button" class="night-back" data-reset>Azzera filtri</button></div>`;
    if (blind.checked) {
      grid.querySelectorAll('.night-country').forEach((el, i) => {
        productionCountry(picks[i]).then(name => { if (name) el.textContent = ` · ${name}`; });
      });
    }
    updateClock();
    const excluded = Object.keys(skipped).length;
    restore.hidden = !excluded;
    restore.textContent = `Ripristina esclusi (${excluded})`;
    roll.disabled = pool.length <= 3;
    roll.textContent = pool.length > 3 && pool.length < 6 ? 'Rimescola ↻' : 'Altre tre ↻';
    status.textContent = `${pool.length.toLocaleString('it-IT')} film con link streaming · ${excluded ? 'Esclusioni valide per 24 ore' : 'Orario di fine se inizi ora'}`;
  }

  function refresh(reroll = false) {
    const now = Date.now();
    skipped = Object.fromEntries(Object.entries(skipped).filter(([, end]) => Number.isFinite(end) && end > now));
    const minutes = Number(panel.querySelector('[name="minutes"]:checked').value);
    const mood = panel.querySelector('[name="mood"]:checked').value;
    pool = Discovery.eligible(films, {country, subscriptions, minutes, mood, skipped}, now);
    if (reroll) {
      picks = Discovery.draw(pool, picks);
    } else {
      // Conserva le altre locandine se un titolo viene scartato o visto su Trakt.
      const kept = picks.filter(m => pool.includes(m));
      const replacements = kept.length < 3 ? Discovery.draw(pool, [], kept) : [];
      picks = picks.map(m => kept.includes(m) ? m : replacements.shift()).filter(Boolean).concat(replacements);
    }
    paint();
  }

  function update(filtered, region, services) {
    films = filtered;
    country = region;
    subscriptions = services;
    const label = subscriptions.size ? `I miei abbonamenti (${subscriptions.size})` : 'Tutte le piattaforme';
    document.getElementById('nightCountry').textContent = `${country} / ${label}`;
    refresh();
  }

  panel.addEventListener('change', event => {
    if (event.target === blind) {
      saveLocal('momo_vault_blind', blind.checked);
      // Entrando al buio cambia i film già svelati; uscendo rivela la stessa terna.
      if (blind.checked) refresh(true);
      else paint();
    } else refresh(true);
  });
  grid.addEventListener('click', event => {
    const button = event.target.closest('button');
    if (!button) return;
    if ('plot' in button.dataset) openBlindModal(picks[button.dataset.plot]._idx);
    if ('reset' in button.dataset) resetAllFilters();
    if ('skip' in button.dataset) {
      const index = Number(button.dataset.skip);
      skipped[key(picks[index])] = Date.now() + 24 * 60 * 60 * 1000;
      saveLocal('momo_vault_not_tonight', skipped);
      refresh();
      (grid.querySelector(`[data-skip="${index}"]`) || restore).focus({preventScroll: true});
    }
  });
  restore.addEventListener('click', () => {
    const restored = films.filter(m => skipped[key(m)]).sort((a, b) => skipped[key(b)] - skipped[key(a)]);
    skipped = {};
    saveLocal('momo_vault_not_tonight', skipped);
    picks = restored.slice(0, 3);
    refresh();
  });
  roll.addEventListener('click', () => refresh(true));
  document.getElementById('nightBack').addEventListener('click', () => {
    trigger.click();
    trigger.focus();
  });
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden && !panel.hidden) refresh();
  });
  return {get active() { return !panel.hidden; }, setOpen, resetFilters, update};
})();

const Forecasts = (() => {
  const panel = document.getElementById('forecastReport');
  const score = new Intl.NumberFormat('it-IT', {minimumFractionDigits: 1, maximumFractionDigits: 2});
  const date = new Intl.DateTimeFormat('it-IT', {day: 'numeric', month: 'short', year: 'numeric'});

  function card(m) {
    if (m.hasForecast && !m.my_rating) {
      return '<div class="forecast-note"><strong>Pronostico salvato</strong><small>Vota su Trakt per scoprirlo.</small></div>';
    }
    const rows = Discovery.comparisons(m);
    if (!rows.length) return '';
    return `<div class="forecast-note">
      <strong>Prima del voto · ${date.format(m.forecast.at * 1000)}</strong>
      ${rows.map(({name, expected, delta}) => `<div><span>${name} ${score.format(expected)}</span>
        <b>${delta > 0 ? '+' : ''}${score.format(delta)}</b></div>`).join('')}
      <small>Scarto = tuo voto − stima su 10</small>
    </div>`;
  }

  function report(films, status) {
    panel.hidden = films === null;
    if (panel.hidden) return;
    const stats = Discovery.accuracy(films);
    let help = 'Tra i film selezionati non ci sono ancora confronti. Serve un voto Trakt e una stima salvata prima della visione.';
    if (status === 'loading') help = 'Caricamento di pronostici e recensioni…';
    if (status === 'offline') help = 'Riconnettiti per caricare pronostici e recensioni.';
    if (stats.length) help = 'Errore medio assoluto su 10, tra i film filtrati. Più basso è, meglio è.';
    panel.innerHTML = `<div><h2>Quanto ci ha preso il Vault?</h2><p>${help}</p></div>
      ${stats.map(s => `<div class="forecast-stat"><strong>${score.format(s.mae)}</strong>
        <span>${s.name} · ${s.n} film</span></div>`).join('')}`;
  }
  return {card, report};
})();
