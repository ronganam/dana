/* The morning briefing as a full-screen moment (core screen `briefing`; `#briefing`).
 *
 *   GET  /api/briefing/today (&generate=1 makes it; &live=1 reads its rows again)
 *   POST /api/briefing/generate (Make it again)
 *   PUT  /api/tasks/{id} · POST /api/loops/{id}/act (Done on a row) · POST /api/undo/{id}
 * Opens from Now's briefing row, the briefing push (core/webpush.py) and the Today strip. The day's headline and the
 * weather, then the facts (each with the item it is about, finished on the spot), what Dana suggests (static/app-ideas.js;
 * plain rows opening `/ideas/<id>` without it) and the day on a time line with its free stretches. Wide: the day on
 * the left, the rest on the right; a phone: one column. What it shows is worked out by DanaMoments
 * (static/moments-core.js); the frame (✕, Esc, the hash, snackbars, rows) is DanaMomentKit (static/moments.js).
 * Exposes window.DanaBriefing = {show, hide}.
 */
(() => {
  "use strict";

  const M = window.DanaMoments;
  const K = window.DanaMomentKit;
  const { esc, icon } = K;
  const S = { b: null, state: "idle", error: "", making: false, handled: new Map(), open: new Set() };
  let $ = {};

  const fetchToday = async (query) => (await K.api(`/api/briefing/today${query || ""}`)).briefing;

  async function load() {
    S.state = "loading";
    S.error = "";
    render();
    try {
      S.b = await fetchToday();
      S.handled = new Map();
      S.open = new Set();
      S.state = "ready";
      if (S.b) refreshDay();
    } catch (e) {
      S.state = "error";
      S.error = e.message;
    }
    render();
  }

  /** The rows as they are now (a reminder finished since the briefing was made); Dana's words stay. */
  async function refreshDay() {
    const was = S.b;
    const now = await fetchToday("?live=1").catch(() => null);
    if (now && S.b === was) { S.b = now; render(); }
  }

  /** "Make today's briefing" (generate=1), or again. */
  async function make(again) {
    S.making = true;
    render();
    try {
      const b = again ? (await K.api("/api/briefing/generate", { body: {} })).briefing : await fetchToday("?generate=1");
      if (b) { S.b = b; S.handled = new Map(); }
      else K.toast($.toast, "Dana couldn't make a briefing right now.", null, { sticky: true });
    } catch (e) {
      K.toast($.toast, `Couldn't make the briefing: ${e.message}`, null, { sticky: true });
    }
    S.making = false;
    render();
  }

  // ── Drawing ──────────────────────────────────────────────────────────

  function leadHtml(v) {
    const weather = v.weather ? `<p class="mb-weather">${icon(v.weather.icon)}<span>${esc(v.weather.text)}</span></p>` : "";
    const missing = v.made ? "" : `<p class="mb-sub">Today's briefing isn't made yet. Dana reads your calendar, reminders and people, and writes it in a few seconds.</p>
         <div class="mb-acts"><button type="button" class="btn-primary" data-make ${S.making ? "disabled" : ""}>${S.making ? "Making it…" : "Make today's briefing"}</button></div>`;
    return `<header class="mo-head"><p class="mo-kicker">${esc(v.kicker)}</p>
        <h1 class="mo-headline" tabindex="-1" dir="auto">${esc(v.headline)}</h1>${weather}${missing}</header>`;
  }

  /** A fact's row; `i` finds it again when it is pressed. */
  function rowHtml(r) {
    const i = S.rows.push(r) - 1;
    const acts = r.here ? `<button type="button" class="btn-text" data-undo="${i}" aria-label="Undo: ${esc(r.title)}">Undo</button>`
      : !r.handled && r.done ? `<button type="button" class="dn-pill" data-done="${i}" aria-label="Done: ${esc(r.done.title)}">Done</button>` : "";
    return K.row({ icon: r.handled ? "check" : r.icon, warm: r.warm, off: r.handled, title: r.title,
                   lines: r.here ? ["Done"] : r.handled ? ["Dealt with"] : [r.sub], open: r.act ? `data-go="${i}"` : "", trail: acts });
  }

  const group = (rows) => `<ul class="dn-group">${rows}</ul>`;
  const factsHtml = (v) => v.facts.length ? K.section("facts", "Worth knowing", group(v.facts.map(rowHtml).join(""))) : "";

  /** What Dana suggests: static/app-ideas.js draws it, else a row each. */
  function ideasHtml(v) {
    if (!v.ideas.length) return "";
    const rows = window.DanaIdeas?.briefing ? `<div id="mb-ideas"></div>`
      : group(v.ideas.map((i) => K.row({ icon: "sparkles", title: i.title, lines: [i.why || ""], open: `data-idea="${esc(i.id)}"` })).join(""));
    return K.section("ideas", "Dana suggests", rows);
  }

  function lineHtml(l) {
    const inner = `<span class="mb-tl-title" dir="auto">${esc(l.title)}</span>`;
    return `<li class="mb-tl${l.past ? " past" : ""}${l.next ? " next" : ""}${l.reminder ? " reminder" : ""}"><span class="mb-tl-time">${esc(l.time)}</span>
        <span class="mb-tl-node" aria-hidden="true">${l.reminder ? icon("bell") : ""}</span>
        <span class="mb-tl-text">${l.id ? `<button type="button" class="mo-hit" data-task="${esc(l.id)}">${inner}</button>` : inner}${l.sub ? `<span class="mb-tl-sub" dir="auto">${esc(l.sub)}</span>` : ""}</span></li>`;
  }

  function dayHtml(v) {
    const d = v.day;
    const allDay = d.allDay.length ? `<p class="mb-allday">${icon("calendar")}<span>${d.allDay.map((t) => `<bdi>${esc(t)}</bdi>`).join(" · ")}</span></p>` : "";
    if (!d.entries.length && !d.earlier.length) {
      const line = v.calendar ? `Nothing ${d.allDay.length ? "else " : ""}on the calendar today` : "The calendar couldn't be read for this briefing";
      return K.section("day", v.dayTitle, `<div class="mb-dayroom">${allDay}<p class="mb-allday">${icon(v.calendar ? "calendar-check" : "calendar-x")}<span>${esc(line)}</span></p></div>`);
    }
    const open = S.open.has("earlier");
    const earlier = d.earlier.length ? `<li class="mb-tl slim"><span class="mb-tl-time"></span><span class="mb-tl-node" aria-hidden="true"></span>
        <span class="mb-tl-text"><button type="button" class="mo-hit mb-earlier" data-fold="earlier" aria-expanded="${open}">${d.earlier.length} earlier ${icon(open ? "chevron-up" : "chevron-down")}</button></span></li>${open ? d.earlier.map(lineHtml).join("") : ""}` : "";
    const rows = d.entries.map((e) => e.type === "line" ? lineHtml(e)
      : e.type === "now" ? `<li class="mb-tl slim now"><span class="mb-tl-time">${esc(e.time)}</span><span class="mb-tl-node" aria-hidden="true"></span><span class="mb-tl-text">${esc(e.text)}</span></li>`
      : `<li class="mb-tl slim free"><span class="mb-tl-time"></span><span class="mb-tl-node" aria-hidden="true"></span><span class="mb-tl-text">${esc(e.text)}</span></li>`).join("");
    return K.section("day", v.dayTitle, `<div class="mb-dayroom">${allDay}<ol class="mb-timeline">${earlier}${rows}</ol></div>`);
  }

  function render() {
    if (!$.root) return;
    $.more.hidden = S.state !== "ready" || !S.b;
    if ($.ask) $.ask.hidden = S.state !== "ready" || !S.b;
    if (S.state === "loading" || S.state === "idle") {
      $.root.innerHTML = `<div class="mb-skel" aria-hidden="true"><div class="mb-skel-line short dn-shimmer"></div><div class="mb-skel-line big dn-shimmer"></div>
          <div class="mo-cols"><div class="mb-skel-card dn-shimmer"></div><div class="mb-skel-card dn-shimmer"></div></div></div>
          <p class="nav-sr-only" role="status">Loading the briefing</p>`;
      return;
    }
    if (S.state === "error") {
      $.root.innerHTML = `<header class="mo-head"><h1 class="mo-headline">The briefing couldn't be loaded</h1>
          <p class="mb-sub" dir="auto">${esc(S.error)}</p><div class="mb-acts"><button type="button" class="btn-tonal" data-retry>Try again</button></div></header>`;
      return;
    }
    const now = new Date(), wide = K.wide();
    const v = M.briefingView(S.b, { today: M.isoDay(now), hour: now.getHours(), nowMinutes: now.getHours() * 60 + now.getMinutes(),
                                    handled: new Set(S.handled.keys()) });
    S.rows = [];
    const made = v.madeAt ? `<p class="mb-made">${esc(v.madeAt)}</p>` : "";
    const body = !v.made ? "" : wide
      ? `<div class="mo-cols"><div class="mo-col">${dayHtml(v)}${made}</div><div class="mo-col">${factsHtml(v)}${ideasHtml(v)}</div></div>`
      : `<div class="mo-col">${factsHtml(v)}${ideasHtml(v)}${dayHtml(v)}${made}</div>`;
    K.paint($.root, leadHtml(v) + body);
    const ideas = document.getElementById("mb-ideas");
    if (ideas) window.DanaIdeas.briefing(ideas, v.ideas);
  }

  // ── Acting ───────────────────────────────────────────────────────────

  function askDana() {
    K.close();
    if (typeof openConversation === "function") openConversation(); else window.danaSwitchTab?.("chat");
    const input = document.getElementById("chat-text-input");
    if (input && typeof sendChatMessage === "function") { input.value = "Walk me through my day."; sendChatMessage(); }
  }

  const post = (path, body) => K.api(path, { body: body || {} });
  const undoById = (id) => post(`/api/undo/${encodeURIComponent(id)}`);

  /** Done on a row: a reminder is completed, an open loop closed; the row stays, with Undo. */
  async function finish(r) {
    const { kind, id, title } = r.done, path = encodeURIComponent(id);
    S.handled.set(r.ref, null);
    render();
    try {
      let undo;
      if (kind === "task") {
        await K.api(`/api/tasks/${path}`, { method: "PUT", body: { status: "completed" } });
        undo = () => K.api(`/api/tasks/${path}`, { method: "PUT", body: { status: "needs_action" } });
      } else {
        const res = await post(`/api/loops/${path}/act`, { action: "done" });
        if (res && res.undo_id) undo = () => undoById(res.undo_id);
      }
      S.handled.set(r.ref, undo || null);
      K.toast($.toast, `Done: ‘${title}’`, undo ? { label: "Undo", run: () => undoRow(r.ref) } : null);
    } catch (e) {
      S.handled.delete(r.ref);
      render();
      K.toast($.toast, `Couldn't finish it: ${e.message}`, null, { sticky: true });
    }
  }

  async function undoRow(ref) {
    const undo = S.handled.get(ref);
    if (!undo) { K.toast($.toast, "It's too late to undo this here."); return; }
    try { await undo(); S.handled.delete(ref); render(); }
    catch (e) { K.toast($.toast, `Couldn't undo: ${e.message}`, null, { sticky: true }); }
  }

  function moreMenu(btn) {
    window.Dana?.menu(btn, [{ label: "Make it again", icon: "refresh-cw", onSelect: () => make(true) }], { label: "More for the briefing" });
  }

  function init() {
    $ = { root: document.getElementById("mb-root"), more: document.getElementById("mb-more"), ask: document.getElementById("mb-ask"), toast: document.getElementById("mb-toast") };
    if (!$.root) return;
    document.getElementById("mb-close")?.addEventListener("click", K.close);
    $.more.addEventListener("click", (ev) => moreMenu(ev.currentTarget));
    $.ask?.addEventListener("click", askDana);
    const rowAt = (el, name) => S.rows[Number(el.dataset[name])];
    $.root.addEventListener("click", (ev) => {
      const b = ev.target.closest("button");
      if (!b) return;
      const d = b.dataset;
      if ("make" in d) return make(false);
      if ("retry" in d) return load();
      if (d.fold) { if (!S.open.delete(d.fold)) S.open.add(d.fold); return render(); }
      if (d.task) return K.openThing({ opens: "task", id: d.task });
      if (d.done) return finish(rowAt(b, "done"));
      if (d.undo) return undoRow(rowAt(b, "undo").ref);
      if (d.idea) { K.close(); location.assign(`/ideas/${encodeURIComponent(d.idea)}`); return; }
      if (d.go && !K.openThing(rowAt(b, "go").act)) K.toast($.toast, "That page isn't on this Dana.");
    });
    window.matchMedia("(min-width: 1000px)").addEventListener?.("change", () => { if (S.visible) render(); });
    const r = M.route(location.hash);
    if (r && r.screen === "briefing") setTimeout(() => window.danaSwitchTab?.("briefing", r.arg), 0);
  }

  window.DanaBriefing = {
    show() {
      S.visible = true;
      load();
      K.opened("briefing");
    },
    hide() { if (S.visible) K.closed("briefing"); S.visible = false; },
  };

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
