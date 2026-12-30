/* Waiting — who waits for the user and for whom they wait (the phone addon's page, Dana.panel, static/dana.js;
 * docs/notifications.md, "Open loops"). A page under Messages (its back arrow goes there), opened from Messages' Waiting
 * row, the Board, the day's card (ref type "loops") or at one of them ("/loops/<id>", ref type "loop").
 *
 * Two open views, On you and On others, each by person: a card with their name, a call and their chat, then each thing
 * by what it is. A message is a bubble with its answer under it (static/app-draft.js; what is sent has no Undo) or
 * "Open WhatsApp" and "Suggest a reply"; a missed call has "Call back"; a promise a round check. What was put off, done
 * or not followed is under the list, each a view of its own with the way back. Every action has an Undo (snackbar).
 *
 *   GET  /api/loops?state=      (+ counts)
 *   POST /api/loops/{id}/act {action, minutes?, until?}   → {loop, message, undo_id}
 *   POST /api/now/act {id: "loop:<id>", action: "redraft", args: {loop_id}}
 *   POST /api/undo/{undo_id}
 */
(() => {
  "use strict";

  const C = () => window.DanaInboxCore;
  const S = { view: "me", loops: [], counts: {}, focus: null, place: true, undo: null, loaded: false, writing: new Set() };
  let A = null;
  let root = null;
  let toastTimer = null;
  const $ = (id) => root.querySelector(`#${id}`);
  const esc = (s) => A.esc(s);

  const viewOf = (id) => C().LOOP_VIEWS.find((v) => v.id === id) || C().LOOP_VIEWS[0];
  const btn = (act, words, cls = "btn-text", off = false) => `<button type="button" class="${cls}" data-act="${act}"${off ? " disabled" : ""}>${esc(words)}</button>`;
  const more = (l) => `<button type="button" class="dn-overflow" aria-haspopup="menu" aria-expanded="false" aria-label="More for ${esc(l.title)}" title="More"><i data-lucide="more-horizontal" aria-hidden="true"></i></button>`;
  const link = (href, words, icon) => `<a class="dn-overflow lp-link" href="${esc(href)}"${href.startsWith("http") ? ' target="_blank" rel="noopener"' : ""} aria-label="${esc(words)}" title="${esc(words)}"><i data-lucide="${icon}" aria-hidden="true"></i></a>`;

  function avatar(name) {
    const h = C().nameHue(name);
    return `<span class="dn-item-lead round lp-av" style="--av:var(--${h}-tint);--av-text:var(--${h}-text)" aria-hidden="true">${esc(C().initials(name))}</span>`;
  }

  const proposal = (l) => l.proposal ? `<div class="lp-done"><p>Done already? <bdi>${esc(l.proposal)}</bdi>.</p><div class="lp-acts">${btn("done", "It's done")}${btn("keep", "Not yet")}</div></div>` : "";

  function thing(l, p, lead, alone) {
    const kind = C().loopKind(l);
    const from = alone ? "" : `<div class="lp-from">${esc(C().loopFrom(l, Date.now()))}</div>`;
    if (kind === "promise") return `<div class="lp-thing lp-promise" data-id="${esc(l.id)}">
      <button type="button" class="lp-check" data-act="done" aria-label="Done: ${esc(l.title)}" title="Done"></button>
      <div class="lp-what"><div class="lp-title" dir="auto">${esc(l.title)}</div>${from}
        ${l.detail && l.detail !== l.title ? `<div class="lp-quote" dir="auto">${esc(l.detail)}</div>` : ""}${proposal(l)}</div>${more(l)}</div>`;
    const cls = `dn-pill${lead ? " solid" : ""}`;
    const go = (href, words) => `<a class="${cls}" href="${esc(href)}"${href.startsWith("http") ? ' target="_blank" rel="noopener"' : ""}>${esc(words)}</a>`;
    const missed = kind === "missed";
    const first = l.draft ? "" : missed ? (l.phone ? go(`tel:${l.phone}`, "Call back") : "") : p.chat && l.app === "WhatsApp" ? go(p.chat, "Open WhatsApp") : "";
    const writing = S.writing.has(l.id);
    return `<div class="lp-thing" data-id="${esc(l.id)}">${from}
      ${l.detail ? `<div class="lp-bubble" dir="auto">${esc(l.detail)}</div>` : ""}${proposal(l)}
      ${l.draft ? A.draft.html(l.draft) : ""}
      ${l.draft || missed ? "" : `<div class="lp-acts">${first}${btn("suggest", writing ? "Writing…" : "Suggest a reply", "btn-text", writing)}</div>`}
      <div class="lp-acts">${missed ? first : ""}${btn("done", missed ? "Done" : "No answer needed")}${btn("snooze", "Tomorrow")}${more(l)}</div></div>`;
  }

  function person(p, i) {
    const one = p.loops.length === 1;
    const kind = one && !p.loops[0].draft ? C().loopKind(p.loops[0]) : "";   // its own button calls or opens the chat already
    const name = p.person_id ? `<button type="button" class="lp-name" data-person="${esc(p.person_id)}" dir="auto">${esc(p.name)}</button>` : `<span class="lp-name" dir="auto">${esc(p.name)}</span>`;
    return `<section class="lp-person${p.loops.some((l) => l.id === S.focus) ? " focus" : ""}">
      <header class="lp-head">${avatar(p.name)}<div class="lp-who"><h2>${name}</h2>${one ? `<div class="lp-from">${esc(C().loopFrom(p.loops[0], Date.now()))}</div>` : ""}</div>
        ${p.phone && kind !== "missed" ? link(`tel:${p.phone}`, `Call ${p.name}`, "phone") : ""}${p.chat && kind !== "message" ? link(p.chat, `Open the chat with ${p.name}`, "message-circle") : ""}</header>
      ${p.loops.map((l, n) => thing(l, p, i === 0 && n === 0, one)).join("")}</section>`;
  }

  const closedRow = (l) => `<div class="dn-item lp-thing" data-id="${esc(l.id)}">${avatar(l.who || l.app || l.title)}
      <div class="dn-item-text"><div class="dn-item-title" dir="auto">${esc(l.title)}</div><div class="dn-item-sub" dir="auto">${esc(C().loopLine(l, Date.now()))}</div></div>
      <div class="dn-item-trail">${btn("restore", "Bring back")}</div></div>`;

  function draw() {
    const at = A.draft.spot(document.activeElement);
    const views = C().LOOP_VIEWS;
    const v = viewOf(S.view);
    const open = v.state === "open";
    const n = (x) => (S.counts[x.count] ? ` ${S.counts[x.count]}` : "");
    $("lp-title").textContent = open ? "Waiting" : v.label;
    $("lp-views").hidden = !open;
    $("lp-views").innerHTML = views.filter((x) => x.state === "open").map((x) => `<button type="button" class="dn-seg-btn" data-view="${x.id}" aria-pressed="${x.id === S.view}">${esc(x.label + n(x))}</button>`).join("");
    const people = open ? C().loopPeople(S.loops, S.view, S.focus) : [];
    const none = `<p class="dn-empty">${esc(v.empty)}</p>`;
    $("lp-list").innerHTML = !S.loaded ? "" : open ? people.map(person).join("") || none
      : S.loops.length ? `<div class="dn-group">${S.loops.map(closedRow).join("")}</div>` : none;
    $("lp-over").innerHTML = open && S.loaded ? views.filter((x) => x.state !== "open" && S.counts[x.count]).map((x) => `<button type="button" class="btn-text" data-view="${x.id}">${esc(`${x.label} · ${S.counts[x.count]}`)}</button>`).join("") : "";
    A.icons();
    if (at) A.draft.focus(at);
  }

  async function load() {
    const state = viewOf(S.view).state;
    const r = await A.json("GET", `/api/loops?${new URLSearchParams({ state })}`);
    if (state !== viewOf(S.view).state) return;
    if (r.status !== 200) { toast("Couldn't load who is waiting.", null, true); return; }
    S.loops = r.body.loops || [];
    S.counts = r.body.counts || {};
    if (S.place && state === "open") {   // the view with the one a link named, else the one that holds something
      const at = S.loops.find((l) => l.id === S.focus);
      if (S.focus && !at) toast("That one is closed already.");
      const me = at ? at.direction === "waiting_on_me" : !S.loops.length || S.loops.some((l) => l.direction === "waiting_on_me");
      S.view = me ? "me" : "them";
      S.place = false;
    }
    S.loaded = true;
    draw();
  }

  /** Has Dana write an answer to a question that has none. */
  async function suggest(id) {
    if (S.writing.has(id)) return;
    S.writing.add(id);
    draw();
    const r = await A.json("POST", "/api/now/act", { id: `loop:${id}`, action: "redraft", args: { loop_id: id } });
    S.writing.delete(id);
    if (r.status !== 200) toast((r.body && r.body.error) || "No answer came out now. Try again in a minute.", null, true);
    await load();
  }

  function toast(text, undoId, error = false) {
    const el = $("lp-toast");
    el.innerHTML = `<span dir="auto">${esc(text)}</span>${undoId ? '<button type="button" id="lp-undo">Undo</button>' : ""}${error ? '<button type="button" id="lp-close">Close</button>' : ""}`;
    el.setAttribute("role", error ? "alert" : "status");
    el.classList.remove("hidden");
    S.undo = undoId || null;
    clearTimeout(toastTimer);
    if (!error) toastTimer = setTimeout(() => el.classList.add("hidden"), undoId ? 8000 : 4000);
  }

  async function act(id, action, extra) {
    const el = root.querySelector(`.lp-thing[data-id="${CSS.escape(id)}"]`);
    try {
      const req = A.call(`/api/loops/${encodeURIComponent(id)}/act`, { body: { action, ...(extra || {}) } });
      if (el && A.motion) await A.motion.complete(el);
      const r = await req;
      toast(r.message || "Done", r.undo_id);
    } catch (e) {
      toast(`Couldn't change it: ${e.message}`, null, true);
    }
    await load();
  }

  function menu(at, l) {
    A.menu(at, [
      C().loopKind(l) === "promise" ? { label: "Remind me tomorrow", icon: "alarm-clock", onSelect: () => act(l.id, "snooze") } : null,
      { label: "Remind me in a week", icon: "calendar", onSelect: () => act(l.id, "snooze", { minutes: 7 * 24 * 60 }) },
      { label: "Not something to follow", icon: "x", onSelect: () => act(l.id, "dismiss") },
      l.source === "call" && l.source_id ? { label: "Open the call", icon: "phone", onSelect: () => A.open("calls", l.source_id) } : null,
    ].filter(Boolean), { label: `More for ${l.title}` });
  }

  function setView(id) {
    if (S.view === id) return;
    const same = viewOf(id).state === viewOf(S.view).state;
    S.view = id;
    S.place = false;
    if (!same) { S.loaded = false; S.loops = []; }
    draw();
    if (!same) load();
  }

  const TEMPLATE = `
    <header class="top-bar page-header">
      <button type="button" class="icon-btn dn-back" id="lp-back" aria-label="Back" title="Back"><i data-lucide="arrow-left"></i></button>
      <div class="ibx-titles"><h1 class="top-bar-title" id="lp-title">Waiting</h1></div>
      <div class="top-bar-actions">
        <button type="button" class="icon-btn" id="lp-refresh" title="Refresh"><i data-lucide="refresh-cw"></i></button>
      </div>
    </header>
    <div class="lp-wrap">
      <div class="dn-seg lp-views" id="lp-views" role="group" aria-label="Show"></div>
      <div class="lp-list" id="lp-list"></div>
      <div class="lp-over" id="lp-over"></div>
    </div>
    <div class="ibx-toast hidden" id="lp-toast" role="status" aria-live="polite"></div>`;

  Dana.panel({
    scripts: ["inbox-core.js"],
    opens: ["loops", "loop"],
    async mount(el, api, arg) {
      A = api;
      if (!root) {
        root = el;
        el.innerHTML = TEMPLATE;
        for (const at of ["lp-views", "lp-over"]) $(at).addEventListener("click", (e) => { const b = e.target.closest("[data-view]"); if (b) setView(b.dataset.view); });
        $("lp-list").addEventListener("click", (e) => {
          const who = e.target.closest("[data-person]");
          if (who) { A.open("people", who.dataset.person); return; }
          const r = e.target.closest(".lp-thing");
          const l = r && S.loops.find((x) => x.id === r.dataset.id);
          if (!l) return;
          const b = e.target.closest("[data-act]");
          if (b) { if (b.dataset.act === "suggest") suggest(l.id); else act(l.id, b.dataset.act); return; }
          const dots = e.target.closest("button.dn-overflow");
          if (dots) menu(dots, l);
        });
        $("lp-refresh").addEventListener("click", load);
        document.addEventListener("dana:draft", (e) => {
          if (!A.visible()) return;
          if (e.detail.message) toast(e.detail.message);
          load();
        });
        $("lp-back").addEventListener("click", () => (viewOf(S.view).state === "open" ? A.open("inbox") : setView("me")));
        $("lp-toast").addEventListener("click", async (e) => {
          if (e.target.closest("#lp-close")) { $("lp-toast").classList.add("hidden"); return; }
          if (!e.target.closest("#lp-undo") || !S.undo) return;
          const r = await A.json("POST", `/api/undo/${encodeURIComponent(S.undo)}`);
          $("lp-toast").classList.add("hidden");
          if (r.status !== 200) toast("Couldn't undo: it's too late.", null, true);
          await load();
        });
        A.icons();
      }
      S.focus = arg && arg !== "open" ? String(arg) : null;
      S.place = true;
      if (viewOf(S.view).state !== "open") { S.view = "me"; S.loaded = false; S.loops = []; }
      draw();
      await load();
    },
  });
})();
