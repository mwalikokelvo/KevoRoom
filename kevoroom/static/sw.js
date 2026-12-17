"use strict";
// Offline shell only. API responses and tokens are never cached.
// Network-first so shell security fixes reach installed PWAs immediately;
// cache is only the offline fallback.
const CACHE = "kevo-room-shell-v4";
const SHELL = ["/", "/index.html", "/app.js", "/styles.css", "/motion.js", "/motion.css", "/manifest.webmanifest",
               "/icon.svg", "/icon-192.png", "/icon-512.png"];
self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys()
    .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (url.origin !== self.location.origin) return;
  if (e.request.method !== "GET" || url.pathname.startsWith("/api/") || url.pathname === "/mcp") return;
  if (!SHELL.includes(url.pathname)) return;
  e.respondWith(fetch(e.request).then((fresh) => {
    if (!fresh.ok) return caches.match(url.pathname).then((hit) => hit || fresh);
    const copy = fresh.clone();
    caches.open(CACHE).then((c) => c.put(url.pathname, copy)).catch(() => {});
    return fresh;
  }).catch(() => caches.match(url.pathname)));
});
