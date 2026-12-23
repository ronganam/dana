/* Watching — the watches addon's page (Dana.panel, static/dana.js; docs/watches.md, "The web page"). Two views
 * under one place header:
 *
 *   Watches: "What should Dana watch for?" (words → a watch stored paused → its preview: the steps, how it would have
 *            done on the last two weeks, Turn on / Discard), then sections of joined rows (Reminders, Watches, Paused,
 *            Done and expired, Asked often): the source icon, the title and what it does in words, the last or next
 *            time and an On / Paused switch. A watch opens beside the list (wide) or as its own page (narrow): the
 *            switch, its steps as a labelled line (When → Rule → AI check → Then), "Change it in words", what it did,
 *            the recent checks grouped by outcome, "Edit the details" (the full editor: title, window, once / every
 *            time, triggers with their conditions, keywords, hours and AI check, actions, deadline actions,
 *            Save with the errors on their fields, a live dry run) and Delete.
 *   Live:    the pipeline drawn as it works: sources → Filter → AI check → Fire → actions, a dot per step of the
 *            stream, the counters on the nodes and a feed of the latest steps in plain words.
 *
 *   GET    /api/watches · GET /api/watches/{id} · GET /api/watches/{id}/trace · POST /api/watches {text} · PATCH /api/watches/{id}
 *          {spec} | {status} | {change} · DELETE /api/watches/{id} → {undo_id} · POST /api/undo/{id}
 *   POST   /api/watches/dry-run {spec, days} · GET /api/watches/catalog
 *   POST   /api/watches/suggest {event_type, id} → paused follow-ups ("Watch this": another page opens this one with
 *          {watch_this: {event_type, id, label}}; turning one on is PATCH {status: "active"})
 *   GET    /api/watches/offers · PATCH /api/watches/offers/{id} {status} (the "Asked often" group: standing watches
 *          offered from questions asked again and again; every answer stays listed and changeable)
 *   GET    /api/watches/pipeline · GET /api/watches/pipeline/stream (SSE, one PipelineEvent per message)
 *
 * The pure part is watches-core.js (DanaWatchesCore; tests/test_web_watches.mjs).
 */
(() => {
  "use strict";
  let A = null;           // the page's api
  let C = null;           // DanaWatchesCore
  let root = null;        // the page's <section>
  const S = {
    view: "list",         // "list" | "live"
    watches: [], loaded: false, loadError: "",
    catalog: { event_types: [], ops: [], action_types: [], tools: [] },
    q: "",
    selected: null,       // the watch in the editor
    draft: null, orig: null,
    errors: [],           // [{path, message}] shown on their fields
    fires: null,          // the selected watch's fires (GET /api/watches/{id})
    trace: null,          // its recent checks (GET /api/watches/{id}/trace)
    traceFilter: "all",   // "all" | "near" | "fired"
    traceUnstored: 0,
    dry: {},              // trigger id → dry-run result
    dryState: "",         // "" | "busy" | "error"
    openSamples: new Set(),
    saving: false, changing: false, changeError: "",
    creating: "", createError: "",
    suggest: null,        // "Watch this": {from: {event_type, id, label}, busy, error, event, items: [{watch, dry_run}]}
    offers: [],           // GET /api/watches/offers
    fresh: null,          // the id of a watch just made from words, stored paused until "Turn on"
    freshDry: null,       // its dry run: {state: "busy"|"done"|"error", triggers}
    editOpen: false,      // "Edit the details" unfolded
    missedAll: false,     // every "Didn't match" check shown, not only the latest
  };
  const $ = (id) => root.querySelector(`#${id}`);
  const esc = (s) => A.esc(s == null ? "" : String(s));
  /** Escaped text with each “quoted” name isolated, so its quotes land right around Hebrew (docs/design.md, 4). */
  const isoQ = (s) => esc(s).replace(/“([^”]*)”/g, "“<bdi>$1</bdi>”");
  const icon = (name, cls = "") => `<i data-lucide="${name}"${cls ? ` class="${cls}"` : ""} aria-hidden="true"></i>`;
  const narrow = () => window.matchMedia("(max-width: 900px)").matches;

  const TEMPLATE = `
    <header class="top-bar wch-top">
      <div class="ibx-titles">
        <h1 class="top-bar-title">Watching</h1>
        <span class="ibx-kicker" id="wch-kicker" aria-live="polite"></span>
      </div>
      <div class="top-bar-actions">
        <div class="dn-seg wch-views" role="group" aria-label="View">
          <button type="button" class="dn-seg-btn" data-view="list" aria-pressed="true">Watches</button>
          <button type="button" class="dn-seg-btn" data-view="live" aria-pressed="false">Live</button>
        </div>
      </div>
    </header>
    <div class="ibx wch-list-view wch-solo" id="wch-list-view">
      <div class="ibx-list-pane wch-list-pane">
        <div class="wch-toolbar">
          <form class="wch-new" id="wch-new" autocomplete="off">
            <span class="wch-new-ico" aria-hidden="true">${icon("plus")}</span>
            <textarea id="wch-new-text" rows="1" dir="auto" placeholder="What should Dana watch for?" aria-label="What should Dana watch for?"></textarea>
            <button type="submit" class="dn-pill small hidden" id="wch-new-go">Next</button>
          </form>
          <div class="wch-new-err hidden" id="wch-new-err" role="alert"></div>
          <label class="ibx-search hidden" id="wch-search">${icon("search")}<input id="wch-q" type="search" placeholder="Search watches" aria-label="Search watches"></label>
        </div>
        <div class="ibx-scroll" id="wch-list"></div>
      </div>
      <div class="ibx-detail-pane wch-detail" id="wch-detail"></div>
    </div>
    <div class="wch-live hidden" id="wch-live-view">
      <div class="wch-live-head">
        <span class="wch-live-state" id="wch-live-state"><span class="wch-live-dot" aria-hidden="true"></span><span id="wch-live-status">Connecting…</span></span>
        <span class="dn-support" id="wch-live-since"></span>
      </div>
      <div class="wch-live-main">
        <div class="wch-stage" id="wch-stage" role="img" aria-label="The watch pipeline, live">
          <svg class="wch-svg" id="wch-svg" aria-hidden="true"><g id="wch-edges"></g><g id="wch-hot"></g><g id="wch-dots"></g></svg>
          <div class="wch-nodes" id="wch-nodes"></div>
        </div>
        <aside class="wch-feed" aria-label="Latest steps">
          <div class="wch-feed-head">
            <h2 class="dn-section-title">Latest</h2>
            <div class="wch-feed-filter" role="group" aria-label="Show">
              <button type="button" class="chip active" data-feed="all" aria-pressed="true">Everything</button>
              <button type="button" class="chip" data-feed="matches" aria-pressed="false">Matches</button>
            </div>
          </div>
          <ol class="wch-feed-list" id="wch-feed" aria-live="polite"></ol>
        </aside>
      </div>
    </div>
    <div class="ibx-toast hidden" id="wch-toast" role="status" aria-live="polite"></div>`;

  // =====================================================================================================
  // data
  // =====================================================================================================

  async function loadList() {
    const r = await A.json("GET", "/api/watches");
    if (r.status === 200 && r.body && Array.isArray(r.body.watches)) {
      S.watches = r.body.watches;
      S.loadError = "";
    } else if (!S.loaded) {
      S.loadError = r.status === 403 ? "Watches isn't connected for you." : "Couldn't load your watches.";
    }
    S.loaded = true;
    renderKicker();
    renderList();
    if (S.selected && !S.watches.some((w) => w.id === S.selected)) select(null);
  }

  async function loadCatalog() {
    const r = await A.json("GET", "/api/watches/catalog");
    if (r.status === 200 && r.body) S.catalog = Object.assign({ event_types: [], ops: [], action_types: [], tools: [] }, r.body);
  }

  async function loadOffers() {
    const r = await A.json("GET", "/api/watches/offers");
    if (r.status === 200 && r.body && Array.isArray(r.body.offers)) S.offers = r.body.offers;
  }

  async function loadFires(id) {
    const r = await A.json("GET", `/api/watches/${encodeURIComponent(id)}`);
    if (S.selected !== id) return;
    if (r.status === 200 && r.body) {
      S.fires = r.body.fires || [];
      if (r.body.watch) replaceWatch(r.body.watch, { keepDraft: true });
    } else S.fires = [];
    renderHistory();
  }

  async function loadTrace(id) {
    const r = await A.json("GET", `/api/watches/${encodeURIComponent(id)}/trace${C.traceQuery(S.traceFilter)}`);
    if (S.selected !== id) return;
    S.trace = r.status === 200 && r.body ? r.body.trace || [] : [];
    S.traceUnstored = r.status === 200 && r.body ? Number(r.body.unstored) || 0 : 0;
    renderTrace();
  }

  const watchOf = (id) => S.watches.find((w) => w.id === id);
  function replaceWatch(w, { keepDraft = false } = {}) {
    const i = S.watches.findIndex((x) => x.id === w.id);
    if (i >= 0) S.watches[i] = w; else S.watches.unshift(w);
    if (S.selected === w.id && !keepDraft) { S.draft = C.clone(w.spec); S.orig = C.clone(w.spec); }
    if (S.selected === w.id && keepDraft && !dirty()) { S.draft = C.clone(w.spec); S.orig = C.clone(w.spec); }
  }
  const dirty = () => Boolean(S.draft && S.orig && !C.same(S.draft, S.orig));

  // =====================================================================================================
  // the list
  // =====================================================================================================

  function renderKicker() {
    const k = $("wch-kicker");
    if (k) k.textContent = S.loaded ? C.kicker(S.watches) : "";
  }

  /** The lead icon of a watch: its first trigger's source (the clock for a time). */
  function leadIcon(w) {
    const t = ((w.spec && w.spec.triggers) || [])[0];
    if (!t || t.kind === "time") return "clock";
    return C.laneOf(t.event_type).icon;
  }

  const switchHtml = (w, extra = "") => {
    const on = w.status === "active";
    const name = w.title || "this watch";
    return `<button type="button" class="wch-switch${extra}" role="switch" aria-checked="${on}" data-toggle="${esc(w.id)}" aria-label="${on ? "On" : "Paused"}: ${esc(name)}" title="${on ? "On: tap to pause" : "Paused: tap to turn on"}"><span class="wch-switch-track" aria-hidden="true"><span class="wch-switch-thumb"></span></span></button>`;
  };

  /** A watch as a row: its source icon · its title with what it does in words · the last or next time and
   *  the On / Paused switch. The whole row opens it. */
  function rowHtml(w) {
    const now = new Date();
    const sel = w.id === S.selected;
    const when = C.rowWhen(w, now);
    const line = C.rowLine(w.spec, now);
    const canToggle = w.status === "active" || w.status === "paused";
    return `
      <div class="dn-item wch-row${sel ? " selected" : ""}${w.status !== "active" ? " is-quiet" : ""}" data-id="${esc(w.id)}"${sel ? ' aria-current="true"' : ""}>
        <button type="button" class="wch-row-main" data-open="${esc(w.id)}">
          <span class="dn-item-lead" aria-hidden="true">${icon(leadIcon(w))}</span>
          <span class="dn-item-text">
            <span class="dn-item-title" dir="auto">${esc(w.title || (w.spec && w.spec.title) || "Untitled")}</span>
            <span class="dn-item-sub"><span dir="auto">${esc(line)}</span>${when ? `<span class="wch-sub-when"> · ${esc(when)}</span>` : ""}</span>
          </span>
        </button>
        <span class="dn-item-trail wch-trail">
          ${when ? `<span class="wch-when">${esc(when)}</span>` : ""}
          ${canToggle ? switchHtml(w) : ""}
        </span>
      </div>`;
  }

  const EXAMPLES = [
    { text: "Tell me when a transfer of about 2,000 from a person arrives", icon: "wallet" },
    { text: "Remind me at 20:30 to call Maya, and 30 minutes before", icon: "clock" },
    { text: "When Gal sends a date on WhatsApp, put it in my calendar", icon: "message-circle" },
  ];

  const sectionHtml = (title, meta, body, key = "") => `
    <section class="dn-section wch-sec-list"${key ? ` data-group="${esc(key)}"` : ""}>
      <div class="dn-section-head"><h2 class="dn-section-title">${esc(title)}</h2>${meta !== "" ? `<span class="dn-section-meta">${esc(meta)}</span>` : ""}</div>
      ${body}
    </section>`;

  function renderList() {
    const list = $("wch-list");
    if (!list) return;
    $("wch-search").classList.toggle("hidden", S.watches.length < 7 && !S.q);
    const pending = S.creating ? `
      <div class="dn-group"><div class="dn-item wch-pending dn-shimmer" aria-live="polite">
        <span class="dn-item-lead" aria-hidden="true">${icon("sparkles")}</span>
        <span class="dn-item-text"><span class="dn-item-title" dir="auto">${esc(S.creating)}</span><span class="dn-item-sub">Turning it into a watch…</span></span>
      </div></div>` : "";
    if (!S.loaded) { list.innerHTML = `<div class="wch-list-body"><div class="wch-skel dn-shimmer"></div><div class="wch-skel dn-shimmer"></div><div class="wch-skel dn-shimmer"></div></div>`; return; }
    if (S.loadError) { list.innerHTML = `<div class="wch-list-body"><p class="dn-empty">${esc(S.loadError)}</p></div>`; return; }
    const groups = C.groupWatches(S.watches, S.q);
    if (!groups.length && !S.creating) {
      list.innerHTML = `<div class="wch-list-body">${S.q
        ? `<p class="dn-empty">No watches match “<bdi>${esc(S.q)}</bdi>”.</p>`
        : `<p class="dn-empty">Dana keeps an eye on what comes in (messages, mail, money, calls, the clock) and tells you, or acts, when something you asked about happens.</p>
           ${sectionHtml("Try one", "", `<div class="dn-group">${EXAMPLES.map((x) => `
             <button type="button" class="dn-item wch-example" data-example="${esc(x.text)}">
               <span class="dn-item-lead" aria-hidden="true">${icon(x.icon)}</span>
               <span class="dn-item-text"><span class="dn-item-title" dir="auto">${esc(x.text)}</span></span>
               <span class="dn-item-trail" aria-hidden="true">${icon("arrow-up")}</span>
             </button>`).join("")}</div>`)}`}${offersHtml()}</div>`;
      A.icons();
      return;
    }
    list.innerHTML = `<div class="wch-list-body">${pending}${groups.map((g) => sectionHtml(g.title, g.items.length, `<div class="dn-group">${g.items.map(rowHtml).join("")}</div>`, g.key)).join("")}${offersHtml()}</div>`;
    A.icons();
  }

  const OFFER_WORDS = { offered: "Offered", accepted: "Standing", declined: "Declined" };

  /** The "Asked often" group: every offer with its answer, changeable (a declined one stays listed). */
  function offersHtml() {
    const shown = S.q ? S.offers.filter((o) => `${o.title} ${o.request}`.toLowerCase().includes(S.q.toLowerCase())) : S.offers;
    if (!shown.length) return "";
    return sectionHtml("Asked often", shown.length, `<div class="dn-group">${shown.map((o) => `
      <div class="dn-item wch-row${o.status === "declined" ? " is-quiet" : ""}" data-offer="${esc(o.id)}">
        <span class="wch-row-main">
          <span class="dn-item-lead" aria-hidden="true">${icon("repeat")}</span>
          <span class="dn-item-text">
            <span class="dn-item-title" dir="auto">${esc(o.title)}</span>
            <span class="dn-item-sub">${esc(OFFER_WORDS[o.status] || o.status)} · asked ${esc(String(o.times))} times in two weeks, around ${esc(o.hour)}</span>
          </span>
        </span>
        <span class="dn-item-trail wch-trail"><button type="button" class="dn-overflow" data-offer-menu="${esc(o.id)}" aria-haspopup="menu" aria-expanded="false" aria-label="Answer for ${esc(o.title)}" title="Answer">${icon("more-horizontal")}</button></span>
      </div>`).join("")}</div>`, "offers");
  }

  function offerMenu(btn) {
    const o = S.offers.find((x) => x.id === btn.dataset.offerMenu);
    if (!o) return;
    A.menu(btn, [
      o.status !== "accepted" ? { label: "Make it standing", icon: "repeat", onSelect: () => answerOffer(o.id, "accepted") } : null,
      o.status !== "declined" ? { label: o.status === "accepted" ? "Stop it" : "No thanks", icon: "x", onSelect: () => answerOffer(o.id, "declined") } : null,
      o.watch_id && watchOf(o.watch_id) ? { label: "Open the watch", icon: "pencil", onSelect: () => select(o.watch_id) } : null,
    ].filter(Boolean), { label: `Answer for ${o.title}` });
  }

  async function answerOffer(id, status) {
    const r = await A.json("PATCH", `/api/watches/offers/${encodeURIComponent(id)}`, { status });
    if (r.status === 200 && r.body && r.body.offer) {
      S.offers = S.offers.map((o) => (o.id === id ? r.body.offer : o));
      await loadList();
      toast(status === "accepted" ? "Standing watch on" : "Declined; it stays listed here");
    } else toast(C.normalizeErrors(r.body)[0]?.message || "Couldn't change it");
  }

  const rowEl = (id) => $("wch-list") && $("wch-list").querySelector(`.wch-row[data-id="${CSS.escape(id)}"]`);

  /** Wide, the list uses the width until a watch (or "Watch this") opens beside it. */
  function paneMode() {
    $("wch-list-view").classList.toggle("wch-solo", !S.selected && !S.suggest);
  }

  async function createFromWords(text) {
    const t = String(text || "").trim();
    if (!t || S.creating) return;
    S.creating = t; S.createError = "";
    renderNewError();
    renderList();
    // Stored paused: the preview shows what Dana understood and how it would have done on past days; "Turn on"
    // makes it active (docs/watches.md, API: POST {text, status: "paused"}).
    const r = await A.json("POST", "/api/watches", { text: t, status: "paused" });
    S.creating = "";
    if ((r.status === 201 || r.status === 200) && r.body && r.body.watch) {
      $("wch-new-text").value = "";
      autosize($("wch-new-text"));
      replaceWatch(r.body.watch);
      renderKicker();
      renderList();
      S.fresh = r.body.watch.id;
      select(r.body.watch.id, { force: true });
      runFreshDry(r.body.watch);
      A.motion.flash(rowEl(r.body.watch.id));
    } else {
      const errs = C.normalizeErrors(r.body);
      S.createError = errs.length ? errs.map((e) => e.message).join(" · ") : (r.status ? "Couldn't make that into a watch." : "No connection.");
      renderList();
    }
    renderNewError();
  }
  function renderNewError() {
    const el = $("wch-new-err");
    el.textContent = S.createError;
    el.classList.toggle("hidden", !S.createError);
    $("wch-new-go").disabled = Boolean(S.creating);
    $("wch-new-go").textContent = S.creating ? "Reading it…" : "Next";
    $("wch-new-go").classList.toggle("hidden", !S.creating && !$("wch-new-text").value.trim());
  }

  /** The new watch on past days (two weeks of the events it listens to); a time-only watch has none. */
  async function runFreshDry(w) {
    const hasEvent = ((w.spec && w.spec.triggers) || []).some((t) => t.kind === "event");
    if (!hasEvent) { S.freshDry = null; return; }
    S.freshDry = { state: "busy", triggers: {} };
    renderDetail();
    const r = await A.json("POST", "/api/watches/dry-run", { spec: w.spec, days: 14 });
    if (S.fresh !== w.id) return;
    S.freshDry = r.status === 200 && r.body && r.body.triggers ? { state: "done", triggers: r.body.triggers } : { state: "error", triggers: {} };
    renderDetail();
  }
  function autosize(ta) { if (!ta) return; ta.style.height = "auto"; ta.style.height = `${Math.min(ta.scrollHeight, 120)}px`; }

  async function setStatus(id, status) {
    // A watch whose connected app can no longer act stays paused (it stays that app's): say why, change nothing.
    const stuck = status === "active" ? C.takeOverWords(watchOf(id)) : "";
    if (stuck) { toast(stuck); renderList(); if (S.selected === id) renderDetail(); return; }
    const r = await A.json("PATCH", `/api/watches/${encodeURIComponent(id)}`, { status });
    if (r.status === 200 && r.body && r.body.watch) {
      const wasFresh = S.fresh === id;
      if (wasFresh && status === "active") { S.fresh = null; S.freshDry = null; }
      replaceWatch(r.body.watch, { keepDraft: true });
      renderKicker(); renderList(); if (S.selected === id) renderDetail();
      A.motion.flash(rowEl(id));
      toast(status === "paused" ? `Paused “${r.body.watch.title || "watch"}”` : wasFresh ? `Watching for “${r.body.watch.title || "it"}”` : `“${r.body.watch.title || "Watch"}” is on again`);
    } else toast(C.normalizeErrors(r.body)[0]?.message || "Couldn't change it");
  }

  async function remove(id) {
    const w = watchOf(id);
    if (!w) return;
    const row = rowEl(id);
    const leaving = row ? A.motion.complete(row) : Promise.resolve();
    const r = await A.json("DELETE", `/api/watches/${encodeURIComponent(id)}`);
    await leaving;
    if (r.status === 200 && r.body && r.body.ok) {
      S.watches = S.watches.filter((x) => x.id !== id);
      if (S.selected === id) select(null, { force: true });
      renderKicker(); renderList();
      toast(`Deleted “${w.title || "watch"}”`, r.body.undo_id || null);
    } else { renderList(); toast("Couldn't delete it"); }
  }

  async function undo(undoId) {
    $("wch-toast").classList.add("hidden");
    const r = await A.json("POST", `/api/undo/${encodeURIComponent(undoId)}`);
    if (r.status >= 200 && r.status < 300) { await loadList(); toast("Restored"); }
    else toast(r.status === 404 ? "Too late to undo" : "Couldn't undo");
  }

  let toastTimer = null;
  function toast(text, undoId) {
    const el = $("wch-toast");
    if (!el) return;
    clearTimeout(toastTimer);
    // A title inside the sentence is isolated, so its quotes land on the right sides (docs/design.md, section 4).
    el.innerHTML = `<span>${esc(text).replace(/“([^”]*)”/g, "“<bdi>$1</bdi>”")}</span>${undoId ? `<button type="button" data-undo="${esc(undoId)}">Undo</button>` : ""}`;
    el.classList.remove("hidden");
    toastTimer = setTimeout(() => el.classList.add("hidden"), undoId ? 8000 : 3500);
  }

  // =====================================================================================================
  // the editor
  // =====================================================================================================

  function select(id, { force = false } = {}) {
    if (!force && id !== S.selected && dirty() && !window.confirm("Discard your changes to this watch?")) return;
    S.selected = id;
    if (id) S.suggest = null;
    const w = id ? watchOf(id) : null;
    S.draft = w ? C.clone(w.spec) : null;
    S.orig = w ? C.clone(w.spec) : null;
    S.errors = []; S.dry = {}; S.dryState = ""; S.fires = null; S.trace = null; S.changeError = ""; S.openSamples = new Set();
    S.editOpen = false; S.missedAll = false;
    if (S.fresh && S.fresh !== id) { S.fresh = null; S.freshDry = null; }
    $("wch-list-view").classList.toggle("detail-open", Boolean(id));
    paneMode();
    root.querySelectorAll(".wch-row[data-id]").forEach((r) => {
      const on = r.dataset.id === id;
      r.classList.toggle("selected", on);
      if (on) r.setAttribute("aria-current", "true"); else r.removeAttribute("aria-current");
    });
    renderDetail();
    if (id) { loadFires(id); loadTrace(id); $("wch-detail").scrollTop = 0; }
  }

  const sel = (path, options, value) => `<select class="form-control wch-in" data-path="${esc(path)}">${options.map(([v, l]) => `<option value="${esc(v)}"${String(v) === String(value == null ? "" : value) ? " selected" : ""}>${esc(l)}</option>`).join("")}</select>`;
  const errAt = (path) => C.errorsAt(S.errors, path);
  const errHtml = (path, exact = false) => {
    const es = exact ? S.errors.filter((e) => e.path === path) : errAt(path);
    return es.length ? `<div class="wch-err" role="alert">${es.map((e) => esc(e.message)).join(" · ")}</div>` : "";
  };
  const bad = (path) => (S.errors.some((e) => e.path === path) ? ' aria-invalid="true"' : "");

  function eventTypeOptions(current) {
    const ets = S.catalog.event_types || [];
    const opts = ets.map((e) => [e.name, C.eventLabel(e.name)]);
    if (current && !ets.some((e) => e.name === current)) opts.unshift([current, `${C.eventLabel(current)} (not available)`]);
    return opts;
  }
  function fieldOptions(type, current) {
    const et = (S.catalog.event_types || []).find((e) => e.name === type);
    const fields = et && et.fields ? Object.keys(et.fields) : [];
    const opts = fields.map((f) => [f, C.fieldWords(f)]);
    if (current && !fields.includes(current)) opts.unshift([current, C.fieldWords(current)]);
    if (!opts.length) opts.push(["text", "text"]);
    return opts;
  }
  function fieldHint(type, field) {
    const et = (S.catalog.event_types || []).find((e) => e.name === type);
    return (et && et.fields && et.fields[field]) || "";
  }

  function conditionHtml(t, i, c, j) {
    const p = `triggers.${i}.where.${j}`;
    const opOpts = C.OPS.map((o) => [o, C.OP_WORDS[o]]);
    const list = c.op === "in" || c.op === "contains_any";
    const value = c.op === "exists" ? "" : `<input class="form-control wch-in wch-cond-val" dir="auto" data-path="${p}.value" value="${esc(c.value)}" placeholder="${list ? "a | b | c" : "value"}"${bad(`${p}.value`)}>`;
    const extra = c.op === "between"
      ? `<span class="wch-and">and</span><input class="form-control wch-in wch-cond-val" data-path="${p}.value2" value="${esc(c.value2)}" placeholder="value"${bad(`${p}.value2`)}>`
      : c.op === "approx" ? `<span class="wch-and">±</span><input class="form-control wch-in wch-cond-tol" type="number" min="1" max="100" data-path="${p}.tolerance_pct" value="${esc(c.tolerance_pct || 10)}" aria-label="Tolerance in percent"><span class="wch-and">%</span>` : "";
    const hint = fieldHint(t.event_type, c.field);
    return `
      <div class="wch-cond">
        ${sel(`${p}.field`, fieldOptions(t.event_type, c.field), c.field)}
        ${sel(`${p}.op`, opOpts, c.op)}
        ${value}${extra}
        <button type="button" class="icon-btn wch-x" data-act="rm-cond" data-i="${i}" data-j="${j}" aria-label="Remove this condition">${icon("x")}</button>
        ${hint ? `<div class="wch-cond-hint">${esc(hint)}</div>` : ""}
        ${errHtml(p)}
      </div>`;
  }

  function loadHtml(t) {
    if (t.kind === "time") return "";
    const sem = Boolean(String(t.semantic || "").trim());
    const r = S.dry[t.id] || (S.orig && C.same(S.draft, S.orig) && watchOf(S.selected) && (watchOf(S.selected).load || {})[t.id]) || null;
    const lw = C.loadWords(r, sem);
    const busy = S.dryState === "busy";
    if (!lw) return `<div class="wch-load${busy ? " is-busy" : ""}">${icon("activity")}<span>${busy ? "Checking the last 2 weeks…" : "Edit it to see how often it would have matched"}</span></div>`;
    const samples = (r && r.sample) || [];
    const open = S.openSamples.has(t.id);
    return `
      <div class="wch-load${busy ? " is-busy" : ""}${lw.tone ? ` tone-${lw.tone}` : ""}">
        ${icon("activity")}<span>${esc(lw.line)}</span>
        ${samples.length ? `<button type="button" class="ibx-link" data-act="samples" data-tid="${esc(t.id)}" aria-expanded="${open}">${open ? "Hide" : "Show"} examples</button>` : ""}
      </div>
      ${lw.warn ? `<div class="wch-warn tone-${lw.tone || "amber"}">${icon("alert-triangle")}<span>${esc(lw.warn)}</span></div>` : ""}
      ${open && samples.length ? `<ol class="wch-samples">${samples.slice().reverse().map((x) => `
        <li><span class="wch-s-when">${esc(C.whenWords(x.at))}</span><span class="wch-s-text" dir="auto">${esc(x.summary || C.eventSummary(x.event_type, x.data))}</span></li>`).join("")}</ol>` : ""}`;
  }

  function triggerHtml(t, i, spec) {
    const p = `triggers.${i}`;
    const head = (ico, hue, inner) => `
      <div class="wch-trig-head">
        <span class="wch-ico hue-${hue}">${icon(ico)}</span>${inner}
        <span class="wch-trig-id" title="Trigger id">${esc(t.id)}</span>
        <button type="button" class="icon-btn wch-x" data-act="rm-trig" data-i="${i}" aria-label="Remove this trigger">${icon("x")}</button>
      </div>`;
    if (t.kind === "time") {
      const bases = (spec.triggers || []).filter((x) => x.kind === "time" && x.at && x.id !== t.id);
      const body = t.relative_to !== undefined && t.relative_to !== null && !t.at
        ? `<div class="wch-line">
             <input class="form-control wch-in wch-num" type="number" min="0" data-role="off-abs" data-path="${p}.offset_minutes" value="${Math.abs(Number(t.offset_minutes) || 0)}" aria-label="Minutes">
             <span class="wch-and">min</span>
             <select class="form-control wch-in" data-role="off-dir" data-path="${p}.offset_minutes"><option value="before"${(Number(t.offset_minutes) || 0) < 0 ? " selected" : ""}>before</option><option value="after"${(Number(t.offset_minutes) || 0) >= 0 ? " selected" : ""}>after</option></select>
             ${sel(`${p}.relative_to`, (bases.length ? bases : [{ id: t.relative_to || "", at: "" }]).map((b) => [b.id, b.at ? C.triggerWords(b, spec) : (b.id || "pick a time")]), t.relative_to)}
           </div>${errHtml(`${p}.relative_to`)}`
        : `<div class="wch-line">
             <input class="form-control wch-in" type="datetime-local" data-path="${p}.at" value="${esc(C.toInput(t.at))}"${bad(`${p}.at`)} aria-label="Date and time">
             ${sel(`${p}.every`, [["", "Once"]].concat(C.EVERY.map((e) => [e, C.EVERY_WORDS[e]])), t.every || "")}
           </div>${errHtml(`${p}.at`)}`;
      return `
        <div class="wch-trig" data-trig="${i}">
          ${head("clock", "amber", `<span class="wch-trig-kind">${t.at ? "At a time" : "Relative to another time"}</span>`)}
          <p class="wch-words" data-words="${i}" dir="auto">${esc(C.triggerWords(t, spec))}</p>
          ${body}
        </div>`;
    }
    const lane = C.laneOf(t.event_type);
    const [from, to] = C.splitDuring(t.during);
    return `
      <div class="wch-trig" data-trig="${i}">
        ${head(lane.icon, lane.hue, `<select class="wch-plain-select" data-path="${p}.event_type" aria-label="What to watch">${eventTypeOptions(t.event_type).map(([v, l]) => `<option value="${esc(v)}"${v === t.event_type ? " selected" : ""}>${esc(l)}</option>`).join("")}</select>`)}
        ${errHtml(`${p}.event_type`)}
        <p class="wch-words" data-words="${i}" dir="auto">${esc(C.triggerWords(t, spec))}</p>
        <div class="wch-sub">Only when all of these hold</div>
        <div class="wch-conds">${(t.where || []).map((c, j) => conditionHtml(t, i, c, j)).join("") || `<div class="wch-none">No field conditions</div>`}</div>
        ${S.errors.some((e) => e.path === `${p}.where`) ? errHtml(`${p}.where`, true) : ""}
        <button type="button" class="ibx-link wch-add" data-act="add-cond" data-i="${i}">${icon("plus")}Condition</button>
        <div class="wch-sub">Mentions any of</div>
        <div class="wch-kws">
          ${(t.keywords || []).map((k, j) => `<span class="wch-kw" dir="auto">${esc(k)}<button type="button" data-act="rm-kw" data-i="${i}" data-j="${j}" aria-label="Remove ${esc(k)}">${icon("x")}</button></span>`).join("")}
          <input class="wch-kw-in" data-kw="${i}" dir="auto" placeholder="${(t.keywords || []).length ? "add" : "a word, then Enter"}" aria-label="Add a keyword">
        </div>
        <div class="wch-sub">During</div>
        <div class="wch-line">
          <input class="form-control wch-in" type="time" data-role="during-from" data-path="${p}.during" value="${esc(from)}" aria-label="From"${bad(`${p}.during`)}>
          <span class="wch-and">to</span>
          <input class="form-control wch-in" type="time" data-role="during-to" data-path="${p}.during" value="${esc(to)}" aria-label="To">
          <span class="wch-mute">${from ? "" : "any time"}</span>
        </div>${errHtml(`${p}.during`)}
        <div class="wch-ai">
          <label class="wch-ai-label" for="wch-sem-${i}">AI check</label>
          <textarea class="form-control wch-in" id="wch-sem-${i}" rows="2" dir="auto" data-path="${p}.semantic" placeholder="Optional: a yes / no question a small model answers for each event that passes the filters">${esc(t.semantic || "")}</textarea>
        </div>
        <div class="wch-load-wrap" data-load="${esc(t.id)}">${loadHtml(t)}</div>
      </div>`;
  }

  function actionHtml(a, i, list) {
    const p = `${list}.${i}`;
    const autonomy = (a.type === "agent" || a.type === "tool") ? `
      <div class="dn-seg wch-seg" role="group" aria-label="Before it acts">
        ${[["ask_first", "Ask me first"], ["act_and_tell", "Just do it"]].map(([k, l]) => `<button type="button" class="dn-seg-btn${(a.autonomy || "ask_first") === k ? " active" : ""}" data-set="${p}.autonomy" data-value="${k}" aria-pressed="${(a.autonomy || "ask_first") === k}">${l}</button>`).join("")}
      </div>` : "";
    let body = "";
    if (a.type === "notify") {
      body = `<textarea class="form-control wch-in" rows="2" dir="auto" data-path="${p}.text" placeholder="What to tell you"${bad(`${p}.text`)}>${esc(a.text || "")}</textarea>${errHtml(`${p}.text`)}
        <div class="dn-seg wch-seg" role="group" aria-label="How urgent">
          ${Object.entries(C.URGENCY_WORDS).map(([k, l]) => `<button type="button" class="dn-seg-btn${(a.urgency || "now") === k ? " active" : ""}" data-set="${p}.urgency" data-value="${k}" aria-pressed="${(a.urgency || "now") === k}">${l}</button>`).join("")}
        </div>`;
    } else if (a.type === "tool") {
      body = `<input class="form-control wch-in" list="wch-tools" data-path="${p}.tool" value="${esc(a.tool || "")}" placeholder="A Dana tool"${bad(`${p}.tool`)}>${errHtml(`${p}.tool`)}
        <textarea class="form-control wch-in wch-mono" rows="2" data-path="${p}.args_json" placeholder='{"key": "value"}' spellcheck="false"${bad(`${p}.args_json`)}>${esc(a.args_json || "")}</textarea>${errHtml(`${p}.args_json`)}${autonomy}`;
    } else if (a.type === "agent") {
      body = `<textarea class="form-control wch-in" rows="3" dir="auto" data-path="${p}.instructions" placeholder="What the agent should do with what happened"${bad(`${p}.instructions`)}>${esc(a.instructions || "")}</textarea>${errHtml(`${p}.instructions`)}
        <p class="wch-mute">It gets what happened and your Dana tools.</p>${autonomy}`;
    } else if (a.type === "create_task") {
      body = `<input class="form-control wch-in" dir="auto" data-path="${p}.text" value="${esc(a.text || "")}" placeholder="The task">`;
    } else if (a.type === "complete_task") {
      body = `<p class="wch-mute">Marks the reminder's task done.</p>`;
    }
    return `
      <div class="wch-act" data-act-i="${i}" data-list="${list}">
        <div class="wch-act-head">
          <span class="wch-ico hue-${a.type === "agent" ? "plum" : a.type === "notify" ? "ember" : "sky"}">${icon(a.type === "agent" ? "sparkles" : a.type === "tool" ? "wrench" : a.type === "notify" ? "bell-ring" : "list-checks")}</span>
          <select class="wch-plain-select" data-path="${p}.type" aria-label="What to do">${C.ACTION_TYPES.map((k) => `<option value="${k}"${k === a.type ? " selected" : ""}>${esc(C.ACTION_WORDS[k])}</option>`).join("")}</select>
          <button type="button" class="icon-btn wch-x" data-act="rm-act" data-list="${list}" data-i="${i}" aria-label="Remove this action">${icon("x")}</button>
        </div>
        ${body}
      </div>`;
  }

  // ---------- the detail: a watch as a page ----------

  /** The circuit as a labelled step line: When → Rule → AI check → Then, each step a small node with its words. */
  function stepsHtml(spec, w) {
    // What runs without asking is said of the watch as it is saved, not of a change being written.
    const saved = w && JSON.stringify(w.spec) === JSON.stringify(spec);
    const st = C.steps(spec || {}, new Date(), saved ? w.standing || [] : []);
    const s = spec || {};
    const win = s.window_end ? `Runs until ${C.whenWords(s.window_end)}` : "";
    const rep = (s.kind || "watch") === "reminder" ? "" : (s.repeat || "once") === "each"
      ? `every time${Number(s.cooldown_minutes) ? `, at most once every ${s.cooldown_minutes} min` : ""}` : "the first time only";
    const foot = [win, rep].filter(Boolean).join(" · ");
    return `
      <div class="wch-steps-box">
        <ol class="wch-steps">${st.map((x) => `
          <li class="wch-step is-${x.key}">
            <span class="wch-step-node" aria-hidden="true">${icon(x.icon)}</span>
            <div class="wch-step-text">
              <span class="wch-step-label">${esc(x.label)}</span>
              ${x.lines.map((l) => `<span class="wch-step-line" dir="auto">${isoQ(l)}</span>`).join("")}
            </div>
          </li>`).join("")}
        </ol>
        ${foot ? `<p class="wch-steps-foot">${esc(cap(foot))}</p>` : ""}
        ${s.unsupported ? `<p class="wch-steps-note">${icon("info")}<span dir="auto">${esc(s.unsupported)}</span></p>` : ""}
      </div>`;
  }
  const cap = (x) => (x ? x.charAt(0).toUpperCase() + x.slice(1) : x);

  /** What it did: each fire, what happened and what its actions did (waiting for you in warm, failed in error). */
  function historyHtml() {
    if (S.fires === null) return `<div class="wch-skel dn-shimmer"></div>`;
    if (!S.fires.length) return `<p class="wch-quiet-line">It hasn't fired yet.</p>`;
    const spec = S.draft || {};
    return `<div class="dn-group">${S.fires.map((f) => {
      const t = (spec.triggers || []).find((x) => x.id === f.trigger_id);
      const what = f.event_type ? C.eventSummary(f.event_type, f.event) : (t ? C.triggerWords(t, spec) : (f.trigger_id === "deadline" ? "The window ended with nothing" : "Its time came"));
      const acts = C.fireActions(f);
      const session = acts.find((a) => a.session_id || a.run_id);
      const tone = acts.some((a) => a.status === "failed") ? "is-failed" : acts.some((a) => a.status === "held") ? "is-held" : "";
      const sub = acts.map((a) => `${a.label}: ${a.statusLabel.toLowerCase()}${a.detail ? ` · ${a.detail}` : ""}`).join(" · ");
      return `
        <div class="dn-item wch-fire ${tone}">
          <span class="dn-item-lead" aria-hidden="true">${icon(C.laneOf(f.event_type).icon)}</span>
          <span class="dn-item-text">
            <span class="dn-item-title" dir="auto">${esc(what)}</span>
            ${sub ? `<span class="dn-item-sub wch-fire-sub" dir="auto">${esc(sub)}</span>` : ""}
          </span>
          <span class="dn-item-trail">${session ? `<button type="button" class="dn-pill small" data-act="run" data-session="${esc(session.session_id || session.run_id)}">Open chat</button>` : `<span class="wch-when">${esc(C.agoWords(f.at))}</span>`}</span>
        </div>`;
    }).join("")}</div>`;
  }

  /** Recent checks, grouped by what came of them: Fired, Couldn't check, Held back, Didn't match (the misses
   *  folded to the latest three). Each row: the event, why, when; its data behind a disclosure. */
  function traceHtml() {
    if (S.trace === null) return `<div class="wch-skel dn-shimmer"></div>`;
    const more = S.traceUnstored ? `<p class="wch-quiet-line">${S.traceUnstored} more checks this hour weren't kept (far misses over the hourly cap).</p>` : "";
    if (!S.trace.length) return `<p class="wch-quiet-line">Nothing of the kinds it listens to has come in yet.</p>${more}`;
    const row = (r) => {
      const v = C.traceWords(r);
      const lines = C.traceDataLines(r.data);
      const why = r.outcome === "fired" ? "" : v.reason || v.outcome;
      return `
        <div class="dn-item wch-check is-${esc(r.outcome)}">
          <span class="dn-item-text">
            <span class="dn-item-title" dir="auto">${esc(v.what || C.eventLabel(r.event_type))}</span>
            ${why ? `<span class="dn-item-sub wch-check-why" dir="auto">${esc(why)}</span>` : ""}
            ${lines.length ? `<details class="wch-check-data"><summary>Event data</summary><dl>${lines.map(([k, val]) => `<dt>${esc(k)}</dt><dd dir="auto">${esc(val)}</dd>`).join("")}</dl></details>` : ""}
          </span>
          <span class="dn-item-trail"><span class="wch-when">${esc(C.agoWords(r.at))}</span></span>
        </div>`;
    };
    return C.checkGroups(S.trace).map((g) => {
      const fold = g.key === "missed" && !S.missedAll && g.items.length > 3;
      const items = fold ? g.items.slice(0, 3) : g.items;
      return `
        <div class="wch-checkgroup is-${g.key}">
          <h4 class="wch-checkgroup-head"><span>${esc(g.title)}</span><span class="wch-checkgroup-n">${g.items.length}</span></h4>
          <div class="dn-group">${items.map(row).join("")}</div>
          ${fold ? `<button type="button" class="btn-text wch-more" data-act="missed-all">Show all ${g.items.length}</button>` : ""}
        </div>`;
    }).join("") + more;
  }
  function renderTrace() {
    const el = $("wch-trace");
    if (el) { el.innerHTML = traceHtml(); A.icons(); }
  }
  function renderHistory() {
    const el = $("wch-history");
    if (el) { el.innerHTML = historyHtml(); A.icons(); }
  }

  const pageHeader = (title, extra = "", back = "close") => `
    <header class="top-bar page-header wch-d-header">
      <button type="button" class="icon-btn dn-back wch-back" data-act="${back}" aria-label="Back to Watching" title="Back to Watching">${icon("arrow-left")}</button>
      <h2 class="top-bar-title">${A.bdi(title)}</h2>
      ${extra ? `<div class="top-bar-actions">${extra}</div>` : ""}
    </header>`;

  /** "Watch this": the follow-ups proposed from one event, each with its dry run and a "Turn on". */
  function suggestHtml() {
    const g = S.suggest;
    const head = `${pageHeader("Watch this", "", "close-suggest")}<div class="wch-d wch-d-top">
      <p class="wch-said"><span class="wch-said-label">From</span><span class="wch-said-text" dir="auto">${esc((g.event && g.event.summary) || g.from.label || "this")}</span></p></div>`;
    if (g.busy) return `${head}<div class="wch-d"><div class="wch-skel dn-shimmer"></div><div class="wch-skel dn-shimmer"></div><p class="wch-quiet-line">Looking for useful follow-ups…</p></div>`;
    if (g.error) return `${head}<div class="wch-d"><p class="dn-empty wch-error-line">${esc(g.error)}</p></div>`;
    if (!g.items.length) return `${head}<div class="wch-d"><p class="dn-empty">Nothing worth watching came out of this one.</p></div>`;
    const card = (it) => {
      const w = it.watch;
      const on = w.status === "active";
      const dry = C.dryWords(it.dry_run || {});
      return `
        <div class="dn-item wch-row${on ? "" : " is-quiet"}" data-id="${esc(w.id)}">
          <span class="wch-row-main">
            <span class="dn-item-lead" aria-hidden="true">${icon(leadIcon(w))}</span>
            <span class="dn-item-text">
              <span class="dn-item-title" dir="auto">${esc(w.title)}</span>
              <span class="dn-item-sub" dir="auto">${esc([C.rowLine(w.spec), dry].filter(Boolean).join(" · "))}</span>
            </span>
          </span>
          <span class="dn-item-trail wch-trail">${on ? `<button type="button" class="dn-pill small" data-open="${esc(w.id)}">Open</button>`
            : `<button type="button" class="dn-pill small" data-act="turn-on" data-id="${esc(w.id)}">Turn on</button>`}</span>
        </div>`;
    };
    return `${head}<div class="wch-d"><div class="dn-group">${g.items.map(card).join("")}</div>
      <p class="wch-quiet-line">The ones you don't turn on are dropped tomorrow.</p></div>`;
  }

  async function watchThis(from) {
    S.suggest = { from, busy: true, error: "", event: null, items: [] };
    select(null, { force: true });
    if (narrow()) $("wch-list-view").classList.add("detail-open");
    const r = await A.json("POST", "/api/watches/suggest", { event_type: from.event_type, id: from.id });
    if (!S.suggest || S.suggest.from !== from) return;
    if (r.status === 200 && r.body) Object.assign(S.suggest, { busy: false, event: r.body.event, items: r.body.suggestions || [] });
    else Object.assign(S.suggest, { busy: false, error: r.status === 404 ? "That one is gone." : (C.normalizeErrors(r.body)[0]?.message || (r.status ? "Couldn't suggest anything." : "No connection.")) });
    renderDetail();
  }

  async function turnOn(id) {
    const r = await A.json("PATCH", `/api/watches/${encodeURIComponent(id)}`, { status: "active" });
    if (r.status === 200 && r.body && r.body.watch) {
      if (S.suggest) S.suggest.items = S.suggest.items.map((it) => (it.watch.id === id ? { ...it, watch: r.body.watch } : it));
      replaceWatch(r.body.watch, { keepDraft: true });
      renderKicker(); renderList(); renderDetail();
      A.motion.flash(rowEl(id));
      toast(`Watching for “${r.body.watch.title || "it"}”`);
    } else toast(C.normalizeErrors(r.body)[0]?.message || "Couldn't turn it on");
  }

  /** A new watch's preview: what Dana understood, how it would have done on past days, then Turn on. */
  function freshHtml(w) {
    const d = S.freshDry;
    let past = "";
    if (d) {
      const samples = Object.values(d.triggers || {}).flatMap((r) => r.sample || []).slice(-5).reverse();
      const line = d.state === "busy" ? "Trying it on the last 2 weeks…" : d.state === "error" ? "Couldn't try it on past days." : C.dryWords(d.triggers);
      past = `
        <section class="dn-section">
          <div class="dn-section-head"><h3 class="dn-section-title">On past days</h3></div>
          <p class="wch-quiet-line${d.state === "busy" ? " dn-shimmer" : ""}">${esc(line)}</p>
          ${samples.length ? `<div class="dn-group">${samples.map((x) => `
            <div class="dn-item wch-check">
              <span class="dn-item-text"><span class="dn-item-title" dir="auto">${esc(x.summary || C.eventSummary(x.event_type, x.data))}</span></span>
              <span class="dn-item-trail"><span class="wch-when">${esc(C.agoWords(x.at))}</span></span>
            </div>`).join("")}</div>` : ""}
        </section>`;
    }
    return `
      <p class="wch-fresh-lead">Check what Dana understood, then turn it on.</p>
      <section class="dn-section">
        <div class="dn-section-head"><h3 class="dn-section-title">What it does</h3></div>
        ${stepsHtml(S.draft, w)}
      </section>
      ${past}
      <div class="wch-fresh-acts">
        <button type="button" class="btn-primary" data-act="fresh-on">${icon("eye")}Turn on</button>
        <button type="button" class="btn-ghost-danger" data-act="fresh-drop">Discard</button>
      </div>`;
  }

  /** A noisy watch: how often it was checked against how often it fired, what it is narrowed to, a way to
   *  narrow it in words, and the user's choice to let Dana narrow it (nothing is ever deleted). */
  function noiseHtml(w) {
    const nz = C.noiseWords(w);
    if (!nz) return "";
    return `
          <div class="dn-group wch-noise">
            <div class="dn-item">
              <span class="dn-item-text">
                <span class="dn-item-title">${esc(nz.line)}</span>
                <span class="dn-item-sub">${esc([nz.narrowed, nz.backedOff ? "Checking less often today" : "", nz.suggestion].filter(Boolean).join(" · "))}</span>
              </span>
              <span class="dn-item-trail"><button type="button" class="btn-text" data-act="auto-narrow">${nz.auto ? "Check everything" : "Let Dana narrow it"}</button></span>
            </div>
          </div>`;
  }

  /** What the watch does without asking, or could: the user's own answer, changeable either way. */
  function standingHtml(w) {
    const rows = C.standingRows(w);
    if (!rows.length) return "";
    return `
          <div class="dn-group wch-standing">${rows.map((r) => `
            <div class="dn-item">
              <span class="dn-item-text">
                <span class="dn-item-title" dir="auto">${esc(r.title)}</span>
                <span class="dn-item-sub" dir="auto">${esc(r.note)}</span>
              </span>
              <span class="dn-item-trail"><button type="button" class="btn-text" data-act="standing" data-standing="${esc(r.id)}" data-on="${r.on ? "1" : ""}">${esc(r.button)}</button></span>
            </div>`).join("")}
          </div>`;
  }

  async function setStanding(id, standingId, on) {
    const r = await A.json("PATCH", `/api/watches/${encodeURIComponent(id)}`, { standing: { id: standingId, on } });
    if (r.status === 200 && r.body && r.body.watch) {
      replaceWatch(r.body.watch, { keepDraft: true });
      if (S.selected === id) renderDetail();
      toast(on ? "It does this without asking" : "It asks you first again");
    } else toast(C.normalizeErrors(r.body)[0]?.message || "Couldn't change it");
  }

  async function setAutoNarrow(id, on) {
    const r = await A.json("PATCH", `/api/watches/${encodeURIComponent(id)}`, { auto_narrow: on });
    if (r.status === 200 && r.body && r.body.watch) {
      replaceWatch(r.body.watch, { keepDraft: true });
      if (S.selected === id) renderDetail();
      toast(on ? "Dana narrows it while it is noisy" : "It checks every message again");
    } else toast(C.normalizeErrors(r.body)[0]?.message || "Couldn't change it");
  }

  function renderDetail() {
    const pane = $("wch-detail");
    paneMode();
    const w = S.selected ? watchOf(S.selected) : null;
    if (!w && S.suggest) { pane.innerHTML = suggestHtml(); A.icons(); return; }
    if (!w || !S.draft) { pane.innerHTML = ""; return; }
    keepFocus(() => {
      const s = S.draft;
      const kind = s.kind || w.kind || "watch";
      const placed = ["title", "window_start", "window_end", "triggers", "on_match", "on_deadline"];
      const loose = C.errorsElsewhere(S.errors, placed);
      const active = w.status === "active";
      const canToggle = w.status === "active" || w.status === "paused";
      const fresh = S.fresh === w.id;
      const trig = (s.triggers || []).map((t, i) => triggerHtml(t, i, s)).join(`<div class="wch-or" aria-hidden="true"><span>or</span></div>`);
      const editor = `
        <div class="wch-editor">
          <label class="wch-field"><span>Title</span><input class="dn-input wch-in" dir="auto" data-path="title" value="${esc(s.title || "")}"${bad("title")}></label>
          ${errHtml("title", true)}
          <h4 class="wch-ed-head">When</h4>
          <div class="wch-window">
            <label class="wch-field"><span>From</span><input class="form-control wch-in" type="datetime-local" data-path="window_start" value="${esc(C.toInput(s.window_start))}"></label>
            <label class="wch-field"><span>Until</span><input class="form-control wch-in" type="datetime-local" data-path="window_end" value="${esc(C.toInput(s.window_end))}"${bad("window_end")}></label>
          </div>
          ${errHtml("window_end", true)}
          ${kind !== "reminder" ? `
          <div class="wch-line wch-repeat">
            <div class="dn-seg wch-seg" role="group" aria-label="How often">
              ${[["once", "First time only"], ["each", "Every time"]].map(([k, l]) => `<button type="button" class="dn-seg-btn${(s.repeat || "once") === k ? " active" : ""}" data-set="repeat" data-value="${k}" aria-pressed="${(s.repeat || "once") === k}">${l}</button>`).join("")}
            </div>
            ${(s.repeat || "once") === "each" ? `<label class="wch-mute wch-cool">at most once every <input class="form-control wch-in wch-num" type="number" min="0" data-path="cooldown_minutes" value="${esc(s.cooldown_minutes == null ? 10 : s.cooldown_minutes)}"> min per source</label>` : ""}
          </div>` : ""}
          <div class="wch-trigs">${trig || `<div class="wch-none">No triggers yet</div>`}</div>
          ${S.errors.some((e) => e.path === "triggers") ? errHtml("triggers", true) : ""}
          <button type="button" class="btn-text wch-add" data-act="add-trig" aria-haspopup="menu" aria-expanded="false">${icon("plus")}Add a trigger</button>
          <h4 class="wch-ed-head">Then</h4>
          <div class="wch-acts">${(s.on_match || []).map((a, i) => actionHtml(a, i, "on_match")).join("") || `<div class="wch-none">Nothing to do yet</div>`}</div>
          ${S.errors.some((e) => e.path === "on_match") ? errHtml("on_match", true) : ""}
          <button type="button" class="btn-text wch-add" data-act="add-act" data-list="on_match">${icon("plus")}Add an action</button>
          <h4 class="wch-ed-head">If nothing happens by the end</h4>
          <div class="wch-acts">${(s.on_deadline || []).map((a, i) => actionHtml(a, i, "on_deadline")).join("") || `<div class="wch-none">Nothing: it just ends</div>`}</div>
          <button type="button" class="btn-text wch-add" data-act="add-act" data-list="on_deadline">${icon("plus")}Add an action</button>
          <datalist id="wch-tools">${(S.catalog.tools || []).map((t) => `<option value="${esc(t)}">`).join("")}</datalist>
        </div>`;
      pane.innerHTML = `
        ${pageHeader(w.title || s.title || "Untitled", `<button type="button" class="dn-overflow" data-act="more" aria-haspopup="menu" aria-expanded="false" aria-label="More" title="More">${icon("more-horizontal")}</button>`)}
        <div class="wch-d">
          ${w.request ? ((said) => `<p class="wch-said"><span class="wch-said-label">${esc(said.label)}</span><span class="wch-said-text" dir="auto">${esc(w.request)}</span>${said.note ? `<span class="wch-said-label">${esc(said.note)}</span>` : ""}</p>`)(C.saidWords(w)) : ""}
          ${fresh ? freshHtml(w) : `
          ${canToggle ? `
          <div class="dn-group">
            <div class="dn-item wch-state${active ? "" : " is-off"}">
              <span class="dn-item-text">
                <span class="dn-item-title">${active ? (kind === "reminder" ? "On" : "Watching") : "Paused"}</span>
                <span class="dn-item-sub">${esc(C.detailLine(w))}</span>
              </span>
              <span class="dn-item-trail">${switchHtml(w)}</span>
            </div>
          </div>` : `<p class="wch-quiet-line">${esc(C.detailLine(w))}</p>`}
          ${C.pausedWords(w) ? `<p class="wch-quiet-line" dir="auto">${esc(C.pausedWords(w))}</p>` : ""}
          ${noiseHtml(w)}
          ${standingHtml(w)}

          <section class="dn-section">
            <div class="dn-section-head"><h3 class="dn-section-title">What it does</h3></div>
            ${stepsHtml(s, w)}
          </section>`}

          <section class="dn-section">
            <div class="dn-section-head"><h3 class="dn-section-title">Change it in words</h3></div>
            <form class="wch-change" data-form="change" autocomplete="off">
              <input class="dn-input" id="wch-change-text" dir="auto" placeholder="Also on weekends, and only above 1,000" aria-label="What to change"${S.changing ? " disabled" : ""}>
              <button type="submit" class="btn-tonal"${S.changing ? " disabled" : ""}>${S.changing ? "Changing…" : "Change"}</button>
            </form>
            ${S.changeError ? `<div class="wch-err" role="alert">${esc(S.changeError)}</div>` : ""}
          </section>

          ${fresh ? "" : `
          <section class="dn-section">
            <div class="dn-section-head"><h3 class="dn-section-title">What it did</h3>${w.fires_count ? `<span class="dn-section-meta">${esc(String(w.fires_count))}</span>` : ""}</div>
            <div id="wch-history">${historyHtml()}</div>
          </section>

          <section class="dn-section">
            <div class="dn-section-head"><h3 class="dn-section-title">Recent checks</h3></div>
            <div id="wch-trace">${traceHtml()}</div>
          </section>`}

          <section class="dn-section">
            <div class="dn-group">
              <button type="button" class="dn-item wch-edit-toggle" data-act="edit-toggle" aria-expanded="${S.editOpen}">
                <span class="dn-item-lead" aria-hidden="true">${icon("sliders-horizontal")}</span>
                <span class="dn-item-text"><span class="dn-item-title">Edit the details</span><span class="dn-item-sub">Title, dates, triggers, conditions, keywords, hours and actions</span></span>
                <span class="dn-item-trail" aria-hidden="true">${icon(S.editOpen ? "chevron-up" : "chevron-down")}</span>
              </button>
              ${S.editOpen ? `<div class="wch-editor-wrap">${editor}</div>` : ""}
            </div>
          </section>

          ${fresh ? "" : `<div class="wch-foot"><button type="button" class="btn-ghost-danger" data-act="delete">${icon("trash-2")}Delete ${kind === "reminder" ? "reminder" : "watch"}</button></div>`}
        </div>
        <div class="wch-savebar${dirty() || S.errors.length ? "" : " hidden"}" id="wch-savebar">
          <div class="wch-savebar-text">${loose.length ? `<span class="wch-err-inline" role="alert">${esc(loose.map((e) => e.message).join(" · "))}</span>` : S.errors.length ? `<span class="wch-err-inline" role="alert">Fix the marked fields</span>` : "<span>Unsaved changes</span>"}</div>
          <button type="button" class="btn-text" data-act="discard">Discard</button>
          <button type="button" class="btn-primary" data-act="save"${S.saving ? " disabled" : ""}>${S.saving ? "Saving…" : "Save"}</button>
        </div>`;
    });
    A.icons();
  }

  /** Re-render without losing what is typed: the focused field (by its data-path / data-kw / id) keeps focus
   *  and caret. */
  function keepFocus(fn) {
    const a = document.activeElement;
    const pane = $("wch-detail");
    let sel = null, s0 = null, s1 = null;
    if (a && pane.contains(a)) {
      if (a.dataset.path) sel = `[data-path="${CSS.escape(a.dataset.path)}"]${a.dataset.role ? `[data-role="${CSS.escape(a.dataset.role)}"]` : ""}`;
      else if (a.dataset.kw !== undefined) sel = `[data-kw="${CSS.escape(a.dataset.kw)}"]`;
      else if (a.id) sel = `#${CSS.escape(a.id)}`;
      try { s0 = a.selectionStart; s1 = a.selectionEnd; } catch (_) { /* not a text field */ }
    }
    const top = pane.scrollTop;
    fn();
    pane.scrollTop = top;
    if (sel) {
      const b = pane.querySelector(sel);
      if (b) { b.focus({ preventScroll: true }); try { if (s0 !== null) b.setSelectionRange(s0, s1); } catch (_) { /* ignore */ } }
    }
  }

  /** The draft after the field at `el` changed (its data-path says what it sets). */
  function applyField(el) {
    const path = el.dataset.path;
    const p = path.split(".");
    let d = S.draft;
    if (p[0] === "triggers") {
      const i = +p[1];
      const card = el.closest("[data-trig]");
      if (p[2] === "where") d = C.setCondition(d, i, +p[3], p[4], el.value);
      else if (p[2] === "at") d = C.setTrigger(d, i, "at", C.fromInput(el.value));
      else if (p[2] === "offset_minutes") {
        const abs = Math.abs(parseInt(card.querySelector('[data-role="off-abs"]').value, 10) || 0);
        const dir = card.querySelector('[data-role="off-dir"]').value;
        d = C.setTrigger(d, i, "offset_minutes", dir === "before" ? -abs : abs);
      } else if (p[2] === "during") {
        d = C.setTrigger(d, i, "during", C.joinDuring(card.querySelector('[data-role="during-from"]').value, card.querySelector('[data-role="during-to"]').value));
      } else d = C.setTrigger(d, i, p[2], el.value, S.catalog);
    } else if (p[0] === "on_match" || p[0] === "on_deadline") {
      d = C.setAction(d, p[0], +p[1], p[2], el.value);
    } else if (p[0] === "window_start" || p[0] === "window_end") {
      d = C.setSpec(d, p[0], C.fromInput(el.value));
    } else d = C.setSpec(d, p[0], el.value);
    return d;
  }

  /** After an edit: the words lines, the save bar, the errors (checked again once shown) and the dry run. */
  function edited({ rerender = false } = {}) {
    if (S.errors.length) S.errors = C.validate(S.draft, S.catalog);
    if (rerender) renderDetail();
    else {
      (S.draft.triggers || []).forEach((t, i) => {
        const el = $("wch-detail").querySelector(`[data-words="${i}"]`);
        if (el) el.textContent = C.triggerWords(t, S.draft);
      });
      const bar = $("wch-savebar");
      if (bar) bar.classList.toggle("hidden", !dirty() && !S.errors.length);
    }
    scheduleDry();
  }

  function setDraft(d, rerender = true) { S.draft = d; edited({ rerender }); }

  let dryTimer = null, dryReq = 0;
  function scheduleDry() {
    clearTimeout(dryTimer);
    if (!S.draft || !(S.draft.triggers || []).some((t) => t.kind === "event")) return;
    dryTimer = setTimeout(runDry, 700);
  }
  async function runDry() {
    const id = S.selected, n = ++dryReq;
    S.dryState = "busy"; paintLoads();
    const r = await A.json("POST", "/api/watches/dry-run", { spec: S.draft, days: 14 });
    if (n !== dryReq || id !== S.selected) return;
    if (r.status === 200 && r.body && r.body.triggers) { S.dry = r.body.triggers; S.dryState = ""; }
    else S.dryState = "error";
    paintLoads();
  }
  function paintLoads() {
    const pane = $("wch-detail");
    if (!pane || !S.draft) return;
    for (const t of S.draft.triggers || []) {
      const el = pane.querySelector(`[data-load="${CSS.escape(t.id)}"]`);
      if (el) el.innerHTML = loadHtml(t);
    }
    A.icons();
  }

  async function save() {
    if (!S.draft || S.saving) return;
    const errs = C.validate(S.draft, S.catalog);
    if (errs.length) { S.errors = errs; renderDetail(); focusFirstError(); return; }
    S.saving = true; renderDetail();
    const id = S.selected;
    const r = await A.json("PATCH", `/api/watches/${encodeURIComponent(id)}`, { spec: S.draft });
    S.saving = false;
    if (r.status === 200 && r.body && r.body.watch) {
      S.errors = [];
      replaceWatch(r.body.watch);
      renderKicker(); renderList(); renderDetail();
      A.motion.flash(rowEl(id));
      toast("Saved");
    } else {
      S.errors = C.normalizeErrors(r.body);
      if (!S.errors.length) S.errors = [{ path: "", message: r.status ? "Couldn't save it" : "No connection" }];
      renderDetail(); focusFirstError();
    }
  }
  function focusFirstError() {
    const el = $("wch-detail").querySelector('[aria-invalid="true"], .wch-err');
    if (el) { el.scrollIntoView({ block: "center", behavior: A.motion.reduced() ? "auto" : "smooth" }); if (el.focus) el.focus({ preventScroll: true }); }
  }

  async function changeInWords() {
    const input = $("wch-change-text");
    const text = input ? input.value.trim() : "";
    if (!text || S.changing) return;
    if (dirty() && !window.confirm("Changing it in words replaces your unsaved edits. Go on?")) return;
    S.changing = true; S.changeError = ""; renderDetail();
    const id = S.selected;
    const r = await A.json("PATCH", `/api/watches/${encodeURIComponent(id)}`, { change: text });
    S.changing = false;
    if (S.selected !== id) return;
    if (r.status === 200 && r.body && r.body.watch) {
      replaceWatch(r.body.watch);
      S.errors = []; S.dry = {};
      renderKicker(); renderList(); renderDetail();
      A.motion.flash($("wch-detail").querySelector(".wch-d-head"));
      toast("Changed");
    } else {
      S.changeError = C.normalizeErrors(r.body).map((e) => e.message).join(" · ") || "Couldn't change it";
      renderDetail();
      const again = $("wch-change-text");
      if (again) again.value = text;
    }
  }

  function addTriggerMenu(btn) {
    const hasTime = (S.draft.triggers || []).some((t) => t.kind === "time" && t.at);
    A.menu(btn, [
      { label: "When something happens", icon: "radio", onSelect: () => setDraft(C.addTrigger(S.draft, "event", S.catalog)) },
      { label: "At a time", icon: "clock", onSelect: () => setDraft(C.addTrigger(S.draft, "time", S.catalog)) },
      { label: "Before or after another time", icon: "timer", disabled: !hasTime, hint: hasTime ? "" : "needs a time", onSelect: () => setDraft(C.addTrigger(S.draft, "relative", S.catalog)) },
    ], { label: "Add a trigger" });
  }
  function detailMenu(btn) {
    const w = watchOf(S.selected);
    if (!w) return;
    A.menu(btn, [
      { label: "Copy the spec (JSON)", icon: "copy", onSelect: () => { navigator.clipboard?.writeText(JSON.stringify(S.draft, null, 2)).then(() => toast("Copied"), () => toast("Couldn't copy")); } },
      dirty() ? { label: "Discard changes", icon: "rotate-ccw", onSelect: discard } : null,
      null,
      { label: "Delete", icon: "trash-2", danger: true, onSelect: () => remove(w.id) },
    ].filter((x, i) => x !== null || i > 0), { label: "More" });
  }
  function discard() { S.draft = C.clone(S.orig); S.errors = []; S.dry = {}; renderDetail(); }

  // =====================================================================================================
  // live: the pipeline
  // =====================================================================================================

  const L = {
    state: null, stream: null, connected: false, geo: null, nodesDrawn: "", feedDrawn: new Set(), feed: "all",
    particles: [], ready: {}, raf: 0, ro: null, paintQueued: false,
  };
  const MAX_DOTS = 28;
  const HOP_MS = 900;

  const liveOn = () => S.view === "live" && A.visible() && !document.hidden;
  const motionOff = () => A.motion.reduced() || !liveOn();

  async function startLive() {
    if (L.stream || !liveOn()) return;
    await resync();
    if (!liveOn()) return;
    const s = A.stream("/api/watches/pipeline/stream", { message: (ev) => onPipelineEvent(ev) });
    L.stream = s;
    s.source.onopen = () => {
      const was = L.connected;
      L.connected = true; paintStatus();
      if (was === false && L.state && L.state._needsResync) { L.state._needsResync = false; resync(); }
    };
    s.source.onerror = () => { L.connected = false; if (L.state) L.state._needsResync = true; paintStatus(); };
  }
  function stopLive() {
    if (L.stream) { L.stream.close(); L.stream = null; }
    L.connected = false;
    clearDots();
    paintStatus();
  }
  async function resync() {
    const r = await A.json("GET", "/api/watches/pipeline");
    if (r.status === 200 && r.body) {
      L.state = C.pipelineInit(r.body, S.catalog);
      L.feedDrawn = new Set(L.state.feed.map((e) => e.key));
      layoutStage(true);
      paintFeed(true);
    } else if (!L.state) {
      L.state = C.pipelineInit({}, S.catalog);
      layoutStage(true);
      paintFeed(true);
    }
    paintStatus();
  }

  function onPipelineEvent(ev) {
    if (!L.state || !ev || typeof ev !== "object") return;
    const lanesBefore = L.state.laneKeys.length;
    const moves = C.pipelineApply(L.state, ev);
    if (L.state.laneKeys.length !== lanesBefore) layoutStage(true);
    queuePaint();
    if (motionOff()) { paintCounters(); return; }
    for (const m of moves) schedule(m);
  }

  function queuePaint() {
    if (L.paintQueued) return;
    L.paintQueued = true;
    setTimeout(() => { L.paintQueued = false; paintFeed(false); if (motionOff()) paintCounters(); paintStatus(); }, 120);
  }

  function paintStatus() {
    const st = $("wch-live-state");
    if (!st) return;
    st.classList.toggle("is-on", L.connected);
    $("wch-live-status").textContent = L.connected ? "Live" : (L.stream ? "Reconnecting…" : "Paused");
    const s = L.state;
    if (s) {
      const since = s.stats.since ? C.parseWhen(s.stats.since) : null;
      $("wch-live-since").textContent = [
        since ? `Since ${C.whenWords(since)}` : "",
        `${s.watches_active} watch${s.watches_active === 1 ? "" : "es"}`,
        `${s.triggers_active} trigger${s.triggers_active === 1 ? "" : "s"}`,
      ].filter(Boolean).join(" · ");
    }
  }

  // ---------- the stage ----------

  function stageSize() {
    const stage = $("wch-stage");
    const lanes = C.lanes(L.state);
    const w = stage.clientWidth || 800;
    const h = Math.max(380, lanes.length * 50 + 40);
    stage.style.height = `${h}px`;
    return { w, h, lanes };
  }

  function layoutStage(force) {
    if (!L.state || S.view !== "live") return;
    const { w, h, lanes } = stageSize();
    const sig = `${w}x${h}:${lanes.map((l) => l.key).join(",")}`;
    if (!force && sig === L.nodesDrawn) return;
    L.nodesDrawn = sig;
    clearDots();
    L.geo = C.layout(lanes, w, h);
    const svg = $("wch-svg");
    svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
    svg.setAttribute("width", w); svg.setAttribute("height", h);
    const N = L.geo.nodes;
    const edgeClass = (e) => (e.from === "ai" || e.to === "ai" ? "wch-edge is-ai" : e.id === "clock-fire" ? "wch-edge is-clock" : "wch-edge");
    $("wch-edges").innerHTML = L.geo.edges.map((e) => `<path class="${edgeClass(e)}" d="${C.pathD(C.curve(N[e.from], N[e.to]))}"/>`).join("");
    $("wch-hot").innerHTML = L.geo.edges.map((e) => `<path class="wch-hot" data-edge="${e.id}" d="${C.pathD(C.curve(N[e.from], N[e.to]))}"/>`).join("");
    const at = (id) => `left:${N[id].x}px;top:${N[id].y}px`;
    const laneNodes = lanes.map((l) => `
      <div class="wch-node is-lane hue-${l.hue}" data-node="lane:${esc(l.key)}" style="${at(`lane:${l.key}`)}" title="${esc(l.label)}">
        <span class="wch-node-label">${esc(l.label)}</span>
        <span class="wch-node-n" data-n="lane:${esc(l.key)}">0</span>
        <span class="wch-node-ico">${icon(l.icon)}<span class="wch-ring" aria-hidden="true"></span></span>
      </div>`).join("");
    const stageNode = (id, ico, hue, label) => `
      <div class="wch-node is-stage hue-${hue}" data-node="${id}" style="${at(id)}">
        <span class="wch-node-disc">${icon(ico)}<span class="wch-ring" aria-hidden="true"></span></span>
        <span class="wch-node-label">${label}</span>
        <span class="wch-node-sub" data-n="${id}"></span>
      </div>`;
    const sinks = C.SINKS.map((s) => `
      <div class="wch-node is-sink hue-${s.key === "agent" ? "plum" : s.key === "notify" ? "ember" : s.key === "task" ? "amber" : "sky"}" data-node="sink:${s.key}" style="${at(`sink:${s.key}`)}" title="${esc(s.label)}">
        <span class="wch-node-ico">${icon(s.icon)}<span class="wch-ring" aria-hidden="true"></span></span>
        <span class="wch-node-label">${esc(s.label)}</span>
        <span class="wch-node-n" data-n="sink:${s.key}">0</span>
      </div>`).join("");
    $("wch-nodes").className = `wch-nodes${L.geo.compact ? " is-compact" : ""}`;
    $("wch-nodes").innerHTML = laneNodes + stageNode("filter", "filter", "sky", "Filter") + stageNode("ai", "sparkles", "plum", "AI check") + stageNode("fire", "zap", "ember", "Fire") + sinks;
    A.icons();
    paintCounters(true);
  }

  function paintCounters(initial) {
    if (!L.state || S.view !== "live") return;
    const c = C.counters(L.state);
    const set = (id, text) => {
      const el = $("wch-nodes").querySelector(`[data-n="${CSS.escape(id)}"]`);
      if (!el) return;
      if (initial) el.textContent = text; else A.motion.number(el, text);
    };
    for (const [k, n] of Object.entries(c.lanes)) set(`lane:${k}`, n);
    for (const [k, n] of Object.entries(c.sinks)) set(`sink:${k}`, n);
    const compact = L.geo && L.geo.compact;
    set("filter", compact ? `${c.filter.passed}/${c.filter.in} pass` : `${c.filter.passed} of ${c.filter.in} pass · ${C.usWords(c.filter.us)}`);
    set("ai", compact ? `${c.ai.yes}/${c.ai.checks} yes` : `${c.ai.checks} check${c.ai.checks === 1 ? "" : "s"} · ${c.ai.yes} yes · ${C.costWords(c.ai.cost)}`);
    set("fire", compact ? String(c.fire) : `${c.fire} fire${c.fire === 1 ? "" : "s"}`);
  }

  // ---------- dots ----------

  function schedule(m) {
    if (!L.geo || !L.geo.nodes[m.from] || !L.geo.nodes[m.to]) return;
    const now = performance.now();
    const start = Math.max(now, L.ready[m.key] || 0, m.parent ? (L.ready[m.parent] || 0) : 0);
    const travel = m.from !== m.to;
    const dur = travel ? HOP_MS : (m.end === "drop" ? 520 : 320);
    L.ready[m.key] = start + dur;
    const p = { m, start, dur, travel, el: null, curve: travel ? C.curve(L.geo.nodes[m.from], L.geo.nodes[m.to]) : null, hot: false };
    if (L.particles.length >= MAX_DOTS) {
      // Too busy: no dot, the node still answers when it would have arrived.
      setTimeout(() => arrive(p), Math.max(0, start + dur - now));
      return;
    }
    L.particles.push(p);
    if (!L.raf) L.raf = requestAnimationFrame(tick);
  }

  const SVGNS = "http://www.w3.org/2000/svg";
  function makeDot(p) {
    const g = document.createElementNS(SVGNS, "g");
    g.setAttribute("class", `wch-dotp tone-${p.m.tone}${p.m.end === "drop" && !p.travel ? " is-drop" : ""}`);
    const halo = document.createElementNS(SVGNS, "circle");
    halo.setAttribute("r", "9"); halo.setAttribute("class", "halo");
    const core = document.createElementNS(SVGNS, "circle");
    core.setAttribute("r", "4"); core.setAttribute("class", "core");
    g.appendChild(halo); g.appendChild(core);
    $("wch-dots").appendChild(g);
    return g;
  }

  function tick(t) {
    L.raf = 0;
    if (motionOff()) { clearDots(); paintCounters(); return; }
    const keep = [];
    for (const p of L.particles) {
      if (t < p.start) { keep.push(p); continue; }
      if (!p.el) { p.el = makeDot(p); if (p.travel) heat(edgeKey(p.m)); }
      const k = Math.min(1, (t - p.start) / p.dur);
      let x, y, o = 1, s = 1;
      if (p.travel) {
        const pt = C.pointAt(p.curve, C.ease(k));
        x = pt.x; y = pt.y;
        o = k < 0.12 ? k / 0.12 : 1;
      } else {
        const n = L.geo.nodes[p.m.to];
        x = n.x; y = n.y;
        if (p.m.end === "drop") { y += 14 * k; o = 1 - k; s = 1 - 0.4 * k; }
        else { o = 1 - k; s = 1 + 0.8 * k; }
      }
      p.el.setAttribute("transform", `translate(${x.toFixed(1)} ${y.toFixed(1)}) scale(${s.toFixed(2)})`);
      p.el.style.opacity = o.toFixed(2);
      if (k >= 1) { p.el.remove(); arrive(p); } else keep.push(p);
    }
    L.particles = keep;
    if (keep.length) L.raf = requestAnimationFrame(tick);
  }

  const edgeKey = (m) => C.edgeOf(m.from, m.to);
  function heat(edge) {
    if (!edge) return;
    const el = $("wch-hot").querySelector(`[data-edge="${CSS.escape(edge)}"]`);
    if (!el) return;
    el.classList.remove("on");
    // Two frames later the class comes back, which restarts the fade.
    requestAnimationFrame(() => requestAnimationFrame(() => el.classList.add("on")));
  }

  /** A dot reached its node: the node's ring answers (a fire glows), the counters roll. */
  function arrive(p) {
    const end = p.m.end;
    if (end === "glow" || end === "land" || end === "pulse" || (end === "pass" && p.m.to !== "filter")) pulse(p.m.to, end === "glow" ? "is-glow" : "");
    paintCounters();
  }
  function pulse(nodeId, extra) {
    if (motionOff()) return;
    const node = $("wch-nodes").querySelector(`[data-node="${CSS.escape(nodeId)}"]`);
    if (!node) return;
    const ring = node.querySelector(".wch-ring");
    if (!ring) return;
    ring.className = "wch-ring";
    requestAnimationFrame(() => requestAnimationFrame(() => { ring.className = `wch-ring on ${extra || ""}`.trim(); }));
  }

  function clearDots() {
    if (L.raf) { cancelAnimationFrame(L.raf); L.raf = 0; }
    for (const p of L.particles) if (p.el) p.el.remove();
    L.particles = [];
    L.ready = {};
    const dots = $("wch-dots");
    if (dots) dots.innerHTML = "";
  }

  // ---------- the feed ----------

  function feedTime(at) {
    const d = C.parseWhen(at);
    return d ? `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}` : "";
  }
  function paintFeed(initial) {
    const list = $("wch-feed");
    if (!list || !L.state || S.view !== "live") return;
    const entries = L.state.feed.map((e) => ({ e, w: C.feedWords(e) })).filter((x) => L.feed === "all" || !x.w.quiet);
    if (!entries.length) {
      list.innerHTML = `<li class="wch-feed-empty">${L.feed === "all" ? "Waiting for the next event…" : "Nothing matched yet."}</li>`;
      return;
    }
    list.innerHTML = entries.map(({ e, w }) => {
      const fresh = !initial && !L.feedDrawn.has(e.key) && !A.motion.reduced();
      return `
        <li class="wch-f hue-${w.tone}${w.quiet ? " is-quiet" : ""}${fresh ? " dn-new" : ""}">
          <span class="wch-f-ico">${icon(e.icon)}</span>
          <div class="wch-f-text">
            <div class="wch-f-head"><span class="wch-f-sum" dir="auto">${esc(w.head)}</span><span class="wch-f-time">${esc(feedTime(e.at))}</span></div>
            ${w.steps.length ? `<div class="wch-f-steps" dir="auto">${w.steps.map((s) => `<span>→ ${esc(s)}</span>`).join(" ")}</div>` : ""}
          </div>
        </li>`;
    }).join("");
    for (const { e } of entries) L.feedDrawn.add(e.key);
    A.icons();
  }

  // =====================================================================================================
  // views and wiring
  // =====================================================================================================

  function setView(v) {
    S.view = v === "live" ? "live" : "list";
    A.store.set("dana_watches_view", S.view);
    $("wch-list-view").classList.toggle("hidden", S.view !== "list");
    $("wch-live-view").classList.toggle("hidden", S.view !== "live");
    for (const b of root.querySelectorAll(".wch-views [data-view]")) b.setAttribute("aria-pressed", String(b.dataset.view === S.view));
    if (S.view === "live") { startLive(); requestAnimationFrame(() => layoutStage(true)); }
    else stopLive();
  }

  function wire() {
    root.addEventListener("click", (ev) => {
      const t = ev.target;
      let n;
      if ((n = t.closest("[data-view]"))) { setView(n.dataset.view); return; }
      if ((n = t.closest("[data-undo]"))) { undo(n.dataset.undo); return; }
      if ((n = t.closest("[data-example]"))) { const ta = $("wch-new-text"); ta.value = n.dataset.example; autosize(ta); renderNewError(); ta.focus(); return; }
      if ((n = t.closest("[data-feed]"))) {
        L.feed = n.dataset.feed;
        root.querySelectorAll("[data-feed]").forEach((b) => { b.classList.toggle("active", b === n); b.setAttribute("aria-pressed", String(b === n)); });
        paintFeed(true);
        return;
      }
      if ((n = t.closest("[data-toggle]"))) {
        const w = watchOf(n.dataset.toggle);
        if (w) {
          const on = w.status !== "active";
          n.setAttribute("aria-checked", String(on));   // the switch moves at once; the answer confirms it
          setStatus(w.id, on ? "active" : "paused");
        }
        return;
      }
      if ((n = t.closest("[data-offer-menu]"))) { offerMenu(n); return; }
      if ((n = t.closest("[data-open]"))) { if (n.dataset.open !== S.selected) select(n.dataset.open); else if (narrow()) $("wch-list-view").classList.add("detail-open"); return; }
      if ((n = t.closest("[data-set]"))) {
        const path = n.dataset.set, p = path.split(".");
        S.draft = p.length === 1 ? C.setSpec(S.draft, path, n.dataset.value) : C.setAction(S.draft, p[0], +p[1], p[2], n.dataset.value);
        edited({ rerender: true });
        return;
      }
      if (!(n = t.closest("[data-act]"))) return;
      const act = n.dataset.act, i = n.dataset.i, j = +n.dataset.j;
      switch (act) {
        case "close": $("wch-list-view").classList.remove("detail-open"); break;
        case "close-suggest": S.suggest = null; $("wch-list-view").classList.remove("detail-open"); renderDetail(); break;
        case "turn-on": turnOn(n.dataset.id); break;
        case "toggle": { const w = watchOf(S.selected); if (w) setStatus(w.id, w.status === "active" ? "paused" : "active"); break; }
        case "more": detailMenu(n); break;
        case "standing": if (S.selected) setStanding(S.selected, n.dataset.standing, Boolean(n.dataset.on)); break;
        case "auto-narrow": { const w = watchOf(S.selected); if (w) setAutoNarrow(w.id, !C.noiseWords(w).auto); break; }
        case "add-trig": addTriggerMenu(n); break;
        case "rm-trig": setDraft(C.removeTrigger(S.draft, +i)); break;
        case "add-cond": setDraft(C.addCondition(S.draft, +i, S.catalog)); break;
        case "rm-cond": setDraft(C.removeCondition(S.draft, +i, j)); break;
        case "rm-kw": setDraft(C.removeKeyword(S.draft, +i, j)); break;
        case "add-act": setDraft(C.addAction(S.draft, n.dataset.list, "notify")); break;
        case "rm-act": setDraft(C.removeAction(S.draft, n.dataset.list, +i)); break;
        case "samples": {
          const tid = n.dataset.tid;
          if (S.openSamples.has(tid)) S.openSamples.delete(tid); else S.openSamples.add(tid);
          paintLoads();
          break;
        }
        case "run": A.openSession(n.dataset.session); break;
        case "missed-all": S.missedAll = true; renderTrace(); break;
        case "edit-toggle": S.editOpen = !S.editOpen; renderDetail(); if (S.editOpen) scheduleDry(); break;
        case "delete": if (S.selected) remove(S.selected); break;
        case "fresh-on": if (S.selected) setStatus(S.selected, "active"); break;
        case "fresh-drop": if (S.selected) { const id = S.selected; S.fresh = null; S.freshDry = null; remove(id); } break;
        case "save": save(); break;
        case "discard": discard(); break;
        default: break;
      }
    });

    root.addEventListener("input", (ev) => {
      const el = ev.target;
      if (el.id === "wch-q") { S.q = el.value; renderList(); return; }
      if (el.id === "wch-new-text") { autosize(el); S.createError = ""; renderNewError(); return; }
      if (!el.dataset.path || !S.draft || el.tagName === "SELECT") return;
      S.draft = applyField(el);
      edited();
    });
    root.addEventListener("change", (ev) => {
      const el = ev.target;
      if (!el.dataset.path || !S.draft) return;
      S.draft = applyField(el);
      // A select can change the card's shape (an op with a second value, another event type's fields).
      edited({ rerender: el.tagName === "SELECT" || el.type === "number" });
    });
    root.addEventListener("keydown", (ev) => {
      const el = ev.target;
      if (el.id === "wch-new-text" && ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); createFromWords(el.value); return; }
      if (el.dataset && el.dataset.kw !== undefined) {
        if ((ev.key === "Enter" || ev.key === ",") && el.value.trim()) {
          ev.preventDefault();
          const i = +el.dataset.kw;
          setDraft(C.addKeyword(S.draft, i, el.value));
          const again = $("wch-detail").querySelector(`[data-kw="${CSS.escape(el.dataset.kw)}"]`);
          if (again) again.focus();
        } else if (ev.key === "Backspace" && !el.value) {
          const i = +el.dataset.kw;
          const list = (S.draft.triggers[i] || {}).keywords || [];
          if (list.length) {
            setDraft(C.removeKeyword(S.draft, i, list.length - 1));
            const again = $("wch-detail").querySelector(`[data-kw="${CSS.escape(el.dataset.kw)}"]`);
            if (again) again.focus();
          }
        }
        return;
      }
      if ((ev.metaKey || ev.ctrlKey) && ev.key === "s" && S.draft && dirty()) { ev.preventDefault(); save(); }
    });
    root.addEventListener("submit", (ev) => {
      ev.preventDefault();
      if (ev.target.id === "wch-new") createFromWords($("wch-new-text").value);
      else if (ev.target.dataset.form === "change") changeInWords();
    });

    document.addEventListener("visibilitychange", () => {
      if (S.view !== "live") return;
      if (document.hidden) stopLive();
      else if (A.visible()) startLive();
    });
    if (window.ResizeObserver) {
      L.ro = new ResizeObserver(() => { if (S.view === "live") layoutStage(false); });
      L.ro.observe($("wch-stage"));
    }
  }

  Dana.panel({
    scripts: ["watches-core.js"],
    opens: ["watch"],
    start(api) { A = api; C = window.DanaWatchesCore; },
    async mount(el, _api, arg) {
      if (!root) {
        root = el;
        el.innerHTML = TEMPLATE;
        wire();
        renderList();
        await loadCatalog();
      }
      const from = arg && typeof arg === "object" && arg.watch_this ? arg.watch_this : null;
      const wantLive = arg === "live";
      setView(wantLive ? "live" : (arg ? "list" : (A.store.get("dana_watches_view", "list") === "live" ? "live" : "list")));
      const first = !S.loaded;
      await Promise.all([loadList(), loadOffers()]);
      renderList();
      if (first) A.motion.arrive($("wch-list"));
      if (from) watchThis({ event_type: String(from.event_type || ""), id: String(from.id || ""), label: String(from.label || "") });
      else if (typeof arg === "string" && arg !== "live" && watchOf(arg)) select(arg, { force: true });
      else if (!S.selected) renderDetail();
    },
    unmount() { stopLive(); },
  });
})();
