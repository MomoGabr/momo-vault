const CACHE_NAME = 'momo-vault-v10';
const PRECACHE_URLS = [
  './',
  './index.html',
  './catalog.js',
  './vault.js',
  './discovery.js',
  './cinema.js',
  './cinema.css',
  './manifest.json',
  './icon-180.png',
  './icon-512.png',
  './daily_updates.html',
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(PRECACHE_URLS)).then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k.startsWith('momo-vault-') && k !== CACHE_NAME).map((k) => caches.delete(k)))
    ).then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;

  const url = new URL(req.url);
  // Non mettere mai in cache le API live (Trakt, ecc.)
  if (url.origin !== self.location.origin) return;

  // I dati cambiano ogni giorno. I dettagli vengono scaricati solo aprendo i visti.
  const isPage = req.mode === 'navigate' || url.pathname.endsWith('/') || url.pathname.endsWith('.html');
  const isData = url.pathname.endsWith('/catalog.js') || url.pathname.endsWith('/reviews.js');
  if (isPage || isData) {
    event.respondWith(
      caches.open(CACHE_NAME).then(async (cache) => {
        const res = await fetch(req).catch(() => null);
        if (res?.ok) {
          await cache.put(req, res.clone()).catch(() => {});
          return res;
        }
        const cached = await cache.match(req);
        if (cached) return cached;
        if (isPage) return cache.match('./index.html');
        return res || Response.error();
      })
    );
    return;
  }

  // Stale-While-Revalidate: risposta istantanea da cache locale (anche offline) + aggiornamento silenzioso in background
  event.respondWith(
    caches.open(CACHE_NAME).then(async (cache) => {
      const cached = await cache.match(req);
      const networkFetch = fetch(req)
        .then((res) => {
          if (res && res.status === 200) {
            cache.put(req, res.clone());
          }
          return res;
        })
        .catch(() => cached);
      return cached || networkFetch;
    })
  );
});
