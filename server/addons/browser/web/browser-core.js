/* The Browser screen's pure part (globalThis.DanaBrowserCore): the wire objects checked (the overview, a session,
 * a task, the live view's messages both ways), words for a task's status and the ask mode, the rows of the list
 * and the task panel as HTML, where a pointer on the view lands on the page, a key or a wheel turn as the message
 * the browser takes, a task's steps diffed so only new ones are added, and the address field's URL. No DOM;
 * tested by tests/test_web_browser.mjs against tests/fixtures/browser_web.json (docs/browser.md).
 */
(() => {
  "use strict";

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const bdi = (s) => `<bdi>${esc(s)}</bdi>`;
  const icon = (name) => `<i data-lucide="${esc(name)}" aria-hidden="true"></i>`;
  const isObj = (v) => Boolean(v) && typeof v === "object" && !Array.isArray(v);
  const isStr = (v) => typeof v === "string";
  const isNum = (v) => typeof v === "number" && Number.isFinite(v);

  // ---------- words ----------

  /** The ask mode as a three-way switch, in the order it is drawn. */
  const ASK_MODES = [
    { key: "never", label: "Never ask", hint: "Every step runs" },
    { key: "auto", label: "Ask when it matters", hint: "Before it buys, sends, books or deletes" },
    { key: "always", label: "Ask every step", hint: "Before every click, typing or new page" },
  ];
  const askLabel = (k) => (ASK_MODES.find((m) => m.key === k) || ASK_MODES[1]).label;

  const STATUS = {
    running: { label: "Working", tone: "accent", icon: "loader" },
    needs_approval: { label: "Waiting for your OK", tone: "warm", icon: "hand" },
    needs_user: { label: "Needs you", tone: "warm", icon: "user-round" },
    done: { label: "Done", tone: "done", icon: "check" },
    failed: { label: "Didn't finish", tone: "error", icon: "circle-alert" },
    stopped: { label: "Stopped", tone: "mute", icon: "square" },
  };
  const STATUSES = Object.keys(STATUS);
  const ACTIVE = new Set(["running", "needs_approval", "needs_user"]);
  const WAITING = new Set(["needs_approval", "needs_user"]);

  /** A task's status in words: {label, tone, icon, active, waiting}. */
  function statusWords(task) {
    const s = task && STATUS[task.status] ? task.status : "failed";
    return { ...STATUS[s], active: ACTIVE.has(s), waiting: WAITING.has(s) };
  }
  const isActive = (task) => Boolean(task && ACTIVE.has(task.status));

  /** One line on what a task waits on, or where it stands ("Needs you · Sign in to the library"). */
  function statusLine(task) {
    const w = statusWords(task);
    const p = task && task.pending;
    if (p && p.kind === "approval") return `${w.label} · ${p.action}`;
    if (p && p.kind === "user") return `${w.label} · ${p.reason}`;
    return w.label;
  }

  /** "shop.example" of a URL; "" for about:blank and what is not a URL. */
  function hostOf(url) {
    try {
      const u = new URL(String(url || ""));
      if (u.protocol !== "http:" && u.protocol !== "https:") return "";
      return u.host.replace(/^www\./, "");
    } catch (_) { return ""; }
  }

  /** A session's name: its profile's, or "Sandbox". */
  const sessionName = (s) => (s && s.profile && s.profile.name) || "Sandbox";

  /** What a session shows: the page's title, else its host, else "New tab". */
  function pageLabel(page) {
    const p = page || {};
    const t = String(p.title || "").trim();
    if (t) return t;
    return hostOf(p.url) || "New tab";
  }

  const pad = (n) => String(n).padStart(2, "0");
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  /** A time as people read it: "09:32" today, "Yesterday", else "8 Dec" ("8 Dec 2025" in another year). */
  function when(iso, now) {
    const d = new Date(iso);
    if (!iso || Number.isNaN(d.getTime())) return "";
    const n = now ? new Date(now) : new Date();
    const day = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
    const diff = Math.round((day(n) - day(d)) / 86400000);
    if (diff === 0) return `${pad(d.getHours())}:${pad(d.getMinutes())}`;
    if (diff === 1) return "Yesterday";
    return `${d.getDate()} ${MONTHS[d.getMonth()]}${d.getFullYear() !== n.getFullYear() ? " " + d.getFullYear() : ""}`;
  }

  // ---------- the wire objects (docs/browser.md, "Dana's API") ----------

  function validTab(t) { return isObj(t) && isStr(t.id) && isStr(t.url) && isStr(t.title) && typeof t.active === "boolean"; }
  function validPage(p) {
    return isObj(p) && isStr(p.url) && isStr(p.title) && typeof p.loading === "boolean" && Array.isArray(p.tabs) && p.tabs.every(validTab);
  }
  function validViewport(v) { return isObj(v) && isNum(v.width) && isNum(v.height) && v.width > 0 && v.height > 0; }
  function validSession(s) {
    return isObj(s) && isStr(s.id) && s.id !== "" && (s.kind === "persistent" || s.kind === "fresh")
      && (s.profile === null || (isObj(s.profile) && isStr(s.profile.id) && isStr(s.profile.name)))
      && (s.control === "agent" || s.control === "user") && validPage(s.page) && validViewport(s.viewport)
      && (s.task_id === null || isStr(s.task_id)) && isStr(s.created_at);
  }
  function validStep(st) {
    return isObj(st) && isStr(st.at) && ["action", "look", "note", "ask", "user"].includes(st.kind) && isStr(st.text) && typeof st.ok === "boolean";
  }
  function validPending(p) {
    if (p === null) return true;
    if (!isObj(p)) return false;
    if (p.kind === "approval") return isStr(p.id) && p.id !== "" && isStr(p.action) && isStr(p.detail);
    if (p.kind === "user") return isStr(p.reason);
    return false;
  }
  function validTask(t) {
    return isObj(t) && isStr(t.id) && t.id !== "" && isStr(t.session_id) && isStr(t.text) && STATUSES.includes(t.status)
      && ASK_MODES.some((m) => m.key === t.ask) && isStr(t.created_at) && isStr(t.updated_at)
      && Array.isArray(t.steps) && t.steps.every(validStep) && validPending(t.pending) && isStr(t.result);
  }
  function validProfile(p) {
    return isObj(p) && isStr(p.id) && p.id !== "" && isStr(p.name) && isStr(p.created_at)
      && (p.last_used_at === null || isStr(p.last_used_at)) && typeof p.open === "boolean";
  }
  function validSettings(s) {
    return isObj(s) && ASK_MODES.some((m) => m.key === s.ask) && typeof s.lan === "boolean" && isStr(s.default_session);
  }

  /** GET /api/browser checked: {settings, profiles, sessions, tasks} with bad entries left out; null when it is
   *  not an overview at all. */
  function parseOverview(body) {
    if (!isObj(body) || !validSettings(body.settings)) return null;
    const list = (v, ok) => (Array.isArray(v) ? v.filter(ok) : []);
    return {
      settings: { ask: body.settings.ask, lan: body.settings.lan, default_session: body.settings.default_session },
      profiles: list(body.profiles, validProfile),
      sessions: list(body.sessions, validSession),
      tasks: list(body.tasks, validTask),
    };
  }

  /** A text message of the live view parsed and checked: the worker's `viewport` / `page` / `closed` and Dana's
   *  `session` / `task`; null for anything else (an unknown type is ignored, never an error). */
  function parseViewMessage(data) {
    let m = data;
    if (isStr(data)) { try { m = JSON.parse(data); } catch (_) { return null; } }
    if (!isObj(m)) return null;
    switch (m.type) {
      case "viewport": return validViewport(m) ? { type: "viewport", width: m.width, height: m.height } : null;
      case "page": return validPage(m.page) ? { type: "page", page: m.page } : null;
      case "closed": return { type: "closed", reason: isStr(m.reason) ? m.reason : "" };
      case "session": return validSession(m.session) ? { type: "session", session: m.session } : null;
      case "task": return validTask(m.task) ? { type: "task", task: m.task } : null;
      default: return null;
    }
  }

  const BUTTONS = ["left", "right", "middle"];
  /** Whether `m` is a message the live view takes from a viewer (docs/browser.md, "Live view WebSocket"). */
  function validInput(m) {
    if (!isObj(m)) return false;
    switch (m.type) {
      case "mouse":
        return ["down", "up", "move", "wheel"].includes(m.action) && isNum(m.x) && isNum(m.y) && BUTTONS.includes(m.button)
          && isNum(m.clicks) && isNum(m.dx) && isNum(m.dy) && Number.isInteger(m.modifiers) && m.modifiers >= 0 && m.modifiers <= 15;
      case "key":
        return (m.action === "down" || m.action === "up") && isStr(m.key) && m.key !== "" && isStr(m.code) && isStr(m.text)
          && Number.isInteger(m.modifiers) && m.modifiers >= 0 && m.modifiers <= 15;
      case "text": return isStr(m.text) && m.text !== "";
      case "navigate": return isStr(m.url) && /^https?:\/\//i.test(m.url);
      case "back": case "forward": case "reload": return true;
      case "tab": return isStr(m.id) && m.id !== "";
      case "resize": return Number.isInteger(m.width) && Number.isInteger(m.height)
        && m.width >= 320 && m.width <= 1920 && m.height >= 320 && m.height <= 1600;
      default: return false;
    }
  }

  // ---------- the live view: where things land, input as messages ----------

  /** The largest size of a `fw` × `fh` frame inside a `bw` × `bh` box, keeping its aspect ratio (whole pixels). */
  function fit(bw, bh, fw, fh) {
    if (!(bw > 0 && bh > 0 && fw > 0 && fh > 0)) return { width: 0, height: 0 };
    const s = Math.min(bw / fw, bh / fh);
    return { width: Math.max(1, Math.floor(fw * s)), height: Math.max(1, Math.floor(fh * s)) };
  }

  /** A pointer at (clientX, clientY) over the canvas drawn at `rect` ({left, top, width, height}) as the page's CSS
   *  pixels of `viewport`; clamped to the page, rounded. Null without a size. */
  function mapPoint(clientX, clientY, rect, viewport) {
    if (!rect || !(rect.width > 0 && rect.height > 0) || !validViewport(viewport)) return null;
    const fx = Math.min(1, Math.max(0, (clientX - rect.left) / rect.width));
    const fy = Math.min(1, Math.max(0, (clientY - rect.top) / rect.height));
    return {
      x: Math.min(viewport.width - 1, Math.round(fx * viewport.width)),
      y: Math.min(viewport.height - 1, Math.round(fy * viewport.height)),
    };
  }

  /** The modifier keys of an event as CDP counts them: Alt 1, Ctrl 2, Meta 4, Shift 8. */
  const modifiers = (e) => (e && e.altKey ? 1 : 0) | (e && e.ctrlKey ? 2 : 0) | (e && e.metaKey ? 4 : 0) | (e && e.shiftKey ? 8 : 0);
  const buttonName = (b) => (b === 2 ? "right" : b === 1 ? "middle" : "left");

  /** A mouse message: `action` at `pt` ({x, y}); `extra` {button, clicks, dx, dy, modifiers}. */
  function mouseMessage(action, pt, extra) {
    const o = extra || {};
    return {
      type: "mouse", action, x: pt.x, y: pt.y, button: BUTTONS.includes(o.button) ? o.button : "left",
      clicks: isNum(o.clicks) ? o.clicks : 0, dx: isNum(o.dx) ? Math.round(o.dx) : 0, dy: isNum(o.dy) ? Math.round(o.dy) : 0,
      modifiers: Number.isInteger(o.modifiers) ? o.modifiers : 0,
    };
  }

  /**
   * What a finger's drag does, from its first `dx` / `dy`: sideways holds the mouse button ("drag": a slider,
   * a captcha), up or down turns the wheel ("scroll").
   */
  function fingerDrag(dx, dy) { return Math.abs(dx) > 1.5 * Math.abs(dy) ? "drag" : "scroll"; }

  /** A wheel event's turn in pixels (lines count 40, pages 800). */
  function wheelDelta(e) {
    const k = e.deltaMode === 1 ? 40 : e.deltaMode === 2 ? 800 : 1;
    return { dx: (e.deltaX || 0) * k, dy: (e.deltaY || 0) * k };
  }

  // The text a special key types (CDP needs it for Enter to submit a form).
  const KEY_TEXT = { Enter: "\r", Tab: "", Backspace: "", Delete: "", Escape: "" };

  /** A key event as what the browser takes, or null (nothing to send):
   *  - a printable character with no Ctrl / Meta (any language: "a", "ש", "€") goes on keydown as `{type: "text"}`
   *    (IME, Hebrew), and its keyup sends nothing;
   *  - a key while an IME composes (isComposing, keyCode 229) sends nothing: the composition's text follows;
   *  - every other key (Enter, arrows, Backspace, Ctrl+A…) is `{type: "key", action, key, code, text, modifiers}`;
   *    the modifier keys alone are sent too, so a held Shift reaches the page. */
  function keyMessage(e, action) {
    if (!e || !isStr(e.key) || e.key === "" || e.key === "Unidentified" || e.key === "Dead" || e.key === "Process") return null;
    if (e.isComposing || e.keyCode === 229) return null;
    const mods = modifiers(e);
    const printable = [...e.key].length === 1 && !e.ctrlKey && !e.metaKey;
    if (printable) return action === "down" ? { type: "text", text: e.key } : null;
    const text = action === "down" && Object.prototype.hasOwnProperty.call(KEY_TEXT, e.key) ? KEY_TEXT[e.key] : "";
    return { type: "key", action, key: e.key, code: isStr(e.code) ? e.code : "", text, modifiers: mods };
  }

  /** The viewer's size as a resize message, within what the worker takes (320–1920 × 320–1600). */
  function resizeMessage(width, height) {
    const c = (v, lo, hi) => Math.min(hi, Math.max(lo, Math.round(v || 0)));
    return { type: "resize", width: c(width, 320, 1920), height: c(height, 320, 1600) };
  }

  /** What the address field navigates to: a URL as it is, a host made https, anything else a web search; null
   *  for nothing. */
  function addressUrl(input) {
    const s = String(input || "").trim();
    if (!s) return null;
    if (/^https?:\/\//i.test(s)) return s;
    if (/^[a-z][a-z0-9+.-]*:/i.test(s) && !/^[^\s/:]+:\d+/.test(s)) return null;   // about:, javascript:, file: — not ours
    if (!/\s/.test(s) && (/^[^\s/]+\.[^\s/]{2,}(\/.*)?$/.test(s) || /^localhost(:\d+)?(\/.*)?$/i.test(s) || /^[^\s/]+:\d+(\/.*)?$/.test(s))) return `https://${s}`;
    return `https://duckduckgo.com/?q=${encodeURIComponent(s)}`;
  }

  /** How long to wait before reconnecting after `attempt` drops in a row: 0.5 s, 1, 2, 4, 8, then 10 s. */
  const backoff = (attempt) => Math.min(10000, 500 * 2 ** Math.max(0, attempt | 0));

  // ---------- the lists ----------

  /** The newest task of a session: its running one, else its newest. */
  function taskOfSession(session, tasks) {
    if (!session) return null;
    const list = tasks || [];
    if (session.task_id) { const t = list.find((x) => x.id === session.task_id); if (t) return t; }
    return list.filter((t) => t.session_id === session.id).sort((a, b) => String(b.created_at).localeCompare(String(a.created_at)))[0] || null;
  }

  /** The list column: the open sessions (each with its task), then the recent tasks newest first (a task an open
   *  session's row already shows working or waiting is not repeated), and a count of what needs the user. */
  function listView(ov) {
    const o = ov || { sessions: [], tasks: [], profiles: [] };
    const sessions = o.sessions.map((s) => ({ session: s, task: taskOfSession(s, o.tasks) }));
    const shown = new Set(sessions.filter((r) => r.task && ACTIVE.has(r.task.status)).map((r) => r.task.id));
    const tasks = o.tasks.filter((t) => !shown.has(t.id)).sort((a, b) => String(b.updated_at).localeCompare(String(a.updated_at)));
    const waiting = o.tasks.filter((t) => WAITING.has(t.status)).length;
    return { sessions, tasks, waiting };
  }

  /** The session to show when nothing was asked for: one whose task waits on the user, else one with a running
   *  task, else the first; null when none is open. */
  function pickSession(ov) {
    const o = ov || { sessions: [], tasks: [] };
    const by = (pred) => o.sessions.find((s) => { const t = taskOfSession(s, o.tasks); return t && pred(t); });
    return (by((t) => WAITING.has(t.status)) || by((t) => t.status === "running") || o.sessions[0] || null);
  }

  /** What `arg` of the screen's mount names: {session} or {task} (ids), from a session or task id, an object with
   *  `session_id` / `task_id`, or a chat step's `{tool, args: {task_id}}`. `{active: true}` for a chat step
   *  without one (the newest working task). */
  function resolveArg(arg, ov) {
    const o = ov || { sessions: [], tasks: [] };
    if (arg === null || arg === undefined || arg === "") return null;
    if (isStr(arg)) {
      if (o.sessions.some((s) => s.id === arg)) return { session: arg };
      if (o.tasks.some((t) => t.id === arg)) return { task: arg };
      return null;
    }
    if (!isObj(arg)) return null;
    const a = isObj(arg.args) ? arg.args : arg;
    if (isStr(a.task_id) && a.task_id) return { task: a.task_id };
    if (isStr(a.session_id) && a.session_id) return { session: a.session_id };
    if (arg.tool) return { active: true };
    return null;
  }

  // ---------- HTML ----------

  /** A session's row in the list. */
  function sessionRowHtml(session, task, selected) {
    const fresh = session.kind === "fresh";
    const w = task ? statusWords(task) : null;
    const sub = task && w.active ? statusLine(task) : pageLabel(session.page);
    const trail = w && w.waiting ? `<span class="brw-dot warm" aria-hidden="true"></span>`
      : w && w.active ? `<span class="brw-dot accent" aria-hidden="true"></span>` : "";
    return `<button type="button" class="dn-item brw-row${selected ? " selected" : ""}" data-session="${esc(session.id)}"${selected ? ' aria-current="true"' : ""}>`
      + `<span class="dn-item-lead">${icon(fresh ? "shield" : "globe")}</span>`
      + `<span class="dn-item-text"><span class="dn-item-title" dir="auto">${esc(sessionName(session))}</span>`
      + `<span class="dn-item-sub${w && w.waiting ? " brw-warm" : ""}" dir="auto">${esc(sub)}</span></span>`
      + `<span class="dn-item-trail">${trail}${session.control === "user" ? `<span class="brw-you" title="You have control">You</span>` : ""}</span>`
      + `</button>`;
  }

  /** A task's row in Recent tasks. */
  function taskRowHtml(task, now) {
    const w = statusWords(task);
    return `<button type="button" class="dn-item brw-row" data-task="${esc(task.id)}">`
      + `<span class="dn-item-lead brw-tone-${w.tone}">${icon(w.icon)}</span>`
      + `<span class="dn-item-text"><span class="dn-item-title brw-clamp" dir="auto">${esc(task.text)}</span>`
      + `<span class="dn-item-sub${w.waiting ? " brw-warm" : ""}">${esc(w.label)}</span></span>`
      + `<span class="dn-item-trail">${esc(when(task.updated_at, now))}</span>`
      + `</button>`;
  }

  /** Where a profile is signed in, one line: "Signed in: claude.example as robin@example.com, …". "" when nowhere. */
  function accountsHtml(accounts) {
    const known = (accounts || []).filter((a) => isObj(a) && isStr(a.site));
    if (!known.length) return "";
    const shown = known.slice(0, 6).map((a) => bdi(a.site) + (a.account ? ` as ${bdi(a.account)}` : "")).join(", ");
    return `<span class="dn-item-sub brw-accounts">Signed in: ${shown}${known.length > 6 ? ` and ${known.length - 6} more` : ""}</span>`;
  }

  /** A profile's row: Open as the one action, Rename and Delete behind ⋯. */
  function profileRowHtml(p, now) {
    const sub = p.open ? "Open now" : p.last_used_at ? `Last used ${when(p.last_used_at, now)}` : "Not used yet";
    return `<div class="dn-item brw-profile" data-profile="${esc(p.id)}">`
      + `<span class="dn-item-lead">${icon("user-round")}</span>`
      + `<span class="dn-item-text"><span class="dn-item-title" dir="auto">${esc(p.name)}</span>`
      + `<span class="dn-item-sub">${esc(sub)}</span>${accountsHtml(p.accounts)}</span>`
      + `<span class="dn-item-trail"><button type="button" class="dn-pill small" data-profile-open="${esc(p.id)}">${p.open ? "Show" : "Open"}</button>`
      + `<button type="button" class="dn-overflow" data-profile-more="${esc(p.id)}" aria-haspopup="menu" aria-expanded="false" title="More for ${esc(p.name)}" aria-label="More for ${esc(p.name)}">${icon("ellipsis")}</button></span>`
      + `</div>`;
  }

  const STEP_ICON = { action: "mouse-pointer-click", look: "eye", note: "sticky-note", ask: "hand", user: "user-round" };
  /** One step of a task. */
  function stepHtml(step, now) {
    return `<li class="brw-step ${esc(step.kind)}${step.ok ? "" : " failed"}">`
      + `<span class="brw-step-icon">${icon(step.ok ? STEP_ICON[step.kind] || "dot" : "circle-alert")}</span>`
      + `<span class="brw-step-text" dir="auto">${esc(step.text)}</span>`
      + `<time class="brw-step-time" datetime="${esc(step.at)}">${esc(when(step.at, now))}</time></li>`;
  }

  /** What a task waits on, above the live view: the step with Allow / Deny, or Needs you with Continue (and
   *  Take over when the agent still has control). "" when it waits on nothing. */
  function pendingHtml(task, session) {
    const p = task && task.pending;
    if (!p || !isActive(task)) return "";
    if (p.kind === "approval") {
      return `<div class="brw-pending" role="group" aria-label="Dana asks">`
        + `<span class="brw-pending-icon">${icon("hand")}</span>`
        + `<div class="brw-pending-body"><span class="brw-pending-q">Dana wants to: <span dir="auto">${esc(p.action)}</span></span>`
        + (p.detail ? `<span class="brw-pending-why" dir="auto">${esc(p.detail)}</span>` : "")
        + `</div><div class="brw-pending-acts">`
        + `<button type="button" class="btn-text" data-answer="no" data-approval="${esc(p.id)}">Deny</button>`
        + `<button type="button" class="btn-primary" data-answer="yes" data-approval="${esc(p.id)}">Allow</button>`
        + `</div></div>`;
    }
    const userHas = session && session.control === "user";
    return `<div class="brw-pending" role="group" aria-label="Dana needs you">`
      + `<span class="brw-pending-icon">${icon("user-round")}</span>`
      + `<div class="brw-pending-body"><span class="brw-pending-q">Needs you: <span dir="auto">${esc(p.reason)}</span></span>`
      + `<span class="brw-pending-why">${userHas ? "The browser is yours. Press Continue when you're done." : "Take over to do it, then press Continue."}</span>`
      + `</div><div class="brw-pending-acts">`
      + (userHas ? "" : `<button type="button" class="btn-tonal" data-act="take">Take over</button>`)
      + `<button type="button" class="btn-primary" data-act="resume">Continue</button>`
      + `</div></div>`;
  }

  /** The ask mode switch (aria-pressed on the current one). */
  function askSwitchHtml(current, attr) {
    const a = attr || "data-ask";
    return `<div class="dn-seg brw-ask" role="group" aria-label="When Dana asks first">`
      + ASK_MODES.map((m) => `<button type="button" class="dn-seg-btn" ${a}="${m.key}" aria-pressed="${m.key === current}" title="${esc(m.hint)}">${esc(m.label)}</button>`).join("")
      + `</div>`;
  }

  // ---------- steps: only what is new is drawn ----------

  const stepKey = (s) => `${s.at}|${s.kind}|${s.text}|${s.ok}`;
  /** How the shown steps `prev` become `next`: {append: [new steps]} when `next` continues them (its list is the
   *  last 60, so older ones may have dropped off the front), else {reset: true}. */
  function diffSteps(prev, next) {
    const a = (prev || []).map(stepKey);
    const b = (next || []).map(stepKey);
    if (!a.length) return { reset: true, append: [] };
    if (a.length === b.length && a.every((k, i) => k === b[i])) return { reset: false, append: [] };
    // The newest shown step's place in the new list; everything before it must be the tail of what is shown.
    const last = a[a.length - 1];
    for (let i = b.length - 1; i >= 0; i--) {
      if (b[i] !== last) continue;
      const n = Math.min(i + 1, a.length);
      let same = true;
      for (let j = 0; j < n; j++) if (b[i - j] !== a[a.length - 1 - j]) { same = false; break; }
      if (same) return { reset: false, append: (next || []).slice(i + 1), dropped: Math.max(0, a.length - (i + 1)) };
    }
    return { reset: true, append: [] };
  }

  /** The "Ask Dana to…" field: what it says and whether it takes text, by the session's task. */
  function askField(session, task) {
    if (!session) return { enabled: false, placeholder: "Ask Dana to…", label: "Start" };
    if (task && isActive(task)) return { enabled: false, placeholder: "Dana is working in this browser…", label: "Start" };
    if (task) return { enabled: true, placeholder: "Ask Dana to do more here…", label: "Go on" };
    return { enabled: true, placeholder: "Ask Dana to…", label: "Start" };
  }

  /** The stage's line under the session's name: the page, then who drives ("Your cart · Dana is browsing"). */
  const stageLine = (s) => (s ? `${pageLabel(s.page)} · ${s.control === "user" ? "You're in control" : "Dana is browsing"}` : "");

  /** The kicker under the title: "2 open · 1 needs you". */
  function kicker(ov) {
    if (!ov) return "";
    const lv = listView(ov);
    const parts = [];
    parts.push(ov.sessions.length ? `${ov.sessions.length} open` : "Nothing open");
    if (lv.waiting) parts.push(`${lv.waiting} need${lv.waiting === 1 ? "s" : ""} you`);
    return parts.join(" · ");
  }

  /** A profile name as typed: trimmed, at most 40 characters; "" when empty. */
  const profileName = (s) => String(s || "").trim().replace(/\s+/g, " ").slice(0, 40);

  globalThis.DanaBrowserCore = {
    ASK_MODES, askLabel, statusWords, statusLine, isActive, hostOf, sessionName, pageLabel, when,
    validPage, validSession, validTask, validProfile, validSettings, parseOverview, parseViewMessage, validInput,
    fit, mapPoint, modifiers, buttonName, mouseMessage, fingerDrag, wheelDelta, keyMessage, resizeMessage, addressUrl, backoff,
    taskOfSession, listView, pickSession, resolveArg,
    sessionRowHtml, taskRowHtml, stageLine, profileRowHtml, stepHtml, pendingHtml, askSwitchHtml, diffSteps, askField, kicker,
    profileName, esc, bdi,
  };
})();
