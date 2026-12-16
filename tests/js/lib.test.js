// Unit tests of site/lib.js: price conversion, chart data and every special case of
// the front page (T011 rule 4). Uses the made-up data in tests/fixtures/site/.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const FT = require("../../site/lib.js");

const FIX = path.join(__dirname, "..", "fixtures", "site");
const load = (scenario) => ({
  latest: JSON.parse(fs.readFileSync(path.join(FIX, scenario, "latest.json"), "utf8")),
  insights: JSON.parse(fs.readFileSync(path.join(FIX, scenario, "insights.json"), "utf8")),
  rows: FT.parseCsv(fs.readFileSync(path.join(FIX, scenario, "observations.csv"), "utf8")),
});
const Q1 = "test-route-1p", Q6 = "test-route-6p";
const route = (s) => s.latest.routes[0];

// -- formatting ------------------------------------------------------------------

test("fmtPrice", () => {
  assert.equal(FT.fmtPrice(9767), "NT$9,767");
  assert.equal(FT.fmtPrice(58602), "NT$58,602");
  assert.equal(FT.fmtPrice(null), "—");
  assert.equal(FT.fmtPrice(NaN), "—");
});

test("fmtTW shows Taiwan time whatever the machine's zone", () => {
  const t = Date.parse("2026-12-16T00:43:00Z");  // 08:43 in Taipei
  assert.equal(FT.fmtTW(t), "2026-12-16 08:43");
  assert.equal(FT.fmtTW(t, false), "2026-12-16");
  assert.equal(FT.fmtMD(Date.parse("2026-12-16T20:00:00Z")), "12/17");  // next day in Taipei
});

test("fmtLocal keeps the airport's local time as written", () => {
  assert.equal(FT.fmtLocal("2027-05-13 16:25"), "05/13 16:25");
  assert.equal(FT.fmtLocal(""), "—");
});

test("fmtPct", () => {
  assert.equal(FT.fmtPct(0.126), "+12.6%");
  assert.equal(FT.fmtPct(-0.05), "-5.0%");
  assert.equal(FT.fmtPct(null), "—");
});

test("parseCsv handles quotes, commas and CRLF", () => {
  const rows = FT.parseCsv('a,b,c\r\n1,"x, y",""\r\n2,"say ""hi""",3\n');
  assert.deepEqual(rows, [{ a: "1", b: "x, y", c: "" }, { a: "2", b: 'say "hi"', c: "3" }]);
  assert.deepEqual(FT.parseCsv(""), []);
});

// -- price conversion ------------------------------------------------------------

test("per-person and total price for each price basis", () => {
  const f = { price_raw: 58602, price_per_person: null };
  assert.equal(FT.perPerson(f, 6, "total"), 9767);
  assert.equal(FT.totalPrice(f, 6, "total"), 58602);
  const g = { price_raw: 9767, price_per_person: null };
  assert.equal(FT.perPerson(g, 6, "per_person"), 9767);
  assert.equal(FT.totalPrice(g, 6, "per_person"), 58602);
  // half rounds up, as tracker/parse.py
  assert.equal(FT.perPerson({ price_raw: 15, price_per_person: null }, 2, "total"), 8);
  // the tracker's own per-person value wins
  assert.equal(FT.perPerson({ price_raw: 58602, price_per_person: 9767 }, 6, "total"), 9767);
});

test("unknown price basis never gives a guessed per-person or total price", () => {
  for (const basis of [null, undefined, "", "unknown", "TOTAL"]) {
    assert.equal(FT.basisConfirmed(basis), false, String(basis));
    assert.equal(FT.perPerson({ price_raw: 58602, price_per_person: 9767 }, 6, basis), null);
    assert.equal(FT.totalPrice({ price_raw: 58602 }, 6, basis), null);
  }
});

// -- summary (front page, rule 3a) -------------------------------------------------

test("summary: cheapest, 星宇, 6-person total and the per-person difference", () => {
  const s = FT.summary(route(load("normal")));
  assert.equal(s.basisOk, true);
  assert.equal(s.one.cheapest.flight_number, "AA 101");
  assert.equal(s.one.cheapestPP, 9500);
  assert.equal(s.one.jx.flight_number, "JX 703");
  assert.equal(s.one.jxPP, 15400);
  assert.equal(s.group.adults, 6);
  assert.equal(s.group.cheapestTotal, 57300);
  assert.equal(s.group.cheapestPP, 9550);
  assert.equal(s.diff.amount, 50);
  assert.ok(Math.abs(s.diff.pct - 50 / 9500) < 1e-12);
  assert.equal(FT.diffText(s.diff), "每人貴 NT$50（+0.5%）");
});

test("diffText when the group is cheaper or the same", () => {
  assert.equal(FT.diffText({ amount: -300, pct: -0.03 }), "每人便宜 NT$300（-3.0%）");
  assert.equal(FT.diffText({ amount: 0, pct: 0 }), "每人一樣");
  assert.equal(FT.diffText(null), null);
});

test("flights are listed cheapest first", () => {
  const v = FT.summary(route(load("normal"))).one;
  assert.deepEqual(v.flights.map((f) => f.flight_number), ["AA 101", "BB 202", "JX 703"]);
});

// -- rule 4: special cases ---------------------------------------------------------

test("no nonstop: 查無直飛, no prices, no difference", () => {
  const s = FT.summary(route(load("no_nonstop")));
  assert.equal(s.one.noNonstop, true);
  assert.equal(s.one.cheapest, null);
  assert.equal(s.one.cheapestPP, null);
  assert.equal(s.one.jx, null);
  assert.equal(s.group.cheapestTotal, null);
  assert.equal(s.diff, null);
  assert.equal(s.diffReason, FT.NO_NONSTOP);
  assert.equal(FT.NO_NONSTOP, "查無直飛");
});

test("no nonstop in the chart: a gap, never 0 and never the old price", () => {
  const all = load("normal");
  const series = FT.chartSeries(all.rows, Q1);
  assert.equal(series.length, 6);
  const gap = series[2];
  assert.equal(gap.noNonstop, true);
  assert.equal(gap.all, null);
  assert.equal(gap.jx, null);
  // the line is split into two runs around the gap
  const layout = FT.chartLayout({ ts: series.map((p) => p.t), lines: [{ key: "all", values: series.map((p) => p.all) }],
                                  width: 360, height: 200 });
  assert.equal(layout.lines[0].paths.length, 2);
  assert.equal(layout.lines[0].dots.length, 5);
  assert.ok(layout.lines[0].dots.every((d) => d.v > 0));

  const nn = FT.chartSeries(load("no_nonstop").rows, Q1);
  assert.equal(nn.length, 2);
  assert.equal(nn[0].all, 9767);
  assert.equal(nn[1].all, null);
  assert.equal(nn[1].noNonstop, true);
});

test("no 星宇 this time: 這次沒有星宇, and a gap in the 星宇 line", () => {
  const s = FT.summary(route(load("no_jx")));
  assert.equal(s.one.jx, null);
  assert.equal(s.one.jxPP, null);
  assert.equal(s.group.jx, null);
  assert.equal(FT.NO_JX, "這次沒有星宇");
  // the cheaper group fare gives a negative difference
  assert.equal(s.diff.amount, 9500 - 9800);
  const series = FT.chartSeries(load("normal").rows, Q1);
  assert.equal(series[3].jx, null);
  assert.equal(series[3].all, 9600);
});

test("suspect prices are marked on the chart point they come from", () => {
  const series = FT.chartSeries(load("normal").rows, Q1);
  const p = series[4];
  assert.equal(p.all, 4500);
  assert.equal(p.allSuspect, true);
  assert.equal(p.jxSuspect, false);
  assert.ok(series.filter((x) => x.allSuspect).length === 1);
  const layout = FT.chartLayout({ ts: series.map((x) => x.t),
                                  lines: [{ key: "all", values: series.map((x) => x.all), suspect: series.map((x) => x.allSuspect) }],
                                  width: 360, height: 200 });
  assert.deepEqual(layout.lines[0].dots.filter((d) => d.suspect).map((d) => d.v), [4500]);
});

test("stale data: older than 36 hours shows a warning", () => {
  const t = "2026-12-16T08:43:00+08:00";
  const at = Date.parse(t);
  assert.equal(FT.isStale(t, at + 35 * 3600e3), false);
  assert.equal(FT.isStale(t, at + 36 * 3600e3), false);
  assert.equal(FT.isStale(t, at + 36 * 3600e3 + 1), true);
  assert.equal(FT.isStale("not a date", at), true);
  assert.equal(FT.isStale(null, at), true);
  assert.equal(FT.STALE_HOURS, 36);
});

test("a single observation still gives a chart", () => {
  const series = FT.chartSeries(load("single").rows, Q1);
  assert.equal(series.length, 1);
  const layout = FT.chartLayout({ ts: [series[0].t],
                                  lines: [{ key: "all", values: [series[0].all] }, { key: "jx", values: [series[0].jx] }],
                                  width: 360, height: 200 });
  assert.ok(layout);
  assert.equal(layout.lines[0].dots.length, 1);
  assert.equal(layout.lines[0].paths.length, 0);
  const d = layout.lines[0].dots[0];
  assert.ok(Number.isFinite(d.x) && Number.isFinite(d.y));
  assert.equal(d.x, layout.pad.left + layout.plotW / 2);  // centred
  assert.ok(d.y > layout.pad.top && d.y < layout.pad.top + layout.plotH);
  assert.ok(layout.yTicks.length >= 2);
  assert.equal(layout.xTicks.length, 1);
});

test("an empty chart returns null instead of drawing nonsense", () => {
  assert.equal(FT.chartLayout({ ts: [], lines: [], width: 360, height: 200 }), null);
  assert.equal(FT.chartLayout({ ts: [1], lines: [{ key: "all", values: [null] }], width: 360, height: 200 }), null);
});

test("price basis not total or per_person: 價格口徑未確認, nothing per person", () => {
  const all = load("basis_unknown");
  const s = FT.summary(route(all));
  assert.equal(s.basisOk, false);
  assert.equal(s.diffReason, "價格口徑未確認");
  assert.equal(s.one.cheapestPP, null);
  assert.equal(s.group.cheapestTotal, null);
  assert.equal(s.one.cheapest.price_raw, 9767);  // the raw price is still known
  // observations without a per-person price are not plotted
  const series = FT.chartSeries(all.rows, Q1);
  assert.equal(series.length, 1);
  assert.equal(series[0].all, null);
});

// -- chart data ----------------------------------------------------------------

test("chart y axis is per-person for both the 1- and 6-person query", () => {
  const rows = load("normal").rows;
  const one = FT.chartSeries(rows, Q1);
  const six = FT.chartSeries(rows, Q6);
  assert.equal(six.length, one.length);
  assert.equal(six[0].all, 9800);   // 58800 / 6
  assert.equal(six[0].jx, 16000);   // 96000 / 6
  assert.ok(six.every((p) => p.all == null || p.all < 20000), "no 6-person totals on the per-person axis");
  assert.ok(one.every((p, i) => i === 0 || p.t > one[i - 1].t), "sorted by time");
});

test("chartSeries ignores other queries, bad times and empty prices", () => {
  const rows = [
    { ts: "2026-12-16T08:43:00+08:00", query_id: Q1, flight_number: "AA 1", price_per_person: "100", status: "ok", suspect: "false" },
    { ts: "2026-12-16T08:43:00+08:00", query_id: Q1, flight_number: "JX 1", price_per_person: "", status: "ok", suspect: "false" },
    { ts: "nope", query_id: Q1, flight_number: "AA 1", price_per_person: "1", status: "ok", suspect: "false" },
    { ts: "2026-12-16T08:43:00+08:00", query_id: "other", flight_number: "AA 1", price_per_person: "1", status: "ok", suspect: "false" },
  ];
  const s = FT.chartSeries(rows, Q1);
  assert.equal(s.length, 1);
  assert.equal(s[0].all, 100);
  assert.equal(s[0].jx, null);
});

test("isJX recognises 星宇 flight numbers only", () => {
  assert.equal(FT.isJX("JX 703"), true);
  assert.equal(FT.isJX("jx703"), true);
  assert.equal(FT.isJX("BR 383"), false);
  assert.equal(FT.isJX(null), false);
});

test("pickQueries picks the 1-person and the group query", () => {
  const p = FT.pickQueries(route(load("normal")));
  assert.equal(p.one.query_id, Q1);
  assert.equal(p.group.query_id, Q6);
  const s = FT.summary({ price_basis: "total", queries: [route(load("normal")).queries[0]] });
  assert.equal(s.group, null);
  assert.equal(s.diffReason, "缺少查詢");
});

// -- Google price history (rule 3c) ------------------------------------------------

test("googleHistory: points, lowest and highest with their dates", () => {
  const h = FT.googleHistory(load("normal").insights, Q1);
  assert.equal(h.points.length, 7);
  assert.equal(h.min.price, 9500);
  assert.equal(h.max.price, 15600);
  assert.equal(h.min.t, (1796832000 + 86400 * 6) * 1000);
  assert.equal(h.max.t, (1796832000 + 86400 * 4) * 1000);
  // ties: the first date the price was reached
  const tie = FT.googleHistory({ queries: { q: { price_history: [[2, 5], [1, 5], [3, 9]] } } }, "q");
  assert.equal(tie.min.t, 1000);
  assert.equal(h.priceLevel, "typical");
});

test("googleHistory is null when the query has no history", () => {
  const ins = load("normal").insights;
  assert.equal(FT.googleHistory(ins, Q6), null);           // empty list
  assert.equal(FT.googleHistory(load("single").insights, Q1), null);  // available: false
  assert.equal(FT.googleHistory(ins, "missing"), null);
  assert.equal(FT.googleHistory(null, Q1), null);
  assert.equal(FT.googleHistory({ queries: { q: { price_history: [[1, 0], ["x", 5]] } } }, "q"), null);
});

// -- helpers -------------------------------------------------------------------

test("niceTicks covers the range with round numbers", () => {
  const t = FT.niceTicks(9100, 16300, 4);
  assert.ok(t.length >= 3 && t.length <= 6, String(t));
  assert.ok(t[0] >= 9100 && t[t.length - 1] <= 16300 + 1);
  assert.ok(t.every((v) => v % 1000 === 0 || v % 500 === 0), String(t));
  assert.deepEqual(FT.niceTicks(NaN, 1), []);
});

test("runs splits at nulls", () => {
  assert.deepEqual(FT.runs([1, 2, null, 3, null, null, 4, 5]), [[0, 1], [3], [6, 7]]);
  assert.deepEqual(FT.runs([null]), []);
});

// -- dots on long charts (T012 rule 11) --------------------------------------------

test("visibleDots keeps every dot up to 60 points", () => {
  const values = Array.from({ length: 60 }, (_, i) => 1000 + i);
  const dots = values.map((v, i) => ({ i, suspect: false }));
  assert.equal(FT.DOT_LIMIT, 60);
  assert.equal(FT.visibleDots(dots, values, 60).length, 60);
});

test("visibleDots over 60 points keeps only suspect dots and the latest one", () => {
  const values = Array.from({ length: 80 }, (_, i) => 1000 + i);
  const dots = values.map((v, i) => ({ i, suspect: i === 50 }));
  const kept = FT.visibleDots(dots, values, 80).map((d) => d.i);
  assert.deepEqual(kept, [50, 79]);
});

test("visibleDots keeps a lone point between gaps so it does not vanish", () => {
  const values = Array.from({ length: 80 }, (_, i) => 1000 + i);
  values[29] = null; values[31] = null;              // point 30 stands alone
  values[78] = null; values[79] = null;              // the line ends early
  const dots = values.map((v, i) => ({ i, suspect: false })).filter((d) => values[d.i] != null);
  const kept = FT.visibleDots(dots, values, 80).map((d) => d.i);
  assert.deepEqual(kept, [30, 77]);
});

test("visibleDots with no dots", () => {
  assert.deepEqual(FT.visibleDots([], [], 100), []);
});
