/* The web app — answers with UI, the pure part (static/app.js says how the app's scripts fit together; the DOM is
 * in static/app-chat.js, under the reply). Sets globalThis.DanaAnswerUi; no DOM here, tested by
 * tests/test_web_answer_ui.mjs against tests/fixtures/answer_ui_web.json.
 *
 * A reply may carry a resolved surface (`ui`, server/docs/answer-ui.md): {v, id, tainted, blocks}. Every value in
 * it is already formatted by the server; this file only turns it into what is drawn: each block's view (unknown
 * block types skipped, a newer `v` draws nothing), a chart's geometry for a given size (bars with rounded tops
 * 2 px apart, the highlighted one in the accent and the rest muted; a line with its area and the last point's
 * dot; gridlines from the server's ticks; the reference line's label placed clear of the value labels), the
 * blocks' HTML (Dana's groups of joined rows, every content text in its own direction) and a tap's request.
 */
(() => {
  "use strict";

  const VERSION = 1;                 // the newest surface this client draws
  const LABEL_SIZE = 12.5;           // axis, value and reference labels (px; docs/design.md "Label")
  const BAR_GAP = 2;
  const BAR_RADIUS = 6;
  const LINE_INSET = 6;              // room for the last point's dot inside the plot
  const PATH_RE = /^\/[A-Za-z0-9_-]+(?:\/[^\s]*)?$/;
  const STYLES = ["filled", "tonal", "text"];

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const list = (v) => (Array.isArray(v) ? v : []);
  const text = (v) => (typeof v === "string" ? v : typeof v === "number" && Number.isFinite(v) ? String(v) : "");
  const num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);
  const round = (v) => Math.round(v * 10) / 10;
  /** A Dana path ("/money", "/chat/<id>", "/screens/<addon>/<id>"), never a web address; "" for anything else. */
  const danaPath = (v) => (typeof v === "string" && PATH_RE.test(v) && !v.startsWith("//") ? v : "");

  // ── Views (what each block draws) ────────────────────────────────────

  function chartView(b, type) {
    const points = list(b.points)
      .filter((p) => p && num(p.value) !== null)
      .map((p) => ({ label: text(p.label), value: p.value, display: text(p.display) || String(p.value),
                     highlight: type === "bar_chart" && p.highlight === true }));
    if (!points.length) return null;
    const r = b.reference;
    const reference = r && num(r.value) !== null
      ? { value: r.value, display: text(r.display) || String(r.value), label: text(r.label) } : null;
    const ticks = list(b.ticks).filter((t) => t && num(t.value) !== null)
      .map((t) => ({ value: t.value, display: text(t.display) || String(t.value) }));
    // The axis spans the server's top and every value drawn (a value past `max` still fits), from 0 or below.
    const values = [...points.map((p) => p.value), ...ticks.map((t) => t.value), ...(reference ? [reference.value] : [])];
    const hi = Math.max(num(b.max) ?? 0, ...values);
    const lo = Math.min(0, ...values);
    const title = text(b.title);
    const summary = text(b.summary) || `${title ? `${title}: ` : ""}${points.map((p) => `${p.label} ${p.display}`).join(", ")}.`
      + (reference ? ` ${reference.label} ${reference.display}.` : "");
    return { unit: text(b.unit) || "number", points, reference, ticks, hi: hi > lo ? hi : lo + 1, lo, summary };
  }

  function listView(b) {
    const items = list(b.items).filter((i) => i && text(i.title))
      .map((i) => ({ title: text(i.title), supporting: text(i.supporting), value: text(i.value), open: danaPath(i.open) }));
    return items.length ? { items } : null;
  }

  function tableView(b) {
    const columns = list(b.columns).map((c) => (c && typeof c === "object"
      ? { label: text(c.label), align: c.align === "end" ? "end" : "start" }
      : { label: text(c), align: "start" }));
    if (!columns.length) return null;
    const rows = list(b.rows).filter(Array.isArray).map((r) => columns.map((_, i) => text(r[i])));
    return rows.length ? { columns, rows } : null;
  }

  function factsView(b) {
    const facts = list(b.facts).filter((f) => f && text(f.value)).map((f) => ({ label: text(f.label), value: text(f.value) }));
    return facts.length ? { facts } : null;
  }

  function actionsView(b) {
    let filled = false;
    const buttons = [];
    for (const x of list(b.buttons)) {
      if (!x || !text(x.id) || !text(x.label)) continue;
      const kind = x.kind === "open" ? "open" : x.kind === "ask" ? "ask" : "";
      const open = kind === "open" ? danaPath(x.open) : "";
      if (!kind || (kind === "open" && !open)) continue;
      // One emphasised action per region (docs/design.md): a second filled button is drawn tonal.
      let style = STYLES.includes(x.style) ? x.style : "tonal";
      if (style === "filled") { if (filled) style = "tonal"; filled = true; }
      buttons.push({ id: text(x.id), label: text(x.label), kind, open, style });
    }
    return buttons.length ? { buttons } : null;
  }

  const VIEWS = { bar_chart: chartView, line_chart: chartView, list: listView, table: tableView, facts: factsView, actions: actionsView };

  /** The surface to draw for a message's `ui`: {id, tainted, blocks: [view]}, or null (nothing, a newer version,
   *  or no block this client knows). A block of an unknown type, or one without anything to draw, is skipped. */
  function view(ui) {
    if (!ui || typeof ui !== "object") return null;
    const v = num(ui.v);
    if (v === null || v < 1 || v > VERSION) return null;
    const blocks = [];
    list(ui.blocks).forEach((b, i) => {
      const make = b && typeof b === "object" && Object.hasOwn(VIEWS, b.type) ? VIEWS[b.type] : null;
      const body = make && make(b, b.type);
      if (body) blocks.push({ type: b.type, id: text(b.id) || `b${i + 1}`, title: text(b.title), ...body });
    });
    return blocks.length ? { id: text(ui.id), tainted: ui.tainted === true, blocks } : null;
  }

  // ── Chart geometry ───────────────────────────────────────────────────

  /** A text's width in px at `size` when the page cannot measure it (Roboto Flex's average with tabular digits). */
  const estimate = (s, size) => String(s).length * size * 0.56;

  const overlaps = (a, b, pad = 4) => a.x < b.x + b.w + pad && b.x < a.x + a.w + pad && a.y < b.y + b.h + pad && b.y < a.y + a.h + pad;

  /** A text at (x, baseline y) anchored start / middle / end, moved inside [left, right]; with its box. */
  function placed(s, x, y, width, left, right, anchor) {
    let a = anchor;
    let start = a === "middle" ? x - width / 2 : a === "end" ? x - width : x;
    if (start < left) { start = left; a = "start"; }
    if (start + width > right) { start = right - width; a = "end"; }
    const at = a === "start" ? start : a === "end" ? start + width : x;
    return { text: s, x: round(at), y: round(y), anchor: a, box: { x: start, y: y - LABEL_SIZE, w: width, h: LABEL_SIZE + 3 } };
  }

  /** The bar's outline: square on the axis, rounded at its far end (the top, or the bottom below zero). */
  function barPath(x, w, base, end) {
    const h = Math.abs(base - end);
    const r = Math.min(BAR_RADIUS, w / 2, h);
    const up = end <= base;
    const s = up ? 1 : -1;
    const tip = end + s * r;
    return `M${round(x)} ${round(base)}V${round(tip)}`
      + `A${round(r)} ${round(r)} 0 0 ${up ? 1 : 0} ${round(x + r)} ${round(end)}`
      + `H${round(x + w - r)}`
      + `A${round(r)} ${round(r)} 0 0 ${up ? 1 : 0} ${round(x + w)} ${round(tip)}`
      + `V${round(base)}Z`;
  }

  /** Where everything of a chart block goes in a `width` × `height` box. `measure(text, px)` gives a text's
   *  width (the page measures with its font; the estimate otherwise). Returns {width, height, plot, grid, bars |
   *  line, xLabels, valueLabels, reference, slots}; a slot is one point's hover / focus target. */
  function chartGeometry(block, size) {
    const o = size || {};
    const measure = typeof o.measure === "function" ? o.measure : estimate;
    const width = Math.max(160, Math.floor(o.width || 320));
    const height = Math.max(120, Math.floor(o.height || 184));
    const pts = block.points;
    const n = pts.length;
    const tickW = Math.max(0, ...block.ticks.map((t) => measure(t.display, LABEL_SIZE)));
    const plot = { x0: Math.ceil(tickW ? tickW + 10 : 0), x1: width, y0: LABEL_SIZE + 10, y1: height - LABEL_SIZE - 12 };
    const span = block.hi - block.lo;
    const yOf = (v) => round(plot.y1 - ((Math.min(block.hi, Math.max(block.lo, v)) - block.lo) / span) * (plot.y1 - plot.y0));
    const base = yOf(0);
    const plotW = plot.x1 - plot.x0;

    const grid = block.ticks.map((t) => ({ y: yOf(t.value), label: t.display, x: plot.x0 - 8 }));

    // Each point's centre and its slot (the hover / focus target).
    let centres;
    let slotW;
    let bars = null;
    let line = null;
    if (block.type === "bar_chart") {
      slotW = plotW / n;
      const bw = Math.max(1, (plotW - BAR_GAP * (n - 1)) / n);
      const anyHighlight = pts.some((p) => p.highlight);
      centres = pts.map((_, i) => plot.x0 + i * (bw + BAR_GAP) + bw / 2);
      bars = pts.map((p, i) => {
        const x = plot.x0 + i * (bw + BAR_GAP);
        const end = yOf(p.value);
        const tone = anyHighlight && !p.highlight ? "muted" : "hi";
        return { x: round(x), w: round(bw), y: Math.min(base, end), h: round(Math.abs(base - end)), d: barPath(x, bw, base, end), tone };
      });
    } else {
      const inner = plotW - 2 * LINE_INSET;
      slotW = n > 1 ? inner / (n - 1) : inner;
      centres = pts.map((_, i) => (n > 1 ? plot.x0 + LINE_INSET + i * slotW : plot.x0 + plotW / 2));
      const xy = pts.map((p, i) => [round(centres[i]), yOf(p.value)]);
      const path = xy.map(([x, y], i) => `${i ? "L" : "M"}${x} ${y}`).join("");
      line = {
        path,
        area: `${path}L${xy[n - 1][0]} ${base}L${xy[0][0]} ${base}Z`,
        points: xy.map(([x, y]) => ({ x, y })),
        dot: { x: xy[n - 1][0], y: xy[n - 1][1] },
      };
    }
    const tops = pts.map((p) => yOf(p.value));
    const slots = pts.map((p, i) => ({
      index: i, cx: round(centres[i]), cy: block.type === "bar_chart" ? Math.min(base, tops[i]) : tops[i],
      x: round(Math.max(plot.x0, centres[i] - slotW / 2)), w: round(Math.min(slotW, plotW)),
    }));

    // Labels under the axis: every k-th so none touch, counted back from the last (always shown).
    const widest = Math.max(0, ...pts.map((p) => measure(p.label, LABEL_SIZE)));
    const every = Math.max(1, Math.ceil((widest + 8) / Math.max(1, slotW)));
    const xLabels = [];
    pts.forEach((p, i) => {
      if ((n - 1 - i) % every !== 0 || !p.label) return;
      const l = placed(p.label, centres[i], height - 4, measure(p.label, LABEL_SIZE), 0, width, "middle");
      xLabels.push({ text: l.text, x: l.x, y: l.y, anchor: l.anchor, index: i });
    });

    // Values written on the chart: the highlighted bars, or a line's last point.
    const labelled = block.type === "bar_chart" ? pts.map((p, i) => (p.highlight ? i : -1)).filter((i) => i >= 0) : [n - 1];
    const valueLabels = labelled.map((i) => {
      const above = Math.min(base, tops[i]) - (block.type === "bar_chart" ? 6 : 10);
      const l = placed(pts[i].display, centres[i], above, measure(pts[i].display, LABEL_SIZE), plot.x0, plot.x1, "middle");
      return { ...l, index: i };
    });

    // The reference line. Its label goes on the line where a place is clear of the value labels, the bars and the
    // line's points (at the end above it, else below, else at the start); with none, under the chart (`label`
    // null: the page shows the legend).
    let reference = null;
    if (block.reference) {
      const y = yOf(block.reference.value);
      const words = [block.reference.label, block.reference.display].filter(Boolean).join(" · ");
      const w = measure(words, LABEL_SIZE);
      const candidates = [
        [plot.x1, y - 5, "end"], [plot.x1, y + LABEL_SIZE + 4, "end"],
        [plot.x0 + 4, y - 5, "start"], [plot.x0 + 4, y + LABEL_SIZE + 4, "start"],
      ].map(([x, by, a]) => placed(words, x, by, w, plot.x0, plot.x1, a));
      const marks = bars ? bars.map((b) => ({ x: b.x, y: b.y, w: b.w, h: b.h }))
        : line.points.map((p) => ({ x: p.x - 4, y: p.y - 4, w: 8, h: 8 }));
      const inside = (c) => c.box.y >= 0 && c.box.y + c.box.h <= plot.y1 + 2;
      const clear = (c) => inside(c) && !valueLabels.some((v) => overlaps(c.box, v.box));
      const label = candidates.find((c) => clear(c) && !marks.some((m) => overlaps(c.box, m, 0))) || null;
      reference = { y, x0: plot.x0, x1: plot.x1, label };
    }
    return { type: block.type, width, height, plot, base, grid, bars, line,
             xLabels, valueLabels, reference, slots };
  }

  /** The slot under x (px from the chart's left edge). */
  function slotAt(geom, x) {
    let best = 0;
    geom.slots.forEach((s, i) => { if (Math.abs(s.cx - x) < Math.abs(geom.slots[best].cx - x)) best = i; });
    return best;
  }

  /** The chart's SVG (aria-hidden: the plot around it carries the summary). Bars and points carry data-i. */
  function chartSvg(geom) {
    const g = geom;
    const t = (l, cls) => `<text class="${cls}" x="${l.x}" y="${l.y}" text-anchor="${l.anchor}">${esc(l.text)}</text>`;
    let out = `<svg class="aui-svg" width="${g.width}" height="${g.height}" viewBox="0 0 ${g.width} ${g.height}" aria-hidden="true" focusable="false">`;
    for (const r of g.grid) {
      out += `<line class="aui-grid" x1="${g.plot.x0}" x2="${g.plot.x1}" y1="${r.y}" y2="${r.y}"/>`
        + `<text class="aui-tick" x="${r.x}" y="${round(r.y + 4)}" text-anchor="end">${esc(r.label)}</text>`;
    }
    if (g.bars) {
      g.bars.forEach((b, i) => { out += `<path class="aui-bar ${b.tone}" data-i="${i}" d="${b.d}"/>`; });
    } else {
      out += `<path class="aui-area" d="${g.line.area}"/><path class="aui-line" d="${g.line.path}"/>`;
      g.line.points.forEach((p, i) => { out += `<circle class="aui-pt" data-i="${i}" cx="${p.x}" cy="${p.y}" r="4"/>`; });
      out += `<circle class="aui-dot" cx="${g.line.dot.x}" cy="${g.line.dot.y}" r="4.5"/>`;
    }
    if (g.reference) {
      const r = g.reference;
      out += `<line class="aui-ref" x1="${r.x0}" x2="${r.x1}" y1="${r.y}" y2="${r.y}"/>` + (r.label ? t(r.label, "aui-ref-label") : "");
    }
    for (const l of g.valueLabels) out += t(l, "aui-value-label");
    for (const l of g.xLabels) out += t(l, "aui-x");
    return `${out}</svg>`;
  }

  // ── HTML ─────────────────────────────────────────────────────────────

  function listHtml(b) {
    return `<div class="dn-group aui-list">${b.items.map((i) => {
      const inner = `<span class="dn-item-text"><span class="dn-item-title" dir="auto">${esc(i.title)}</span>`
        + (i.supporting ? `<span class="dn-item-sub" dir="auto">${esc(i.supporting)}</span>` : "") + `</span>`
        + (i.value || i.open ? `<span class="dn-item-trail">${i.value ? `<span class="aui-value" dir="auto">${esc(i.value)}</span>` : ""}`
          + (i.open ? `<i data-lucide="chevron-right" aria-hidden="true"></i>` : "") + `</span>` : "");
      return i.open
        ? `<button type="button" class="dn-item aui-item" data-open="${esc(i.open)}">${inner}</button>`
        : `<div class="dn-item aui-item">${inner}</div>`;
    }).join("")}</div>`;
  }

  function tableHtml(b) {
    // A cell's text takes its own direction inside the cell; the cell (and a stacked row's label) keeps the layout's.
    const align = (c) => (c.align === "end" ? ` class="end"` : "");
    return `<table class="aui-table"><thead><tr>${b.columns.map((c) => `<th scope="col"${align(c)}><span dir="auto">${esc(c.label)}</span></th>`).join("")}</tr></thead>`
      + `<tbody>${b.rows.map((r) => `<tr>${r.map((s, i) =>
        `<td${align(b.columns[i])} data-label="${esc(b.columns[i].label)}"><span dir="auto">${esc(s)}</span></td>`).join("")}</tr>`).join("")}</tbody></table>`;
  }

  function factsHtml(b) {
    return `<dl class="dn-group aui-facts">${b.facts.map((f) =>
      `<div class="aui-fact"><dt dir="auto">${esc(f.label)}</dt><dd dir="auto">${esc(f.value)}</dd></div>`).join("")}</dl>`;
  }

  const BUTTON_CLASS = { filled: "btn-primary", tonal: "btn-tonal", text: "btn-text" };

  function actionsHtml(b, o) {
    return `<div class="aui-actions">${b.buttons.map((x) =>
      `<button type="button" class="${BUTTON_CLASS[x.style]} aui-btn" data-button="${esc(x.id)}" dir="auto"`
      + `${x.kind === "ask" && o.busy ? " disabled" : ""}>${esc(x.label)}</button>`).join("")}</div>`;
  }

  /** A chart: the plot the page fills, and the reference's legend, shown when its label has no clear place on
   *  the line (chartGeometry). */
  function chartHtml(b) {
    const r = b.reference;
    return `<div class="aui-chart"><div class="aui-plot" data-block="${esc(b.id)}" tabindex="0" role="img" aria-label="${esc(b.summary)}">`
      + `<div class="aui-tip" aria-hidden="true" hidden></div></div>`
      + (r ? `<p class="aui-legend" aria-hidden="true" hidden><span class="aui-legend-line"></span>`
          + `<span dir="auto">${esc([r.label, r.display].filter(Boolean).join(" · "))}</span></p>` : "")
      + `</div>`;
  }

  const BODIES = { bar_chart: chartHtml, line_chart: chartHtml, list: listHtml, table: tableHtml, facts: factsHtml, actions: actionsHtml };

  /** The surface's HTML. `opts.busy`: the ask buttons wait (a run is going or a prompt is open). Charts are an
   *  empty plot (`.aui-plot[data-block]`) the page fills with chartSvg at its measured size. */
  function surfaceHtml(v, opts) {
    const o = opts || {};
    return `<div class="aui" data-ui="${esc(v.id)}">${v.blocks.map((b) =>
      `<div class="aui-block aui-${b.type.replace("_", "-")}" data-block-id="${esc(b.id)}">`
      + (b.title ? `<p class="aui-title" dir="auto">${esc(b.title)}</p>` : "")
      + BODIES[b.type](b, o) + `</div>`).join("")}</div>`;
  }

  // ── Taps ─────────────────────────────────────────────────────────────

  /** POST /api/assistant/message's body for an `ask` button: its visible label as the message, the ids as `tap`. */
  function tapBody(v, button, where) {
    const w = where || {};
    return { session_id: w.sessionId, message: button.label, tap: { ui: v.id, button: button.id },
             device: w.device, surface: w.surface };
  }

  /** What a refused tap says (docs/design.md, "Failures say so"). */
  function tapFailure(status, body) {
    // The server answers {error: words, code: reason} (as for a busy session).
    const code = (body && body.code) || "";
    const words = (body && typeof body.error === "string" && body.error) || "";
    if (code === "prompt_open") return "Couldn't ask that yet: answer Dana's question above first.";
    if (code === "ui_not_found" || (!code && status === 404)) return "Couldn't ask that: this answer is no longer in the conversation.";
    if (code === "tap_mismatch") return "Couldn't ask that: the button no longer matches this answer.";
    if (code === "session_busy") return "Couldn't ask that yet: Dana is still answering.";
    if (!status) return "Couldn't ask that: no connection.";
    return `Couldn't ask that (${words || code || status}).`;
  }

  globalThis.DanaAnswerUi = {
    VERSION, view, chartGeometry, chartSvg, slotAt, surfaceHtml, tapBody, tapFailure,
  };
})();
