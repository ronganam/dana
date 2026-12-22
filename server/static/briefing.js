/* The morning briefing as a full-screen moment (core screen `briefing`; `#briefing`, `#briefing/evening`).
 *
 *   GET  /api/briefing/today?edition=morning|evening (&generate=1 makes the morning's; &live=1 reads its rows again)
 *   POST /api/briefing/generate (Make it again)
 *   GET  /api/suggestions?status=pending&source=all · POST /api/suggestions/{id}/accept | /dismiss | /restore
 *   PUT  /api/tasks/{id} · POST /api/loops/{id}/act (Done on a row) · POST /api/undo/{id}
 * Opens from Now's briefing row, the briefing push (core/webpush.py) and the Today strip. The day's headline and the
 * weather, then: what matters (Dana's points, each with the item it is about), the day on a time line with its free
 * stretches, what needs you (finished on the spot), and what can wait, folded by kind. Wide: the day on the left,
 * the rest on the right; a phone: one column. What it shows is worked out by DanaMoments (static/moments-core.js);
 * the frame (✕, Esc, the hash, snackbars, rows) is DanaMomentKit (static/moments.js).
 * Exposes window.DanaBriefing = {show(edition), hide}.
 */
(() => {
  "use strict";

  const M = window.DanaMoments;
  const K = window.DanaMomentKit;
  const { esc, icon } = K;
  const S = { asked: null, edition: "morning", b: null, other: null, live: null, state: "idle", error: "", making: false, gone: new Set(),
              handled: new Map(), open: new Set() };
  let $ = {};

  const fetchEdition = async (ed) => (await K.api(`/api/briefing/today?edition=${ed}`)).briefing;

  async function load(asked) {
    S.asked = asked || null;
    S.state = "loading";
    S.error = "";
    render();
    try {
      const [morning, evening] = await Promise.all([fetchEdition("morning"), fetchEdition("evening").catch(() => null)]);
      S.edition = asked || (evening ? "evening" : "morning");
      S.b = S.edition === "evening" ? evening : morning;
      S.other = S.edition === "evening" ? morning : evening;
      S.live = null;
      S.gone = new Set();
      S.handled = new Map();
      S.open = new Set();
      if (S.b && Number(((S.b.data || {}).suggestions || {}).count) > 0) {
        S.live = await K.api("/api/suggestions?status=pending&source=all&limit=20").catch(() => null);
      }
      S.state = "ready";
      if (S.b && S.edition === "morning" && S.b.date === M.isoDay(new Date())) refreshDay();
      if (S.visible && !asked && S.edition === "evening") K.opened("briefing", "evening");
    } catch (e) {
      S.state = "error";
      S.error = e.message;
    }
    render();
  }

  /** The rows as they are now (a reminder finished since the briefing was made); Dana's words stay. */
  async function refreshDay() {
    const was = S.b;
    const now = await K.api("/api/briefing/today?edition=morning&live=1").then((r) => r.briefing).catch(() => null);
    if (now && S.b === was) { S.b = now; render(); }
  }

  /** "Make today's briefing": GET …?generate=1 (the morning's; the evening's is made at its time). */
  async function make(again) {
    S.making = true;
    render();
    try {
      const b = again ? (await K.api("/api/briefing/generate", { body: {} })).briefing
        : (await K.api("/api/briefing/today?generate=1")).briefing;
      if (b) { S.b = b; S.edition = "morning"; S.handled = new Map(); }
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
    const missing = v.made ? "" : v.evening
      ? `<p class="mb-sub">Tonight's briefing isn't ready yet.</p>
         ${S.other ? `<div class="mb-acts"><button type="button" class="btn-tonal" data-edition="morning">Open this morning's</button></div>` : ""}`
      : `<p class="mb-sub">Today's briefing isn't made yet. Dana reads your calendar, reminders, messages and people, and writes it in a few seconds.</p>
         <div class="mb-acts"><button type="button" class="btn-primary" data-make ${S.making ? "disabled" : ""}>${S.making ? "Making it…" : "Make today's briefing"}</button></div>`;
    return `<header class="mo-head"><p class="mo-kicker">${esc(v.kicker)}</p>
        <h1 class="mo-headline" tabindex="-1" dir="auto">${esc(v.headline)}</h1>${weather}${missing}</header>`;
  }

  /** A row of the plan; `i` finds it again when it is pressed. */
  function rowHtml(r) {
    const i = S.rows.push(r) - 1;
    const acts = r.here ? `<button type="button" class="btn-text" data-undo="${i}" aria-label="Undo: ${esc(r.title)}">Undo</button>`
      : r.handled ? ""
      : r.suggestion ? `<button type="button" class="dn-pill" data-accept="${i}" aria-label="Add ${esc(r.title)}">Add</button><button type="button" class="dn-overflow" data-sugg-more="${i}" aria-haspopup="menu" aria-expanded="false" aria-label="More for ${esc(r.title)}" title="More">${icon("more-horizontal")}</button>`
      : r.done ? `<button type="button" class="dn-pill" data-done="${i}" aria-label="Done: ${esc(r.done.title)}">Done</button>` : "";
    return K.row({ icon: r.handled ? "check" : r.icon, warm: r.warm, off: r.handled, title: r.title, value: r.handled ? "" : r.value,
                   lines: r.here ? ["Done"] : r.handled ? ["Dealt with"] : r.lines || [r.sub], open: r.act ? `data-go="${i}"` : "", trail: acts });
  }

  const moreHtml = (key, n) => `<li class="mo-more"><button type="button" class="btn-text" data-more="${key}">Show ${n} more</button></li>`;
  const group = (rows) => `<ul class="dn-group">${rows}</ul>`;

  function mattersHtml(v, wide) {
    if (!v.matters.length) return "";
    const cut = !wide && !S.open.has("matters") && v.matters.length > M.POINTS_SHOWN + 1 ? M.POINTS_SHOWN : v.matters.length;
    return K.section("matters", v.evening ? "What matters tomorrow" : "What matters today",
                     group(v.matters.slice(0, cut).map(rowHtml).join("") + (cut < v.matters.length ? moreHtml("matters", v.matters.length - cut) : "")));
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
      const line = v.calendar ? `Nothing ${d.allDay.length ? "else " : ""}on the calendar ${v.evening ? "tomorrow" : "today"}` : "The calendar couldn't be read for this briefing";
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

  function needsHtml(v) {
    const links = [];
    if (v.moreLoops) links.push({ icon: "reply", title: `${v.moreLoops} more open ${v.moreLoops === 1 ? "loop" : "loops"}`, sub: "Waiting on you", act: { opens: "loops" } });
    if (v.inbox) links.push(v.inbox);
    if (!v.needs.length && !links.length) return "";
    const cut = !S.open.has("needs") && v.needs.length > M.NEEDS_SHOWN + 1 ? M.NEEDS_SHOWN : v.needs.length;
    return K.section("needs", v.evening ? "Waiting for tomorrow" : "Needs you",
                     group(v.needs.slice(0, cut).map(rowHtml).join("") + (cut < v.needs.length ? moreHtml("needs", v.needs.length - cut) : "") + links.map(rowHtml).join("")));
  }

  function alsoHtml(v) {
    if (!v.also.length) return "";
    return K.section("also", "Can wait", group(v.also.map((g) => {
      if (g.rows.length === 1) return rowHtml(g.rows[0]);
      const open = S.open.has(g.key);
      return K.fold(g.key, { icon: g.rows[0].icon, title: g.title, sub: open ? "" : g.sub }, open) + (open ? g.rows.map(rowHtml).join("") : "");
    }).join("")));
  }

  function render() {
    if (!$.root) return;
    $.title.textContent = S.edition === "evening" ? "Evening briefing" : "Morning briefing";
    $.more.hidden = S.state !== "ready" || !(S.other || (S.edition === "morning" && S.b));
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
    const v = M.briefingView(S.b, { edition: S.edition, today: M.isoDay(now), hour: now.getHours(), nowMinutes: now.getHours() * 60 + now.getMinutes(),
                                    live: S.live, handled: new Set(S.handled.keys()), gone: S.gone });
    S.rows = [];
    const made = v.madeAt ? `<p class="mb-made">${esc(v.madeAt)}</p>` : "";
    const body = !v.made ? "" : wide
      ? `<div class="mo-cols"><div class="mo-col">${dayHtml(v)}${made}</div><div class="mo-col">${mattersHtml(v, true)}${needsHtml(v)}${alsoHtml(v)}</div></div>`
      : `<div class="mo-col">${mattersHtml(v, false)}${dayHtml(v)}${needsHtml(v)}${alsoHtml(v)}${made}</div>`;
    K.paint($.root, leadHtml(v) + body);
  }

  // ── Acting ───────────────────────────────────────────────────────────

  function askDana() {
    const text = S.edition === "evening" ? "Walk me through tomorrow." : "Walk me through my day.";
    K.close();
    if (typeof openConversation === "function") openConversation(); else window.danaSwitchTab?.("chat");
    const input = document.getElementById("chat-text-input");
    if (input && typeof sendChatMessage === "function") { input.value = text; sendChatMessage(); }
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

  async function accept(id, title) {
    S.gone.add(id);
    render();
    try {
      const res = await K.api(`/api/suggestions/${encodeURIComponent(id)}/accept`, { body: {} });
      const undo = res && res.undo_id;
      K.toast($.toast, res && res.message ? res.message : `Added ‘${title}’`, undo ? { label: "Undo", run: async () => {
        try { await K.api(`/api/undo/${encodeURIComponent(undo)}`, { body: {} }); S.gone.delete(id); await refreshLive(); K.toast($.toast, "Undone"); }
        catch (e) { K.toast($.toast, e.message); }
      } } : null);
    } catch (e) {
      S.gone.delete(id);
      render();
      K.toast($.toast, `Couldn't add it: ${e.message}`, null, { sticky: true });
    }
  }

  async function dismiss(id) {
    S.gone.add(id);
    render();
    try {
      await K.api(`/api/suggestions/${encodeURIComponent(id)}/dismiss`, { body: {} });
      K.toast($.toast, "Dismissed", { label: "Undo", run: async () => {
        try { await K.api(`/api/suggestions/${encodeURIComponent(id)}/restore`, { body: {} }); S.gone.delete(id); await refreshLive(); }
        catch (e) { K.toast($.toast, e.message); }
      } });
    } catch (e) {
      S.gone.delete(id);
      render();
      K.toast($.toast, `Couldn't dismiss it: ${e.message}`, null, { sticky: true });
    }
  }

  async function refreshLive() {
    S.live = await K.api("/api/suggestions?status=pending&source=all&limit=20").catch(() => S.live);
    render();
  }

  function moreMenu(btn) {
    const items = [];
    if (S.other) items.push({ label: S.edition === "evening" ? "This morning's briefing" : "Tonight's briefing, for tomorrow",
                              icon: S.edition === "evening" ? "sunrise" : "moon", onSelect: () => switchEdition(S.edition === "evening" ? "morning" : "evening") });
    if (S.edition === "morning" && S.b) items.push({ label: "Make it again", icon: "refresh-cw", onSelect: () => make(true) });
    window.Dana?.menu(btn, items, { label: "More for the briefing" });
  }

  function switchEdition(ed) {
    load(ed);
    K.opened("briefing", ed === "evening" ? "evening" : null);
  }

  function init() {
    $ = { root: document.getElementById("mb-root"), title: document.getElementById("mb-bar-title"),
          more: document.getElementById("mb-more"), ask: document.getElementById("mb-ask"), toast: document.getElementById("mb-toast") };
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
      if ("retry" in d) return load(S.asked);
      if (d.edition) return switchEdition(d.edition);
      if (d.more) { S.open.add(d.more); return render(); }
      if (d.fold) { if (!S.open.delete(d.fold)) S.open.add(d.fold); return render(); }
      if (d.task) return K.openThing({ opens: "task", id: d.task });
      if (d.done) return finish(rowAt(b, "done"));
      if (d.undo) return undoRow(rowAt(b, "undo").ref);
      if (d.accept) { const r = rowAt(b, "accept"); return accept(r.suggestion, r.title); }
      if (d.suggMore) {
        const r = rowAt(b, "suggMore");
        window.Dana?.menu(b, [{ label: "Dismiss", icon: "x", onSelect: () => dismiss(r.suggestion) },
                              { label: "Open in Messages", icon: "messages-square", onSelect: () => K.openThing({ page: "inbox", opens: "notification" }) }],
                          { label: "More for this suggestion" });
        return;
      }
      if (d.go && !K.openThing(rowAt(b, "go").act)) K.toast($.toast, "That page isn't on this Dana.");
    });
    window.matchMedia("(min-width: 1000px)").addEventListener?.("change", () => { if (S.visible) render(); });
    const r = M.route(location.hash);
    if (r && r.screen === "briefing") setTimeout(() => window.danaSwitchTab?.("briefing", r.arg), 0);
  }

  window.DanaBriefing = {
    show(edition) {
      const ed = edition === "evening" || edition === "morning" ? edition : null;
      S.visible = true;
      load(ed);
      K.opened("briefing", ed === "evening" ? "evening" : null);
    },
    hide() { if (S.visible) K.closed("briefing"); S.visible = false; },
  };

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
