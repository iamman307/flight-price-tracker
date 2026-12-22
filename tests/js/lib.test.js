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

test("fmtNum, fmtShort", () => {
  assert.equal(FT.fmtNum(105264), "105,264");
  assert.equal(FT.fmtNum(null), "—");
  assert.equal(FT.fmtPrice(-300), "-NT$300");
  assert.equal(FT.fmtShort(Date.parse("2026-12-21T21:18:27Z")), "12/22 05:18");  // next day in Taipei
  assert.equal(FT.fmtShort(NaN), "—");
});

test("fmtDay gives the weekday of the calendar date, whatever the machine's zone", () => {
  assert.equal(FT.fmtDay("2027-05-13"), "5/13（四）");
  assert.equal(FT.fmtDay("2027-05-18"), "5/18（二）");
  assert.equal(FT.fmtDay("2028-02-29"), "2/29（二）");
  assert.equal(FT.fmtDay(""), "—");
});

test("daysUntil counts Taiwan dates", () => {
  assert.equal(FT.daysUntil("2027-05-13", Date.parse("2026-12-22T07:25:00+08:00")), 142);
  assert.equal(FT.daysUntil("2027-05-13", Date.parse("2027-05-12T23:59:00+08:00")), 1);
  assert.equal(FT.daysUntil("2027-05-13", Date.parse("2027-05-12T16:10:00Z")), 0);  // already the 13th in Taipei
  assert.equal(FT.daysUntil("2027-05-13", Date.parse("2027-05-14T00:00:00+08:00")), -1);
  assert.equal(FT.daysUntil("soon", 0), null);
});

test("fmtAgo", () => {
  const t = Date.parse("2026-12-22T05:18:27+08:00");
  const ago = (min) => FT.fmtAgo(t, t + min * 60000);
  assert.equal(ago(0), "剛剛");
  assert.equal(ago(-5), "剛剛");      // a phone clock that runs behind
  assert.equal(ago(35), "35 分鐘前");
  assert.equal(ago(127), "2 小時前");
  assert.equal(ago(47 * 60 + 59), "47 小時前");
  assert.equal(ago(48 * 60), "2 天前");
  assert.equal(FT.fmtAgo(NaN, t), null);
});

test("fmtFlightTime: same day without the date, another day marked", () => {
  assert.equal(FT.fmtFlightTime("2027-05-13 16:25", "2027-05-13 18:10"), "16:25–18:10");
  assert.equal(FT.fmtFlightTime("2027-05-13 23:50", "2027-05-14 02:10"), "23:50–02:10（+1 天）");
  assert.equal(FT.fmtFlightTime("2027-05-13 23:50", "2027-05-12 22:10"), "23:50–22:10（-1 天）");
  assert.equal(FT.fmtFlightTime("", ""), "—");
});

test("city names, code when unknown", () => {
  assert.equal(FT.city("TPE"), "台北");
  assert.equal(FT.city("DAD"), "峴港");
  assert.equal(FT.city("KIX"), "KIX");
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

test("summary: cheapest, 星宇 and the 6-person total", () => {
  const s = FT.summary(route(load("normal")));
  assert.equal(s.basisOk, true);
  assert.equal(s.one.cheapest.flight_number, "AA 101");
  assert.equal(s.one.cheapestPP, 9500);
  assert.equal(s.one.jx.flight_number, "JX 703");
  assert.equal(s.one.jxPP, 15400);
  assert.equal(s.group.adults, 6);
  assert.equal(s.group.cheapestTotal, 57300);
  assert.equal(s.group.cheapestPP, 9550);
});

// -- 1 person against the group, flight by flight ------------------------------------

test("splitPrice: the 1-person price of the same flight when it is clearly lower", () => {
  // the real prices of 2026-12-22: the cheapest flight costs the same, 星宇 and 華航 do not
  const f = (n, pp, a, suspect = false) => ({ flight_number: n, price_raw: pp * a, price_per_person: pp, suspect });
  const mk = (a, list) => FT.queryView({ query_id: "q" + a, adults: a, status: "ok", flights: list }, "total");
  const one = mk(1, [f("IT 551", 10167, 1), f("CI 787", 14340, 1), f("BR 383", 15096, 1), f("JX 703", 15403, 1)]);
  const group = mk(6, [f("IT 551", 10167, 6), f("BR 383", 15096, 6), f("JX 703", 17544, 6), f("CI 787", 17677, 6)]);
  assert.deepEqual(group.flights.map((x) => FT.splitPrice(x, group, one, "total")), [null, null, 15403, 14340]);
  // under 1% is rounding, not a hint; dearer alone is no hint either
  const near = (pp) => FT.splitPrice(f("JX 703", 15000, 6), mk(6, []), mk(1, [f("JX 703", pp, 1)]), "total");
  assert.equal(near(14851), null);
  assert.equal(near(14850), 14850);
  assert.equal(near(15500), null);
  // nothing to compare, unconfirmed prices, unknown basis
  assert.equal(FT.splitPrice(f("ZZ 1", 15000, 6), group, one, "total"), null);
  assert.equal(FT.splitPrice(f("JX 703", 17544, 6, true), group, one, "total"), null);
  assert.equal(FT.splitPrice(f("JX 703", 17544, 6), group, mk(1, [f("JX 703", 9000, 1, true)]), "total"), null);
  assert.equal(FT.splitPrice(f("JX 703", 17544, 6), group, one, null), null);
  assert.equal(FT.splitPrice(f("JX 703", 17544, 6), group, null, "total"), null);
});

// -- how much the price moved --------------------------------------------------------

const obs = (day, prices, extra = {}) => Object.entries(prices).map(([n, p]) => ({
  ts: new Date(Date.parse("2026-12-01T06:00:00Z") + day * 86400e3).toISOString(), query_id: Q6, flight_number: n,
  price_per_person: String(p), status: "ok", suspect: "false", ...extra }));

test("reference: the first fetch until there are seven days, then the one seven days back", () => {
  const day = (t) => (t - Date.parse("2026-12-01T06:00:00Z")) / 86400e3;
  const rows = [...obs(0, { "IT 1": 9767, "JX 1": 16050 }), ...obs(1, { "IT 1": 10167, "JX 1": 17000 }), ...obs(5, { "IT 1": 10000 })];
  let ref = FT.reference(rows, Q6);
  assert.equal(day(ref.t), 0);
  assert.equal(ref.all, 9767);
  assert.deepEqual(ref.flights, { "IT 1": 9767, "JX 1": 16050 });
  rows.push(...obs(8.5, { "IT 1": 9000 }));  // seven days back is day 1.5: day 1 is the last one before it
  ref = FT.reference(rows, Q6);
  assert.equal(day(ref.t), 1);
  assert.equal(ref.all, 10167);
});

test("reference passes over suspect fetches and fetches without a price", () => {
  const none = { ts: new Date(Date.parse("2026-12-01T06:00:00Z") - 86400e3).toISOString(), query_id: Q6, flight_number: "",
                 price_per_person: "", status: "no_nonstop", suspect: "false" };
  const rows = [none, ...obs(0, { "IT 1": 5000 }, { suspect: "true" }), ...obs(0, { "BR 1": 15000 }), ...obs(1, { "IT 1": 10000 }), ...obs(2, { "IT 1": 9900 })];
  // day 0 would claim a lowest price of 15000, because its cheapest flight is not confirmed
  assert.equal(FT.reference(rows, Q6).all, 10000);
});

test("reference is null without anything earlier", () => {
  assert.equal(FT.reference(obs(0, { "IT 1": 9767 }), Q6), null);
  assert.equal(FT.reference([], Q6), null);
  assert.equal(FT.reference(null, Q6), null);
  assert.equal(FT.reference(obs(0, { "IT 1": 1 }).concat(obs(1, { "IT 1": 2 })), "other"), null);
});

test("changeText says it in words as well as in colour", () => {
  assert.deepEqual(FT.changeText(10167, 9767), { text: "貴 400（+4.1%）", dir: "up" });
  assert.deepEqual(FT.changeText(15403, 16050), { text: "便宜 647（-4.0%）", dir: "down" });
  assert.deepEqual(FT.changeText(10167, 10167), { text: "持平", dir: "flat" });
  assert.deepEqual(FT.changeText(15096, 15095), { text: "持平", dir: "flat" });  // NT$1 would read +0.0%
  assert.equal(FT.changeText(null, 9767), null);
  assert.equal(FT.changeText(9767, undefined), null);
});

test("flights are listed cheapest first", () => {
  const v = FT.summary(route(load("normal"))).one;
  assert.deepEqual(v.flights.map((f) => f.flight_number), ["AA 101", "BB 202", "JX 703"]);
});

// -- rule 4: special cases ---------------------------------------------------------

test("no nonstop: 查無直飛, no prices", () => {
  const s = FT.summary(route(load("no_nonstop")));
  assert.equal(s.one.noNonstop, true);
  assert.equal(s.one.cheapest, null);
  assert.equal(s.one.cheapestPP, null);
  assert.equal(s.one.jx, null);
  assert.equal(s.group.cheapestTotal, null);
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
  assert.equal(FT.BASIS_UNCONFIRMED, "價格口徑未確認");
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
});

test("stoppedText: why a route is no longer queried", () => {
  assert.equal(FT.stoppedText({}), null);
  assert.equal(FT.stoppedText(null), null);
  assert.match(FT.stoppedText({ stopped: "purchased" }), /^已購票，停止追蹤/);
  assert.match(FT.stoppedText({ stopped: "departed" }), /^已到出發日，停止追蹤/);
  assert.match(FT.stoppedText({ stopped: "something new" }), /^已停止追蹤/);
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

test("pickHistory: Google gives none for 6 people, so the 1-person history is shown", () => {
  const all = load("normal");
  const s = FT.summary(route(all));
  const h = FT.pickHistory(all.insights, [s.group, s.one, s.group], "total");
  assert.equal(h.view.adults, 1);
  assert.equal(h.min.price, 9500);
  assert.equal(h.max.price, 15600);
  assert.ok(h.points.includes(h.min) && h.points.includes(h.max));
  assert.equal(FT.pickHistory(load("single").insights, [s.group, s.one], "total"), null);
  assert.equal(FT.pickHistory(null, [s.group, s.one], "total"), null);
});

test("pickHistory: a group history would be shown per person, and not at all without a known basis", () => {
  const ins = { queries: { g: { price_history: [[1, 60000], [2, 54000]] } } };
  const view = { queryId: "g", adults: 6 };
  assert.deepEqual(FT.pickHistory(ins, [view], "total").points.map((p) => p.price), [10000, 9000]);
  assert.deepEqual(FT.pickHistory(ins, [view], "per_person").points.map((p) => p.price), [60000, 54000]);
  assert.equal(FT.pickHistory(ins, [view], null), null);
});

test("typicalRange is per person", () => {
  const ins = { queries: { one: { typical_price_range: [9000, 16000] }, six: { typical_price_range: [54000, 95000] },
                           bad: { typical_price_range: [5, 5] }, none: { available: false } } };
  assert.deepEqual(FT.typicalRange(ins, { queryId: "one", adults: 1 }, "total"), { lo: 9000, hi: 16000 });
  const six = FT.typicalRange(ins, { queryId: "six", adults: 6 }, "total");
  assert.equal(six.lo, 9000);
  assert.equal(Math.round(six.hi), 15833);
  assert.equal(FT.typicalRange(ins, { queryId: "six", adults: 6 }, "per_person").lo, 54000);
  for (const id of ["bad", "none", "missing"]) assert.equal(FT.typicalRange(ins, { queryId: id, adults: 1 }, "total"), null);
  assert.equal(FT.typicalRange(ins, { queryId: "one", adults: 1 }, null), null);
  assert.equal(FT.typicalRange(null, { queryId: "one", adults: 1 }, "total"), null);
});

test("rangePosition stays on the bar", () => {
  const r = { lo: 9000, hi: 16000 };
  assert.deepEqual(FT.rangePosition(12500, r), { pct: 50, where: "within" });
  assert.deepEqual(FT.rangePosition(9000, r), { pct: 0, where: "within" });
  assert.deepEqual(FT.rangePosition(8200, r), { pct: 0, where: "below" });
  assert.deepEqual(FT.rangePosition(20000, r), { pct: 100, where: "above" });
});

// -- helpers -------------------------------------------------------------------

test("nearestIndex", () => {
  assert.equal(FT.nearestIndex([10, 20, 40], 29), 1);
  assert.equal(FT.nearestIndex([10, 20, 40], 31), 2);
  assert.equal(FT.nearestIndex([10, 20, 40], -50), 0);
  assert.equal(FT.nearestIndex([], 5), -1);
});

test("chartLayout gives the x of every fetch, also of those without a price", () => {
  const L = FT.chartLayout({ ts: [0, 1, 2], lines: [{ key: "all", values: [100, null, 120] }], width: 360, height: 200 });
  assert.equal(L.xs.length, 3);
  assert.ok(L.xs[0] < L.xs[1] && L.xs[1] < L.xs[2]);
});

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
