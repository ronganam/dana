/* Browser — the browser add-on's page (Dana.panel, static/dana.js; docs/browser.md, "Clients → Web").
 *
 *   The list (wide: a column; narrow: the screen): the open sessions, the recent tasks, Profiles (Open, Rename,
 *   Delete) and the defaults (the ask mode, sites on the home network, where tasks start).
 *   The stage (wide: beside the list; narrow: its own page): the live view (JPEG frames over a WebSocket drawn on
 *   a canvas that fits the stage) with its toolbar (back, forward, reload, the address, tabs, Take over / Hand
 *   back, ⋯: Fit page to screen, Close), what the task waits on (Allow / Deny, Needs you → Continue) above it,
 *   "Ask Dana to…" under it, and the task panel (the request, its status, the ask mode, the steps, the result,
 *   Stop) beside it on a wide stage, under it otherwise.
 *
 *   GET /api/browser · PUT /api/browser/settings · POST|PATCH|DELETE /api/browser/profiles[/{id}]
 *   POST|DELETE /api/browser/sessions[/{id}] · POST /api/browser/sessions/{id}/control
 *   POST /api/browser/tasks · POST /api/browser/tasks/{id}/answer|resume|ask|stop
 *   WS   /api/browser/sessions/{id}/view: binary = JPEG frames; text = viewport / page / closed and Dana's
 *        session / task (no polling while it is open; the list alone is read every 20 s while shown)
 *
 * The pure part is browser-core.js (DanaBrowserCore; tests/test_web_browser.mjs).
 */
(() => {
  "use strict";
  let A = null;            // the page's api
  let C = null;            // DanaBrowserCore
  let root = null;         // the page's <section>
  let mounted = false;
  const S = {
    ov: null,              // the overview (C.parseOverview)
    loadError: "",
    sel: null,             // the session on the stage
    selTask: null,         // a task picked from Recent tasks (shown even when its session is closed)
    stageOpen: false,      // narrow: the stage is the screen
    shownTask: null, shownSteps: [],   // what the steps list draws (only new steps are added)
    busy: new Set(),       // actions waiting for a reply (their buttons are disabled)
    closing: null,         // the session this screen is closing (no "it closed" snackbar for it)
  };
  const V = {              // the live view
    ws: null, id: null, attempt: 0, timer: null, status: "idle", closedReason: "",
    viewport: null, frame: null, decoding: false, hasFrame: false, prompt: false, promptTimer: null,
  };
  let pollTimer = null;
  const $ = (id) => root.querySelector(`#${id}`);
  const esc = (s) => A.esc(s == null ? "" : String(s));
  const icon = (name) => `<i data-lucide="${name}" aria-hidden="true"></i>`;
  const narrow = () => window.matchMedia("(max-width: 900px)").matches;
  const coarse = () => window.matchMedia("(pointer: coarse)").matches;

  const TEMPLATE = `
    <header class="top-bar brw-top">
      <div class="ibx-titles">
        <h1 class="top-bar-title">Browser</h1>
        <span class="ibx-kicker" id="brw-kicker" aria-live="polite"></span>
      </div>
      <div class="top-bar-actions">
        <button type="button" class="btn-tonal" id="brw-new">${icon("plus")}<span>New session</span></button>
      </div>
    </header>
    <div class="ibx brw" id="brw-ibx">
      <div class="ibx-list-pane brw-list-pane">
        <div class="ibx-scroll brw-list" id="brw-list"></div>
      </div>
      <div class="ibx-detail-pane brw-stage" id="brw-stage">
        <div class="brw-stage-inner hidden" id="brw-stage-inner">
          <div class="brw-head">
            <button type="button" class="dn-back brw-back icon-btn" id="brw-back" aria-label="Back to the list" title="Back">${icon("arrow-left")}</button>
            <div class="brw-head-text">
              <span class="brw-head-title" id="brw-title" dir="auto"></span>
              <span class="brw-head-sub" id="brw-sub" dir="auto"></span>
            </div>
            <button type="button" class="btn-tonal brw-control" id="brw-control"></button>
            <button type="button" class="dn-overflow" id="brw-more" aria-haspopup="menu" aria-expanded="false" title="More" aria-label="More for this browser">${icon("more-horizontal")}</button>
          </div>
          <div class="brw-toolbar" id="brw-toolbar">
            <button type="button" class="icon-btn" data-nav="back" title="Back">${icon("arrow-left")}</button>
            <button type="button" class="icon-btn" data-nav="forward" title="Forward">${icon("arrow-right")}</button>
            <button type="button" class="icon-btn" data-nav="reload" title="Reload">${icon("rotate-cw")}</button>
            <form class="brw-address" id="brw-address-form" autocomplete="off">
              <span class="brw-address-icon" id="brw-lock" aria-hidden="true">${icon("globe")}</span>
              <input id="brw-address" type="text" inputmode="url" spellcheck="false" autocapitalize="off" aria-label="Address" placeholder="Search or type a web address">
            </form>
            <button type="button" class="btn-text brw-tabs hidden" id="brw-tabs" aria-haspopup="menu" aria-expanded="false" title="Tabs">${icon("layers")}<span id="brw-tabs-n"></span></button>
            <button type="button" class="icon-btn brw-kbd hidden" id="brw-kbd" title="Keyboard">${icon("keyboard")}</button>
          </div>
          <div id="brw-pending" class="brw-pending-wrap" aria-live="polite"></div>
          <div class="brw-main">
            <div class="brw-viewcol">
              <div class="brw-view" id="brw-view">
                <canvas id="brw-canvas" class="brw-canvas" tabindex="-1" aria-label="The browser's page"></canvas>
                <textarea id="brw-keys" class="brw-keys" aria-label="Typing goes to the page" autocomplete="off" autocapitalize="off" spellcheck="false"></textarea>
                <div class="brw-overlay hidden" id="brw-overlay"></div>
                <span class="brw-badge hidden" id="brw-badge"></span>
              </div>
              <form class="brw-askform" id="brw-askform" autocomplete="off">
                <span class="brw-askform-icon" aria-hidden="true">${icon("sparkles")}</span>
                <input id="brw-ask-text" type="text" aria-label="Ask Dana to…" placeholder="Ask Dana to…">
                <button type="submit" class="dn-pill solid small" id="brw-ask-go">Start</button>
              </form>
            </div>
            <aside class="brw-task" id="brw-task" aria-label="The task"></aside>
          </div>
        </div>
        <div class="brw-stage-empty" id="brw-stage-empty"></div>
      </div>
    </div>
    <div class="ibx-modal hidden" id="brw-modal"></div>`;

  // =====================================================================================================
  // data
  // =====================================================================================================

  const sessions = () => (S.ov ? S.ov.sessions : []);
  const tasks = () => (S.ov ? S.ov.tasks : []);
  const session = (id) => sessions().find((s) => s.id === id) || null;
  const task = (id) => tasks().find((t) => t.id === id) || null;
  const current = () => session(S.sel);
  /** The task the stage shows: the one picked from Recent tasks while it belongs here, else the session's. */
  function stageTask() {
    const picked = S.selTask ? task(S.selTask) : null;
    const s = current();
    if (picked && (!s || picked.session_id === s.id) && !(s && s.task_id && s.task_id !== picked.id)) return picked;
    return s ? C.taskOfSession(s, tasks()) : picked;
  }
  const userHas = () => { const s = current(); return Boolean(s && s.control === "user"); };

  async function load() {
    const r = await A.json("GET", "/api/browser");
    if (r.status === 200) {
      const ov = C.parseOverview(r.body);
      if (ov) { merge(ov); S.loadError = ""; }
    } else if (!S.ov) {
      S.loadError = r.status === 403 ? "The browser isn't connected for you." : r.status === 0 ? "No connection to Dana." : "Couldn't load the browser.";
    }
    renderAll();
  }

  /** A fresh overview in; the live view's session and task keep what its socket said (they are newer). */
  function merge(ov) {
    const live = V.ws && V.ws.readyState === 1 ? V.id : null;
    if (S.ov && live) {
      const mine = session(live);
      const fresh = ov.sessions.find((s) => s.id === live);
      if (mine && fresh) ov.sessions[ov.sessions.indexOf(fresh)] = mine;
      const t = mine && mine.task_id ? task(mine.task_id) : null;
      if (t) { const i = ov.tasks.findIndex((x) => x.id === t.id); if (i >= 0) ov.tasks[i] = t; else ov.tasks.unshift(t); }
    }
    S.ov = ov;
    if (S.sel && !session(S.sel) && !(live === S.sel)) onSessionGone(S.sel, "");
    A.badge(C.listView(ov).waiting);
  }

  function upsertSession(s) {
    if (!S.ov || !C.validSession(s)) return;
    const i = S.ov.sessions.findIndex((x) => x.id === s.id);
    if (i >= 0) S.ov.sessions[i] = s; else S.ov.sessions.push(s);
    const p = S.ov.profiles.find((x) => s.profile && x.id === s.profile.id);
    if (p) p.open = true;
  }
  function upsertTask(t) {
    if (!S.ov || !C.validTask(t)) return;
    const i = S.ov.tasks.findIndex((x) => x.id === t.id);
    if (i >= 0) S.ov.tasks[i] = t; else S.ov.tasks.unshift(t);
    A.badge(C.listView(S.ov).waiting);
  }
  /** A reply's {session} / {task} folded in, then everything drawn from it. */
  function apply(body) {
    if (body && body.session) upsertSession(body.session);
    if (body && body.task) upsertTask(body.task);
    if (body && body.settings && C.validSettings(body.settings) && S.ov) S.ov.settings = body.settings;
    if (body && body.profile && C.validProfile(body.profile) && S.ov) {
      const i = S.ov.profiles.findIndex((p) => p.id === body.profile.id);
      if (i >= 0) S.ov.profiles[i] = body.profile; else S.ov.profiles.push(body.profile);
    }
    renderAll();
  }

  /** Runs one request for the button `key` (disabled meanwhile); a failure is a snackbar with the server's words. */
  async function act(key, path, opts) {
    if (S.busy.has(key)) return null;
    S.busy.add(key);
    renderBusy();
    try {
      const body = await A.call(path, opts);
      apply(body);
      return body || {};
    } catch (e) {
      if (e.status === 409 && e.body && e.body.error === "not_waiting") { A.toast("That was already answered."); load(); }
      else A.toast(e.message || "Something went wrong.");
      return null;
    } finally {
      S.busy.delete(key);
      renderBusy();
    }
  }

  // =====================================================================================================
  // the list
  // =====================================================================================================

  function renderAll() {
    if (!root) return;
    renderKicker();
    renderList();
    renderStage();
    A.icons();
  }

  function renderKicker() { $("brw-kicker").textContent = S.ov ? C.kicker(S.ov) : ""; }

  function renderList() {
    const el = $("brw-list");
    if (!S.ov) {
      el.dataset.html = "";
      el.innerHTML = S.loadError ? `<div class="dn-empty brw-pad">${esc(S.loadError)}</div>`
        : `<div class="brw-pad"><div class="brw-skel dn-shimmer"></div><div class="brw-skel dn-shimmer"></div></div>`;
      return;
    }
    const lv = C.listView(S.ov);
    const now = new Date();
    const showing = S.stageOpen || !narrow() ? S.sel : null;
    const sec = (title, meta, body) => `<section class="dn-section"><div class="dn-section-head"><h2 class="dn-section-title">${title}</h2>${meta}</div>${body}</section>`;
    let html = "";
    html += sec("Open", lv.waiting ? `<span class="dn-section-meta warm">${lv.waiting} need${lv.waiting === 1 ? "s" : ""} you</span>` : "",
      lv.sessions.length
        ? `<div class="dn-group">${lv.sessions.map((r) => C.sessionRowHtml(r.session, r.task, r.session.id === showing)).join("")}</div>`
        : `<p class="dn-empty brw-empty-line">No browser is open. Start one with New session, or ask Dana to look something up.</p>`);
    const recent = lv.tasks.slice(0, 12);
    if (recent.length) html += sec("Recent tasks", "", `<div class="dn-group">${recent.map((t) => C.taskRowHtml(t, now)).join("")}</div>`);
    html += renderProfiles(now);
    html += renderDefaults();
    // Drawn again only when something in it changed (a poll must not close an open select or move the focus).
    if (el.dataset.html === html) return;
    el.dataset.html = html;
    el.innerHTML = `<div class="brw-list-body">${html}</div>`;
    A.icons();
  }

  function renderProfiles(now) {
    const rows = S.ov.profiles.map((p) => C.profileRowHtml(p, now)).join("");
    return `<section class="dn-section"><div class="dn-section-head"><h2 class="dn-section-title">Profiles</h2>`
      + `<button type="button" class="btn-text brw-add" id="brw-profile-add">${icon("plus")}<span>Add</span></button></div>`
      + (rows ? `<div class="dn-group">${rows}</div>` : `<p class="dn-empty brw-empty-line">A profile keeps its sign-ins and cookies, like your own browser. Add one to stay signed in to sites.</p>`)
      + `</section>`;
  }

  function renderDefaults() {
    const st = S.ov.settings;
    const opts = [`<option value=""${st.default_session === "" ? " selected" : ""}>The first profile</option>`]
      .concat(S.ov.profiles.map((p) => `<option value="${esc(p.id)}"${st.default_session === p.id ? " selected" : ""}>${esc(p.name)}</option>`))
      .concat([`<option value="fresh"${st.default_session === "fresh" ? " selected" : ""}>A sandbox (nothing kept)</option>`]);
    return `<section class="dn-section"><div class="dn-section-head"><h2 class="dn-section-title">Defaults</h2></div>`
      + `<div class="dn-group">`
      + `<div class="dn-item brw-setting brw-setting-col"><span class="dn-item-text"><span class="dn-item-title">When Dana asks first</span>`
      + `<span class="dn-item-sub brw-wrap">${esc(C.ASK_MODES.find((m) => m.key === st.ask).hint)}</span></span>${C.askSwitchHtml(st.ask, "data-default-ask")}</div>`
      + `<div class="dn-item brw-setting"><span class="dn-item-text"><span class="dn-item-title">Sites on your home network</span>`
      + `<span class="dn-item-sub brw-wrap">Let the browser open addresses on your own network, like a router's page</span></span>`
      + `<button type="button" class="brw-switch" role="switch" aria-checked="${st.lan}" id="brw-lan" aria-label="Sites on your home network"><span class="brw-switch-track" aria-hidden="true"><span class="brw-switch-thumb"></span></span></button></div>`
      + `<label class="dn-item brw-setting"><span class="dn-item-text"><span class="dn-item-title">Tasks start in</span>`
      + `<span class="dn-item-sub brw-wrap">When you don't say which browser</span></span>`
      + `<select class="dn-input brw-select" id="brw-default-session">${opts.join("")}</select></label>`
      + `</div></section>`;
  }

  // =====================================================================================================
  // the stage
  // =====================================================================================================

  function setStageOpen(open) {
    S.stageOpen = open;
    $("brw-ibx").classList.toggle("detail-open", open);
  }

  /** Shows a session on the stage (null: none); its live view connects. */
  function select(id, opts) {
    const o = opts || {};
    if (S.sel !== id) {
      S.sel = id;
      S.shownTask = null; S.shownSteps = [];
      disconnect();
      clearCanvas();
      if (id) connect(id);
    }
    if (!o.keepTask) S.selTask = null;
    setStageOpen(Boolean(id || S.selTask) && (o.open !== false));
    renderAll();
  }

  function renderStage() {
    const inner = $("brw-stage-inner");
    const empty = $("brw-stage-empty");
    const s = current();
    const t = stageTask();
    if (!s && !t) {
      inner.classList.add("hidden");
      empty.classList.remove("hidden");
      empty.innerHTML = S.ov
        ? `<div class="ibx-empty"><span>${sessions().length ? "Pick a browser to watch or use it." : "No browser is open."}</span>`
          + `<button type="button" class="btn-tonal" data-act="new">${icon("plus")}<span>New session</span></button></div>`
        : "";
      return;
    }
    empty.classList.add("hidden");
    inner.classList.remove("hidden");
    inner.classList.toggle("brw-closed", !s);
    $("brw-title").textContent = s ? C.sessionName(s) : "This browser is closed";
    $("brw-sub").textContent = C.stageLine(s);
    const ctl = $("brw-control");
    ctl.classList.toggle("hidden", !s);
    if (s) {
      const mine = s.control === "user";
      ctl.innerHTML = mine ? `${icon("bot")}<span>Hand back</span>` : `${icon("hand")}<span>Take over</span>`;
      ctl.title = mine ? "Let Dana use this browser again" : "Use this browser yourself; Dana pauses";
      // With no task here, there is nothing to hand back to: the browser is simply yours.
      const tk = C.taskOfSession(s, tasks());
      ctl.classList.toggle("hidden", mine && !(tk && C.isActive(tk)));
    }
    $("brw-more").classList.toggle("hidden", !s);
    renderToolbar();
    renderPending();
    renderOverlay();
    renderAskField();
    renderTask();
    renderBusy();
  }

  function renderToolbar() {
    const s = current();
    const bar = $("brw-toolbar");
    bar.classList.toggle("hidden", !s);
    if (!s) return;
    const mine = s.control === "user";
    const why = mine ? "" : "Take over to use the browser";
    bar.querySelectorAll("[data-nav]").forEach((b) => {
      b.disabled = !mine;
      b.title = mine ? { back: "Back", forward: "Forward", reload: "Reload" }[b.dataset.nav] : why;
    });
    const input = $("brw-address");
    input.readOnly = !mine;
    if (document.activeElement !== input) input.value = s.page.url === "about:blank" ? "" : s.page.url;
    $("brw-lock").innerHTML = icon(/^https:/.test(s.page.url) ? "lock" : "globe");
    $("brw-address-form").classList.toggle("loading", s.page.loading);
    const tabs = s.page.tabs || [];
    $("brw-tabs").classList.toggle("hidden", tabs.length < 2);
    $("brw-tabs-n").textContent = `${tabs.length} tabs`;
    $("brw-tabs").disabled = !mine;
    $("brw-kbd").classList.toggle("hidden", !(mine && coarse()));
  }

  function renderPending() {
    const el = $("brw-pending");
    // A question is answered while its browser is open (a closed one's task is stopped by the server).
    const html = current() ? C.pendingHtml(stageTask(), current()) : "";
    if (el.dataset.html !== html) { el.dataset.html = html; el.innerHTML = html; A.icons(); }
  }

  function renderAskField() {
    const s = current();
    const form = $("brw-askform");
    const f = s ? C.askField(s, C.taskOfSession(s, tasks())) : { enabled: true, placeholder: "Ask Dana to… (in a new browser)", label: "Start" };
    const input = $("brw-ask-text");
    input.disabled = !f.enabled;
    input.placeholder = f.placeholder;
    input.setAttribute("aria-label", f.placeholder);
    $("brw-ask-go").textContent = f.label;
    form.classList.toggle("disabled", !f.enabled);
  }

  function renderTask() {
    const el = $("brw-task");
    const t = stageTask();
    const s = current();
    if (!t) {
      el.innerHTML = `<div class="brw-task-none"><p class="dn-support">${s && s.control === "user"
        ? "This browser is yours. Use it, or ask Dana below to do something in it."
        : "Nothing is running here. Ask Dana below to do something in this browser."}</p></div>`;
      S.shownTask = null; S.shownSteps = [];
      return;
    }
    const w = C.statusWords(t);
    const now = new Date();
    if (S.shownTask !== t.id || !$("brw-steps")) {
      el.innerHTML = `<div class="brw-task-head">`
        + `<span class="brw-status brw-tone-${w.tone}" id="brw-status"></span>`
        + `<time class="brw-task-time" id="brw-task-time"></time></div>`
        + `<p class="brw-task-text" dir="auto" id="brw-task-text"></p>`
        + `<div class="brw-task-ask" id="brw-task-ask"></div>`
        + `<div class="brw-result hidden" id="brw-result" dir="auto"></div>`
        + `<div class="brw-steps-head"><h3 class="brw-steps-title">Steps</h3><span class="dn-section-meta" id="brw-steps-n"></span></div>`
        + `<ol class="brw-steps" id="brw-steps"></ol>`
        + `<div class="brw-task-acts" id="brw-task-acts"></div>`;
      S.shownTask = t.id; S.shownSteps = [];
    }
    const status = $("brw-status");
    status.className = `brw-status brw-tone-${w.tone}`;
    status.innerHTML = `${w.active && t.status === "running" ? `<span class="tool-spinner" aria-hidden="true"></span>` : icon(w.icon)}<span>${esc(w.label)}</span>`;
    const time = $("brw-task-time");
    time.dateTime = t.updated_at;
    time.textContent = C.when(t.updated_at, now);
    A.text($("brw-task-text"), t.text);
    const ask = $("brw-task-ask");
    const askHtml = w.active ? C.askSwitchHtml(t.ask) : "";
    if (ask.dataset.html !== askHtml) { ask.dataset.html = askHtml; ask.innerHTML = askHtml; }
    const res = $("brw-result");
    res.classList.toggle("hidden", !t.result);
    res.classList.toggle("failed", t.status === "failed");
    if (t.result && res.textContent !== t.result) res.textContent = t.result;
    // The steps: only new ones are added, the list keeps its scroll unless it was at the bottom.
    const list = $("brw-steps");
    const d = C.diffSteps(S.shownSteps, t.steps);
    const atBottom = nearBottom();
    if (d.reset) list.innerHTML = t.steps.map((st) => C.stepHtml(st, now)).join("");
    else if (d.append.length) {
      for (let i = 0; i < (d.dropped || 0) && list.firstElementChild; i++) list.firstElementChild.remove();
      list.insertAdjacentHTML("beforeend", d.append.map((st) => C.stepHtml(st, now)).join(""));
    }
    S.shownSteps = t.steps.slice();
    $("brw-steps-n").textContent = t.steps.length ? String(t.steps.length) : "";
    if (!t.steps.length) list.innerHTML = `<li class="brw-step none">No steps yet.</li>`;
    const acts = $("brw-task-acts");
    const actsHtml = w.active ? `<button type="button" class="btn-ghost-danger" data-act="stop">${icon("square")}<span>Stop</span></button>` : "";
    if (acts.dataset.html !== actsHtml) { acts.dataset.html = actsHtml; acts.innerHTML = actsHtml; }
    A.icons();
    if (d.reset || (d.append.length && atBottom)) scrollSteps();
  }

  /** The steps scroll: the task panel beside the view, else the stage. */
  const stepsScroller = () => (getComputedStyle($("brw-task")).overflowY === "auto" ? $("brw-task") : null);
  function nearBottom() {
    const sc = stepsScroller();
    return !sc || sc.scrollHeight - sc.scrollTop - sc.clientHeight < 80;
  }
  function scrollSteps() { const sc = stepsScroller(); if (sc) sc.scrollTop = sc.scrollHeight; }

  function renderBusy() {
    if (!root) return;
    root.querySelectorAll("[data-answer]").forEach((b) => { b.disabled = S.busy.has("answer"); });
    root.querySelectorAll('[data-act="resume"]').forEach((b) => { b.disabled = S.busy.has("resume"); });
    root.querySelectorAll('[data-act="stop"]').forEach((b) => { b.disabled = S.busy.has("stop"); });
    root.querySelectorAll('[data-act="take"]').forEach((b) => { b.disabled = S.busy.has("control"); });
    const ctl = $("brw-control");
    if (ctl) ctl.disabled = S.busy.has("control");
    const go = $("brw-ask-go");
    if (go) go.disabled = S.busy.has("start") || $("brw-ask-text").disabled;
  }

  /** The words over the view: connecting, reconnecting (over the last frame), closed, or "Take over" after a
   *  click while Dana has control. */
  function renderOverlay() {
    const o = $("brw-overlay");
    const badge = $("brw-badge");
    const s = current();
    let html = "";
    if (!s) {
      html = `<div class="brw-overlay-card"><span>${esc(V.closedReason || "This browser is closed.")}</span></div>`;
    } else if (V.status === "closed") {
      html = `<div class="brw-overlay-card"><span>${esc(V.closedReason || "This browser closed.")}</span></div>`;
    } else if (!V.hasFrame) {
      html = `<div class="brw-overlay-card quiet"><span class="tool-spinner" aria-hidden="true"></span><span>${V.status === "reconnecting" ? "Reconnecting…" : "Connecting…"}</span></div>`;
    } else if (V.prompt && s.control !== "user") {
      // (a click on the dimmed view around the card puts it away)
      html = `<div class="brw-overlay-card"><span>Dana is using this browser.</span>`
        + `<button type="button" class="btn-primary" data-act="take">${icon("hand")}<span>Take over</span></button></div>`;
    }
    o.classList.toggle("hidden", !html);
    o.classList.toggle("dim", Boolean(html) && V.hasFrame);
    if (o.dataset.html !== html) { o.dataset.html = html; o.innerHTML = html; A.icons(); }
    // Over the last frame while the socket comes back; who drives is in the stage's line under its name.
    const b = s && V.hasFrame && V.status === "reconnecting" ? "Reconnecting…" : "";
    badge.classList.toggle("hidden", !b);
    badge.textContent = b;
    $("brw-view").classList.toggle("mine", Boolean(s && s.control === "user"));
    $("brw-view").classList.toggle("hidden", !s && !V.hasFrame);
  }

  // =====================================================================================================
  // the live view
  // =====================================================================================================

  function viewUrl(id) {
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    return `${proto}//${location.host}/api/browser/sessions/${encodeURIComponent(id)}/view`;
  }

  function connect(id) {
    clearTimeout(V.timer);
    V.id = id;
    V.closedReason = "";
    if (V.status !== "reconnecting") V.status = "connecting";
    let ws;
    try { ws = new WebSocket(viewUrl(id)); } catch (_) { reconnectLater(id); return; }
    ws.binaryType = "arraybuffer";
    V.ws = ws;
    ws.onopen = () => { if (V.ws !== ws) return; V.attempt = 0; V.status = "live"; renderOverlay(); };
    ws.onmessage = (ev) => {
      if (V.ws !== ws) return;
      if (typeof ev.data === "string") onText(ev.data);
      else onFrame(ev.data);
    };
    ws.onclose = () => {
      if (V.ws !== ws) return;
      V.ws = null;
      if (V.status === "closed" || !mounted || S.sel !== id) return;
      reconnectLater(id);
    };
  }

  function reconnectLater(id) {
    V.status = "reconnecting";
    renderOverlay();
    clearTimeout(V.timer);
    const wait = C.backoff(V.attempt++);
    V.timer = setTimeout(async () => {
      if (!mounted || S.sel !== id || document.hidden) return;
      // After a couple of failures, ask whether the session is still there before trying again.
      if (V.attempt >= 2) {
        await load();
        if (S.sel !== id || !session(id)) return;
      }
      connect(id);
    }, wait);
  }

  function disconnect() {
    clearTimeout(V.timer);
    clearTimeout(V.promptTimer);
    const ws = V.ws;
    V.ws = null; V.id = null; V.status = "idle"; V.attempt = 0; V.prompt = false;
    if (ws) { try { ws.close(); } catch (_) { /* ignore */ } }
  }

  function onText(data) {
    const m = C.parseViewMessage(data);
    if (!m) return;
    const s = current();
    if (m.type === "viewport") { V.viewport = { width: m.width, height: m.height }; layoutCanvas(); }
    else if (m.type === "page") {
      if (s) { s.page = m.page; renderToolbar(); $("brw-sub").textContent = C.stageLine(s); renderListSoon(); }
    } else if (m.type === "session") {
      const was = s && s.task_id;
      upsertSession(m.session);
      if (m.session.id === S.sel && m.session.task_id && m.session.task_id !== was) S.selTask = null;
      renderAll();
    } else if (m.type === "task") {
      upsertTask(m.task);
      renderKicker(); renderListSoon(); renderPending(); renderTask(); renderAskField(); renderBusy();
      const cur = current();
      if (cur) { const tk = C.taskOfSession(cur, tasks()); $("brw-control").classList.toggle("hidden", cur.control === "user" && !(tk && C.isActive(tk))); }
    } else if (m.type === "closed") {
      onSessionGone(S.sel, m.reason);
    }
  }

  /** The session ended (closed here, elsewhere, or idle): the stage says so and the list forgets it. */
  function onSessionGone(id, reason) {
    if (!id) return;
    if (S.sel === id) {
      V.status = "closed";
      V.closedReason = reason ? `This browser closed: ${reason}.`.replace(/\.\.$/, ".") : "This browser closed.";
      const t = C.taskOfSession(session(id), tasks());
      disconnect();
      V.status = "closed";
      if (S.ov) S.ov.sessions = S.ov.sessions.filter((s) => s.id !== id);
      S.sel = null;
      S.selTask = t ? t.id : null;
      if (!S.selTask) {
        clearCanvas();
        setStageOpen(false);
        if (S.closing !== id) A.toast(V.closedReason);
      }
      renderAll();
      load();
    }
  }

  let listTimer = null;
  function renderListSoon() { clearTimeout(listTimer); listTimer = setTimeout(() => { renderKicker(); renderList(); }, 150); }

  /** A JPEG frame: drawn when the one before is decoded (always the newest; the ones between are dropped). */
  function onFrame(buf) {
    V.frame = buf;
    if (!V.decoding) drawLoop();
  }
  async function drawLoop() {
    V.decoding = true;
    try {
      while (V.frame) {
        const buf = V.frame;
        V.frame = null;
        let bmp;
        try { bmp = await createImageBitmap(new Blob([buf], { type: "image/jpeg" })); } catch (_) { continue; }
        const c = $("brw-canvas");
        if (!c || !V.id) { bmp.close?.(); break; }
        if (c.width !== bmp.width || c.height !== bmp.height) { c.width = bmp.width; c.height = bmp.height; layoutCanvas(); }
        c.getContext("2d").drawImage(bmp, 0, 0);
        bmp.close?.();
        if (!V.hasFrame) { V.hasFrame = true; renderOverlay(); }
      }
    } finally { V.decoding = false; }
  }

  function clearCanvas() {
    V.hasFrame = false; V.frame = null; V.viewport = null;
    const c = root && $("brw-canvas");
    if (c) { c.width = 0; c.height = 0; c.style.width = "0px"; c.style.height = "0px"; }
  }

  /** The page's size in CSS pixels: the viewport message, else the session's, else the frame's. */
  function pageSize() {
    const s = current();
    const c = $("brw-canvas");
    return V.viewport || (s && s.viewport) || (c && c.width ? { width: c.width, height: c.height } : { width: 1280, height: 800 });
  }

  /** Sizes the canvas to fit the view box, keeping the page's aspect ratio. */
  function layoutCanvas() {
    if (!root) return;
    const view = $("brw-view");
    const p = pageSize();
    view.style.setProperty("--brw-ar", `${p.width} / ${p.height}`);
    const c = $("brw-canvas");
    const box = view.getBoundingClientRect();
    const f = C.fit(box.width, box.height, p.width, p.height);
    c.style.width = `${f.width}px`;
    c.style.height = `${f.height}px`;
  }

  // ---------- input ----------

  function send(msg) {
    if (!V.ws || V.ws.readyState !== 1 || !userHas() || !C.validInput(msg)) return false;
    V.ws.send(JSON.stringify(msg));
    return true;
  }

  const pointAt = (e) => C.mapPoint(e.clientX, e.clientY, $("brw-canvas").getBoundingClientRect(), pageSize());

  function showTakeoverPrompt() {
    V.prompt = true;
    renderOverlay();
    clearTimeout(V.promptTimer);
    V.promptTimer = setTimeout(() => { V.prompt = false; renderOverlay(); }, 5000);
  }

  function focusKeys() { const k = $("brw-keys"); if (document.activeElement !== k) k.focus({ preventScroll: true }); }

  const P = { down: null, move: null, moveTimer: null, lastMove: 0, raf: 0, wheel: null, touch: null };

  function flushMove() {
    P.raf = 0;
    clearTimeout(P.moveTimer); P.moveTimer = null;
    if (P.move) { send(P.move); P.move = null; P.lastMove = performance.now(); }
    if (P.wheel) { send(P.wheel); P.wheel = null; }
  }
  function queueMove(msg) {
    P.move = msg;
    if (P.down) { if (!P.raf) P.raf = requestAnimationFrame(flushMove); return; }
    const since = performance.now() - P.lastMove;
    if (since >= 50) flushMove();
    else if (!P.moveTimer) P.moveTimer = setTimeout(flushMove, 50 - since);
  }
  function queueWheel(pt, dx, dy, mods) {
    if (P.wheel) { P.wheel.dx += Math.round(dx); P.wheel.dy += Math.round(dy); P.wheel.x = pt.x; P.wheel.y = pt.y; }
    else P.wheel = C.mouseMessage("wheel", pt, { dx, dy, modifiers: mods });
    if (!P.raf) P.raf = requestAnimationFrame(flushMove);
  }

  function bindView() {
    const c = $("brw-canvas");
    c.addEventListener("pointerdown", (e) => {
      if (!current()) return;
      if (!userHas()) { if (V.hasFrame) showTakeoverPrompt(); return; }
      const pt = pointAt(e);
      if (!pt) return;
      e.preventDefault();
      try { c.setPointerCapture(e.pointerId); } catch (_) { /* ignore */ }
      if (e.pointerType === "touch") {
        // A finger: a tap clicks, a drag up or down scrolls (as the wheel), a drag sideways or after holding
        // still drags with the button held (sliders), holding and lifting is a right click.
        P.touch = { id: e.pointerId, x0: e.clientX, y0: e.clientY, x: e.clientX, y: e.clientY, pt, last: pt, mode: "", long: false };
        P.touch.timer = setTimeout(() => { if (P.touch && !P.touch.mode) P.touch.long = true; }, 550);
        return;
      }
      focusKeys();
      flushMove();
      P.down = C.buttonName(e.button);
      send(C.mouseMessage("down", pt, { button: P.down, clicks: e.detail || 1, modifiers: C.modifiers(e) }));
    });
    c.addEventListener("pointermove", (e) => {
      if (!userHas()) return;
      if (P.touch && e.pointerId === P.touch.id) {
        if (!P.touch.mode) {
          const mx = e.clientX - P.touch.x0, my = e.clientY - P.touch.y0;
          if (Math.hypot(mx, my) < 8) return;
          clearTimeout(P.touch.timer);
          P.touch.mode = P.touch.long ? "drag" : C.fingerDrag(mx, my);
          if (P.touch.mode === "drag") {
            flushMove();
            P.down = "left";
            send(C.mouseMessage("down", P.touch.pt, { button: "left", clicks: 1 }));
          }
        }
        if (P.touch.mode === "drag") {
          const at = pointAt(e);
          if (at) { P.touch.last = at; queueMove(C.mouseMessage("move", at, { button: "left" })); }
          return;
        }
        const dx = P.touch.x - e.clientX, dy = P.touch.y - e.clientY;
        const rect = c.getBoundingClientRect();
        const k = pageSize().width / (rect.width || 1);
        queueWheel(P.touch.pt, dx * k, dy * k, 0);
        P.touch.x = e.clientX; P.touch.y = e.clientY;
        return;
      }
      if (e.pointerType === "touch") return;
      const pt = pointAt(e);
      if (pt) queueMove(C.mouseMessage("move", pt, { button: P.down || "left", modifiers: C.modifiers(e) }));
    });
    const up = (e, cancel) => {
      if (P.touch && e.pointerId === P.touch.id) {
        const t = P.touch; P.touch = null;
        clearTimeout(t.timer);
        if (!cancel && !t.mode) {
          const button = t.long ? "right" : "left";
          send(C.mouseMessage("down", t.pt, { button, clicks: 1 }));
          send(C.mouseMessage("up", t.pt, { button, clicks: 1 }));
        }
        flushMove();
        if (t.mode === "drag") {
          P.down = null;
          send(C.mouseMessage("up", t.last, { button: "left", clicks: 1 }));
        }
        return;
      }
      if (!P.down) return;
      flushMove();
      const pt = pointAt(e) || { x: 0, y: 0 };
      send(C.mouseMessage("up", pt, { button: P.down, clicks: e.detail || 1, modifiers: C.modifiers(e) }));
      P.down = null;
    };
    c.addEventListener("pointerup", (e) => up(e, false));
    c.addEventListener("pointercancel", (e) => up(e, true));
    c.addEventListener("contextmenu", (e) => e.preventDefault());
    c.addEventListener("wheel", (e) => {
      if (!userHas()) return;
      e.preventDefault();
      const pt = pointAt(e);
      if (!pt) return;
      const d = C.wheelDelta(e);
      queueWheel(pt, d.dx, d.dy, C.modifiers(e));
    }, { passive: false });

    // Keys: a hidden textarea holds the focus, so IME composition, Hebrew and paste arrive as text.
    const keys = $("brw-keys");
    let composing = false;
    keys.addEventListener("keydown", (e) => {
      if (!userHas()) return;
      e.stopPropagation();   // the shell's shortcuts stay out of the page's typing
      if ((e.ctrlKey || e.metaKey) && !e.altKey && (e.key === "v" || e.key === "V")) return;   // the paste event brings the text
      const m = C.keyMessage(e, "down");
      if (!m) return;
      e.preventDefault();
      send(m);
    });
    keys.addEventListener("keyup", (e) => {
      if (!userHas()) return;
      e.stopPropagation();
      const m = C.keyMessage(e, "up");
      if (m) send(m);
    });
    keys.addEventListener("compositionstart", () => { composing = true; });
    keys.addEventListener("compositionend", (e) => {
      composing = false;
      if (e.data) send({ type: "text", text: e.data });
      keys.value = "";
    });
    keys.addEventListener("input", (e) => {
      // A phone's keyboard sends no usable keydown (key "Unidentified", keyCode 229): its input is the text.
      if (composing || e.isComposing) return;
      if (e.inputType === "insertText" && e.data) send({ type: "text", text: e.data });
      else if (e.inputType === "deleteContentBackward") { send({ type: "key", action: "down", key: "Backspace", code: "Backspace", text: "", modifiers: 0 }); send({ type: "key", action: "up", key: "Backspace", code: "Backspace", text: "", modifiers: 0 }); }
      else if (e.inputType === "insertLineBreak") { send({ type: "key", action: "down", key: "Enter", code: "Enter", text: "\r", modifiers: 0 }); send({ type: "key", action: "up", key: "Enter", code: "Enter", text: "", modifiers: 0 }); }
      keys.value = "";
    });
    keys.addEventListener("paste", (e) => {
      if (!userHas()) return;
      e.preventDefault();
      const text = (e.clipboardData && e.clipboardData.getData("text/plain")) || "";
      if (text) send({ type: "text", text });
    });
    $("brw-overlay").addEventListener("pointerdown", (e) => {
      if (V.prompt && e.target === e.currentTarget) { V.prompt = false; renderOverlay(); }
    });
    keys.addEventListener("focus", () => $("brw-view").classList.add("typing"));
    keys.addEventListener("blur", () => $("brw-view").classList.remove("typing"));

    new ResizeObserver(() => layoutCanvas()).observe($("brw-view"));
  }

  // =====================================================================================================
  // actions
  // =====================================================================================================

  function setControl(to) {
    const s = current();
    if (!s) return;
    V.prompt = false;
    return act("control", `/api/browser/sessions/${encodeURIComponent(s.id)}/control`, { body: { control: to } }).then((r) => {
      if (r && to === "user" && !coarse()) focusKeys();
    });
  }

  async function openSession(body) {
    const r = await act("open", "/api/browser/sessions", { body });
    if (r && r.session) select(r.session.id);
  }

  function closeSession() {
    const s = current();
    if (!s) return;
    const t = C.taskOfSession(s, tasks());
    const run = async () => {
      S.closing = s.id;
      const r = await act("close", `/api/browser/sessions/${encodeURIComponent(s.id)}`, { method: "DELETE" });
      if (r) { A.toast(`Closed ${C.sessionName(s)}`); onSessionGone(s.id, ""); }
      S.closing = null;
    };
    if (s.kind === "fresh" || (t && C.isActive(t))) {
      confirmDialog({
        title: "Close this browser?",
        body: [t && C.isActive(t) ? "Dana stops what she's doing in it." : "", s.kind === "fresh" ? "It's a sandbox: everything in it is deleted." : ""].filter(Boolean).join(" "),
        ok: "Close", danger: true,
      }).then((yes) => { if (yes) run(); });
    } else run();
  }

  function navigate(msg) {
    if (!send(msg)) A.toast(userHas() ? "Not connected to the browser yet." : "Take over to use the browser.");
  }

  function fitToScreen() {
    const view = $("brw-view").getBoundingClientRect();
    const height = Math.max(320, window.innerHeight - view.top - 96);
    const msg = C.resizeMessage(view.width, Math.min(height, Math.round(view.width * 2)));
    if (send(msg)) A.toast(`Page resized to ${msg.width} × ${msg.height}`);
    else A.toast("Take over to resize the page.");
  }

  async function startTask(text) {
    const s = current();
    const body = s ? { text, session_id: s.id } : { text };
    const r = await act("start", "/api/browser/tasks", { body });
    if (r && r.task) {
      $("brw-ask-text").value = "";
      S.selTask = r.task.id;
      if (!s || r.task.session_id !== s.id) { await load(); select(r.task.session_id, { keepTask: true }); }
      else renderAll();
    }
  }

  function tabsMenu(btn) {
    const s = current();
    if (!s) return;
    A.menu(btn, s.page.tabs.map((t) => ({
      label: t.title || C.hostOf(t.url) || "New tab", icon: t.active ? "check" : "", hint: C.hostOf(t.url),
      onSelect: () => navigate({ type: "tab", id: t.id }),
    })), { label: "Tabs" });
  }

  function moreMenu(btn) {
    const s = current();
    if (!s) return;
    A.menu(btn, [
      { label: "Fit page to screen", icon: "maximize-2", disabled: s.control !== "user", hint: s.control !== "user" ? "Take over first" : "", onSelect: fitToScreen },
      null,
      { label: "Close this browser", icon: "x", danger: true, onSelect: closeSession },
    ], { label: "More for this browser" });
  }

  function profileMenu(btn, id) {
    const p = S.ov.profiles.find((x) => x.id === id);
    if (!p) return;
    A.menu(btn, [
      { label: "Rename", icon: "pencil", onSelect: () => profileDialog(p) },
      { label: "Delete", icon: "trash-2", danger: true, onSelect: () => deleteProfile(p) },
    ], { label: `More for ${p.name}` });
  }

  async function deleteProfile(p) {
    const yes = await confirmDialog({
      title: `Delete ${p.name}?`,
      body: `Its sign-ins, cookies and history are deleted${p.open ? ", and its open browser closes" : ""}. This can't be undone.`,
      ok: "Delete", danger: true,
    });
    if (!yes) return;
    const r = await act("profile", `/api/browser/profiles/${encodeURIComponent(p.id)}`, { method: "DELETE" });
    if (r) { A.toast(`Deleted ${p.name}`); load(); }
  }

  // ---------- dialogs ----------

  let modalDone = null;
  function modal(html, onReady) {
    const m = $("brw-modal");
    m.innerHTML = html;
    m.classList.remove("hidden");
    A.icons();
    const prev = document.activeElement;
    return new Promise((resolve) => {
      const close = (v) => {
        m.classList.add("hidden");
        m.innerHTML = "";
        m.onclick = null;
        document.removeEventListener("keydown", onKey, true);
        modalDone = null;
        if (prev && prev.isConnected) prev.focus({ preventScroll: true });
        resolve(v);
      };
      const onKey = (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(null); } };
      document.addEventListener("keydown", onKey, true);
      m.onclick = (e) => { if (e.target === m || e.target.closest("[data-cancel]")) close(null); };
      modalDone = close;
      onReady(m, close);
    });
  }

  function confirmDialog({ title, body, ok, danger }) {
    return modal(`<div class="ibx-modal-card" role="alertdialog" aria-modal="true" aria-labelledby="brw-dlg-t" aria-describedby="brw-dlg-b">`
      + `<h3 id="brw-dlg-t" dir="auto">${esc(title)}</h3><p class="dn-support" id="brw-dlg-b">${esc(body)}</p>`
      + `<div class="ibx-btns"><button type="button" class="btn-text" data-cancel>Cancel</button>`
      + `<button type="button" class="btn-primary${danger ? " danger" : ""}" data-ok>${esc(ok)}</button></div></div>`,
      (m, close) => {
        const b = m.querySelector("[data-ok]");
        b.addEventListener("click", () => close(true));
        b.focus();
      }).then((v) => v === true);
  }

  function profileDialog(p) {
    const editing = Boolean(p);
    return modal(`<form class="ibx-modal-card" role="dialog" aria-modal="true" aria-labelledby="brw-dlg-t" autocomplete="off">`
      + `<h3 id="brw-dlg-t">${editing ? "Rename the profile" : "Add a profile"}</h3>`
      + `<label class="ibx-field">Name<input class="dn-input" id="brw-dlg-name" maxlength="40" value="${esc(editing ? p.name : "")}" placeholder="Work, Shopping…" required></label>`
      + (editing ? "" : `<p class="dn-support brw-dlg-note">A profile keeps its sign-ins and cookies between sessions, like your own browser.</p>`)
      + `<div class="ibx-btns"><button type="button" class="btn-text" data-cancel>Cancel</button>`
      + `<button type="submit" class="btn-primary">${editing ? "Rename" : "Add"}</button></div></form>`,
      (m, close) => {
        const input = m.querySelector("#brw-dlg-name");
        input.focus(); input.select();
        m.querySelector("form").addEventListener("submit", async (e) => {
          e.preventDefault();
          const name = C.profileName(input.value);
          if (!name) { input.focus(); return; }
          const r = editing
            ? await act("profile", `/api/browser/profiles/${encodeURIComponent(p.id)}`, { method: "PATCH", body: { name } })
            : await act("profile", "/api/browser/profiles", { body: { name } });
          if (r) { close(true); A.toast(editing ? `Renamed to ${name}` : `Added ${name}`); }
        });
      });
  }

  function newSessionDialog() {
    if (!S.ov) return;
    const st = S.ov.settings;
    const pick = st.default_session === "fresh" ? "fresh" : st.default_session || (S.ov.profiles[0] ? S.ov.profiles[0].id : "fresh");
    const row = (value, title, sub, ic) => `<label class="dn-item brw-choice"><span class="dn-item-lead">${icon(ic)}</span>`
      + `<span class="dn-item-text"><span class="dn-item-title" dir="auto">${esc(title)}</span><span class="dn-item-sub">${esc(sub)}</span></span>`
      + `<input type="radio" name="brw-pick" value="${esc(value)}"${value === pick ? " checked" : ""}></label>`;
    const rows = S.ov.profiles.map((p) => row(p.id, p.name, p.open ? "Open now: shows it" : "Keeps its sign-ins", "user-round"))
      .concat([row("fresh", "Sandbox (nothing kept)", "Deleted when it closes", "shield")]);
    return modal(`<form class="ibx-modal-card" role="dialog" aria-modal="true" aria-labelledby="brw-dlg-t">`
      + `<h3 id="brw-dlg-t">New session</h3>`
      + `<div class="dn-group brw-choices" role="radiogroup" aria-label="Which browser">${rows.join("")}</div>`
      + `<div class="ibx-btns"><button type="button" class="btn-text" data-cancel>Cancel</button>`
      + `<button type="submit" class="btn-primary">Open</button></div></form>`,
      (m, close) => {
        (m.querySelector("input:checked") || m.querySelector("input")).focus();
        m.querySelector("form").addEventListener("submit", (e) => {
          e.preventDefault();
          const v = (m.querySelector("input:checked") || {}).value;
          close(true);
          if (v === "fresh") openSession({ fresh: true });
          else if (v) openSession({ profile_id: v });
        });
      });
  }

  // ---------- events ----------

  function bind() {
    $("brw-new").addEventListener("click", () => newSessionDialog());
    $("brw-back").addEventListener("click", () => { setStageOpen(false); renderList(); });
    $("brw-control").addEventListener("click", () => setControl(userHas() ? "agent" : "user"));
    $("brw-more").addEventListener("click", (e) => moreMenu(e.currentTarget));
    $("brw-tabs").addEventListener("click", (e) => tabsMenu(e.currentTarget));
    $("brw-kbd").addEventListener("click", () => focusKeys());
    $("brw-toolbar").addEventListener("click", (e) => {
      const b = e.target.closest("[data-nav]");
      if (b && !b.disabled) navigate({ type: b.dataset.nav });
    });
    const address = $("brw-address");
    $("brw-address-form").addEventListener("submit", (e) => {
      e.preventDefault();
      if (!userHas()) { showTakeoverPrompt(); return; }
      const url = C.addressUrl(address.value);
      if (!url) { A.toast("Type a web address or what to search for."); return; }
      navigate({ type: "navigate", url });
      address.blur();
    });
    address.addEventListener("keydown", (e) => {
      if (e.key === "Escape") { const s = current(); address.value = s ? s.page.url : ""; address.blur(); }
    });
    address.addEventListener("focus", () => { if (userHas()) address.select(); });
    address.addEventListener("blur", () => renderToolbar());
    $("brw-askform").addEventListener("submit", (e) => {
      e.preventDefault();
      const text = $("brw-ask-text").value.trim();
      if (text) startTask(text);
    });

    // Everything drawn from data: one listener on the page.
    root.addEventListener("click", (e) => {
      const t = e.target;
      const row = t.closest("[data-session]");
      if (row) { select(row.dataset.session); return; }
      const tr = t.closest("[data-task]");
      if (tr) {
        const tk = task(tr.dataset.task);
        if (!tk) return;
        if (session(tk.session_id)) { S.selTask = tk.id; select(tk.session_id, { keepTask: true }); }
        else { select(null, { open: false }); S.selTask = tk.id; V.closedReason = "This browser is closed."; setStageOpen(true); renderAll(); }
        return;
      }
      const po = t.closest("[data-profile-open]");
      if (po) {
        const open = sessions().find((s) => s.profile && s.profile.id === po.dataset.profileOpen);
        if (open) select(open.id); else openSession({ profile_id: po.dataset.profileOpen });
        return;
      }
      const pm = t.closest("[data-profile-more]");
      if (pm) { profileMenu(pm, pm.dataset.profileMore); return; }
      if (t.closest("#brw-profile-add")) { profileDialog(null); return; }
      const ans = t.closest("[data-answer]");
      if (ans) {
        const tk = stageTask();
        if (tk) act("answer", `/api/browser/tasks/${encodeURIComponent(tk.id)}/answer`, { body: { approval_id: ans.dataset.approval, approve: ans.dataset.answer === "yes" } });
        return;
      }
      const ask = t.closest("[data-ask]");
      if (ask) {
        const tk = stageTask();
        if (tk && tk.ask !== ask.dataset.ask) act("ask", `/api/browser/tasks/${encodeURIComponent(tk.id)}/ask`, { body: { ask: ask.dataset.ask } });
        return;
      }
      const da = t.closest("[data-default-ask]");
      if (da) { if (S.ov.settings.ask !== da.dataset.defaultAsk) act("settings", "/api/browser/settings", { method: "PUT", body: { ask: da.dataset.defaultAsk } }); return; }
      if (t.closest("#brw-lan")) { act("settings", "/api/browser/settings", { method: "PUT", body: { lan: !S.ov.settings.lan } }); return; }
      const a = t.closest("[data-act]");
      if (!a || a.disabled) return;
      const tk = stageTask();
      if (a.dataset.act === "take") setControl("user");
      else if (a.dataset.act === "new") newSessionDialog();
      else if (a.dataset.act === "resume" && tk) act("resume", `/api/browser/tasks/${encodeURIComponent(tk.id)}/resume`, { body: {} });
      else if (a.dataset.act === "stop" && tk) act("stop", `/api/browser/tasks/${encodeURIComponent(tk.id)}/stop`, { body: {} });
    });
    root.addEventListener("change", (e) => {
      if (e.target.id === "brw-default-session") act("settings", "/api/browser/settings", { method: "PUT", body: { default_session: e.target.value } });
    });
    document.addEventListener("visibilitychange", () => {
      if (!mounted) return;
      // A hidden tab stops the screencast (no viewer); it reconnects when seen again.
      if (document.hidden) { const id = S.sel; disconnect(); S.sel = id; }
      else if (S.sel && !V.ws) { connect(S.sel); load(); }
    });
    window.matchMedia("(max-width: 900px)").addEventListener("change", () => { if (mounted) renderAll(); });
  }

  // =====================================================================================================
  // the page
  // =====================================================================================================

  /** Which session to show for `arg` (docs/writing-an-addon.md, "Pages"): a session or task id, {session_id} /
   *  {task_id}, a chat step's {tool, args} (Watch), else what needs the user (wide only). */
  function applyArg(arg) {
    const want = C.resolveArg(arg, S.ov);
    if (want && want.session && session(want.session)) { select(want.session); return; }
    if (want && want.task) {
      const tk = task(want.task);
      if (tk && session(tk.session_id)) { S.selTask = tk.id; select(tk.session_id, { keepTask: true }); return; }
      if (tk) { S.selTask = tk.id; setStageOpen(true); renderAll(); return; }
    }
    if (want && want.active) {
      const running = tasks().filter((t) => C.isActive(t) && session(t.session_id)).sort((a, b) => String(b.created_at).localeCompare(String(a.created_at)))[0];
      if (running) { select(running.session_id); return; }
    }
    if (S.sel && session(S.sel)) { if (!V.ws) connect(S.sel); setStageOpen(S.stageOpen && narrow()); renderAll(); return; }
    if (!narrow()) { const s = C.pickSession(S.ov); if (s) { select(s.id, { open: false }); return; } }
    renderAll();
  }

  Dana.panel({
    scripts: ["browser-core.js"],
    async start(api) {
      // The navigation badge: what waits on the user (refreshed whenever the page loads its data).
      const r = await api.json("GET", "/api/browser");
      const ov = r.status === 200 ? globalThis.DanaBrowserCore.parseOverview(r.body) : null;
      if (ov) api.badge(globalThis.DanaBrowserCore.listView(ov).waiting);
    },
    async mount(el, api, arg) {
      A = api;
      C = globalThis.DanaBrowserCore;
      if (!el.dataset.brw) {
        el.dataset.brw = "1";
        el.innerHTML = TEMPLATE;
        root = el;
        bind();
        bindView();
        A.icons();
        A.motion.arrive($("brw-list"));
      }
      root = el;
      mounted = true;
      renderAll();
      await load();
      if (!mounted) return;
      applyArg(arg);
      clearInterval(pollTimer);
      pollTimer = setInterval(() => { if (mounted && A.visible() && !document.hidden) load(); }, 20000);
    },
    unmount() {
      mounted = false;
      clearInterval(pollTimer);
      if (modalDone) modalDone(null);
      const id = S.sel;
      disconnect();
      S.sel = id;   // shown again (and reconnected) when the page opens again
    },
  });
})();
