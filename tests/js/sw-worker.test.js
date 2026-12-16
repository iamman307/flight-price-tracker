// Runs site/sw.js in a fake service-worker global (install, activate, fetch).
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const SITE = path.join(__dirname, "..", "..", "site");
const SCOPE = "https://example.test/flight-price-tracker/";

function fakeCaches(initial = {}) {
  const store = new Map(Object.entries(initial).map(([n, m]) => [n, new Map(Object.entries(m))]));
  const keyOf = (k) => (typeof k === "string" ? k : k.url);
  const open = async (name) => {
    if (!store.has(name)) store.set(name, new Map());
    const m = store.get(name);
    return {
      match: async (k) => { const r = m.get(keyOf(k)); return r ? r.clone() : undefined; },
      put: async (k, r) => { m.set(keyOf(k), r); },
      add: async (req) => {
        const r = await env.fetch(req);
        if (!r.ok) throw new TypeError("bad status");
        m.set(keyOf(req), r);
      },
    };
  };
  let env;
  return {
    store,
    bind(e) { env = e; },
    api: { open, keys: async () => [...store.keys()], delete: async (n) => store.delete(n) },
  };
}

function loadWorker({ version = "0.3.0", net, caches }) {
  const listeners = {};
  const calls = { skipWaiting: 0, claim: 0 };
  const ctx = {
    URL, Request, Response, Headers, setTimeout, clearTimeout, console, Promise,
    fetch: (req) => net(typeof req === "string" ? req : req.url),
    caches: caches.api,
  };
  caches.bind(ctx);
  ctx.self = {
    registration: { scope: SCOPE },
    addEventListener: (type, fn) => { listeners[type] = fn; },
    skipWaiting: async () => { calls.skipWaiting++; },
    clients: { claim: async () => { calls.claim++; } },
  };
  ctx.importScripts = (...files) => {
    for (const f of files) vm.runInContext(fs.readFileSync(path.join(SITE, f), "utf8"), ctx, { filename: f });
  };
  vm.createContext(ctx);
  const src = fs.readFileSync(path.join(SITE, "sw.js"), "utf8").replace("__FPT_VERSION__", version);
  vm.runInContext(src, ctx, { filename: "sw.js" });
  return { listeners, calls };
}

function extendable() {
  const waits = [];
  return { waits, waitUntil: (p) => waits.push(p), done: () => Promise.all(waits) };
}

async function dispatchFetch(w, url, method = "GET") {
  const ev = extendable();
  let responded = null;
  ev.request = new Request(url, { method });
  ev.respondWith = (p) => { responded = p; };
  w.listeners.fetch(ev);
  const r = responded ? await responded : null;
  await ev.done();
  return r;
}

const ok = (body) => new Response(body, { status: 200 });
const offline = async () => { throw new TypeError("Failed to fetch"); };

test("install precaches the shell under fpt-v{VERSION} and skips waiting", async () => {
  const caches = fakeCaches();
  const w = loadWorker({ caches, net: async (url) => (url.endsWith("app.js") ? new Response("", { status: 404 }) : ok(url)) });
  const ev = extendable();
  w.listeners.install(ev);
  await ev.done();
  const shell = caches.store.get("fpt-v0.3.0");
  assert.ok(shell.has(SCOPE) && shell.has(SCOPE + "index.html") && shell.has(SCOPE + "icons/icon-512.png"));
  assert.ok(!shell.has(SCOPE + "app.js"), "a failing file is skipped, install still succeeds");
  assert.equal(w.calls.skipWaiting, 1);
});

test("activate removes older fpt caches only and claims clients", async () => {
  const caches = fakeCaches({ "fpt-v0.2.0": {}, "fpt-v0.3.0": {}, "someone-else": {} });
  const w = loadWorker({ caches, net: offline });
  const ev = extendable();
  w.listeners.activate(ev);
  await ev.done();
  assert.deepEqual([...caches.store.keys()].sort(), ["fpt-v0.3.0", "someone-else"]);
  assert.equal(w.calls.claim, 1);
});

test("data online: network answer, cache refreshed with a timestamp", async () => {
  const caches = fakeCaches();
  const w = loadWorker({ caches, net: async () => ok('{"v":2}') });
  const r = await dispatchFetch(w, SCOPE + "data/latest.json");
  assert.equal(await r.text(), '{"v":2}');
  assert.equal(r.headers.get("x-fpt-stale"), null);
  const saved = caches.store.get("fpt-v0.3.0").get(SCOPE + "data/latest.json");
  assert.ok(Date.parse(saved.headers.get("x-fpt-cached-at")));
});

test("data offline: cached copy, marked stale so the page shows the banner", async () => {
  const cached = new Response('{"v":1}', { headers: { "x-fpt-cached-at": "2026-12-11T10:00:00Z" } });
  const caches = fakeCaches({ "fpt-v0.3.0": { [SCOPE + "data/latest.json"]: cached } });
  const w = loadWorker({ caches, net: offline });
  const r = await dispatchFetch(w, SCOPE + "data/latest.json");
  assert.equal(await r.text(), '{"v":1}');
  assert.equal(r.headers.get("x-fpt-stale"), "offline");
  assert.equal(r.headers.get("x-fpt-cached-at"), "2026-12-11T10:00:00Z");
});

test("shell: cached page first (query ignored), refreshed in the background", async () => {
  const caches = fakeCaches({ "fpt-v0.3.0": { [SCOPE + "index.html"]: ok("old page") } });
  const w = loadWorker({ caches, net: async () => ok("new page") });
  const r = await dispatchFetch(w, SCOPE + "index.html?x=1");
  assert.equal(await r.text(), "old page");
  assert.equal(await caches.store.get("fpt-v0.3.0").get(SCOPE + "index.html").text(), "new page");
});

test("requests outside the site or not GET are not intercepted", async () => {
  const w = loadWorker({ caches: fakeCaches(), net: async () => ok("x") });
  assert.equal(await dispatchFetch(w, "https://example.test/other/index.html"), null);
  assert.equal(await dispatchFetch(w, SCOPE + "data/latest.json", "POST"), null);
  assert.equal(await dispatchFetch(w, SCOPE + "sw.js"), null);
});
