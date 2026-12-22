/* Front page (browser only). Every outside text goes in with textContent or
 * text nodes; this file never uses innerHTML (AGENTS.md, T011). */
(function () {
  "use strict";
  const DATA = "data/";
  const FILES = ["latest.json", "observations.csv", "insights.json"];
  const SVG_NS = "http://www.w3.org/2000/svg";
  // "group" | "one". Not the key of 0.4.0: its default was 1 person, now the group comes first.
  const STORE_KEY = "fpt.party";
  const BUSY_AFTER_MS = 800;  // a quick refresh stays silent
  const $ = (id) => document.getElementById(id);

  // -- small DOM helpers ----------------------------------------------------------

  function el(tag, attrs, ...children) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === "class") e.className = v;
      else if (k === "text") e.textContent = v;
      else e.setAttribute(k, v);
    }
    for (const c of children.flat()) {
      if (c == null || c === false) continue;
      e.append(c instanceof Node ? c : document.createTextNode(String(c)));
    }
    return e;
  }

  function svg(tag, attrs, text) {
    const e = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) if (v != null) e.setAttribute(k, String(v));
    if (text != null) e.textContent = text;
    return e;
  }

  // -- page state ---------------------------------------------------------------

  const S = { latest: null, rows: null, insights: null, raw: null, route: null, sum: null, which: "group",
              stale: null, busy: false };

  const updatedAt = () => Date.parse(S.latest.updated_at || "");

  function currentQuery() {
    return (S.which === "group" ? S.sum.group : S.sum.one) || S.sum.group || S.sum.one;
  }

  // -- loading: the saved copy first, then the network (FT.createLoader). The service worker
  //    answers from its cache after 4 seconds or when offline and marks the answer (sw-lib.js) ----

  /** the three files as text -> page data; throws when latest.json cannot be used */
  function parseFiles([latest, csv, insights]) {
    const doc = JSON.parse(latest);
    if (!(doc.routes || [])[0]) throw new Error("資料裡沒有航線");
    let ins = null;
    try { ins = insights == null ? null : JSON.parse(insights); } catch (e) { /* the page works without it */ }
    return { latest: doc, rows: csv == null ? null : FT.parseCsv(csv), insights: ins,
             raw: JSON.stringify([latest, csv, insights]) };
  }

  /** what the service worker saved last time, read without waiting for the network */
  async function cached() {
    if (!("caches" in window)) return null;
    const texts = await Promise.all(FILES.map(async (name) => {
      const r = await caches.match(new URL(DATA + name, location.href).href);
      return r ? r.text() : null;
    }));
    return texts[0] == null ? null : parseFiles(texts);
  }

  async function network() {
    let stale = null;
    const get = async (name) => {
      const r = await fetch(DATA + name, { cache: "no-cache" });
      if (!r.ok) throw new Error(name + "：HTTP " + r.status);
      const reason = r.headers.get("x-fpt-stale");
      if (reason) {
        const at = Date.parse(r.headers.get("x-fpt-cached-at") || "");
        stale = { reason: stale && reason !== "offline" ? stale.reason : reason,
                  cachedAt: Math.min(isFinite(at) ? at : Infinity, stale ? stale.cachedAt : Infinity) };
      }
      return r.text();
    };
    const timer = setTimeout(() => setBusy(true), BUSY_AFTER_MS);
    try {
      const [latest, ...rest] = await Promise.allSettled(FILES.map(get));
      if (latest.status === "rejected") throw latest.reason;
      const texts = rest.map((r) => (r.status === "fulfilled" ? r.value : null));
      return { data: parseFiles([latest.value, ...texts]), stale };
    } finally {
      clearTimeout(timer);
      setBusy(false);
    }
  }

  function show(data, { stale }) {
    S.stale = stale;
    const changed = data.raw !== S.raw;
    if (changed) {
      // a file that could not be read this time keeps what is already on the page
      S.rows = data.rows || S.rows;
      S.insights = data.insights || S.insights;
      S.latest = data.latest;
      S.raw = data.raw;
      S.route = S.latest.routes[0];
      S.sum = FT.summary(S.route);
    }
    $("status").hidden = true;
    document.body.classList.remove("waiting");
    renderHeader();
    renderBanners();
    if (changed) renderAll();
  }

  function showError(e) {
    const box = $("status");
    box.hidden = false;
    box.className = "status error";
    box.textContent = "讀取資料失敗：" + e.message;
  }

  function setBusy(on) {
    S.busy = on;
    if (S.latest) renderAge();
  }

  // -- header and banners ----------------------------------------------------------

  function renderHeader() {
    const r = S.route;
    $("route").textContent = `${FT.city(r.departure_id)} ⇄ ${FT.city(r.arrival_id)}`;
    const parts = [`${FT.fmtDay(r.outbound_date)}去、${FT.fmtDay(r.return_date)}回`, r.nonstop ? "直飛" : "含轉機"];
    const days = FT.daysUntil(r.outbound_date, Date.now());
    if (days > 0) parts.push(`${days} 天後出發`);
    else if (days === 0) parts.push("今天出發");
    $("trip").textContent = parts.join(" · ");
    $("fetched").textContent = "最後查價：" + FT.fmtTW(updatedAt()) + "（台灣時間）";
    renderAge();
  }

  function renderAge() {
    const ago = FT.fmtAgo(updatedAt(), Date.now());
    $("updated").textContent = S.busy ? "更新中…" : FT.stoppedText(S.route) ? "已停止追蹤" : ago ? ago + "更新" : "";
    $("updated").setAttribute("datetime", S.latest.updated_at || "");
  }

  function renderBanners() {
    const upd = updatedAt();
    const stopped = FT.stoppedText(S.route);
    const list = [];
    if (stopped) list.push(["info", stopped]);
    else if (FT.isStale(upd, Date.now())) {
      list.push(["warn", `⚠ 資料超過 ${FT.STALE_HOURS} 小時沒有更新（最後更新 ${FT.fmtTW(upd)}，台灣時間）。` +
        "價格可能已經變了，排程查價可能出了問題。"]);
    }
    if (!S.sum.basisOk) list.push(["warn", `⚠ ${FT.BASIS_UNCONFIRMED}：不知道價格是總價還是每人價，每人價不顯示。`]);
    if (S.stale) list.push(["offline", FT.staleNotice(S.stale.reason, isFinite(upd) ? upd : null, S.stale.cachedAt)]);
    // rewritten only when the words change, so a screen reader is not told the same thing every minute
    const box = $("banners");
    if (list.map((x) => x[1]).join("\n") === [...box.children].map((b) => b.textContent).join("\n")) return;
    box.replaceChildren(...list.map(([cls, text]) => el("p", { class: "banner " + cls, role: "status", text })));
  }

  // -- 1 person or the group: the choice rules the whole page --------------------------

  function renderToggle() {
    const { one, group } = S.sum;
    const bg = $("pick-group"), b1 = $("pick-one");
    bg.textContent = (group ? group.adults + " 人" : "多人") + "一起訂";
    b1.textContent = "1 人";
    bg.disabled = !group;
    b1.disabled = !one;
    const v = currentQuery();
    bg.setAttribute("aria-pressed", String(v === group));
    b1.setAttribute("aria-pressed", String(v === one));
  }

  function renderAll() {
    renderToggle();
    renderSummary();
    renderTrend();
    renderFlights();
    renderGoogle();
  }

  // -- lowest price -----------------------------------------------------------------

  function suspectBadge(flight) {
    return flight && flight.suspect ? el("span", { class: "badge suspect", text: "變動大，待確認" }) : null;
  }

  /** how much a price moved since the reference fetch; a suspect price gets its badge instead */
  function deltaOf(flight, now, then) {
    if (flight && flight.suspect) return suspectBadge(flight);
    const c = FT.changeText(now, then);
    return c ? el("span", { class: "delta " + c.dir, text: c.text }) : null;
  }

  const refOf = (v) => (S.sum.basisOk && !v.noNonstop ? FT.reference(S.rows, v.queryId) : null);
  const refLabel = (ref) => (ref ? "比 " + FT.fmtMD(ref.t) : "");

  function rangeBar(v) {
    const r = FT.typicalRange(S.insights, v, S.sum.basis);
    if (!r || v.cheapestPP == null || v.cheapest.suspect) return null;  // no verdict on an unconfirmed price
    const { pct, where } = FT.rangePosition(v.cheapestPP, r);
    const words = { below: "比 Google 一般區間便宜", within: "Google 一般區間（每人）", above: "比 Google 一般區間貴" }[where];
    const mark = el("span");
    mark.style.left = pct + "%";
    return el("div", { class: "range " + where, role: "img",
                       "aria-label": `Google 一般區間每人 ${FT.fmtPrice(r.lo)} 到 ${FT.fmtPrice(r.hi)}，目前 ${FT.fmtPrice(v.cheapestPP)}` },
      el("div", { class: "track" }, mark),
      el("div", { class: "ends" }, el("span", { text: FT.fmtNum(r.lo) }), el("span", { class: "where", text: words }),
        el("span", { text: FT.fmtNum(r.hi) })));
  }

  function renderSummary() {
    const v = currentQuery();
    const box = $("summary");
    if (v.noNonstop) {
      box.replaceChildren(el("div", { class: "muted", text: "目前最低" }), el("div", { class: "price", text: FT.NO_NONSTOP }),
        el("p", { class: "note", text: `${v.adults} 人的查詢這次沒有直飛航班。` }));
      return;
    }
    const c = v.cheapest;
    const label = el("span", { class: "muted", text: `目前最低 · ${c.airline} ${c.flight_number}` });
    if (!S.sum.basisOk) {
      box.replaceChildren(label, el("div", { class: "price", text: FT.fmtPrice(c.price_raw) }),
        el("p", { class: "note", text: `原始價格，${FT.BASIS_UNCONFIRMED}。` }));
      return;
    }
    const ref = refOf(v);
    box.replaceChildren(...[
      el("div", { class: "row" }, label, el("span", { class: "muted", text: refLabel(ref) })),
      el("div", { class: "row" },
        el("div", { class: "price" }, FT.fmtPrice(v.cheapestPP), el("span", { class: "per", text: " /人" })),
        deltaOf(c, v.cheapestPP, ref && ref.all)),
      v.adults > 1 ? el("p", { class: "total" }, `${v.adults} 人共 `, el("b", { text: FT.fmtPrice(v.cheapestTotal) })) : null,
      rangeBar(v),
    ].filter(Boolean));
  }

  // -- charts (plain SVG, no chart library) ---------------------------------------------

  /**
   * ts: ms per point; lines: [{key, cls, values, suspect}]; gaps: ms of "no nonstop" fetches;
   * marks: [{line, i, text, cls, below}] labelled points; sparse: over FT.DOT_LIMIT points draw only
   * suspect, latest and lone dots (trend chart).
   * Returns {xs, width, move(i)} (move puts the cursor on point i), or null when there is nothing to draw.
   */
  function drawChart(box, { ts, lines, gaps, marks, sparse, height }) {
    const width = Math.max(240, Math.floor(box.clientWidth || 320));
    const L = FT.chartLayout({ ts, lines, width, height });
    if (!L) { box.replaceChildren(); return null; }
    const root = svg("svg", { viewBox: `0 0 ${width} ${height}`, width, height, "aria-hidden": "true" });
    const P = L.pad;
    for (const t of L.yTicks) {
      root.append(svg("line", { class: "grid", x1: P.left, x2: width - P.right, y1: t.y, y2: t.y }));
      root.append(svg("text", { class: "tick", x: P.left - 6, y: t.y + 4, "text-anchor": "end" }, t.label));
    }
    L.xTicks.forEach((t, k) => {
      const anchor = L.xTicks.length === 1 ? "middle" : k === 0 ? "start" : k === L.xTicks.length - 1 ? "end" : "middle";
      root.append(svg("text", { class: "tick", x: t.x, y: height - 8, "text-anchor": anchor }, t.label));
    });
    for (const t of gaps || []) {
      const x = Math.round(L.x(t) * 10) / 10;
      root.append(svg("line", { class: "gapline", x1: x, x2: x, y1: P.top, y2: P.top + L.plotH }));
      root.append(svg("text", { class: "gapmark", x, y: P.top + L.plotH - 4, "text-anchor": "middle" }, "×"));
    }
    const cursor = svg("line", { class: "cursor", y1: P.top, y2: P.top + L.plotH });
    root.append(cursor);
    L.lines.forEach((line, li) => {
      const cls = lines[li].cls;
      for (const path of line.paths) {
        root.append(svg("polyline", { class: "line " + cls, points: path.map((p) => p.join(",")).join(" ") }));
      }
      for (const d of sparse ? FT.visibleDots(line.dots, lines[li].values, ts.length) : line.dots) {
        root.append(svg("circle", { class: "dot " + cls + (d.suspect ? " suspect" : ""), cx: d.x, cy: d.y,
                                    r: d.suspect ? 5.5 : (lines[li].dotR || 3) }));
      }
    });
    for (const m of marks || []) {
      const d = L.lines[m.line].dots.find((x) => x.i === m.i);
      if (!d) continue;
      const anchor = d.x < width * 0.25 ? "start" : d.x > width * 0.75 ? "end" : "middle";
      root.append(svg("circle", { class: "mark " + m.cls, cx: d.x, cy: d.y, r: 4.5 }));
      root.append(svg("text", { class: "marktext " + m.cls, x: d.x, y: m.below ? d.y + 17 : d.y - 8, "text-anchor": anchor }, m.text));
    }
    const heads = lines.map((l) => svg("circle", { class: "dot " + l.cls, r: 4.5 }));
    root.append(...heads);
    box.replaceChildren(root);
    return {
      xs: L.xs, width,
      move(i) {
        cursor.setAttribute("x1", L.xs[i]);
        cursor.setAttribute("x2", L.xs[i]);
        heads.forEach((h, li) => {
          const d = L.lines[li].dots.find((x) => x.i === i);
          h.style.display = d ? "" : "none";
          if (d) { h.setAttribute("cx", d.x); h.setAttribute("cy", d.y); }
        });
      },
    };
  }

  // -- reading a chart: tap, drag sideways, mouse or arrow keys ------------------------------

  const picks = new Map();  // chart box -> {chart, read, count, i}

  /** read(i) shows point i in words and returns the same words; chart null = nothing drawn */
  function readable(box, label, chart, read, count) {
    const old = picks.get(box);
    if (!chart) {
      picks.delete(box);
      for (const a of ["role", "tabindex", "aria-label", "aria-valuemin", "aria-valuemax", "aria-valuenow", "aria-valuetext"]) {
        box.removeAttribute(a);
      }
      return;
    }
    picks.set(box, { chart, read, count, i: -1 });
    const attrs = { role: "slider", tabindex: 0, "aria-label": label, "aria-valuemin": 1, "aria-valuemax": count };
    for (const [k, v] of Object.entries(attrs)) box.setAttribute(k, v);
    // same fetches (other party size, rotated phone): stay on the picked one; otherwise the latest
    pick(box, old && old.count === count ? old.i : count - 1);
  }

  function pick(box, i) {
    const c = picks.get(box);
    if (!c || i < 0 || i >= c.count || i === c.i) return;
    c.i = i;
    c.chart.move(i);
    box.setAttribute("aria-valuenow", i + 1);
    box.setAttribute("aria-valuetext", c.read(i));
  }

  function bindReading(box) {
    const at = (e) => {
      const c = picks.get(box);
      if (!c) return;
      const r = box.firstElementChild.getBoundingClientRect();
      pick(box, FT.nearestIndex(c.chart.xs, ((e.clientX - r.left) * c.chart.width) / r.width));
    };
    let from = null;  // where the finger went down; an up-down drag scrolls the page (touch-action in style.css)
    box.addEventListener("pointerdown", (e) => { from = e.clientX; });
    box.addEventListener("pointermove", (e) => {
      if (e.pointerType === "mouse" || (from != null && Math.abs(e.clientX - from) > 6)) at(e);
    });
    for (const type of ["pointerup", "pointercancel", "pointerleave"]) box.addEventListener(type, () => { from = null; });
    box.addEventListener("click", at);
    box.addEventListener("keydown", (e) => {
      const c = picks.get(box);
      const to = c && { ArrowLeft: c.i - 1, ArrowDown: c.i - 1, ArrowRight: c.i + 1, ArrowUp: c.i + 1, Home: 0, End: c.count - 1 }[e.key];
      if (to == null) return;
      e.preventDefault();
      pick(box, to);
    });
  }

  /** the line above a chart: time, then the values with the colour of their line */
  function readout(box, when, items) {
    box.replaceChildren(el("span", { class: "when", text: when }), ...items.map(([key, text]) =>
      el("span", null, key ? el("span", { class: "key " + key, "aria-hidden": "true" }) : null, text)));
    return [when, ...items.map((x) => x[1])].join("，");
  }

  // -- trend ------------------------------------------------------------------------

  function renderTrend() {
    const v = currentQuery();
    const box = $("chart"), note = $("chart-note"), read = $("trend-read"), legend = $("legend");
    const nothing = (text) => {
      box.replaceChildren();
      read.replaceChildren();
      legend.replaceChildren();
      readable(box, "", null);
      note.textContent = text;
    };
    if (!S.sum.basisOk) return nothing(FT.BASIS_UNCONFIRMED + "，無法畫每人價。");
    if (!S.rows) return nothing("讀不到走勢資料（observations.csv）。");
    const series = FT.chartSeries(S.rows, v.queryId);
    if (!series.length) return nothing("還沒有走勢資料。");
    const ts = series.map((p) => p.t);
    const chart = drawChart(box, {
      ts,
      lines: [
        { key: "all", cls: "l-all", values: series.map((p) => p.all), suspect: series.map((p) => p.allSuspect) },
        { key: "jx", cls: "l-jx", values: series.map((p) => p.jx), suspect: series.map((p) => p.jxSuspect) },
      ],
      gaps: series.filter((p) => p.noNonstop).map((p) => p.t),
      sparse: true,
      height: 200,
    });
    if (!chart) nothing("");
    const price = (n, suspect) => (n == null ? "—" : FT.fmtNum(n) + (suspect ? "（待確認）" : ""));
    readable(box, `${v.adults} 人的每人來回價走勢，選一次查價`, chart, (i) => {
      const p = series[i];
      return readout(read, FT.fmtShort(p.t), p.noNonstop ? [[null, FT.NO_NONSTOP]]
        : [["k-all", "最低 " + price(p.all, p.allSuspect)], ["k-jx", "星宇 " + price(p.jx, p.jxSuspect)]]);
    }, series.length);

    // the legend only explains what is on the chart; the two lines are named in the line above it
    const gaps = series.filter((p) => p.noNonstop).length;
    legend.replaceChildren(...[
      series.some((p) => p.allSuspect || p.jxSuspect)
        ? el("li", null, el("span", { class: "key k-suspect", "aria-hidden": "true" }), "變動超過 40%，待確認") : null,
      gaps && chart ? el("li", null, el("span", { class: "key k-gap", "aria-hidden": "true", text: "×" }), "查無直飛（斷線）") : null,
    ].filter(Boolean));

    const parts = [];
    if (!chart) parts.push("這段期間都" + FT.NO_NONSTOP + "，沒有價格可畫。");
    parts.push(`共 ${series.length} 次紀錄（${FT.fmtMD(ts[0])} 起）。`);
    if (gaps) parts.push(`其中 ${gaps} 次${FT.NO_NONSTOP}。`);
    const noJx = series.filter((p) => !p.noNonstop && p.all != null && p.jx == null).length;
    if (noJx) parts.push(`${noJx} 次沒有星宇，星宇線斷開。`);
    if (chart && series.length > 1) parts.push("點圖或左右滑，可看每次的價格。");
    note.textContent = parts.join("");
  }

  // -- flight list --------------------------------------------------------------------

  function renderFlights() {
    const v = currentQuery();
    const { one, group, basis, basisOk } = S.sum;
    const list = $("flights");
    const ref = refOf(v);
    $("flights-ref").textContent = refLabel(ref);
    $("flights-note").textContent = v.noNonstop ? "" : "依價格由低到高。時間是當地時間。";
    if (v.noNonstop) return list.replaceChildren(el("li", { class: "empty", text: FT.NO_NONSTOP }));
    const items = v.flights.map((f) => {
      const pp = FT.perPerson(f, v.adults, basis);
      const split = v === group ? FT.splitPrice(f, group, one, basis) : null;
      const total = basisOk && v.adults > 1 ? `${v.adults} 人 ${FT.fmtNum(FT.totalPrice(f, v.adults, basis))}` : null;
      // .row wraps: with a narrow screen or large type the right part goes to a line of its own
      return el("li", null,
        el("div", { class: "row" },
          el("div", { class: "fl-name" }, f.airline, " ", el("span", { class: "fno", text: f.flight_number })),
          el("div", { class: "fl-pp" }, basisOk ? [FT.fmtNum(pp), el("span", { class: "per", text: " /人" })] : FT.fmtPrice(f.price_raw))),
        el("div", { class: "row fl-more" },
          el("div", null, el("span", { text: FT.fmtFlightTime(f.depart_at, f.arrive_at) + (total ? " ·" : "") }),
            total ? [" ", el("span", { text: total })] : null),
          el("div", { class: "fl-delta" }, basisOk ? deltaOf(f, pp, ref && ref.flights[f.flight_number]) : FT.BASIS_UNCONFIRMED)),
        split == null ? null : el("div", { class: "fl-hint", text: `1 人查只要 ${FT.fmtNum(split)}，拆開訂可能較省` }));
    });
    if (!v.jx) items.push(el("li", { class: "empty", text: FT.NO_JX }));
    list.replaceChildren(...items);
  }

  // -- Google price history --------------------------------------------------------------

  const LEVEL = { low: "偏低", typical: "一般", high: "偏高" };

  function renderGoogle() {
    const v = currentQuery();
    const h = FT.pickHistory(S.insights, [v, S.sum.one, S.sum.group], S.sum.basis);
    $("google-panel").hidden = !h;
    const box = $("gchart");
    if (!h) { box.replaceChildren(); readable(box, "", null); return; }
    $("google-title").textContent = `Google 歷史價格（${h.view.adults} 人票價）`;
    const iMin = h.points.indexOf(h.min), iMax = h.points.indexOf(h.max);
    const chart = drawChart(box, {
      ts: h.points.map((p) => p.t),
      lines: [{ key: "google", cls: "l-google", values: h.points.map((p) => p.price), suspect: [], dotR: 1.6 }],
      marks: [{ line: 0, i: iMin, text: "最低", cls: "m-min", below: true }, { line: 0, i: iMax, text: "最高", cls: "m-max" }],
      height: 180,
    });
    readable(box, "Google 歷史價格，選一天", chart, (i) =>
      readout($("google-read"), FT.fmtMD(h.points[i].t), [["k-google", "每人 " + FT.fmtNum(h.points[i].price)]]), h.points.length);
    let text = `最低 ${FT.fmtPrice(h.min.price)}（${FT.fmtMD(h.min.t)}）、最高 ${FT.fmtPrice(h.max.price)}（${FT.fmtMD(h.max.t)}）。`;
    if (LEVEL[h.priceLevel]) text += `Google 目前評估：${LEVEL[h.priceLevel]}。`;
    $("gstats").textContent = text;
  }

  // -- start --------------------------------------------------------------------------

  const loader = FT.createLoader({ cached, network, show, fail: showError });

  /** the page is looked at again, or has stayed open: times move on, old data is fetched again */
  function comeBack() {
    if (document.visibilityState !== "visible") return;
    if (S.latest) { renderHeader(); renderBanners(); }
    loader.resume();
  }

  function init() {
    try { S.which = localStorage.getItem(STORE_KEY) === "one" ? "one" : "group"; } catch (e) { /* private mode */ }
    for (const b of [$("pick-group"), $("pick-one")]) {
      b.addEventListener("click", () => {
        S.which = b.dataset.which;
        try { localStorage.setItem(STORE_KEY, S.which); } catch (e) { /* ignore */ }
        renderAll();
      });
    }
    bindReading($("chart"));
    bindReading($("gchart"));
    let t;
    let lastW = window.innerWidth;
    window.addEventListener("resize", () => {
      if (window.innerWidth === lastW) return;
      lastW = window.innerWidth;
      clearTimeout(t);
      t = setTimeout(() => { if (S.latest) { renderTrend(); renderGoogle(); } }, 150);
    });
    document.addEventListener("visibilitychange", comeBack);
    window.addEventListener("pageshow", (e) => { if (e.persisted) comeBack(); });
    window.addEventListener("online", comeBack);
    setInterval(comeBack, 60 * 1000);
    loader.start();
  }

  // -- PWA: install the service worker (relative path: works under a sub-path) ----
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", () => {
      try {
        navigator.serviceWorker.register("sw.js").catch(() => { /* the site works without it */ });
      } catch (e) { /* e.g. blocked in private mode */ }
    });
  }

  init();
})();
