/* Money — the dashboard views of the Money tab: Overview, Where it went, Plan, Save, Investments and Meal card (docs/money.md "Money tab").
 *
 * window.DanaMoneyDash(ctx) → {overview(el), spending(el), plan(el), save(el), investments(el), meals(el), redraw()}: money.js (the
 * controller: state, loading, events, the Transactions view, sheets) makes one with its state and helpers
 * and calls a view's function to fill its container; redraw() re-measures the charts on screen (resize).
 * Rendering only: no network and no state of its own — clicks land on data attributes that money.js
 * handles (data-go, data-link-*, data-focus, data-bill, data-horizon, data-spend-mode, data-oneoff-no,
 * data-txn-go, data-merchant, data-month-bar, data-xp-drill, data-xp-up, data-xp-tx, data-inv-range, data-payday-toggle, data-flow-period, data-flow-by,
 * data-fl-go, data-fl-up, data-bills-section, data-save-open, data-afford-*, and the Save view's data-save-*). Geometry, words
 * and money formatting are DanaMoneyCore's (money-core.js, tested by test_web_money.mjs). Loaded before money.js.
 *
 *   Overview       overview?month (tiles: left until payday, forecast), insights?month, balance?days= (coming up),
 *                  pace?month (everyday pace), cashflow?end= (the typical net, for the Net tile without a payday)
 *   Spending       explore?month=&mode=&group=&category=&merchant= (the explorer: a breadcrumb, the slice's 12 months
 *                  stacked by its parts, the parts, the charges; data-xp-drill / data-xp-up / data-xp-tx), flow?period=&by=
 *                  (the Flow chart, a Sankey in SVG), trends?month (movers, big purchases), merchants?period=YYYY-MM,
 *                  cashflow?n=12&end= (month by month, in and out)
 *   Plan           bills (what you pay for), afford (on demand: the form's answer, kept by money.js),
 *                  balance?days=90|180|365 (bank balance, installment plans), recurring (regular income),
 *                  overtime (tracked money: bank + investments − card bills, month by month and ahead), choices
 *                  (what the user said about flagged charges, each with Take back: data-choice-remove), alerts
 *                  (the default money watches, each opening the Watches page); not tied to the month
 *   Save           savings (the tiles, ways to save and spending to watch in sections, each card's
 *                  evidence, math, questions, price check offers, subscription lines, steps, script,
 *                  target progress, outcome and the actions of its status); not tied to the month
 *   Investments    portfolio?days=365 (tiles, the value over 1 month / 3 months / 1 year, allocation,
 *                  holdings, activity); read-only: Dana never trades
 */
(() => {
  "use strict";

  const KIND_ICONS = { income: "arrow-down-left", fixed: "repeat", yearly: "calendar-clock", card_bill: "credit-card" };
  const KIND_WORDS = { income: "Income", fixed: "Fixed", yearly: "Yearly", card_bill: "Card bill" };
  const INSIGHT_ICONS = {
    low_point: "trending-down", mover: "trending-up", price_change: "tag", installments: "layers", unusual: "triangle-alert",
    net: "piggy-bank", first_time: "sparkle", duplicate: "copy",
  };
  const ITEM_KINDS = { fixed: "Fixed", yearly: "Yearly", installment: "Installment", everyday: "Everyday" };
  const HORIZONS = [[90, "3 months"], [180, "6 months"], [365, "12 months"]];
  const INV_RANGES = [[30, "1 month"], [90, "3 months"], [365, "1 year"]];
  const SAVE_ICONS = {
    bill: "receipt", electricity: "zap", cash: "coins", cushion: "landmark", fx: "globe", fees: "badge-percent", arnona: "building-2",
    renewal: "calendar-clock", insurance_review: "shield-check", subscriptions: "repeat", mortgage: "house", creep: "trending-up",
    spree: "shopping-cart", leak: "droplet", overlap: "copy", penalties: "gavel", late_night: "moon",
  };
  const EFFORT_ICONS = { call: "phone", app: "smartphone", online: "globe", compare: "scale", review: "list-checks" };

  window.DanaMoneyDash = (ctx) => {
    const { S, C, got, failed, esc, icon, icons, today, isCurrent, seriesCls, acctOf, catLabel } = ctx;
    let svSeq = 0;
    const $ = (id) => document.getElementById(id);
    const amt = (v, o, cls) => C.moneyHtml(v, o, cls);
    const whole = (v, o = {}) => C.moneyHtml(v, { cents: false, ...o });
    const heb = (s) => esc(C.isolateHebrew(s));
    const skelCard = (title, body = `<div class="mny-chart-skel dn-shimmer"></div>`) => `<section class="mny-card"><div class="mny-card-head"><span>${esc(title)}</span></div>${body}</section>`;
    const rowsSkel = (n) => `<div class="mny-row-skel dn-shimmer"></div>`.repeat(n);
    const monthName = (m, o = {}) => C.monthLabel(m, { short: true, year: false, ...o });
    const gridY = (g, ticks) => ticks.map((t) => `<line class="mny-grid-l${t.zero ? " zero" : ""}" x1="${g.L}" x2="${g.W - g.R}" y1="${t.y}" y2="${t.y}"/>`
      + `<text class="mny-axis" x="${g.L - 6}" y="${t.y + 3.5}" text-anchor="end">${esc(t.text)}</text>`).join("");
    const width = (wrap, fallback = 600) => Math.max(260, Math.round(wrap.clientWidth || fallback));
    function placeTip(tip, svg, g, x) {
      const box = svg.getBoundingClientRect();
      const left = (x / g.W) * box.width;
      tip.classList.remove("hidden");
      tip.style.left = Math.min(Math.max(left, tip.offsetWidth / 2 + 2), box.width - tip.offsetWidth / 2 - 2) + "px";
    }
    const svgX = (svg, g, ev) => { const box = svg.getBoundingClientRect(); return ((ev.clientX - box.left) / box.width) * g.W; };
    function sparkSvg(values, cls, o = {}) {
      const sp = C.sparkBars(values, { width: o.width || 60, height: o.height || 18 });
      if (!sp.max) return `<span class="mny-spark empty" style="width:${sp.W}px"></span>`;
      return `<svg class="mny-spark ${cls}" viewBox="0 0 ${sp.W} ${sp.H}" width="${sp.W}" height="${sp.H}" aria-hidden="true">${
        sp.bars.map((b) => (b.h ? `<rect x="${b.x}" y="${b.y}" width="${b.w}" height="${b.h}" rx="0.8"${b.last ? ` class="last${o.partial ? " partial" : ""}"` : ""}/>` : "")).join("")}</svg>`;
    }

    // ================================ Overview ================================

    function overview(el) {
      const ov = got("overview");
      if (!ov) {
        el.innerHTML = `<div class="mny-ov"><div class="mny-hero"><div class="mny-hero-skel dn-shimmer"></div><div class="mny-hero-skel sub dn-shimmer"></div></div>
          ${sectionSkel("Coming up", 4)}${sectionSkel("Where it went", 5)}</div>`;
        return;
      }
      const inProgress = Boolean(ov.period && ov.period.in_progress);
      const fc = inProgress ? ov.forecast : null;
      el.innerHTML = `<div class="mny-ov">${heroHtml(ov, inProgress)}${paydayHtml(ov, inProgress)}
          ${fc ? `<section class="dn-section mny-up" aria-label="Coming up">${upcomingHtml()}</section>` : ""}
          <section class="dn-section mny-where-ov" aria-label="Where it went">${whereBarsHtml(ov)}</section>
          <section class="dn-section mny-insights" aria-label="Insights">${insightsHtml(ov)}</section>
          <section class="mny-card mny-pace" aria-label="Everyday pace">${paceHtml()}</section>
        </div>`;
      drawPace();
    }

    const sectionHead = (title, meta = "", metaCls = "") => `<div class="dn-section-head"><h3 class="dn-section-title">${esc(title)}</h3>${meta ? `<span class="dn-section-meta${metaCls ? " " + metaCls : ""}">${meta}</span>` : ""}</div>`;
    const sectionSkel = (title, n) => `<section class="dn-section">${sectionHead(title)}<div class="dn-group">${`<div class="dn-item mny-item-skel"><span class="dn-shimmer"></span></div>`.repeat(n)}</div></section>`;

    /** The one headline: "₪6,441 left until payday" and one sentence; the payday's breakdown behind a text button. */
    function heroHtml(ov, inProgress) {
      const h = C.headline(ov, today());
      const pd = inProgress && ov.payday;
      const open = Boolean(S.paydayOpen);
      return `<div class="mny-hero">
        <h2 class="mny-hero-title"><span class="mny-hero-amt${h.tone === "bad" ? " bad" : ""}">${whole(h.amount, { sign: "none" })}</span> ${esc(h.words)}</h2>
        <p class="mny-hero-sub${h.tone === "warn" ? " warn" : h.tone === "bad" ? " bad" : ""}">${esc(h.sub)}</p>
        ${pd ? `<button class="btn-text mny-hero-more" data-payday-toggle aria-expanded="${open}" aria-controls="mny-payday">${open ? "Hide the breakdown" : "What it's made of"}${icon(open ? "chevron-up" : "chevron-down")}</button>` : ""}
      </div>`;
    }

    /** What "Left until payday" is made of: a section of joined rows, under the headline while it is open. */
    function paydayHtml(ov, inProgress) {
      if (!S.paydayOpen || !inProgress || !ov.payday) return "";
      const b = C.paydayBreakdown(ov.payday, today());
      const rows = b.lines.map((l) => `<div class="dn-item mny-pdl"><span class="dn-item-text"><span class="dn-item-title">${esc(l.label)}</span>
          ${l.items && l.items.length ? `<span class="mny-line-items">${l.items.map((e) => `<span class="mny-line-item"><span>${esc(e.day)} · <bdi dir="auto">${esc(e.label)}</bdi></span>${amt(e.amount, { sign: "none", cents: false })}</span>`).join("")}${b.more ? `<span class="mny-line-item"><span>${esc(b.more)}</span></span>` : ""}</span>` : ""}</span>
          <span class="dn-item-trail mny-amt-trail${l.amount > 0 ? " in" : ""}">${amt(l.amount, { sign: l.amount > 0 ? "plus" : "minus", cents: false })}</span></div>`).join("");
      return `<section class="dn-section mny-pd" id="mny-payday" aria-label="Left until payday">
        ${sectionHead("Left until payday", esc(b.cycle))}
        ${b.salary ? `<p class="dn-support mny-sec-sub">${esc(b.salary)}</p>` : ""}
        <div class="dn-group">${rows}
          <div class="dn-item mny-pdl total"><span class="dn-item-text"><span class="dn-item-title">Left until payday</span></span><span class="dn-item-trail mny-amt-trail">${amt(b.left, { cents: false })}</span></div></div>
        <p class="dn-support mny-sec-note">${b.oneOff ? `${esc(b.oneOff)}. ` : ""}Fixed and yearly charges count whether paid already or still due before payday; everyday spending counts what you spent so far.</p>
      </section>`;
    }

    /** Where it went: one bar per group, its length the amount (one hue: the accent); a row opens Spending focused on it. */
    function whereBarsHtml(ov) {
      const t = got("trends");
      if (!t) return sectionHead("Where it went") + `<div class="dn-group">${`<div class="dn-item mny-item-skel"><span class="dn-shimmer"></span></div>`.repeat(4)}</div>`;
      const bars = C.categoryBars(t, 6);
      const total = bars.reduce((a, b) => a + b.amount, 0);
      const meta = total ? `${whole(total, { sign: "none" })} ${t.in_progress ? "so far" : "in all"}` : "";
      if (!bars.length) return sectionHead("Where it went") + `<p class="dn-empty">Nothing spent in ${esc(C.monthLabel(S.month))} yet.</p>`;
      const ev = C.everydayTile(ov.everyday, Boolean(ov.period && ov.period.in_progress));
      const rows = bars.map((b) => {
        const attrs = b.key ? ` data-link-view="spending" data-link-category="${esc(b.key)}" title="See ${esc(b.label)} in Spending"` : ` data-go="spending" title="Open Spending"`;
        return `<button class="dn-item mny-bar-row${b.key ? "" : " rest"}"${attrs}>
          <span class="mny-bar-text"><span class="mny-bar-name">${esc(b.label)}</span><span class="mny-bar-share">${b.share}%</span>
            <span class="mny-bar-amt">${whole(b.amount, { sign: "none" })}</span></span>
          <span class="mny-bar-track" aria-hidden="true"><span class="mny-bar-fill" style="width:${b.width}%"></span></span>
        </button>`;
      }).join("");
      const foot = [ev.track, ev.typical].filter(Boolean).join(" · ");
      return sectionHead("Where it went", meta) + `<div class="dn-group mny-bars">${rows}</div>`
        + `<p class="dn-support mny-sec-note">Everyday spending ${whole(ev.value, { sign: "none" })}${foot ? `, ${esc(foot.charAt(0).toLowerCase() + foot.slice(1))}` : ""}. One-offs are left out.</p>`;
    }

    /** Insights as rows, each with its one action; "N to sort" first (it needs you). */
    function insightsHtml(ov) {
      const ins = got("insights");
      const un = ov.uncategorized || 0;
      const sortRow = un ? `<div class="dn-item mny-ins needs"><span class="dn-item-lead">${icon("circle-help")}</span>
          <span class="dn-item-text"><span class="dn-item-title">${un === 1 ? "1 transaction" : `${un} transactions`} to sort</span><span class="dn-item-sub">Pick a category so the totals count ${un === 1 ? "it" : "them"}</span></span>
          <span class="dn-item-trail"><button class="dn-pill" data-act="goto-uncat">Sort</button></span></div>` : "";
      if (!ins) return sectionHead("Insights") + `<div class="dn-group">${sortRow}${`<div class="dn-item mny-item-skel"><span class="dn-shimmer"></span></div>`.repeat(2)}</div>`;
      const items = ins.items || [];
      if (!items.length && !sortRow) return sectionHead("Insights") + `<p class="dn-empty">Nothing stands out in ${esc(C.monthLabel(S.month))}.</p>`;
      const rows = items.map((it) => {
        const l = it.link || {};
        const act = C.insightAction(l);
        const attrs = l.view ? ` data-link-view="${esc(l.view)}"${l.category ? ` data-link-category="${esc(l.category)}"` : ""}${l.id ? ` data-link-id="${esc(l.id)}"` : ""}` : "";
        return `<div class="dn-item mny-ins tone-${esc(it.tone || "info")}">
          <span class="dn-item-lead">${icon(INSIGHT_ICONS[it.kind] || "info")}</span>
          <span class="dn-item-text"><span class="dn-item-title">${heb(it.title)}</span>${it.detail ? `<span class="dn-item-sub mny-wrap">${heb(it.detail)}</span>` : ""}</span>
          ${act ? `<span class="dn-item-trail"><button class="dn-pill"${attrs}>${esc(act)}</button></span>` : ""}</div>`;
      }).join("");
      return sectionHead("Insights", items.length ? String(items.length) : "") + `<div class="dn-group">${sortRow}${rows}</div>`;
    }

    /** Coming up: the next weeks' events as joined rows, the amount at the end; a card bill opens into its parts. */
    function upcomingHtml() {
      const b = got("balance");
      if (!b) return sectionHead("Coming up") + `<div class="dn-group">${`<div class="dn-item mny-item-skel"><span class="dn-shimmer"></span></div>`.repeat(4)}</div>`;
      const fc = b.forecast;
      if (!fc) return sectionHead("Coming up") + `<p class="dn-empty">Add a bank account to see what's coming.</p>`;
      const up = C.upcoming(fc, 45);
      const shown = S.upAll ? up.events : up.events.slice(0, 6);
      const rows = shown.map((e, i) => upRow(e, i)).join("");
      const more = up.events.length > shown.length
        ? `<button class="dn-item mny-more-row" data-act="up-all"><span class="dn-item-text"><span class="dn-item-title">Show ${up.events.length - shown.length} more</span></span></button>` : "";
      const last = up.series[up.series.length - 1];
      const note = last ? `About ${whole(last.balance)} in the bank on ${esc(C.shortDate(last.date, today()))}.` : "";
      return sectionHead("Coming up", "Next 45 days")
        + (rows ? `<div class="dn-group">${rows}${more}</div>` : `<p class="dn-empty">Nothing expected in the next 45 days.</p>`)
        + (note ? `<p class="dn-support mny-sec-note">${note} <button class="btn-text mny-inline-link" data-go="plan" data-anchor="mny-bal">See the balance ahead</button></p>` : "");
    }
    function upRow(e) {
      const key = `${e.date}|${e.account_id || ""}|${e.label}`;
      const bill = e.kind === "card_bill";
      const open = bill && S.openBills.has(key);
      const name = bill && acctOf(e.account_id) ? C.accountName(acctOf(e.account_id)) : e.label;
      const tone = e.amount > 0 ? " in" : "";
      const money = `${e.estimated ? `<span class="mny-about">about</span>` : ""}${amt(e.amount, { sign: e.amount > 0 ? "plus" : "none", cents: e.estimated ? false : true })}`;
      const sub = `${C.dayLabel(e.date, today())} · ${KIND_WORDS[e.kind] || e.kind}${bill && e.range ? ` · ${e.range}` : ""}`;
      const inner = `<span class="dn-item-lead k-${esc(e.kind)}">${icon(KIND_ICONS[e.kind] || "circle")}</span>
        <span class="dn-item-text"><bdi class="dn-item-title" dir="auto">${esc(name)}</bdi><span class="dn-item-sub">${esc(sub)}</span></span>
        <span class="dn-item-trail mny-amt-trail${tone}">${money}${bill ? icon(open ? "chevron-up" : "chevron-down") : ""}</span>`;
      if (!bill) return `<div class="dn-item mny-up-row">${inner}</div>`;
      const parts = open ? `<div class="mny-up-parts">
          ${e.parts.map((p) => `<span class="mny-line-item strong"><span>${esc(p.label)}</span>${amt(p.amount, { sign: "none", cents: p.key !== "everyday" })}</span>`).join("")}
          ${e.items.length ? `<span class="mny-up-items-h">On this bill</span>${e.items.map((it) => `<span class="mny-line-item"><bdi dir="auto">${esc(it.label)}</bdi>
            <span>${esc(ITEM_KINDS[it.kind] || "")} · ${amt(it.amount, { sign: "none" })}</span></span>`).join("")}` : ""}
          ${e.estimated ? `<span class="mny-up-note">The everyday part is an estimate from your usual card spending.</span>` : ""}</div>` : "";
      return `<button class="dn-item mny-up-row" data-bill="${esc(key)}" aria-expanded="${open}">${inner}</button>${parts}`;
    }

    function paceHtml() {
      const p = got("pace");
      const head = (legend = "") => `<div class="mny-card-head"><span>Everyday pace</span>${legend}</div>`;
      if (!p) return head() + `<div class="mny-chart-skel dn-shimmer"></div>`;
      const hasThis = (p.this_month || []).some((v) => v != null && v > 0);
      const legend = `<div class="mny-legend">
        <span><i class="mny-key this"></i>${isCurrent() ? "This month" : esc(monthName(p.month))}</span>
        ${p.typical ? `<span><i class="mny-key avg"></i>Typical</span><span><i class="mny-key band"></i>Usual range</span>` : ""}</div>`;
      const vals = (p.this_month || []).filter((v) => v != null);
      const so = vals.length ? vals[vals.length - 1] : 0;
      const at = p.today ? p.today - 1 : (p.typical || []).length - 1;
      const typ = p.typical && at >= 0 ? p.typical[Math.min(at, p.typical.length - 1)] : null;
      const ov = got("overview");
      const track = ov && ov.month === p.month && ov.everyday && ov.everyday.on_track != null && p.today ? ` · on track for ${whole(ov.everyday.on_track)}` : "";
      const foot = `${amt(so, { sign: "none" })} ${p.today ? "so far" : "in all"}${track}${typ != null ? ` · typical ${whole(typ)} ${p.today ? `by day ${p.today}` : "for the month"}` : ""}`;
      const none = !hasThis && !(p.high || []).some((v) => v > 0);
      return head(legend) + `<div class="mny-chart-wrap" id="mny-pace-wrap">${none ? `<div class="mny-empty">No everyday spending in ${esc(C.monthLabel(p.month))} yet.</div>` : ""}</div>
        <div class="mny-chart-foot">${foot}${p.typical ? "" : `<span class="mny-muted"> · A typical month needs a whole month of history.</span>`}</div>
        <div class="mny-chart-note">Everyday spending only: fixed costs, yearly charges and one-offs are left out. Typical = the median of the last ${p.months || 0} whole months.</div>`;
    }

    function drawPace() {
      const wrap = $("mny-pace-wrap");
      const p = got("pace");
      if (!wrap || !p || wrap.querySelector(".mny-empty")) return;
      const narrow = (wrap.clientWidth || 600) < 480;
      const g = C.paceGeometry(p, { width: width(wrap), height: narrow ? 180 : 210, left: narrow ? 42 : 52, right: narrow ? 8 : 14 });
      const xl = g.xLabels.map((l) => `<text class="mny-axis" x="${l.x}" y="${g.H - 6}" text-anchor="middle">${l.text}</text>`).join("");
      const todayM = g.today ? `<line class="mny-today" x1="${g.today.x}" x2="${g.today.x}" y1="${g.T}" y2="${g.base}"/><text class="mny-axis today" x="${g.today.x}" y="${g.T - 3}" text-anchor="middle">today</text>` : "";
      wrap.innerHTML = `<svg viewBox="0 0 ${g.W} ${g.H}" height="${g.H}" role="img" aria-label="Everyday spending by day, cumulative, against a typical month">
          ${gridY(g, g.ticks)}${xl}
          ${g.band ? `<path class="mny-band" d="${g.band}"/>` : ""}
          ${g.area ? `<path class="mny-area" d="${g.area}"/>` : ""}
          ${g.lines.typical ? `<path class="mny-line avg" d="${g.lines.typical}"/>` : ""}
          <path class="mny-line this" d="${g.lines.this}"/>
          ${todayM}${g.end ? `<circle class="mny-dot-this" cx="${g.end.x}" cy="${g.end.y}" r="4"/>` : ""}
          <g class="mny-cross hidden"><line class="mny-cross-l" y1="${g.T}" y2="${g.base}"/><circle class="c-this" r="4"/><circle class="c-avg" r="3.5"/></g>
          <rect class="mny-hit" x="${g.L}" y="0" width="${g.plotW}" height="${g.H}"/>
        </svg><div class="mny-tip hidden"></div>`;
      const svg = wrap.querySelector("svg"), tip = wrap.querySelector(".mny-tip"), cross = wrap.querySelector(".mny-cross");
      const name = monthName(p.month);
      const show = (ev) => {
        const i = C.paceIndexAt(g, svgX(svg, g, ev));
        const v = C.paceAt(p, i);
        const x = g.x(i);
        cross.classList.remove("hidden");
        const line = cross.querySelector("line");
        line.setAttribute("x1", x); line.setAttribute("x2", x);
        [["c-this", v.this], ["c-avg", v.typical]].forEach(([cls, val]) => {
          const c = cross.querySelector("." + cls);
          c.style.display = val == null ? "none" : "";
          if (val != null) { c.setAttribute("cx", x); c.setAttribute("cy", g.y(val)); }
        });
        tip.innerHTML = `<strong>${v.day} ${esc(name)}</strong>
          ${v.this != null ? `<span><i class="mny-key this"></i>${isCurrent() ? "This month" : esc(name)} ${amt(v.this, { sign: "none" })}</span>` : ""}
          ${v.typical != null ? `<span><i class="mny-key avg"></i>Typical ${amt(v.typical, { sign: "none" })}</span>` : ""}
          ${v.low != null && v.high != null && v.high > v.low ? `<span class="mny-muted">usually ${C.moneyText(v.low, { cents: false })} – ${C.moneyText(v.high, { cents: false })}</span>` : ""}`;
        placeTip(tip, svg, g, x);
      };
      svg.addEventListener("pointermove", show);
      svg.addEventListener("pointerdown", show);
      svg.addEventListener("pointerleave", () => { cross.classList.add("hidden"); tip.classList.add("hidden"); });
    }

    // A crosshair + dot for the balance charts, moved by hoverPoints.
    const crossHtml = (g) => `<g class="mny-cross hidden"><line class="mny-cross-l" y1="${g.T}" y2="${g.H - g.B}"/><circle class="c-bal" r="4"/></g>
      <rect class="mny-hit" x="${g.L}" y="0" width="${g.plotW}" height="${g.H}"/>`;
    const balanceTip = (p) => {
      const range = p.forecast && p.low != null && p.high != null && p.high !== p.low
        ? `<span class="mny-muted">${C.moneyText(p.low, { cents: false })} – ${C.moneyText(p.high, { cents: false })}</span>` : "";
      return `<strong>${esc(C.longDate(p.date))}</strong><span>${p.forecast ? "Forecast" : "Balance"} ${amt(p.balance, { cents: !p.forecast })}</span>${range}`;
    };
    function hoverPoints(wrap, g, tipHtml = balanceTip) {
      const svg = wrap.querySelector("svg"), tip = wrap.querySelector(".mny-tip"), cross = wrap.querySelector(".mny-cross");
      const show = (ev) => {
        const p = g.points[C.pointIndexAt(g, svgX(svg, g, ev))];
        if (!p) return;
        cross.classList.remove("hidden");
        const line = cross.querySelector("line");
        line.setAttribute("x1", p.x); line.setAttribute("x2", p.x);
        const dot = cross.querySelector("circle");
        dot.setAttribute("cx", p.x); dot.setAttribute("cy", p.y);
        dot.classList.toggle("fc", Boolean(p.forecast));
        tip.innerHTML = tipHtml(p);
        placeTip(tip, svg, g, p.x);
      };
      svg.addEventListener("pointermove", show);
      svg.addEventListener("pointerdown", show);
      svg.addEventListener("pointerleave", () => { cross.classList.add("hidden"); tip.classList.add("hidden"); });
    }

    // ================================ Spending ================================

    function focusGroup() {
      const k = S.f.category;
      if (!k) return null;
      if (k === "uncategorized") return "uncategorized";
      return C.groupOf(S.taxonomy, k) || k;
    }

    function spending(el) {
      const t = got("trends");
      el.innerHTML = `<section class="mny-card mny-xp" id="mny-xp" aria-label="Explore spending">${exploreHtml()}</section>
        <section class="mny-card mny-flow" id="mny-flow" aria-label="Flow">${flowHtml()}</section>
        <div class="mny-cols">
        <div class="mny-col">
          <section class="mny-card mny-movers o2" aria-label="Movers">${moversHtml(t)}</section>
          <section class="mny-card mny-big o5" id="mny-big" aria-label="Big purchases">${bigHtml(t)}</section>
        </div>
        <div class="mny-col">
          <section class="mny-card mny-merchants o4" aria-label="Top merchants">${merchantsHtml()}</section>
        </div></div>
        <section class="mny-card mny-cf" id="mny-mbm" aria-label="Month by month">${cfHtml()}</section>`;
      drawExplore();
      drawFlow();
      drawCf();
    }

    // ---- the explorer (Spending's top): All spending → group → category → merchant → charges ----

        function exploreHtml() {
      const x = got("explore"), err = failed("explore");
      const mode = S.spendMode;
      const seg = `<span class="mny-seg" role="radiogroup" aria-label="Which spending">
        <button role="radio" aria-checked="${mode === "everyday"}" class="${mode === "everyday" ? "on" : ""}" data-spend-mode="everyday" title="Without one-offs">Everyday</button>
        <button role="radio" aria-checked="${mode === "everything"}" class="${mode === "everything" ? "on" : ""}" data-spend-mode="everything" title="Every charge, one-offs too">Everything</button></span>`;
      // The breadcrumb shows the path asked for while its slice loads.
      const path = x ? x.path : [S.xp.group && { level: "group", key: S.xp.group, label: catLabel(S.xp.group) },
        S.xp.category && S.xp.category !== S.xp.group && { level: "category", key: S.xp.category, label: catLabel(S.xp.category) },
        S.xp.merchant && { level: "merchant", key: S.xp.merchant, label: "…" }].filter(Boolean);
      const crumbs = [{ label: "All spending" }, ...path].map((c, i, all) => (i === all.length - 1
        ? `<span class="mny-xp-crumb cur" aria-current="page"><bdi dir="auto">${esc(c.label)}</bdi></span>`
        : `<button class="mny-xp-crumb" data-xp-up="${i - 1}"><bdi dir="auto">${esc(c.label)}</bdi></button>`)).join(`<span class="mny-xp-sep" aria-hidden="true">›</span>`);
      const up = path.length ? `<button class="icon-btn mny-xp-back" data-xp-up="${path.length - 2}" aria-label="Up to ${esc(path.length > 1 ? path[path.length - 2].label : "All spending")}" title="Up one level">${icon("arrow-left")}</button>` : "";
      const head = `<div class="mny-card-head mny-xp-head"><nav class="mny-xp-crumbs" aria-label="Where in your spending" tabindex="-1" id="mny-xp-nav">${up}${crumbs}</nav>${seg}</div>`;
      if (err) return `${head}<div class="mny-empty">${esc(err)}</div>`;
      if (!x) return `${head}<div class="mny-xp-sum"><div class="mny-row-skel dn-shimmer"></div></div><div class="mny-chart-skel dn-shimmer"></div>${rowsSkel(4)}`;
      const name = path.length ? path[path.length - 1].label : "";
      const vs = C.exploreVsTypical(x);
      const sub = [x.in_progress ? `${x.label}, ${x.elapsed} of ${x.days} days` : x.label,
        x.count ? `${x.count} charge${x.count === 1 ? "" : "s"}` : "", mode === "everyday" ? "one-offs left out" : ""].filter(Boolean).join(" · ");
      const sum = `<div class="mny-xp-sum">
          <div class="mny-xp-num">${amt(x.total, { sign: "none", cents: false })}${vs ? `<span class="mny-xp-vs ${x.typical && x.total > x.typical ? "up" : "down"}">${esc(vs)}</span>` : ""}</div>
          <div class="mny-xp-meta"><span>${esc(sub)}</span><button class="mny-link" data-xp-tx>${icon("list")}See transactions</button></div></div>`;
      const anything = (x.series || []).some((v) => v > 0);
      const chart = anything ? `<div class="mny-chart-wrap mny-xp-wrap" id="mny-xp-wrap"></div>
        <div class="mny-chart-note">${x.parts.length ? "Click a coloured part to dive into it, a month to open it." : "Click a month to open it."}</div>` : "";
      const parts = partsHtml(x);
      const charges = chargesHtml(x);
      const empty = !x.total && !x.parts.length && !x.charges.length
        ? `<div class="mny-empty">Nothing spent${name ? ` on <bdi dir="auto">${esc(name)}</bdi>` : ""} in ${esc(x.label)}${x.in_progress ? " yet" : ""}.</div>` : "";
      return head + sum + chart + empty + `<div class="mny-xp-cols">${parts}${charges}</div>`;
    }

    function partsHtml(x) {
      const parts = (x.parts || []).filter((p) => p.total || p.typical);
      if (!parts.length) return "";
      const max = Math.max(1, ...parts.map((p) => Math.max(p.total, p.typical || 0)));
      const word = { group: "Groups", category: "Categories", merchant: "Merchants" }[x.parts_level] || "";
      return `<div class="mny-xp-parts"><div class="mny-xp-sh">${esc(word)}</div>${parts.map((p) => {
        const i = x.parts.indexOf(p), slot = C.exploreSlot(x, p, i);
        const d = p.typical ? p.total - p.typical : null;
        const delta = d != null && Math.abs(d) >= Math.max(1000, p.typical * 0.1)
          ? `<span class="mny-delta ${d > 0 ? "up" : "down"}"><bdi dir="ltr">${d > 0 ? "+" : C.MINUS}${esc(C.money(Math.abs(d), { cents: false, sign: "none" }))}</bdi></span>` : "";
        const subs = [p.count ? `${p.count}×` : "", p.typical ? `typical ${C.moneyText(p.typical, { cents: false })}` : "", p.share ? `${Math.round(p.share * 100)}%` : ""].filter(Boolean).join(" · ");
        const tag = p.drill ? "button" : "div";
        const w = Math.max(0, Math.round((Math.max(0, p.total) / max) * 1000) / 10);
        const tw = p.typical ? Math.round((p.typical / max) * 1000) / 10 : null;
        return `<${tag} class="mny-xp-row g-${esc(slot)}${p.drill ? "" : " still"}" data-xp-slot="${esc(slot)}"${p.drill ? ` data-xp-drill="${esc(p.key)}" title="Dive into ${esc(p.label)}"` : ""}>
          <span class="mny-xp-row-top"><span class="mny-sw g-${esc(slot)}"></span>
            <span class="mny-xp-name"><bdi dir="auto">${esc(p.label)}</bdi></span>
            <span class="mny-xp-amt">${amt(p.total, { sign: "none", cents: false })}${delta}</span>
            ${p.drill ? `<span class="mny-xp-go">${icon("chevron-right")}</span>` : `<span class="mny-xp-go"></span>`}</span>
          <span class="mny-xp-bar" aria-hidden="true"><i style="width:${w}%"></i>${tw != null ? `<b style="left:${Math.min(100, tw)}%" title="Typical"></b>` : ""}</span>
          ${subs ? `<span class="mny-xp-sub">${esc(subs)}</span>` : ""}</${tag}>`;
      }).join("")}</div>`;
    }

    function chargesHtml(x, title = "") {
      const list = x.charges || [];
      if (!list.length) return "";
      const all = x.level === "merchant";
      return `<div class="mny-xp-charges"><div class="mny-xp-sh">${esc(title || `${all ? "Charges" : "Biggest charges"} in ${x.label}`)}</div>${list.map((t) => {
        const sub = [C.shortDate(t.purchase_date, today()), all ? "" : t.category_label, t.kind === "one_off" ? "one-off" : t.kind === "fixed" ? "fixed" : t.kind === "yearly" ? "yearly" : "", t.account_label].filter(Boolean).join(" · ");
        return `<button class="mny-xp-ch" data-txn-go="${esc(t.id)}">
          <span class="mny-mer-main"><bdi dir="auto" class="mny-mer-name">${esc(t.merchant || t.description || "—")}</bdi><span class="mny-mer-sub">${esc(sub)}</span></span>
          <span class="mny-mer-amt">${amt(t.amount, { cents: false })}</span></button>`;
      }).join("")}</div>`;
    }

    function drawExplore() {
      const wrap = $("mny-xp-wrap");
      const x = got("explore");
      if (!wrap || !x) return;
      const d = C.exploreAsMonths(x);
      const narrow = (wrap.clientWidth || 600) < 480;
      const g = C.monthsGeometry(d, { width: width(wrap), height: narrow ? 170 : 210, left: narrow ? 40 : 46, series: d.series });
      const drillOf = {};
      (x.parts || []).forEach((p, i) => { const k = C.exploreSlot(x, p, i); drillOf[k] = drillOf[k] === undefined && p.drill ? p.key : null; });
      const hits = g.bars.map((b, i) => `<rect class="mny-hit" data-month-bar="${b.month}" data-i="${i}" x="${b.slotX}" y="0" width="${b.slotW}" height="${g.H}"/>`).join("");
      const bars = g.bars.map((b, i) => {
        const sel = b.month === S.month;
        return `<g class="mny-bar${sel ? " sel" : ""}${i === g.bars.length - 1 && x.in_progress && sel ? " partial" : ""}" data-i="${i}">
          ${sel ? `<rect class="mny-bar-sel" x="${b.slotX + 1}" y="${g.T - 4}" width="${b.slotW - 2}" height="${g.plotH + 8}" rx="4"/>` : ""}
          ${b.segments.map((s) => {
            const k = drillOf[s.key];
            return `<path class="g-${s.key}${k ? " drill" : ""}" data-slot="${esc(s.key)}" data-i="${i}" d="${C.barPath(s)}"${k ? ` data-xp-drill="${esc(k)}" data-xp-month="${b.month}"` : ` data-month-bar="${b.month}"`}/>`;
          }).join("")}</g>`;
      }).join("");
      const xl = g.xLabels.filter((l) => l.show).map((l) => `<text class="mny-axis${l.month === S.month ? " sel" : ""}" x="${l.x}" y="${g.H - 6}" text-anchor="middle">${esc(l.text)}</text>`).join("");
      wrap.innerHTML = `<svg viewBox="0 0 ${g.W} ${g.H}" height="${g.H}" role="img" aria-label="Spending per month for 12 months${x.path.length ? `: ${esc(x.path[x.path.length - 1].label)}` : ""}">${gridY(g, g.ticks)}${hits}${bars}${xl}</svg><div class="mny-tip hidden"></div>`;
      const svg = wrap.querySelector("svg"), tip = wrap.querySelector(".mny-tip");
      const hl = (slot) => {
        svg.classList.toggle("hl", Boolean(slot));
        svg.querySelectorAll("path[data-slot]").forEach((n) => n.classList.toggle("on", n.dataset.slot === slot));
        document.querySelectorAll("#mny-xp .mny-xp-row").forEach((n) => n.classList.toggle("hl", Boolean(slot) && n.dataset.xpSlot === slot));
      };
      svg.addEventListener("pointermove", (ev) => {
        const hit = ev.target.closest("[data-i]");
        svg.querySelectorAll(".mny-bar.hover").forEach((n) => n.classList.remove("hover"));
        if (!hit) { tip.classList.add("hidden"); hl(null); return; }
        const i = +hit.dataset.i, b = g.bars[i], m = d.months[i];
        const slot = ev.target.dataset && ev.target.dataset.slot;
        hl(slot || null);
        svg.querySelector(`.mny-bar[data-i="${i}"]`)?.classList.add("hover");
        const parts = (x.parts || []).map((p, j) => ({ p, v: (p.months || [])[i] || 0, slot: C.exploreSlot(x, p, j) })).filter((r) => r.v).sort((a, c) => c.v - a.v);
        tip.innerHTML = `<strong>${esc(b.label)} · ${amt(m.net, { sign: "none", cents: false })}</strong>
          ${parts.slice(0, 7).map((r) => `<span class="${slot && r.slot === slot ? "on" : ""}"><i class="mny-key sq g-${esc(r.slot)}"></i><bdi dir="auto">${esc(r.p.label)}</bdi>${amt(r.v, { sign: "none", cents: false })}</span>`).join("")}
          ${parts.length > 7 ? `<span class="mny-muted">+ ${parts.length - 7} more</span>` : ""}
          <span class="mny-muted">${slot && drillOf[slot] ? "Click to dive in" : b.month === S.month ? "" : "Click to open the month"}</span>`;
        placeTip(tip, svg, g, b.cx);
      });
      svg.addEventListener("pointerleave", () => { tip.classList.add("hidden"); hl(null); svg.querySelectorAll(".mny-bar.hover").forEach((n) => n.classList.remove("hover")); });
      document.querySelectorAll("#mny-xp .mny-xp-row").forEach((n) => {
        n.addEventListener("pointerenter", () => hl(n.dataset.xpSlot));
        n.addEventListener("pointerleave", () => hl(null));
        n.addEventListener("focus", () => hl(n.dataset.xpSlot));
        n.addEventListener("blur", () => hl(null));
      });
    }
    /** After a drill: the keyboard's focus on the breadcrumb, the explorer (or the Flow chart) in view. */
    const focusExplore = (kept) => focusDrill("mny-xp-nav", "mny-xp", kept);
    const focusFlow = (kept) => focusDrill("mny-fl-nav", "mny-flow", kept);
    function focusDrill(navId, cardId, kept = false) {
      // Once the slice has loaded: only if its redraw dropped the focus.
      if (kept && document.activeElement && document.activeElement !== document.body) return;
      requestAnimationFrame(() => {
        const nav = $(navId);
        if (!nav) return;
        nav.focus({ preventScroll: true });
        if (kept) return;
        const card = $(cardId);
        if (card && card.getBoundingClientRect().top < 0) card.scrollIntoView({ block: "start", behavior: "smooth" });
      });
    }

    // ---- the Flow chart (under the explorer): the whole, or the slice a click dove into ----

    /** The path the Flow is at, with labels (the slice's own once loaded). */
    function flowCrumbs(f, x) {
      const p = S.flowPath;
      if (!p) return [];
      if (x) return x.path;
      const part = { income: "Income", set_aside: "Set aside" }[p.part] || (((f && f.middle) || []).find((m) => m.key === p.part) || {}).label || "…";
      return [{ label: part }, p.group && { label: catLabel(p.group) }, p.category && { label: catLabel(p.category) }, p.merchant && { label: "…" }].filter(Boolean);
    }

    function flowHtml() {
      const ov = got("overview");
      const periods = C.flowPeriods(S.month, C.monthOf(), Boolean(ov && ov.payday));
      const per = `<span class="mny-seg mny-fl-periods" role="radiogroup" aria-label="Flow period">${periods.map((p) =>
        `<button role="radio" aria-checked="${S.flowPeriod === p.key}" class="${S.flowPeriod === p.key ? "on" : ""}" data-flow-period="${esc(p.key)}">${esc(p.label)}</button>`).join("")}</span>`;
      const by = `<span class="mny-seg" role="radiogroup" aria-label="Split the spending">${[["kind", "By kind"], ["account", "By account"]].map(([k, l]) =>
        `<button role="radio" aria-checked="${S.flowBy === k}" class="${S.flowBy === k ? "on" : ""}" data-flow-by="${k}">${l}</button>`).join("")}</span>`;
      const f = got("flow"), x = S.flowPath ? got("flowslice") : null;
      const err = failed("flow") || (S.flowPath ? failed("flowslice") : "");
      const path = flowCrumbs(f, x);
      const crumbs = [{ label: "Flow" }, ...path].map((c, i, all) => (i === all.length - 1
        ? `<span class="mny-xp-crumb cur"${path.length ? ` aria-current="page"` : ""}><bdi dir="auto">${esc(c.label)}</bdi></span>`
        : `<button class="mny-xp-crumb" data-fl-up="${i - 1}"><bdi dir="auto">${esc(c.label)}</bdi></button>`)).join(`<span class="mny-xp-sep" aria-hidden="true">›</span>`);
      const up = path.length ? `<button class="icon-btn mny-xp-back" data-fl-up="${path.length - 2}" aria-label="Up to ${esc(path.length > 1 ? path[path.length - 2].label : "the whole flow")}" title="Up one level">${icon("arrow-left")}</button>` : "";
      const head = `<div class="mny-card-head mny-xp-head"><nav class="mny-xp-crumbs" id="mny-fl-nav" tabindex="-1" aria-label="Where in the flow">${up}${crumbs}</nav>${by}</div><div class="mny-fl-tools">${per}</div>`;
      if (err) return `${head}<div class="mny-empty">${esc(err)}</div>`;
      // The skeleton is as tall as the chart it replaces, so the page doesn't jump on a dive.
      if (!f || (S.flowPath && !x)) return `${head}<div class="mny-chart-skel dn-shimmer"${S.flowHeight ? ` style="height:${S.flowHeight}px"` : ""}></div>`;
      const label = (f.period && f.period.label) || "", so = f.period && f.period.in_progress;
      const when = `<span class="mny-fl-period">${esc(label.charAt(0).toUpperCase() + label.slice(1))}${so ? " so far" : ""}</span>`;
      if (x) return head + flowSliceHtml(x, when, label, so);
      if (!f.income && !f.spent && !f.set_aside) return `${head}<div class="mny-empty">Nothing came in or went out in ${esc(label)}${so ? " yet" : ""}.</div>`;
      return head + `<div class="mny-head-sub mny-fl-sum">${when}<span>${esc(C.flowSummary(f))}</span></div>
        <div class="mny-chart-wrap mny-fl-wrap" id="mny-fl-wrap"></div><div class="mny-fl-groups" id="mny-fl-groups"></div>
        <div class="mny-chart-note">Click any part to dive into it. Everything spent counts, one-offs too; what income doesn't cover came from savings.</div>`;
    }

    function flowSliceHtml(x, when, label, so) {
      const name = x.path[x.path.length - 1].label, money = x.path[0].key === "income";
      const sum = `<div class="mny-xp-sum"><div class="mny-xp-num">${amt(x.total, { sign: "none", cents: false })}</div>
        <div class="mny-xp-meta">${when}<span>${esc(C.flowSliceText(x))}</span></div></div>`;
      if (!x.count) return `${sum}<div class="mny-empty">Nothing ${money ? "came in from" : "went to"} <bdi dir="auto">${esc(name)}</bdi> in ${esc(label)}${so ? " yet" : ""}.</div>`;
      const word = money ? "payments" : "charges";
      return `${sum}${x.parts.length ? `<div class="mny-chart-wrap mny-fl-wrap" id="mny-fl-wrap"></div><div class="mny-chart-note">Click a part to dive further, <bdi dir="auto">${esc(name)}</bdi> to go back up.</div>` : ""}
        ${chargesHtml(x, x.level === "merchant" ? word.charAt(0).toUpperCase() + word.slice(1) : `Biggest ${word}`)}`;
    }

    const goAttr = (go) => ` data-fl-go="${esc(JSON.stringify(go))}"`;
    function drawFlow() {
      const wrap = $("mny-fl-wrap");
      const f = got("flow"), x = S.flowPath ? got("flowslice") : null;
      if (!wrap || !f || (S.flowPath && !x)) return;
      const w = width(wrap, 720);
      const narrow = w < 620;
      const g = x ? C.flowSliceGeometry(x, { width: w, narrow }, f) : C.flowGeometry(f, { width: w, narrow });
      const list = $("mny-fl-groups");
      if (!g) { wrap.innerHTML = ""; if (list) list.innerHTML = ""; return; }
      S.flowHeight = Math.round(g.H);
      // The whole chart keeps the page's focused group lit.
      const fg = x ? null : focusGroup();
      const fgMids = new Set(fg ? (f.middle || []).filter((m) => (m.groups || []).some((y) => y.key === fg)).map((m) => m.key) : []);
      const linkState = (l) => (!fgMids.size || l.mid == null ? "" : (l.group ? l.group === fg : fgMids.has(l.mid)) ? " on" : " dim");
      const nodeState = (n) => (!fgMids.size ? "" : n.type === "group" ? (n.key === fg ? " on" : " dim")
        : n.type === "middle" ? (fgMids.has(n.key) ? "" : " dim") : n.type === "aside" || n.type === "left" ? " dim" : "");
      // A ribbon opens where it goes; one into Income, where it came from.
      const linkGo = (l) => (g.nodes[l.to].type === "income" ? g.nodes[l.from].go : g.nodes[l.to].go);
      const links = g.links.map((l, i) => { const go = linkGo(l); return `<path class="mny-fl-link ${esc(g.nodes[l.to].slot)}${linkState(l)}${go ? " act" : ""}" d="${l.d}" data-fl-link="${i}"${go ? goAttr(go) : ""}/>`; }).join("");
      const nodes = g.nodes.map((n) => {
        const parent = n.type === "group" ? g.nodes.find((m) => m.type === "middle" && m.key === n.parent) : n.type === "sub" ? g.nodes[n.parent] : null;
        const aria = `${n.label}: ${n.text}${n.share ? `, ${n.share}` : ""}${parent ? ` (${parent.label})` : ""}`;
        const act = n.type === "root" ? ` role="button" data-fl-up="${x.path.length - 2}"` : n.go ? ` role="button"${goAttr(n.go)}` : ` role="img"`;
        const t = n.tag, end = t.anchor === "end";
        // The label takes the click too (its box only: the ribbons beside it are their own targets).
        return `<g class="mny-fl-node ${esc(n.slot)}${nodeState(n)}${act.includes("button") ? " act" : ""}" data-fl-node="${n.i}" tabindex="0"${act} aria-label="${esc(n.type === "root" ? `${aria}. Back up` : aria)}">
          <rect class="hit" x="${end ? t.x - 96 : n.x}" y="${t.y - 14}" width="${end ? n.x + n.w - t.x + 96 : t.x + 96 - n.x}" height="29"/>
          <rect x="${n.x}" y="${n.y}" width="${n.w}" height="${n.h}" rx="2"/>
          <text class="mny-fl-name" x="${t.x}" y="${t.y - 2}" text-anchor="${t.anchor}">${esc(t.name)}</text>
          <text class="mny-fl-amt" x="${t.x}" y="${t.y + 11}" text-anchor="${t.anchor}">${esc(t.amount)}</text></g>`;
      }).join("");
      wrap.innerHTML = `<svg viewBox="0 0 ${g.W} ${g.H}" height="${g.H}" role="group" aria-label="${x ? `Where ${esc(x.path[x.path.length - 1].label)} went` : `Where the money went: ${esc(C.flowSummary(f))}`}">${links}${nodes}</svg><div class="mny-tip hidden"></div>`;
      const svg = wrap.querySelector("svg"), tip = wrap.querySelector(".mny-tip");
      let lit = null;
      /** Light the money through a node or ribbon, from where it came to where it went; the rest fades. */
      const trace = (el) => {
        if (lit === el) return;
        lit = el;
        svg.classList.toggle("trace", Boolean(el));
        const tr = el ? (el.dataset.flNode != null ? C.flowTrace(g, +el.dataset.flNode) : C.flowTrace(g, +el.dataset.flLink, true)) : null;
        svg.querySelectorAll("[data-fl-node]").forEach((n) => n.classList.toggle("tr", Boolean(tr && tr.nodes.has(+n.dataset.flNode))));
        svg.querySelectorAll("[data-fl-link]").forEach((n) => n.classList.toggle("tr", Boolean(tr && tr.links.has(+n.dataset.flLink))));
      };
      const show = (el) => {
        let px, y, html;
        if (el.dataset.flNode != null) {
          const n = g.nodes[+el.dataset.flNode];
          const parent = n.type === "group" ? g.nodes.find((m) => m.type === "middle" && m.key === n.parent) : n.type === "sub" ? g.nodes[n.parent] : null;
          px = n.x + n.w / 2; y = n.y;
          html = `<strong><bdi dir="auto">${esc(n.label)}</bdi></strong>${parent ? `<span class="mny-muted"><bdi dir="auto">${esc(parent.label)}</bdi></span>` : ""}<span>${amt(n.amount, { sign: "none", cents: false })}</span>${n.share ? `<span class="mny-muted">${esc(n.share)}</span>` : ""}${
            n.type === "root" ? `<span class="mny-muted">Click to go back up</span>` : n.go ? `<span class="mny-muted">Click to dive in</span>` : ""}`;
        } else {
          const l = g.links[+el.dataset.flLink], a = g.nodes[l.from], b = g.nodes[l.to];
          px = (a.x + a.w + b.x) / 2; y = Math.min(l.y0, l.y1);
          html = `<strong><bdi dir="auto">${esc(a.label)}</bdi> → <bdi dir="auto">${esc(b.label)}</bdi></strong><span>${amt(x ? b.amount : l.value, { sign: "none", cents: false })}</span>${(x ? b.share : l.share) ? `<span class="mny-muted">${esc(x ? b.share : l.share)}</span>` : ""}`;
        }
        tip.innerHTML = html;
        placeTip(tip, svg, g, px);
        tip.style.top = `${(y / g.H) * svg.getBoundingClientRect().height - 6}px`;
        trace(el);
      };
      const hide = () => { tip.classList.add("hidden"); tip.style.top = ""; trace(null); };
      svg.addEventListener("pointermove", (ev) => {
        if (ev.pointerType === "touch") return;   // a tap dives
        const el = ev.target.closest("[data-fl-node], [data-fl-link]");
        if (el) show(el); else hide();
      });
      svg.addEventListener("pointerleave", hide);
      svg.addEventListener("focusin", (ev) => { const el = ev.target.closest("[data-fl-node]"); if (el && el.matches(":focus-visible")) show(el); });
      svg.addEventListener("focusout", hide);
      // A narrow chart stops at the kinds: their groups are listed under it.
      if (list) {
        list.innerHTML = narrow ? C.flowGroups(f).filter((m) => m.groups.length).map((m) => `<div class="mny-fl-gsec">
            <div class="mny-fl-gh"><span class="mny-sw ${esc(m.slot)}"></span><span class="t">${esc(m.label)}</span>${whole(m.amount, { sign: "none" })}</div>
            ${m.groups.map((y) => `<button class="mny-fl-g${fg === y.key ? " on" : ""}"${goAttr({ part: m.key, group: y.key })}>
              <span class="mny-sw ${esc(y.slot)}"></span><span class="t">${esc(y.label)}</span><span class="mny-muted">${esc(y.share)}</span>${whole(y.amount, { sign: "none" })}</button>`).join("")}</div>`).join("") : "";
      }
    }

    function moversHtml(t) {
      const head = `<div class="mny-card-head"><span>Movers</span><span class="mny-head-hint">against a typical month</span></div>`;
      if (!t) return head + rowsSkel(3);
      const list = t.movers || [];
      if (!list.length) return `${head}<div class="mny-empty">Nothing far from usual${t.in_progress ? " so far" : ""}.</div>`;
      return head + `<div class="mny-mv-list">${list.map((m) => {
        const dir = m.direction;
        const d = dir === "new" ? "new" : `${dir === "up" ? "+" : C.MINUS}${C.money(Math.abs(m.delta), { cents: false, sign: "none" })}`;
        return `<button class="mny-mover" data-focus="${esc(m.key)}">
          <span class="mny-mv-icon ${dir}">${icon(dir === "down" ? "arrow-down-right" : dir === "new" ? "sparkle" : "arrow-up-right")}</span>
          <span class="mny-mv-main"><span class="mny-mv-t"><span class="mny-sw ${seriesCls(m.group)}"></span>${esc(m.label)}</span>
            <span class="mny-mv-sub">${t.in_progress ? "on track for " : ""}${C.moneyText(m.value, { cents: false })} · typical ${C.moneyText(m.typical, { cents: false })}</span></span>
          <span class="mny-delta ${dir}"><bdi dir="ltr">${esc(d)}</bdi></span></button>`;
      }).join("")}</div>`;
    }

    function merchantsHtml() {
      const head = `<div class="mny-card-head"><span>Top merchants</span><span class="mny-head-hint">${esc(C.monthLabel(S.month, { short: true }))}</span></div>`;
      const m = got("merchants");
      if (!m) return head + rowsSkel(5);
      const fg = focusGroup(), on = S.f.category;
      const list = (m.merchants || []).filter((x) => !on || x.category === on || (!x.category && on === "uncategorized") || (fg && fg !== on && C.groupOf(S.taxonomy, x.category) === fg));
      if (!list.length) return `${head}<div class="mny-empty">${on ? `No ${esc(catLabel(on))} merchants` : "No merchants"} in ${esc(C.monthLabel(S.month))}.</div>`;
      return head + `<div class="mny-mer-list">${list.map((x) => {
        const cls = seriesCls(C.groupOf(S.taxonomy, x.category));
        const sub = [x.category_label || "Uncategorized", `${x.count}×`, x.count > 1 ? `avg ${C.money(x.average, { cents: false })}` : "", x.one_off ? "one-off" : ""].filter(Boolean).join(" · ");
        return `<button class="mny-mer" data-merchant="${esc(x.merchant)}" title="See every charge">
          <span class="mny-mer-main"><bdi dir="auto" class="mny-mer-name">${esc(x.merchant)}</bdi><span class="mny-mer-sub">${esc(sub)}</span></span>
          ${sparkSvg(x.months, cls)}
          <span class="mny-mer-amt">${amt(x.total, { sign: "none" })}</span></button>`;
      }).join("")}</div>`;
    }

    function bigHtml(t) {
      const list = (t && t.one_offs) || [];
      const total = list.reduce((a, x) => a + Math.abs(x.amount || 0), 0);
      const head = `<div class="mny-card-head"><span>Big purchases</span>${list.length ? `<span class="mny-head-num">${amt(total, { sign: "none" })}</span>` : ""}</div>`;
      if (!t) return head + rowsSkel(2);
      if (!list.length) return `${head}<div class="mny-empty">No one-offs in ${esc(t.label)}.</div>`;
      return head + `<div class="mny-head-sub">One-offs: left out of everyday spending and the forecast</div>
        <div class="mny-big-list">${list.map((x) => `<div class="mny-big-row">
          <button class="mny-big-main" data-txn-go="${esc(x.id)}">
            <bdi dir="auto" class="mny-mer-name">${esc(x.merchant || x.description || "—")}</bdi>
            <span class="mny-mer-sub">${esc(C.shortDate(x.purchase_date, today()))}${x.category_label ? ` · ${esc(x.category_label)}` : ""}</span></button>
          <span class="mny-big-amt">${amt(x.amount, { sign: "none" })}</span>
          <button class="chip mny-big-no" data-oneoff-no="${esc(x.id)}" title="Count it as everyday spending">Not a one-off</button>
        </div>`).join("")}</div>`;
    }

    // ================================ Plan ================================

    function plan(el) {
      el.innerHTML = `<div class="mny-cols plan">
          <div class="mny-col"><section class="mny-card mny-bills o1" id="mny-bills" aria-label="What you pay for">${billsHtml()}</section></div>
          <div class="mny-col">
            <section class="mny-card mny-afford o2" id="mny-afford" aria-label="Can I afford it?">${affordHtml()}</section>
            <section class="mny-card mny-bal o3" id="mny-bal" aria-label="Bank balance">${balHtml()}</section>
            <section class="mny-card mny-plans o4" id="mny-plans" aria-label="Installment plans and income">${plansHtml()}</section>
          </div>
        </div>
        <div class="mny-cols plan">
          <div class="mny-col"><section class="mny-card mny-tracked o5" id="mny-tracked" aria-label="Tracked money">${trackedHtml()}</section></div>
          <div class="mny-col">
            <section class="mny-card mny-choices o6" id="mny-choices" aria-label="Your choices">${choicesHtml()}</section>
            <section class="mny-card mny-alerts o7" id="mny-alerts" aria-label="Money alerts">${alertsHtml()}</section>
          </div>
        </div>`;
      drawBal();
      drawTracked();
    }

    function trackedHtml() {
      const head = `<div class="mny-card-head"><span>Tracked money</span></div>`;
      const d = got("overtime"), err = failed("overtime");
      if (!d) return head + (err ? `<div class="mny-empty">${esc(err)}</div>` : `<div class="mny-chart-skel dn-shimmer"></div>`);
      if (!C.trackedSeries(d)) return `${head}<div class="mny-empty">Add a bank account or an investment account to follow everything you have over time.</div>`;
      const last = d.projection.length ? d.projection[d.projection.length - 1] : null;
      return head + `<div class="mny-bal-now">${d.now.total != null ? whole(d.now.total) : "—"} now${last && last.total != null
          ? ` · about ${whole(last.total)} on ${esc(C.shortDate(last.date, today()))}` : ""}</div>
        <div class="mny-muted">${esc(C.trackedParts(d.now))}</div>
        <div class="mny-chart-wrap" id="mny-tracked-wrap"></div>
        <div class="mny-legend wrap"><span><i class="mny-key bal"></i>Tracked</span>${last ? `<span><i class="mny-key bal fc"></i>Ahead</span><span><i class="mny-key band bal"></i>Likely range</span>` : ""}</div>
        <div class="mny-chart-note">${esc(d.about)}${d.accounts.own.length ? ` Your own accounts: ${d.accounts.own.map((a) => `${esc(a.label)} ${whole(a.value)}`).join(", ")}.` : ""}</div>`;
    }

    function drawTracked() {
      const wrap = $("mny-tracked-wrap");
      const d = got("overtime");
      const ts = d && C.trackedSeries(d);
      if (!wrap || !ts) return;
      const narrow = (wrap.clientWidth || 600) < 480;
      const g = C.balanceGeometry(ts, { width: width(wrap), height: narrow ? 180 : 200, left: narrow ? 46 : 56 });
      if (!g) { wrap.innerHTML = ""; return; }
      const xl = g.xLabels.filter((l) => l.show).map((l) => `<text class="mny-axis" x="${l.x}" y="${g.H - 6}" text-anchor="middle">${esc(l.text)}</text>`).join("");
      wrap.innerHTML = `<svg viewBox="0 0 ${g.W} ${g.H}" height="${g.H}" role="img" aria-label="Tracked money: month by month and ahead">
          ${gridY(g, g.ticks)}${xl}
          ${g.band ? `<path class="mny-bal-band" d="${g.band}"/>` : ""}
          <line class="mny-today" x1="${g.today.x}" x2="${g.today.x}" y1="${g.T}" y2="${g.H - g.B}"/>
          ${g.history ? `<path class="mny-bal-line" d="${g.history}"/>` : ""}
          ${g.forecast ? `<path class="mny-bal-line fc" d="${g.forecast}"/>` : ""}
          ${crossHtml(g)}
        </svg><div class="mny-tip hidden"></div>`;
      const byDate = new Map([...d.series, ...d.projection].map((p) => [p.date, p]));
      hoverPoints(wrap, g, (p) => `${balanceTip({ ...p })}<span class="mny-muted">${esc(C.trackedParts(byDate.get(p.date)))}</span>`);
    }

    function choicesHtml() {
      const head = `<div class="mny-card-head"><span>Your choices</span></div>`;
      const c = got("choices");
      if (!c) return head + rowsSkel(2);
      if (!c.choices.length) return `${head}<div class="mny-empty">When Dana flags a charge, tell it what it was: your answers stay here, and you can take them back.</div>`;
      return head + `<div class="mny-holds">${c.choices.map((x) => `<div class="mny-hold">
          <span class="mny-hold-main"><bdi dir="auto" class="mny-hold-name">${esc(x.label)}</bdi>
            <span class="mny-hold-meta">${esc(x.choice_label)}${x.scope === "merchant" ? " · every charge from them" : ""}</span></span>
          <button class="btn-secondary" data-choice-remove="${esc(x.id)}">Take back</button></div>`).join("")}</div>`;
    }

    function alertsHtml() {
      const head = `<div class="mny-card-head"><span>Money alerts</span><a class="mny-link" href="#watches">Watches</a></div>`;
      const a = got("alerts");
      if (!a) return head + rowsSkel(3);
      const made = a.alerts.filter((x) => x.watch_id);
      if (!made.length) return `${head}<div class="mny-empty">Money alerts are watches: turn on Watches to get them.</div>`;
      return head + `<div class="mny-holds">${made.map((x) => `<a class="mny-hold mny-hold-link" href="#watches" data-watch="${esc(x.watch_id)}">
          <span class="mny-hold-main"><span class="mny-hold-name">${esc(x.title.replace(/^Money: /, ""))}</span></span>${icon("chevron-right")}</a>`).join("")}</div>
        <div class="mny-chart-note">Each is a watch: pause it or change what it waits for on the Watches page.</div>`;
    }

    function billsHtml() {
      const b = got("bills"), err = failed("bills");
      const hd = b ? C.billsHeader(b) : null;
      const head = `<div class="mny-card-head"><span>What you pay for</span>${hd ? `<span class="mny-head-num">${amt(hd.monthly, { sign: "none", cents: false })}<em>/ month</em></span>` : ""}</div>`;
      if (err) return `${head}<div class="mny-empty">${esc(err)}</div>`;
      if (!b) return head + rowsSkel(6);
      if (!(b.sections || []).length) return `${head}<div class="mny-empty">No regular charges found yet. A subscription or a standing order shows up after three regular charges, a yearly one after its second renewal.</div>`;
      const sub = `<div class="mny-head-sub">${whole(hd.yearly, { sign: "none" })} a year${hd.share ? ` · ${esc(hd.share)}` : ""} · recurring and yearly charges</div>`;
      const day = today();
      const item = (x) => {
        const t = C.billText(x, day);
        const meta = [t.words, t.next, t.account].filter(Boolean).join(" · ");
        return `<div class="mny-bl-row">
          <button class="mny-sub" data-merchant="${esc(x.merchant)}" title="See every charge">
            <span class="mny-sub-main"><bdi dir="auto" class="mny-sub-name">${esc(x.merchant)}</bdi>
              <span class="mny-sub-meta" dir="ltr">${heb(meta)}</span>
              ${t.price || t.variable ? `<span class="mny-bl-chips">${t.price ? `<span class="mny-flag ${t.up ? "up" : "down"}">${icon(t.up ? "arrow-up-right" : "arrow-down-right")}${esc(t.price)}</span>` : ""}${t.variable ? `<span class="mny-flag var" title="The amount changes from charge to charge: this is the typical one">varies</span>` : ""}</span>` : ""}</span>
            <span class="mny-sub-amt"><span>${amt(x.monthly, { sign: "none", cents: "auto" })}<em>/ month</em></span>
              <span class="mny-sub-mo">${C.moneyText(x.yearly, { sign: "none", cents: false })} a year</span></span></button>
          ${x.saving ? `<button class="mny-link mny-bl-save" data-save-open="${esc(x.saving.key)}">${icon("piggy-bank")}<span dir="ltr">Ways to save: ${heb(x.saving.title)}</span></button>` : ""}
        </div>`;
      };
      return head + sub + `<div class="mny-bl-secs">${b.sections.map((sec) => {
        const shut = S.billsCollapsed.has(sec.key);
        const id = `mny-bl-${esc(sec.key)}`;
        return `<div class="mny-bl-sec">
          <button class="mny-bl-head" data-bills-section="${esc(sec.key)}" aria-expanded="${!shut}"${shut ? "" : ` aria-controls="${id}"`}>
            ${icon(shut ? "chevron-right" : "chevron-down")}<span class="mny-bl-label">${esc(sec.label)}</span><span class="mny-sv-count">${sec.items.length}</span>
            <span class="mny-bl-sum">${whole(sec.monthly, { sign: "none" })}<em>/ month</em> · ${whole(sec.yearly, { sign: "none" })}<em>/ year</em></span></button>
          ${shut ? "" : `<div class="mny-subs-list" id="${id}">${sec.items.map(item).join("")}</div>`}</div>`;
      }).join("")}</div>`;
    }

    function affordHtml() {
      const a = S.afford;
      const head = `<div class="mny-card-head"><span>Can I afford it?</span></div>`;
      const on = a.on === "bank" ? "bank" : "card";
      const form = `<form class="mny-af-form" data-afford-form novalidate>
          <label class="mny-af-f"><span>Amount (${esc(C.currencySymbol())})</span>
            <input class="form-control" name="amount" inputmode="numeric" autocomplete="off" placeholder="1500" data-keep="af-amount" data-afford-field="amount" value="${esc(a.amount)}"></label>
          <label class="mny-af-f"><span>Payments</span>
            <input class="form-control" name="payments" type="number" min="1" max="36" step="1" inputmode="numeric" data-keep="af-payments" data-afford-field="payments" value="${esc(a.payments)}"></label>
          <label class="mny-af-f"><span>Date</span>
            <input class="form-control" name="date" type="date" data-keep="af-date" data-afford-field="date" value="${esc(a.date || today())}"></label>
          <label class="mny-af-f"><span>What is it? <span class="mny-muted">optional</span></span>
            <input class="form-control" name="label" maxlength="60" autocomplete="off" placeholder="A new sofa" data-keep="af-label" data-afford-field="label" value="${esc(a.label)}"></label>
          <div class="mny-af-f paid"><span id="mny-af-on-l">Paid</span>
            <span class="mny-seg" role="radiogroup" aria-labelledby="mny-af-on-l">${[["card", "On the card"], ["bank", "From the bank"]].map(([k, l]) =>
              `<button type="button" role="radio" aria-checked="${on === k}" class="${on === k ? "on" : ""}" data-afford-on="${k}">${l}</button>`).join("")}</span></div>
          <button class="btn-primary mny-af-go" type="submit"${a.busy ? " disabled" : ""}>${a.busy ? `<span class="mny-spin"></span><span>Checking…</span>` : `${icon("scale")}<span>Check</span>`}</button>
        </form>`;
      let out = "";
      if (a.error) out = `<div class="mny-af-err" role="alert">${icon("circle-alert")}<span>${esc(a.error)}</span></div>`;
      else if (a.result) {
        const t = C.affordText(a.result, today());
        const ic = t.tone === "good" ? "circle-check" : t.tone === "warn" ? "circle-alert" : "octagon-alert";
        out = `<div class="mny-af-verdict tone-${t.tone}">${icon(ic)}<span>${a.resultLabel ? `<span class="mny-af-what" dir="auto">${esc(a.resultLabel)}</span>` : ""}<strong>${esc(t.text)}</strong></span></div>
          <ul class="mny-af-lines"><li>${esc(t.payments)}</li><li>${esc(t.drop)}</li>${t.payday ? `<li>${esc(t.payday)}</li>` : ""}</ul>
          ${t.end ? `<div class="mny-chart-note">${esc(t.end)}</div>` : ""}`;
      }
      return head + form + `<div class="mny-af-out" aria-live="polite">${out}</div>`;
    }

    function plansHtml() {
      const r = got("recurring"), b = got("balance");
      const head = `<div class="mny-card-head"><span>Installments and income</span></div>`;
      if (!r || !b) return head + rowsSkel(3);
      const plans = (b.forecast && b.forecast.plans) || [];
      const income = r.income || [];
      const pRow = (p) => {
        const pt = C.planText(p, today());
        return `<button class="mny-sub" data-merchant="${esc(p.merchant)}" title="See every charge">
          <span class="mny-sub-main"><bdi dir="auto" class="mny-sub-name">${esc(p.merchant)}</bdi>
            <span class="mny-sub-meta">${esc([pt.left, pt.next, C.accountName(acctOf(p.account_id))].filter(Boolean).join(" · "))}</span></span>
          <span class="mny-sub-amt"><span>${amt(p.left, { sign: "none" })}<em>to go</em></span>
            <span class="mny-sub-mo">${esc(C.money(p.amount, { sign: "none" }))} a payment</span></span></button>`;
      };
      const iRow = (x) => {
        const ca = C.cadenceAmount(x);
        const meta = [C.cadenceLabel(x.cadence), x.next_date ? `next ${C.shortDate(x.next_date, today())}` : "", C.accountName(acctOf(x.account_id)) || x.account_label].filter(Boolean).join(" · ");
        return `<button class="mny-sub" data-merchant="${esc(x.merchant)}" title="See every payment">
          <span class="mny-sub-main"><bdi dir="auto" class="mny-sub-name">${esc(x.merchant)}</bdi><span class="mny-sub-meta">${esc(meta)}</span></span>
          <span class="mny-sub-amt in"><span><bdi dir="ltr" class="mny-amt">+${esc(ca.amount)}</bdi><em>${esc(ca.per)}</em></span>
            ${ca.monthly ? `<span class="mny-sub-mo">${esc(ca.monthly)}</span>` : ""}</span></button>`;
      };
      const section = (label, rows, empty) => `<div class="mny-sub-label">${label}</div>${rows.length ? `<div class="mny-subs-list">${rows.join("")}</div>` : `<div class="mny-empty slim">${empty}</div>`}`;
      return head + section("Installment plans", plans.map(pRow), "No installment plan running.")
        + section("Regular income", income.map(iRow), "No regular income found yet. It shows up after three regular payments.");
    }

    // ---- month by month (Where it went) and the bank balance (Plan) ----

    function cfHtml() {
      const cf = got("cashflow");
      const head = `<div class="mny-card-head"><span>Month by month</span><span class="mny-head-hint">in and out, 12 months to ${esc(C.monthLabel(S.month, { short: true }))}</span></div>`;
      if (!cf) return head + `<div class="mny-chart-skel dn-shimmer"></div>`;
      if (!cf.months.some((m) => m.income || m.spent || m.set_aside)) return `${head}<div class="mny-empty">Nothing in or out in these 12 months yet.</div>`;
      return head + `<div class="mny-chart-wrap" id="mny-cf-wrap"></div><div class="mny-legend wrap" id="mny-cf-legend"></div>
        <div class="mny-cf-totals">${esc(C.cashflowTotalsText(cf))}</div>
        <div class="mny-chart-note">Income above the line; spending below it — fixed, yearly, everyday and one-offs. Money set aside is the thin bar beside: not spending. Click a month to open it.</div>`;
    }

    function drawCf() {
      const wrap = $("mny-cf-wrap");
      const cf = got("cashflow");
      if (!wrap || !cf) return;
      const narrow = (wrap.clientWidth || 600) < 480;
      const g = C.cashflowGeometry(cf, { width: width(wrap), height: narrow ? 210 : 250, left: narrow ? 44 : 52 });
      const bars = g.bars.map((b, i) => {
        const sel = b.month === S.month;
        const segs = [b.income, ...b.segments, b.setAside].filter(Boolean).map((s) => `<path class="cf-${s.key}" d="${C.barPath(s)}"/>`).join("");
        return `<g class="mny-bar${sel ? " sel" : ""}${b.complete ? "" : " partial"}" data-i="${i}">${segs}
          ${sel ? `<rect class="mny-bar-sel" x="${b.slotX + 1}" y="${g.T - 4}" width="${b.slotW - 2}" height="${g.plotH + 8}" rx="4"/>` : ""}</g>`;
      }).join("");
      const net = g.netPath ? `<path class="mny-net-line" d="${g.netPath}"/>${g.bars.filter((b) => b.net.show)
        .map((b) => `<circle class="mny-net-dot${b.net.v < 0 ? " neg" : ""}" cx="${b.net.cx}" cy="${b.net.cy}" r="${b.net.v ? 4 : 2.5}"/>`).join("")}` : "";
      const hits = g.bars.map((b, i) => `<rect class="mny-hit" data-month-bar="${b.month}" data-i="${i}" x="${b.slotX}" y="0" width="${b.slotW}" height="${g.H}"/>`).join("");
      const xl = g.xLabels.filter((l) => l.show).map((l) => `<text class="mny-axis${l.month === S.month ? " sel" : ""}" x="${l.x}" y="${g.H - 6}" text-anchor="middle">${esc(l.text)}</text>`).join("");
      wrap.innerHTML = `<svg viewBox="0 0 ${g.W} ${g.H}" height="${g.H}" role="img" aria-label="Money in and out per month for 12 months">${gridY(g, g.ticks)}${bars}${net}${xl}${hits}</svg><div class="mny-tip hidden"></div>`;
      $("mny-cf-legend").innerHTML = g.legend.map((l) => `<span><i class="mny-key ${l.key === "net" ? "net" : `sq cf-${l.key}`}"></i>${esc(l.label)}</span>`).join("");
      const svg = wrap.querySelector("svg"), tip = wrap.querySelector(".mny-tip");
      const line = (cls, label, v, o = {}) => (v ? `<span><i class="mny-key sq cf-${cls}"></i>${esc(label)} ${amt(v, { sign: "none", ...o })}</span>` : "");
      svg.addEventListener("pointermove", (ev) => {
        const hit = ev.target.closest("[data-month-bar]");
        svg.querySelectorAll(".mny-bar.hover").forEach((n) => n.classList.remove("hover"));
        if (!hit) { tip.classList.add("hidden"); return; }
        const i = +hit.dataset.i, b = g.bars[i], m = cf.months[i];
        svg.querySelector(`.mny-bar[data-i="${i}"]`)?.classList.add("hover");
        tip.innerHTML = `<strong>${esc(m.label)}${m.complete ? "" : " · so far"}</strong>
          ${line("income", "Income", m.income)}${line("fixed", "Fixed", m.fixed)}${line("yearly", "Yearly", m.yearly)}
          ${line("everyday", "Everyday", m.everyday)}${line("one_off", "One-off", m.one_off)}${line("set_aside", "Set aside", m.set_aside)}
          <span><i class="mny-key net"></i>Net ${amt(m.net, { sign: "plus" })}</span>
          ${m.savings_rate != null ? `<span class="mny-muted">${m.savings_rate >= 0 ? `Kept ${Math.round(m.savings_rate * 100)}% of income` : "More out than in"}</span>` : ""}`;
        placeTip(tip, svg, g, b.cx);
      });
      svg.addEventListener("pointerleave", () => { tip.classList.add("hidden"); svg.querySelectorAll(".mny-bar.hover").forEach((n) => n.classList.remove("hover")); });
    }

    function balHtml() {
      const seg = `<span class="mny-seg" role="radiogroup" aria-label="Forecast horizon">${HORIZONS.map(([d, label]) =>
        `<button role="radio" aria-checked="${S.horizon === d}" class="${S.horizon === d ? "on" : ""}" data-horizon="${d}">${label}</button>`).join("")}</span>`;
      const head = `<div class="mny-card-head"><span>Bank balance</span>${seg}</div>`;
      const b = got("balance");
      if (!b) return head + `<div class="mny-chart-skel dn-shimmer"></div>`;
      if (!b.history.length && !b.forecast) return `${head}<div class="mny-empty">Add a bank account to see its balance and where it's heading.</div>`;
      const fc = b.forecast;
      const now = fc ? fc.balance : b.history[b.history.length - 1].balance;
      const low = fc && fc.low_point;
      const last = fc && fc.series.length ? fc.series[fc.series.length - 1] : null;
      return head + `<div class="mny-bal-now">${amt(now)} now${last ? ` · about ${whole(last.balance)} on ${esc(C.shortDate(last.date, today()))}` : ""}
          ${low ? `<span class="mny-bal-lowtxt">lowest ${whole(low.balance)} on ${esc(C.shortDate(low.date, today()))}</span>` : ""}</div>
        <div class="mny-chart-wrap" id="mny-bal-wrap"></div>
        <div class="mny-legend wrap"><span><i class="mny-key bal"></i>Balance</span>${fc ? `<span><i class="mny-key bal fc"></i>Forecast</span><span><i class="mny-key band bal"></i>Likely range</span>` : ""}</div>
        ${fc ? `<div class="mny-chart-note">${esc(C.forecastNote(fc))}</div>` : ""}`;
    }

    function drawBal() {
      const wrap = $("mny-bal-wrap");
      const b = got("balance");
      if (!wrap || !b) return;
      const narrow = (wrap.clientWidth || 600) < 480;
      const g = C.balanceGeometry(b, { width: width(wrap), height: narrow ? 190 : 220, left: narrow ? 46 : 56, historyDays: S.horizon });
      if (!g) { wrap.innerHTML = ""; return; }
      const xl = g.xLabels.filter((l) => l.show).map((l) => `<text class="mny-axis" x="${l.x}" y="${g.H - 6}" text-anchor="middle">${esc(l.text)}</text>`).join("");
      const low = g.low ? `<circle class="mny-bal-low" cx="${g.low.x}" cy="${g.low.y}" r="4.5"/>
        <text class="mny-axis low" x="${g.low.x}" y="${Math.min(g.H - g.B - 4, g.low.y + 16)}" text-anchor="${g.low.x > g.W - 90 ? "end" : g.low.x < g.L + 60 ? "start" : "middle"}">lowest ${esc(C.compact(g.low.balance))}</text>` : "";
      wrap.innerHTML = `<svg viewBox="0 0 ${g.W} ${g.H}" height="${g.H}" role="img" aria-label="Bank balance: the past and the forecast">
          ${gridY(g, g.ticks)}${xl}
          ${g.band ? `<path class="mny-bal-band" d="${g.band}"/>` : ""}
          <line class="mny-today" x1="${g.today.x}" x2="${g.today.x}" y1="${g.T}" y2="${g.H - g.B}"/>
          <text class="mny-axis today" x="${g.today.x}" y="${g.T - 3}" text-anchor="middle">today</text>
          ${g.history ? `<path class="mny-bal-line" d="${g.history}"/>` : ""}
          ${g.forecast ? `<path class="mny-bal-line fc" d="${g.forecast}"/>` : ""}
          ${low}${crossHtml(g)}
        </svg><div class="mny-tip hidden"></div>`;
      hoverPoints(wrap, g);
    }

    // ================================ Investments ================================

    function investments(el) {
      const p = got("portfolio");
      if (!p) {
        el.innerHTML = `<div class="mny-tiles">${`<div class="mny-tile dn-row mny-skel dn-shimmer"></div>`.repeat(4)}</div>
          <div class="mny-cols inv"><div class="mny-col">${skelCard("Portfolio value")}</div><div class="mny-col">${skelCard("Allocation", rowsSkel(4))}</div></div>`;
        return;
      }
      if (!p.accounts.length) {
        el.innerHTML = `<section class="mny-card"><div class="mny-empty">No investment account yet. Add your investment account under Banks &amp; cards (a provider addon brings it):
          its holdings, their value and the account's activity show up here after the first sync.</div></section>`;
        return;
      }
      el.innerHTML = `<div class="mny-tiles">${invTilesHtml(C.portfolioTiles(p, Date.now()))}</div>
        <div class="mny-cols inv">
          <div class="mny-col">
            <section class="mny-card mny-inv-chart o1" aria-label="Portfolio value">${invChartHtml(p)}</section>
            <section class="mny-card mny-holdings o3" aria-label="Holdings">${holdingsHtml(p)}</section>
          </div>
          <div class="mny-col">
            <section class="mny-card mny-alloc o2" aria-label="Allocation">${allocHtml(p)}</section>
            <section class="mny-card mny-trades o4" aria-label="Activity">${tradesHtml(p)}</section>
          </div>
        </div>
        <div class="mny-chart-note mny-inv-note">${icon("eye", "mny-ts-i")}Read-only: Dana signs in as a view-only device and never places orders.</div>`;
      drawInv();
    }

    function invTilesHtml(t) {
      const signed = (v, o = {}) => (v == null ? `<span class="mny-muted">—</span>` : amt(v, { sign: "plus", cents: false, ...o }));
      return `<div class="mny-tile dn-row"><span class="mny-tl">Portfolio value</span>
          <span class="mny-tv">${whole(t.value.value)}</span><span class="mny-ts">${esc(t.value.sub)}</span></div>
        <div class="mny-tile dn-row"><span class="mny-tl">Today</span>
          <span class="mny-tv ${t.today.tone}">${signed(t.today.value, { cents: true })}</span><span class="mny-ts">${esc(t.today.sub)}</span></div>
        <div class="mny-tile dn-row"><span class="mny-tl">Profit</span>
          <span class="mny-tv ${t.profit.tone}">${signed(t.profit.value)}</span><span class="mny-ts">${esc(t.profit.sub)}</span></div>
        <div class="mny-tile dn-row"><span class="mny-tl">Cash</span>
          <span class="mny-tv">${whole(t.cash.value)}</span><span class="mny-ts">${esc(t.cash.sub || "not invested")}</span></div>`;
    }

    function invChartHtml(p) {
      const seg = `<span class="mny-seg" role="radiogroup" aria-label="Range">${INV_RANGES.map(([d, label]) =>
        `<button role="radio" aria-checked="${S.invDays === d}" class="${S.invDays === d ? "on" : ""}" data-inv-range="${d}">${label}</button>`).join("")}</span>`;
      const head = `<div class="mny-card-head"><span>Portfolio value</span>${seg}</div>`;
      const g = C.valueGeometry(p.history, { days: S.invDays, flows: p.flows });
      if (!g) return `${head}<div class="mny-empty">The value over time shows up after the next sync.</div>`;
      const change = C.valueChangeText(g, today());
      return `${head}${change ? `<div class="mny-bal-now">${esc(change)}</div>` : ""}<div class="mny-chart-wrap" id="mny-inv-wrap"></div>
        ${g.marks.length ? `<div class="mny-legend wrap"><span><i class="mny-key bal"></i>Value</span><span><i class="mny-key inv-flow"></i>Money put in or taken out</span></div>` : ""}
        <div class="mny-chart-note">The account's value each day, as the site reports it.</div>`;
    }

    function drawInv() {
      const wrap = $("mny-inv-wrap");
      const p = got("portfolio");
      if (!wrap || !p) return;
      const narrow = (wrap.clientWidth || 600) < 480;
      const g = C.valueGeometry(p.history, { width: width(wrap), height: narrow ? 190 : 230, left: narrow ? 46 : 56, days: S.invDays, flows: p.flows });
      if (!g) { wrap.innerHTML = ""; return; }
      const xl = g.xLabels.filter((l) => l.show).map((l) => `<text class="mny-axis" x="${l.x}" y="${g.H - 6}" text-anchor="middle">${esc(l.text)}</text>`).join("");
      const last = g.points[g.points.length - 1];
      wrap.innerHTML = `<svg viewBox="0 0 ${g.W} ${g.H}" height="${g.H}" role="img" aria-label="Portfolio value over time">
          ${gridY(g, g.ticks)}${xl}
          ${g.area ? `<path class="mny-inv-area" d="${g.area}"/>` : ""}
          <path class="mny-bal-line" d="${g.line}"/>
          <circle class="mny-inv-last" cx="${last.x}" cy="${last.y}" r="3.5"/>
          ${g.marks.map((m) => `<circle class="mny-inv-flow${m.flow < 0 ? " out" : ""}" cx="${m.x}" cy="${m.y}" r="4.5"/>`).join("")}
          ${crossHtml(g)}
        </svg><div class="mny-tip hidden"></div>`;
      hoverPoints(wrap, g, (pt) => `<strong>${esc(C.longDate(pt.date))}</strong><span>Value ${whole(pt.value)}</span>${
        pt.flow ? `<span class="mny-muted">${pt.flow > 0 ? "Put in" : "Taken out"} ${C.moneyText(Math.abs(pt.flow), { cents: false })}</span>` : ""}`);
    }

    function allocHtml(p) {
      const slices = C.allocationSlices(p.allocation, 8);
      const head = `<div class="mny-card-head"><span>Allocation</span></div>`;
      if (!slices.length) return `${head}<div class="mny-empty">Nothing held yet.</div>`;
      const bar = `<div class="mny-alloc-bar" role="img" aria-label="Allocation: ${esc(slices.map((a) => `${C.isolateHebrew(a.name)} ${a.text}`).join(", "))}">${
        slices.map((a) => `<span class="inv-${a.slot}" style="width:${a.width}%" title="${esc(a.name)} · ${esc(a.text)}"></span>`).join("")}</div>`;
      const rows = slices.map((a) => `<li><i class="mny-key sq inv-${a.slot}"></i><bdi dir="auto" class="mny-alloc-name">${esc(a.name)}</bdi>
          <span class="mny-alloc-pct">${esc(a.text)}</span><span class="mny-alloc-v">${whole(a.value)}</span></li>`).join("");
      return `${head}${bar}<ul class="mny-alloc-list">${rows}</ul>`;
    }

    function holdingsHtml(p) {
      const total = (p.total && p.total.value) || 0;
      const count = p.accounts.reduce((n, a) => n + a.holdings.length, 0);
      const head = `<div class="mny-card-head"><span>Holdings</span><span class="mny-head-hint">${count} ${count === 1 ? "security" : "securities"}</span></div>`;
      const row = (h) => {
        const meta = [h.quantity != null ? `${C.quantityText(h.quantity)} × ${C.unitPrice(h.price, h.currency)}` : "",
                      h.currency && C.currencyCode(h.currency) !== C.currency() ? h.currency : "",
                      total && h.value ? `${C.pctText((h.value / total) * 100, { sign: "none", digits: 1 })} of the portfolio` : "",
                      h.security ? `#${h.security}` : ""].filter(Boolean).join(" · ");
        const tone = h.profit == null || h.profit === 0 ? "" : h.profit < 0 ? "neg" : "in";
        return `<div class="mny-hold">
          <span class="mny-hold-main"><bdi dir="auto" class="mny-hold-name">${esc(h.name || `Security #${h.security}`)}</bdi><span class="mny-hold-meta">${esc(meta)}</span></span>
          <span class="mny-hold-num"><span>${h.value != null ? whole(h.value) : `<span class="mny-muted">—</span>`}</span>
            ${h.profit != null ? `<span class="mny-hold-pl ${tone}">${amt(h.profit, { sign: "plus", cents: false })}${h.profit_pct != null ? ` · ${esc(C.pctText(h.profit_pct))}` : ""}</span>` : ""}</span>
        </div>`;
      };
      const many = p.accounts.length > 1;
      const body = p.accounts.map((a) => `${many ? `<div class="mny-sub-label">${esc(C.accountName({ ...a, kind: "investment" }))} · ${C.moneyText(a.value, { cents: false })}</div>` : ""}${
        a.holdings.length ? a.holdings.map(row).join("") : `<div class="mny-empty slim">No holdings in this account.</div>`}`).join("");
      return head + body;
    }

    function tradesHtml(p) {
      const head = `<div class="mny-card-head"><span>Activity</span><span class="mny-head-hint">buys, sells, dividends, tax</span></div>`;
      if (!p.trades.length) return `${head}<div class="mny-empty">No activity in the last year.</div>`;
      return head + `<div class="mny-trade-list">${p.trades.map((t) => {
        const x = C.tradeText(t, today());
        return `<div class="mny-trade">
          <span class="mny-hold-main"><span class="mny-hold-name"><bdi dir="auto">${esc(x.title)}</bdi>${x.name ? ` <span class="mny-muted">·</span> <bdi dir="auto">${esc(x.name)}</bdi>` : ""}</span>
            <span class="mny-hold-meta">${x.meta.map((m) => `<bdi dir="auto">${esc(m)}</bdi>`).join(" · ")}</span></span>
          <span class="mny-trade-amt ${x.tone}">${x.amount ? amt(x.amount, { sign: "plus" }) : ""}</span>
        </div>`;
      }).join("")}</div>`;
    }

    // ================================ Meal card ================================

    function meals(el) {
      const m = got("meals");
      if (!m) {
        el.innerHTML = `<div class="mny-tiles">${`<div class="mny-tile dn-row mny-skel dn-shimmer"></div>`.repeat(4)}</div>
          <div class="mny-cols inv"><div class="mny-col">${skelCard("Cycles", rowsSkel(6))}</div><div class="mny-col">${skelCard("Places", rowsSkel(5))}</div></div>`;
        return;
      }
      const t = C.mealTiles(m, today());
      if (!t) {
        el.innerHTML = `<section class="mny-card"><div class="mny-empty">No meal card yet. Add your meal card under Banks &amp; cards (a provider addon brings it):
          its budget, what is left and every meal show up here after the first sync.</div></section>`;
        return;
      }
      el.innerHTML = `<div class="mny-tiles">${mealTilesHtml(t)}</div>
        <div class="mny-cols inv">
          <div class="mny-col">
            <section class="mny-card o1" aria-label="Cycles">${mealCyclesHtml(m)}</section>
            <section class="mny-card o3" aria-label="Latest meals">${mealListHtml(m)}</section>
          </div>
          <div class="mny-col">
            <section class="mny-card o2" aria-label="Places">${mealPlacesHtml(m)}</section>
          </div>
        </div>
        <div class="mny-chart-note mny-inv-note">${icon("info", "mny-ts-i")}The budget is your employer's money and never counts as your spending; only the part beyond it, on your own card, does.</div>`;
    }

    function mealTilesHtml(t) {
      return `<div class="mny-tile dn-row"><span class="mny-tl">Left this cycle</span>
          <span class="mny-tv">${whole(t.left.value)}</span><span class="mny-ts">${esc(t.left.sub)}</span></div>
        <div class="mny-tile dn-row"><span class="mny-tl">Pace</span>
          <span class="mny-tv ${t.pace.tone}">${esc(t.pace.text)}</span><span class="mny-ts">${esc(t.pace.sub)}</span></div>
        <div class="mny-tile dn-row"><span class="mny-tl">On your card</span>
          <span class="mny-tv">${whole(t.card.value)}</span><span class="mny-ts">${esc(t.card.sub)}</span></div>
        <div class="mny-tile dn-row"><span class="mny-tl">Meals</span>
          <span class="mny-tv">${esc(String(t.count.value))}</span><span class="mny-ts">${esc(t.count.sub)}</span></div>`;
    }

    function mealCyclesHtml(m) {
      const bars = C.mealCycleBars(m.cycles, today());
      const head = `<div class="mny-card-head"><span>Cycles</span><span class="mny-head-hint">newest first</span></div>`;
      if (!bars.length) return `${head}<div class="mny-empty">No meals yet.</div>`;
      const rows = bars.slice().reverse().map((b) => `<div class="mny-ml-cycle">
          <div class="mny-ml-top"><span class="mny-ml-label">${esc(b.label)}</span>
            <span class="mny-ml-sum">${whole(b.budget)}${b.card ? ` <span class="mny-ml-over">+ ${amt(b.card, { sign: "none" })}</span>` : ""}</span></div>
          <div class="mny-ml-bar" role="img" aria-label="${esc(`${b.label}: ${C.moneyText(b.budget, { cents: false })} from the budget${b.card ? `, ${C.moneyText(b.card)} on your card` : ""}`)}">
            <span class="b" style="width:${b.budgetPct.toFixed(1)}%"></span>${b.card ? `<span class="c" style="width:${Math.max(1, b.cardPct).toFixed(1)}%"></span>` : ""}</div>
          <div class="mny-ml-meta">${b.count} ${b.count === 1 ? "meal" : "meals"}${b.billed ? ` · ${b.txn
            ? `<button class="mny-link" data-link-view="transactions" data-link-id="${esc(b.txn)}">${esc(b.billed)}</button>` : esc(b.billed)}` : ""}</div>
        </div>`).join("");
      return `${head}<div class="mny-legend"><span><i class="mny-key sq ml-b"></i>From the budget</span><span><i class="mny-key sq ml-c"></i>On your card</span></div>${rows}`;
    }

    function mealPlacesHtml(m) {
      const head = `<div class="mny-card-head"><span>Places</span><span class="mny-head-hint">most visits first</span></div>`;
      if (!m.places.length) return `${head}<div class="mny-empty">No meals yet.</div>`;
      const kinds = m.kinds.length > 1 ? `<div class="mny-ml-kinds">${m.kinds.map((k) => `<span>${esc(k.label)}: ${k.count} · ${whole(k.total)}</span>`).join("")}</div>` : "";
      return head + kinds + m.places.map((p) => `<div class="mny-hold">
          <span class="mny-hold-main"><bdi dir="auto" class="mny-hold-name">${esc(p.place)}</bdi><span class="mny-hold-meta">${p.count} ${p.count === 1 ? "visit" : "visits"}</span></span>
          <span class="mny-hold-num"><span>${whole(p.total)}</span></span></div>`).join("");
    }

    function mealListHtml(m) {
      const head = `<div class="mny-card-head"><span>Latest meals</span></div>`;
      if (!m.meals.length) return `${head}<div class="mny-empty">No meals yet.</div>`;
      return head + `<div class="mny-trade-list">${m.meals.map((x) => {
        const time = C.timeOf(x.occurred_at);
        const meta = [C.shortDate(x.date, today()) + (time ? `, ${time}` : ""), x.order_type === "delivery" ? "Delivery" : "",
                      x.card_paid ? `${C.moneyText(x.card_paid)} on your card` : "", x.active ? "" : "Cancelled"].filter(Boolean).join(" · ");
        return `<div class="mny-trade${x.active ? "" : " gone"}">
          <span class="mny-hold-main"><bdi dir="auto" class="mny-hold-name">${esc(x.place || "—")}</bdi><span class="mny-hold-meta">${esc(meta)}</span></span>
          <span class="mny-trade-amt">${amt(x.total, { sign: "none" })}</span></div>`;
      }).join("")}</div>`;
    }

    // ================================ Save ================================

    function save(el) {
      const sv = got("savings");
      if (!sv) {
        el.innerHTML = `<div class="mny-hero"><div class="mny-hero-skel dn-shimmer"></div><div class="mny-hero-skel sub dn-shimmer"></div></div>
          <div class="mny-cols sv"><div class="mny-col">${skelCard("Ways to save", rowsSkel(5))}</div><div class="mny-col">${skelCard("Spending to watch", rowsSkel(3))}</div></div>`;
        return;
      }
      const day = sv.as_of || today();
      const h = C.saveHeadline(sv, day);
      const parts = C.saveSections(sv.items, day);
      el.innerHTML = `<div class="mny-hero">
          <h2 class="mny-hero-title">${h.amount ? `<span class="mny-hero-amt">${esc(h.amount)}</span> ${esc(h.words)}` : `<span class="mny-hero-plain">${esc(h.words)}</span>`}</h2>
          <p class="mny-hero-sub">${esc(h.sub)}</p></div>
        <div class="mny-cols sv">${parts.map((p, i) => `<div class="mny-col"><section class="mny-sv-part o${i + 1}" aria-label="${esc(p.label)}">${partHtml(p, day)}</section></div>`).join("")}</div>`;
    }

    function partHtml(p, day) {
      const head = `<h2 class="mny-sv-part-head"><span>${esc(p.label)}</span><span class="mny-head-hint">${p.count ? `${p.count}` : ""}</span></h2>`;
      if (!p.count) {
        return `${head}<div class="mny-card mny-empty">${p.group === "watch" ? "Nothing in your spending stands out right now." : "No ways to save found right now."} Dana looks again after every sync.</div>`;
      }
      return head + p.sections.map((s) => {
        const id = `${p.group}:${s.key}`;
        const shut = S.saveCollapsed.has(id);
        return `<div class="mny-sv-sec-wrap">
          <button class="mny-sv-sec-head" data-save-section="${esc(id)}" aria-expanded="${!shut}">${icon(shut ? "chevron-right" : "chevron-down")}<span>${esc(s.label)}</span><span class="mny-sv-count">${s.items.length}</span></button>
          ${shut ? "" : `<div class="mny-sv-list">${s.items.map((it) => cardHtml(it, s.key, day)).join("")}</div>`}</div>`;
      }).join("");
    }

    function cardHtml(it, section, day) {
      const open = S.saveOpen === it.key;
      const k = esc(it.key);
      const bid = `mny-svb-${++svSeq}`;
      const chip = C.savingChip(it), effort = C.effortText(it.effort), basis = C.basisChip(it), line = C.statusLine(it, day);
      const chips = [
        chip ? `<span class="mny-sv-chip ${chip.kind}" title="${esc(chip.title)}">${esc(chip.text)}</span>` : "",
        effort ? `<span class="mny-sv-chip">${icon(EFFORT_ICONS[it.effort.how] || "clock")}<span>${esc(effort)}</span></span>` : "",
        basis ? `<span class="mny-sv-chip basis" title="${esc(basis.title)}">${esc(basis.text)}</span>` : "",
        it.timing && it.timing.label ? `<span class="mny-sv-chip when">${icon("calendar")}<span dir="ltr">${heb(it.timing.label)}</span></span>` : "",
        it.new && it.status === "open" ? `<span class="mny-badge b-new">New</span>` : "",
      ].join("");
      const notes = [
        line ? `<span class="mny-sv-status st-${esc(it.status)}">${esc(line)}</span>` : "",
        it.active === false ? `<span class="mny-sv-gone">${icon("eye-off")}Dana no longer sees this</span>` : "",
      ].join("");
      // Watching shows the target's progress and Done / In progress the outcome without opening the card.
      const tp = !open && it.target ? C.targetProgress(it.target) : null;
      const oc = !open && (section === "done" || section === "doing") ? C.outcomeText(it.outcome) : null;
      const glance = tp ? `<span class="mny-sv-glance"><span class="mny-sv-bar sm${tp.over ? " over" : ""}"><span style="width:${tp.bar}%"></span></span>
          <span>${esc(tp.text)}${tp.track ? ` · <span class="mny-sv-track tone-${tp.tone}">${esc(tp.track)}</span>` : ""}${tp.left ? ` · ${esc(tp.left)}` : ""}</span></span>`
        : oc ? `<span class="mny-sv-glance oc tone-${oc.tone}">${icon(oc.tone === "good" ? "circle-check" : oc.tone === "warn" ? "circle-alert" : "hourglass")}<span>${esc(oc.title)}${oc.sub ? ` · ${esc(oc.sub)}` : ""}</span></span>` : "";
      // The user's choices keep their way back on the card itself, not only inside it.
      const quick = section === "choices" && !open ? `<div class="mny-sv-quick">${actionsHtml(it, true)}</div>` : "";
      return `<article class="mny-sv${open ? " open" : ""}${it.active === false ? " inactive" : ""}" data-sv="${k}">
        <div class="mny-sv-row">
          <button class="mny-sv-head" data-save-toggle="${k}" aria-expanded="${open}"${open ? ` aria-controls="${bid}"` : ""}>
            <span class="mny-sv-icon g-${it.group === "watch" ? "watch" : "save"}">${icon(SAVE_ICONS[it.type] || "lightbulb")}</span>
            <span class="mny-sv-main">
              <span class="mny-sv-title" dir="ltr">${heb(it.title)}</span>
              ${it.summary ? `<span class="mny-sv-sum" dir="ltr">${heb(it.summary)}</span>` : ""}
              ${chips ? `<span class="mny-sv-chips">${chips}</span>` : ""}
              ${glance}${notes ? `<span class="mny-sv-notes">${notes}</span>` : ""}
            </span>
            ${icon(open ? "chevron-up" : "chevron-down", "mny-chev")}
          </button>${quick}
        </div>
        ${open ? `<div class="mny-sv-body" id="${bid}">${bodyHtml(it, day)}</div>` : ""}
      </article>`;
    }

    function bodyHtml(it, day) {
      const out = [];
      const sec = (label, html, cls = "") => `<div class="mny-sv-sec${cls ? " " + cls : ""}"><div class="mny-d-label">${esc(label)}</div>${html}</div>`;
      const oc = C.outcomeText(it.outcome);
      if (oc) {
        out.push(`<div class="mny-sv-outcome tone-${oc.tone}">${icon(oc.tone === "good" ? "circle-check" : oc.tone === "warn" ? "circle-alert" : "hourglass")}
          <span><strong>${esc(oc.title)}</strong>${oc.sub ? ` · ${esc(oc.sub)}` : ""}${oc.detail ? `<span class="mny-sv-od" dir="ltr">${heb(oc.detail)}</span>` : ""}</span></div>`);
      }
      if (it.group === "watch" && (it.target || S.saveTarget === it.key)) out.push(sec("Monthly target", targetHtml(it)));
      const ev = it.evidence || {};
      const lines = ev.lines || [];
      const sp = C.seriesSpark(ev.series, { width: 180, height: 44 }, day);
      const link = C.savingLink(ev.link);
      if (lines.length || sp || link) {
        out.push(sec("Why", `<div class="mny-sv-ev">
          ${sp ? `<figure class="mny-sv-spark"><svg viewBox="0 0 ${sp.W} ${sp.H}" width="${sp.W}" height="${sp.H}" role="img" aria-label="${esc(`${sp.count} amounts, ${sp.range}`)}">
              <path class="a" d="${sp.area}"/><path class="l" d="${sp.line}"/><circle cx="${sp.last.x}" cy="${sp.last.y}" r="2.6"/></svg>
            <figcaption>${esc(sp.range)}</figcaption></figure>` : ""}
          <div class="mny-sv-evtext">${lines.length ? `<ul class="mny-sv-lines">${lines.map((l) => `<li dir="ltr">${heb(l)}</li>`).join("")}</ul>` : ""}
            ${link ? `<button class="mny-link" data-save-link="${esc(it.key)}">${esc(link.label)}</button>` : ""}</div></div>`));
      }
      if ((it.math || []).length) out.push(sec("The math", `<ul class="mny-sv-math">${it.math.map((l) => `<li dir="ltr">${heb(l)}</li>`).join("")}</ul>`));
      // A question the price check needs first is asked inside the Prices block, right above its button.
      const needs = Boolean(it.market && it.market.needs_answer);
      if ((it.questions || []).length && !needs) out.push(sec(it.questions.length > 1 ? "A few questions" : "A question", questionsHtml(it)));
      if (it.market) out.push(sec("Prices", pricesHtml(it, day), "prices"));
      if ((it.subitems || []).length) out.push(sec("Your subscriptions", subsHtml(it, day)));
      if ((it.steps || []).length) {
        out.push(sec("What to do", `<ol class="mny-sv-steps">${it.steps.map((s) => `<li><span dir="ltr">${heb(s.text)}</span>${
          s.url && C.hostOf(s.url) ? ` <a class="mny-sv-ext" href="${esc(s.url)}" target="_blank" rel="noopener">${esc(C.hostOf(s.url))}${icon("external-link")}</a>` : ""}</li>`).join("")}</ol>`));
      }
      if (it.script && it.script.text) {
        out.push(sec("What to say", `<div class="mny-sv-script"><p dir="auto" lang="${esc(it.script.lang || "")}">${esc(it.script.text)}</p>
          <button class="btn-secondary" data-save-copy="${esc(it.key)}">${icon("copy")}<span>Copy</span></button></div>`));
      }
      out.push(`<div class="mny-sv-actions">${actionsHtml(it, false)}</div>`);
      return out.join("");
    }

    function actionsHtml(it, quick) {
      const busy = Boolean(S.saveBusy[it.key]);
      const k = esc(it.key);
      const editing = S.saveTarget === it.key;
      return C.statusActions(it).map((a, i) => {
        if (a.input && (quick || editing)) return "";
        const cls = quick ? "btn-secondary sm" : a.primary ? "btn-primary" : "btn-secondary";
        const attr = a.input ? `data-save-target="${k}"` : `data-save-act="${k}" data-act-i="${i}"`;
        return `<button class="${cls}" ${attr} ${busy ? "disabled" : ""}>${esc(a.label)}</button>`;
      }).join("");
    }

    function targetHtml(it) {
      const k = esc(it.key);
      const editing = S.saveTarget === it.key;
      const tp = C.targetProgress(it.target);
      let html = "";
      if (tp) {
        html += `<div class="mny-sv-target">
          <div class="mny-sv-tline"><span>${esc(tp.text)}</span>${tp.track ? `<span class="mny-sv-track tone-${tp.tone}">${esc(tp.track)}</span>` : ""}${tp.left ? `<span class="mny-muted">${esc(tp.left)}</span>` : ""}</div>
          <div class="mny-sv-bar${tp.over ? " over" : ""}" role="img" aria-label="${esc(tp.text)}"><span style="width:${tp.bar}%"></span></div>
          ${tp.months.length ? `<div class="mny-sv-months">${tp.months.map((m) => `<span class="${m.under ? "under" : "over"}">${icon(m.under ? "check" : "x")}${esc(m.label)} ${esc(m.text)}</span>`).join("")}</div>` : ""}
          ${tp.saved ? `<div class="mny-sv-saved">${icon("piggy-bank")}${esc(tp.saved)}</div>` : ""}</div>`;
      }
      if (editing) {
        const pre = S.saveDraft[it.key] ?? String(Math.round(((it.target && it.target.monthly) || it.suggested_target || 0) / 100) || "");
        html += `<form class="mny-sv-tform" data-save-target-form="${k}">
          <label><span>Spend at most</span><span class="mny-sv-tin">${esc(C.currencySymbol())}<input name="amount" data-keep="sv-target" data-save-draft="${k}" inputmode="numeric" autocomplete="off"
            value="${esc(pre)}" aria-label="Monthly target in shekels"></span><span>a month</span></label>
          <button class="btn-primary" type="submit" ${S.saveBusy[it.key] ? "disabled" : ""}>${it.target ? "Save target" : "Set target"}</button>
          <button class="btn-secondary" type="button" data-save-target-cancel="${k}">Cancel</button>
          ${it.suggested_target ? `<span class="mny-sv-hint">Halfway back to before is ${whole(it.suggested_target)}.</span>` : ""}
          ${S.saveTargetError ? `<span class="mny-err" role="alert">${esc(S.saveTargetError)}</span>` : ""}</form>`;
      }
      return html;
    }

    function questionsHtml(it) {
      const k = esc(it.key);
      const needed = it.market && it.market.needs_answer;
      return it.questions.map((q) => `<div class="mny-sv-q${needed === q.id ? " needed" : ""}">
          <span class="mny-sv-qt" dir="ltr">${heb(q.text)}</span>
          <span class="mny-sv-qopts" role="group" aria-label="${esc(q.text)}">${(q.options || []).map((o, i) => {
            const on = q.answer != null && String(o.value) === String(q.answer);
            return `<button class="chip${on ? " active" : ""}" aria-pressed="${on}" data-save-answer="${k}" data-q="${esc(q.id)}" data-i="${i}" ${S.saveBusy[it.key] ? "disabled" : ""}>${esc(o.label)}</button>`;
          }).join("")}</span></div>`).join("");
    }

    function pricesHtml(it, day) {
      const v = C.marketView(it.market, day);
      const note = S.checkNote[it.key];
      const busy = Boolean(S.saveBusy[it.key]);
      const k = esc(it.key);
      const status = v.state === "checking"
        ? `<div class="mny-sv-mtext busy"><span class="mny-spin"></span><span>${esc(v.text)}</span></div>`
        : v.text ? `<div class="mny-sv-mtext ${esc(v.state)}">${esc(v.text)}</div>` : "";
      const o = v.offers ? C.offerRows(it.market, day) : null;
      const table = o ? `<div class="mny-sv-offers"><table>
          <thead><tr>${o.columns.map((c) => `<th scope="col">${esc(c)}</th>`).join("")}</tr></thead>
          <tbody>${o.rows.map((r) => `<tr>
            <td class="nm" data-l="${esc(o.columns[0])}"><bdi dir="auto">${esc(r.name)}</bdi></td>
            ${o.hasPlan ? `<td data-l="Plan"><bdi dir="auto">${esc(r.plan)}</bdi></td>` : ""}
            ${r.cells.map((c) => `<td data-l="${esc(c.label)}" class="${c.strong ? "strong" : ""}${c.muted ? " muted" : ""}${c.text ? "" : " blank"}"><bdi dir="${c.dir || "ltr"}">${c.iso ? heb(c.text) : esc(c.text)}</bdi>${c.sub ? `<span class="sub">${esc(c.sub)}</span>` : ""}</td>`).join("")}
            <td data-l="Source">${r.source ? `<a class="mny-sv-ext" href="${esc(r.source.url)}" target="_blank" rel="noopener"><bdi dir="auto">${esc(r.source.title)}</bdi>${icon("external-link")}</a>` : `<span class="mny-muted">—</span>`}</td>
          </tr>`).join("")}</tbody></table></div>` : "";
      const foot = o ? `<div class="mny-sv-checked">${esc(v.checked)}${v.stale ? ` · <span class="stale">${esc(v.stale)}</span>` : ""}${
        o.sources.length ? `<span class="mny-sv-srcs">Sources: ${o.sources.map((s) => `<a href="${esc(s.url)}" target="_blank" rel="noopener"><bdi dir="auto">${esc(s.title)}</bdi></a>`).join(", ")}</span>` : ""}</div>` : "";
      const btn = v.button && v.state !== "checking"
        ? `<button class="btn-secondary mny-sv-check" data-save-check="${k}" ${busy ? "disabled" : ""}>${icon(busy ? "loader-circle" : "search")}<span>${esc(v.button)}</span></button>` : "";
      const msg = note && note.text ? `<div class="mny-sv-mtext ${note.kind === "error" ? "failed" : "wait"}" role="status">${esc(note.text)}</div>` : "";
      const ask = v.question && (it.questions || []).length ? questionsHtml(it) : "";
      return `${status}${ask}${table}${foot}${msg}${btn ? `<div class="mny-sv-checkrow">${btn}</div>` : ""}`;
    }

    function subsHtml(it, day) {
      const k = esc(it.key);
      const busy = Boolean(S.saveBusy[it.key]);
      return `<div class="mny-sv-subs">${it.subitems.map((s, i) => {
        const x = C.subitemText(s, day);
        const seg = ["keep", "cancel"].map((c) => `<button class="${s.choice === c ? "on" : ""}" aria-pressed="${s.choice === c}" data-save-sub="${k}" data-sub-i="${i}" data-choice="${c}" ${busy ? "disabled" : ""}>${c === "keep" ? "Keep" : "Cancel"}</button>`).join("");
        return `<div class="mny-sv-sub${s.active === false ? " gone" : ""}">
          <span class="mny-hold-main"><bdi dir="auto" class="mny-hold-name">${esc(s.merchant)}</bdi>
            <span class="mny-hold-meta">${[x.amount, x.yearly, x.next].filter(Boolean).map(esc).join(" · ")}</span></span>
          <span class="mny-seg" role="group" aria-label="${esc(s.merchant)}">${seg}</span></div>`;
      }).join("")}</div>`;
    }

    function redraw() {
      if (S.tab === "overview") drawPace();
      else if (S.tab === "spending") { drawExplore(); drawFlow(); drawCf(); }
      else if (S.tab === "plan") { drawBal(); drawTracked(); }
      else if (S.tab === "investments") drawInv();
      icons();
    }

    return { overview, spending, plan, save, investments, meals, redraw, drawFlow, focusExplore, focusFlow };
  };
})();
