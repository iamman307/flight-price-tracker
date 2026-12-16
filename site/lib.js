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

  // -- formatting -------------------------------------------------------------

  const pad2 = (n) => String(n).padStart(2, "0");

  /** "NT$9,767"; null / NaN -> "—" */
  FT.fmtPrice = (n) => {
    if (n == null || !isFinite(n)) return "—";
    const s = Math.round(Math.abs(n)).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ",");
    return (n < 0 ? "-" : "") + "NT$" + s;
  };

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

  /** "+1,234（+12.6%）" style difference text */
  FT.fmtPct = (x) => (x == null || !isFinite(x) ? "—" : (x > 0 ? "+" : "") + (x * 100).toFixed(1) + "%");

  /** API local time "2027-05-13 16:25" -> "05/13 16:25" (kept as the airport's local time) */
  FT.fmtLocal = (s) => {
    const m = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}:\d{2})/.exec(String(s || ""));
    return m ? `${m[2]}/${m[3]} ${m[4]}` : String(s || "—");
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

  /**
   * Front-page summary of a route (PLAN §6.1).
   * diff: per-person price of the group query's cheapest minus the 1-adult query's cheapest.
   */
  FT.summary = (route) => {
    const basis = route && route.price_basis;
    const { one, group } = FT.pickQueries(route);
    const v1 = FT.queryView(one, basis);
    const vg = FT.queryView(group, basis);
    let diff = null, diffReason = null;
    if (!FT.basisConfirmed(basis)) diffReason = FT.BASIS_UNCONFIRMED;
    else if (!v1 || !vg) diffReason = "缺少查詢";
    else if (v1.noNonstop || vg.noNonstop) diffReason = FT.NO_NONSTOP;
    else {
      const amount = vg.cheapestPP - v1.cheapestPP;
      diff = { amount, pct: v1.cheapestPP ? amount / v1.cheapestPP : null };
    }
    return { basis, basisOk: FT.basisConfirmed(basis), one: v1, group: vg, diff, diffReason };
  };

  /** "每人貴 NT$1,234（+12.6%）" / "每人便宜 …" / "每人一樣" */
  FT.diffText = (diff) => {
    if (!diff) return null;
    if (diff.amount === 0) return "每人一樣";
    const word = diff.amount > 0 ? "每人貴 " : "每人便宜 ";
    return word + FT.fmtPrice(Math.abs(diff.amount)) + "（" + FT.fmtPct(diff.pct) + "）";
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
    return { points, min, max, priceLevel: q.price_level || null, typical: q.typical_price_range || null };
  };

  // -- chart layout (pure; site/app.js turns it into SVG) ---------------------------------------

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
    out.x = x; out.y = y;
    return out;
  };

  if (typeof module === "object" && module.exports) module.exports = FT;
  else root.FT = FT;
})(this);
