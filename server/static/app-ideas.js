/* What Dana suggests (docs/looks.md): her ideas on the web, a page of the Day (static/app-day.js), beside it or over it.
 *
 * The Day hands over its line's `ideas` with take() and asks for the page with draw(); this file keeps what the user typed,
 * picked and answered, whatever is read again around it. One idea is open, the others are one line each. What was answered
 * stays in its place as one line with Undo, until a later reading of the day.
 *
 *   POST /api/now/act {id: "idea:<id>", action: "do" {step, text?} | "later" {until} | "no" {reason?} | "open"}
 *   GET  /api/ideas (put off, before, when she looked) · GET /api/ideas/{id} · POST /api/ideas/seen {ids}
 *   POST /api/looks (look now) · POST /api/undo/{id} · POST /api/chat/context {kind: "idea", id}
 *
 * Its address is /ideas and /ideas/<id>, over the day's own, so Back returns to the day. Not a core screen: openScreen
 * (app-nav.js) hands "ideas" to open(). briefing(el, ideas) draws them inside the morning briefing.
 * Pure parts (tested by tests/test_web_ideas.mjs): merge, view, callsOf, toWhom, outcome, lookedAt, became. */
(() => {
  "use strict";

  const ADDON = "looks";                    // whose they are: the Library lists the page while it is on
  const SCREEN = "/screens/looks/looks";    // "What Dana looks at"
  const HOLD_MS = 8000;                     // an answered idea's line stays at least this long
  const SEEN_MS = 1000, LIST_MS = 50000, POLL_MS = 5000;
  const TEXT_MAX = 4000;                    // addons/looks/steps.py, TEXT_MAX
  const BEFORE_SHOWN = 10;
  const ICONS = { reply: "message-circle", plan: "calendar-days", remind: "bell", money: "wallet", family: "users", home: "house", health: "heart-pulse",
                  buy: "shopping-cart", prepare: "file-text", tidy: "archive", travel: "plane", work: "briefcase", other: "lightbulb" };
  const BECAME = { done: "Done", no: "Not wanted", over: "No longer so", expired: "Not answered", later: "Put off", running: "Under way", open: "Shown" };
  const AGAIN = ["later", "no", "over", "expired"];   // what `open` brings back

  const S = {
    rows: [],              // the ideas in order, those just answered among them
    later: [], reasons: [],
    answered: new Map(),   // id → {kind: "done" | "no" | "later", said, undo, reasoned, at}
    busy: new Map(),       // id → what was pressed
    errors: new Map(),     // id → what went wrong
    typed: new Map(),      // id → [the text typed, by step]
    picked: new Map(),     // id → the step shown
    read: new Set(),       // the ids whose page is unfolded
    open: undefined,       // the id the user opened; null: folded all; undefined: the first
    seen: new Set(), seenTimer: null,
    list: null, listAt: 0, listBad: 0, loading: false,   // GET /api/ideas
    folds: new Set(),      // "off", "before"
    running: false, poll: null, said: "",
    asked: "", other: null,                              // an idea a link named that is not shown any more
    picks: false, shown: false,
  };

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const arr = (v) => (Array.isArray(v) ? v : []);
  const icon = (name) => `<i data-lucide="${name}" aria-hidden="true"></i>`;
  const iconOf = (kind) => (Object.prototype.hasOwnProperty.call(ICONS, kind) ? ICONS[kind] : ICONS.other);

  // ── The rules (pure) ─────────────────────────────────────────────────

  /** The rows after a new reading: its ideas in its order; a row in `held` that left it keeps its place. */
  function merge(rows, items, held) {
    const out = arr(items).filter((i) => i && i.id);
    const there = new Set(out.map((i) => i.id));
    rows.forEach((r, at) => { if (!there.has(r.id) && held(r.id)) out.splice(Math.min(at, out.length), 0, r); });
    return out;
  }

  /** The step on screen: {steps, n, step, text, own, canDo}; `step` null when nothing was prepared to do. */
  function view(i, picked = 0, typed = []) {
    const steps = arr(i.steps);
    const n = steps[picked] ? picked : 0;
    const step = steps[n] || null;
    const own = step && typeof step.text === "string" ? step.text : null;
    const text = own === null ? null : typed[n] === undefined ? own : typed[n];
    return { steps, n, step, text, own, canDo: Boolean(step) && (text === null || Boolean(text.trim())) };
  }

  /** "2026-12-31" and "2026-12-31T19:30:00+02:00" as people say them; anything else as it is. */
  function factText(value) {
    const s = String(value ?? "");
    const m = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}:\d{2})(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$/.exec(s);
    const d = m && new Date(Date.UTC(+m[1], +m[2] - 1, +m[3]));
    if (!d || Number.isNaN(d.getTime())) return s;
    const say = (o) => d.toLocaleDateString("en-GB", { timeZone: "UTC", ...o });
    return `${say({ weekday: "long" })}, ${say({ day: "numeric", month: "long" })}${m[4] ? ` ${m[4]}` : ""}`;
  }

  /** All a step will do, call by call: {title, body, label, facts}. The body the field holds is not said twice. */
  function callsOf(step) {
    return arr(step && step.calls).map((c, at) => ({
      title: String(c.title || ""), label: String(c.body_label || ""), body: at === 0 && typeof step.text === "string" ? "" : String(c.body || ""),
      facts: arr(c.facts).map(([k, v]) => [String(k ?? ""), factText(v)]) }));
  }

  /** "Send a WhatsApp message to Gal" over the field with the message: [before, who, after]. */
  function toWhom(title) {
    const s = String(title || "");
    const chat = /^Send an? (\S+) message to (.+)$/s.exec(s);
    if (chat) return ["To ", chat[2], ` on ${chat[1]}`];
    const mail = /^Send an email to (.+)$/s.exec(s);
    return mail ? ["To ", mail[1], " by email"] : ["", s, ""];
  }

  /** What the server's answer to `action` means: {ok, said, undo} or {ok: false, error, again} (`again`: read the day again). */
  function outcome(action, status, body) {
    const said = String((body && (body.message || body.error)) || "");
    if (status === 200 && body && body.ok !== false) return { ok: true, said: said || "Done", undo: body.undo_id || null };
    // Without Dana's own word (a connection that broke, a proxy's error) nobody knows whether it happened.
    return { ok: false, again: true, error: said || (action !== "do" ? (status ? "It didn't work. Try again." : "No connection: nothing changed.")
      : status && status < 500 ? `It could not be done (${status}).` : "Dana did not answer. It may have happened, so look first.") };
  }

  /** "Looked at 12:00", "Looked yesterday at 20:30", "Looked on 24 December". `now`: the user's clock (ISO). */
  function lookedAt(last, now) {
    const at = /^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})/.exec(String(last || ""));
    if (!at) return "Dana hasn't looked yet";
    const days = Math.round((Date.parse(String(now).slice(0, 10)) - Date.parse(at[1])) / 86400000);
    return days <= 0 ? `Looked at ${at[2]}` : days === 1 ? `Looked yesterday at ${at[2]}` : `Looked on ${factText(at[1]).split(", ")[1]}`;
  }

  /** What became of an idea, in a few words ("Not wanted, it was wrong"). */
  const became = (i) => (i.state === "later" && i.later_text ? i.later_text
    : i.state === "done" && i.reason ? "Already done" : `${BECAME[i.state] || ""}${i.state === "no" && i.reason ? `, ${i.reason}` : ""}`);

  /** On the folded line, only a time that is near: "by 21:20" within a day, else "". */
  const close = (i, now) => (Date.parse(i.by) - now < 86400000 ? `by ${/T(\d{2}:\d{2})/.exec(i.by)[1]}` : "");

  // ── Keeping ──────────────────────────────────────────────────────────

  const isNew = (i) => Boolean(i.new) && !S.seen.has(i.id);
  const live = () => S.rows.filter((i) => !S.answered.has(i.id));
  const held = (id) => S.busy.has(id) || (S.answered.has(id) && Date.now() - S.answered.get(id).at < HOLD_MS);

  /** A new reading of the ideas (the day line's, or GET /api/ideas; undefined: there are none). */
  function take(ideas) {
    const items = arr(ideas && ideas.items);
    for (const id of [...S.answered.keys()]) if (!held(id)) S.answered.delete(id);
    S.rows = merge(S.rows, items, held);
    if (ideas) { S.later = arr(ideas.later); S.reasons = arr(ideas.reasons); }
    const there = new Map(S.rows.map((i) => [i.id, i]));
    for (const kept of [S.errors, S.typed, S.picked]) for (const id of [...kept.keys()]) if (!there.has(id)) kept.delete(id);
    // Its steps changed (part of one was done): the words typed go with the one that is left.
    for (const [id, n] of [...S.picked]) {
      if (n < arr(there.get(id).steps).length) continue;
      S.picked.delete(id);
      const typed = S.typed.get(id);
      if (typed) S.typed.set(id, [typed[n]]);
    }
    if (S.open && !there.has(S.open)) S.open = undefined;
  }

  /** The row on the Day: {title, more, fresh}, or null when Dana suggests nothing. */
  function row() {
    const l = live();
    return l.length ? { title: l[0].title, more: l.length - 1, fresh: l.some(isNew) } : null;
  }

  function openId() {
    const l = live();
    if (S.open === null) return "";
    return (l.find((i) => i.id === S.open) || l[0] || {}).id || "";
  }

  // ── Drawing ──────────────────────────────────────────────────────────

  const quote = (label, body) => (body ? `<div class="idea-quote">${label ? `<span>${esc(label)}</span>` : ""}<p dir="auto">${esc(body)}</p></div>` : "");
  const factsHtml = (facts) => (facts.length ? `<dl class="idea-facts">${facts.map(([k, v]) => `<div><dt>${esc(k)}:</dt><dd><bdi>${esc(v)}</bdi></dd></div>`).join("")}</dl>` : "");
  const markdown = (text) => (typeof renderMarkdown === "function" ? renderMarkdown(text) : `<p>${esc(text)}</p>`);

  function stepHtml(i, v, busy) {
    const off = busy ? ' aria-disabled="true"' : "";
    const field = `idea-text-${esc(i.id)}`;
    const seg = v.steps.length > 1 ? `<div class="dn-seg idea-seg" role="group" aria-label="Which one">${v.steps.map((s, n) =>
      `<button type="button" class="dn-seg-btn" data-idea-step="${n}" data-k="step:${n}" aria-pressed="${n === v.n}"${off}><span dir="auto">${esc(s.label || n + 1)}</span></button>`).join("")}</div>` : "";
    const calls = callsOf(v.step);
    if (v.text === null) {
      return `${seg}<div class="idea-calls">${calls.map((c) => `<div class="idea-call"><p dir="auto">${esc(c.title)}</p>${quote(c.label, c.body)}${factsHtml(c.facts)}</div>`).join("")}</div>`;
    }
    const [first, ...rest] = calls;
    const [to, who, on] = toWhom(first && first.title);
    return `${seg}<label class="idea-to" for="${field}">${esc(to)}<bdi>${esc(who)}</bdi>${esc(on)}</label>
      <textarea class="form-control" id="${field}" dir="auto" rows="2" maxlength="${TEXT_MAX}" data-idea-text data-k="text"${busy ? " readonly" : ""}>${esc(v.text)}</textarea>
      ${first ? factsHtml(first.facts) : ""}${rest.length ? `<div class="idea-calls">${rest.map((c) => `<div class="idea-call"><p dir="auto">${esc(c.title)}</p>${quote(c.label, c.body)}${factsHtml(c.facts)}</div>`).join("")}</div>` : ""}`;
  }

  /** An idea answered: what came of it, Undo, and after a "no" why, if they like to say. */
  function answeredHtml(i, a) {
    const undo = a.undo ? `<button type="button" class="btn-text" data-idea-undo data-k="undo">Undo</button>` : "";
    const why = a.kind === "no" && !a.reasoned ? `<div class="idea-reasons" role="group" aria-label="Why not">${S.reasons.map((r) =>
      `<button type="button" class="btn-text" data-idea-reason="${esc(r.reason)}" data-k="why:${esc(r.reason)}">${esc(r.label)}</button>`).join("")}</div>` : "";
    return `<div class="idea-said" role="status" tabindex="-1" data-k="said">${icon(a.kind === "done" ? "check" : a.kind === "later" ? "clock" : "x")}<b>${esc(a.said)}</b><span dir="auto">${esc(i.title)}</span>${undo}</div>${why}`;
  }

  function ideaHtml(i, open, now) {
    const a = S.answered.get(i.id);
    if (a) return answeredHtml(i, a);
    const head = `<h3><button type="button" class="idea-head" data-idea-toggle data-k="head" aria-expanded="${open}">${icon(iconOf(i.kind))}<span class="idea-title" dir="auto">${esc(i.title)}</span>`
      + `${!open && close(i, now) ? `<span class="idea-by">${close(i, now)}</span>` : ""}</button></h3>`;
    if (!open) return head;
    const v = view(i, S.picked.get(i.id), S.typed.get(i.id));
    const doing = S.busy.get(i.id) || "";
    const off = doing ? ' aria-disabled="true"' : "";
    const error = S.errors.get(i.id) || i.result || "";
    const from = [...arr(i.sources).length ? [arr(i.sources).join(", ")] : [], ...i.by_text ? [i.by_text] : []];
    const main = v.step
      ? `<button type="button" class="btn-primary" data-idea-do data-k="do"${doing ? off : v.canDo ? "" : " disabled"}>${esc(doing === "do" ? (v.step.sends ? "Sending…" : "Working…") : v.step.button || v.step.label || "Do it")}</button>`
      : `<button type="button" class="btn-tonal" data-idea-done data-k="done"${off}>Done</button>`;
    return `${head}<div class="idea-body">
      ${i.why ? `<p class="idea-why" dir="auto">${esc(i.why)}</p>` : ""}
      ${from.length ? `<p class="idea-from">${from.map((f) => `<bdi>${esc(f)}</bdi>`).join(" · ")}</p>` : ""}
      ${i.page ? `<div class="idea-page${S.read.has(i.id) ? " whole" : ""}"><div class="idea-page-text" dir="auto">${markdown(i.page)}</div><button type="button" class="btn-text" data-idea-read data-k="read" aria-expanded="${S.read.has(i.id)}">${S.read.has(i.id) ? "Show less" : "Read all"}</button></div>` : ""}
      ${v.step ? `<div class="idea-step">${stepHtml(i, v, doing)}</div>` : ""}
      <p class="idea-error" role="alert"${error ? "" : " hidden"}>${esc(error)}</p>
      <div class="idea-acts">${main}<span class="idea-quiet">
        <button type="button" class="btn-text" data-idea-ask data-k="ask"${off}>${doing === "ask" ? "Opening…" : "Ask Dana"}</button>
        <button type="button" class="btn-text" data-idea-later data-k="later" aria-haspopup="menu"${off}>Later</button>
        <button type="button" class="btn-text" data-idea-no data-k="no"${off}>No</button></span></div>
    </div>`;
  }

  const foldHtml = (key, ico, title, items, words, button) => {
    if (!items.length) return "";
    const open = S.folds.has(key);
    return `<button type="button" class="day-quiet" data-idea-fold="${key}" data-k="fold:${key}" aria-expanded="${open}">${icon(ico)}<b>${title}</b><span dir="auto">${open ? "" : esc(items.map((i) => i.title).join(", "))}</span>${icon("chevron-down")}</button>`
      + (open ? `<ul class="idea-old">${items.map((i) => `<li data-idea="${esc(i.id)}"><div><span dir="auto">${esc(i.title)}</span><small dir="auto">${esc(words(i))}</small></div>`
        + (AGAIN.includes(i.state) ? `<button type="button" class="btn-text" data-idea-again data-k="again:${esc(i.id)}" aria-label="${esc(`${button}: ${i.title}`)}">${button}</button>` : "") + `</li>`).join("")}</ul>` : "");
  };

  /** Under the ideas: what was put off, what became of the last ones, and when Dana looked. */
  function footHtml(now) {
    if (S.listBad === 403 || S.listBad === 404) return "";
    const l = S.list;
    if (!l) return "";
    const looked = S.running ? `<span role="status">Going over your things…</span>`
      : `<span role="status">${esc(S.said || lookedAt(l.last, now))}</span><button type="button" class="btn-text" data-idea-look data-k="look">Look now</button>`;
    const kept = (items) => arr(items).filter((i) => !S.answered.has(i.id));   // just answered: still in the list above
    return foldHtml("off", "clock", "Put off", kept(l.put_off), (i) => i.later_text || "", "Show now")
      + foldHtml("before", "history", "Before", kept(l.before).slice(0, BEFORE_SHOWN), became, "Show again")
      + `<div class="idea-foot">${looked}<button type="button" class="btn-text idea-what" data-idea-screen data-k="screen">What Dana looks at</button></div>`;
  }

  function noneHtml() {
    if (live().length || S.rows.length) return "";
    if (S.listBad === 403 || S.listBad === 404) return `<p class="day-none">Dana's suggestions are turned off. Add-ons has the switch.</p>`;
    if (S.listBad) return `<p class="day-none">The suggestions couldn't be read. Dana tries again in a moment.</p>`;
    return S.list || !S.picks ? `<p class="day-none">Nothing is worth your time right now. Dana will say when something is.</p>` : "";
  }

  /** An idea a link named that is no longer shown: what became of it. */
  function otherHtml() {
    const i = S.other;
    if (!i) return "";
    return `<div class="idea-said" data-idea="${esc(i.id || "")}">${icon("history")}<b>${esc(i.id ? became(i) : "This one is gone")}</b><span dir="auto">${esc(i.title || "")}</span>`
      + (AGAIN.includes(i.state) ? `<button type="button" class="btn-text" data-idea-again data-k="other">Show again</button>` : "") + `</div>`;
  }

  /** Fills `el` unless it shows that already; the keyboard and the cursor in the text stay where they were. */
  function fill(el, html) {
    if (el.ideaHtml === html) return;
    const at = el.contains(document.activeElement) ? document.activeElement : null;
    const k = at && at.closest("[data-k]") ? at.closest("[data-k]").dataset.k : "";
    const cursor = at && at.matches("textarea") ? [at.selectionStart, at.selectionEnd, at.scrollTop] : null;
    el.innerHTML = html;
    el.ideaHtml = html;
    for (const page of el.querySelectorAll(".idea-page-text")) sized.observe(page);
    if (!at) return;
    const to = el.querySelector(`[data-k="${CSS.escape(k)}"]:not(:disabled)`) || el.querySelector('[data-k="said"], [data-k="head"]');
    to?.focus({ preventScroll: true });
    if (cursor && to?.matches("textarea")) { to.setSelectionRange(cursor[0], cursor[1]); to.scrollTop = cursor[2]; }
  }

  // "Read all" shows only on a page longer than what is shown of it.
  const sized = typeof ResizeObserver === "undefined" ? { observe() {} } : new ResizeObserver((entries) => {
    for (const { target } of entries) {
      const box = target.parentElement;
      if (box && target.clientHeight && !box.classList.contains("whole")) box.classList.toggle("long", target.scrollHeight > target.clientHeight + 4);
    }
  });

  /** Someone is writing in this idea and only the reading around it changed: replacing the field would break off what they compose. */
  const writing = (el) => el.contains(document.activeElement) && document.activeElement.hasAttribute("data-idea-text");

  /** The page of the day in `el`. `picked`: the user opened it (else it stands beside the day by itself, without what is under it). */
  function draw(el, { shown, picked, now }) {
    S.shown = shown;
    S.picks = picked;
    if (!shown) { clearTimeout(S.seenTimer); S.seenTimer = null; return; }
    if (!el.firstChild) el.innerHTML = `<div class="idea-other"></div><div class="idea-list"></div><div class="idea-none"></div><div class="idea-under"></div>`;
    const [other, list, none, under] = el.children;
    fill(other, otherHtml());
    const open = openId(), at = Date.now();
    const have = new Map([...list.children].map((x) => [x.dataset.idea, x]));
    let cursor = list.firstElementChild;
    for (const i of S.rows) {
      let art = have.get(i.id);
      if (!art) { art = document.createElement("article"); art.dataset.idea = i.id; }
      have.delete(i.id);
      const isOpen = i.id === open;
      const typing = isOpen && writing(art) && !S.busy.has(i.id) && !S.answered.has(i.id) && !art.hasAttribute("aria-busy");
      if (!typing) fill(art, ideaHtml(i, isOpen, at));
      art.className = `idea${S.answered.has(i.id) ? " answered" : isOpen ? " open" : ""}`;
      if (S.busy.has(i.id)) art.setAttribute("aria-busy", "true"); else art.removeAttribute("aria-busy");
      if (art === cursor) cursor = cursor.nextElementSibling; else list.insertBefore(art, cursor);
    }
    for (const gone of have.values()) gone.remove();
    fill(none, noneHtml());
    fill(under, picked ? footHtml(now) : "");
    if (picked && Date.now() - S.listAt > LIST_MS) load();
    markSeen(el);
  }

  const paint = () => { if (typeof dayPaint === "function") dayPaint(); };
  const again = () => (typeof refreshNow === "function" ? refreshNow() : undefined);

  /** On screen for a second: the user saw them. */
  function markSeen(el) {
    if (S.seenTimer || !live().some(isNew)) return;
    S.seenTimer = setTimeout(async () => {
      S.seenTimer = null;
      if (!S.shown || document.hidden || el.offsetParent === null) return;
      const ids = live().filter(isNew).map((i) => i.id);
      if (!ids.length) return;
      ids.forEach((id) => S.seen.add(id));
      const r = await request("POST", "/api/ideas/seen", { ids });
      if (r.status !== 200) ids.forEach((id) => S.seen.delete(id));
      paint();
    }, SEEN_MS);
  }

  // ── Reading and acting ───────────────────────────────────────────────

  async function request(method, path, body) {
    const init = { method, cache: "no-store", credentials: "same-origin", headers: {} };
    if (body !== undefined) { init.headers["Content-Type"] = "application/json"; init.body = JSON.stringify(body); }
    let status = 0, data = null;
    try {
      const r = await fetch(path, init);
      status = r.status;
      data = await r.json();
    } catch (_) { /* no connection, or no JSON: said by the status */ }
    return { status, body: data };
  }

  async function load() {
    if (S.loading) return;
    S.loading = true;
    const r = await request("GET", "/api/ideas");
    S.loading = false;
    S.listAt = Date.now();
    S.listBad = r.status === 200 && r.body ? 0 : r.status || -1;
    if (!S.listBad) {
      const was = S.running;
      S.list = r.body;
      S.running = Boolean(r.body.running);
      take(r.body);
      if (was && !S.running) again();
    }
    if (S.running) watch();
    paint();
  }

  /** While Dana goes over things: asks how it went, until it is done. */
  function watch() {
    clearTimeout(S.poll);
    S.poll = setTimeout(() => { if (S.shown && !document.hidden) load(); else watch(); }, POLL_MS);
  }

  async function look() {
    if (S.running) return;
    const before = new Set(S.rows.map((i) => i.id));
    S.running = true;
    S.said = "";
    paint();
    const r = await request("POST", "/api/looks", {});
    if (r.status !== 200) { S.running = false; S.said = "It didn't start. Try again"; paint(); return; }
    const done = () => {
      if (S.running) { setTimeout(done, 1000); return; }
      if (!live().some((i) => !before.has(i.id))) { S.said = "Nothing new"; paint(); }
    };
    watch();
    setTimeout(done, 1000);
  }

  /** Carry out `action` on idea `id`; a second press while the first is on its way does nothing. */
  async function act(id, action, args = {}, kind = action) {
    const i = S.rows.find((x) => x.id === id);
    if (!i || S.busy.has(id)) return;
    S.busy.set(id, action);
    S.errors.delete(id);
    paint();
    const r = await request("POST", "/api/now/act", { id: `idea:${id}`, action, args });
    const out = outcome(action, r.status, r.body);
    S.busy.delete(id);
    S.listAt = 0;
    if (!out.ok) {
      S.errors.set(id, out.error);
      paint();
      again();
      return;
    }
    const was = S.answered.get(id);
    S.answered.set(id, { kind: args.reason === "done" ? "done" : kind === "do" ? "done" : kind, said: kind === "no" && args.reason === "done" ? "Done" : out.said,
                         undo: out.undo, reasoned: Boolean(was) || Boolean(args.reason), at: Date.now() });
    S.typed.delete(id);
    if (!was) {
      const at = S.rows.indexOf(S.rows.find((x) => x.id === id));
      const next = S.rows.slice(at + 1).find((x) => !S.answered.has(x.id));
      S.open = next ? next.id : undefined;
    }
    paint();
    if (kind !== "no") again();   // after a "no" the reasons stay until the day is read by itself
  }

  function doIt(id) {
    const i = S.rows.find((x) => x.id === id);
    if (!i) return undefined;
    const v = view(i, S.picked.get(id), S.typed.get(id));
    if (!v.canDo) return undefined;
    return act(id, "do", { step: v.n, surface: "web", ...(v.text === null ? {} : { text: v.text }) });
  }

  async function undo(id) {
    const a = S.answered.get(id);
    if (!a || !a.undo || S.busy.has(id)) return;
    S.busy.set(id, "undo");
    const r = await request("POST", `/api/undo/${encodeURIComponent(a.undo)}`);
    S.busy.delete(id);
    S.listAt = 0;
    if (r.status === 200) { S.answered.delete(id); S.open = id; }
    else S.answered.set(id, { ...a, said: r.status ? "Too late to undo" : "No connection, not undone", undo: r.status ? null : a.undo });
    paint();
    again();
  }

  async function bringBack(id, button) {
    button.disabled = true;
    const r = await request("POST", "/api/now/act", { id: `idea:${id}`, action: "open", args: {} });
    const out = outcome("open", r.status, r.body);
    if (out.ok) { S.answered.delete(id); S.other = null; S.open = id; } else if (typeof nowToast === "function") nowToast(out.error);
    button.disabled = false;
    await load();
    again();
  }

  async function ask(id) {
    if (S.busy.has(id)) return;
    S.busy.set(id, "ask");
    S.errors.delete(id);
    paint();
    const r = await request("POST", "/api/chat/context", { kind: "idea", id });
    S.busy.delete(id);
    const sid = r.status === 200 && r.body ? r.body.session_id : "";
    if (!sid) S.errors.set(id, "The chat didn't open. Try again.");
    paint();
    if (sid) globalThis.danaOpenSession(sid);
  }

  // ── Its address ──────────────────────────────────────────────────────

  const PATH = /^\/ideas(?:\/([A-Za-z0-9_-]+))?\/?$/;
  /** The idea the address names: null when it is not this page's, "" for the page itself. */
  const here = () => { const m = PATH.exec(location.pathname); return m ? m[1] || "" : null; };

  /** The Day turned to `page`: the address follows, and Back closes what it opened. */
  function address(page, id = "") {
    const at = here();
    if (page === "ideas") {
      if (at !== null) return;
      history.replaceState({ ...(history.state || {}), danaTab: "now" }, "");
      history.pushState({ danaIdeas: true }, "", id ? `/ideas/${id}` : "/ideas");
    } else if (at !== null) {
      if (page === null) history.back(); else history.replaceState({ danaTab: "now" }, "", "/");
    }
  }

  /** Opens the page (from a link, a push, the Library), on idea `id` when one is named. */
  async function open(id = "") {
    if (activeTab !== "now") switchTab("now");
    if (here() !== null && !(history.state && history.state.danaIdeas)) history.replaceState({ danaTab: "now" }, "", "/");   // the page was loaded here: the day is under it
    address("ideas", id);
    dayState.page = "ideas";
    S.other = null;
    S.asked = id || "";
    if (id) S.open = id;
    S.listAt = 0;
    paint();
    await again();
    if (!id || S.asked !== id) return;
    S.asked = "";
    if (S.rows.some((i) => i.id === id)) { S.open = id; paint(); return; }
    const r = await request("GET", `/api/ideas/${encodeURIComponent(id)}`);
    if (r.status === 200 && r.body && r.body.idea && r.body.idea.state !== "open") S.other = r.body.idea;
    else if (r.status === 404) S.other = {};
    paint();
  }

  /** Another screen takes the Day's place: it gets an address of its own. */
  function leave(to) {
    if (here() !== null) history.pushState({ danaTab: to }, "", "/");
  }

  // ── In the briefing, in the Library ──────────────────────────────────

  /** The ideas inside the morning briefing: what and why, each opening its idea. `ideas`: the day line's, or a list. */
  function briefing(el, ideas) {
    const items = arr(Array.isArray(ideas) ? ideas : ideas && ideas.items).filter((i) => i && i.id && i.title);
    el.innerHTML = items.length ? `<ul class="idea-brief">${items.map((i) => `<li><button type="button" data-idea-go="${esc(i.id)}">${icon(iconOf(i.kind))}`
      + `<span><b dir="auto">${esc(i.title)}</b>${i.why ? `<span dir="auto">${esc(i.why)}</span>` : ""}</span></button></li>`).join("")}</ul>` : "";
    if (typeof refreshIcons === "function") refreshIcons();
    return items.length;
  }

  /** The Library's row, while the add-on is on (`on`: the names of the add-ons that are). */
  const places = (on) => (arr(on).includes(ADDON) ? [{ addon: ADDON, id: "ideas", label: "Dana suggests", icon: "lightbulb", order: 26, nav: true, primary: false,
    text: "What is worth doing now" }] : []);

  // ── Events ───────────────────────────────────────────────────────────

  if (typeof document !== "undefined") {
    document.addEventListener("input", (e) => {
      const field = e.target.closest && e.target.closest("[data-idea-text]");
      if (!field) return;
      const id = field.closest("[data-idea]").dataset.idea;
      const i = S.rows.find((x) => x.id === id);
      if (!i) return;
      const typed = S.typed.get(id) || [];
      typed[view(i, S.picked.get(id)).n] = field.value;
      S.typed.set(id, typed);
      field.closest(".idea").querySelector("[data-idea-do]").disabled = !field.value.trim();
    });
    document.addEventListener("click", (e) => {
      const b = e.target.closest && e.target.closest("button");
      if (!b) return;
      if (b.dataset.ideaGo) { globalThis.danaSwitchTab("ideas", b.dataset.ideaGo); return; }
      const page = b.closest("#day-ideas");
      if (!page || b.disabled || b.getAttribute("aria-disabled") === "true") return;
      const id = b.closest("[data-idea]") ? b.closest("[data-idea]").dataset.idea : "";
      const has = (name) => b.hasAttribute(`data-idea-${name}`);
      if (has("toggle")) { S.open = openId() === id ? null : id; paint(); }
      else if (has("step")) { if (writing(page)) document.activeElement.blur(); S.picked.set(id, Number(b.dataset.ideaStep)); paint(); }
      else if (has("read")) { if (!S.read.delete(id)) S.read.add(id); paint(); }
      else if (has("do")) doIt(id);
      else if (has("done")) act(id, "no", { reason: "done" }, "done");
      else if (has("ask")) ask(id);
      else if (has("later")) globalThis.Dana.menu(b, S.later.map((l) => ({ label: l.label, onSelect: () => act(id, "later", { until: l.until }) })), { label: "When" });
      else if (has("no")) act(id, "no");
      else if (has("reason")) act(id, "no", { reason: b.dataset.ideaReason });
      else if (has("undo")) undo(id);
      else if (has("again")) bringBack(id, b);
      else if (has("fold")) { if (!S.folds.delete(b.dataset.ideaFold)) S.folds.add(b.dataset.ideaFold); paint(); }
      else if (has("look")) look();
      else if (has("screen")) openPath(SCREEN);
    });
    window.addEventListener("popstate", () => {
      const id = here();
      if (id !== null) open(id);
      else if (activeTab === "now" && dayState.page === "ideas") dayOpen(null);
    });
  }

  globalThis.DanaIdeas = { take, row, draw, act, doIt, open, address, leave, here, briefing, places, merge, view, callsOf, factText, toWhom, outcome, lookedAt, became, close, ideaHtml, state: S };
})();
