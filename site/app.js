/* Front page (browser only). Every outside text goes in with textContent or
 * text nodes; this file never uses innerHTML (AGENTS.md, T011). */
(function () {
  "use strict";
  const DATA = "data/";
  const SVG_NS = "http://www.w3.org/2000/svg";
  const STORE_KEY = "fpt.which";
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

  function showError(msg) {
    const box = $("status");
    box.hidden = false;
    box.className = "status error";
    box.textContent = msg;
  }

  function banner(id, cls, text) {
    let b = document.getElementById(id);
    if (!b) {
      b = el("p", { id, class: "banner " + cls, role: "status" });
      $("banners").append(b);
    }
    b.textContent = text;
  }

  // -- data loading: network first; the service worker answers from its cache
  //    after 4 seconds or when offline and marks the answer (sw-lib.js) ----------

  const stale = { reason: null, cachedAt: null, dataAt: null };

  function noteStale(r) {
    const reason = r.headers.get("x-fpt-stale");
    if (!reason) return;
    if (!stale.reason || reason === "offline") stale.reason = reason;
    const at = Date.parse(r.headers.get("x-fpt-cached-at") || "");
    if (isFinite(at) && (stale.cachedAt == null || at < stale.cachedAt)) stale.cachedAt = at;
    renderOffline();
  }

  function renderOffline() {
    if (stale.reason) banner("offline", "offline", FT.staleNotice(stale.reason, stale.dataAt, stale.cachedAt));
  }

  async function load(path) {
    const r = await fetch(DATA + path, { cache: "no-cache" });
    if (!r.ok) throw new Error(path + "：HTTP " + r.status);
    noteStale(r);
    return r;
  }

  // -- charts (plain SVG, no chart library) ---------------------------------------------

  /**
   * ts: ms per point; lines: [{key, cls, values, suspect}]; gaps: ms of "no nonstop" fetches;
   * marks: [{line, i, text, cls}] labelled points; sparse: over FT.DOT_LIMIT points draw only
   * suspect, latest and lone dots (trend chart).
   */
  function drawChart(box, { ts, lines, gaps, marks, label, sparse }) {
    const width = Math.max(240, Math.floor(box.clientWidth || 320));
    const height = 220;
    const L = FT.chartLayout({ ts, lines, width, height });
    if (!L) { box.replaceChildren(); return false; }
    const root = svg("svg", { viewBox: `0 0 ${width} ${height}`, width, height, role: "img", "aria-label": label });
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
      const g = svg("text", { class: "gapmark", x, y: P.top + L.plotH - 4, "text-anchor": "middle" }, "×");
      g.append(svg("title", null, FT.fmtTW(t) + " " + FT.NO_NONSTOP));
      root.append(g);
    }
    L.lines.forEach((line, li) => {
      const cls = lines[li].cls;
      for (const path of line.paths) {
        root.append(svg("polyline", { class: "line " + cls, points: path.map((p) => p.join(",")).join(" ") }));
      }
      const dots = sparse ? FT.visibleDots(line.dots, lines[li].values, ts.length) : line.dots;
      for (const d of dots) {
        const c = svg("circle", { class: "dot " + cls + (d.suspect ? " suspect" : ""), cx: d.x, cy: d.y,
                                  r: d.suspect ? 5.5 : (lines[li].dotR || 3) });
        c.append(svg("title", null, FT.fmtTW(ts[d.i]) + " " + FT.fmtPrice(d.v) + (d.suspect ? "（變動超過 40%，待確認）" : "")));
        root.append(c);
      }
    });
    for (const m of marks || []) {
      const d = L.lines[m.line].dots.find((x) => x.i === m.i);
      if (!d) continue;
      const above = d.y > P.top + 22;
      const anchor = d.x < width * 0.25 ? "start" : d.x > width * 0.75 ? "end" : "middle";
      root.append(svg("circle", { class: "mark " + m.cls, cx: d.x, cy: d.y, r: 4.5 }));
      root.append(svg("text", { class: "marktext " + m.cls, x: d.x, y: above ? d.y - 9 : d.y + 18,
                                "text-anchor": anchor }, m.text));
    }
    box.replaceChildren(root);
    return true;
  }

  // -- page state ---------------------------------------------------------------

  const S = { latest: null, rows: null, insights: null, route: null, sum: null, which: "one" };

  function currentQuery() {
    const v = S.which === "group" ? S.sum.group : S.sum.one;
    return v || S.sum.one || S.sum.group;
  }

  function priceLine(v) {
    return v.cheapest ? `${v.cheapest.airline} ${v.cheapest.flight_number} · 去程 ${FT.fmtLocal(v.cheapest.depart_at)} 起飛` : "";
  }

  function suspectBadge(flight) {
    return flight && flight.suspect ? el("span", { class: "badge suspect", text: "變動大，待確認" }) : null;
  }

  function card(label, value, sub, extra) {
    return el("div", { class: "card" },
      el("div", { class: "k", text: label }),
      el("div", { class: "v", text: value }),
      sub ? el("div", { class: "sub", text: sub }) : null,
      extra || null);
  }

  function renderSummary() {
    const { one, group, basisOk } = S.sum;
    const cards = [];
    // 1. cheapest per person (1-adult query)
    if (!one) cards.push(card("最低每人價", "—", "缺少 1 人查詢"));
    else if (one.noNonstop) cards.push(card("最低每人價（1 人查詢）", FT.NO_NONSTOP));
    else if (!basisOk) cards.push(card("最低每人價（1 人查詢）", FT.BASIS_UNCONFIRMED,
      "原始價格 " + FT.fmtPrice(one.cheapest.price_raw) + " · " + priceLine(one)));
    else cards.push(card("最低每人價（1 人查詢）", FT.fmtPrice(one.cheapestPP), priceLine(one), suspectBadge(one.cheapest)));
    // 2. 星宇 per person
    const jxText = (v) => (!v ? "—" : v.noNonstop ? FT.NO_NONSTOP : !v.jx ? FT.NO_JX
      : basisOk ? FT.fmtPrice(v.jxPP) : FT.BASIS_UNCONFIRMED);
    if (one) {
      const sub = [];
      if (one.jx) sub.push(one.jx.flight_number + " · 去程 " + FT.fmtLocal(one.jx.depart_at) + " 起飛");
      if (group) sub.push(group.adults + " 人查詢：" + (group.jx && basisOk ? "每人 " : "") + jxText(group));
      cards.push(card("星宇每人價（1 人查詢）", jxText(one), sub.join("；"), suspectBadge(one.jx)));
    }
    // 3. group total
    if (group) {
      const label = group.adults + " 人總價（" + group.adults + " 人查詢最低）";
      if (group.noNonstop) cards.push(card(label, FT.NO_NONSTOP));
      else if (!basisOk) cards.push(card(label, FT.fmtPrice(group.cheapest.price_raw),
        "原始價格，" + FT.BASIS_UNCONFIRMED + " · " + priceLine(group)));
      else cards.push(card(label, FT.fmtPrice(group.cheapestTotal),
        "每人 " + FT.fmtPrice(group.cheapestPP) + " · " + priceLine(group), suspectBadge(group.cheapest)));
      // 4. group vs 1-adult, per person
      const d = FT.diffText(S.sum.diff);
      cards.push(card(group.adults + " 人查詢比 1 人查詢", d || "無法比較", d ? "兩邊各自的最低每人價相比" : S.sum.diffReason));
    }
    // 5. last update
    const upd = Date.parse(S.latest.updated_at || "");
    cards.push(card("最後更新", FT.fmtTW(upd), "台灣時間"));
    $("summary").replaceChildren(...cards);
  }

  function renderChart() {
    const v = currentQuery();
    const note = $("chart-note");
    const box = $("chart");
    if (!S.sum.basisOk) { box.replaceChildren(); note.textContent = FT.BASIS_UNCONFIRMED + "，無法畫每人價。"; return; }
    if (!S.rows) { box.replaceChildren(); note.textContent = "讀不到走勢資料（observations.csv）。"; return; }
    const series = FT.chartSeries(S.rows, v.queryId);
    if (!series.length) { box.replaceChildren(); note.textContent = "還沒有走勢資料。"; return; }
    const ts = series.map((p) => p.t);
    const drawn = drawChart(box, {
      ts,
      lines: [
        { key: "all", cls: "l-all", values: series.map((p) => p.all), suspect: series.map((p) => p.allSuspect) },
        { key: "jx", cls: "l-jx", values: series.map((p) => p.jx), suspect: series.map((p) => p.jxSuspect) },
      ],
      gaps: series.filter((p) => p.noNonstop).map((p) => p.t),
      label: v.adults + " 人查詢的每人來回價走勢",
      sparse: true,
    });
    const parts = [];
    if (!drawn) parts.push("這段期間都" + FT.NO_NONSTOP + "，沒有價格可畫。");
    parts.push(`${v.adults} 人查詢，共 ${series.length} 次紀錄（${FT.fmtTW(ts[0], false)} 起）。`);
    if (series.length === 1) parts.push("目前只有一筆紀錄。");
    const gaps = series.filter((p) => p.noNonstop).length;
    if (gaps) parts.push(`其中 ${gaps} 次${FT.NO_NONSTOP}，圖上斷開。`);
    const noJx = series.filter((p) => !p.noNonstop && p.all != null && p.jx == null).length;
    if (noJx) parts.push(`${noJx} 次沒有星宇，星宇線斷開。`);
    note.textContent = parts.join("");
  }

  const LEVEL = { low: "偏低", typical: "一般", high: "偏高" };

  function renderGoogle() {
    const v = currentQuery();
    const gh = FT.googleHistory(S.insights, v.queryId);
    const panel = $("google-panel");
    if (!gh) { panel.hidden = true; $("gchart").replaceChildren(); return; }
    panel.hidden = false;
    $("google-title").textContent = `Google 歷史價格（${v.adults} 人查詢）`;
    const ts = gh.points.map((p) => p.t);
    const iMin = gh.points.indexOf(gh.min), iMax = gh.points.indexOf(gh.max);
    drawChart($("gchart"), {
      ts,
      lines: [{ key: "google", cls: "l-google", values: gh.points.map((p) => p.price), suspect: [], dotR: 1.6 }],
      marks: [{ line: 0, i: iMin, text: "最低", cls: "m-min" }, { line: 0, i: iMax, text: "最高", cls: "m-max" }],
      label: "Google 提供的歷史價格",
    });
    const parts = [`最低 ${FT.fmtPrice(gh.min.price)}（${FT.fmtTW(gh.min.t, false)}）`,
                   `最高 ${FT.fmtPrice(gh.max.price)}（${FT.fmtTW(gh.max.t, false)}）。`];
    let text = parts.join("、");
    if (gh.priceLevel && LEVEL[gh.priceLevel]) text += `Google 目前評估：${LEVEL[gh.priceLevel]}。`;
    if (v.adults > 1) text += "數值是 Google 給的原始價格，沒有換算成每人價。";
    $("gstats").textContent = text;
  }

  function renderFlights() {
    const v = currentQuery();
    const r = S.route;
    $("flights-note").textContent = `${v.adults} 人查詢，依價格由低到高。時間是各機場的當地時間：` +
      `起飛是 ${r.departure_id} 當地、抵達是 ${r.arrival_id} 當地。`;
    const list = $("flights");
    if (v.noNonstop) { list.replaceChildren(el("li", { class: "empty", text: FT.NO_NONSTOP })); return; }
    const basisOk = S.sum.basisOk;
    list.replaceChildren(...v.flights.map((f) => {
      const pp = FT.perPerson(f, v.adults, S.route.price_basis);
      const total = FT.totalPrice(f, v.adults, S.route.price_basis);
      return el("li", null,
        el("div", { class: "fl-name" },
          el("span", { class: "airline", text: f.airline }), " ",
          el("span", { class: "fno", text: f.flight_number }),
          FT.isJX(f.flight_number) ? el("span", { class: "badge jx", text: "星宇" }) : null,
          suspectBadge(f)),
        el("div", { class: "fl-pp" }, basisOk ? "每人 " + FT.fmtPrice(pp) : FT.BASIS_UNCONFIRMED),
        el("div", { class: "fl-time", text: `去程 ${FT.fmtLocal(f.depart_at)} → ${FT.fmtLocal(f.arrive_at)}` }),
        el("div", { class: "fl-total" }, basisOk ? "總價 " + FT.fmtPrice(total) : "原始 " + FT.fmtPrice(f.price_raw)));
    }));
  }

  function renderToggle() {
    const { one, group } = S.sum;
    const b1 = $("pick-one"), bg = $("pick-group");
    b1.textContent = (one ? one.adults : 1) + " 人查詢";
    bg.textContent = (group ? group.adults : "多") + " 人查詢";
    b1.disabled = !one; bg.disabled = !group;
    if (S.which === "group" && !group) S.which = "one";
    if (S.which === "one" && !one) S.which = "group";
    b1.setAttribute("aria-pressed", String(S.which === "one"));
    bg.setAttribute("aria-pressed", String(S.which === "group"));
  }

  function renderSelected() {
    renderToggle();
    renderChart();
    renderGoogle();
    renderFlights();
  }

  function renderRoute() {
    const r = S.route;
    const md = (s) => String(s || "").slice(5).replace("-", "/");
    $("route").textContent = `${r.departure_id} ⇄ ${r.arrival_id} · ${md(r.outbound_date)} 去、${md(r.return_date)} 回 · ` +
      (r.nonstop ? "只看直飛" : "含轉機");
  }

  function renderBanners() {
    const upd = Date.parse(S.latest.updated_at || "");
    stale.dataAt = isFinite(upd) ? upd : null;
    if (FT.isStale(upd, Date.now())) {
      banner("stale", "warn", "⚠ 資料超過 " + FT.STALE_HOURS + " 小時沒有更新（最後更新 " + FT.fmtTW(upd) + "，台灣時間）。" +
        "價格可能已經變了，排程查價可能出了問題。");
    }
    if (!S.sum.basisOk) banner("basis", "warn", "⚠ " + FT.BASIS_UNCONFIRMED + "：不知道價格是總價還是每人價，每人價不顯示。");
    renderOffline();
  }

  async function init() {
    try {
      S.latest = await (await load("latest.json")).json();
    } catch (e) {
      return showError("讀取資料失敗：" + e.message);
    }
    S.route = (S.latest.routes || [])[0];
    if (!S.route) return showError("資料裡沒有航線。");
    const [csv, ins] = await Promise.allSettled([load("observations.csv").then((r) => r.text()),
                                                 load("insights.json").then((r) => r.json())]);
    S.rows = csv.status === "fulfilled" ? FT.parseCsv(csv.value) : null;
    S.insights = ins.status === "fulfilled" ? ins.value : null;
    S.sum = FT.summary(S.route);
    try { S.which = localStorage.getItem(STORE_KEY) === "group" ? "group" : "one"; } catch (e) { /* private mode */ }
    renderRoute();
    renderBanners();
    renderSummary();
    renderSelected();
    for (const b of [$("pick-one"), $("pick-group")]) {
      b.addEventListener("click", () => {
        S.which = b.dataset.which;
        try { localStorage.setItem(STORE_KEY, S.which); } catch (e) { /* ignore */ }
        renderSelected();
      });
    }
    let t;
    let lastW = window.innerWidth;
    window.addEventListener("resize", () => {
      if (window.innerWidth === lastW) return;
      lastW = window.innerWidth;
      clearTimeout(t);
      t = setTimeout(() => { renderChart(); renderGoogle(); }, 150);
    });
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
