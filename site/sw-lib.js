/* Pure caching-strategy helpers for sw.js; also loaded by tests/js under Node.
 * Adapted from pc-price-tracker. Everything here is relative to the service
 * worker's scope, so the site works under a sub-path such as
 * https://<user>.github.io/flight-price-tracker/. */
(function (root) {
  "use strict";
  const SW = {};

  SW.PREFIX = "fpt-v";
  SW.DATA_TIMEOUT_MS = 4000;
  SW.STALE_HEADER = "x-fpt-stale";          // set on data answered from the cache
  SW.CACHED_AT_HEADER = "x-fpt-cached-at";  // when that copy was downloaded
  SW.CDN_HOSTS = ["cdn.jsdelivr.net"];       // the only CDN allowed (none is used today)
  /** app shell files cached at install (relative to the scope) */
  SW.SHELL = [
    "./", "index.html", "style.css", "lib.js", "app.js", "sw-lib.js",
    "manifest.webmanifest", "icons/icon-192.png", "icons/icon-512.png",
    "icons/icon-512-maskable.png", "icons/apple-touch-icon.png",
  ];

  SW.cacheName = (version) => SW.PREFIX + version;

  /** our caches from older versions (other sites' caches on the origin are left alone) */
  SW.staleCaches = (names, current) => names.filter((n) => n.startsWith(SW.PREFIX) && n !== current);

  const SHELL_EXT = /\.(html|css|js|png|webmanifest|svg|ico)$/;
  const DATA_RE = /^data\/.+\.(json|csv)$/;

  /** "data" (network-first) | "shell" (stale-while-revalidate) | null (not handled) */
  SW.classify = (url, scope, method) => {
    if ((method || "GET") !== "GET") return null;
    const u = new URL(url);
    const s = new URL(scope);
    if (u.origin !== s.origin) {
      return u.protocol === "https:" && SW.CDN_HOSTS.includes(u.hostname) ? "shell" : null;
    }
    if (!u.pathname.startsWith(s.pathname)) return null;
    const rel = decodeURIComponent(u.pathname.slice(s.pathname.length));
    if (DATA_RE.test(rel)) return "data";
    if (rel.startsWith("data/")) return null;
    if (rel === "sw.js") return null;  // the browser checks the worker itself
    if (rel === "" || SHELL_EXT.test(rel)) return "shell";
    return null;
  };

  /** cache key: same-origin shell pages ignore ?query (index.html?x -> index.html) */
  SW.cacheKey = (url, kind, scope) => {
    const u = new URL(url);
    u.hash = "";
    if (kind === "shell" && u.origin === new URL(scope).origin) u.search = "";
    return u.href;
  };

  /**
   * Network-first with a timeout. `network()` resolves to a Response (or
   * rejects when offline), `cached()` to the cached Response or undefined.
   * - network ok before the timeout -> network
   * - network fails (rejects or non-2xx) -> cache ("offline" / "error"),
   *   or the failing response / error when nothing is cached
   * - no answer after `timeoutMs` -> cache ("timeout") if there is one,
   *   otherwise keep waiting for the network
   * Resolves to {response, source} where source is "network" or the reason.
   */
  SW.networkFirst = ({ network, cached, timeoutMs, setTimer, clearTimer }) => {
    const wait = timeoutMs == null ? SW.DATA_TIMEOUT_MS : timeoutMs;
    const set = setTimer || setTimeout;
    const clear = clearTimer || clearTimeout;
    return new Promise((resolve, reject) => {
      let done = false;
      let failed = null;  // {error} or {response}
      let timer = null;
      const finish = (fn, v) => {
        if (done) return;
        done = true;
        if (timer != null) clear(timer);
        fn(v);
      };
      const fromCache = async (reason) => {
        let c;
        try { c = await cached(); } catch (e) { c = undefined; }
        if (c) return finish(resolve, { response: c, source: reason });
        if (!failed) return;  // timed out, nothing cached: keep waiting
        if (failed.response) finish(resolve, { response: failed.response, source: "network" });
        else finish(reject, failed.error);
      };
      timer = set(() => { timer = null; if (!done) fromCache("timeout"); }, wait);
      let p;
      try { p = Promise.resolve(network()); } catch (e) { p = Promise.reject(e); }
      p.then(
        (r) => {
          if (r && r.ok) return finish(resolve, { response: r, source: "network" });
          failed = { response: r };
          if (!done) fromCache("error");
        },
        (e) => {
          failed = { error: e };
          if (!done) fromCache("offline");
        },
      );
    });
  };

  /**
   * Stale-while-revalidate: answer from the cache when possible, always start
   * the network request (the caller stores its result). Resolves to
   * {response, source, revalidate} with source "cache" or "network".
   */
  SW.staleWhileRevalidate = async ({ network, cached }) => {
    let net;
    try { net = Promise.resolve(network()); } catch (e) { net = Promise.reject(e); }
    net.catch(() => {});  // a failed revalidation must not surface as unhandled
    let c;
    try { c = await cached(); } catch (e) { c = undefined; }
    if (c) return { response: c, source: "cache", revalidate: net };
    return { response: await net, source: "network", revalidate: net };
  };

  /** worth storing: ok responses, plus opaque CDN responses (status 0) */
  SW.cacheable = (r) => !!r && (r.ok || r.type === "opaque");

  /** copy of `r` with extra headers (body is consumed; pass a clone if needed) */
  SW.withHeaders = (r, extra) => {
    const h = new Headers(r.headers);
    for (const [k, v] of Object.entries(extra)) h.set(k, v);
    return new Response(r.body, { status: r.status, statusText: r.statusText, headers: h });
  };

  if (typeof module === "object" && module.exports) module.exports = SW;
  else root.SW = SW;
})(this);
