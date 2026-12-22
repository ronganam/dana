/* What Dana did — Settings → What Dana did: everything Dana did on its own and every approval, newest first.
 *
 *   GET  /api/actions/log?kind=&why=&outcome=&q=&before=&limit=   the user's log (core/action_log.py)
 *   PUT  /api/actions/log/settings {retention_days}               how long it is kept (whoever runs the server)
 *   POST /api/undo/{id}                                           a row's Undo while it is still possible
 *
 * A section per day ("Today", "Yesterday", "Thu 3 Dec") with a group of rows: the outcome's icon (done, a failure
 * in the error colour, waiting warm), the title, one supporting line (why · what came of it in words · the time)
 * and Undo as the one visible action while it is possible; the row's "⋯" shows
 * the details or only rows with the same why, and opens the job a job's row was for (why kind `jobs`:
 * "Job · <title>"). The views on top (All, On its own, Approvals, Didn't work) and a
 * search; "Show older" pages back. The header's "⋯" sets how long the log is kept (when the user may).
 * server/docs/agent-actions.md, "What Dana did".
 *
 * Two parts: DanaActionsCore (pure: view model, HTML; tested by tests/test_web_actions.mjs against
 * tests/fixtures/action_log_web.json) and the controller (window.DanaActions = {show, hide}; app-nav.js calls
 * them on tab switches).
 */
(() => {
  "use strict";

  const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const VIEWS = [
    { id: "all", label: "All", query: {} },
    { id: "own", label: "On its own", query: { kind: "action" } },
    { id: "approvals", label: "Approvals", query: { kind: "approval" } },
    { id: "failed", label: "Didn't work", query: { outcome: "failed" } },
  ];
  const KEEP = [30, 90, 180, 365, 730];
  // The outcome's role (docs/design.md, "Tokens"): done reads as done, a failure in the error colour, a waiting
  // approval warm (it needs you); a denial and no answer stay neutral. Each has its icon, so colour is never alone.
  const TONES = { done: "done", approved: "done", failed: "error", denied: "neutral", asked: "warm", no_answer: "neutral" };
  const ICONS = { done: "check", approved: "check", failed: "circle-x", denied: "ban", asked: "hourglass", no_answer: "clock" };
  const SURFACES = { web: "on the web", app: "in the app", phone: "on the phone", watch: "on the watch",
                     telegram: "on Telegram", live: "from a live activity", tablet: "on the tablet", tv: "on the TV",
                     mac: "on the Mac" };
  const WHY_WORDS = { chat: "Chats", watch: "Watches", job: "Scheduled work", event: "Events", live: "Live activities",
                      shortcut: "Learned phrases", agent: "Coding agents", connector: "Connected apps", jobs: "Jobs",
                      tap: "Answers you sent", background: "Background work" };

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  /** {date: "YYYY-MM-DD", time: "HH:MM", offset: minutes} of an ISO time, in its own zone (the server's). */
  function parts(iso) {
    const m = /^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})(?::\d{2})?(?:\.\d+)?(Z|([+-])(\d{2}):(\d{2}))?$/.exec(String(iso || ""));
    if (!m) return null;
    const offset = !m[3] || m[3] === "Z" ? 0 : (m[4] === "-" ? -1 : 1) * (Number(m[5]) * 60 + Number(m[6]));
    return { date: m[1], time: m[2], offset };
  }

  /** "Today" / "Yesterday" / "Thu 3 Dec" (with the year when it is not this year's) for an ISO time and now (ms). */
  function dayLabel(iso, nowMs) {
    const p = parts(iso);
    if (!p) return "";
    const today = new Date(nowMs + p.offset * 60000).toISOString().slice(0, 10);
    const yesterday = new Date(nowMs + p.offset * 60000 - 86400000).toISOString().slice(0, 10);
    if (p.date === today) return "Today";
    if (p.date === yesterday) return "Yesterday";
    const d = new Date(p.date + "T12:00:00Z");
    const year = p.date.slice(0, 4) !== today.slice(0, 4) ? ` ${p.date.slice(0, 4)}` : "";
    return `${DAYS[d.getUTCDay()]} ${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}${year}`;
  }

  // Why Dana did it, in words, by the why's kind (core/action_log.py WHY_KINDS); `jobs`: a job's run, its label the
  // job's title.
  const WHY_TEXT = {
    chat: () => "In a chat",
    watch: (label) => (label ? `Watch “${label}”` : "A watch"),
    job: () => "On a schedule",
    event: () => "When something happened",
    live: (label) => (label ? `From “${label}”` : "From a live activity"),
    shortcut: (label) => (label ? `Your phrase “${label}”` : "A learned phrase"),
    agent: (label) => label || "A coding agent",
    connector: (label) => (label ? `Connected app “${label}”` : "A connected app"),
    jobs: (label) => (label ? `Job · ${label}` : "A job"),
    tap: () => "You tapped Send",
  };

  /** Why Dana did it, in words. */
  function whyText(why) {
    const w = why || {};
    const words = Object.prototype.hasOwnProperty.call(WHY_TEXT, w.kind) ? WHY_TEXT[w.kind] : null;
    return words ? words(w.label || "") : "In the background";
  }

  /** What came of it, in words (with where an approval was answered). */
  function outcomeText(e) {
    const where = SURFACES[e.surface] || (e.surface ? `on ${e.surface}` : "");
    switch (e.outcome) {
      case "done": return "Done";
      case "failed": return "Didn't work";
      case "asked": return "Waiting for your OK";
      case "approved": return ["Approved", where, e.result === "for this session" ? "for the session" : ""].filter(Boolean).join(" ");
      case "denied": return ["Denied", where].filter(Boolean).join(" ");
      case "no_answer": return "Not answered";
      default: return e.outcome || "";
    }
  }

  // The kind of thing a why's ref names, for the why kinds whose ref a page opens (Dana.panel `opens`): a job's runs.
  const WHY_REFS = { jobs: "job" };

  /** What a row's why points at, {type, id} (a job: {type: "job", id: "12"}), or null. */
  function refOf(why) {
    const w = why || {};
    const type = Object.prototype.hasOwnProperty.call(WHY_REFS, w.kind) ? WHY_REFS[w.kind] : "";
    const id = w.ref === undefined || w.ref === null ? "" : String(w.ref);
    return type && /^[A-Za-z0-9_-]+$/.test(id) ? { type, id } : null;
  }

  /** The rows of a payload grouped by day: [{label, items: [{id, title, meta, tone, detail, result, tool, undo, why}]}]. */
  function groupsOf(entries, nowMs) {
    const groups = [];
    for (const e of entries || []) {
      if (!e || !e.id) continue;
      const label = dayLabel(e.at, nowMs);
      if (!groups.length || groups[groups.length - 1].label !== label) groups.push({ label, items: [] });
      const p = parts(e.at);
      groups[groups.length - 1].items.push({
        id: String(e.id), title: e.title || e.tool || "An action", tone: TONES[e.outcome] || "neutral",
        icon: ICONS[e.outcome] || "circle-dot", outcome: e.outcome || "",
        meta: [whyText(e.why), outcomeText(e), p ? p.time : ""].filter(Boolean),
        detail: e.detail || "", result: e.result && e.result !== "for this session" ? e.result : "",
        tool: e.tool || "", undo: e.undo && e.undo.id ? { id: String(e.undo.id), label: e.undo.label || "" } : null,
        why: (e.why && e.why.kind) || "background", kind: e.kind, ref: refOf(e.why),
      });
    }
    return groups;
  }

  /** The query string of a view, the why filter and a search. */
  function queryOf(view, why, q, before) {
    const found = VIEWS.find((v) => v.id === view) || VIEWS[0];
    const params = new URLSearchParams({ ...found.query, limit: "50" });
    if (why) params.set("why", why);
    if (q && q.trim()) params.set("q", q.trim());
    if (before) params.set("before", before);
    return params.toString();
  }

  /** The header menu's choices: how long to keep the log (the current one marked). */
  const keepChoices = (days) => KEEP.map((d) => ({ days: d, label: d % 365 === 0 ? `Keep ${d / 365} year${d === 365 ? "" : "s"}` : `Keep ${d} days`, current: d === days }));

  /** One row of a day's group: the outcome's icon tile, the title, one supporting line (why · what came of it ·
   *  the time; a failure's words in the error colour), Undo as the one pill while possible, and the "⋯". */
  function renderRow(item, ui) {
    const u = ui || {};
    const open = u.open === item.id;
    const status = u.status && u.status.id === item.id
      ? `<p class="act-status ${esc(u.status.tone)}" role="status" dir="auto">${esc(u.status.text)}</p>` : "";
    const undo = item.undo
      ? `<button type="button" class="dn-pill small" data-undo="${esc(item.undo.id)}" data-row="${esc(item.id)}"${u.busy === item.id ? " disabled" : ""}>Undo</button>` : "";
    const details = open ? `<div class="act-details" dir="auto">
          ${item.detail ? `<p class="act-detail">${esc(item.detail)}</p>` : ""}
          ${item.result ? `<p class="act-result"><span>Result</span> ${esc(item.result)}</p>` : ""}
          ${item.tool ? `<p class="act-tool">${esc(item.tool)}</p>` : ""}
        </div>` : "";
    const meta = item.meta.map((m, i) => `<bdi${i === 1 ? ` class="act-outcome ${esc(item.tone)}"` : ""}>${esc(m)}</bdi>`).join(" · ");
    return `<li class="dn-item act-row${open ? " open" : ""}" data-id="${esc(item.id)}" data-tone="${esc(item.tone)}">
        <span class="dn-item-lead act-lead ${esc(item.tone)}" aria-hidden="true"><i data-lucide="${esc(item.icon || "circle-dot")}"></i></span>
        <div class="dn-item-text act-text">
          <h3 class="dn-item-title act-title" dir="auto">${esc(item.title)}</h3>
          <p class="dn-item-sub act-meta">${meta}</p>
          ${details}${status}
        </div>
        <div class="dn-item-trail act-end">${undo}<button type="button" class="dn-overflow" data-more="${esc(item.id)}" aria-haspopup="menu" aria-expanded="false" aria-label="More for ${esc(item.title)}" title="More"><i data-lucide="more-horizontal"></i></button></div>
      </li>`;
  }

  /** The screen's body: a section per day with its group of rows, "Show older" when there is more, or one
   *  sentence of what the page is for (or that nothing matches). */
  function renderList(groups, ui) {
    const u = ui || {};
    if (!groups.length) {
      return `<p class="dn-empty">${u.filtered ? "Nothing matches this view. Try All, or other words."
        : "Nothing yet. When Dana acts on its own (a watch, a reminder's trigger, a button on a live activity, a phrase it learned) or asks for your OK, it is listed here."}</p>`;
    }
    return groups.map((g, i) => `<section class="dn-section act-day" aria-labelledby="act-d${i}">
        <div class="dn-section-head"><h2 class="dn-section-title" id="act-d${i}">${esc(g.label)}</h2><span class="dn-section-meta">${g.items.length}</span></div>
        <ul class="dn-group act-list">${g.items.map((it) => renderRow(it, u)).join("")}</ul>
      </section>`).join("")
      + (u.next ? `<button type="button" class="btn-text act-older" id="act-older"${u.loading ? " disabled" : ""}>${u.loading ? "Loading…" : "Show older"}</button>` : "");
  }

  const core = { VIEWS, WHY_WORDS, parts, dayLabel, whyText, refOf, outcomeText, groupsOf, queryOf, keepChoices, renderRow, renderList };
  (typeof window !== "undefined" ? window : globalThis).DanaActionsCore = core;
  if (typeof document === "undefined") return;

  // ---------- controller ----------
  const S = { visible: false, view: "all", why: "", q: "", entries: [], next: null, days: 180, canChange: false,
              loading: false, error: "", open: null, busy: null, status: null, loaded: false };
  const $ = (id) => document.getElementById(id);
  const icons = () => { try { window.lucide?.createIcons(); } catch (_) { /* ignore */ } };
  let seq = 0;
  let searchTimer = null;

  async function request(method, url, body) {
    try {
      const r = await fetch(url, { method, headers: body !== undefined ? { "Content-Type": "application/json" } : {},
                                   body: body !== undefined ? JSON.stringify(body) : undefined, cache: "no-store" });
      let data = null;
      try { data = await r.json(); } catch (_) { /* empty */ }
      return { status: r.status, body: data };
    } catch (_) {
      return { status: 0, body: null };
    }
  }

  function renderViews() {
    const el = $("act-views");
    if (!el) return;
    el.innerHTML = VIEWS.map((v) => `<button type="button" class="chip${v.id === S.view && !S.why ? " active" : ""}" data-view="${v.id}" aria-pressed="${v.id === S.view && !S.why}">${esc(v.label)}</button>`).join("")
      + (S.why ? `<button type="button" class="chip active" data-why-clear aria-pressed="true">${esc(WHY_WORDS[S.why] || S.why)} ×</button>` : "");
    const kicker = $("act-kicker");
    if (kicker) kicker.textContent = `Kept ${S.days} days`;
    $("act-keep")?.classList.toggle("hidden", !S.canChange);
  }

  function render() {
    renderViews();
    const el = $("act-list");
    if (!el) return;
    if (!S.loaded) {
      el.innerHTML = S.error ? `<p class="dn-empty">${esc(S.error)}</p>` : `<div class="act-skel dn-shimmer"></div>`;
      return;
    }
    el.innerHTML = (S.error ? `<p class="dn-empty act-error" role="status">${esc(S.error)}</p>` : "")
      + renderList(groupsOf(S.entries, Date.now()), { open: S.open, busy: S.busy, status: S.status, next: S.next,
                                                     loading: S.loading, filtered: S.view !== "all" || S.why || S.q.trim() });
    icons();
  }

  async function load(more) {
    const mine = ++seq;
    S.loading = true;
    if (more) render();
    const r = await request("GET", "/api/actions/log?" + queryOf(S.view, S.why, S.q, more ? S.next : ""));
    if (mine !== seq) return;
    S.loading = false;
    if (r.status === 200 && r.body) {
      S.entries = more ? S.entries.concat(r.body.entries || []) : (r.body.entries || []);
      S.next = r.body.next || null;
      S.days = r.body.retention_days || S.days;
      S.canChange = Boolean(r.body.can_change_retention);
      S.error = "";
      S.loaded = true;
    } else {
      S.error = "Couldn't load what Dana did. Try again in a moment.";
    }
    if (S.visible) render();
  }

  async function undo(id, row) {
    S.busy = row;
    render();
    const r = await request("POST", `/api/undo/${encodeURIComponent(id)}`);
    S.busy = null;
    S.status = r.status === 200
      ? { id: row, tone: "ok", text: `Undone: ${(r.body && r.body.label) || "done"}` }
      : { id: row, tone: "bad", text: (r.body && r.body.error) || "Couldn't undo it." };
    await load(false);
  }

  /** The page that opens what a row's why points at (Dana.panel `opens`; app-panels.js), or null. */
  const pageFor = (ref) => (ref && typeof panelOpening === "function" ? panelOpening(ref.type) : null);

  function rowMenu(button, id) {
    const e = S.entries.find((x) => x.id === id);
    if (!e) return;
    const why = (e.why && e.why.kind) || "background";
    const ref = refOf(e.why);
    const page = pageFor(ref);
    window.Dana.menu(button, [
      ...(page ? [{ label: `Open the ${ref.type}`, icon: "external-link", onSelect: () => window.danaSwitchTab?.(page, ref.id) }] : []),
      { label: S.open === id ? "Hide details" : "Show details", icon: "info", onSelect: () => { S.open = S.open === id ? null : id; render(); } },
      { label: `Only ${WHY_WORDS[why] || why}`, icon: "filter", disabled: S.why === why,
        onSelect: () => { S.why = why; S.open = null; load(false); } },
    ], { label: "Row actions" });
  }

  function keepMenu(button) {
    window.Dana.menu(button, keepChoices(S.days).map((c) => ({
      label: c.label, hint: c.current ? "Now" : "", disabled: c.current,
      onSelect: async () => {
        const r = await request("PUT", "/api/actions/log/settings", { retention_days: c.days });
        if (r.status === 200) S.days = r.body.retention_days;
        else S.error = (r.body && r.body.error) || "Couldn't change how long it is kept.";
        await load(false);
      },
    })), { label: "How long to keep it" });
  }

  function wire() {
    $("act-list")?.addEventListener("click", (ev) => {
      const u = ev.target.closest("[data-undo]");
      if (u && !S.busy) { undo(u.dataset.undo, u.dataset.row); return; }
      const m = ev.target.closest("[data-more]");
      if (m) { rowMenu(m, m.dataset.more); return; }
      if (ev.target.closest("#act-older")) load(true);
    });
    $("act-views")?.addEventListener("click", (ev) => {
      if (ev.target.closest("[data-why-clear]")) { S.why = ""; load(false); return; }
      const v = ev.target.closest("[data-view]");
      if (v) { S.view = v.dataset.view; S.why = ""; S.open = null; load(false); }
    });
    $("act-search")?.addEventListener("input", (ev) => {
      S.q = ev.target.value;
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => load(false), 250);
    });
    $("act-refresh")?.addEventListener("click", () => load(false));
    $("act-keep")?.addEventListener("click", (ev) => keepMenu(ev.currentTarget));
  }

  let wired = false;
  window.DanaActions = {
    show() {
      if (!wired && $("panel-actions")) { wire(); wired = true; }
      S.visible = true;
      S.status = null;
      render();
      load(false);
    },
    hide() {
      S.visible = false;
    },
  };
})();
