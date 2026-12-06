/* Usage — what Dana costs, from the web (Settings → Usage).
 *
 *   GET /api/usage?range=&kind=&purpose=&source=&model=     totals, per day, breakdowns, previous period
 *   GET /api/usage/events?range=&sort=&limit=&before=&…     individual calls (kept USAGE_RAW_DAYS)
 *   PUT /api/usage/budget {limit}                           the monthly budget (whoever may manage the server)
 *
 * One headline sentence ("$4.20 in the last 30 days", then "About $0.14 a day · 312 calls · 12% more than the 30
 * days before"), the range as one select, then sections of the design system (server/docs/web-design.md): Cost per
 * day (a bar chart in one colour: the bar's height is the cost; per week past 100 days), This month (the budget),
 * Where it goes (a bar list: what for / source / model / type; a row filters the whole screen by it) and Calls.
 * Server side: core/usage.py, docs/usage.md.
 *
 * Two parts: DanaUsageCore (pure: money, the headline, the bars, the chart's scale; tested by
 * tests/test_web_usage.mjs) and the controller (window.DanaUsage = {show, hide}; app-nav.js calls them on tab
 * switches).
 */
(() => {
  "use strict";

  const RANGES = [
    { id: "today", label: "Today", phrase: "today", prev: "yesterday", days: 1 },
    { id: "7d", label: "Last 7 days", phrase: "in the last 7 days", prev: "the 7 days before", days: 7 },
    { id: "30d", label: "Last 30 days", phrase: "in the last 30 days", prev: "the 30 days before", days: 30 },
    { id: "90d", label: "Last 90 days", phrase: "in the last 90 days", prev: "the 90 days before", days: 90 },
    { id: "1y", label: "Last year", phrase: "in the last year", prev: "the year before", days: 365 },
    { id: "all", label: "All time", phrase: "in all", prev: "", days: 0 },
  ];
  const TABS = [
    { id: "purpose", label: "What for" },
    { id: "source", label: "Source" },
    { id: "model", label: "Model" },
    { id: "kind", label: "Type" },
  ];
  const SOURCE_NAMES = { app: "App / web", phone: "Phone", telegram: "Telegram", whatsapp: "WhatsApp", background: "Background",
                         watch: "Watch", tablet: "Tablet", tv: "TV", mac: "Mac", desktop: "Desktop", web: "Web" };
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const WDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  /** "$4.20"; under a cent with four places; from $100 whole dollars (the headline keeps cents). */
  function money(v, hero = false) {
    v = Number(v) || 0;
    if (v === 0) return "$0.00";
    if (v < 0.01) return "$" + v.toFixed(4);
    if (v < 100 || hero) return "$" + v.toFixed(2);
    return "$" + Math.round(v).toLocaleString("en-US");
  }
  /** 1.2k, 34k, 1.5M. */
  function compact(n) {
    n = Number(n) || 0;
    if (n >= 1e6) return (n / 1e6).toFixed(n >= 1e7 ? 0 : 1) + "M";
    if (n >= 1e3) return (n / 1e3).toFixed(n >= 1e4 ? 0 : 1) + "k";
    return String(n);
  }
  const plural = (n, one, many) => `${Number(n).toLocaleString("en-US")} ${n === 1 ? one : (many || one + "s")}`;
  const sourceName = (k) => SOURCE_NAMES[k] || k || "Unknown";
  const labelOf = (dim, item) => (dim === "source" ? sourceName(item.key) : item.label);
  const rangeOf = (id) => RANGES.find((r) => r.id === id) || RANGES[2];
  /** "Tue 3 Dec" for "2026-12-03" (no time zone involved: the server's day). */
  function dayText(iso) {
    const d = new Date(String(iso) + "T12:00:00Z");
    if (isNaN(d)) return String(iso || "");
    return `${WDAYS[d.getUTCDay()]} ${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}`;
  }
  const shortDay = (iso) => { const d = new Date(String(iso) + "T12:00:00Z"); return isNaN(d) ? "" : `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}`; };

  /** The headline: {amount, phrase, line} — "$4.20" "in the last 30 days", and the supporting line (about $x a
   *  day · calls · failures · the change against the period before). */
  function headline(data, rangeId) {
    const t = (data && data.totals) || {};
    const r = rangeOf(rangeId);
    const days = r.days || ((data && data.by_day) || []).length || 0;
    const bits = [];
    if (days > 1 && t.cost > 0) bits.push(`About ${money(t.cost / days)} a day`);
    bits.push(plural(t.calls || 0, "call"));
    if (t.failures) bits.push(`${Number(t.failures).toLocaleString("en-US")} didn't work`);
    const prev = data && data.previous;
    if (r.prev && prev && prev.cost > 0) {
      const pct = Math.round(((t.cost - prev.cost) / prev.cost) * 100);
      bits.push(pct === 0 ? `the same as ${r.prev}` : `${Math.abs(pct)}% ${pct > 0 ? "more" : "less"} than ${r.prev}`);
    }
    return { amount: money(t.cost, true), phrase: r.phrase, line: bits.join(" · ") };
  }

  /** Per-day bars; past 100 days summed per week so bars stay readable. */
  function barsFor(days) {
    days = days || [];
    if (days.length <= 100) return days.map((d) => ({ from: d.day, to: d.day, cost: d.cost || 0, calls: d.calls || 0 }));
    const out = [];
    for (let i = 0; i < days.length; i += 7) {
      const chunk = days.slice(i, i + 7);
      out.push({ from: chunk[0].day, to: chunk[chunk.length - 1].day, cost: chunk.reduce((a, c) => a + (c.cost || 0), 0),
                 calls: chunk.reduce((a, c) => a + (c.calls || 0), 0) });
    }
    return out;
  }

  /** The axis's top: 1, 2 or 5 times a power of ten at or above the largest value. */
  function niceMax(v) {
    if (!(v > 0)) return 1;
    const p = Math.pow(10, Math.floor(Math.log10(v)));
    const n = v / p;
    return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * p;
  }

  /** The chart's geometry for a width: the bars ({x, y, w, h}, a 2 px gap between neighbours, the height is the
   *  value), the y ticks (0, half, top) and which bars carry a date under them (about seven). */
  function chartGeometry(bars, width, height) {
    const W = Math.max(240, width || 640), H = height || 200, L = 48, R = 4, T = 10, B = 26;
    const max = niceMax(Math.max(0, ...bars.map((b) => b.cost)));
    const plotW = W - L - R, plotH = H - T - B;
    const slot = bars.length ? plotW / bars.length : plotW;
    const bw = Math.max(1, Math.min(32, slot - 2));
    const y = (v) => T + plotH - (v / max) * plotH;
    const every = Math.max(1, Math.ceil(bars.length / 7));
    return {
      W, H, L, R, T, B, max, plotW, plotH, slot,
      ticks: [0, 0.5, 1].map((f) => ({ value: max * f, y: y(max * f) })),
      bars: bars.map((b, i) => {
        const h = b.cost > 0 ? Math.max(2, (b.cost / max) * plotH) : 0;
        return { i, x: L + i * slot + (slot - bw) / 2, w: bw, h, y: T + plotH - h, labelled: i % every === 0 };
      }),
    };
  }

  /** The tallest bar in words: "Most on Tue 3 Dec: $0.80" ("" when nothing cost anything). */
  function peakText(bars, weekly) {
    let best = null;
    for (const b of bars || []) if (b.cost > 0 && (!best || b.cost > best.cost)) best = b;
    if (!best) return "";
    return `Most ${weekly ? `in the week of ${dayText(best.from)}` : `on ${dayText(best.from)}`}: ${money(best.cost)}`;
  }

  /** A breakdown's rows: {key, name, cost, share (%), width (% of the largest, the bar's length), line}. */
  function breakdownRows(data, dim) {
    const items = ((data && data.breakdown) || {})[dim] || [];
    const max = Math.max(0, ...items.map((i) => i.cost || 0));
    const total = (data && data.totals && data.totals.cost) || 0;
    return items.map((i) => {
      const bits = [plural(i.calls || 0, "call"), `${compact(i.input_tokens)} in · ${compact(i.output_tokens)} out`];
      if (i.failures) bits.push(`${i.failures} didn't work`);
      if (i.unpriced) bits.push(`${i.unpriced} without a price`);
      return { key: i.key, name: labelOf(dim, i), cost: i.cost || 0, share: total > 0 ? Math.round(((i.cost || 0) / total) * 100) : 0,
               width: max > 0 ? Math.max((i.cost || 0) > 0 ? 1 : 0, ((i.cost || 0) / max) * 100) : 0, line: bits.join(" · ") };
    });
  }

  const core = { RANGES, money, compact, dayText, headline, barsFor, niceMax, chartGeometry, peakText, breakdownRows, sourceName };
  (typeof window !== "undefined" ? window : globalThis).DanaUsageCore = core;
  if (typeof document === "undefined") return;

  // ---------- controller ----------
  const PAGE = 30;
  const store = (k, v) => { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (_) { return null; } };
  const S = { range: store("usg.range") || "30d", tab: store("usg.tab") || "purpose", sort: "recent", filters: {},
              data: null, events: [], next: null, visible: false, loading: false, error: "",
              budgetEditing: false, budgetSaving: false, budgetError: "" };
  if (!RANGES.some((r) => r.id === S.range)) S.range = "30d";
  let timer = null;
  let seq = 0;
  const icons = () => { try { window.lucide?.createIcons(); } catch (_) { /* ignore */ } };
  const $ = (id) => document.getElementById(id);
  function fmtWhen(ts) {
    const d = new Date(ts * 1000);
    const time = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
    return d.toDateString() === new Date().toDateString() ? time : `${d.getDate()} ${MONTHS[d.getMonth()]} ${time}`;
  }
  const ms = (v) => (v >= 1000 ? (v / 1000).toFixed(1) + " s" : v + " ms");

  async function api(path, init) {
    const r = await fetch(path, init);
    let data = null;
    try { data = await r.json(); } catch (_) { /* empty */ }
    if (!r.ok) throw new Error((data && data.error) || `HTTP ${r.status}`);
    return data;
  }
  const query = (extra = {}) => new URLSearchParams({ range: S.range, ...S.filters, ...extra });

  async function load({ more = false } = {}) {
    const mine = ++seq;
    S.loading = !more;
    if (!more) { S.error = ""; if (!S.data) renderHero(); }
    try {
      if (more) {
        const page = await api(`/api/usage/events?${query({ sort: S.sort, limit: PAGE, before: S.next })}`);
        S.events = S.events.concat(page.events);
        S.next = page.next;
      } else {
        const [data, page] = await Promise.all([
          api(`/api/usage?${query()}`),
          api(`/api/usage/events?${query({ sort: S.sort, limit: PAGE })}`),
        ]);
        if (mine !== seq) return;
        S.data = data; S.events = page.events; S.next = page.next;
      }
    } catch (e) {
      if (mine !== seq) return;
      S.error = e.message;
    }
    S.loading = false;
    render();
  }

  function setFilter(dim, key) {
    if (S.filters[dim] === key) delete S.filters[dim]; else S.filters[dim] = key;
    load();
  }

  function render() {
    const sel = $("usg-range");
    if (sel && sel.value !== S.range) sel.value = S.range;
    renderHero();
    renderBudget();
    renderChart();
    renderBreakdown();
    renderEvents();
    icons();
  }

  function renderHero() {
    const el = $("usg-hero");
    if (S.error && !S.data) { el.innerHTML = `<p class="dn-empty">Couldn't load usage: ${esc(S.error)}</p>`; return; }
    const d = S.data;
    if (!d) { el.innerHTML = `<div class="usg-skel dn-shimmer"></div>`; return; }
    const h = headline(d, S.range);
    const filters = Object.entries(S.filters).map(([dim, key]) => {
      const item = (d.breakdown[dim] || []).find((i) => i.key === key);
      const name = dim === "source" ? sourceName(key) : (item ? item.label : key || "Unknown");
      return `<button type="button" class="chip active usg-filter" data-clear="${esc(dim)}" aria-label="Remove the filter ${esc(name)}" title="Remove the filter">${esc(name)} <i data-lucide="x"></i></button>`;
    }).join("");
    const t = d.totals;
    const unpriced = t.unpriced
      ? `<p class="usg-note"><i data-lucide="info"></i><span>${plural(t.unpriced, "call")} ha${t.unpriced === 1 ? "s" : "ve"} no known price, so ${t.unpriced === 1 ? "it isn't" : "they aren't"} in the total (LiteLLM has no price for that model).</span></p>` : "";
    el.innerHTML = `
      <h2 class="usg-headline"><span class="usg-amount">${esc(h.amount)}</span> ${esc(h.phrase)}${Object.keys(S.filters).length ? ", filtered" : ""}</h2>
      <p class="usg-line">${esc(h.line)}</p>
      ${filters ? `<div class="usg-filters" role="group" aria-label="Filters">${filters}</div>` : ""}
      ${unpriced}`;
  }

  const BUDGET_STATES = { ok: "On track", warn: "Nearly used", paused: "Background work paused" };

  // This month against the budget: spend, forecast, the limit and its control (admins); a member sees only a
  // paused or nearly-used budget, without amounts.
  function renderBudget(force = false) {
    const el = $("usg-budget");
    if (!force && S.budgetEditing && el.querySelector("[data-budget-form]")) return;  // keep what is being typed
    const b = S.data && S.data.budget;
    if (!b || (!b.can_edit && b.state === "ok")) { el.classList.add("hidden"); el.innerHTML = ""; return; }
    el.classList.remove("hidden");
    const resets = b.resets ? `${new Date(b.resets + "T12:00:00Z").getUTCDate()} ${MONTHS[new Date(b.resets + "T12:00:00Z").getUTCMonth()]}` : "";
    const head = `<div class="dn-section-head"><h2 class="dn-section-title">This month</h2>${b.limit || !b.can_edit ? `<span class="dn-section-meta${b.state === "ok" ? "" : " warm"}">${BUDGET_STATES[b.state] || ""}</span>` : ""}</div>`;
    if (!b.can_edit) {
      el.innerHTML = `${head}<div class="dn-group"><div class="dn-item"><span class="dn-item-lead"><i data-lucide="wallet"></i></span><div class="dn-item-text">
        <p class="usg-budget-note">${b.state === "paused"
          ? "This month's model budget is spent: background work (triage, briefs, learning, summaries) waits until the month ends. Chat and voice keep working."
          : "This month's model budget is nearly used."}</p></div></div></div>`;
      return;
    }
    const pct = b.limit ? Math.min(100, (b.spent / b.limit) * 100) : 0;
    const fpct = b.limit ? Math.min(100, (b.forecast / b.limit) * 100) : 0;
    const meter = b.limit ? `<div class="usg-meter-budget ${esc(b.state)}" role="img" aria-label="${Math.round(pct)}% of the budget used, ${Math.round(fpct)}% forecast">
        <span class="fore" style="width:${fpct}%"></span><span class="used" style="width:${pct}%"></span><i style="inset-inline-start:80%"></i></div>` : "";
    const note = b.state === "paused"
      ? `<p class="usg-budget-note warm">Background work (triage, briefs, learning, summaries) is paused until ${esc(resets)} or until you raise the budget. Chat, voice and anything you start keep working.</p>`
      : b.state === "warn" ? `<p class="usg-budget-note warm">Past 80%: at 100% background work pauses until ${esc(resets)}.</p>` : "";
    const title = b.limit ? `${money(b.spent, true)} of ${money(b.limit, true)}` : `${money(b.spent, true)} so far`;
    const sub = b.limit ? `Forecast ${money(b.forecast, true)} by the end of the month` : `Forecast ${money(b.forecast, true)} · no budget set`;
    const form = S.budgetEditing ? `<form class="dn-item usg-budget-form" data-budget-form>
          <label class="usg-budget-label" for="usg-budget-limit">Monthly budget in US dollars</label>
          <div class="usg-budget-fields">
            <input class="dn-input" id="usg-budget-limit" type="number" min="0" step="1" inputmode="decimal" name="limit" value="${S.budgetDraft !== undefined ? (S.budgetDraft ?? "") : (b.limit ?? "")}" placeholder="No budget" autofocus>
            <button class="btn-primary" type="submit"${S.budgetSaving ? " disabled" : ""}>${S.budgetSaving ? "Saving…" : "Save"}</button>
            <button class="btn-text" type="button" data-budget-cancel>Cancel</button>
          </div>
          ${S.budgetError ? `<p class="usg-bad" role="alert">${esc(S.budgetError)}</p>` : ""}</form>` : "";
    const trail = S.budgetEditing ? "" : `<div class="dn-item-trail"><button type="button" class="dn-pill small" data-budget-edit>${b.limit ? "Change" : "Set a budget"}</button>
        ${b.limit ? `<button type="button" class="dn-overflow" data-budget-more aria-haspopup="menu" aria-expanded="false" aria-label="More for the budget" title="More"><i data-lucide="more-horizontal"></i></button>` : ""}</div>`;
    el.innerHTML = `${head}<div class="dn-group">
        <div class="dn-item usg-budget-row"><span class="dn-item-lead"><i data-lucide="wallet"></i></span>
          <div class="dn-item-text"><span class="dn-item-title usg-num">${esc(title)}</span><span class="dn-item-sub usg-num usg-wrap">${esc(sub)}</span>${meter}${note}</div>
          ${trail}</div>${form}</div>`;
  }

  async function saveBudget(limit) {
    S.budgetSaving = true; S.budgetError = ""; S.budgetDraft = limit; renderBudget(true);
    try {
      const b = await api("/api/usage/budget", { method: "PUT", credentials: "same-origin",
        headers: { "Content-Type": "application/json" }, body: JSON.stringify({ limit }) });
      if (S.data) S.data.budget = b;
      S.budgetEditing = false;
      S.budgetDraft = undefined;
    } catch (e) {
      S.budgetError = e.message;
    }
    S.budgetSaving = false;
    renderBudget(true);
    icons();
  }

  function renderChart() {
    const el = $("usg-chart");
    const d = S.data;
    if (!d) { el.innerHTML = ""; return; }
    const bars = barsFor(d.by_day);
    const weekly = d.by_day.length > 100;
    const unit = weekly ? "week" : "day";
    const head = `<div class="dn-section-head"><h2 class="dn-section-title">Cost per ${unit}</h2><span class="dn-section-meta">${esc(peakText(bars, weekly))}</span></div>`;
    if (!bars.length || !bars.some((b) => b.cost > 0 || b.calls > 0)) {
      el.innerHTML = `${head}<p class="dn-empty">Nothing recorded in this range yet.</p>`;
      return;
    }
    const box = el.querySelector(".usg-chart-box");
    const width = Math.round((box ? box.clientWidth : el.clientWidth) - 32) || 640;
    const g = chartGeometry(bars, width, 200);
    const grid = g.ticks.map((t) => `<line class="usg-grid${t.value === 0 ? " base" : ""}" x1="${g.L}" x2="${g.W - g.R}" y1="${t.y}" y2="${t.y}"/>`
      + `<text class="usg-axis" x="${g.L - 8}" y="${t.y + 4}" text-anchor="end">${money(t.value)}</text>`).join("");
    const marks = g.bars.map((b) => {
      const r = Math.min(4, b.w / 2, b.h), base = b.y + b.h, top = b.y, x = b.x, w = b.w;
      const bar = b.h > 0 ? `<path class="usg-bar" data-bar="${b.i}" d="M${x},${base} V${top + r} Q${x},${top} ${x + r},${top} H${x + w - r} Q${x + w},${top} ${x + w},${top + r} V${base} Z"/>` : "";
      const hit = `<rect class="usg-hit" x="${g.L + b.i * g.slot}" y="${g.T}" width="${g.slot}" height="${g.plotH + g.B}" data-i="${b.i}"/>`;
      const label = b.labelled ? `<text class="usg-axis" x="${x + w / 2}" y="${g.H - 6}" text-anchor="middle">${esc(shortDay(bars[b.i].from))}</text>` : "";
      return bar + hit + label;
    }).join("");
    const table = `<table class="nav-sr-only"><caption>Cost per ${unit}</caption><tr><th>${weekly ? "Week of" : "Day"}</th><th>Cost</th><th>Calls</th></tr>${
      bars.map((b) => `<tr><td>${esc(dayText(b.from))}</td><td>${money(b.cost)}</td><td>${b.calls}</td></tr>`).join("")}</table>`;
    el.innerHTML = `${head}
      <div class="dn-group"><div class="usg-chart-box">
        <svg viewBox="0 0 ${g.W} ${g.H}" width="${g.W}" height="${g.H}" aria-hidden="true">${grid}${marks}</svg>
        <div class="usg-tip hidden" id="usg-tip" role="presentation"></div>${table}
      </div></div>`;
    const wrap = el.querySelector(".usg-chart-box");
    const tip = $("usg-tip");
    const clear = () => { tip.classList.add("hidden"); el.querySelectorAll(".usg-bar.on").forEach((n) => n.classList.remove("on")); wrap.classList.remove("hovering"); };
    wrap.addEventListener("pointermove", (ev) => {
      const hit = ev.target.closest(".usg-hit");
      el.querySelectorAll(".usg-bar.on").forEach((n) => n.classList.remove("on"));
      if (!hit) { clear(); return; }
      const i = +hit.dataset.i, b = bars[i];
      el.querySelector(`[data-bar="${i}"]`)?.classList.add("on");
      wrap.classList.add("hovering");
      tip.innerHTML = `<strong>${weekly ? `${esc(dayText(b.from))} – ${esc(dayText(b.to))}` : esc(dayText(b.from))}</strong><span>${money(b.cost)} · ${plural(b.calls, "call")}</span>`;
      tip.classList.remove("hidden");
      const rect = wrap.getBoundingClientRect();
      const px = g.bars[i].x + g.bars[i].w / 2;
      tip.style.left = Math.min(Math.max(px, tip.offsetWidth / 2 + 4), rect.width - tip.offsetWidth / 2 - 4) + "px";
      tip.style.top = Math.max(0, g.bars[i].y - 8) + "px";
    });
    wrap.addEventListener("pointerleave", clear);
  }

  function renderBreakdown() {
    const el = $("usg-breakdown");
    const d = S.data;
    if (!d) { el.innerHTML = ""; return; }
    const seg = `<div class="dn-seg usg-seg" role="group" aria-label="Group by">${TABS.map((t) =>
      `<button type="button" class="dn-seg-btn" data-tab="${t.id}" aria-pressed="${t.id === S.tab}">${t.label}</button>`).join("")}</div>`;
    const rows = breakdownRows(d, S.tab).map((r) => {
      const on = S.filters[S.tab] === r.key;
      return `<button type="button" class="dn-item usg-row${on ? " selected" : ""}" data-pick="${esc(r.key)}" aria-pressed="${on}" title="${on ? "Remove the filter" : "Show only this"}">
        <span class="dn-item-text">
          <span class="usg-row-top"><span class="dn-item-title usg-row-name" dir="auto">${esc(r.name)}</span><span class="usg-row-cost usg-num">${money(r.cost)}<em>${r.share}%</em></span></span>
          <span class="usg-track" aria-hidden="true"><span style="width:${r.width}%"></span></span>
          <span class="dn-item-sub usg-num">${esc(r.line)}</span>
        </span></button>`;
    }).join("");
    el.innerHTML = `<div class="dn-section-head usg-head-seg"><h2 class="dn-section-title">Where it goes</h2>${seg}</div>
      ${rows ? `<div class="dn-group">${rows}</div>` : `<p class="dn-empty">Nothing here.</p>`}`;
  }

  function refLink(ref) {
    if (!ref) return "";
    const kind = ref.slice(0, ref.indexOf(":"));
    const label = kind === "session" ? "Open the chat" : kind === "call" ? "Open the call" : kind === "person" ? "Open the person" : "";
    return label ? `<button type="button" class="btn-text usg-ref" data-ref="${esc(ref)}">${label}</button>` : "";
  }

  function renderEvents() {
    const el = $("usg-events");
    if (!S.data) { el.innerHTML = ""; return; }
    const raw = S.data.raw_days;
    const rows = S.events.map((e) => {
      const tokens = e.kind === "decision" ? `~${compact(e.input_tokens)} in` : e.kind === "transcribe" && !e.input_tokens ? "" : `${compact(e.input_tokens)} in · ${compact(e.output_tokens)} out`;
      const cost = !e.ok ? `<span class="usg-bad">Didn't work</span>` : e.cost == null ? `<span class="usg-nop" title="No known price for this model">No price</span>` : money(e.cost);
      const meta = [fmtWhen(e.ts), sourceName(e.source), e.model, tokens, ms(e.ms)].filter(Boolean).map((m) => `<bdi>${esc(m)}</bdi>`).join(" · ");
      return `<div class="dn-item usg-event${e.ok ? "" : " fail"}">
        <div class="dn-item-text">
          <span class="dn-item-title">${esc(e.purpose_label)}</span>
          <span class="dn-item-sub usg-num usg-wrap">${meta}</span>
          ${!e.ok && e.error ? `<span class="usg-event-err" dir="auto">${esc(e.error)}</span>` : ""}
          ${refLink(e.ref)}
        </div>
        <div class="dn-item-trail usg-event-cost usg-num">${cost}</div></div>`;
    }).join("");
    const seg = `<div class="dn-seg usg-seg" role="group" aria-label="Order">
        <button type="button" class="dn-seg-btn" data-sort="recent" aria-pressed="${S.sort === "recent"}">Recent</button>
        <button type="button" class="dn-seg-btn" data-sort="cost" aria-pressed="${S.sort === "cost"}">Most expensive</button></div>`;
    el.innerHTML = `<div class="dn-section-head usg-head-seg"><h2 class="dn-section-title">Calls</h2>${seg}</div>
      ${rows ? `<div class="dn-group">${rows}</div>` : `<p class="dn-empty">No calls in this range.</p>`}
      ${S.next ? `<button type="button" class="btn-text usg-more" data-more>Show more</button>` : ""}
      <p class="dn-support usg-foot">Each call is kept for ${raw} days; the daily totals are kept for good.</p>`;
  }

  function openRef(ref) {
    const i = ref.indexOf(":");
    const kind = ref.slice(0, i), id = ref.slice(i + 1);
    if (kind === "session") window.danaOpenSession?.(id);
    else if (kind === "call") window.danaSwitchTab?.("calls", id);
    else if (kind === "person") window.danaSwitchTab?.("people", id);
  }

  function wire() {
    const root = $("panel-usage");
    root.addEventListener("click", (ev) => {
      const t = ev.target;
      let n;
      if ((n = t.closest("[data-tab]"))) { S.tab = n.dataset.tab; store("usg.tab", S.tab); renderBreakdown(); }
      else if ((n = t.closest("[data-pick]"))) setFilter(S.tab, n.dataset.pick);
      else if ((n = t.closest("[data-clear]"))) { delete S.filters[n.dataset.clear]; load(); }
      else if ((n = t.closest("[data-sort]"))) { S.sort = n.dataset.sort; load(); }
      else if (t.closest("[data-more]")) load({ more: true });
      else if ((n = t.closest("[data-ref]"))) openRef(n.dataset.ref);
      else if (t.closest("[data-budget-edit]")) { S.budgetEditing = true; S.budgetError = ""; renderBudget(true); icons(); }
      else if (t.closest("[data-budget-cancel]")) { S.budgetEditing = false; S.budgetDraft = undefined; renderBudget(true); icons(); }
      else if ((n = t.closest("[data-budget-more]"))) {
        window.Dana?.menu(n, [{ label: "Remove the budget", icon: "trash-2", danger: true, onSelect: () => saveBudget(null) }], { label: "More for the budget" });
      }
    });
    root.addEventListener("submit", (ev) => {
      const form = ev.target.closest("[data-budget-form]");
      if (!form) return;
      ev.preventDefault();
      const raw = form.elements.limit.value.trim();
      saveBudget(raw === "" ? null : Number(raw));
    });
    const sel = $("usg-range");
    if (sel) {
      sel.innerHTML = RANGES.map((r) => `<option value="${r.id}">${r.label}</option>`).join("");
      sel.value = S.range;
      sel.addEventListener("change", () => { S.range = sel.value; store("usg.range", S.range); load(); });
    }
    $("usg-refresh")?.addEventListener("click", () => load());
    let resizeTimer = null;
    window.addEventListener("resize", () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(() => { if (S.visible) renderChart(); }, 150); });
  }

  let wired = false;
  window.DanaUsage = {
    show() {
      if (!wired && $("panel-usage")) { wire(); wired = true; }
      S.visible = true;
      load();
      clearInterval(timer);
      timer = setInterval(() => { if (S.visible && !document.hidden) load(); }, 60000);
    },
    hide() { S.visible = false; clearInterval(timer); },
  };
  if (location.hash === "#usage") setTimeout(() => window.danaSwitchTab?.("usage"), 0);
})();
