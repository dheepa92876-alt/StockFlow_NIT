// StockFlow Service Worker - App Shell & Offline Order Cache
const CACHE_NAME = 'stockflow-shell-v3';

const APP_SHELL_ASSETS = [
  '/',
  '/login/',
  '/sales/orders/new/',
  '/api/salesman/bootstrap/',
  '/static/manifest.json',
  '/static/css/theme.css',
  '/static/js/offline-store.js',
  '/static/img/login_bg.jpg',
  '/static/img/logo/stockflow_logo_badge.png',
  '/static/img/logo/stockflow_mark.png',
  '/static/img/logo/stockflow_badge_300.png',
  '/static/img/logo/stockflow_badge_160.png',
  '/static/img/logo/favicon.ico',
  '/static/img/logo/favicon-32x32.png',
  '/static/img/logo/apple-touch-icon.png',
  '/static/img/logo/pwa-192.png',
  '/static/img/logo/pwa-512.png',
  '/static/img/logo/pwa-maskable-512.png',
  'https://cdn.tailwindcss.com',
  'https://unpkg.com/htmx.org@2.0.4',
  'https://unpkg.com/alpinejs@3.14.8/dist/cdn.min.js',
  'https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap'
];

// Install: Pre-cache App Shell
self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => {
      console.log('[SW] Pre-caching App Shell & Offline Order Assets');
      return cache.addAll(APP_SHELL_ASSETS).catch((err) => {
        console.warn('[SW] Pre-caching non-fatal asset failure:', err);
      });
    }).then(() => self.skipWaiting())
  );
});

// Activate: Clean up old caches & claim clients
self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) => {
      return Promise.all(
        keys.map((key) => {
          if (key !== CACHE_NAME) {
            console.log('[SW] Deleting old cache:', key);
            return caches.delete(key);
          }
        })
      );
    }).then(() => self.clients.claim())
  );
});

// Fetch handler: Network-first for dynamic data, cache-first for static assets, network-only for sync
self.addEventListener('fetch', (event) => {
  const req = event.request;
  const url = new URL(req.url);

  // Sync endpoint is strictly network-only (handled by IndexedDB queue)
  if (url.pathname.includes('/api/orders/sync/')) {
    return;
  }

  // Non-GET requests pass through to network
  if (req.method !== 'GET') {
    return;
  }

  // Salesman Bootstrap API: Network-first, fall back to cached API data
  if (url.pathname.includes('/api/salesman/bootstrap/')) {
    event.respondWith(
      fetch(req)
        .then((response) => {
          if (response && response.status === 200) {
            const copy = response.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(req, copy));
          }
          return response;
        })
        .catch(() => {
          return caches.match(req);
        })
    );
    return;
  }

  // HTML page navigations: Network-first, fall back to cached shell
  if (req.mode === 'navigate' || req.headers.get('accept')?.includes('text/html')) {
    event.respondWith(
      fetch(req)
        .then((response) => {
          if (response && response.status === 200) {
            const copy = response.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(req, copy));
          }
          return response;
        })
        .catch(() => {
          return caches.match(req).then((cached) => {
            return (
              cached ||
              caches.match('/sales/orders/new/') ||
              caches.match('/') ||
              caches.match('/login/')
            );
          });
        })
    );
    return;
  }

  // Static assets: Cache-first, fall back to network
  event.respondWith(
    caches.match(req).then((cachedResponse) => {
      if (cachedResponse) {
        return cachedResponse;
      }
      return fetch(req).then((networkResponse) => {
        if (networkResponse && networkResponse.status === 200) {
          const responseToCache = networkResponse.clone();
          caches.open(CACHE_NAME).then((cache) => {
            cache.put(req, responseToCache);
          });
        }
        return networkResponse;
      });
    })
  );
});

// Background Sync Event: notify open tabs to sync pending orders
self.addEventListener('sync', (event) => {
  if (event.tag === 'sync-orders' || event.tag === 'order-sync') {
    console.log('[SW] Background sync triggered:', event.tag);
    event.waitUntil(
      self.clients.matchAll({ includeUncontrolled: true, type: 'window' }).then((clients) => {
        clients.forEach((client) => {
          client.postMessage({ type: 'TRIGGER_SYNC' });
        });
      })
    );
  }
});
