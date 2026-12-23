/* Add-on screens on the web: a page an add-on describes once, as data (core/screens.py, server/docs/screens.md),
 * drawn from the same payload as the phone's.
 *
 *   GET  /api/screens/<addon>/<id>?<params>   the screen: header, filters, sections of rows, forms
 *   POST /api/screens/<addon>/act             a button (409 needs_confirmation: ask, send again with confirmed)
 *   POST /api/undo/<id>                       the Undo of what a button did
 *
 * A core screen of the shell (`screens`, #panel-screens): `/screens/<addon>/<id>?<params>` opens one, the Library
 * lists the user's (app-panels.js, `screenEntries`). Opening a screen from another adds a history entry, so the
 * browser's Back and the header's arrow go one level up; a filter replaces the entry. A screen seen before shows
 * its last answer at once (kept in this tab) while the fresh one comes; another question's answer is dimmed.
 *
 * Nothing here knows an add-on, and every value is set as text or as an attribute, never as HTML. What a newer
 * server sends that this file does not know (a type of input, a kind of button) is left out.
 *
 * Two parts: DanaScreensCore (pure: routes, form values, filters, words) and the controller (window.DanaScreens =
 * {show, hide, here, current, navChanged}; app-nav.js calls them). Both are tested by tests/test_web_screens.mjs
 * on tests/fixtures/screens_web.json, which the Android tests read too.
 */
(() => {
  "use strict";

  // ── The pure part ────────────────────────────────────────────────────

  const TYPES = ["text", "multiline", "number", "choice", "toggle", "date", "time"];
  const TONES = ["neutral", "good", "warn", "bad", "muted"];
  const HUES = ["amber", "sage", "teal", "sky", "plum", "rose"];
  const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const MAX_LONG_TEXT = 4000;     // core/screens.py, MAX_LONG_TEXT
  const SEGMENTS = 4;             // a filter's choice of at most this many is a segmented row; more is a field
  const SEARCH_FROM = 9;          // a choice of this many options has a search field

  const list = (v) => (Array.isArray(v) ? v.filter((x) => x && typeof x === "object") : []);
  const str = (v) => (v === null || v === undefined ? "" : String(v));

  /** A screen in an address or a link ("/screens/garden/bed?id=1", "garden/bed?id=1"): {addon, id, params}, or null. */
  function parse(link) {
    const m = /^(?:\/?screens\/)?([a-z][a-z0-9_]*)\/([a-z][a-z0-9_-]*)\/?(?:\?([^#]*))?(?:#.*)?$/.exec(str(link).trim());
    return m ? { addon: m[1], id: m[2], params: Object.fromEntries(new URLSearchParams(m[3] || "")) } : null;
  }

  const query = (params) => { const q = new URLSearchParams(params || {}).toString(); return q ? `?${q}` : ""; };
  /** The address of a screen in the web app, and the API's. */
  const pathOf = (ref) => `/screens/${ref.addon}/${ref.id}${query(ref.params)}`;
  const apiOf = (ref) => `/api/screens/${ref.addon}/${ref.id}${query(ref.params)}`;

  const isOn = (v) => v === true || ["true", "1", "yes", "on"].includes(str(v).toLowerCase());

  /** The inputs of a form this page can draw, and whether it lacks one that must be filled in. */
  const drawn = (inputs) => list(inputs).filter((i) => i.name && TYPES.includes(i.type)
    && (i.type !== "choice" || list(i.options).length));
  const needsUpdate = (inputs) => { const known = drawn(inputs); return list(inputs).some((i) => i.required && !known.includes(i)); };

  /** A button this page can press (an unknown kind from a newer server is not drawn). */
  const usable = (a) => Boolean(a && typeof a === "object" && str(a.label).trim()
    && (a.action || a.tool || a.link || (a.open && a.open.screen)));

  /** Each input's starting value by name: text, a toggle true or false. */
  const initialValues = (inputs) => Object.fromEntries(drawn(inputs).map((i) => [i.name, i.type === "toggle" ? isOn(i.value) : str(i.value)]));

  const NUMBER = /^[-+]?(?:\d+\.?\d*|\.\d+)$/;

  /** What keeps a form from being sent, by input name: {name: words}. */
  function problems(inputs, values) {
    const out = {};
    for (const i of drawn(inputs)) {
      if (i.type === "toggle") continue;
      const v = str(values[i.name]);
      if (!v.trim()) { if (i.required) out[i.name] = i.type === "choice" ? "Pick one." : "Fill this in."; }
      else if (i.type === "number" && !NUMBER.test(v.trim())) out[i.name] = "Give a number.";
    }
    return out;
  }

  /** What an action is sent: its own args plus the form's values, typed (a number as a number, a toggle as true / false). */
  function argsFor(action, inputs, values) {
    const out = { ...(action.args && typeof action.args === "object" ? action.args : {}) };
    for (const i of drawn(inputs)) {
      const v = (values || {})[i.name];
      if (i.type === "toggle") out[i.name] = isOn(v);
      else if (i.type === "number") out[i.name] = NUMBER.test(str(v).trim()) ? Number(str(v).trim()) : str(v).trim();
      else out[i.name] = str(v);
    }
    return out;
  }

  /** The values as a screen's params: all text, a toggle "1" / "0". */
  const asParams = (inputs, values) => Object.fromEntries(drawn(inputs).map((i) => [i.name,
    i.type === "toggle" ? (isOn((values || {})[i.name]) ? "1" : "0") : str((values || {})[i.name]).trim()]));

  /** The screen an `open` shows: its params plus the form's values; null when it opens nothing. */
  function openFor(addon, open, inputs, values) {
    if (!open || !open.screen) return null;
    const own = Object.fromEntries(Object.entries(open.params || {}).map(([k, v]) => [k, str(v)]));
    return { addon, id: open.screen, params: { ...own, ...asParams(inputs || [], values) } };
  }

  /** The same screen with every filter's value merged over its params. */
  const filtered = (ref, inputs, values) => ({ ...ref, params: { ...ref.params, ...asParams(inputs, values) } });

  /** The filters' values with the two `swap` inputs exchanged. */
  function swapped(values, swap) {
    if (!Array.isArray(swap) || swap.length !== 2) return values;
    const [a, b] = swap;
    return { ...values, [a]: values[b], [b]: values[a] };
  }

  const fold = (s) => str(s).toLowerCase().replace(/['"׳״`’]/g, "").replace(/[-.,()/]/g, " ").replace(/\s+/g, " ").trim();
  /** The options matching what was typed: every word in the label, the hint or the value. */
  function matching(options, typed) {
    const words = fold(typed).split(" ").filter(Boolean);
    return list(options).filter((o) => { const hay = fold(`${str(o.label)} ${str(o.hint)} ${str(o.value)}`); return words.every((w) => hay.includes(w)); });
  }

  const optionLabel = (input, value) => { const o = list(input.options).find((x) => str(x.value) === str(value)); return o ? str(o.label) || str(o.value) : str(value); };

  /** "Today", "Tomorrow", "Yesterday" or "Tue 9 Dec" (with the year when it is another's); "" for no date. */
  function dayWords(value, today = new Date()) {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(str(value));
    if (!m) return "";
    const d = Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
    const away = Math.round((d - Date.UTC(today.getFullYear(), today.getMonth(), today.getDate())) / 86400000);
    if (Number.isNaN(away)) return "";
    if (away === 0 || away === 1 || away === -1) return away === 0 ? "Today" : away === 1 ? "Tomorrow" : "Yesterday";
    const at = new Date(d);
    return `${DAYS[at.getUTCDay()]} ${at.getUTCDate()} ${MONTHS[at.getUTCMonth()]}${Number(m[1]) === today.getFullYear() ? "" : ` ${m[1]}`}`;
  }

  /** A steady hue for a name (as People's: one person has one colour everywhere). */
  function hue(name) {
    let h = 2166136261;
    for (const c of str(name)) { h ^= c.codePointAt(0); h = Math.imul(h, 16777619) >>> 0; }
    return HUES[h % HUES.length];
  }

  /** Why a screen could not be read, in words. */
  function failure(status, body) {
    const said = body && body.error === "refused" && body.message ? str(body.message) : "";
    if (said) return said;
    if (!status) return "No connection.";
    if (status === 403) return "This add-on is turned off.";
    if (status === 404) return "This isn't here any more.";
    if (status === 502) return "This add-on's screen couldn't be drawn.";
    if (status === 504) return "The add-on took too long to answer.";
    return "This screen couldn't be opened.";
  }

  /** Why a button did not work, in words. */
  function actFailure(status, body) {
    const said = body && body.message ? str(body.message) : "";
    if (said) return said;
    if (!status) return "No connection: nothing changed.";
    if (status === 403) return "This add-on is turned off.";
    if (status === 404) return "That button doesn't work any more.";
    if (status === 504) return "No answer yet. Look before you try again.";
    return "That didn't work.";
  }

  globalThis.DanaScreensCore = {
    TYPES, MAX_LONG_TEXT, parse, pathOf, apiOf, isOn, drawn, needsUpdate, usable, initialValues, problems, argsFor, openFor,
    filtered, swapped, matching, optionLabel, dayWords, hue, failure, actFailure,
  };
  if (typeof document === "undefined") return;

  // ── State ────────────────────────────────────────────────────────────

  const KEPT_FRESH_MS = 15 * 60 * 1000;   // a kept answer younger than this is drawn as it is; older, dimmed
  const KEPT_MAX = 40;

  const S = {
    active: false,
    ref: null,          // the screen shown: {addon, id, params}
    depth: 0,           // how many screens are under it (0: opened from the Library or a link)
    wire: null,         // what is drawn
    drawn: null,        // {ref, wire}: the last answer drawn for this very question (a failed filter goes back to it)
    stale: false,       // `wire` answers another question: dimmed, not pressable
    loading: false,
    busy: false,        // an action is on its way
    error: null,        // {text, retry} when there is nothing to draw
    filters: null,      // the filters' values as picked, until the answer comes
    forms: new Map(),   // section index → {shape, values, touched}
    round: 0,           // actions that went through: a form starts over after its submit worked
    seq: 0,             // the read whose answer counts
    timer: 0,
    readAt: 0,
    dialog: null,       // {close()} of the open dialog
  };
  const kept = new Map();   // address → {wire, at, scroll, focus}: `focus`, the control that was left
  let ui = null;            // the panel's parts

  // ── Elements ─────────────────────────────────────────────────────────

  /** An element: attributes (null / false left out), `text`, `on: {event: fn}`, then its children (null left out). */
  function h(tag, props, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(props || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "on") for (const [name, fn] of Object.entries(v)) el.addEventListener(name, fn);
      else if (k === "text") el.textContent = str(v);
      else el.setAttribute(k, v === true ? "" : String(v));
    }
    for (const kid of kids) if (kid) el.appendChild(kid);
    return el;
  }
  /** Someone's words: in their own direction. */
  const words = (tag, text, cls, more) => h(tag, { class: cls, dir: "auto", text, ...(more || {}) });
  const icon = (name, cls) => h("i", { "data-lucide": /^[a-z0-9-]+$/.test(str(name)) ? name : "circle", "aria-hidden": "true", class: cls });
  const drawIcons = () => { try { window.lucide?.createIcons(); } catch (_) { /* ignore */ } };

  /** Sets `box`'s children to `parts` ({key, sig, make}): one whose `sig` did not change keeps its element, so what
   *  is being typed, the caret and an open menu survive a refresh. */
  function fill(box, parts) {
    const old = new Map([...box.children].map((c) => [c.danaKey, c]));
    const next = parts.filter(Boolean).map((p) => {
      const was = old.get(p.key);
      if (was && was.danaSig === p.sig) return was;
      const el = p.make();
      el.danaKey = p.key;
      el.danaSig = p.sig;
      return el;
    });
    for (const c of [...box.children]) if (!next.includes(c)) c.remove();
    next.forEach((el, i) => { if (box.children[i] !== el) box.insertBefore(el, box.children[i] || null); });
  }
  const sig = (...v) => JSON.stringify(v);

  /** The control with the key `k` (what had the focus before a part was drawn again). */
  const byKey = (k) => [...ui.panel.querySelectorAll("[data-k]")].find((e) => e.getAttribute("data-k") === k) || null;

  function build() {
    if (ui) return;
    const panel = document.getElementById("panel-screens");
    ui = { panel, head: h("div", { class: "ads-headbox" }), bar: h("div", { class: "ads-bar", role: "progressbar", "aria-label": "Loading", "aria-hidden": "true" }),
      filters: h("div", { class: "ads-filterbox" }), body: h("div", { class: "ads-body" }), scroll: null };
    ui.scroll = h("div", { class: "ads-scroll", tabindex: "-1" }, h("div", { class: "dn-place ads-place" }, ui.filters, ui.bar, ui.body));
    panel.appendChild(ui.head);
    panel.appendChild(ui.scroll);
  }

  // ── Drawing ──────────────────────────────────────────────────────────

  function paint() {
    if (!S.active) return;
    build();
    const f = document.activeElement;
    const inside = Boolean(f && ui.panel.contains(f));
    const k = inside && f.getAttribute ? f.getAttribute("data-k") : null;
    paintHead();
    paintFilters();
    fill(ui.body, bodyParts());
    paintState();
    drawIcons();
    // The keyboard stays where it was: the same control drawn again, else the screen (its row is gone).
    if (inside && !ui.panel.contains(document.activeElement)) (k && byKey(k) ? byKey(k) : ui.scroll).focus({ preventScroll: true });
  }

  /** What changes without drawing anything again: the loading bar, dimmed, waiting for an action. */
  function paintState() {
    const reading = S.loading && Boolean(S.wire);
    ui.bar.classList.toggle("on", reading);
    ui.bar.setAttribute("aria-hidden", String(!reading));
    ui.body.classList.toggle("stale", S.stale);
    ui.body.classList.toggle("busy", S.busy);
    ui.head.classList.toggle("busy", S.busy || S.stale);
    ui.body.inert = S.stale;
    if (S.loading || S.busy) ui.body.setAttribute("aria-busy", "true"); else ui.body.removeAttribute("aria-busy");
  }

  /** The user's places of this add-on: its screens in the Library and its own pages. */
  const ownPlaces = () => (typeof nav === "undefined" || !S.ref ? [] : nav.entries.filter((e) => e.addon === S.ref.addon && e.nav));
  const placeId = () => `screens/${S.ref.addon}/${S.ref.id}`;
  const isPlace = () => typeof nav === "undefined" || !nav.entries.length || nav.entries.some((e) => e.id === placeId());

  function paintHead() {
    if (!ui || !S.ref) return;
    const w = S.wire;
    const listed = typeof nav === "undefined" ? null : nav.entries.find((e) => e.id === placeId());
    const title = w ? str(w.title) : listed ? listed.label : "";
    const back = S.depth > 0 || !isPlace();
    const primary = w && usable(w.primary) ? w.primary : null;
    fill(ui.head, [{ key: "head", sig: sig(title, w && w.subtitle, back, primary), make: () => h("header", { class: `top-bar ads-head${back ? " page-header" : ""}` },
      back && h("button", { type: "button", class: "icon-btn dn-back", title: "Back", "aria-label": "Back", "data-k": "back", on: { click: goBack } }, icon("arrow-left")),
      h("div", { class: "ibx-titles" }, words("h1", title, "top-bar-title"), w && w.subtitle ? words("p", w.subtitle, "ibx-kicker") : null),
      primary && words("button", primary.label, `${primary.destructive ? "btn-ghost-danger" : "btn-primary"} ads-primary`,
        { type: "button", "data-k": "primary", on: { click: () => press(primary) } })) }]);
  }

  function bodyParts() {
    if (S.error) return [{ key: "error", sig: sig(S.error), make: () => h("div", { class: "dn-empty", role: "alert" }, words("p", S.error.text),
      S.error.retry && h("button", { type: "button", class: "btn-tonal", "data-k": "retry", text: "Try again", on: { click: () => { S.error = null; paint(); load(); } } })) }];
    if (!S.wire) return [{ key: "wait", sig: "", make: () => h("div", { class: "ads-skel", role: "status", "aria-label": "Opening" },
      h("div", { class: "dn-shimmer" }), h("div", { class: "dn-shimmer" }), h("div", { class: "dn-shimmer" })) }];
    return list(S.wire.sections).map((s, i) => ({ key: `s${i}`, sig: sectionSig(s, i), make: () => sectionEl(s, i) }));
  }

  /** A form's values: what the user changed stays through the screen's own refreshes; the rest follows the server.
   *  `given`: the server's value each was drawn with, so a form being written is not drawn again. */
  function formState(form, i) {
    const inputs = drawn(form.inputs);
    const shape = sig(inputs.map((x) => [x.name, x.type]));
    let st = S.forms.get(i);
    if (!st || st.shape !== shape) S.forms.set(i, st = { shape, values: {}, given: {}, touched: new Set() });
    const start = initialValues(inputs);
    for (const x of inputs) if (!st.touched.has(x.name)) { st.values[x.name] = start[x.name]; st.given[x.name] = x.value; }
    return st;
  }

  function sectionSig(s, i) {
    const form = s.form && formState(s.form, i);
    const inputs = form ? list(s.form.inputs).map((x) => (form.touched.has(x.name) ? { ...x, value: form.given[x.name] } : x)) : null;
    return sig(s.title, s.text, s.rows, s.empty, inputs, s.form && s.form.submit, form ? [S.round, pathOf(S.ref)] : 0);
  }

  function sectionEl(s, i) {
    const rows = list(s.rows).filter((r) => str(r.title).trim());
    const id = `ads-h${i}`;
    return h("section", { class: "dn-section", "aria-labelledby": s.title ? id : null },
      s.title ? h("h2", { class: "dn-section-head" }, words("span", s.title, "dn-section-title", { id })) : null,
      s.text ? words("p", s.text, "ads-text") : null,
      rows.length ? h("ul", { class: "dn-group" }, ...rows.map((r, j) => rowEl(r, `${i}.${j}`)))
        : s.empty ? words("p", s.empty, "ads-note") : null,
      s.form ? formEl(s.form, i) : null);
  }

  function rowEl(r, k) {
    const t = r.trailing && typeof r.trailing === "object" ? r.trailing : {};
    const menu = list(r.menu).filter(usable);
    const target = r.open && r.open.screen ? r.open : null;
    const title = words("span", r.title, "dn-item-title");
    const button = usable(t.action) ? t.action : null;
    const tone = TONES.includes(t.tone) ? t.tone : "neutral";
    const trail = [
      button ? h("button", { type: "button", class: `dn-pill${button.destructive ? " danger" : ""}`, "data-k": `r${k}`,
        "aria-label": `${button.label}: ${r.title}`, on: { click: () => press(button) } }, words("span", button.label))
        : t.state ? words("span", t.state, `ads-state ${tone}`)
          : t.value ? words("span", t.value, "ads-value")
            : target && !menu.length ? icon("chevron-right") : null,
      menu.length ? h("button", { type: "button", class: "dn-overflow", title: "More", "aria-label": `More for ${r.title}`, "aria-haspopup": "menu",
        "aria-expanded": "false", "data-k": `m${k}`, on: { click: (e) => window.Dana.menu(e.currentTarget, menu.map((a) => ({
          label: a.label, danger: Boolean(a.destructive), onSelect: () => press(a) })), { label: `More for ${r.title}` }) } }, icon("more-horizontal")) : null,
    ].filter(Boolean);
    return h("li", { class: `dn-item ads-row${target ? " clickable" : ""}` },
      r.icon ? h("span", { class: "dn-item-lead round ads-icon" }, icon(r.icon))
        : r.initials ? h("span", { class: "dn-item-lead round ads-initials", "aria-hidden": "true", text: r.initials,
          style: `background:var(--${hue(r.title)}-tint);color:var(--${hue(r.title)}-text)` }) : null,
      h("span", { class: "dn-item-text" },
        target ? h("button", { type: "button", class: "ads-hit", "data-k": `o${k}`, on: { click: () => { if (!S.stale) open(openFor(S.ref.addon, target)); } } }, title) : title,
        r.text ? words("span", r.text, "dn-item-sub") : null),
      trail.length ? h("span", { class: "dn-item-trail" }, ...trail) : null);
  }

  // ── Forms ────────────────────────────────────────────────────────────

  function formEl(form, i) {
    if (needsUpdate(form.inputs)) return h("p", { class: "ads-note", text: "Reload the page to edit this." });
    const inputs = drawn(form.inputs);
    const st = formState(form, i);
    const fields = inputs.map((x) => field(x, `f${i}.${x.name}`, st.values[x.name], (v) => {
      st.values[x.name] = v;
      st.touched.add(x.name);
    }));
    const problem = h("p", { class: "ads-problem", role: "alert", dir: "auto", hidden: true });
    const fail = (text) => { problem.textContent = text; problem.hidden = !text; };
    const submit = usable(form.submit) ? form.submit : null;
    return h("form", { class: "ads-form", novalidate: true, on: { submit: (e) => {
      e.preventDefault();
      if (!submit) return;
      fail("");
      const bad = problems(inputs, st.values);
      for (const f of fields) f.say(bad[f.name] || "");
      const first = fields.find((f) => bad[f.name]);
      if (first) { first.control.focus(); return; }
      press(submit, { inputs, values: { ...st.values }, fail });
    } } },
    h("div", { class: "dn-group" }, ...fields.map((f) => f.el)),
    problem,
    submit && words("button", submit.label, submit.destructive ? "btn-ghost-danger" : "btn-tonal", { type: "submit", "data-k": `f${i}` }));
  }

  /** One input of a form: {name, el, control, say(words)}; `changed` gets every new value. */
  function field(input, k, value, changed) {
    const id = `ads-${k.replace(/[^a-z0-9_]/g, "-")}`;
    const error = h("p", { class: "ads-problem", id: `${id}-e`, hidden: true });
    const label = words("label", input.label, "form-label", { for: id, id: `${id}-l` });
    const common = { id, "data-k": k, "aria-describedby": `${id}-e`, "aria-required": input.required ? "true" : null };
    const typed = (e) => { changed(e.target.value); say(""); };
    let control;
    let more = null;
    if (input.type === "toggle") {
      control = h("input", { ...common, type: "checkbox", role: "switch", class: "ads-switch", on: { change: (e) => changed(e.target.checked) } });
      control.checked = isOn(value);
    } else if (input.type === "choice") {
      let now = value;
      const shown = h("span", { class: "ads-choice-text", dir: "auto", id: `${id}-v` });
      const show = () => { const text = optionLabel(input, now); shown.textContent = text || input.placeholder || "Pick one"; shown.classList.toggle("none", !text); };
      control = h("button", { ...common, type: "button", class: "dn-input ads-choice", "aria-haspopup": "dialog", "aria-labelledby": `${id}-l ${id}-v`,
        on: { click: async () => { const v = await pick(input, now); if (v !== null) { now = v; show(); changed(v); say(""); } } } }, shown, icon("chevron-down"));
      show();
    } else if (input.type === "multiline") {
      const count = h("p", { class: "ads-count", "aria-live": "polite", hidden: true });
      const counted = (v) => { count.hidden = v.length < MAX_LONG_TEXT * 0.9; count.textContent = `${v.length.toLocaleString("en")} of ${MAX_LONG_TEXT.toLocaleString("en")} characters`; };
      control = h("textarea", { ...common, class: "dn-input ads-long", dir: "auto", rows: "4", maxlength: String(MAX_LONG_TEXT), placeholder: input.placeholder,
        on: { input: (e) => { typed(e); counted(e.target.value); } } });
      control.value = value;
      counted(value);
      more = count;
    } else {
      control = h("input", { ...common, class: "dn-input", dir: "auto", autocomplete: "off", placeholder: input.placeholder,
        type: ["date", "time"].includes(input.type) ? input.type : "text", inputmode: input.type === "number" ? "decimal" : null, on: { input: typed } });
      control.value = value;
    }
    function say(text) {
      error.textContent = text;
      error.hidden = !text;
      if (text) control.setAttribute("aria-invalid", "true"); else control.removeAttribute("aria-invalid");
    }
    return { name: input.name, control, say, el: h("div", { class: `ads-field ${input.type}` }, label, control, more, error) };
  }

  // ── Filters ──────────────────────────────────────────────────────────

  function paintFilters() {
    const f = S.wire && S.wire.filters;
    const inputs = f ? drawn(f.inputs) : [];
    const values = S.filters || initialValues(inputs);
    fill(ui.filters, inputs.length ? [{ key: "filters", sig: sig(f, values), make: () => filterBar(f, inputs, values) }] : []);
  }

  function filterBar(f, inputs, values) {
    const set = (name, v) => applyFilters(inputs, { ...values, [name]: v });
    const many = inputs.filter((i) => i.type === "choice" && list(i.options).length > SEGMENTS);
    const swap = Array.isArray(f.swap) && f.swap.length === 2 && f.swap.every((n) => inputs.some((i) => i.name === n)) ? f.swap : null;
    const pair = swap ? swap.map((n) => inputs.find((i) => i.name === n)) : [];
    const card = swap && pair.every((i) => many.includes(i));   // both are fields: one card with ⇅ beside them
    const exchange = () => applyFilters(inputs, swapped(values, swap));
    const swapButton = (cls) => { const says = `Swap ${pair[0].label} and ${pair[1].label}`;
      return h("button", { type: "button", class: `icon-btn tonal ${cls}`, title: says, "aria-label": says, "data-k": "q-swap", on: { click: exchange } }, icon("arrow-up-down")); };
    const choice = (i) => h("button", { type: "button", class: "ads-filter", "data-k": `q-${i.name}`, "aria-haspopup": "dialog",
      on: { click: async () => { const v = await pick(i, values[i.name]); if (v !== null) set(i.name, v); } } },
    words("span", i.label, "ads-filter-label"), words("span", optionLabel(i, values[i.name]) || i.placeholder || "Pick one", "ads-filter-value"));
    const segments = (i) => h("div", { class: "dn-seg ads-seg", role: "group", "aria-label": i.label }, ...list(i.options).map((o, n) => h("button", {
      type: "button", class: "dn-seg-btn", "aria-pressed": String(str(o.value) === str(values[i.name])), "data-k": `q-${i.name}-${n}`,
      on: { click: () => set(i.name, str(o.value)) } }, words("span", o.label || o.value))));
    const small = inputs.filter((i) => ["date", "time", "toggle"].includes(i.type));
    const typed = inputs.filter((i) => ["text", "number"].includes(i.type));
    const segmented = inputs.filter((i) => i.type === "choice" && !many.includes(i));
    // A pair that is not two fields (two short choices, two dates): its ⇅ stands with the small buttons.
    const loose = swap && !card;
    return h("div", { class: "ads-filters", role: "group", "aria-label": "Show" },
      card && h("div", { class: "ads-pair" }, h("div", { class: "ads-pair-fields" }, ...pair.map(choice)), swapButton("ads-swap")),
      ...many.filter((i) => !card || !pair.includes(i)).map(choice),
      ...segmented.map(segments),
      (small.length || loose) && h("div", { class: "ads-small" }, ...small.map((i) => smallFilter(i, values[i.name], (v) => set(i.name, v))), loose && swapButton("")),
      ...typed.map((i) => typedFilter(i, values[i.name], (v) => set(i.name, v))));
  }

  /** A date ("Today"), a time or a toggle as one small button. */
  function smallFilter(i, value, changed) {
    if (i.type === "toggle") return h("button", { type: "button", class: "chip", "aria-pressed": String(isOn(value)), "data-k": `q-${i.name}`,
      on: { click: () => changed(!isOn(value)) } }, isOn(value) && icon("check"), words("span", i.label));
    const shown = (i.type === "date" ? dayWords(value) : str(value)) || i.label;
    const ask = async () => { const v = await when(i, value); if (v) changed(v); };
    const button = h("button", { type: "button", class: "dn-pill", "data-k": `q-${i.name}`, "aria-label": `${i.label}: ${shown}`, "aria-haspopup": "dialog",
      on: { click: ask } }, icon(i.type === "date" ? "calendar" : "clock"), words("span", shown));
    return button;
  }

  /** A text or number filter: applied on Enter or when the field is left. */
  function typedFilter(i, value, changed) {
    const says = i.placeholder || i.label;
    const el = h("input", { class: "dn-input", type: "text", dir: "auto", autocomplete: "off", inputmode: i.type === "number" ? "decimal" : null,
      placeholder: says, "aria-label": i.label, "data-k": `q-${i.name}`, on: { change: (e) => { if (e.target.value !== value) changed(e.target.value); } } });
    el.value = value;
    return el;
  }

  function applyFilters(inputs, values) {
    if (S.busy) return;
    const ref = filtered(S.ref, inputs, values);
    if (pathOf(ref) === pathOf(S.ref)) return;
    go(ref, "replace", values);
  }

  // ── Dialogs: a question, one of many, a day or a time ────────────────

  /** A dialog on the scrim; resolves with what `make(done)` gave `done`, null when it was closed. The keyboard stays
   *  inside and goes back to the control that opened it. */
  function dialog(cls, attrs, make) {
    S.dialog?.close();
    const from = document.activeElement;
    const k = from && from.getAttribute ? from.getAttribute("data-k") : null;
    return new Promise((resolve) => {
      const done = (v) => {
        if (S.dialog !== me) return;
        S.dialog = null;
        overlay.remove();
        const to = from && from.isConnected ? from : ui && k ? byKey(k) : null;
        if (to && to.focus) to.focus({ preventScroll: true });
        resolve(v === undefined ? null : v);
      };
      const me = { close: () => done(null) };
      S.dialog = me;
      const { kids, focus } = make(done);
      const card = h("div", { class: `ibx-modal-card ${cls}`, "aria-modal": "true", ...attrs }, ...kids);
      const overlay = h("div", { class: "ibx-modal", on: {
        click: (e) => { if (e.target === overlay) done(null); },
        keydown: (e) => {
          if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); done(null); return; }
          if (e.key !== "Tab") return;
          const stops = [...card.querySelectorAll("button, input, [tabindex]")].filter((x) => !x.disabled && x.getAttribute("tabindex") !== "-1");
          const at = stops.indexOf(document.activeElement);
          const to = e.shiftKey ? (at <= 0 ? stops[stops.length - 1] : null) : at === stops.length - 1 ? stops[0] : null;
          if (to) { e.preventDefault(); to.focus(); }
        },
      } }, card);
      document.body.appendChild(overlay);
      drawIcons();
      focus.focus();
    });
  }

  /** Asks `question` before `action` runs: true, or null. */
  function ask(question, action, destructive) {
    return dialog("ads-ask", { role: "alertdialog", "aria-labelledby": "ads-q" }, (done) => {
      const yes = words("button", action.label, `btn-primary${destructive ? " danger" : ""}`, { type: "button", on: { click: () => done(true) } });
      const no = h("button", { type: "button", class: "btn-text", text: "Cancel", on: { click: () => done(null) } });
      return { kids: [words("p", question, "ads-question", { id: "ads-q" }), h("div", { class: "ibx-btns" }, no, yes)], focus: destructive ? no : yes };
    });
  }

  /** Picking one of `input`'s options (searched when there are many): its value, or null. */
  function pick(input, value) {
    const options = list(input.options);
    const many = options.length >= SEARCH_FROM;
    return dialog(`ads-pick${many ? " many" : ""}`, { role: "dialog", "aria-labelledby": "ads-pick-t" }, (done) => {
      let shown = options;
      let at = Math.max(0, options.findIndex((o) => str(o.value) === str(value)));
      const box = h("ul", { class: "ads-options", role: "listbox", id: "ads-options", "aria-labelledby": "ads-pick-t", tabindex: many ? "-1" : "0" });
      const keys = many ? h("input", { class: "dn-input", type: "search", role: "combobox", dir: "auto", autocomplete: "off", "aria-expanded": "true", "aria-controls": "ads-options",
        "aria-autocomplete": "list", placeholder: "Search", "aria-label": `Search ${input.label}` }) : box;
      const mark = (i) => {
        at = Math.max(0, Math.min(i, shown.length - 1));
        [...box.children].forEach((el, n) => el.classList.toggle("at", n === at && shown.length > 0));
        if (shown.length) { keys.setAttribute("aria-activedescendant", `ads-o${at}`); box.children[at].scrollIntoView?.({ block: "nearest" }); }
        else keys.removeAttribute("aria-activedescendant");
      };
      const draw = () => {
        for (const c of [...box.children]) c.remove();
        shown.forEach((o, n) => {
          const on = str(o.value) === str(value);
          box.appendChild(h("li", { class: "ads-option", role: "option", id: `ads-o${n}`, "aria-selected": String(on), on: { click: () => done(str(o.value)) } },
            h("span", { class: "dn-item-text" }, words("span", o.label || o.value, "ads-option-label"), o.hint ? words("span", o.hint, "dn-item-sub") : null), on && icon("check")));
        });
        none.hidden = shown.length > 0;
        drawIcons();
        mark(at);
      };
      const none = h("p", { class: "ads-none", text: "Nothing matches.", role: "status", hidden: true });
      keys.addEventListener("keydown", (e) => {
        const to = { ArrowDown: at + 1, ArrowUp: at - 1, PageDown: at + 8, PageUp: at - 8, ...(many ? {} : { Home: 0, End: shown.length - 1 }) }[e.key];
        if (to !== undefined) { e.preventDefault(); mark(to); }
        else if (e.key === "Enter" || (e.key === " " && !many)) { e.preventDefault(); if (shown[at]) done(str(shown[at].value)); }
      });
      if (many) keys.addEventListener("input", () => { shown = matching(options, keys.value); at = 0; draw(); });
      draw();
      return { kids: [h("div", { class: "ads-pick-head" }, words("h3", input.label, "", { id: "ads-pick-t" }),
        h("button", { type: "button", class: "icon-btn", title: "Close", "aria-label": "Close", on: { click: () => done(null) } }, icon("x"))),
      many ? keys : null, none, box], focus: keys };
    });
  }

  /** Picking a day or a time: "2026-12-07" / "08:30", or null. */
  function when(input, value) {
    const day = input.type === "date";
    return dialog("ads-when", { role: "dialog", "aria-labelledby": "ads-when-t" }, (done) => {
      const el = h("input", { class: "dn-input", type: input.type, "aria-labelledby": "ads-when-t" });
      el.value = value;
      const two = (n) => String(n).padStart(2, "0");
      const now = () => { const d = new Date(); return day ? `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}` : `${two(d.getHours())}:${two(d.getMinutes())}`; };
      const text = (label, run) => h("button", { type: "button", class: "btn-text", text: label, on: { click: run } });
      const ok = h("button", { type: "submit", class: "btn-primary", text: "OK" });
      return { kids: [h("form", { novalidate: true, on: { submit: (e) => { e.preventDefault(); done(el.value || null); } } },
        words("h3", input.label, "", { id: "ads-when-t" }), el,
        h("div", { class: "ibx-btns" }, text(day ? "Today" : "Now", () => done(now())), text("Cancel", () => done(null)), ok))], focus: el };
    });
  }

  // ── Buttons ──────────────────────────────────────────────────────────

  async function request(method, path, body) {
    const init = { method, credentials: "same-origin", cache: "no-store", headers: {} };
    if (body !== undefined) { init.headers["Content-Type"] = "application/json"; init.body = JSON.stringify(body); }
    try {
      const r = await fetch(path, init);
      let data = null;
      try { data = await r.json(); } catch (_) { /* empty */ }
      return { status: r.status, body: data };
    } catch (_) {
      return { status: 0, body: null };
    }
  }

  const say = (text, action, sticky) => showAppToast(text, action, sticky);
  /** What went wrong stays until it is dismissed. */
  const complain = (text) => say(text, { label: "Dismiss", run() {} }, true);

  /** A button pressed: its question first, then the screen it opens or the action. A form's submit gives its
   *  `inputs` and `values`, and `fail(words)` to say a refusal beside it. */
  async function press(action, form = {}) {
    if (S.busy || S.stale) return;
    if (action.confirm && !(await ask(action.confirm, action, Boolean(action.destructive)))) return;
    const next = openFor(S.ref.addon, action.open, form.inputs, form.values);
    if (next) { open(next); return; }
    if (action.link) { follow(action.link); return; }
    await run(action, form, Boolean(action.confirm));
  }

  /** Another place in Dana by its path: a screen opens over this one, a page takes its place (Back returns here). */
  function follow(link) {
    const ref = String(link).startsWith("/screens/") ? parse(link) : null;
    if (ref) { open(ref); return; }
    const to = window.DanaLive.openTarget(link);
    if (to && to.type === "screen") openScreen(to.id, to.arg);
  }

  async function run(action, form, confirmed) {
    if (S.busy) return;
    const at = pathOf(S.ref);
    const { addon } = S.ref;
    const here = () => S.active && S.ref && pathOf(S.ref) === at;
    setBusy(true);
    const what = action.tool ? { tool: action.tool } : { action: action.action };
    const r = await request("POST", `/api/screens/${addon}/act`, { ...what, args: argsFor(action, form.inputs || [], form.values), confirmed });
    if (r.status === 409 && r.body && r.body.error === "needs_confirmation") {
      setBusy(false);
      if (here() && await ask(str(r.body.confirm) || `${action.label}?`, action, true)) await run(action, form, true);
      return;
    }
    if (r.status < 200 || r.status >= 300 || !r.body) {
      setBusy(false);
      const text = actFailure(r.status, r.body);
      if (form.fail && here()) form.fail(text); else complain(text);
      return;
    }
    const undo = r.body.undo_id ? { label: "Undo", run: () => takeBack(r.body.undo_id) } : null;
    // The screen it opens is the answer when it says nothing.
    if (r.body.message || undo || !r.body.open) say(str(r.body.message) || "Done", undo);
    if (here()) {
      S.forms.clear();
      S.round += 1;
      const next = openFor(addon, r.body.open);
      if (next) { setBusy(false); open(next); return; }
      await load(true);
    }
    setBusy(false);
  }

  async function takeBack(id) {
    const r = await request("POST", `/api/undo/${encodeURIComponent(id)}`);
    if (r.status >= 200 && r.status < 300) say("Undone"); else complain(r.status ? "Too late to undo that." : "No connection: nothing changed.");
    if (S.active) load(true);
  }

  function setBusy(on) {
    S.busy = on;
    if (ui) paintState();
  }

  // ── Reading a screen ─────────────────────────────────────────────────

  function keep(ref, wire) {
    const at = pathOf(ref);
    const was = kept.get(at);
    kept.delete(at);
    kept.set(at, { wire, at: Date.now(), scroll: was ? was.scroll : 0, focus: was ? was.focus : null });
    if (kept.size > KEPT_MAX) kept.delete(kept.keys().next().value);
  }

  /** Shows `ref`: its kept answer when there is one, else (`dimmed`) what is on screen, while the fresh one is read. */
  function start(ref, { dimmed = false, filters = null, restore = false } = {}) {
    const was = kept.get(pathOf(ref));
    const fresh = Boolean(was && Date.now() - was.at < KEPT_FRESH_MS);
    S.ref = ref;
    S.wire = was ? was.wire : dimmed ? S.wire : null;
    S.stale = Boolean(S.wire) && !fresh;
    if (!dimmed) S.drawn = null;
    S.filters = filters;
    S.error = null;
    S.forms.clear();
    paint();
    if (typeof highlightNav === "function") highlightNav("screens");
    if (!dimmed) ui.scroll.scrollTop = restore && was ? was.scroll : 0;
    if (restore && was && was.focus) byKey(was.focus)?.focus({ preventScroll: true });
    load();
  }

  async function load(quiet = false) {
    clearTimeout(S.timer);
    const seq = ++S.seq;
    const ref = S.ref;
    S.loading = true;
    paintState();
    const r = await request("GET", apiOf(ref));
    if (seq !== S.seq || !S.active) return;
    S.loading = false;
    S.readAt = Date.now();
    if (r.status === 200 && r.body && typeof r.body.title === "string") {
      const first = !S.drawn && !S.wire;
      keep(ref, r.body);
      Object.assign(S, { wire: r.body, drawn: { ref, wire: r.body }, stale: false, filters: null, error: null });
      if (first) window.Dana?.motion?.arrive(ui.body);
      paint();
    } else failed(ref, r, quiet);
    schedule();
  }

  function failed(ref, r, quiet) {
    const text = failure(r.status, r.body);
    // Another question of the same screen (a filter): back to the last one it answered.
    if (S.drawn && pathOf(S.drawn.ref) !== pathOf(ref) && (S.stale || r.status === 404)) {
      Object.assign(S, { ref: S.drawn.ref, wire: S.drawn.wire, stale: false, filters: null });
      history.replaceState(history.state, "", pathOf(S.ref));
      complain(text);
    } else if (r.status === 404) {
      kept.delete(pathOf(ref));
      // Gone (a plant forgotten, a matter closed): one level up. After its own button the answer already said why.
      if (S.depth > 0) { if (!quiet) complain(text); history.back(); return; }
      Object.assign(S, { wire: null, drawn: null, stale: false, error: { text, retry: false } });
    } else if (S.wire) {
      if (!quiet) complain(`Couldn't refresh. ${text}`);
      S.stale = false;
    } else S.error = { text, retry: r.status !== 403 };
    paint();
  }

  /** The screen's own refresh, only while it is on screen in a tab someone sees. */
  function schedule() {
    clearTimeout(S.timer);
    const every = S.wire && Number(S.wire.refresh) > 0 ? Math.max(15, Number(S.wire.refresh)) * 1000 : 0;
    if (!every || !S.active || document.hidden) return;
    S.timer = setTimeout(() => { if (S.busy || S.dialog) schedule(); else load(true); }, Math.max(0, S.readAt + every - Date.now()));
  }

  // ── Moving between screens ───────────────────────────────────────────

  /** The screen the address bar names, or null. */
  const here = () => (location.pathname.startsWith("/screens/") ? parse(location.pathname + location.search) : null);

  function rememberPlace() {
    const was = S.ref && kept.get(pathOf(S.ref));
    if (!was || !ui) return;
    was.scroll = ui.scroll.scrollTop;
    const f = document.activeElement;
    was.focus = f && ui.panel.contains(f) ? f.getAttribute("data-k") : null;
  }

  /** Shows `ref` over this one ("push": Back comes back here) or instead of it ("replace"). */
  function go(ref, how, filters = null) {
    rememberPlace();
    if (how === "push") S.depth += 1;
    history[`${how}State`]({ depth: S.depth }, "", pathOf(ref));
    start(ref, { dimmed: how === "replace", filters });
  }

  /** A row's or a button's next screen; the screen already shown is replaced (a form that searches it). */
  function open(ref) {
    const same = S.ref.addon === ref.addon && S.ref.id === ref.id;
    go(ref, same ? "replace" : "push");
    if (!same) ui.scroll.focus({ preventScroll: true });
  }

  /** One level up: the screen before; for one opened by a link, its add-on's first place. */
  function goBack() {
    if (S.depth > 0) { history.back(); return; }
    const up = ownPlaces()[0];
    openScreen(up ? up.id : "now");
  }

  window.addEventListener("popstate", () => {
    S.dialog?.close();
    const ref = here();
    const state = history.state || {};
    if (ref) {
      if (!S.active) { openScreen("screens", pathOf(ref)); return; }
      rememberPlace();
      S.depth = state.depth || 0;
      start(ref, { restore: true });
    } else if (S.active || state.danaTab) {
      // Back past the first screen: the place it was opened from.
      openScreen(state.danaTab || (typeof routeOf === "function" && routeOf(location.pathname, location.hash)) || "now");
    }
  });

  document.addEventListener("visibilitychange", () => { if (S.active) schedule(); });

  window.DanaScreens = {
    /** The screen named by `link` ("garden/beds?season=spring"; none: the last one) is the one on screen; `from`: the
     *  place it was opened from. */
    show(link, from) {
      const ref = parse(link) || S.ref;
      if (!ref) { setTimeout(() => openScreen("now"), 0); return; }
      const at = here();
      rememberPlace();
      if (at && pathOf(at) === pathOf(ref)) S.depth = (history.state && history.state.depth) || 0;
      else {
        if (!at) history.replaceState({ ...(history.state || {}), danaTab: from || "now" }, "");
        S.depth = 0;
        history.pushState({ depth: 0 }, "", pathOf(ref));
      }
      S.active = true;
      build();
      start(ref, { restore: Boolean(at) });
    },
    /** Another place (`to`) comes on screen: it gets an address of its own, so Back returns here. */
    hide(to) {
      if (!S.active) return;
      rememberPlace();
      S.active = false;
      S.seq += 1;
      S.loading = false;
      clearTimeout(S.timer);
      S.dialog?.close();
      if (here()) history.pushState({ danaTab: to }, "", "/");
    },
    here: () => { const ref = here(); return ref ? pathOf(ref) : null; },
    current: () => (S.active ? S.ref : null),
    /** The Library's places changed: whether this one is a place decides its back arrow. */
    navChanged() { if (S.active) { paintHead(); drawIcons(); } },
  };
})();
