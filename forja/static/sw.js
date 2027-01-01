const CACHE_NAME = 'forja-shell-v10';
const SHELL = ['/', '/index.html', '/static/styles.css', '/static/app.js', '/static/icon.svg', '/static/icon-192.png', '/static/icon-512.png', '/static/icon-maskable-512.png', '/static/apple-touch-icon.png', '/manifest.json', '/offline.html'];
self.addEventListener('install', (event) => { event.waitUntil(caches.open(CACHE_NAME).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting())); });
self.addEventListener('activate', (event) => { event.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))).then(() => self.clients.claim())); });
self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET' || new URL(req.url).pathname.startsWith('/api/')) return;
  event.respondWith(fetch(req).then((resp) => { if (resp && resp.ok && resp.type === 'basic') { const copy = resp.clone(); caches.open(CACHE_NAME).then((c) => c.put(req, copy)).catch(() => {}); } return resp; }).catch(() => caches.match(req).then((cached) => cached || caches.match('/offline.html'))));
});
