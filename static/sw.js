/*
 * Budgetly service worker.
 *
 * Served from /sw.js (root scope) via a dedicated FastAPI route — a service
 * worker can only control pages at or below its own URL path, so serving it
 * from /static/sw.js would limit its scope to /static/.
 *
 * NOTE: service workers (and PWA install) only work over HTTPS, except on
 * localhost / 127.0.0.1 which browsers treat as a secure context for
 * development.
 *
 * Cache strategy:
 *   - /static/ assets + icons: cache-first with network fallback (and the
 *     network copy is cached for next time). These are fingerprint-free
 *     files, so bump CACHE_VERSION below whenever you deploy changed assets.
 *   - Page navigations (/, /transactions, …): network-first with cache
 *     fallback, so users always see fresh data when online but still get
 *     the last-seen page shell when offline.
 *   - /api/ requests: network only — budget data must never be stale.
 */

const CACHE_VERSION = "v1"; // ← bump this on every deploy that changes static assets
const CACHE_NAME = `budgetly-${CACHE_VERSION}`;

const PRECACHE_URLS = [
  "/login",
  "/static/css/style.css",
  "/static/js/common.js",
  "/static/js/login.js",
  "/static/js/dashboard.js",
  "/static/js/transactions.js",
  "/static/js/recurring.js",
  "/static/js/analytics.js",
  "/static/js/categories.js",
  "/static/js/onboarding.js",
  "/static/js/setup.js",
  "/static/vendor/chart.umd.min.js",
  "/static/vendor/flatpickr.min.js",
  "/static/vendor/flatpickr.min.css",
  "/static/icons/icon-192.png",
  "/static/icons/icon-512.png",
  "/static/manifest.json",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE_NAME)
      .then((cache) => cache.addAll(PRECACHE_URLS))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
      )
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  const url = new URL(req.url);

  // Only handle same-origin GETs; never touch the JSON API.
  if (req.method !== "GET" || url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/api/")) return;

  // Static assets: cache-first, network fallback (which then fills the cache).
  if (url.pathname.startsWith("/static/")) {
    event.respondWith(
      caches.match(req).then(
        (cached) =>
          cached ||
          fetch(req).then((res) => {
            if (res.ok) {
              const copy = res.clone();
              caches.open(CACHE_NAME).then((cache) => cache.put(req, copy));
            }
            return res;
          })
      )
    );
    return;
  }

  // Page navigations: network-first so data is always fresh, cached copy
  // as the offline fallback.
  if (req.mode === "navigate") {
    event.respondWith(
      fetch(req)
        .then((res) => {
          if (res.ok) {
            const copy = res.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(req, copy));
          }
          return res;
        })
        .catch(() =>
          caches.match(req).then((cached) => cached || caches.match("/login"))
        )
    );
  }
});
