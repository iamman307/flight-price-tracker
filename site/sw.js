/* Service worker: offline app shell + network-first price data.
 * Registered from app.js as "sw.js" (relative), so its scope is the site's
 * own folder, e.g. /flight-price-tracker/. The strategies live in sw-lib.js. */
/* global SW */
"use strict";

// pages.yml replaces this placeholder with the contents of VERSION when it
// assembles _site/, so the cache name follows the release automatically.
const VERSION = "__FPT_VERSION__";

importScripts("sw-lib.js");

const CACHE = SW.cacheName(VERSION);
const SCOPE = self.registration.scope;

self.addEventListener("install", (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(CACHE);
    // one missing file must not stop the install
    await Promise.all(SW.SHELL.map((path) =>
      cache.add(new Request(new URL(path, SCOPE), { cache: "reload" })).catch(() => {})));
    await self.skipWaiting();
  })());
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    const names = await caches.keys();
    await Promise.all(SW.staleCaches(names, CACHE).map((n) => caches.delete(n)));
    await self.clients.claim();
  })());
});

async function put(key, response) {
  try {
    const cache = await caches.open(CACHE);
    await cache.put(key, response);
  } catch (e) { /* quota or opaque-response limits: just skip caching */ }
}

// Both handlers start the network request at once and register the cache
// write with waitUntil while the fetch event is still being dispatched.

function handleData(event, key) {
  const fetched = fetch(event.request);
  event.waitUntil(fetched.then((r) => (r.ok
    ? put(key, SW.withHeaders(r.clone(), { [SW.CACHED_AT_HEADER]: new Date().toISOString() }))
    : null)).catch(() => {}));
  const cached = async () => (await caches.open(CACHE)).match(key);
  return SW.networkFirst({ network: () => fetched, cached }).then(({ response, source }) =>
    source === "network" ? response : SW.withHeaders(response, { [SW.STALE_HEADER]: source }));
}

function handleShell(event, key) {
  const fetched = fetch(event.request);
  event.waitUntil(fetched.then((r) => (SW.cacheable(r) ? put(key, r.clone()) : null)).catch(() => {}));
  const cached = async () => (await caches.open(CACHE)).match(key);
  return SW.staleWhileRevalidate({ network: () => fetched, cached }).then(({ response }) => response);
}

self.addEventListener("fetch", (event) => {
  const req = event.request;
  const kind = SW.classify(req.url, SCOPE, req.method);
  if (!kind) return;  // let the browser handle it
  const key = SW.cacheKey(req.url, kind, SCOPE);
  event.respondWith(kind === "data" ? handleData(event, key) : handleShell(event, key));
});
