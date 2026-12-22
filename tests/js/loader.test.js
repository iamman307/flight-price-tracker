// FT.createLoader (site/lib.js): what the page shows while it loads, and when it loads again.
// No timers and no network: every answer is given by hand.
const test = require("node:test");
const assert = require("node:assert/strict");
const FT = require("../../site/lib.js");

const deferred = () => {
  const d = {};
  d.promise = new Promise((res, rej) => { d.resolve = res; d.reject = rej; });
  return d;
};
const settle = () => new Promise((r) => setImmediate(r));

function page({ clock = { t: 0 } } = {}) {
  const p = { log: [], calls: 0, clock, nets: [], cache: deferred() };
  p.loader = FT.createLoader({
    cached: () => p.cache.promise,
    network: () => { p.calls++; const d = deferred(); p.nets.push(d); return d.promise; },
    show: (data, how) => p.log.push([how.from, data, how.stale]),
    fail: (e) => p.log.push(["fail", e.message]),
    now: () => clock.t,
  });
  p.net = () => p.nets[p.nets.length - 1];
  return p;
}
const MIN = 60 * 1000;

test("the saved copy shows at once, a slow network replaces it later", async () => {
  const p = page();
  p.loader.start();
  assert.equal(p.calls, 1, "the network starts at the same time, not after the saved copy");
  p.cache.resolve("old");
  await settle();
  assert.deepEqual(p.log, [["cache", "old", null]]);
  p.net().resolve({ data: "new", stale: null });
  await settle();
  assert.deepEqual(p.log[1], ["network", "new", null]);
});

test("a saved copy that arrives after the network's answer is not shown", async () => {
  const p = page();
  p.loader.start();
  p.net().resolve({ data: "new", stale: null });
  await settle();
  p.cache.resolve("old");
  await settle();
  assert.deepEqual(p.log, [["network", "new", null]]);
});

test("first visit: nothing saved, only the network's answer", async () => {
  const p = page();
  p.loader.start();
  p.cache.resolve(null);
  await settle();
  assert.deepEqual(p.log, []);
  p.net().resolve({ data: "new", stale: null });
  await settle();
  assert.deepEqual(p.log, [["network", "new", null]]);
});

test("an error shows only when there is nothing else to show", async () => {
  const p = page();
  p.loader.start();
  p.net().reject(new Error("HTTP 503"));
  await settle();
  assert.deepEqual(p.log, [], "the saved copy may still be on its way");
  p.cache.resolve("old");
  await settle();
  assert.deepEqual(p.log, [["cache", "old", null]]);

  const q = page();
  q.loader.start();
  q.cache.reject(new Error("no cache storage"));  // counts as nothing saved
  q.net().reject(new Error("HTTP 503"));
  await settle();
  assert.deepEqual(q.log, [["fail", "HTTP 503"]]);
});

test("coming back loads again only after ten minutes", async () => {
  const p = page();
  p.loader.start();
  p.cache.resolve(null);
  p.net().resolve({ data: 1, stale: null });
  await settle();
  assert.equal(FT.REFRESH_AFTER_MS, 10 * MIN);
  p.clock.t = 10 * MIN;
  assert.equal(p.loader.resume(), null);
  assert.equal(p.calls, 1);
  p.clock.t = 10 * MIN + 1;
  p.loader.resume();
  assert.equal(p.calls, 2);
  p.net().resolve({ data: 2, stale: null });
  await settle();
  assert.deepEqual(p.log[p.log.length - 1], ["network", 2, null]);
  assert.equal(p.loader.resume(), null, "fresh again");
});

test("an answer from the service worker's cache is not fresh: the next return tries again", async () => {
  const p = page();
  p.loader.start();
  p.cache.resolve(null);
  p.net().resolve({ data: 1, stale: { reason: "timeout", cachedAt: 5 } });
  await settle();
  assert.deepEqual(p.log, [["network", 1, { reason: "timeout", cachedAt: 5 }]]);
  p.loader.resume();
  assert.equal(p.calls, 2);
});

test("a failed refresh keeps the page and can be tried again", async () => {
  const p = page();
  p.loader.start();
  p.cache.resolve("old");
  p.net().reject(new Error("offline"));
  await settle();
  p.loader.resume();
  assert.equal(p.calls, 2);
  p.net().reject(new Error("offline"));
  await settle();
  assert.deepEqual(p.log, [["cache", "old", null]]);
  p.loader.resume();
  assert.equal(p.calls, 3);
});

test("one load at a time", async () => {
  const p = page();
  p.loader.start();
  p.loader.resume();
  p.loader.refresh();
  assert.equal(p.calls, 1);
  p.net().resolve({ data: 1, stale: null });
  await settle();
  p.loader.refresh();
  assert.equal(p.calls, 2);
});
