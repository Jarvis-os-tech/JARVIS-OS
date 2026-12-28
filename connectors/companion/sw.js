const cacheName = 'jarvis-inbox-1';
const assets = ['/', '/app.js', '/style.css', '/icon.svg', '/manifest.webmanifest'];
self.addEventListener('install', event => {
  event.waitUntil(caches.open(cacheName).then(cache => cache.addAll(assets)));
});
self.addEventListener('fetch', event => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== 'GET' || request.headers.has('Authorization') ||
      url.origin !== location.origin || url.search || !assets.includes(url.pathname)) return;
  event.respondWith(fetch(request).catch(async () => (await caches.open(cacheName)).match(request)));
});
