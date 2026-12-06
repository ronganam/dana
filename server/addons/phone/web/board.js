/* Board — the Inbox as columns, for clearing notifications fast on a wide screen (docs/notifications.md, "Board").
 *
 * Every active notification on one screen, in columns grouped by Dana's sort (Needs you / Can wait / Noise /
 * Snoozed, plus Dana's suggestions), app, person, category or age. Click a card to preview it beside the
 * columns; select many (click the box, Ctrl/⌘-click, Shift-click a range, a column's box) and act on them at
 * once; drag cards onto another of Dana's columns (moves them: POST /api/notifications/bucket) or onto the
 * action dock that rises while dragging (dismiss, snooze, quiet the app). Everything has its key (? lists them)
 * and an Undo. Talks to the same endpoints as the Inbox (inbox.js):
 *   GET  /api/notifications?status=active|snoozed      (+ counts)
 *   POST /api/notifications/status | /snooze | /bucket | /rules   (each with undo)
 *   POST /api/notifications/{id}/act, GET /api/notifications/requests/{rid}   (the phone's buttons)
 *   GET  /api/notifications/summaries | /apps, GET /api/suggestions?source=all
 */
(() => {
  "use strict";

  const GROUPINGS = [
    { id: "sort", label: "Dana's sort", key: "1" },
    { id: "app", label: "App", key: "2" },
    { id: "person", label: "Person", key: "3" },
    { id: "category", label: "Category", key: "4" },
    { id: "age", label: "Age", key: "5" },
  ];
  const SORT_COLS = [
    { key: "needs_you", name: "Needs you", hue: "ember", icon: "flame", hint: "Dana thinks these need you" },
    { key: "normal", name: "Can wait", hue: "sky", icon: "inbox", hint: "Worth a look, nothing urgent" },
    { key: "dismiss", name: "Noise", hue: "rose", icon: "volume-x", hint: "Dana thinks these are safe to clear" },
    { key: "snoozed", name: "Snoozed", hue: "amber", icon: "alarm-clock", hint: "They come back when the time comes" },
  ];
  const BUCKET_NAME = { needs_you: "Needs you", normal: "Can wait", dismiss: "Noise" };
  const RULES = [
    { id: "none", label: "Dana decides" },
    { id: "important", label: "Always needs me" },
    { id: "alert", label: "Alert me" },
    { id: "mute", label: "Quiet (noise)" },
  ];
  const POLL_MS = 30000;
  const SMALL_GROUP = 2;     // app / person groups this small share one "Everything else" column…
  const MANY_COLUMNS = 7;    // …once there are more columns than this

  const S = {
    group: "sort",
    q: "",
    items: [],
    snoozed: [],
    counts: {},
    suggestions: [],
    summaries: null,
    rules: [],
    focus: null,           // the card the keyboard is on (and the preview shows)
    preview: true,
    selected: new Set(),
    anchor: null,
    showSummaries: true,
    loadedOnce: false,
    loading: false,
    visible: false,
    startActive: null,
    cleared: 0,
    lastUndo: null,        // {label, run}
    actions: {},           // notification id → {state, text} (a press on the phone)
    dragIds: null,
    lastInput: 0,
  };

  let A = null;

  // "Watch this" (the watches add-on, docs/watches.md): opens its page with the event; the email apps mirror EMAIL_APPS
  // in addons/phone/event_types.py (their notifications are phone.email.received events).
  const EMAIL_PACKAGES = new Set(["com.google.android.gm", "com.microsoft.office.outlook"]);
  const canWatch = () => Boolean(A && A.me && (A.me.addons || []).includes("watches"));
  const watchThis = (n) => A.open("watches", { watch_this: {
    event_type: EMAIL_PACKAGES.has(n.package) ? "phone.email.received" : "phone.notification.received",
    id: n.id, label: n.title || n.text || "" } });
  let $ = {};
  let pollTimer = null;
  let searchTimer = null;
  let toastTimer = null;
  const store = (k, v) => (v === undefined ? A?.store?.get(k) : A?.store?.set(k, v)) ?? null;

  // ---------- helpers ----------
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const icons = () => { try { window.lucide?.createIcons(); } catch (_) { /* ignore */ } };
  const KIND_HUES = [[/whatsapp|telegram|messag|sms|signal|chat|nekogram/i, "teal"], [/calendar|mail|outlook|gmail/i, "sky"],
    [/dialer|phone|call/i, "sage"], [/contact/i, "plum"]];
  const HUES = ["amber", "sage", "teal", "sky", "plum", "rose"];
  const hue = (s) => {
    const kind = KIND_HUES.find(([re]) => re.test(String(s || "")));
    if (kind) return kind[1];
    let h = 0; for (const c of String(s || "")) h = (h * 31 + c.charCodeAt(0)) % 997;
    return HUES[h % HUES.length];
  };
  const initial = (s) => (String(s || "?").trim()[0] || "?").toUpperCase();
  const PACKAGE_RE = /^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)+$/;
  const iconsShown = new Set();
  const iconsMissing = new Set();
  const avatar = (pkg, name, cls = "") => {
    const p = String(pkg || "");
    const src = p.length <= 200 && PACKAGE_RE.test(p) && !iconsMissing.has(p) ? `/api/phone/app-icons/${p}.png` : "";
    return `<span class="ibx-avatar bd-av ${cls}${src && iconsShown.has(p) ? " loaded" : ""}" data-icon="${esc(p)}" style="--av:var(--${hue(p)}-tint);--av-text:var(--${hue(p)}-text)">`
      + `<span class="ibx-letter">${esc(initial(name))}</span>${src ? `<img src="${esc(src)}" alt="" decoding="async">` : ""}</span>`;
  };
  const personAvatar = (name) => `<span class="ibx-avatar bd-av round" style="--av:var(--${hue(name)}-tint);--av-text:var(--${hue(name)}-text)"><span class="ibx-letter">${esc(initial(name))}</span></span>`;
  function onIconEvent(e) {
    const tile = e.target.tagName === "IMG" && e.target.closest(".ibx-avatar");
    if (!tile) return;
    if (e.type === "load") { iconsShown.add(tile.dataset.icon); tile.classList.add("loaded"); return; }
    iconsMissing.add(tile.dataset.icon);
    iconsShown.delete(tile.dataset.icon);
    tile.classList.remove("loaded");
    e.target.remove();
  }

  async function api(path, opts = {}) {
    const init = { method: opts.method || "GET", headers: {} };
    if (opts.body !== undefined) { init.method = opts.method || "POST"; init.headers["Content-Type"] = "application/json"; init.body = JSON.stringify(opts.body); }
    const r = await fetch(path, init);
    let data = null;
    try { data = await r.json(); } catch (_) { /* empty */ }
    if (!r.ok) { const e = new Error((data && data.error) || `HTTP ${r.status}`); e.status = r.status; throw e; }
    return data;
  }

  function age(iso) {
    const t = new Date(iso || "").getTime();
    if (isNaN(t)) return "";
    const m = Math.round((Date.now() - t) / 60000);
    if (m < 1) return "now";
    if (m < 60) return `${m}m`;
    const h = Math.round(m / 60);
    if (h < 24) return `${h}h`;
    const d = Math.round(h / 24);
    if (d < 7) return `${d}d`;
    return new Date(t).toLocaleDateString(undefined, { month: "short", day: "numeric" });
  }
  function when(iso) {
    const d = new Date(iso || "");
    if (isNaN(d)) return iso || "";
    const today = new Date(); const tmr = new Date(); tmr.setDate(today.getDate() + 1);
    const time = d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
    if (d.toDateString() === today.toDateString()) return `today ${time}`;
    if (d.toDateString() === tmr.toDateString()) return `tomorrow ${time}`;
    return `${d.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" })} ${time}`;
  }
  const appName = (n) => n.app_name || (n.package || "").split(".").pop() || "App";
  const person = (n) => n.sender || (n.is_group ? "" : n.conversation) || "";
  const who = (n) => [n.sender, n.conversation && n.conversation !== n.sender ? n.conversation : null].filter(Boolean).join(" · ");
  const pendingSuggs = (n) => (n.suggestions || []).filter((s) => s.status === "pending");
  const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
  const all = () => S.items.concat(S.snoozed);
  const byId = (id) => all().find((n) => n.id === id) || null;
  const isSnoozed = (n) => !!n.snoozed_until;

  // ---------- data ----------
  async function load({ quiet = false } = {}) {
    if (S.loading) return;
    S.loading = true;
    try {
      const q = S.q ? `&q=${encodeURIComponent(S.q)}` : "";
      const [list, snoozed, sugg] = await Promise.all([
        api(`/api/notifications?status=active&limit=1000${q}`),
        api(`/api/notifications?status=snoozed&limit=500${q}`).catch(() => ({ items: [] })),
        api("/api/suggestions?status=pending&source=all").catch(() => null),
      ]);
      S.items = list.items || [];
      S.snoozed = snoozed.items || [];
      S.counts = list.counts || {};
      S.suggestions = Array.isArray(sugg) ? sugg : sugg ? (sugg.items || sugg.suggestions || []) : [];
      if (S.startActive === null && !S.q) S.startActive = S.counts.active || 0;
      const ids = new Set(all().map((n) => n.id));
      for (const id of [...S.selected]) if (!ids.has(id)) S.selected.delete(id);
      if (S.focus && !ids.has(S.focus)) S.focus = null;
      S.loadedOnce = true;
      setBadge(S.counts);
    } catch (e) {
      if (!quiet) toast(`Couldn't load notifications: ${e.message}`);
    } finally {
      S.loading = false;
    }
    render();
  }
  async function loadSummaries(refresh = false) {
    try {
      S.summaries = await api(`/api/notifications/summaries${refresh ? "?refresh=1" : ""}`);
      render();
      if (S.summaries.refreshing && S.visible) setTimeout(() => S.visible && loadSummaries(), 6000);
    } catch (_) { /* optional */ }
  }
  async function loadRules() {
    try { S.rules = (await api("/api/notifications/apps")).rules || []; } catch (_) { /* optional */ }
  }
  const ruleFor = (pkg, sender = "") => (S.rules.find((r) => r.package === pkg && (r.sender || "") === sender) || {}).action || "none";

  // ---------- columns ----------
  function bucketOf(n) { return isSnoozed(n) ? "snoozed" : n.bucket || "normal"; }
  function ageKey(n) {
    const t = new Date(n.posted_at || "").getTime();
    const m = (Date.now() - t) / 60000;
    if (!(m >= 0) || m < 60) return "hour";
    const d = new Date(t); const now = new Date();
    if (d.toDateString() === now.toDateString()) return "today";
    const y = new Date(); y.setDate(now.getDate() - 1);
    if (d.toDateString() === y.toDateString()) return "yesterday";
    if (m < 7 * 1440) return "week";
    return "older";
  }
  const AGE_COLS = [["hour", "Last hour"], ["today", "Earlier today"], ["yesterday", "Yesterday"], ["week", "This week"], ["older", "Older"]];

  // The columns for the current grouping: [{key, name, hue, items, kind, ...}]
  function columns() {
    const items = S.items;
    if (S.group === "sort") {
      const cols = SORT_COLS.map((c) => ({ ...c, kind: "bucket", items: (c.key === "snoozed" ? S.snoozed : items.filter((n) => bucketOf(n) === c.key)) }));
      return cols;
    }
    if (S.group === "age") {
      return AGE_COLS.map(([key, name]) => ({ key, name, hue: "sky", icon: "clock", kind: "age", items: items.filter((n) => ageKey(n) === key) }))
        .filter((c) => c.items.length);
    }
    const keyOf = S.group === "app" ? (n) => n.package
      : S.group === "person" ? (n) => person(n) ? `p:${person(n)}` : `a:${n.package}`
        : (n) => n.category || "other";
    const m = new Map();
    for (const n of items) {
      const k = keyOf(n);
      if (!m.has(k)) {
        const c = { key: k, items: [], kind: S.group };
        if (S.group === "app") Object.assign(c, { name: appName(n), pkg: n.package });
        else if (S.group === "person") Object.assign(c, person(n) ? { name: person(n), person: person(n), pkg: n.package, appLabel: appName(n) } : { name: appName(n), pkg: n.package, isApp: true });
        else Object.assign(c, { name: (n.category || "other").replace(/_/g, " "), emoji: n.category_emoji || "🔔" });
        m.set(k, c);
      }
      m.get(k).items.push(n);
    }
    const need = (c) => c.items.filter((n) => n.bucket === "needs_you").length;
    const appLast = (c) => (c.isApp ? 1 : 0);
    let cols = [...m.values()].sort((a, b) => appLast(a) - appLast(b) || need(b) - need(a) || b.items.length - a.items.length || a.name.localeCompare(b.name));
    if (S.group !== "category" && cols.length > MANY_COLUMNS) {
      const small = cols.filter((c) => c.items.length <= SMALL_GROUP && !need(c));
      if (small.length > 1) {
        cols = cols.filter((c) => !small.includes(c));
        cols.push({ key: "_rest", name: "Everything else", kind: "rest", hue: "sky", icon: "layers",
          items: small.flatMap((c) => c.items).sort((a, b) => String(b.posted_at).localeCompare(String(a.posted_at))), parts: small.length });
      }
    }
    return cols;
  }
  // Cards in reading order (column by column), for ranges and the keyboard.
  let COLS = [];
  const order = () => COLS.flatMap((c) => c.items.map((n) => n.id));
  function locate(id) {
    for (let ci = 0; ci < COLS.length; ci++) {
      const ri = COLS[ci].items.findIndex((n) => n.id === id);
      if (ri >= 0) return [ci, ri];
    }
    return [-1, -1];
  }

  // ---------- render ----------
  function render() {
    if (!$.root) return;
    COLS = columns();
    renderTop();
    renderBoard();
    renderBulk();
    renderPreview();
  }

  function renderTop() {
    const c = S.counts;
    const bits = [];
    if (c.needs_you) bits.push(`${c.needs_you} need you`);
    bits.push(`${c.active || 0} active`);
    if (S.cleared) bits.push(`${S.cleared} cleared`);
    $.kicker.textContent = bits.join(" · ");
    $.groups.innerHTML = GROUPINGS.map((g) => `<button class="bd-seg-btn${g.id === S.group ? " active" : ""}" data-group="${g.id}" role="tab" aria-selected="${g.id === S.group}" title="Group by ${esc(g.label.toLowerCase())} (${g.key})">${esc(g.label)}</button>`).join("");
    const start = Math.max(S.startActive || 0, (c.active || 0) + S.cleared);
    const pct = start ? Math.round(((start - (c.active || 0)) / start) * 100) : 0;
    $.progress.style.setProperty("--p", `${Math.max(0, Math.min(100, pct))}%`);
    $.progress.title = start ? `${start - (c.active || 0)} of ${start} cleared since you opened the board` : "";
    $.summaryToggle.classList.toggle("active", S.showSummaries);
    $.previewToggle.classList.toggle("active", S.preview);
    const ov = S.summaries?.overall;
    const pts = ov ? (ov.points || String(ov.summary || "").split("\n")).map((p) => String(p).replace(/^[-•*]\s*/, "").trim()).filter(Boolean) : [];
    $.glance.innerHTML = S.showSummaries && pts.length && !S.q
      ? `<span class="bd-glance-label">✦ At a glance${S.summaries.refreshing ? " · updating" : ""}</span>${pts.map((p) => `<span class="bd-glance-pt" dir="auto">${esc(p)}</span>`).join("")}` : "";
    $.glance.classList.toggle("hidden", !$.glance.innerHTML);
  }

  function summaryFor(col) {
    if (!S.showSummaries || S.q || !S.summaries || col.kind !== "app") return "";
    const e = S.summaries.apps?.[col.pkg];
    const pts = e ? (e.points || String(e.summary || "").split("\n")).map((p) => String(p).replace(/^[-•*]\s*/, "").trim()).filter(Boolean) : [];
    return pts.length ? `<ul class="bd-col-sum${e.stale ? " stale" : ""}">${pts.map((p) => `<li dir="auto">${esc(p)}</li>`).join("")}</ul>` : "";
  }

  function colHead(col) {
    const n = col.items.length;
    const selN = col.items.filter((x) => S.selected.has(x.id)).length;
    const state = n && selN === n ? "all" : selN ? "some" : "none";
    let lead = "";
    if (col.kind === "app" || (col.kind === "person" && col.isApp)) lead = avatar(col.pkg, col.name, "sm");
    else if (col.kind === "person") lead = personAvatar(col.name);
    else if (col.kind === "category") lead = `<span class="bd-col-emoji">${esc(col.emoji)}</span>`;
    else lead = `<span class="bd-col-icon"><i data-lucide="${col.icon || "layers"}"></i></span>`;
    const need = col.kind !== "bucket" ? col.items.filter((x) => x.bucket === "needs_you").length : 0;
    const sub = col.kind === "bucket" ? col.hint : col.kind === "rest" ? `${plural(col.parts, "small group")}` : col.kind === "person" && col.person ? col.appLabel : "";
    const rule = col.pkg && col.kind === "app" ? ruleFor(col.pkg) : col.kind === "person" && col.person ? ruleFor(col.pkg, col.person) : "none";
    const ruleTag = rule !== "none" ? `<span class="bd-rule" title="${esc(RULES.find((r) => r.id === rule)?.label || rule)}">${esc({ important: "Needs me", alert: "Alerts", mute: "Quiet" }[rule] || rule)}</span>` : "";
    return `<header class="bd-col-head">
      <span class="bd-box ${state}" data-act="col-select" role="checkbox" aria-checked="${state === "all" ? "true" : state === "some" ? "mixed" : "false"}" title="Select the column (Shift+X)" ${n ? "" : "hidden"}></span>
      ${lead}
      <div class="bd-col-title">
        <div class="bd-col-name" dir="auto"><span>${esc(col.name)}</span><span class="bd-count">${n}</span>${need ? `<span class="bd-need" title="${need} need you">${need}</span>` : ""}${ruleTag}</div>
        ${sub ? `<div class="bd-col-sub" dir="auto">${esc(sub)}</div>` : ""}
      </div>
      ${n && col.key !== "snoozed" ? `<button class="icon-btn bd-col-clear" data-act="col-clear" title="Clear all ${n} (Shift+E)" aria-label="Clear all ${n} in ${esc(col.name)}"><i data-lucide="check-check"></i></button>` : ""}
      <button class="dn-overflow" data-act="col-menu" aria-haspopup="menu" aria-expanded="false" aria-label="More for ${esc(col.name)}" title="More"><i data-lucide="more-horizontal"></i></button>
    </header>`;
  }

  function cardHtml(n, col) {
    const sel = S.selected.has(n.id);
    const sug = pendingSuggs(n)[0];
    const showApp = !(col.kind === "app") && !(col.kind === "person" && col.isApp);
    const meta = [];
    if (showApp) meta.push(esc(appName(n)));
    const w = who(n);
    if (w && !(col.kind === "person" && col.person === n.sender)) meta.push(esc(w));
    else if (col.kind === "rest" || col.kind === "person") { /* app is enough */ }
    if (col.kind !== "bucket" && n.bucket === "needs_you") meta.unshift('<span class="bd-tag-need">Needs you</span>');
    if (col.kind !== "bucket" && n.bucket === "dismiss") meta.push('<span class="bd-tag-noise">noise</span>');
    if (n.snoozed_until) meta.push(`<span class="bd-tag-snz">⏰ ${esc(when(n.snoozed_until))}</span>`);
    const title = n.title || n.sender || appName(n);
    const prio = n.priority === "urgent" ? " prio-urgent" : n.priority === "important" ? " prio-important" : "";
    const snoozed = isSnoozed(n);
    const moveBtns = snoozed
      ? `<button class="bd-act" data-act="unsnooze" title="Wake now"><i data-lucide="bell-ring"></i></button>`
      : `<button class="bd-act" data-act="snooze" title="Snooze (s)"><i data-lucide="clock"></i></button>
         ${n.bucket !== "needs_you" ? `<button class="bd-act" data-act="to-needs" title="Needs me (u)"><i data-lucide="arrow-up"></i></button>` : ""}
         ${n.bucket !== "dismiss" ? `<button class="bd-act" data-act="to-noise" title="Noise (n)"><i data-lucide="arrow-down"></i></button>` : ""}`;
    // A faint wash tells cards apart at a glance: the app's hue, or (grouped by app, where every card is the
    // same app) Dana's sort.
    const tint = col.kind === "app" || (col.kind === "person" && col.isApp)
      ? ({ needs_you: "ember", dismiss: "", normal: "sky" }[n.bucket] ?? "") : hue(n.package);
    return `<article class="bd-card${prio}${sel ? " selected" : ""}${S.focus === n.id ? " focus" : ""}${tint ? " tinted" : ""}" data-id="${esc(n.id)}" draggable="true" tabindex="-1" aria-selected="${sel}"${tint ? ` style="--c:var(--${tint}-rgb)"` : ""}>
      <span class="bd-box${sel ? " all" : ""}" data-act="select" role="checkbox" aria-checked="${sel}" title="Select (x)"></span>
      ${showApp ? avatar(n.package, appName(n), "xs") : ""}
      <div class="bd-c-main">
        <div class="bd-c-top"><span class="bd-c-title" dir="auto">${esc(title)}</span><span class="bd-c-age">${esc(age(n.posted_at))}</span></div>
        ${meta.length ? `<div class="bd-c-meta" dir="auto">${meta.join(" · ")}</div>` : ""}
        ${n.text && n.text !== title ? `<div class="bd-c-text" dir="auto">${esc(n.text)}</div>` : ""}
        ${sug ? `<div class="bd-c-sugg" dir="auto">✨ ${esc(sug.payload?.title || "Suggestion")}</div>` : ""}
      </div>
      <div class="bd-c-acts">
        <button class="bd-act primary" data-act="dismiss" title="Dismiss (e)"><i data-lucide="check"></i></button>
        ${moveBtns}
      </div>
    </article>`;
  }

  function suggColumn() {
    if (S.group !== "sort" || !S.suggestions.length || S.q) return "";
    const rows = S.suggestions.map((s) => {
      const p = s.payload || {};
      const src = s.notification ? [s.notification.app_name, s.notification.sender || s.notification.title].filter(Boolean).join(" · ")
        : s.call ? `Call · ${s.call.contact || ""}` : "";
      const kind = s.kind === "event" ? "Event" : "Task";
      return `<article class="bd-sugg" data-sugg="${esc(s.id)}" style="--hue:var(--${s.kind === "event" ? "sky" : "plum"})">
        <div class="bd-c-top"><span class="bd-sugg-dot"></span><span class="bd-c-title" dir="auto">${esc(p.title || "(untitled)")}</span></div>
        <div class="bd-c-meta" dir="auto">${esc(kind)}${src ? ` · ${esc(src)}` : ""}${p.due_date ? ` · due ${esc(p.due_date)}` : ""}${p.start ? ` · ${esc(when(p.start))}` : ""}</div>
        ${p.evidence ? `<div class="bd-sugg-ev" dir="auto">“${esc(p.evidence)}”</div>` : ""}
        <div class="bd-sugg-acts">
          <button class="dn-pill small" data-act="sugg-accept">${s.kind === "event" ? "Add to calendar" : "Create task"}</button>
          <button class="ibx-link" data-act="sugg-ask">Ask Dana</button>
          <span class="grow"></span>
          <button class="bd-act" data-act="sugg-dismiss" title="Dismiss suggestion"><i data-lucide="x"></i></button>
        </div>
      </article>`;
    }).join("");
    return `<section class="bd-col bd-col-sugg" data-col="_sugg" style="--col-hue:var(--plum)">
      <header class="bd-col-head"><span class="bd-col-icon"><i data-lucide="sparkles"></i></span>
        <div class="bd-col-title"><div class="bd-col-name"><span>Dana suggests</span><span class="bd-count">${S.suggestions.length}</span></div><div class="bd-col-sub">Tasks and events from your notifications and calls</div></div>
        ${S.suggestions.length > 1 ? `<button class="icon-btn bd-col-clear" data-act="sugg-dismiss-all" title="Dismiss all suggestions"><i data-lucide="x"></i></button>` : ""}
      </header>
      <div class="bd-col-body">${rows}</div>
    </section>`;
  }

  function emptyCol(col) {
    const msg = { needs_you: "Nothing needs you", normal: "Nothing waiting", dismiss: "No noise", snoozed: "Nothing snoozed" }[col.key] || "Empty";
    return `<div class="bd-col-empty"><i data-lucide="${col.key === "needs_you" ? "party-popper" : "check"}"></i>${msg}</div>`;
  }

  function renderBoard() {
    const scrolls = {};
    $.board.querySelectorAll(".bd-col").forEach((c) => { scrolls[c.dataset.col] = c.querySelector(".bd-col-body")?.scrollTop || 0; });
    const left = $.board.scrollLeft;
    const top = $.board.scrollTop;
    if (!S.loadedOnce) {
      $.board.innerHTML = `<div class="bd-empty"><i data-lucide="loader"></i>Loading…</div>`;
      icons();
      return;
    }
    if (!S.items.length && !S.snoozed.length && !S.suggestions.length) {
      $.board.innerHTML = S.q
        ? `<div class="bd-empty"><i data-lucide="search-x"></i><strong>Nothing matches “${esc(S.q)}”</strong></div>`
        : `<div class="bd-empty zero"><span class="bd-zero">All clear.</span>No notifications waiting${S.cleared ? ` — you cleared ${S.cleared}` : ""}.</div>`;
      icons();
      return;
    }
    const fit = S.group !== "sort";
    let html = suggColumn();
    for (const col of COLS) {
      const hueVar = col.hue ? `var(--${col.hue})` : col.pkg ? `var(--${hue(col.pkg)})` : `var(--${hue(col.name)})`;
      const droppable = col.kind === "bucket";
      html += `<section class="bd-col${droppable ? " droppable" : ""}" data-col="${esc(col.key)}" style="--col-hue:${hueVar}">
        ${colHead(col)}
        ${summaryFor(col)}
        <div class="bd-col-body">${col.items.length ? col.items.map((n) => cardHtml(n, col)).join("") : emptyCol(col)}</div>
      </section>`;
    }
    $.board.innerHTML = fit ? `<div class="bd-masonry">${html}</div>` : html;
    $.board.classList.toggle("fit", fit);
    $.board.scrollLeft = left;
    $.board.scrollTop = top;
    $.board.querySelectorAll(".bd-col").forEach((c) => { const b = c.querySelector(".bd-col-body"); if (b && scrolls[c.dataset.col]) b.scrollTop = scrolls[c.dataset.col]; });
    $.root.classList.toggle("selecting", S.selected.size > 0);
    icons();
  }

  function renderBulk() {
    const n = S.selected.size;
    $.bulk.classList.toggle("hidden", n === 0);
    if (!n) { $.bulk.innerHTML = ""; return; }
    const sel = [...S.selected].map(byId).filter(Boolean);
    const apps = new Set(sel.map((x) => x.package));
    const anySnoozed = sel.some(isSnoozed);
    $.bulk.innerHTML = `<span class="bd-bulk-n">${n} selected</span>
      <button class="btn-primary" data-act="bulk-dismiss"><i data-lucide="check"></i>Dismiss<kbd>e</kbd></button>
      <button class="btn-secondary" data-act="bulk-snooze"><i data-lucide="clock"></i>Snooze<kbd>s</kbd></button>
      ${anySnoozed ? `<button class="btn-secondary" data-act="bulk-unsnooze"><i data-lucide="bell-ring"></i>Wake</button>` : ""}
      <button class="btn-secondary" data-act="bulk-needs"><i data-lucide="arrow-up"></i>Needs me<kbd>u</kbd></button>
      <button class="btn-secondary" data-act="bulk-noise"><i data-lucide="arrow-down"></i>Noise<kbd>n</kbd></button>
      <button class="btn-secondary" data-act="bulk-quiet"><i data-lucide="volume-x"></i>Quiet ${apps.size === 1 ? esc(appName(sel[0])) : plural(apps.size, "app")}</button>
      <button class="icon-btn" data-act="select-clear" title="Clear selection (Esc)"><i data-lucide="x"></i></button>`;
    icons();
  }

  // ---------- preview ----------
  function renderPreview() {
    const n = S.preview && S.focus ? byId(S.focus) : null;
    $.root.classList.toggle("previewing", !!n);
    if (!n) { $.preview.innerHTML = ""; return; }
    const sug = pendingSuggs(n);
    const sig = n.signals || {};
    const tags = [];
    if (n.priority === "urgent") tags.push('<span class="ibx-tag urgent">Urgent</span>');
    else if (n.priority === "important") tags.push('<span class="ibx-tag important">Important</span>');
    tags.push(`<span class="ibx-tag">${esc(isSnoozed(n) ? `Snoozed until ${when(n.snoozed_until)}` : BUCKET_NAME[n.bucket] || n.bucket)}</span>`);
    if (n.category) tags.push(`<span class="ibx-tag">${esc(n.category_emoji || "")} ${esc(n.category.replace(/_/g, " "))}</span>`);
    if (n.escalated) tags.push('<span class="ibx-tag urgent">Alerted on phone</span>');
    if (n.is_group) tags.push('<span class="ibx-tag">Group chat</span>');
    if (n.triage_status === "failed") tags.push('<span class="ibx-tag urgent">Sorting failed</span>');
    else if (n.triage_status && !["done", "skipped"].includes(n.triage_status)) tags.push(`<span class="ibx-tag">Sorting ${esc(n.triage_status)}</span>`);
    const sameApp = S.items.filter((x) => x.package === n.package);
    const p = person(n);
    const samePerson = p ? S.items.filter((x) => person(x) === p) : [];
    const rule = ruleFor(n.package);
    const senderRule = n.sender ? ruleFor(n.package, n.sender) : "none";
    const snoozed = isSnoozed(n);
    $.preview.innerHTML = `<div class="bd-pv" data-id="${esc(n.id)}">
      <div class="bd-pv-head">
        ${avatar(n.package, appName(n), "lg")}
        <div class="bd-pv-who"><div class="app">${esc(appName(n))}</div><div class="sub" dir="auto">${esc([who(n), when(n.posted_at)].filter(Boolean).join(" · "))}</div></div>
        <button class="icon-btn" data-act="pv-close" title="Close preview (Space)"><i data-lucide="x"></i></button>
      </div>
      <div class="ibx-tags">${tags.join("")}</div>
      ${n.title ? `<h2 dir="auto">${esc(n.title)}</h2>` : ""}
      ${n.text ? `<div class="ibx-body" dir="auto">${esc(n.text)}</div>` : ""}
      ${n.sub_text ? `<div class="ibx-note" dir="auto" style="margin-top:6px">${esc(n.sub_text)}</div>` : ""}
      <div class="bd-pv-acts">
        <button class="btn-primary" data-act="dismiss"><i data-lucide="check"></i>Dismiss<kbd>e</kbd></button>
        ${snoozed ? `<button class="btn-secondary" data-act="unsnooze"><i data-lucide="bell-ring"></i>Wake now</button>`
          : `<button class="btn-secondary" data-act="snooze"><i data-lucide="clock"></i>Snooze<kbd>s</kbd></button>`}
        <button class="btn-secondary" data-act="ask"><i data-lucide="sparkles"></i>Ask Dana<kbd>a</kbd></button>
        ${canWatch() ? `<button class="btn-secondary" data-act="watch"><i data-lucide="eye"></i>Watch this</button>` : ""}
      </div>
      ${snoozed ? "" : `<div class="bd-pv-block"><div class="ibx-block-label">Sorted as</div>
        <div class="bd-seg small">${["needs_you", "normal", "dismiss"].map((b) => `<button class="bd-seg-btn${n.bucket === b ? " active" : ""}" data-act="bucket" data-bucket="${b}">${BUCKET_NAME[b]}</button>`).join("")}</div></div>`}
      ${phoneHtml(n)}
      ${sug.length ? `<div class="bd-pv-block"><div class="ibx-block-label">Dana suggests</div>${sug.map((s) => `<div class="bd-sugg inline" data-sugg="${esc(s.id)}" style="--hue:var(--${s.kind === "event" ? "sky" : "plum"})">
          <div class="bd-c-top"><span class="bd-sugg-dot"></span><span class="bd-c-title" dir="auto">${esc(s.payload?.title || "(untitled)")}</span></div>
          <div class="bd-sugg-acts"><button class="dn-pill small" data-act="sugg-accept">${s.kind === "event" ? "Add to calendar" : "Create task"}</button><span class="grow"></span><button class="bd-act" data-act="sugg-dismiss" title="Dismiss suggestion"><i data-lucide="x"></i></button></div></div>`).join("")}</div>` : ""}
      <div class="bd-pv-block"><div class="ibx-block-label">Clean up more like this</div>
        <div class="bd-pv-more">
          ${sameApp.length > 1 ? `<button class="bd-more" data-act="select-app"><span>All ${sameApp.length} from ${esc(appName(n))}</span><span class="bd-more-acts"><span data-act="select-app">Select</span><span data-act="clear-app">Dismiss</span></span></button>` : ""}
          ${samePerson.length > 1 ? `<button class="bd-more" data-act="select-person"><span>All ${samePerson.length} from ${esc(p)}</span><span class="bd-more-acts"><span data-act="select-person">Select</span><span data-act="clear-person">Dismiss</span></span></button>` : ""}
        </div>
        <div class="ibx-note" style="margin:10px 0 6px">From now on, ${esc(appName(n))}:</div>
        <div class="bd-seg small">${RULES.map((r) => `<button class="bd-seg-btn${r.id === rule ? " active" : ""}" data-act="rule" data-rule="${r.id}">${esc(r.label)}</button>`).join("")}</div>
        ${n.sender ? `<div class="ibx-note" style="margin:10px 0 6px" dir="auto">Only ${esc(n.sender)} on ${esc(appName(n))}:</div>
        <div class="bd-seg small">${RULES.map((r) => `<button class="bd-seg-btn${r.id === senderRule ? " active" : ""}" data-act="sender-rule" data-rule="${r.id}">${esc(r.label)}</button>`).join("")}</div>` : ""}
      </div>
      ${Object.keys(sig).length ? `<div class="bd-pv-block"><div class="ibx-block-label">Why Dana sorted it this way</div><div class="ibx-signals">
        ${Object.entries(sig).map(([k, v]) => { const pc = Math.round((Number(v) || 0) * 100); return `<span>${esc(k.replace(/_/g, " "))}</span><span class="ibx-meter"><i style="width:${pc}%"></i></span><span class="v">${pc}%</span>`; }).join("")}
      </div></div>` : ""}
    </div>`;
    icons();
  }

  function phoneHtml(n) {
    const st = S.actions[n.id];
    const status = st ? `<div class="ibx-status ${st.state === "done" ? "ok" : st.state === "pending" ? "" : "err"}" role="status">${st.state === "pending" ? '<span class="dot"></span>' : ""}${esc(st.text)}</div>` : "";
    if (!n.on_phone) return status ? `<div class="bd-pv-block">${status}</div>` : "";
    const acts = n.actions || [];
    const busy = st && st.state === "pending";
    return `<div class="bd-pv-block"><div class="ibx-block-label"><i data-lucide="smartphone" style="width:13px;height:13px"></i>On your phone</div>
      <div class="ibx-btns">
        <button class="btn-secondary" data-act="phone" data-action="open" ${busy ? "disabled" : ""}><i data-lucide="external-link"></i>Open<kbd>o</kbd></button>
        ${acts.filter((a) => !a.reply).map((a) => `<button class="btn-secondary" data-act="phone" data-action="${esc(a.title)}" ${busy ? "disabled" : ""} dir="auto">${esc(a.title)}</button>`).join("")}
      </div>
      ${acts.filter((a) => a.reply).map((a) => `<form class="ibx-reply" data-act="reply" data-action="${esc(a.title)}">
        <input class="form-control" name="text" dir="auto" placeholder="${esc(a.title)}…" maxlength="2000" autocomplete="off" ${busy ? "disabled" : ""}>
        <button class="btn-primary" type="submit" ${busy ? "disabled" : ""}><i data-lucide="send"></i></button></form>`).join("")}
      ${status}</div>`;
  }

  // ---------- hover card: the whole notification, beside the card the mouse rests on ----------
  let hoverTimer = null;
  let hoverHide = null;
  let hoverId = null;
  function hoverHtml(n) {
    const sug = pendingSuggs(n);
    const tags = [];
    if (n.priority === "urgent") tags.push('<span class="bd-hv-tag urgent">Urgent</span>');
    else if (n.priority === "important") tags.push('<span class="bd-hv-tag important">Important</span>');
    tags.push(`<span class="bd-hv-tag">${esc(isSnoozed(n) ? `Snoozed until ${when(n.snoozed_until)}` : BUCKET_NAME[n.bucket] || n.bucket)}</span>`);
    if (n.category) tags.push(`<span class="bd-hv-tag">${esc(n.category_emoji || "")} ${esc(n.category.replace(/_/g, " "))}</span>`);
    if (n.is_group) tags.push('<span class="bd-hv-tag">Group chat</span>');
    return `<div class="bd-hv-head">${avatar(n.package, appName(n), "sm")}
        <div class="bd-hv-who"><div class="app">${esc(appName(n))}</div><div class="sub" dir="auto">${esc([who(n), when(n.posted_at)].filter(Boolean).join(" · "))}</div></div></div>
      ${n.title ? `<div class="bd-hv-title" dir="auto">${esc(n.title)}</div>` : ""}
      ${n.text ? `<div class="bd-hv-text" dir="auto">${esc(n.text)}</div>` : ""}
      ${n.sub_text ? `<div class="bd-hv-sub" dir="auto">${esc(n.sub_text)}</div>` : ""}
      ${sug.length ? `<div class="bd-hv-sugg">${sug.map((x) => `<div dir="auto">✨ ${esc(x.payload?.title || "Suggestion")}</div>`).join("")}</div>` : ""}
      <div class="bd-hv-tags">${tags.join("")}</div>
      <div class="bd-hv-keys"><span><kbd>Click</kbd> open</span><span><kbd>e</kbd> dismiss</span><span><kbd>s</kbd> snooze</span><span><kbd>x</kbd> select</span></div>`;
  }
  function placeHover(card) {
    const r = card.getBoundingClientRect();
    const h = $.hover;
    const w = h.offsetWidth; const hh = h.offsetHeight;
    const gap = 10;
    let left = r.right + gap;
    if (left + w > innerWidth - 8) left = r.left - gap - w;
    if (left < 8) left = Math.max(8, Math.min(innerWidth - w - 8, r.left));
    let top = Math.min(Math.max(8, r.top - 4), innerHeight - hh - 8);
    if (left === Math.max(8, Math.min(innerWidth - w - 8, r.left))) top = r.bottom + gap + hh > innerHeight ? Math.max(8, r.top - gap - hh) : r.bottom + gap;
    h.style.left = `${Math.round(left)}px`;
    h.style.top = `${Math.round(top)}px`;
  }
  function showHover(card) {
    const n = byId(card.dataset.id);
    if (!n || S.dragIds || !card.isConnected) return;
    if (S.preview && S.focus === n.id) return;
    hoverId = n.id;
    $.hover.innerHTML = hoverHtml(n);
    $.hover.classList.add("on");
    placeHover(card);
  }
  function hideHover() {
    clearTimeout(hoverTimer);
    hoverId = null;
    $.hover?.classList.remove("on");
  }
  function onCardOver(e) {
    const card = e.target.closest?.(".bd-card");
    if (!card || matchMedia("(hover: none)").matches) return;
    clearTimeout(hoverHide);
    if (card.dataset.id === hoverId) return;
    clearTimeout(hoverTimer);
    // Already showing one: follow the mouse at once; else wait a moment so passing over cards stays quiet.
    hoverTimer = setTimeout(() => showHover(card), $.hover.classList.contains("on") ? 60 : 550);
  }
  function onCardOut(e) {
    const card = e.target.closest?.(".bd-card");
    if (!card || card.contains(e.relatedTarget)) return;
    clearTimeout(hoverTimer);
    if (e.relatedTarget?.closest?.(".bd-card")) return;
    hoverHide = setTimeout(hideHover, 120);
  }

  // ---------- actions ----------
  function nextFocusAfter(ids) {
    if (!S.focus || !ids.includes(S.focus)) return S.focus;
    const [ci, ri] = locate(S.focus);
    if (ci < 0) return null;
    const set = new Set(ids);
    const col = COLS[ci].items;
    return (col.slice(ri + 1).find((n) => !set.has(n.id)) || col.slice(0, ri).reverse().find((n) => !set.has(n.id)) || {}).id
      || (COLS.slice(ci + 1).concat(COLS.slice(0, ci)).flatMap((c) => c.items).find((n) => !set.has(n.id)) || {}).id || null;
  }
  // Cards leave with a short collapse, then the board redraws without them.
  function removeLocal(ids) {
    const set = new Set(ids);
    S.focus = nextFocusAfter(ids);
    ids.forEach((id) => S.selected.delete(id));
    const done = () => {
      S.items = S.items.filter((n) => !set.has(n.id));
      S.snoozed = S.snoozed.filter((n) => !set.has(n.id));
      render();
    };
    const els = ids.map((id) => $.board.querySelector(`.bd-card[data-id="${CSS.escape(id)}"]`)).filter(Boolean);
    if (!els.length || ids.length > 40 || matchMedia("(prefers-reduced-motion: reduce)").matches) return done();
    els.forEach((el) => { el.style.height = `${el.offsetHeight}px`; el.classList.add("leaving"); });
    setTimeout(done, 170);
  }
  function remember(label, run) { S.lastUndo = { label, run }; }
  async function undoLast() {
    const u = S.lastUndo;
    if (!u) return toast("Nothing to undo");
    S.lastUndo = null;
    $.toast.classList.add("hidden");
    try { await u.run(); toast(`Undone: ${u.label}`); } catch (e) { toast(`Couldn't undo: ${e.message}`); }
    load({ quiet: true });
  }
  const serverUndo = (id) => () => api(`/api/undo/${encodeURIComponent(id)}`, { method: "POST", body: {} });

  async function dismiss(ids) {
    ids = ids.filter(Boolean);
    if (!ids.length) return;
    const active = ids.filter((id) => byId(id) && !isSnoozed(byId(id))).length;
    removeLocal(ids);
    try {
      const r = await api("/api/notifications/status", { body: { ids, status: "dismissed" } });
      S.cleared += ids.length;
      S.counts.active = Math.max(0, (S.counts.active || 0) - active);
      const label = `Dismissed ${plural(ids.length, "notification")}`;
      if (r.undo_id) { remember(label, async () => { await serverUndo(r.undo_id)(); S.cleared = Math.max(0, S.cleared - ids.length); }); }
      toast(label, !!r.undo_id);
    } catch (e) { toast(`Failed: ${e.message}`); }
    load({ quiet: true });
  }

  async function snooze(ids, opt) {
    ids = ids.filter(Boolean);
    if (!ids.length) return;
    if (!opt.clear) removeLocal(ids);
    try {
      const r = await api("/api/notifications/snooze", { body: { ids, ...opt } });
      if (opt.clear) { toast(`Back in the board: ${plural(ids.length, "notification")}`); }
      else {
        S.cleared += ids.length;
        const label = `Snoozed ${plural(ids.length, "notification")} until ${when(r.until)}`;
        remember(label, async () => { await api("/api/notifications/snooze", { body: { ids, clear: true } }); S.cleared = Math.max(0, S.cleared - ids.length); });
        toast(label, true);
      }
    } catch (e) { toast(`Failed: ${e.message}`); }
    load({ quiet: true });
  }

  async function moveTo(ids, bucket) {
    ids = ids.filter((id) => byId(id) && !isSnoozed(byId(id)));
    if (!ids.length) return;
    for (const id of ids) { const n = byId(id); if (n) n.bucket = bucket; }
    render();
    try {
      const r = await api("/api/notifications/bucket", { body: { ids, bucket } });
      if (r.undo_id) remember(r.message, serverUndo(r.undo_id));
      toast(r.message || `Moved to ${BUCKET_NAME[bucket]}`, !!r.undo_id);
    } catch (e) { toast(`Failed: ${e.message}`); }
    load({ quiet: true });
  }

  async function setRule(pkg, action, sender = "") {
    try {
      const r = await api("/api/notifications/rules", { body: { package: pkg, sender, action } });
      if (r.undo_id) remember(r.message, serverUndo(r.undo_id));
      toast(`${r.message || "Rule saved"}${r.moved ? ` · moved ${r.moved}` : ""}`, !!r.undo_id);
      await loadRules();
    } catch (e) { toast(`Failed: ${e.message}`); }
    load({ quiet: true });
  }
  async function quietApps(ids) {
    const pkgs = [...new Set(ids.map(byId).filter(Boolean).map((n) => n.package))];
    for (const p of pkgs) await setRule(p, "mute");
  }

  async function askDana(kind, id) {
    try {
      const r = await api("/api/chat/context", { body: { kind, id } });
      if (r && r.session_id) A.openSession(r.session_id);
    } catch (e) { toast(`Couldn't start a chat: ${e.message}`); }
  }

  async function phoneAction(n, action, text = "") {
    const label = action === "open" ? "Opening on your phone" : text ? "Sending from your phone" : `Pressing “${action}”`;
    S.actions[n.id] = { state: "pending", text: `${label}…` };
    renderPreview();
    let req;
    try {
      req = await api(`/api/notifications/${encodeURIComponent(n.id)}/act`, { body: { action, text } });
    } catch (e) {
      S.actions[n.id] = { state: "failed", text: e.message };
      return renderPreview();
    }
    const started = Date.now();
    while (req && req.status === "pending" && Date.now() - started < 130000) {
      await new Promise((r) => setTimeout(r, 1200));
      try { req = await api(`/api/notifications/requests/${encodeURIComponent(req.id)}`); } catch (_) { /* retry */ }
    }
    S.actions[n.id] = req?.status === "done" ? { state: "done", text: action === "open" ? "Opened on your phone ✓" : text ? "Sent ✓" : `“${action}” pressed ✓` }
      : req?.status === "expired" ? { state: "failed", text: "Your phone didn't answer — is it online?" }
        : { state: "failed", text: `Your phone couldn't do it${req?.error ? `: ${req.error}` : ""}` };
    renderPreview();
    if (req?.status === "done") setTimeout(() => load({ quiet: true }), 2500);
  }

  async function suggAction(act, id) {
    const s = S.suggestions.find((x) => x.id === id) || all().flatMap((n) => n.suggestions || []).find((x) => x.id === id);
    try {
      if (act === "sugg-accept") {
        await api(`/api/suggestions/${encodeURIComponent(id)}/accept`, { body: {} });
        toast(s?.kind === "event" ? "Added to your calendar" : "Task created");
      } else if (act === "sugg-dismiss") {
        S.suggestions = S.suggestions.filter((x) => x.id !== id);
        render();
        await api(`/api/suggestions/${encodeURIComponent(id)}/dismiss`, { body: {} });
        toast("Suggestion dismissed");
      } else if (act === "sugg-ask") return askDana("suggestion", id);
    } catch (e) { toast(`Failed: ${e.message}`); }
    load({ quiet: true });
  }
  async function dismissAllSuggs() {
    const ids = S.suggestions.map((s) => s.id);
    if (!ids.length || !confirm(`Dismiss all ${ids.length} suggestions?`)) return;
    S.suggestions = [];
    render();
    try { await api("/api/suggestions/bulk", { body: { ids, action: "dismiss" } }); toast(`${plural(ids.length, "suggestion")} dismissed`); } catch (e) { toast(`Failed: ${e.message}`); }
    load({ quiet: true });
  }

  function snoozeChoices() {
    const at = (days, h) => { const d = new Date(); d.setDate(d.getDate() + days); d.setHours(h, 0, 0, 0); return d; };
    const now = new Date();
    const out = [
      { label: "1 hour", opt: { minutes: 60 } },
      { label: "3 hours", opt: { minutes: 180 } },
    ];
    const eve = at(0, 20);
    if (eve - now > 30 * 60000) out.push({ label: "This evening", opt: { until: eve.toISOString() }, hint: "20:00" });
    const mor = at(1, 8);
    out.push({ label: "Tomorrow morning", opt: { until: mor.toISOString() }, hint: mor.toLocaleDateString(undefined, { weekday: "short" }) + " 08:00" });
    const mon = at(((8 - now.getDay()) % 7) || 7, 8);
    out.push({ label: "Next week", opt: { until: mon.toISOString() }, hint: mon.toLocaleDateString(undefined, { weekday: "short", day: "numeric" }) });
    return out;
  }
  function snoozeMenu(anchor, ids) {
    if (!ids.length || !anchor) return;
    A.menu(anchor, snoozeChoices().map((c) => ({ label: c.label, hint: c.hint || "", icon: "clock", onSelect: () => snooze(ids, c.opt) })), { label: "Snooze until" });
  }

  function colMenu(btn, col) {
    const ids = col.items.map((n) => n.id);
    const items = [];
    if (ids.length) {
      items.push({ label: `Select all ${ids.length}`, icon: "check-square", onSelect: () => selectIds(ids, true) });
      if (col.key !== "snoozed") items.push({ label: `Snooze all ${ids.length}…`, icon: "clock", onSelect: () => snoozeMenu(btn, ids) });
      if (col.kind !== "bucket" || col.key !== "needs_you") items.push({ label: "Move all to Needs you", icon: "arrow-up", onSelect: () => moveTo(ids, "needs_you") });
      if (col.kind !== "bucket" || col.key !== "dismiss") items.push({ label: "Move all to Noise", icon: "arrow-down", onSelect: () => moveTo(ids, "dismiss") });
    }
    if (col.kind === "app" || (col.kind === "person" && col.isApp)) {
      items.push(null);
      const rule = ruleFor(col.pkg);
      for (const r of RULES) items.push({ label: `${col.name}: ${r.label}`, icon: r.id === rule ? "check" : "", disabled: r.id === rule, onSelect: () => setRule(col.pkg, r.id) });
    } else if (col.kind === "person" && col.person) {
      items.push(null);
      const rule = ruleFor(col.pkg, col.person);
      for (const r of RULES) items.push({ label: `${col.person} on ${col.appLabel}: ${r.label}`, icon: r.id === rule ? "check" : "", disabled: r.id === rule, onSelect: () => setRule(col.pkg, r.id, col.person) });
    } else if (col.key === "dismiss" && ids.length) {
      items.push(null, { label: "Quiet every app here", icon: "volume-x", onSelect: () => quietApps(ids) });
    }
    if (!items.length) return;
    A.menu(btn, items, { label: `${col.name} actions` });
  }

  // ---------- selection ----------
  function selectIds(ids, on) {
    for (const id of ids) { if (on) S.selected.add(id); else S.selected.delete(id); }
    render();
  }
  function toggleSelect(id, range) {
    if (range && S.anchor) {
      const o = order();
      const a = o.indexOf(S.anchor); const b = o.indexOf(id);
      if (a >= 0 && b >= 0) for (let i = Math.min(a, b); i <= Math.max(a, b); i++) S.selected.add(o[i]);
    } else if (S.selected.has(id)) S.selected.delete(id);
    else S.selected.add(id);
    S.anchor = id;
    render();
  }
  function targets() {
    if (S.selected.size) return [...S.selected];
    return S.focus ? [S.focus] : [];
  }
  function focusCard(id, { scroll = true } = {}) {
    S.focus = id;
    $.board.querySelectorAll(".bd-card.focus").forEach((c) => c.classList.remove("focus"));
    const el = id && $.board.querySelector(`.bd-card[data-id="${CSS.escape(id)}"]`);
    if (el) {
      el.classList.add("focus");
      if (scroll) el.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
    renderPreview();
  }

  // ---------- events ----------
  function onBoardClick(e) {
    const t = e.target;
    const actEl = t.closest("[data-act]");
    const act = actEl?.dataset.act;
    const colEl = t.closest(".bd-col");
    const col = colEl && COLS.find((c) => c.key === colEl.dataset.col);
    const sugg = t.closest("[data-sugg]")?.dataset.sugg;
    if (sugg && act) return suggAction(act, sugg);
    if (act === "sugg-dismiss-all") return dismissAllSuggs();
    if (col && t.closest(".bd-col-head")) {
      if (act === "col-select") {
        const ids = col.items.map((n) => n.id);
        return selectIds(ids, !ids.every((id) => S.selected.has(id)));
      }
      if (act === "col-clear") return clearColumn(col);
      if (act === "col-menu") return colMenu(actEl, col);
      return;
    }
    const card = t.closest(".bd-card");
    hideHover();
    if (!card) { if (!t.closest(".bd-col") && S.preview && S.focus) { S.preview = false; renderPreview(); renderTop(); } return; }
    const id = card.dataset.id;
    if (act === "select" || e.metaKey || e.ctrlKey || (e.shiftKey && S.anchor)) { e.preventDefault(); return toggleSelect(id, e.shiftKey); }
    if (act === "dismiss") return dismiss([id]);
    if (act === "snooze") return snoozeMenu(actEl, [id]);
    if (act === "unsnooze") return snooze([id], { clear: true });
    if (act === "to-needs") return moveTo([id], "needs_you");
    if (act === "to-noise") return moveTo([id], "dismiss");
    S.anchor = id;
    if (S.selected.size) return toggleSelect(id, false);
    // A second click on the open card closes the preview.
    if (S.preview && S.focus === id && $.root.classList.contains("previewing")) { S.preview = false; renderPreview(); return renderTop(); }
    S.preview = true;
    focusCard(id, { scroll: false });
    renderTop();
  }

  function clearColumn(col) {
    const ids = col.items.map((n) => n.id);
    if (!ids.length) return;
    if (col.key === "needs_you" && !confirm(`Dismiss all ${ids.length} that Dana thinks need you?`)) return;
    dismiss(ids);
  }

  function onPreviewClick(e) {
    const b = e.target.closest("[data-act]");
    if (!b) return;
    const n = byId(S.focus);
    const act = b.dataset.act;
    const sugg = b.closest("[data-sugg]")?.dataset.sugg;
    if (sugg) return suggAction(act, sugg);
    if (act === "pv-close") { S.preview = false; return render(); }
    if (!n) return;
    const sameApp = () => S.items.filter((x) => x.package === n.package).map((x) => x.id);
    const samePerson = () => S.items.filter((x) => person(x) && person(x) === person(n)).map((x) => x.id);
    switch (act) {
      case "dismiss": return dismiss([n.id]);
      case "snooze": return snoozeMenu(b, [n.id]);
      case "unsnooze": return snooze([n.id], { clear: true });
      case "ask": return askDana("notification", n.id);
      case "watch": return watchThis(n);
      case "bucket": return moveTo([n.id], b.dataset.bucket);
      case "rule": return setRule(n.package, b.dataset.rule);
      case "sender-rule": return setRule(n.package, b.dataset.rule, n.sender || "");
      case "phone": return phoneAction(n, b.dataset.action);
      case "select-app": return selectIds(sameApp(), true);
      case "clear-app": return dismiss(sameApp());
      case "select-person": return selectIds(samePerson(), true);
      case "clear-person": return dismiss(samePerson());
    }
  }
  function onPreviewSubmit(e) {
    const f = e.target.closest("form[data-act=reply]");
    if (!f) return;
    e.preventDefault();
    const n = byId(S.focus);
    const text = f.querySelector("input").value.trim();
    if (n && text) phoneAction(n, f.dataset.action, text);
  }

  function onBulkClick(e) {
    const b = e.target.closest("[data-act]");
    if (!b) return;
    const ids = [...S.selected];
    switch (b.dataset.act) {
      case "bulk-dismiss": return dismiss(ids);
      case "bulk-snooze": return snoozeMenu(b, ids);
      case "bulk-unsnooze": return snooze(ids.filter((id) => isSnoozed(byId(id) || {})), { clear: true });
      case "bulk-needs": return moveTo(ids, "needs_you");
      case "bulk-noise": return moveTo(ids, "dismiss");
      case "bulk-quiet": return quietApps(ids);
      case "select-clear": S.selected.clear(); return render();
    }
  }

  // Drag cards onto one of Dana's columns (move) or the dock (act).
  function onDragStart(e) {
    const card = e.target.closest?.(".bd-card");
    if (!card) return;
    const id = card.dataset.id;
    S.dragIds = S.selected.has(id) ? [...S.selected] : [id];
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", S.dragIds.join(","));
    if (S.dragIds.length > 1) {
      const ghost = document.createElement("div");
      ghost.className = "bd-ghost";
      ghost.textContent = `${S.dragIds.length} notifications`;
      document.body.appendChild(ghost);
      e.dataTransfer.setDragImage(ghost, 20, 16);
      setTimeout(() => ghost.remove(), 0);
    }
    S.dragIds.forEach((x) => $.board.querySelector(`.bd-card[data-id="${CSS.escape(x)}"]`)?.classList.add("dragging"));
    $.dockCount.textContent = S.dragIds.length > 1 ? `${S.dragIds.length} notifications` : "1 notification";
    $.root.classList.add("dragging");
  }
  function dropTarget(e) {
    const dock = e.target.closest?.("[data-drop]");
    if (dock) return { el: dock, drop: dock.dataset.drop };
    const col = e.target.closest?.(".bd-col.droppable");
    if (col) return { el: col, drop: `col:${col.dataset.col}` };
    return null;
  }
  function onDragOver(e) {
    if (!S.dragIds) return;
    const t = dropTarget(e);
    document.querySelectorAll(".bd-over").forEach((x) => x !== t?.el && x.classList.remove("bd-over"));
    if (!t) return;
    e.preventDefault();
    t.el.classList.add("bd-over");
  }
  function onDrop(e) {
    if (!S.dragIds) return;
    const t = dropTarget(e);
    const ids = S.dragIds;
    endDrag();
    if (!t) return;
    e.preventDefault();
    const d = t.drop;
    if (d === "dismiss") return dismiss(ids);
    if (d === "snooze-1h") return snooze(ids, { minutes: 60 });
    if (d === "snooze-tomorrow") return snooze(ids, snoozeChoices().find((c) => c.label === "Tomorrow morning").opt);
    if (d === "quiet") return quietApps(ids);
    if (d === "col:snoozed") return snooze(ids, snoozeChoices().find((c) => c.label === "Tomorrow morning").opt);
    if (d.startsWith("col:")) return moveTo(ids, d.slice(4));
  }
  function endDrag() {
    S.dragIds = null;
    $.root.classList.remove("dragging");
    document.querySelectorAll(".bd-over, .bd-card.dragging").forEach((x) => x.classList.remove("bd-over", "dragging"));
  }

  function onKey(e) {
    if (!S.visible) return;
    hideHover();
    S.lastInput = Date.now();
    if (!$.modal.classList.contains("hidden")) { if (e.key === "Escape") closeModal(); return; }
    const tag = (e.target.tagName || "").toLowerCase();
    if (tag === "input" || tag === "textarea" || tag === "select" || e.target.isContentEditable) {
      if (e.key === "Escape" && e.target === $.search) $.search.blur();
      return;
    }
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    if (document.querySelector(".dn-menu")) return;
    const k = e.key;
    const move = (dc, dr) => {
      if (!COLS.some((c) => c.items.length)) return;
      let [ci, ri] = S.focus ? locate(S.focus) : [-1, -1];
      if (ci < 0) { ci = COLS.findIndex((c) => c.items.length); ri = 0; }
      else if (dc) {
        let nc = ci;
        do { nc += dc; } while (nc >= 0 && nc < COLS.length && !COLS[nc].items.length);
        if (nc < 0 || nc >= COLS.length) return;
        ci = nc; ri = Math.min(ri, COLS[ci].items.length - 1);
      } else ri = Math.max(0, Math.min(COLS[ci].items.length - 1, ri + dr));
      const id = COLS[ci].items[ri].id;
      if (e.shiftKey && dr) { S.selected.add(S.focus || id); S.selected.add(id); S.focus = id; render(); return; }
      focusCard(id);
    };
    const focusCol = () => { const [ci] = S.focus ? locate(S.focus) : [-1]; return ci >= 0 ? COLS[ci] : null; };
    let handled = true;
    if (k === "j" || k === "ArrowDown" || k === "J") move(0, 1);
    else if (k === "k" || k === "ArrowUp" || k === "K") move(0, -1);
    else if (k === "h" || k === "ArrowLeft") move(-1, 0);
    else if (k === "l" || k === "ArrowRight") move(1, 0);
    else if (k === "e" || k === "#") dismiss(targets());
    else if (k === "E") { const c = focusCol(); if (c) clearColumn(c); }
    else if (k === "s") {
      const ids = targets();
      const anchor = S.selected.size ? $.bulk.querySelector("[data-act=bulk-snooze]") : ($.preview.querySelector("[data-act=snooze]") || $.board.querySelector(".bd-card.focus [data-act=snooze]"));
      snoozeMenu(anchor, ids);
    }
    else if (k === "u") moveTo(targets(), "needs_you");
    else if (k === "n") moveTo(targets(), "dismiss");
    else if (k === "c") moveTo(targets(), "normal");
    else if (k === "x") { if (S.focus) toggleSelect(S.focus, false); }
    else if (k === "X") { const c = focusCol(); if (c) { const ids = c.items.map((n) => n.id); selectIds(ids, !ids.every((id) => S.selected.has(id))); } }
    else if (k === "q") quietApps(targets());
    else if (k === " " || k === "p") { S.preview = !S.preview; render(); }
    else if (k === "Enter") { S.preview = true; render(); }
    else if (k === "o") { const n = byId(S.focus); if (n?.on_phone) phoneAction(n, "open"); }
    else if (k === "a") { if (S.focus) askDana("notification", S.focus); }
    else if (k === "z") undoLast();
    else if (k === "/") $.search.focus();
    else if (k === "g") setGroup(GROUPINGS[(GROUPINGS.findIndex((g) => g.id === S.group) + 1) % GROUPINGS.length].id);
    else if (/^[1-5]$/.test(k)) setGroup(GROUPINGS[+k - 1].id);
    else if (k === "i") { S.showSummaries = !S.showSummaries; store("bd.summaries", S.showSummaries ? "1" : "0"); render(); }
    else if (k === "r") { load(); loadSummaries(true); }
    else if (k === "?") help();
    else if (k === "Escape") {
      if (S.selected.size) { S.selected.clear(); render(); }
      else if (S.preview && S.focus) { S.preview = false; render(); }
      else if (S.focus) { S.focus = null; render(); }
      else handled = false;
    } else handled = false;
    if (handled) e.preventDefault();
  }

  function setGroup(id) {
    if (S.group === id) return;
    S.group = id;
    store("bd.group", id);
    S.anchor = null;
    render();
    if (S.focus) focusCard(S.focus);
  }

  function help() {
    const keys = [["j k  ↓ ↑", "Next / previous card"], ["h l  ← →", "Column to the left / right"], ["Shift + j / k", "Extend the selection"],
      ["x", "Select the card"], ["Shift + X", "Select the column"], ["Shift / Ctrl + click", "Select a range / one more"],
      ["e", "Dismiss (the selection, else the card)"], ["Shift + E", "Clear the whole column"], ["s", "Snooze…"],
      ["u / c / n", "Move to Needs you / Can wait / Noise"], ["q", "Quiet the app (its future ones are noise)"],
      ["z", "Undo the last action"], ["Space", "Show / hide the preview"], ["o", "Open on the phone"], ["a", "Ask Dana about it"],
      ["1 – 5  /  g", "Group by sort, app, person, category, age"], ["i", "Show / hide Dana's summaries"],
      ["/", "Search"], ["r", "Refresh"], ["Esc", "Clear selection / close"], ["Drag", "Onto a column or the dock below"]];
    $.modal.innerHTML = `<div class="ibx-modal-card bd-help"><h3>Board shortcuts</h3><div class="ibx-keys">${keys.map(([k, d]) => `<span><kbd>${esc(k)}</kbd></span><span>${esc(d)}</span>`).join("")}</div>
      <div class="ibx-btns" style="justify-content:flex-end;margin-top:16px"><button class="btn-secondary" data-act="modal-close">Close</button></div></div>`;
    $.modal.classList.remove("hidden");
  }
  function closeModal() { $.modal.classList.add("hidden"); $.modal.innerHTML = ""; }

  function toast(msg, undo = false) {
    clearTimeout(toastTimer);
    $.toast.innerHTML = `<span>${esc(msg)}</span>${undo ? '<button data-act="undo">Undo <kbd>z</kbd></button>' : ""}`;
    $.toast.classList.remove("hidden");
    $.toast.onclick = (e) => { if (e.target.closest("[data-act=undo]")) undoLast(); };
    toastTimer = setTimeout(() => $.toast.classList.add("hidden"), undo ? 7000 : 3500);
  }

  // ---------- lifecycle ----------
  const TEMPLATE = `
    <header class="top-bar bd-top">
      <div class="ibx-titles"><span class="top-bar-title">Inbox</span><span class="ibx-kicker" id="bd-kicker"></span></div>
      <div class="dn-seg ibx-viewswitch" role="group" aria-label="View">
        <button class="dn-seg-btn" type="button" id="bd-list" aria-pressed="false" title="The Inbox as a list">List</button>
        <button class="dn-seg-btn" type="button" aria-pressed="true">Board</button>
      </div>
      <div class="bd-seg" id="bd-groups" role="tablist" aria-label="Group by"></div>
      <div class="ibx-search bd-search"><i data-lucide="search"></i><input type="search" id="bd-search" placeholder="Search   /" autocomplete="off"></div>
      <div class="top-bar-actions">
        <button class="icon-btn" id="bd-summary-toggle" title="Dana's summaries (i)"><i data-lucide="sparkles"></i></button>
        <button class="icon-btn" id="bd-preview-toggle" title="Preview pane (Space)"><i data-lucide="panel-right"></i></button>
        <button class="icon-btn" id="bd-help" title="Keyboard shortcuts (?)"><i data-lucide="keyboard"></i></button>
        <button class="icon-btn" id="bd-refresh" title="Refresh (r)"><i data-lucide="refresh-cw"></i></button>
        <button class="chip" id="bd-loops" title="What is waiting on you and on others"><i data-lucide="repeat" style="width:14px;height:14px"></i><span>Loops</span></button>
      </div>
      <div class="bd-progress" id="bd-progress"><i></i></div>
    </header>
    <div class="bd-glance hidden" id="bd-glance"></div>
    <div class="bd" id="bd-root">
      <div class="bd-board" id="bd-board" tabindex="-1"></div>
      <aside class="bd-preview" id="bd-preview" aria-label="Preview"></aside>
      <div class="bd-bulk hidden" id="bd-bulk"></div>
      <div class="bd-dock" id="bd-dock" aria-hidden="true">
        <span class="bd-dock-n" id="bd-dock-n"></span>
        <div class="bd-drop" data-drop="dismiss"><i data-lucide="check"></i>Dismiss</div>
        <div class="bd-drop" data-drop="snooze-1h"><i data-lucide="clock"></i>Snooze 1 h</div>
        <div class="bd-drop" data-drop="snooze-tomorrow"><i data-lucide="sunrise"></i>Tomorrow 08:00</div>
        <div class="bd-drop danger" data-drop="quiet"><i data-lucide="volume-x"></i>Quiet the app</div>
      </div>
    </div>
    <div class="bd-hover" id="bd-hover" role="tooltip"></div>
    <div class="ibx-toast hidden" id="bd-toast" role="status" aria-live="polite"></div>
    <div class="ibx-modal hidden" id="bd-modal"></div>`;

  function init(el) {
    el.innerHTML = TEMPLATE;
    const g = (id) => el.querySelector(`#${id}`);
    $ = { root: g("bd-root"), board: g("bd-board"), preview: g("bd-preview"), bulk: g("bd-bulk"), toast: g("bd-toast"), modal: g("bd-modal"),
      kicker: g("bd-kicker"), groups: g("bd-groups"), search: g("bd-search"), progress: g("bd-progress"), glance: g("bd-glance"),
      summaryToggle: g("bd-summary-toggle"), hover: g("bd-hover"), previewToggle: g("bd-preview-toggle"), dockCount: g("bd-dock-n") };
    S.group = store("bd.group") || "sort";
    if (!GROUPINGS.some((x) => x.id === S.group)) S.group = "sort";
    S.showSummaries = store("bd.summaries") !== "0";
    el.addEventListener("load", onIconEvent, true);
    el.addEventListener("error", onIconEvent, true);
    $.groups.addEventListener("click", (e) => { const b = e.target.closest("[data-group]"); if (b) setGroup(b.dataset.group); });
    $.board.addEventListener("click", onBoardClick);
    $.board.addEventListener("dragstart", (e) => { hideHover(); onDragStart(e); });
    $.board.addEventListener("mouseover", onCardOver);
    $.board.addEventListener("mouseout", onCardOut);
    $.board.addEventListener("scroll", hideHover, true);
    $.hover.addEventListener("mouseenter", () => clearTimeout(hoverHide));
    $.hover.addEventListener("mouseleave", () => { hoverHide = setTimeout(hideHover, 120); });
    // The mouse wheel over the board (not over a column that scrolls itself) scrolls the columns sideways.
    $.board.addEventListener("wheel", (e) => {
      if ($.board.classList.contains("fit") || e.shiftKey || Math.abs(e.deltaX) > Math.abs(e.deltaY)) return;
      const body = e.target.closest(".bd-col-body");
      if (body && body.scrollHeight > body.clientHeight) return;
      if ($.board.scrollWidth <= $.board.clientWidth) return;
      $.board.scrollLeft += e.deltaY;
      e.preventDefault();
    }, { passive: false });
    $.board.addEventListener("dragend", endDrag);
    $.root.addEventListener("dragover", onDragOver);
    $.root.addEventListener("drop", onDrop);
    $.preview.addEventListener("click", onPreviewClick);
    $.preview.addEventListener("submit", onPreviewSubmit);
    $.bulk.addEventListener("click", onBulkClick);
    $.summaryToggle.addEventListener("click", () => { S.showSummaries = !S.showSummaries; store("bd.summaries", S.showSummaries ? "1" : "0"); render(); });
    $.previewToggle.addEventListener("click", () => { S.preview = !S.preview; render(); });
    g("bd-help").addEventListener("click", help);
    g("bd-refresh").addEventListener("click", () => { load(); loadSummaries(true); });
    g("bd-list").addEventListener("click", () => A.open("inbox"));
    g("bd-loops").addEventListener("click", () => A.open("loops"));
    $.modal.addEventListener("click", (e) => { if (e.target === $.modal || e.target.closest("[data-act=modal-close]")) closeModal(); });
    $.search.addEventListener("input", () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => { S.q = $.search.value.trim(); S.focus = null; load(); }, 250);
    });
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", () => { S.lastInput = Date.now(); }, true);
    document.addEventListener("visibilitychange", () => { if (!document.hidden && S.visible) load({ quiet: true }); });
  }

  function show() {
    S.visible = true;
    if (location.hash !== "#board") history.replaceState(null, "", "#board");
    load();
    loadSummaries();
    loadRules();
    clearInterval(pollTimer);
    pollTimer = setInterval(() => {
      // Never redraw under the user's hands: a menu, a drag, a dialog, typing, or input in the last few seconds.
      if (document.hidden || S.dragIds || document.querySelector(".dn-menu") || !$.modal.classList.contains("hidden")) return;
      if (Date.now() - S.lastInput < 8000 || $.preview.contains(document.activeElement)) return;
      load({ quiet: true });
    }, POLL_MS);
  }
  function hide() {
    if (S.visible && location.hash === "#board") history.replaceState(null, "", location.pathname + location.search);
    S.visible = false;
    hideHover();
    clearInterval(pollTimer);
    endDrag();
  }

  // The Inbox's badge (inbox.js polls it; the board, a view of the Inbox, refreshes it while open): what needs the user + suggestions waiting.
  function setBadge(c) { A?.badge?.((c.needs_you || 0) + (c.pending_suggestions || 0)); }
  async function pollBadge() {
    if (S.visible || document.hidden) return;
    try { setBadge((await api("/api/notifications?status=active&bucket=needs_you&limit=1")).counts || {}); } catch (_) { /* offline */ }
  }

  Dana.panel({
    opens: ["notification"],
    start(api) { A = api; },
    mount(el, api, arg) {
      A = api;
      if (!el.firstChild) init(el);
      if (arg) { S.focus = String(arg); S.preview = true; }
      show();
    },
    unmount: hide,
  });
})();
