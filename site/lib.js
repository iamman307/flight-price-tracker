/* Pure helpers for the site: parsing, price maths, chart data and chart layout.
 * No DOM here, so tests/js/*.test.js can load this file under Node.
 * Data files (docs/PLAN.md §3): data/latest.json, data/insights.json, data/observations.csv. */
(function (root) {
  "use strict";
  const FT = {};

  FT.STALE_HOURS = 36;                       // PLAN §4: warn when the last update is older
  FT.TW_OFFSET_MS = 8 * 3600 * 1000;         // Taiwan time, no daylight saving
  FT.JX_PREFIX = "JX";                       // 星宇航空 (PLAN §0)
  FT.BASES = ["total", "per_person"];        // price_basis values the site understands
  FT.BASIS_UNCONFIRMED = "價格口徑未確認";
  FT.NO_NONSTOP = "查無直飛";
  FT.NO_JX = "這次沒有星宇";
  FT.CHANGE_DAYS = 7;                        // prices are compared with the fetch this many days back
  FT.SPLIT_MIN = 0.01;                       // 1-person price at least 1% lower: worth a hint
  FT.REFRESH_AFTER_MS = 10 * 60 * 1000;      // coming back to the page after this: load again
  FT.CITIES = { TPE: "台北", DAD: "峴港" };   // airports without an entry show their code
  FT.STOPPED = {                             // latest.json "stopped", written by tracker/update.py
    purchased: "已購票，停止追蹤。下面是最後一次查到的價格。",
    departed: "已到出發日，停止追蹤。下面是最後一次查到的價格。",
  };

  // -- formatting -------------------------------------------------------------

  const DAY_MS = 24 * 3600 * 1000;
  const pad2 = (n) => String(n).padStart(2, "0");

  /** "9,767"; null / NaN -> "—" */
  FT.fmtNum = (n) => {
    if (n == null || !isFinite(n)) return "—";
    const s = Math.round(Math.abs(n)).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ",");
    return (n < 0 ? "-" : "") + s;
  };

  /** "NT$9,767"; null / NaN -> "—" */
  FT.fmtPrice = (n) => (n == null || !isFinite(n) ? "—" : (n < 0 ? "-" : "") + "NT$" + FT.fmtNum(Math.abs(n)));

  FT.city = (code) => FT.CITIES[code] || String(code || "");

  /** parts of a time in Taiwan time (ms since epoch) */
  const twParts = (ms) => {
    const d = new Date(ms + FT.TW_OFFSET_MS);
    return { y: d.getUTCFullYear(), m: d.getUTCMonth() + 1, d: d.getUTCDate(),
             hh: d.getUTCHours(), mm: d.getUTCMinutes() };
  };

  /** "2026-12-16 22:03" (Taiwan time); withTime=false -> "2026-12-16" */
  FT.fmtTW = (ms, withTime = true) => {
    if (ms == null || !isFinite(ms)) return "—";
    const p = twParts(ms);
    const day = `${p.y}-${pad2(p.m)}-${pad2(p.d)}`;
    return withTime ? `${day} ${pad2(p.hh)}:${pad2(p.mm)}` : day;
  };

  /** "12/16" (Taiwan date) */
  FT.fmtMD = (ms) => {
    const p = twParts(ms);
    return `${p.m}/${p.d}`;
  };

  /** "12/22 05:18" (Taiwan time) */
  FT.fmtShort = (ms) => {
    if (ms == null || !isFinite(ms)) return "—";
    const p = twParts(ms);
    return `${p.m}/${p.d} ${pad2(p.hh)}:${pad2(p.mm)}`;
  };

  /** "剛剛", "35 分鐘前", "2 小時前", "3 天前"; null when the time cannot be read */
  FT.fmtAgo = (ms, nowMs) => {
    if (ms == null || !isFinite(ms)) return null;
    const min = Math.floor((nowMs - ms) / 60000);
    if (min < 1) return "剛剛";  // also a phone clock that runs a little behind
    if (min < 60) return `${min} 分鐘前`;
    const h = Math.floor(min / 60);
    return h < 48 ? `${h} 小時前` : `${Math.floor(h / 24)} 天前`;
  };

  /** ms of a calendar date "2027-05-13" at 00:00 UTC, null when it is not one */
  const dateMs = (s) => {
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(s || ""));
    return m ? Date.UTC(+m[1], +m[2] - 1, +m[3]) : null;
  };

  /** calendar date "2027-05-13" -> "5/13（四）" */
  FT.fmtDay = (s) => {
    const t = dateMs(s);
    if (t == null) return String(s || "—");
    const d = new Date(t);
    return `${d.getUTCMonth() + 1}/${d.getUTCDate()}（${"日一二三四五六"[d.getUTCDay()]}）`;
  };

  /** whole days from today (Taiwan date) to a calendar date; null when it cannot be read */
  FT.daysUntil = (s, nowMs) => {
    const t = dateMs(s);
    return t == null ? null : t / DAY_MS - Math.floor((nowMs + FT.TW_OFFSET_MS) / DAY_MS);
  };

  /** "+12.6%" */
  FT.fmtPct = (x) => (x == null || !isFinite(x) ? "—" : (x > 0 ? "+" : "") + (x * 100).toFixed(1) + "%");

  /** API local times -> "16:25–18:10", "23:50–02:10（+1 天）" when it lands on another local date */
  FT.fmtFlightTime = (dep, arr) => {
    const clock = (s) => (/^\d{4}-\d{2}-\d{2}[ T](\d{2}:\d{2})/.exec(String(s || "")) || [])[1];
    const a = clock(dep), b = clock(arr);
    if (!a || !b) return [dep, arr].filter(Boolean).join("–") || "—";
    const days = Math.round((dateMs(arr) - dateMs(dep)) / DAY_MS);
    return `${a}–${b}` + (days ? `（${days > 0 ? "+" : ""}${days} 天）` : "");
  };

  // -- CSV ----------------------------------------------------------------------

  /** RFC 4180 CSV -> array of objects keyed by the header row */
  FT.parseCsv = (text) => {
    const rows = [];
    let row = [], field = "", quoted = false;
    const s = String(text || "").replace(/^﻿/, "");
    for (let i = 0; i < s.length; i++) {
      const c = s[i];
      if (quoted) {
        if (c === '"') {
          if (s[i + 1] === '"') { field += '"'; i++; } else quoted = false;
        } else field += c;
      } else if (c === '"') quoted = true;
      else if (c === ",") { row.push(field); field = ""; }
      else if (c === "\n" || c === "\r") {
        if (c === "\r" && s[i + 1] === "\n") i++;
        row.push(field); field = "";
        if (row.length > 1 || row[0] !== "") rows.push(row);
        row = [];
      } else field += c;
    }
    if (field !== "" || row.length) { row.push(field); if (row.length > 1 || row[0] !== "") rows.push(row); }
    if (!rows.length) return [];
    const head = rows[0];
    return rows.slice(1).map((r) => Object.fromEntries(head.map((h, i) => [h, r[i] == null ? "" : r[i]])));
  };

  // -- price basis, staleness -------------------------------------------------------

  FT.basisConfirmed = (basis) => FT.BASES.includes(basis);

  /** total price of all passengers for one flight; null when the basis is unknown */
  FT.totalPrice = (flight, adults, basis) => {
    if (!flight || flight.price_raw == null) return null;
    if (basis === "total") return flight.price_raw;
    if (basis === "per_person") return flight.price_raw * adults;
    return null;
  };

  /** per-person price; null when the basis is unknown (never guessed) */
  FT.perPerson = (flight, adults, basis) => {
    if (!flight || flight.price_raw == null || !FT.basisConfirmed(basis)) return null;
    if (flight.price_per_person != null && isFinite(flight.price_per_person)) return flight.price_per_person;
    if (basis === "per_person") return flight.price_raw;
    return Math.floor(flight.price_raw / adults + 0.5);  // .5 rounds up, as tracker/parse.py
  };

  /** banner text of a route that is no longer queried, null while it is */
  FT.stoppedText = (route) => (route && route.stopped
    ? FT.STOPPED[route.stopped] || "已停止追蹤。下面是最後一次查到的價格。" : null);

  /** true when the data is older than STALE_HOURS, or its time cannot be read */
  FT.isStale = (updatedAt, nowMs, hours = FT.STALE_HOURS) => {
    const t = typeof updatedAt === "number" ? updatedAt : Date.parse(updatedAt || "");
    if (!isFinite(t)) return true;
    return nowMs - t > hours * 3600 * 1000;
  };

  /** banner text when data came from the service worker's cache */
  FT.staleNotice = (reason, dataAt, cachedAt) => {
    const when = dataAt != null && isFinite(dataAt) ? FT.fmtTW(dataAt) + " 的資料"
      : cachedAt != null && isFinite(cachedAt) ? FT.fmtTW(cachedAt) + " 存下的資料" : "先前存下的資料";
    if (reason === "timeout") return "離線資料：網路 4 秒沒有回應，先顯示 " + when + "（價格可能不是最新）";
    if (reason === "error") return "離線資料：暫時連不上網站，顯示的是 " + when + "（價格可能不是最新）";
    return "離線資料：目前離線，顯示的是 " + when;
  };

  // -- latest.json --------------------------------------------------------------------

  FT.isJX = (flightNumber) => String(flightNumber || "").trim().toUpperCase().startsWith(FT.JX_PREFIX);

  /** cheapest first; ties by flight number so the order is stable */
  FT.sortFlights = (flights) => (flights || []).slice().sort((a, b) =>
    (a.price_raw - b.price_raw) || String(a.flight_number).localeCompare(String(b.flight_number)));

  /** {one, group}: the 1-adult query and the largest group query of a route */
  FT.pickQueries = (route) => {
    const qs = ((route && route.queries) || []).slice().sort((a, b) => a.adults - b.adults);
    const one = qs.find((q) => q.adults === 1) || null;
    const many = qs.filter((q) => q.adults > 1);
    return { one, group: many.length ? many[many.length - 1] : null, all: qs };
  };

  /** what one query shows on the front page */
  FT.queryView = (q, basis) => {
    if (!q) return null;
    const noNonstop = q.status === "no_nonstop" || !(q.flights || []).length;
    const flights = noNonstop ? [] : FT.sortFlights(q.flights);
    const cheapest = flights[0] || null;
    const jx = flights.find((f) => FT.isJX(f.flight_number)) || null;
    return {
      queryId: q.query_id, adults: q.adults, noNonstop, flights, cheapest, jx,
      cheapestPP: FT.perPerson(cheapest, q.adults, basis),
      cheapestTotal: FT.totalPrice(cheapest, q.adults, basis),
      jxPP: FT.perPerson(jx, q.adults, basis),
    };
  };

  /** the 1-person and the group view of a route (PLAN §6) */
  FT.summary = (route) => {
    const basis = route && route.price_basis;
    const { one, group } = FT.pickQueries(route);
    return { basis, basisOk: FT.basisConfirmed(basis), one: FT.queryView(one, basis), group: FT.queryView(group, basis) };
  };

  /**
   * Per-person price of the same flight for the 1-person query when that is at least SPLIT_MIN
   * lower than booking the group together, else null: the cheap seats do not cover the group.
   */
  FT.splitPrice = (flight, group, one, basis) => {
    if (!flight || !group || !one || flight.suspect) return null;
    const same = one.flights.find((f) => f.flight_number === flight.flight_number);
    if (!same || same.suspect) return null;
    const p1 = FT.perPerson(same, one.adults, basis), pg = FT.perPerson(flight, group.adults, basis);
    if (p1 == null || pg == null) return null;
    return pg - p1 >= pg * FT.SPLIT_MIN ? p1 : null;
  };

  // -- how much the price moved ----------------------------------------------------------

  /**
   * The fetch today's prices are compared with: the last one at least `days` before the latest
   * fetch, or the first one while there is less history. Fetches without a price or with a
   * suspect price are passed over. {t, all: lowest per person, flights: {flight_number: per person}}
   * or null when there is nothing earlier.
   */
  FT.reference = (rows, queryId, days = FT.CHANGE_DAYS) => {
    const runs = new Map();
    let last = -Infinity;
    for (const r of rows || []) {
      if (r.query_id !== queryId) continue;
      const t = Date.parse(r.ts);
      if (!isFinite(t)) continue;
      last = Math.max(last, t);
      if (!runs.has(t)) runs.set(t, { t, all: null, flights: {}, usable: true });
      const run = runs.get(t);
      if (r.suspect === "true") run.usable = false;
      const p = Number(r.price_per_person);
      if (r.status !== "ok" || !r.price_per_person || !isFinite(p) || p <= 0) continue;
      const had = run.flights[r.flight_number];
      run.flights[r.flight_number] = had == null ? p : Math.min(had, p);
      run.all = run.all == null ? p : Math.min(run.all, p);
    }
    const earlier = [...runs.values()].filter((r) => r.t < last && r.usable && r.all != null).sort((a, b) => a.t - b.t);
    if (!earlier.length) return null;
    const old = earlier.filter((r) => r.t <= last - days * DAY_MS);
    const { t, all, flights } = old.length ? old[old.length - 1] : earlier[0];
    return { t, all, flights };
  };

  /** {text, dir}: "貴 400（+4.1%）" up, "便宜 647（-4.0%）" down, "持平" flat; null when either is missing */
  FT.changeText = (now, then) => {
    if (now == null || !isFinite(now) || !then) return null;
    const pct = (now - then) / then;
    if (Math.abs(pct) < 0.0005) return { text: "持平", dir: "flat" };  // would read 0.0%
    return { text: `${pct > 0 ? "貴" : "便宜"} ${FT.fmtNum(Math.abs(now - then))}（${FT.fmtPct(pct)}）`,
             dir: pct > 0 ? "up" : "down" };
  };

  // -- observations.csv -> chart series ----------------------------------------------------

  /**
   * One point per fetch time of one query (PLAN §6.2), y = per-person round-trip price.
   * - all: cheapest per-person price of that fetch; jx: cheapest 星宇 (null when none)
   * - a "no_nonstop" fetch gives null for both (a gap: never 0, never the old price)
   * - a row without a per-person price (basis unknown) is not plotted
   * - *Suspect: the row that gave the point was flagged suspect (> 40% change)
   */
  FT.chartSeries = (rows, queryId) => {
    const byTs = new Map();
    for (const r of rows || []) {
      if (r.query_id !== queryId) continue;
      const t = Date.parse(r.ts);
      if (!isFinite(t)) continue;
      if (!byTs.has(t)) byTs.set(t, []);
      byTs.get(t).push(r);
    }
    const pick = (list) => {
      let best = null;
      for (const r of list) {
        const p = Number(r.price_per_person);
        if (r.price_per_person === "" || r.price_per_person == null || !isFinite(p) || p <= 0) continue;
        if (!best || p < best.p) best = { p, r };
      }
      return best;
    };
    return [...byTs.keys()].sort((a, b) => a - b).map((t) => {
      const list = byTs.get(t);
      const noNonstop = list.some((r) => r.status === "no_nonstop");
      const ok = noNonstop ? [] : list.filter((r) => r.status === "ok");
      const all = pick(ok);
      const jx = pick(ok.filter((r) => FT.isJX(r.flight_number)));
      return {
        t, noNonstop,
        all: all ? all.p : null, allSuspect: !!all && all.r.suspect === "true",
        allFlight: all ? all.r.flight_number : null,
        jx: jx ? jx.p : null, jxSuspect: !!jx && jx.r.suspect === "true",
      };
    });
  };

  // -- insights.json -> Google history ---------------------------------------------------

  /** Google's price_history of one query, or null when it has none (PLAN §3) */
  FT.googleHistory = (insights, queryId) => {
    const q = insights && insights.queries && insights.queries[queryId];
    if (!q || q.available === false || !Array.isArray(q.price_history)) return null;
    const points = q.price_history
      .filter((p) => Array.isArray(p) && isFinite(p[0]) && isFinite(p[1]) && p[1] > 0)
      .map((p) => ({ t: p[0] * 1000, price: p[1] }))
      .sort((a, b) => a.t - b.t);
    if (!points.length) return null;
    let min = points[0], max = points[0];
    for (const p of points) {   // first time each extreme was reached
      if (p.price < min.price) min = p;
      if (p.price > max.price) max = p;
    }
    return { points, min, max, priceLevel: q.price_level || null };
  };

  /**
   * The Google history to show, per person: that of the chosen view, else of another view that
   * has one (Google gives none for the 6-person query). {view, points, min, max, priceLevel} or null.
   */
  FT.pickHistory = (insights, views, basis) => {
    for (const view of views) {
      if (!view || (view.adults > 1 && !FT.basisConfirmed(basis))) continue;
      const h = FT.googleHistory(insights, view.queryId);
      if (!h) continue;
      const each = (p) => ({ t: p.t, price: view.adults > 1 ? FT.perPerson({ price_raw: p.price }, view.adults, basis) : p.price });
      const points = h.points.map(each);
      return { view, points, min: points[h.points.indexOf(h.min)], max: points[h.points.indexOf(h.max)],
               priceLevel: h.priceLevel };
    }
    return null;
  };

  /** Google's typical price range of a query as per-person prices {lo, hi}, or null */
  FT.typicalRange = (insights, view, basis) => {
    const q = view && insights && insights.queries && insights.queries[view.queryId];
    const r = q && q.typical_price_range;
    if (!FT.basisConfirmed(basis) || !Array.isArray(r) || r.length !== 2) return null;
    const [lo, hi] = r.map((x) => (basis === "total" ? Number(x) / view.adults : Number(x)));
    return isFinite(lo) && isFinite(hi) && lo > 0 && hi > lo ? { lo, hi } : null;
  };

  /** where a price sits in a range: {pct: 0–100 along the bar, where: "below"|"within"|"above"} */
  FT.rangePosition = (v, { lo, hi }) => ({
    pct: Math.round(Math.max(0, Math.min(100, ((v - lo) / (hi - lo)) * 100)) * 10) / 10,
    where: v < lo ? "below" : v > hi ? "above" : "within",
  });

  // -- chart layout (pure; site/app.js turns it into SVG) ---------------------------------------

  /** index of the value nearest to x, -1 for an empty list */
  FT.nearestIndex = (xs, x) => {
    let best = -1;
    xs.forEach((v, i) => { if (best < 0 || Math.abs(v - x) < Math.abs(xs[best] - x)) best = i; });
    return best;
  };

  /** about `count` round tick values covering [lo, hi] */
  FT.niceTicks = (lo, hi, count = 4) => {
    if (!isFinite(lo) || !isFinite(hi)) return [];
    if (hi < lo) [lo, hi] = [hi, lo];
    const span = hi - lo || Math.abs(hi) || 1;
    const raw = span / Math.max(1, count);
    const mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const step = [1, 2, 2.5, 5, 10].map((k) => k * mag).find((s) => s >= raw) || 10 * mag;
    const out = [];
    for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-9; v += step) out.push(Math.round(v));
    return out;
  };

  /** runs of consecutive non-null indexes: [[i, i+1, …], …] */
  FT.runs = (values) => {
    const out = [];
    let cur = null;
    values.forEach((v, i) => {
      if (v == null) { cur = null; return; }
      if (!cur) { cur = []; out.push(cur); }
      cur.push(i);
    });
    return out;
  };

  FT.DOT_LIMIT = 60;  // over this many points the trend chart drops its ordinary dots (T012 rule 11)

  /**
   * Which dots of a line to draw. Up to `limit` points every dot is drawn. Over it only the
   * suspect dots, the line's latest dot, and lone dots (no value on either side, so no line
   * segment shows them) are kept.
   * dots: [{i, suspect}]; values: the line's values (null = no value); count: points on the chart.
   */
  FT.visibleDots = (dots, values, count, limit = FT.DOT_LIMIT) => {
    if (count <= limit || !dots.length) return dots;
    const last = dots[dots.length - 1].i;
    const has = (k) => k >= 0 && k < values.length && values[k] != null && isFinite(values[k]);
    return dots.filter((d) => d.suspect || d.i === last || (!has(d.i - 1) && !has(d.i + 1)));
  };

  /**
   * Layout of a time chart.
   * ts: ms per point; lines: [{key, values: [number|null], suspect: [bool]}];
   * returns pixel positions; a single point (or a single time) sits in the middle.
   * Returns null when no line has a value.
   */
  FT.chartLayout = ({ ts, lines, width, height, pad }) => {
    const P = Object.assign({ left: 62, right: 12, top: 12, bottom: 26 }, pad || {});
    const vals = [];
    for (const l of lines) for (const v of l.values) if (v != null && isFinite(v)) vals.push(v);
    if (!vals.length || !ts.length) return null;
    let lo = Math.min(...vals), hi = Math.max(...vals);
    const margin = hi === lo ? Math.max(Math.abs(hi) * 0.05, 1) : (hi - lo) * 0.08;
    lo -= margin; hi += margin;
    const yTicksV = FT.niceTicks(lo, hi, 4);
    lo = Math.min(lo, ...yTicksV); hi = Math.max(hi, ...yTicksV);
    const t0 = Math.min(...ts), t1 = Math.max(...ts);
    const plotW = Math.max(10, width - P.left - P.right), plotH = Math.max(10, height - P.top - P.bottom);
    const x = (t) => (t1 === t0 ? P.left + plotW / 2 : P.left + ((t - t0) / (t1 - t0)) * plotW);
    const y = (v) => P.top + (1 - (v - lo) / (hi - lo)) * plotH;
    const r1 = (n) => Math.round(n * 10) / 10;

    const out = { width, height, pad: P, plotW, plotH, lines: [], gaps: [] };
    for (const l of lines) {
      const dots = [];
      l.values.forEach((v, i) => {
        if (v == null || !isFinite(v)) return;
        dots.push({ i, x: r1(x(ts[i])), y: r1(y(v)), v, suspect: !!(l.suspect && l.suspect[i]) });
      });
      const paths = FT.runs(l.values.map((v) => (v != null && isFinite(v) ? v : null)))
        .filter((run) => run.length > 1)
        .map((run) => run.map((i) => [r1(x(ts[i])), r1(y(l.values[i]))]));
      out.lines.push({ key: l.key, dots, paths });
    }
    out.yTicks = yTicksV.map((v) => ({ v, y: r1(y(v)), label: FT.fmtPrice(v).replace("NT$", "") }));
    // x ticks: up to 4 distinct Taiwan dates
    const days = [];
    const seen = new Set();
    const uniq = [...new Set(ts)].sort((a, b) => a - b);
    const want = Math.min(4, uniq.length);
    for (let k = 0; k < want; k++) {
      const t = uniq[want === 1 ? 0 : Math.round((k * (uniq.length - 1)) / (want - 1))];
      const label = FT.fmtMD(t);
      if (seen.has(label)) continue;
      seen.add(label);
      days.push({ t, x: r1(x(t)), label });
    }
    out.xTicks = days;
    out.xs = ts.map((t) => r1(x(t)));
    out.x = x; out.y = y;
    return out;
  };

  // -- loading (no DOM; site/app.js gives the functions) -------------------------------------------

  /**
   * What to show when: the copy saved on the phone at once, then the network's answer; and again
   * when the user comes back to a page that has been open for more than `maxAgeMs`.
   * cached()  -> data, or null when nothing is saved; never touches the network
   * network() -> {data, stale}; stale = the service worker had to answer from its cache
   * show(data, {from: "cache"|"network", stale})
   * fail(error): only when there is nothing at all to show
   */
  FT.createLoader = ({ cached, network, show, fail, now = Date.now, maxAgeMs = FT.REFRESH_AFTER_MS }) => {
    let shown = false;
    let freshAt = -Infinity;
    let running = null;
    let saved = Promise.resolve();

    const load = async () => {
      let answer;
      try {
        answer = await network();
      } catch (e) {
        await saved.catch(() => {});  // the saved copy may still be on its way
        if (!shown) fail(e);
        return;
      }
      show(answer.data, { from: "network", stale: answer.stale || null });
      shown = true;
      if (!answer.stale) freshAt = now();
    };
    const refresh = () => {
      if (!running) running = load().finally(() => { running = null; });
      return running;
    };
    const showSaved = async () => {
      let data = null;
      try { data = await cached(); } catch (e) { /* no saved copy: the network decides */ }
      if (!data || shown) return;
      show(data, { from: "cache", stale: null });
      shown = true;
    };
    return {
      refresh,
      /** first load: both at once, so a slow network never hides the saved copy */
      start: () => { saved = showSaved(); return Promise.all([refresh(), saved]); },
      /** the page is visible again, or still open: load only when the last fresh answer is old */
      resume: () => (now() - freshAt > maxAgeMs ? refresh() : null),
    };
  };

  if (typeof module === "object" && module.exports) module.exports = FT;
  else root.FT = FT;
})(this);
