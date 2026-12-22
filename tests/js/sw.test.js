// Caching-strategy helpers of site/sw.js (pure functions in site/sw-lib.js).
const test = require("node:test");
const assert = require("node:assert/strict");
const SW = require("../../site/sw-lib.js");
const FT = require("../../site/lib.js");

const SCOPE = "https://example.test/flight-price-tracker/";
const u = (p) => SCOPE + p;

// -- classify / cache keys -----------------------------------------------------

test("classify: price data is network-first", () => {
  for (const p of ["data/latest.json", "data/insights.json", "data/observations.csv",
                   "data/%E6%B8%AC%E8%A9%A6.csv"]) {
    assert.equal(SW.classify(u(p), SCOPE), "data", p);
  }
});

test("classify: app shell is stale-while-revalidate", () => {
  for (const p of ["", "index.html", "index.html?x=1", "style.css", "lib.js", "sw-lib.js",
                   "manifest.webmanifest", "icons/icon-192.png"]) {
    assert.equal(SW.classify(u(p), SCOPE), "shell", p);
  }
  assert.equal(SW.classify("https://cdn.jsdelivr.net/npm/example@1.0.0/dist/x.min.js", SCOPE), "shell");
});

test("classify: everything else is left to the browser", () => {
  assert.equal(SW.classify(u("sw.js"), SCOPE), null);                     // the worker itself
  assert.equal(SW.classify(u("data/README.md"), SCOPE), null);
  assert.equal(SW.classify(u("data/latest.json"), SCOPE, "POST"), null);  // only GET
  assert.equal(SW.classify("https://example.test/other-repo/index.html", SCOPE), null);  // outside scope
  assert.equal(SW.classify("https://example.com/x.js", SCOPE), null);     // unknown CDN
  assert.equal(SW.classify("http://cdn.jsdelivr.net/npm/x@1.0.0/x.js", SCOPE), null);  // not https
});

test("classify works under a sub-path and at the root", () => {
  assert.equal(SW.classify("https://x.test/data/latest.json", "https://x.test/"), "data");
  assert.equal(SW.classify("https://x.test/flight-price-tracker/data/latest.json", "https://x.test/"), null);
});

test("cacheKey drops ?query for shell pages only", () => {
  assert.equal(SW.cacheKey(u("index.html?id=abc#x"), "shell", SCOPE), u("index.html"));
  assert.equal(SW.cacheKey(u("data/latest.json?x=1"), "data", SCOPE), u("data/latest.json?x=1"));
  const cdn = "https://cdn.jsdelivr.net/npm/example@1.0.0/dist/x.min.css?v=1";
  assert.equal(SW.cacheKey(cdn, "shell", SCOPE), cdn);
});

test("app shell list is relative (no leading slash)", () => {
  assert.ok(SW.SHELL.includes("./") && SW.SHELL.includes("index.html"));
  for (const p of SW.SHELL) assert.ok(!p.startsWith("/") && !p.includes("://"), p);
});

// -- versions -------------------------------------------------------------------

test("cache name carries the version; old versions are cleared", () => {
  const cur = SW.cacheName("0.3.0");
  assert.equal(cur, "fpt-v0.3.0");
  assert.deepEqual(SW.staleCaches(["fpt-v0.2.0", cur, "fpt-v0.3.0-rc", "other-app"], cur),
                   ["fpt-v0.2.0", "fpt-v0.3.0-rc"]);
  assert.deepEqual(SW.staleCaches([cur], cur), []);
});

// -- network-first ------------------------------------------------------------------
// Answers and the timeout are triggered by hand: how busy the machine is must not decide a result.

const resp = (body, status = 200) => new Response(body, { status });

function deferred() {
  const d = {};
  d.promise = new Promise((res, rej) => { d.resolve = res; d.reject = rej; });
  return d;
}

function handTimer() {
  const t = { ms: null, cleared: false, fire: null };
  t.setTimer = (fn, ms) => { t.fire = fn; t.ms = ms; return 1; };
  t.clearTimer = () => { t.cleared = true; };
  return t;
}

/** networkFirst with a network answer and a timeout under the test's control */
function start(cached) {
  const net = deferred(), timer = handTimer();
  const result = SW.networkFirst({ network: () => net.promise, cached, setTimer: timer.setTimer, clearTimer: timer.clearTimer });
  return { net, timer, result };
}
const old = async () => resp("old");
const nothing = async () => undefined;

test("network-first: fresh network answer wins", async () => {
  const t = start(old);
  t.net.resolve(resp("net"));
  const r = await t.result;
  assert.equal(r.source, "network");
  assert.equal(await r.response.text(), "net");
  assert.equal(t.timer.cleared, true);
});

test("network-first: offline falls back to the cache at once", async () => {
  const t = start(old);
  t.net.reject(new TypeError("offline"));
  const r = await t.result;  // the timeout never fires here
  assert.equal(r.source, "offline");
  assert.equal(await r.response.text(), "old");
});

test("network-first: slow network -> cache after the timeout", async () => {
  const t = start(old);
  t.timer.fire();
  const r = await t.result;  // the network never answers here
  assert.equal(r.source, "timeout");
  assert.equal(await r.response.text(), "old");
});

test("network-first: slow network and empty cache -> keep waiting", async () => {
  const t = start(nothing);
  t.timer.fire();
  await new Promise((r) => setImmediate(r));
  t.net.resolve(resp("net"));
  const r = await t.result;
  assert.equal(r.source, "network");
  assert.equal(await r.response.text(), "net");
});

test("network-first: HTTP error uses the cache, or passes the error through", async () => {
  let t = start(old);
  t.net.resolve(resp("x", 503));
  assert.equal((await t.result).source, "error");
  t = start(nothing);
  t.net.resolve(resp("x", 404));
  const r = await t.result;
  assert.equal(r.source, "network");
  assert.equal(r.response.status, 404);
});

test("network-first: offline with nothing cached rejects", async () => {
  let t = start(nothing);
  t.net.reject(new TypeError("offline"));
  await assert.rejects(t.result, TypeError);
  // also after the timeout already fired
  t = start(nothing);
  t.timer.fire();
  await new Promise((r) => setImmediate(r));
  t.net.reject(new TypeError("late"));
  await assert.rejects(t.result, /late/);
});

test("network-first: default timeout is 4 seconds", async () => {
  const t = start(nothing);
  t.net.resolve(resp("net"));
  await t.result;
  assert.equal(t.timer.ms, 4000);
  assert.equal(SW.DATA_TIMEOUT_MS, 4000);
});

test("network-first: a broken cache lookup counts as empty", async () => {
  const t = start(async () => { throw new Error("quota"); });
  t.timer.fire();
  await new Promise((r) => setImmediate(r));
  t.net.resolve(resp("net"));
  assert.equal((await t.result).source, "network");
});

// -- stale-while-revalidate ----------------------------------------------------------

test("stale-while-revalidate: cached copy now, network refreshes in background", async () => {
  const net = deferred();
  const r = await SW.staleWhileRevalidate({ network: () => net.promise, cached: old });  // answered before the network
  assert.equal(r.source, "cache");
  assert.equal(await r.response.text(), "old");
  net.resolve(resp("new"));
  assert.equal(await (await r.revalidate).text(), "new");
});

test("stale-while-revalidate: nothing cached -> network; offline revalidation is harmless", async () => {
  let r = await SW.staleWhileRevalidate({ network: async () => resp("new"), cached: nothing });
  assert.equal(r.source, "network");
  r = await SW.staleWhileRevalidate({ network: async () => { throw new TypeError("offline"); }, cached: old });
  assert.equal(r.source, "cache");
  await assert.rejects(r.revalidate);
});

test("cacheable / withHeaders", async () => {
  assert.equal(SW.cacheable(resp("a")), true);
  assert.equal(SW.cacheable(resp("a", 500)), false);
  assert.equal(SW.cacheable({ ok: false, type: "opaque" }), true);
  assert.equal(SW.cacheable(undefined), false);
  const r = SW.withHeaders(new Response("x", { status: 200, headers: { "content-type": "text/csv" } }),
                           { [SW.STALE_HEADER]: "offline" });
  assert.equal(r.headers.get("x-fpt-stale"), "offline");
  assert.equal(r.headers.get("content-type"), "text/csv");
  assert.equal(await r.text(), "x");
});

// -- banner text (lib.js) -----------------------------------------------------------

test("staleNotice marks cached data as offline data", () => {
  const t = Date.parse("2026-12-11T18:17:00+08:00");
  assert.equal(FT.staleNotice("offline", t), "離線資料：目前離線，顯示的是 " + FT.fmtTW(t) + " 的資料");
  assert.match(FT.staleNotice("offline", null, t), /存下的資料$/);
  assert.equal(FT.staleNotice("offline"), "離線資料：目前離線，顯示的是 先前存下的資料");
  assert.match(FT.staleNotice("timeout", t), /^離線資料：網路 4 秒沒有回應/);
  assert.match(FT.staleNotice("error", t), /^離線資料：暫時連不上網站/);
});

test("the shell list holds every file the page needs", () => {
  for (const f of ["index.html", "style.css", "lib.js", "app.js", "sw-lib.js", "manifest.webmanifest"]) {
    assert.ok(SW.SHELL.includes(f), f);
  }
  assert.ok(!SW.SHELL.some((p) => p.startsWith("data/")), "data is never precached");
});
