/* Messages — phone notifications, managed from the web (docs/notifications.md, "Web Inbox"; ../../docs/design.md).
 *
 * The list is the default view: sections of joined rows — Waiting for you, Worth knowing, Everything else — then
 * folded rows to what Dana suggests clearing and to Open loops. A row: the app's icon (its letter tile until
 * it loads), who it is from (dir="auto"), one supporting line, the time; one visible action (Done on what
 * needs you, Add on a suggestion, Wake / Restore in those views) and every other action in its "⋯" menu.
 * Other views (To clear, Snoozed, Dismissed, Your choices) are filter chips, a select on a phone. The Board is
 * the optional wide-screen view (board.js), reached by the List | Board switch from 840 px.
 *
 * Talks to the same endpoints as the Android app:
 *   GET  /api/notifications?status=&bucket=&q=     (+ counts)
 *   POST /api/notifications/status | /snooze       (dismiss / restore / snooze, each with Undo)
 *   POST /api/notifications/{id}/act               (press a button on the phone)
 *   GET  /api/notifications/requests/{rid}         (did the phone do it?)
 *   GET  /api/notifications/summaries | /apps      (AI summaries, per-app rules)
 *   GET  /api/suggestions?source=all               (tasks / events to create)
 *   GET  /api/notifications/choices                (Your choices; changed through /rules, /rule-suggestions,
 *                                                   /alert-kinds, each with an Undo)
 *   GET  /api/loops?state=open&limit=1             (the Open loops row's counts)
 *   GET  /api/phone/app-icons/{package}.png        (each app's icon, uploaded by the phone)
 * The pure part is DanaInboxCore (inbox-core.js). Mounted when opened; the count of people waiting on the navigation
 * kept fresh in the background.
 */
(() => {
  "use strict";

  const RULES = [
    { id: "none", label: "Dana decides", hint: "Sorted one by one." },
    { id: "important", label: "Always needs me", hint: "Always goes to Needs you." },
    { id: "alert", label: "Alert me", hint: "Needs you, and the full-screen alert on your phone." },
    { id: "mute", label: "Suggest clearing", hint: "Straight to To clear, without asking the model." },
  ];
  const POLL_MS = 20000;
  const C = () => window.DanaInboxCore;

  const store = (k, v) => { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (_) { return null; } };

  const S = {
    view: "inbox",
    q: "",
    group: store("ibx.group") === "1",
    items: [],
    counts: {},
    suggestions: [],
    summaries: null,
    loops: null,         // GET /api/loops counts
    apps: null,
    rules: [],
    openId: null,
    cursor: -1,
    selected: new Set(),
    anchor: null,
    suggAll: false,
    visible: false,
    loading: false,
    loadedOnce: false,
    actions: {},         // notification id → {state, text}
    replies: {},         // notification id → what its page shows around it {why, chat, suggest, draft} and the reply being written {typed, picked, writing, failed}
    choices: null,
  };

  let $ = {};
  let A = null;

  const EMAIL_PACKAGES = new Set(["com.google.android.gm", "com.microsoft.office.outlook"]);
  const canWatch = () => Boolean(A && A.me && (A.me.addons || []).includes("watches"));
  const watchThis = (n) => A.open("watches", { watch_this: {
    event_type: EMAIL_PACKAGES.has(n.package) ? "phone.email.received" : "phone.notification.received",
    id: n.id, label: n.title || n.text || "" } });
  let pollTimer = null;
  let searchTimer = null;
  let toastTimer = null;
  let opening = false;

  // ---------- helpers ----------
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const bdi = (s) => `<bdi>${esc(s)}</bdi>`;
  const icons = () => { try { window.lucide?.createIcons(); } catch (_) { /* ignore */ } };
  const PACKAGE_RE = /^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)+$/;
  const iconsShown = new Set();
  const iconsMissing = new Set();
  /** An app's 40 px tile: its icon over its letter (the letter stays when the icon fails). */
  const avatar = (pkg, name, cls = "") => {
    const p = String(pkg || "");
    const h = C().hue(p);
    const src = p.length <= 200 && PACKAGE_RE.test(p) && !iconsMissing.has(p) ? `/api/phone/app-icons/${p}.png` : "";
    return `<span class="ibx-avatar${cls ? ` ${cls}` : ""}${src && iconsShown.has(p) ? " loaded" : ""}" data-icon="${esc(p)}" style="--av:var(--${h}-tint);--av-text:var(--${h}-text)" aria-hidden="true">`
      + `<span class="ibx-letter">${esc(C().initials(name).slice(0, 1))}</span>${src ? `<img src="${esc(src)}" alt="" decoding="async">` : ""}</span>`;
  };
  function onIconEvent(e) {
    const tile = e.target.tagName === "IMG" && e.target.closest(".ibx-avatar");
    if (!tile) return;
    if (e.type === "load") { iconsShown.add(tile.dataset.icon); tile.classList.add("loaded"); return; }
    iconsMissing.add(tile.dataset.icon);
    iconsShown.delete(tile.dataset.icon);
    tile.classList.remove("loaded");
    e.target.remove();
  }
  const overflow = (label, act = "menu") => `<button type="button" class="dn-overflow" data-act="${act}" aria-haspopup="menu" aria-expanded="false" aria-label="More for ${esc(label)}" title="More"><i data-lucide="more-horizontal" aria-hidden="true"></i></button>`;

  async function api(path, opts = {}) {
    const init = { method: opts.method || "GET", headers: {} };
    if (opts.body !== undefined) { init.method = opts.method || "POST"; init.headers["Content-Type"] = "application/json"; init.body = JSON.stringify(opts.body); }
    const r = await fetch(path, init);
    let data = null;
    try { data = await r.json(); } catch (_) { /* empty */ }
    if (!r.ok) { const e = new Error((data && (data.message || data.error)) || `HTTP ${r.status}`); e.status = r.status; throw e; }
    return data;
  }

  const appName = (n) => C().appName(n);
  const who = (n) => [n.sender, n.conversation && n.conversation !== n.sender ? n.conversation : null].filter(Boolean).join(" · ");
  const pendingSuggs = (n) => (n.suggestions || []).filter((s) => s.status === "pending");
  const viewDef = () => C().VIEWS.find((v) => v.id === S.view) || C().VIEWS[0];
  const isActiveView = () => S.view === "inbox" || S.view === "dismiss";
  const when = (iso) => C().whenLabel(iso, Date.now());

  // ---------- data ----------
  async function load({ quiet = false } = {}) {
    if (S.view === "choices") return loadChoices({ quiet });
    if (S.loading) return;
    S.loading = true;
    if (!quiet && !S.loadedOnce) renderList();
    try {
      const params = new URLSearchParams({ ...viewDef().q, limit: "300" });
      if (S.q) params.set("q", S.q);
      const wantSugg = S.view === "inbox";
      const [list, sugg, loops] = await Promise.all([
        api(`/api/notifications?${params}`),
        wantSugg ? api("/api/suggestions?status=pending&source=all").catch(() => null) : Promise.resolve(null),
        wantSugg ? api("/api/loops?state=open&limit=1").catch(() => null) : Promise.resolve(null),
      ]);
      S.items = list.items || [];
      S.counts = list.counts || {};
      S.suggestions = Array.isArray(sugg) ? sugg : sugg ? (sugg.items || sugg.suggestions || []) : [];
      if (loops) S.loops = loops.counts || null;
      const ids = new Set(S.items.map((n) => n.id));
      for (const id of [...S.selected]) if (!ids.has(id)) S.selected.delete(id);
      S.loadedOnce = true;
      setBadge();
    } catch (e) {
      if (!quiet) toast(`Couldn't load your messages: ${e.message}`);
    } finally {
      S.loading = false;
    }
    renderAll();
    if (isActiveView()) loadSummaries(false, opening);
    opening = false;
  }

  async function loadChoices({ quiet = false } = {}) {
    try {
      S.choices = await api("/api/notifications/choices");
      S.loadedOnce = true;
    } catch (e) {
      if (!quiet) toast(`Couldn't load your choices: ${e.message}`);
    }
    renderAll();
  }

  async function loadSummaries(refresh = false, opened = false) {
    try {
      S.summaries = await api(`/api/notifications/summaries${refresh ? "?refresh=1" : opened ? "?open=1" : ""}`);
      renderList({ keepScroll: true });
      if (S.summaries.refreshing && S.visible) setTimeout(() => S.visible && loadSummaries(), 5000);
    } catch (_) { /* summaries are optional */ }
  }

  async function loadApps() {
    try {
      const d = await api("/api/notifications/apps");
      S.apps = {};
      for (const a of d.apps || []) S.apps[a.package] = a;
      S.rules = d.rules || [];
    } catch (_) { S.apps = S.apps || {}; }
  }

  function ruleFor(pkg) {
    const r = (S.rules || []).find((x) => x.package === pkg && !x.sender);
    if (r) return r.action;
    const a = S.apps && S.apps[pkg];
    return (a && (a.rule?.action || a.rule)) || "none";
  }

  /** The place's badge: people waiting for an answer, not notifications (the day's own count, docs/day.md). */
  async function setBadge() {
    try { A?.badge(((await api("/api/now")).notifications || {}).people || 0); } catch (_) { /* offline */ }
  }
  function pollBadge() {
    if (!S.visible && !document.hidden) setBadge();
  }

  // ---------- the list ----------
  /** The sections on screen: the default view's (core.sections), else one for the view; grouped by app, a
   *  section per app. */
  function screenSections() {
    if (S.view === "inbox") {
      const out = C().sections(S.items, S.q ? [] : S.suggestions);
      if (!S.group) return out;
      const apps = C().byApp(S.items.filter((n) => n.bucket !== "dismiss"));
      const secs = S.suggestions.length && !S.q ? [{ key: "suggest", title: "Dana suggests", items: [], suggestions: S.suggestions }] : [];
      return { sections: [...apps.map((g) => ({ key: `app:${g.pkg}`, title: g.name, items: g.items, pkg: g.pkg })), ...secs], clear: out.clear };
    }
    if (!S.items.length) return { sections: [], clear: 0 };
    const title = { dismiss: "Dana suggests clearing", snoozed: "Snoozed", history: "Dismissed" }[S.view] || viewDef().label;
    if (S.group) return { sections: C().byApp(S.items).map((g) => ({ key: `app:${g.pkg}`, title: g.name, items: g.items, pkg: g.pkg })), clear: 0 };
    return { sections: [{ key: S.view, title, items: S.items }], clear: 0 };
  }
  const rows = () => C().order(screenSections().sections);

  function renderAll() {
    renderViews();
    const waiting = S.view === "inbox" && !S.q ? C().sections(S.items).sections.find((s) => s.key === "needs") : null;
    $.kicker.textContent = C().kicker(S.counts, S.suggestions.length, waiting?.items.length || 0);
    renderList({ keepScroll: true });
    renderBulk();
    renderDetail();
  }

  function renderViews() {
    const views = C().VIEWS;
    $.views.innerHTML = views.map((v) => {
      const n = v.count && v.id !== "inbox" ? S.counts[v.count] : null;
      return `<button type="button" class="chip${v.id === S.view ? " active" : ""}" role="tab" aria-selected="${v.id === S.view}" data-view="${v.id}">${esc(v.label)}${n ? ` <span class="n">${n}</span>` : ""}</button>`;
    }).join("");
    $.viewSelect.innerHTML = views.map((v) => {
      const n = v.count && v.id !== "inbox" ? S.counts[v.count] : null;
      return `<option value="${v.id}"${v.id === S.view ? " selected" : ""}>${esc(v.label)}${n ? ` · ${n}` : ""}</option>`;
    }).join("");
  }

  function summaryPoints(entry) {
    const pts = (entry && (entry.points || (entry.summary || "").split("\n"))) || [];
    const clean = pts.map((p) => String(p).replace(/^[-•*]\s*/, "").trim()).filter(Boolean);
    if (!clean.length) return "";
    return `<ul class="ibx-points${entry.stale ? " stale" : ""}">${clean.map((p) => `<li dir="auto">${esc(p)}</li>`).join("")}</ul>`;
  }

  /** A notification's row (docs/design.md, "Group and rows"). */
  function rowHtml(n, sectionKey) {
    const sel = S.selected.has(n.id);
    const t = C().rowText(n);
    const lineBits = [];
    if (n.priority === "urgent") lineBits.push(`<span class="ibx-urgent">Urgent</span>`);
    if (S.view === "snoozed" && n.snoozed_until) lineBits.push(`<span>Back ${esc(when(n.snoozed_until))}</span>`);
    if (S.view === "history" && n.removed_reason) lineBits.push(`<span>${esc(n.removed_reason)}</span>`);
    const sug = pendingSuggs(n)[0];
    lineBits.push(`<span dir="auto">${esc(t.line)}</span>`);
    const pill = sectionKey === "needs" ? `<button type="button" class="dn-pill small" data-act="dismiss" title="Done (e)">Done</button>`
      : S.view === "snoozed" ? `<button type="button" class="dn-pill small" data-act="unsnooze">Wake now</button>`
        : S.view === "history" ? `<button type="button" class="dn-pill small" data-act="restore">Restore</button>` : "";
    return `<div class="ibx-row dn-item${sel ? " selected" : ""}${S.openId === n.id ? " open" : ""}" data-id="${esc(n.id)}" role="option" aria-selected="${sel || S.openId === n.id}">
      <span class="ibx-lead">${avatar(n.package, appName(n))}<span class="ibx-check" data-act="select" role="checkbox" aria-checked="${sel}" aria-label="Select" title="Select (x)"></span></span>
      <div class="dn-item-text">
        <div class="ibx-line1"><span class="dn-item-title ibx-title" dir="auto">${esc(t.title)}</span><span class="ibx-time">${esc(C().timeLabel(n.posted_at, Date.now()))}</span></div>
        <div class="dn-item-sub ibx-sub" dir="auto">${lineBits.join('<span class="ibx-dot" aria-hidden="true"> · </span>')}</div>
        ${sug ? `<div class="ibx-hasugg" dir="auto"><i data-lucide="sparkles" aria-hidden="true"></i>${esc(sug.payload?.title || "A suggestion")}</div>` : ""}
      </div>
      <div class="dn-item-trail">${pill}${overflow(t.title)}</div>
    </div>`;
  }

  function suggHtml(s) {
    const t = C().suggText(s, Date.now());
    const p = s.payload || {};
    return `<div class="ibx-row ibx-sugg dn-item" data-sugg="${esc(s.id)}">
      <span class="dn-item-lead ibx-sugg-lead" style="--h:var(--${s.kind === "event" ? "sky" : "plum"})" aria-hidden="true"><i data-lucide="${s.kind === "event" ? "calendar-plus" : "bell-plus"}"></i></span>
      <div class="dn-item-text">
        <div class="dn-item-title ibx-title" dir="auto">${esc(t.title)}</div>
        <div class="dn-item-sub ibx-sub" dir="auto">${esc(t.line)}</div>
        ${p.evidence ? `<div class="ibx-ev" dir="auto">${esc(p.evidence)}</div>` : ""}
      </div>
      <div class="dn-item-trail"><button type="button" class="dn-pill small" data-act="sugg-accept">${esc(t.action)}</button>${overflow(t.title, "sugg-menu")}</div>
    </div>`;
  }

  function sectionHead(title, meta, extra = "") {
    return `<div class="dn-section-head"><h2 class="dn-section-title">${esc(title)}</h2>${meta ? `<span class="dn-section-meta">${esc(meta)}</span>` : ""}${extra}</div>`;
  }

  function emptyHtml() {
    if (!S.loadedOnce) return `<div class="ibx-skel" aria-hidden="true"><div class="dn-shimmer"></div><div class="dn-shimmer"></div><div class="dn-shimmer"></div></div><p class="nav-sr-only" role="status">Loading</p>`;
    if (S.q) return `<p class="dn-empty">Nothing matches “${bdi(S.q)}”. Search looks at the app, the sender and the text.</p>`;
    const msg = {
      inbox: "No messages. Notifications from your phone show here.",
      dismiss: "Nothing to clear. What Dana thinks is safe to clear shows here.",
      snoozed: "Nothing snoozed. A snoozed notification waits here until its time.",
      history: "Nothing dismissed lately.",
      choices: "Loading…",
    }[S.view];
    return `<p class="dn-empty">${esc(msg)}</p>`;
  }

  // "Your choices": what the user decided (and what Dana stopped on its own), each with one action to change it.
  function choiceRow(pkg, app, title, meta, act, label, data, more = false) {
    const attrs = Object.entries(data).map(([k, v]) => `data-${k}="${esc(v)}"`).join(" ");
    return `<div class="ibx-row ibx-choice dn-item" ${attrs}>
      <span class="ibx-lead">${avatar(pkg, app)}</span>
      <div class="dn-item-text">
        <div class="dn-item-title ibx-title" dir="auto">${esc(title)}</div>
        ${meta ? `<div class="dn-item-sub ibx-sub" dir="auto">${esc(meta)}</div>` : ""}
      </div>
      <div class="dn-item-trail"><button type="button" class="dn-pill small" data-act="${act}">${esc(label)}</button>
        ${more ? overflow(title, "choice-menu") : ""}</div>
    </div>`;
  }

  function choicesHtml() {
    const c = S.choices;
    if (!c) return emptyHtml();
    const name = (x) => x.sender ? `${x.sender} · ${x.app}` : x.app;
    let html = "";
    if (c.offers?.length) {
      html += `<section class="dn-section">${sectionHead("Dana suggests keeping quiet", String(c.offers.length))}<div class="dn-group">`
        + c.offers.map((o) => choiceRow(o.package, o.app, name(o), o.reason, "offer-accept", "Keep quiet",
          { package: o.package, sender: o.sender || "" }, true)).join("") + `</div></section>`;
    }
    if (c.alerts?.length) {
      html += `<section class="dn-section">${sectionHead("Alerts", String(c.alerts.length))}<div class="dn-group">`
        + c.alerts.map((a) => choiceRow(a.package, a.app, a.message, a.state === "stopped" ? "Dana stopped these alerts" : "You turned these alerts back on",
          a.state === "stopped" ? "alert-again" : "alert-stop", a.state === "stopped" ? "Alert again" : "Stop alerting",
          { package: a.package, category: a.category })).join("") + `</div></section>`;
    }
    const quiet = c.quiet || [];
    html += `<section class="dn-section">${sectionHead("Kept quiet", quiet.length ? String(quiet.length) : "")}`
      + (quiet.length
        ? `<div class="dn-group">${quiet.map((q) => choiceRow(q.package, q.app, name(q), q.sender ? "This conversation goes to To clear" : "Everything from this app goes to To clear",
          "quiet-undo", "Let Dana decide", { package: q.package, sender: q.sender || "" })).join("")}</div>`
        : `<p class="dn-empty">Apps and conversations you keep quiet show here, to change later.</p>`)
      + `</section>`;
    return html;
  }

  async function choiceAction(act, row, btn) {
    const d = row.dataset;
    const undoBy = (id) => id ? async () => { await api(`/api/undo/${id}`, { method: "POST" }); loadChoices({ quiet: true }); } : null;
    try {
      let r = null;
      if (act === "choice-menu") {
        return A.menu(btn, [{ label: "Don't suggest this", icon: "x", onSelect: () => choiceAction("offer-decline", row, btn) }],
          { label: "Suggestion actions" });
      }
      if (act === "offer-accept" || act === "offer-decline") {
        r = await api("/api/notifications/rule-suggestions", { body: { package: d.package, sender: d.sender, accept: act === "offer-accept" } });
      } else if (act === "quiet-undo") {
        r = await api("/api/notifications/rules", { body: { package: d.package, sender: d.sender, action: "none", apply: true } });
      } else if (act === "alert-again" || act === "alert-stop") {
        r = await api("/api/notifications/alert-kinds", { body: { package: d.package, category: d.category, state: act === "alert-again" ? "alerting" : "stopped" } });
      } else return;
      toast(r.message || "Done", undoBy(r.undo_id));
    } catch (e) { toast(`Couldn't change that: ${e.message}`, null, true); }
    loadChoices({ quiet: true });
  }

  /** The folded rows after the sections: what Dana suggests clearing, Open loops. */
  function moreRows(clear) {
    const out = [];
    if (clear) out.push(`<button type="button" class="dn-item ibx-more" data-act="goto-clear">
        <span class="dn-item-lead" aria-hidden="true"><i data-lucide="sparkles"></i></span>
        <span class="dn-item-text"><span class="dn-item-title">To clear</span><span class="dn-item-sub">${clear} Dana thinks are safe to clear</span></span>
        <span class="dn-item-trail"><i data-lucide="chevron-right" aria-hidden="true"></i></span></button>`);
    const l = S.loops;
    if (l) {
      const sub = C().loopKicker(l);
      out.push(`<button type="button" class="dn-item ibx-more" data-act="goto-loops">
        <span class="dn-item-lead" aria-hidden="true"><i data-lucide="repeat"></i></span>
        <span class="dn-item-text"><span class="dn-item-title">Open loops</span><span class="dn-item-sub">${esc(sub)}</span></span>
        <span class="dn-item-trail"><i data-lucide="chevron-right" aria-hidden="true"></i></span></button>`);
    }
    return out.length ? `<section class="dn-section ibx-more-sec"><div class="dn-group">${out.join("")}</div></section>` : "";
  }

  function renderList({ keepScroll = false } = {}) {
    if (!$.list) return;
    const top = $.list.scrollTop;
    let html = "";
    if (S.view === "choices") {
      $.list.innerHTML = `<div class="ibx-sections">${choicesHtml()}</div>`;
      if (keepScroll) $.list.scrollTop = top;
      icons();
      return;
    }
    const sums = S.summaries;
    if (S.view === "inbox" && !S.q && sums && sums.overall && (sums.overall.points?.length || sums.overall.summary)) {
      const pts = summaryPoints(sums.overall);
      if (pts) html += `<section class="dn-section">${sectionHead("At a glance", sums.refreshing ? "Updating" : "")}<div class="dn-group"><div class="ibx-glance">${pts}</div></div></section>`;
    }
    const { sections, clear } = screenSections();
    if (!sections.length) html += emptyHtml();
    for (const s of sections) {
      const sugg = s.suggestions || [];
      if (sugg.length) {
        const shown = S.suggAll ? sugg : sugg.slice(0, 3);
        const more = sugg.length - shown.length;
        const dismissAll = sugg.length > 1 ? `<button type="button" class="ibx-link" data-act="sugg-dismiss-all">Dismiss the suggestions</button>` : "";
        html += `<section class="dn-section" data-sec="${esc(s.key)}">${sectionHead(s.title, String(s.items.length + sugg.length), dismissAll)}
          ${s.items.length ? `<div class="dn-group" role="listbox" aria-label="${esc(s.title)}" aria-multiselectable="true">${s.items.map((n) => rowHtml(n, "needs")).join("")}</div>` : ""}
          <div class="dn-group" aria-label="Dana suggests">${shown.map(suggHtml).join("")}${more > 0 ? `<button type="button" class="dn-item ibx-showmore" data-act="sugg-more"><span class="dn-item-text"><span class="ibx-showmore-label">Show ${more} more</span></span></button>` : ""}</div></section>`;
        continue;
      }
      const sumEntry = s.pkg && !S.q ? sums?.apps?.[s.pkg] : null;
      const groupDismiss = s.pkg && isActiveView() ? `<button type="button" class="ibx-link" data-act="group-dismiss" data-pkg="${esc(s.pkg)}">Dismiss all</button>`
        : s.key === "dismiss" ? `<button type="button" class="ibx-link" data-act="dismiss-bucket">Dismiss all ${s.items.length}</button>` : "";
      html += `<section class="dn-section" data-sec="${esc(s.key)}">${sectionHead(s.title, String(s.items.length), groupDismiss)}
        ${sumEntry ? `<div class="ibx-appsum">${summaryPoints(sumEntry)}</div>` : ""}
        <div class="dn-group" role="listbox" aria-label="${esc(s.title)}" aria-multiselectable="true">${s.items.map((n) => rowHtml(n, s.key === "know" ? "needs" : s.key)).join("")}</div></section>`;
    }
    if (S.view === "inbox" && !S.q) html += moreRows(clear);
    $.list.innerHTML = `<div class="ibx-sections">${html}</div>`;
    $.root.classList.toggle("selecting", S.selected.size > 0);
    if (keepScroll) $.list.scrollTop = top;
    markCursor();
    icons();
  }

  function markCursor() {
    const list = rows();
    const id = list[S.cursor]?.id;
    $.list.querySelectorAll(".ibx-row.cursor").forEach((r) => r.classList.remove("cursor"));
    if (id) $.list.querySelector(`.ibx-row[data-id="${CSS.escape(id)}"]`)?.classList.add("cursor");
  }

  function renderBulk() {
    const n = S.selected.size;
    $.bulk.classList.toggle("hidden", n === 0);
    $.root.classList.toggle("selecting", n > 0);
    if (!n) { $.bulk.innerHTML = ""; return; }
    const act = isActiveView();
    $.bulk.innerHTML = `<button type="button" class="icon-btn" data-act="select-clear" title="Clear the selection (Esc)"><i data-lucide="x"></i></button>
      <span class="count">${n} selected</span>
      <button type="button" class="btn-text" data-act="select-all">Select all</button>
      ${act ? `<button type="button" class="btn-tonal" data-act="bulk-snooze"><i data-lucide="clock"></i>Snooze</button>
      <button type="button" class="btn-primary" data-act="bulk-dismiss"><i data-lucide="check"></i>Dismiss</button>` : ""}
      ${S.view === "snoozed" ? `<button type="button" class="btn-primary" data-act="bulk-unsnooze"><i data-lucide="bell-ring"></i>Wake now</button>` : ""}
      ${S.view === "history" ? `<button type="button" class="btn-primary" data-act="bulk-restore"><i data-lucide="undo-2"></i>Restore</button>` : ""}`;
    icons();
  }

  // ---------- detail ----------
  function current() { return S.items.find((n) => n.id === S.openId) || null; }

  /** What the notification is, in words: "Needs you · Urgent · Group chat · Alerted on your phone". */
  function statusLine(n, why) {
    const bits = [{ needs_you: "Needs you", dismiss: "Dana suggests clearing it", normal: "Can wait" }[n.bucket] || ""];
    if (why) bits.push(why);   // says more than its priority and kind
    else if (n.priority === "urgent") bits.push("Urgent");
    else if (n.priority === "important") bits.push("Important");
    if (n.category && !why) bits.push(n.category.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase()));
    if (n.is_group) bits.push("Group chat");
    if (n.escalated) bits.push("Alerted on your phone");
    if (n.snoozed_until) bits.push(`Snoozed until ${when(n.snoozed_until)}`);
    if (n.triage_status === "failed") bits.push("Dana couldn't sort it");
    else if (n.triage_status && !["done", "skipped"].includes(n.triage_status)) bits.push("Not sorted yet");
    return bits.filter(Boolean).join(" · ");
  }

  function renderDetail() {
    const n = current();
    $.root.classList.toggle("detail-open", !!n);
    const typing = document.activeElement && $.detail.contains(document.activeElement) ? document.activeElement : null;
    const at = typing && typing.name === "text" ? { id: typing.closest("[data-id]")?.dataset.id, from: typing.selectionStart, to: typing.selectionEnd } : null;
    const spot = typing && A.draft.spot(typing);
    if (!n) {
      const c = S.counts;
      $.detail.innerHTML = `<div class="ibx-pick"><p class="dn-empty center">${c.active ? `Pick a notification to see all of it.` : "Nothing to show."}
        <span class="ibx-pick-keys">Press <kbd>?</kbd> for keyboard shortcuts.</span></p></div>`;
      return;
    }
    const sug = pendingSuggs(n);
    const sig = n.signals || {};
    const r = S.replies[n.id] || (S.replies[n.id] = {});
    if (!r.loaded) { r.loaded = true; loadAround(n.id); }
    const reply = isActiveView() ? replyHtml(n, r) : "";
    const before = C().earlier(n, r.chat);
    const acts = isActiveView()
      ? `<button type="button" class="${reply ? "btn-tonal" : "btn-primary"}" data-act="dismiss"><i data-lucide="check"></i>Done</button>
         <button type="button" class="btn-tonal" data-act="snooze"><i data-lucide="clock"></i>Snooze</button>
         <button type="button" class="btn-text" data-act="ask"><i data-lucide="sparkles"></i>Ask Dana</button>`
      : S.view === "snoozed"
        ? `<button type="button" class="btn-primary" data-act="unsnooze"><i data-lucide="bell-ring"></i>Wake now</button>
           <button type="button" class="btn-tonal" data-act="dismiss"><i data-lucide="check"></i>Dismiss</button>`
        : `<button type="button" class="btn-primary" data-act="restore"><i data-lucide="undo-2"></i>Back to Messages</button>`;
    const sigs = Object.entries(sig).sort((a, b) => (Number(b[1]) || 0) - (Number(a[1]) || 0));

    $.detail.innerHTML = `<article class="ibx-detail" data-id="${esc(n.id)}">
      <header class="ibx-dhead">
        <button type="button" class="icon-btn ibx-close" data-act="close" title="Back" aria-label="Back to the list"><i data-lucide="arrow-left"></i></button>
        ${avatar(n.package, appName(n))}
        <div class="ibx-dwho"><div class="ibx-dapp">${esc(appName(n))}</div><div class="ibx-dsub">${[who(n), when(n.posted_at)].filter(Boolean).map(bdi).join(" · ")}</div></div>
        ${overflow(n.title || appName(n), "detail-menu")}
      </header>
      ${n.title ? `<h2 class="ibx-dtitle" dir="auto">${esc(n.title)}</h2>` : ""}
      <p class="ibx-dstatus">${esc(statusLine(n, r.why))}</p>
      ${before.length ? `<div class="now-chat" aria-label="Earlier">${before.map((m) => `<div class="now-msg${m.mine ? " mine" : ""}" dir="auto">${m.who ? `<span class="now-who">${esc(m.who)}</span>` : ""}<span>${esc(m.text)}</span></div>`).join("")}</div>` : ""}
      ${n.task && n.task.title ? `<p class="ibx-note">On your reminders: ${bdi(n.task.title)}</p>` : ""}
      ${n.text ? `<div class="ibx-body" dir="auto">${esc(n.text)}</div>` : ""}
      ${n.sub_text ? `<p class="ibx-note" dir="auto">${esc(n.sub_text)}</p>` : ""}
      ${n.transcript ? `<section class="dn-section"><div class="dn-section-head"><h3 class="dn-section-title">Voice note</h3></div><div class="ibx-body ibx-quote" dir="auto">${esc(n.transcript)}</div></section>` : ""}
      ${reply}
      <div class="ibx-btns ibx-dacts">${acts}${phoneButtons(n)}</div>
      ${phoneStatus(n)}
      ${sug.length ? `<section class="dn-section"><div class="dn-section-head"><h3 class="dn-section-title">Dana suggests</h3></div><div class="dn-group">${sug.map(suggHtml).join("")}</div></section>` : ""}
      ${sigs.length ? `<section class="dn-section"><div class="dn-section-head"><h3 class="dn-section-title">Why Dana sorted it this way</h3></div><div class="ibx-signals">
        ${sigs.map(([k, v]) => { const p = Math.round(Math.max(0, Math.min(1, Number(v) || 0)) * 100); return `<span>${esc(k.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase()))}</span><span class="ibx-meter" role="img" aria-label="${p > 66 ? "Strong" : p > 33 ? "Some" : "Weak"}"><i style="width:${p}%"></i></span>`; }).join("")}
      </div></section>` : ""}
    </article>`;
    icons();
    const field = at && at.id === n.id && $.detail.querySelector("[name=text]");
    if (field) { field.focus({ preventScroll: true }); field.setSelectionRange(at.from, at.to); }
    else if (spot) A.draft.focus(spot);
  }

  /** The reply, right under the message: the one Dana suggests (its two answers, Write another), whole and ready to change.
   *  One Dana can send in its chat is the shared block (static/app-draft.js); any other goes out by the phone's own Reply button. */
  function replyHtml(n, r) {
    if (r.draft && r.draft.loop_id) return `<div class="ibx-answer">${A.draft.html(r.draft)}</div>`;
    const button = n.on_phone ? (n.actions || []).find((a) => a.reply) : null;
    const copy = !button && r.draft;   // gone from the phone's shade: nothing can carry it, so it is copied
    const more = (label) => (r.suggest ? `<button type="button" class="btn-text" data-act="reply-more"${r.writing ? " disabled" : ""}>${label}</button>` : "");
    const failed = r.failed ? `<p class="dn-draft-err" role="alert">${esc(r.failed)}</p>` : "";
    const v = C().replyView(r);
    if (!button && !copy) return r.suggest ? `<div class="ibx-answer">${failed}${more(v.more)}</div>` : "";
    const busy = S.actions[n.id]?.state === "pending" ? " disabled" : "";
    const label = `Your reply to ${who(n) || appName(n)}`;
    return `<form class="ibx-answer dn-draft" data-act="${copy ? "reply-copy" : "reply"}" data-action="${esc(button ? button.title : "")}" data-id="${esc(n.id)}">
      ${v.options.length ? `<div class="dn-seg" role="group" aria-label="Which answer">${v.options.map((o, i) =>
        `<button type="button" class="dn-seg-btn" data-act="reply-pick" data-i="${i}" aria-pressed="${i === (r.picked || 0)}"><span dir="auto">${esc(o.label)}</span></button>`).join("")}</div>` : ""}
      <textarea class="form-control" name="text" dir="auto" rows="2" maxlength="2000" placeholder="Write a reply" aria-label="${esc(label)}"${busy}>${esc(v.text)}</textarea>
      ${r.draft && (r.draft.missing || []).length ? `<p class="dn-draft-missing">You need to add: <bdi>${r.draft.missing.map(esc).join("</bdi>, <bdi>")}</bdi></p>` : ""}
      ${failed}
      <div class="dn-draft-acts"><button class="dn-pill solid" type="submit"${busy || (v.text.trim() ? "" : " disabled")}>${copy ? "Copy" : "Send"}</button>${more(v.more)}</div>
    </form>`;
  }

  /** What the phone can do with it from here: open it, press the app's own buttons. */
  function phoneButtons(n) {
    if (!n.on_phone) return "";
    const busy = S.actions[n.id]?.state === "pending" ? "disabled" : "";
    return `<button type="button" class="btn-tonal" data-act="phone" data-action="open" ${busy}><i data-lucide="smartphone"></i>Open on phone</button>
      ${(n.actions || []).filter((a) => !a.reply).map((a) => `<button type="button" class="btn-tonal" data-act="phone" data-action="${esc(a.title)}" ${busy} dir="auto">${esc(a.title)}</button>`).join("")}`;
  }

  function phoneStatus(n) {
    const st = S.actions[n.id];
    return st ? `<p class="ibx-status ${st.state === "done" ? "ok" : st.state === "pending" ? "" : "err"}" role="${st.state === "failed" ? "alert" : "status"}">${esc(st.text)}</p>` : "";
  }

  /** What the page of `id` shows around it; one person who waits gets a reply suggested as it opens. */
  async function loadAround(id) {
    let d;
    try { d = await api(`/api/notifications/${encodeURIComponent(id)}`); } catch (_) { return; }   // the message itself is there
    const r = S.replies[id] = { ...S.replies[id], why: d.why, chat: d.chat || [], suggest: d.suggest || "" };
    if (d.draft && !r.writing) r.draft = d.draft;
    if (S.openId === id) renderDetail();
    if (r.suggest === "auto" && !r.draft && !r.asked) suggest(id, false);
  }

  async function suggest(id, byTap) {
    const r = S.replies[id] || (S.replies[id] = {});
    if (r.writing) return;
    Object.assign(r, { writing: true, asked: true, failed: "" });
    if (S.openId === id) renderDetail();
    try {
      const out = await api(`/api/notifications/${encodeURIComponent(id)}/reply-draft`, { body: byTap && r.draft ? { another: true } : {} });
      // What the user wrote meanwhile stays; asked for by hand, the new one takes its place.
      Object.assign(r, { draft: out.block, picked: 0 }, byTap || !(r.typed || "").trim() ? { typed: undefined } : {});
    } catch (e) { if (byTap) r.failed = e.message; }
    r.writing = false;
    if (S.openId === id) renderDetail();
  }

  function ruleMenu(anchor, n) {
    const now = ruleFor(n.package);
    A.menu(anchor, RULES.map((r) => ({ label: r.label, icon: r.id === now ? "circle-check" : "circle", hint: r.id === now ? "Now" : "", onSelect: () => r.id !== now && setRule(n.package, r.id) })),
      { label: `Notifications from ${appName(n)}` });
  }

  // ---------- actions ----------
  function open(id, { focusList = false } = {}) {
    S.openId = id;
    const i = rows().findIndex((n) => n.id === id);
    if (i >= 0) S.cursor = i;
    $.list.querySelectorAll(".ibx-row.open").forEach((r) => { r.classList.remove("open"); r.setAttribute("aria-selected", String(S.selected.has(r.dataset.id))); });
    const el = id && $.list.querySelector(`.ibx-row[data-id="${CSS.escape(id)}"]`);
    el?.classList.add("open");
    el?.setAttribute("aria-selected", "true");
    el?.scrollIntoView({ block: "nearest" });
    markCursor();
    if (S.replies[id]) S.replies[id].loaded = false;   // opened again: read again
    renderDetail();
    if (focusList) $.list.focus({ preventScroll: true });
    if (id && !S.apps) loadApps();
  }

  function removeLocal(ids) {
    const set = new Set(ids);
    const list = rows();
    let next = null;
    if (S.openId && set.has(S.openId)) {
      const i = list.findIndex((n) => n.id === S.openId);
      next = list.slice(i + 1).find((n) => !set.has(n.id)) || list.slice(0, i).reverse().find((n) => !set.has(n.id)) || null;
    }
    S.items = S.items.filter((n) => !set.has(n.id));
    ids.forEach((id) => S.selected.delete(id));
    if (S.openId && set.has(S.openId)) S.openId = window.innerWidth > 900 && next ? next.id : null;
    S.cursor = Math.min(S.cursor, rows().length - 1);
    renderList({ keepScroll: true });
    renderBulk();
    renderDetail();
  }

  /** The row(s) complete and fold away first (Dana.motion.complete), then the list redraws. */
  async function leave(ids) {
    const els = ids.map((id) => $.list.querySelector(`.ibx-row[data-id="${CSS.escape(id)}"]`)).filter(Boolean);
    if (els.length && els.length <= 8 && A?.motion) await Promise.all(els.map((el) => A.motion.complete(el)));
  }

  async function setStatus(ids, status, { undo = true } = {}) {
    if (!ids.length) return;
    const prev = S.items.filter((n) => ids.includes(n.id)).map((n) => n.status);
    await leave(ids);
    removeLocal(ids);
    try {
      const r = await api("/api/notifications/status", { body: { ids, status } });
      const word = status === "dismissed" ? "Dismissed" : status === "active" ? "Back in Messages:" : "Archived";
      const what = ids.length === 1 ? "1 notification" : `${ids.length} notifications`;
      const back = r && r.undo_id ? async () => { await api(`/api/undo/${encodeURIComponent(r.undo_id)}`, { method: "POST" }); load({ quiet: true }); }
        : () => setStatus(ids, prev[0] === "dismissed" ? "dismissed" : "active", { undo: false });
      toast(`${word} ${what}`, undo && status !== "active" ? back : null);
    } catch (e) { toast(`Couldn't change that: ${e.message}`, null, true); }
    load({ quiet: true });
  }

  async function snooze(ids, opt) {
    if (!ids.length) return;
    if (!opt.clear) await leave(ids);
    removeLocal(ids);
    try {
      const r = await api("/api/notifications/snooze", { body: { ids, ...opt } });
      toast(opt.clear ? "Back in Messages" : `Snoozed until ${when(r.until)}`, opt.clear ? null : () => snooze(ids, { clear: true }));
    } catch (e) { toast(`Couldn't snooze: ${e.message}`, null, true); }
    load({ quiet: true });
  }

  function snoozeChoices() {
    const at = (days, h) => { const d = new Date(); d.setDate(d.getDate() + days); d.setHours(h, 0, 0, 0); return d; };
    const now = new Date();
    const out = [
      { label: "In 1 hour", opt: { minutes: 60 }, hint: "" },
      { label: "In 3 hours", opt: { minutes: 180 }, hint: "" },
    ];
    const eve = at(0, 20);
    if (eve - now > 30 * 60000) out.push({ label: "This evening", opt: { until: eve.toISOString() }, hint: "20:00" });
    const mor = at(1, 8);
    out.push({ label: "Tomorrow morning", opt: { until: mor.toISOString() }, hint: "08:00" });
    const mon = at(((8 - now.getDay()) % 7) || 7, 8);
    if (now.getDay() !== 0) out.push({ label: "Next week", opt: { until: mon.toISOString() }, hint: "Mon 08:00" });
    return out;
  }

  function snoozeMenu(anchor, ids) {
    A.menu(anchor, snoozeChoices().map((c) => ({ label: c.label, hint: c.hint, onSelect: () => snooze(ids, c.opt) })), { label: "Snooze until" });
  }

  /** A row's "⋯": everything but its one visible action. */
  function rowMenu(btn, n) {
    const active = isActiveView();
    const snoozed = S.view === "snoozed";
    A.menu(btn, [
      active || snoozed ? { label: "Dismiss", icon: "check", hint: "e", onSelect: () => setStatus([n.id], "dismissed") } : null,
      active ? { label: "Snooze…", icon: "clock", hint: "s", onSelect: () => snoozeMenu(btn, [n.id]) } : null,
      snoozed ? { label: "Wake now", icon: "bell-ring", onSelect: () => snooze([n.id], { clear: true }) } : null,
      S.view === "history" ? { label: "Back to Messages", icon: "undo-2", onSelect: () => setStatus([n.id], "active") } : null,
      null,
      { label: "Ask Dana", icon: "sparkles", hint: "a", onSelect: () => askDana("notification", n.id) },
      n.on_phone ? { label: "Open on phone", icon: "smartphone", hint: "o", onSelect: () => phoneAction(n, "open") } : null,
      canWatch() ? { label: "Watch for more like this", icon: "eye", onSelect: () => watchThis(n) } : null,
      { label: "Show all of it", icon: "panel-right", onSelect: () => open(n.id) },
      { label: S.selected.has(n.id) ? "Unselect" : "Select", icon: "check-square", hint: "x", onSelect: () => selectRow(n.id, false) },
    ].reduce((out, x) => (x || (out.length && out[out.length - 1]) ? [...out, x] : out), []).filter((x, i, a) => x || i < a.length - 1), { label: "Notification actions" });
  }

  async function phoneAction(n, action, text = "") {
    const label = action === "open" ? "Opening it on your phone" : text ? `Sending “${text.length > 40 ? text.slice(0, 40) + "…" : text}”` : `Pressing “${action}”`;
    S.actions[n.id] = { state: "pending", text: `${label}…` };
    renderDetail();
    let req;
    try {
      req = await api(`/api/notifications/${encodeURIComponent(n.id)}/act`, { body: { action, text } });
    } catch (e) {
      S.actions[n.id] = { state: "failed", text: `Couldn't reach your phone: ${e.message}` };
      renderDetail();
      if (e.status === 400) load({ quiet: true });
      return;
    }
    const started = Date.now();
    while (req && req.status === "pending" && Date.now() - started < 130000) {
      await new Promise((r) => setTimeout(r, 1200));
      try { req = await api(`/api/notifications/requests/${encodeURIComponent(req.id)}`); } catch (_) { /* retry */ }
    }
    const done = action === "open" ? "Opened on your phone" : text ? "Sent from your phone" : `Pressed “${action}” on your phone`;
    S.actions[n.id] = req?.status === "done" ? { state: "done", text: done }
      : req?.status === "expired" ? { state: "failed", text: "Couldn't do it: your phone didn't answer. Is it online, with Dana running?" }
        : { state: "failed", text: `Couldn't do it on your phone${req?.error ? `: ${req.error}` : "."}` };
    if (req?.status === "done" && text) { delete S.replies[n.id]; setTimeout(() => delete S.actions[n.id], 3000); }
    if (S.openId === n.id) renderDetail();
    if (req?.status === "done") setTimeout(() => load({ quiet: true }), 2500);
  }

  async function setRule(pkg, action) {
    try {
      const r = await api("/api/notifications/rules", { body: { package: pkg, action } });
      S.rules = (S.rules || []).filter((x) => !(x.package === pkg && !x.sender));
      if (action !== "none") S.rules.push({ package: pkg, action });
      renderDetail();
      const undo = r && r.undo_id ? async () => { await api(`/api/undo/${encodeURIComponent(r.undo_id)}`, { method: "POST" }); await loadApps(); renderDetail(); load({ quiet: true }); } : null;
      toast((r && r.message) || `${RULES.find((x) => x.id === action)?.label}: for new notifications`, undo);
      loadApps();
    } catch (e) { toast(`Couldn't change that: ${e.message}`, null, true); }
  }

  async function askDana(kind, id) {
    try {
      const r = await api("/api/chat/context", { body: { kind, id } });
      if (r && r.session_id) A.openSession(r.session_id);
    } catch (e) { toast(`Couldn't start a chat: ${e.message}`, null, true); }
  }

  function findSugg(id) {
    return S.suggestions.find((s) => s.id === id) || S.items.flatMap((n) => n.suggestions || []).find((s) => s.id === id);
  }

  async function acceptSugg(id, overrides = {}) {
    const s = findSugg(id);
    const el = $.root.querySelector(`[data-sugg="${CSS.escape(id)}"]`);
    if (el && A?.motion) await A.motion.complete(el);
    try {
      const r = await api(`/api/suggestions/${encodeURIComponent(id)}/accept`, { body: overrides });
      const title = s?.payload?.title || "";
      const undo = r && r.undo_id ? async () => { await api(`/api/undo/${encodeURIComponent(r.undo_id)}`, { method: "POST" }); load({ quiet: true }); } : null;
      toast(s?.kind === "event" ? `Added ‘${title}’ to your calendar` : r?.message || `Added ‘${title}’`, undo);
    } catch (e) { toast(`Couldn't add it: ${e.message}`, null, true); }
    load({ quiet: true });
  }
  async function dismissSugg(ids) {
    S.suggestions = S.suggestions.filter((s) => !ids.includes(s.id));
    renderList({ keepScroll: true });
    try {
      if (ids.length === 1) await api(`/api/suggestions/${encodeURIComponent(ids[0])}/dismiss`, { body: {} });
      else await api("/api/suggestions/bulk", { body: { ids, action: "dismiss" } });
      toast(ids.length === 1 ? "Suggestion dismissed" : `${ids.length} suggestions dismissed`);
    } catch (e) { toast(`Couldn't dismiss: ${e.message}`, null, true); }
    load({ quiet: true });
  }

  function editSugg(id) {
    const s = findSugg(id);
    if (!s) return;
    const p = s.payload || {};
    const t = p.triggers || {};
    const local = (iso) => (iso ? String(iso).replace(" ", "T").slice(0, 16) : "");
    const isEvent = s.kind === "event";
    $.modal.innerHTML = `<form class="ibx-modal-card" id="ibx-edit">
      <h3>${isEvent ? "Add to calendar" : "Add a reminder"}</h3>
      <label class="ibx-field">Title<input class="dn-input" name="title" dir="auto" required value="${esc(p.title || "")}"></label>
      ${isEvent ? `
        <div class="ibx-row2"><label class="ibx-field">Starts<input class="dn-input" type="datetime-local" name="start" value="${esc(local(p.start))}"></label>
        <label class="ibx-field">Ends<input class="dn-input" type="datetime-local" name="end" value="${esc(local(p.end))}"></label></div>
        <label class="ibx-field">Place<input class="dn-input" name="location" dir="auto" value="${esc(p.location || "")}"></label>`
      : `
        <label class="ibx-field">Notes<textarea class="dn-input" name="description" dir="auto" rows="3">${esc(p.description || "")}</textarea></label>
        <div class="ibx-row2"><label class="ibx-field">Due<input class="dn-input" type="date" name="due_date" value="${esc((p.due_date || "").slice(0, 10))}"></label>
        <label class="ibx-field">Priority<select class="form-control" name="priority">${[["low", "Low"], ["medium", "Normal"], ["high", "High"]].map(([x, l]) => `<option value="${x}"${(p.priority || "medium") === x ? " selected" : ""}>${l}</option>`).join("")}</select></label></div>
        <label class="ibx-field">Remind me at<input class="dn-input" type="datetime-local" name="remind" value="${esc(local(t.time))}"></label>`}
      <div class="ibx-btns">
        <button type="button" class="btn-text" data-act="modal-close">Cancel</button>
        <button type="submit" class="btn-primary">${isEvent ? "Add" : "Add reminder"}</button>
      </div></form>`;
    $.modal.classList.remove("hidden");
    icons();
    const f = $.modal.querySelector("form");
    f.querySelector("[name=title]").focus();
    f.addEventListener("submit", (e) => {
      e.preventDefault();
      const v = Object.fromEntries(new FormData(f));
      const o = { title: v.title.trim() };
      if (isEvent) {
        o.start = v.start ? v.start.replace("T", " ") : null;
        o.end = v.end ? v.end.replace("T", " ") : null;
        o.location = v.location.trim() || null;
      } else {
        o.description = v.description.trim() || null;
        o.due_date = v.due_date || null;
        o.priority = v.priority;
        o.triggers = { ...t, time: v.remind ? v.remind.replace("T", " ") : null };
        Object.keys(o.triggers).forEach((k) => o.triggers[k] == null && delete o.triggers[k]);
      }
      closeModal();
      acceptSugg(id, o);
    });
  }

  function help() {
    const keys = [["j / k", "Next / previous"], ["Enter", "Open"], ["e", "Done (dismiss)"], ["s", "Snooze"], ["x", "Select"], ["Shift + click", "Select a range"],
      ["o", "Open on phone"], ["a", "Ask Dana"], ["/", "Search"], ["g", "Group by app"], ["1 – 5", "Switch view"], ["r", "Refresh"], ["Esc", "Close / clear"]];
    $.modal.innerHTML = `<div class="ibx-modal-card"><h3>Keyboard shortcuts</h3><div class="ibx-keys">${keys.map(([k, d]) => `<span><kbd>${k}</kbd></span><span>${d}</span>`).join("")}</div>
      <div class="ibx-btns"><button type="button" class="btn-text" data-act="modal-close">Close</button></div></div>`;
    $.modal.classList.remove("hidden");
  }
  function closeModal() { $.modal.classList.add("hidden"); $.modal.innerHTML = ""; }

  /** The snackbar: a receipt with Undo (8 s), or a failure that stays until it is closed. */
  function toast(msg, undo, error = false) {
    clearTimeout(toastTimer);
    $.toast.innerHTML = `<span dir="auto">${esc(msg)}</span>${undo ? '<button type="button" data-act="undo">Undo</button>' : ""}${error ? '<button type="button" data-act="close-toast">Close</button>' : ""}`;
    $.toast.setAttribute("role", error ? "alert" : "status");
    $.toast.classList.remove("hidden");
    $.toast.onclick = (e) => {
      if (e.target.closest("[data-act=undo]")) { $.toast.classList.add("hidden"); undo(); }
      if (e.target.closest("[data-act=close-toast]")) $.toast.classList.add("hidden");
    };
    if (!error) toastTimer = setTimeout(() => $.toast.classList.add("hidden"), undo ? 8000 : 4000);
  }

  function selectRow(id, range) {
    const list = rows();
    if (range && S.anchor) {
      const a = list.findIndex((n) => n.id === S.anchor);
      const b = list.findIndex((n) => n.id === id);
      if (a >= 0 && b >= 0) { for (let i = Math.min(a, b); i <= Math.max(a, b); i++) S.selected.add(list[i].id); }
    } else if (S.selected.has(id)) S.selected.delete(id);
    else S.selected.add(id);
    S.anchor = id;
    renderList({ keepScroll: true });
    renderBulk();
  }

  function targets() {
    if (S.selected.size) return [...S.selected];
    const n = current() || rows()[S.cursor];
    return n ? [n.id] : [];
  }

  function setView(id) {
    if (S.view === id) return;
    S.view = id;
    store("ibx.view", id);
    S.selected.clear();
    S.openId = null;
    S.cursor = -1;
    S.loadedOnce = false;
    S.items = [];
    renderAll();
    load();
  }

  // ---------- events ----------
  function onListClick(e) {
    const t = e.target;
    const btn = t.closest("[data-act]");
    const act = btn?.dataset.act;
    const row = t.closest(".ibx-row[data-id]");
    const sugg = t.closest("[data-sugg]")?.dataset.sugg;
    if (act === "goto-clear") { setView("dismiss"); return; }
    if (act === "goto-loops") { A.open("loops"); return; }
    if (act === "sugg-more") { S.suggAll = true; renderList({ keepScroll: true }); return; }
    if (act === "sugg-dismiss-all") { dismissSugg(S.suggestions.map((s) => s.id)); return; }
    if (sugg) { if (act) suggAction(act, sugg, btn); else editSugg(sugg); return; }
    const choice = t.closest(".ibx-choice");
    if (choice) { if (act) choiceAction(act, choice, btn); return; }
    if (act === "dismiss-bucket") { setStatus(S.items.map((n) => n.id), "dismissed"); return; }
    if (act === "group-dismiss") { setStatus(S.items.filter((n) => n.package === btn.dataset.pkg && n.bucket !== "dismiss").map((n) => n.id), "dismissed"); return; }
    if (!row) return;
    const id = row.dataset.id;
    const n = S.items.find((x) => x.id === id);
    if (act === "menu" && n) { rowMenu(btn, n); return; }
    if (act === "select" || e.metaKey || e.ctrlKey || (e.shiftKey && S.anchor) || (S.selected.size && !act)) { e.preventDefault(); selectRow(id, e.shiftKey); return; }
    if (act === "dismiss") return setStatus([id], "dismissed");
    if (act === "restore") return setStatus([id], "active");
    if (act === "unsnooze") return snooze([id], { clear: true });
    S.anchor = id;
    open(id);
  }

  function suggAction(act, id, btn) {
    if (act === "sugg-menu") {
      const s = findSugg(id);
      return A.menu(btn, [
        ...(s?.kind === "task_update" ? [{ label: "A new task instead", icon: "plus", onSelect: () => acceptSugg(id, { as_new: true }) }]
          : [{ label: "Edit, then add", icon: "pencil", onSelect: () => editSugg(id) }]),
        { label: "Ask Dana", icon: "sparkles", onSelect: () => askDana("suggestion", id) },
        null,
        { label: "Dismiss", icon: "x", onSelect: () => dismissSugg([id]) },
      ], { label: "Suggestion actions" });
    }
    if (act === "sugg-accept") return acceptSugg(id);
  }

  function onDetailClick(e) {
    const b = e.target.closest("[data-act]");
    if (!b) return;
    const n = current();
    const act = b.dataset.act;
    const sugg = b.closest("[data-sugg]")?.dataset.sugg;
    if (sugg) return suggAction(act, sugg, b);
    if (act === "close") { S.openId = null; renderList({ keepScroll: true }); renderDetail(); return; }
    if (!n) return;
    if (act === "dismiss") return setStatus([n.id], "dismissed");
    if (act === "restore") return setStatus([n.id], "active");
    if (act === "unsnooze") return snooze([n.id], { clear: true });
    if (act === "snooze") return snoozeMenu(b, [n.id]);
    if (act === "ask") return askDana("notification", n.id);
    if (act === "detail-menu") return A.menu(b, [{ label: `Notifications from ${appName(n)}…`, icon: "bell", onSelect: () => ruleMenu(b, n) },
      ...(canWatch() ? [{ label: "Watch for more like this", icon: "eye", onSelect: () => watchThis(n) }] : [])], { label: "More" });
    if (act === "reply-more") return suggest(n.id, true);
    if (act === "reply-pick") { const r = S.replies[n.id]; r.picked = Number(b.dataset.i); r.typed = undefined; return renderDetail(); }
    if (act === "phone") return phoneAction(n, b.dataset.action);
  }

  function onDetailSubmit(e) {
    const f = e.target.closest("form.ibx-answer");
    if (!f) return;
    e.preventDefault();
    const n = current();
    const text = f.querySelector("[name=text]").value.trim();
    if (!n || !text) return;
    if (f.dataset.act === "reply-copy") {
      return navigator.clipboard.writeText(text).then(() => toast("Copied"), () => toast("Couldn't copy it: select the text and copy it yourself", null, true));
    }
    phoneAction(n, f.dataset.action, text);
  }

  function onDetailInput(e) {
    if (e.target.name !== "text" || !S.openId) return;
    const r = S.replies[S.openId] || (S.replies[S.openId] = {});
    r.typed = e.target.value;
    e.target.form.querySelector("[type=submit]").disabled = !e.target.value.trim();
  }

  function onBulkClick(e) {
    const b = e.target.closest("[data-act]");
    if (!b) return;
    const ids = [...S.selected];
    switch (b.dataset.act) {
      case "bulk-dismiss": return setStatus(ids, "dismissed");
      case "bulk-restore": return setStatus(ids, "active");
      case "bulk-unsnooze": return snooze(ids, { clear: true });
      case "bulk-snooze": return snoozeMenu(b, ids);
      case "select-all": rows().forEach((n) => S.selected.add(n.id)); renderList({ keepScroll: true }); return renderBulk();
      case "select-clear": S.selected.clear(); renderList({ keepScroll: true }); return renderBulk();
    }
  }

  function headerMenu(btn) {
    A.menu(btn, [
      { label: S.group ? "Don't group by app" : "Group by app", icon: "layers", hint: "g", onSelect: toggleGroup },
      { label: "Open loops", icon: "repeat", onSelect: () => A.open("loops") },
      null,
      { label: "Refresh", icon: "refresh-cw", hint: "r", onSelect: () => { load(); loadSummaries(true); } },
      { label: "Keyboard shortcuts", icon: "keyboard", hint: "?", onSelect: help },
    ], { label: "Message options" });
  }

  function onKey(e) {
    if (!S.visible) return;
    if (!$.modal.classList.contains("hidden")) {
      if (e.key === "Escape") closeModal();
      return;
    }
    const tag = (e.target.tagName || "").toLowerCase();
    const typing = tag === "input" || tag === "textarea" || tag === "select" || e.target.isContentEditable;
    if (typing) {
      if (e.key === "Escape" && e.target === $.search) { $.search.blur(); $.list.focus({ preventScroll: true }); }
      return;
    }
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    if (document.querySelector(".dn-menu")) return;
    const list = rows();
    const move = (d) => {
      if (!list.length) return;
      S.cursor = Math.max(0, Math.min(list.length - 1, (S.cursor < 0 ? (d > 0 ? -1 : list.length) : S.cursor) + d));
      if (window.innerWidth > 900 || S.openId) open(list[S.cursor].id);
      else { markCursor(); $.list.querySelector(".ibx-row.cursor")?.scrollIntoView({ block: "nearest" }); }
    };
    const k = e.key;
    let handled = true;
    if (/^(j|k|ArrowDown|ArrowUp|x)$/.test(k)) $.root.classList.add("kbd");   // the cursor ring shows while the keyboard drives
    if (k === "j" || k === "ArrowDown") move(1);
    else if (k === "k" || k === "ArrowUp") move(-1);
    else if (k === "Enter") { const n = list[S.cursor]; if (n) open(n.id); }
    else if (k === "e" || k === "#") { const ids = targets(); if (ids.length) (isActiveView() || S.view === "snoozed" ? setStatus(ids, "dismissed") : setStatus(ids, "active")); }
    else if (k === "s") {
      const ids = targets();
      if (ids.length && isActiveView()) {
        const anchor = S.selected.size ? $.bulk.querySelector("[data-act=bulk-snooze]") : ($.detail.querySelector("[data-act=snooze]") || $.list.querySelector(".ibx-row.cursor .dn-overflow"));
        if (anchor) snoozeMenu(anchor, ids);
      }
    }
    else if (k === "x") { const n = list[S.cursor] || current(); if (n) selectRow(n.id, e.shiftKey); }
    else if (k === "o") { const n = current(); if (n?.on_phone) phoneAction(n, "open"); }
    else if (k === "a") { const n = current(); if (n) askDana("notification", n.id); }
    else if (k === "/") $.search.focus();
    else if (k === "g") toggleGroup();
    else if (k === "r") { load(); loadSummaries(true); }
    else if (k === "?") help();
    else if (/^[1-5]$/.test(k)) setView(C().VIEWS[+k - 1].id);
    else if (k === "Escape") {
      if (S.selected.size) { S.selected.clear(); renderList({ keepScroll: true }); renderBulk(); }
      else if (S.openId) { S.openId = null; renderList({ keepScroll: true }); renderDetail(); }
      else handled = false;
    } else handled = false;
    if (handled) e.preventDefault();
  }

  function toggleGroup() {
    S.group = !S.group;
    store("ibx.group", S.group ? "1" : "0");
    S.cursor = -1;
    renderList();
  }

  // ---------- lifecycle ----------
  function init() {
    $ = {
      root: document.getElementById("ibx-root"),
      list: document.getElementById("ibx-list"),
      detail: document.getElementById("ibx-detail"),
      views: document.getElementById("ibx-views"),
      viewSelect: document.getElementById("ibx-view-select"),
      search: document.getElementById("ibx-search"),
      bulk: document.getElementById("ibx-bulkbar"),
      toast: document.getElementById("ibx-toast"),
      modal: document.getElementById("ibx-modal"),
      kicker: document.getElementById("ibx-kicker"),
    };
    if (!$.root) return;
    S.view = C().viewId(store("ibx.view"));
    $.root.addEventListener("load", onIconEvent, true);
    $.root.addEventListener("error", onIconEvent, true);
    $.views.addEventListener("click", (e) => { const b = e.target.closest("[data-view]"); if (b) setView(b.dataset.view); });
    $.viewSelect.addEventListener("change", () => setView($.viewSelect.value));
    $.list.addEventListener("click", onListClick);
    $.root.addEventListener("pointerdown", () => $.root.classList.remove("kbd"));
    $.detail.addEventListener("click", onDetailClick);
    $.detail.addEventListener("submit", onDetailSubmit);
    $.detail.addEventListener("input", onDetailInput);
    // A prepared answer Dana sends in the chat itself (static/app-draft.js) was sent, or changed.
    document.addEventListener("dana:draft", (e) => {
      if (!S.visible) return;
      if (e.detail.message) toast(e.detail.message);
      load({ quiet: true });
    });
    $.bulk.addEventListener("click", onBulkClick);
    document.getElementById("ibx-more")?.addEventListener("click", (e) => headerMenu(e.currentTarget));
    document.getElementById("ibx-board")?.addEventListener("click", () => A.open("board"));
    $.modal.addEventListener("click", (e) => { if (e.target === $.modal || e.target.closest("[data-act=modal-close]")) closeModal(); });
    $.search.addEventListener("input", () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => { S.q = $.search.value.trim(); S.openId = null; S.cursor = -1; load(); }, 250);
    });
    document.addEventListener("keydown", onKey);
    document.addEventListener("visibilitychange", () => { if (!document.hidden && S.visible) load({ quiet: true }); });
    renderViews();
  }

  function show() {
    if (!$.root) return;
    S.visible = true;
    if (location.hash !== "#inbox") history.replaceState(null, "", "#inbox");
    opening = true;
    load();
    if (!S.apps) loadApps();
    clearInterval(pollTimer);
    pollTimer = setInterval(() => {
      if (document.hidden || document.querySelector(".dn-menu") || !$.modal.classList.contains("hidden")) return;
      if ($.detail.contains(document.activeElement) && document.activeElement.tagName === "INPUT") return;
      load({ quiet: true });
    }, POLL_MS);
  }
  function hide() {
    if (S.visible && location.hash === "#inbox") history.replaceState(null, "", location.pathname + location.search);
    S.visible = false;
    clearInterval(pollTimer);
  }

  const TEMPLATE = `
    <header class="top-bar ibx-top">
        <div class="ibx-titles">
            <h1 class="top-bar-title">Messages</h1>
            <span class="ibx-kicker" id="ibx-kicker"></span>
        </div>
        <div class="top-bar-actions">
            <div class="dn-seg ibx-viewswitch" role="group" aria-label="View">
                <button class="dn-seg-btn" type="button" aria-pressed="true">List</button>
                <button class="dn-seg-btn" type="button" id="ibx-board" aria-pressed="false" title="Every notification in columns, for clearing fast">Board</button>
            </div>
            <button type="button" class="icon-btn" id="ibx-more" aria-haspopup="menu" aria-expanded="false" title="More"><i data-lucide="more-vertical"></i></button>
        </div>
    </header>
    <div class="ibx" id="ibx-root">
        <div class="ibx-list-pane">
            <div class="ibx-toolbar">
                <div class="ibx-search">
                    <i data-lucide="search" aria-hidden="true"></i>
                    <input type="search" id="ibx-search" placeholder="Search messages" aria-label="Search messages" autocomplete="off">
                </div>
                <div class="ibx-views" id="ibx-views" role="tablist" aria-label="Views"></div>
                <select class="form-control ibx-view-select" id="ibx-view-select" aria-label="View"></select>
            </div>
            <div class="ibx-bulkbar hidden" id="ibx-bulkbar"></div>
            <div class="ibx-scroll" id="ibx-list" tabindex="-1"></div>
        </div>
        <div class="ibx-detail-pane" id="ibx-detail"></div>
    </div>
    <div class="ibx-toast hidden" id="ibx-toast" role="status" aria-live="polite"></div>
    <div class="ibx-modal hidden" id="ibx-modal"></div>
  `;

  Dana.panel({
    scripts: ["inbox-core.js"],
    start(api) { A = api; pollBadge(); setInterval(pollBadge, 60000); },
    mount(el, api, arg) {
      if (!el.firstChild) { el.innerHTML = TEMPLATE; init(); }
      if (arg) S.openId = String(arg);   // the Board hands a notification over on a narrow window
      show();
    },
    unmount: hide,
  });
})();
