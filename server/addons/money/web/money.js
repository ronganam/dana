/* Money — bank and card transactions, investment accounts (docs/money.md "Money tab"), the money addon's
 * page. The pure part is money-core.js; the Overview / Where it went / Plan / Save / Investments / Meal card
 * views are drawn by money-dash.js (DanaMoneyDash); both load first (Dana.panel `scripts`).
 *
 * Views: Overview · Where it went · Plan · Save · Investments (only with an investment account) · Meal card
 * (only with a meal card) · Transactions; the header's month switcher hides on Plan, Save, Investments and
 * Meal card (not tied to a month). Each view loads what it shows (cached per URL; a change elsewhere
 * refetches the view on screen and marks the rest stale):
 *   GET    /api/money/overview?month=           tiles (left until payday), banners, sources' states (every view)
 *   GET    /api/money/categories?period=        the category taxonomy (the picker, labels)
 *   GET    /api/money/insights?month=           Overview: insight cards
 *   GET    /api/money/pace?month=               Overview: everyday pace
 *   GET    /api/money/balance?days=90|180|365   Overview: coming up · Plan: bank balance, installment plans
 *   GET    /api/money/cashflow?n=12&end=        Overview: typical net · Where it went: month by month
 *   GET    /api/money/flow?period=&by=          Where it went: the Flow chart (the month, a pay cycle, a year; by kind / account)
 *   GET    /api/money/flow/slice?…&part=        Where it went: the part of the Flow chart a click dove into
 *   GET    /api/money/trends?month=             Where it went: by group, movers, big purchases, Everyday bars
 *   GET    /api/money/months?n=12               Where it went: the Everything bars
 *   GET    /api/money/merchants?period=YYYY-MM  Where it went: top merchants
 *   GET    /api/money/bills                     Plan: what you pay for (each item's way to save)
 *   GET    /api/money/afford?amount=&payments=&date=&on=&label=   Plan: "Can I afford it?" (when asked) · 409 no_balance
 *   GET    /api/money/recurring                 Plan: regular income
 *   GET    /api/money/portfolio?days=365        Investments: value, history, allocation, holdings, activity
 *   GET    /api/money/savings                   Save: totals, ways to save, spending to watch
 *   GET    /api/money/savings/{key}             one item: polled every 3 s (up to 90 s) while its price check runs
 *   PATCH  /api/money/savings/{key}             {status, snooze_days} · {answers} · {target} · {subitem} → {item, undo_id}
 *   POST   /api/money/savings/{key}/check       "Check prices" (only when pressed) → 202 · 400 needs_answer · 409 · 429 · 503
 *   GET    /api/money/transactions?…            Transactions: the list (filters, search, next_cursor)
 *   GET    /api/money/transactions/{id}         the detail
 *   PATCH  /api/money/transactions/{id}         {category, for_merchant} · {note} · {flow} · {one_off} · {yearly} → undo_id
 *   POST   /api/undo/{id}                       the toast's Undo
 *   GET    /api/money/sources                   logins, their accounts, a pending code_request
 *   GET    /api/money/companies                 the login form's fields
 *   POST / PATCH / DELETE /api/money/sources…   add, update login, remove; …/{id}/sync "Sync now"
 *   POST   /api/money/code-requests/{id}        the SMS sign-in code {code}
 *   GET    /api/money/import/accounts           the accounts statement files can go into (Banks & cards, the import sheet)
 *   POST   /api/money/import/preview            multipart {file, account?, mapping?}: what a file holds, its CSV columns
 *   POST   /api/money/import                    multipart {file, account | new_label + new_kind, mapping?} → {added, duplicates}
 *   GET    /api/money/changes?since=            polled every 30 s while shown (5 s while a sync runs)
 *   POST   /api/chat/context {kind: "transaction", id}   "Ask Dana"
 *
 * Registered with Dana.panel (static/dana.js): the shell shows it only to a user with `money` on. The page's
 * state (view, month, filters, the accounts view) lives in the hash: #money/spending?month=2026-10&category=food
 * (an old #money/cashflow opens Plan).
 * Login details go only into the add / update request bodies: never the URL, the console or storage.
 */
(() => {
  "use strict";
  let C = null;          // DanaMoneyCore (money-core.js), once loaded
  let A = null;          // the page's Dana api (static/dana.js)
  const $ = (id) => document.getElementById(id);
  const esc = (v) => C.esc(v);
  const icons = () => { try { window.lucide?.createIcons(); } catch (_) { /* ignore */ } };
  const icon = (name, cls = "") => `<i data-lucide="${name}"${cls ? ` class="${cls}"` : ""}></i>`;
  const wide = () => ((document.getElementById("mny-scroll") || {}).clientWidth || window.innerWidth) >= 1008;   // 960 px of content (24 px margins): the list beside its detail pane (money.css: @container mny)

  const POLL_MS = 30000, FAST_MS = 5000, PAGE = 50, FAST_FOR_MS = 4 * 60000;
  const CHECK_POLL_MS = 3000, CHECK_POLL_FOR_MS = 90000;
  const GROUP_ICONS = {
    food: "utensils", housing: "house", transport: "car", bills: "receipt", health: "heart-pulse", shopping: "shopping-bag",
    leisure: "ticket", family: "baby", people: "users", finance: "landmark", other: "circle-dashed", income: "arrow-down-left",
  };

  const S = {
    enabled: null, visible: false, wired: false,
    month: "", view: "page", tab: "overview", f: {},   // month and f: set in start, from DanaMoneyCore
    d: {}, stale: new Set(), sources: null, companies: null, taxonomy: null,
    error: "", loaded: false,
    txns: [], next: null, txLoading: false, txError: "", txLoaded: false, txDirty: true,
    openId: null, detail: null, detailError: "", noteDraft: {}, noteBusy: false,
    openBills: new Set(), horizon: 90, invDays: 365, spendMode: "everyday",
    // Spending's explorer: the slice drilled into ({group, category, merchant}); its group / category is the page's focus.
    xp: {},
    // Save: the open card, the card whose target field is open (and what is typed in it), writes in
    // flight, a price check's last answer in words, the running polls, collapsed sections.
    saveOpen: null, saveTarget: null, saveDraft: {}, saveTargetError: "", saveBusy: {}, checkNote: {}, savePolls: {}, pollGaveUp: new Set(), saveKeys: false,
    saveCollapsed: new Set(),
    // Where it went: the Flow's period ("month" = the page's month, or a period name) and split, the path a
    // click dove to ({part, group, category, merchant}; null = the whole chart), the chart's last height. Overview: the payday breakdown open. Plan: collapsed bill sections, the afford form
    // (what is typed, the request in flight, its answer or error).
    flowPeriod: "month", flowBy: "kind", flowPath: null, flowHeight: 0, paydayOpen: false, billsCollapsed: new Set(),
    afford: { amount: "", payments: "1", date: "", on: "card", label: "", busy: false, result: null, resultLabel: "", error: "", query: "" },
    errs: {},            // name → {url, text}: the last fetch of that URL failed (the view says so instead of a skeleton)
    cursor: null, fastUntil: 0,
    sheet: null,
    codeDrafts: {}, codeBusy: {}, codeError: {}, codeSent: {},
    syncBusy: {},
    importAccts: null,   // GET /api/money/import/accounts
  };
  let txSeq = 0, detailSeq = 0, importSeq = 0, affordSeq = 0;
  const fetchSeq = {};
  let pollTimer = null, tickTimer = null, searchTimer = null, toastTimer = null;

  async function request(method, url, body) {
    let r;
    try {
      r = await fetch(url, { method, cache: "no-store", headers: body !== undefined ? { "Content-Type": "application/json" } : {},
                             body: body !== undefined ? JSON.stringify(body) : undefined });
    } catch (_) {
      return { status: 0, body: null };
    }
    let data = null;
    try { data = await r.json(); } catch (_) { /* empty */ }
    return { status: r.status, body: data };
  }

  /** A multipart POST (a statement file): the same answer shape as request(). */
  async function upload(url, form) {
    let r;
    try {
      r = await fetch(url, { method: "POST", cache: "no-store", body: form });
    } catch (_) {
      return { status: 0, body: null };
    }
    let data = null;
    try { data = await r.json(); } catch (_) { /* empty */ }
    return { status: r.status, body: data };
  }

  // ---------- lookups ----------

  function accounts() {
    const map = {};
    (S.sources || []).forEach((s) => (s.accounts || []).forEach((a) => { map[a.id] = { ...a, company: s.company, company_name: s.company_name }; }));
    const ov = lastOverview();
    if (ov) [...(ov.cards || []).map((a) => ({ ...a, kind: "card" })), ...(ov.banks || []).map((a) => ({ ...a, kind: "bank" }))]
      .forEach((a) => { map[a.id] = { ...(map[a.id] || {}), ...a }; });
    return map;
  }
  const acctOf = (id) => accounts()[id];
  /** Whether the Investments view has anything: an investment account in the overview or a login's accounts. */
  const hasInvestments = () => ((lastOverview() || {}).investments || []).length > 0
    || Object.values(accounts()).some((a) => a.kind === "investment");
  /** Whether the Meal card view has anything: a meal card in the overview or a login's accounts. */
  const hasMeals = () => ((lastOverview() || {}).meals || []).length > 0
    || (S.sources || []).some((s) => (s.accounts || []).some((a) => a.kind === "meal"));
  /** A login's kind for its icon: its accounts', else its company's (bank, card, investment). */
  const sourceKind = (s) => ((s.accounts || [])[0] || {}).kind
    || ((S.companies || []).find((c) => c.id === s.company) || {}).kind || "card";
  const acctName = (t) => C.accountName(acctOf(t.account_id)) || t.account_label || "";
  const companyOf = (t) => (acctOf(t.account_id) || {}).company_name || "";
  const catLabel = (key) => C.categoryLabel(S.taxonomy, key);
  const today = () => C.todayIso();
  const thisMonth = () => C.monthOf();
  const isCurrent = () => S.month === thisMonth();
  const lastOverview = () => (S.d.overview ? S.d.overview.body : null);  // any month's: accounts and attention are the same
  const seriesCls = (group) => (group === "income" ? "g-income" : `g-${C.seriesOf(group)}`);
  function rowIcon(t) {
    if (!t.category && t.flow === "card_bill") return ["credit-card", "g-none"];
    if (!t.category && t.flow === "own_transfer") return ["repeat", "g-none"];
    if (!t.group) return ["circle-help", "g-uncategorized"];
    return [GROUP_ICONS[t.group] || "circle", seriesCls(t.group)];
  }

  // ---------- loading ----------

  // What each view shows: a name → its URL for the page's month (and horizon); got(name) is its answer
  // only while that URL is still the one wanted, so a month switch shows skeletons, never the old month.
  const URLS = {
    overview: () => `/api/money/overview?month=${S.month}`,
    sources: () => "/api/money/sources",
    categories: () => `/api/money/categories?period=${S.month}`,
    insights: () => `/api/money/insights?month=${S.month}`,
    pace: () => `/api/money/pace?month=${S.month}`,
    balance: () => `/api/money/balance?days=${S.horizon}`,
    cashflow: () => `/api/money/cashflow?n=12&end=${S.month}`,
    trends: () => `/api/money/trends?month=${S.month}`,
    flow: () => `/api/money/flow?${C.flowQuery(S.flowPeriod, S.month, S.flowBy)}`,
    flowslice: () => `/api/money/flow/slice?${C.flowSliceQuery(S.flowPeriod, S.month, S.flowBy, S.flowPath || {})}`,
    bills: () => "/api/money/bills",
    months: () => `/api/money/months?n=12&end=${S.month}`,
    merchants: () => `/api/money/merchants?period=${S.month}&limit=12`,
    explore: () => { xpSync(); return `/api/money/explore?${C.exploreQuery(S.xp, S.month, S.spendMode)}`; },
    recurring: () => "/api/money/recurring",
    portfolio: () => "/api/money/portfolio?days=365&trades=50",
    meals: () => "/api/money/meals?months=12",
    savings: () => "/api/money/savings",
    overtime: () => "/api/money/over-time?months=12",
    choices: () => "/api/money/choices",
    alerts: () => "/api/money/alerts",
  };
  const VIEW_NEEDS = {
    overview: ["insights", "pace", "cashflow", "trends"], spending: ["explore", "flow", "trends", "merchants", "cashflow"],
    plan: ["bills", "balance", "recurring", "overtime", "choices", "alerts"], save: ["savings"], investments: ["portfolio"], meals: ["meals"], transactions: [],
  };
  function wanted() {
    const names = ["overview", "sources", "categories", ...VIEW_NEEDS[S.tab]];
    if (S.tab === "overview" && isCurrent()) names.push("balance");
    if (S.tab === "spending" && S.flowPath) names.push("flowslice");
    return [...new Set(names)];
  }
  /** The explorer follows the page's focus when something else set it (a mover, Overview's bars). */
  function xpSync() {
    if (C.exploreFocusKey(S.xp) !== (S.f.category || "")) S.xp = C.exploreFocus(S.taxonomy, S.f.category || "");
  }
  /** Drill the explorer to a path: the focus follows it, the slice is fetched. */
  function setXp(xp) {
    S.xp = Object.fromEntries(Object.entries(xp || {}).filter(([, v]) => v));
    S.f = C.cleanFilters({ ...S.f, category: C.exploreFocusKey(S.xp), all: false });
    S.txDirty = true;
    syncHash();
    renderView();
    loadPage().then(() => D.focusExplore(true));
  }
  function got(name) {
    const e = S.d[name];
    return e && e.url === URLS[name]() ? e.body : null;
  }
  /** The error in words when the last fetch of `name`'s current URL failed (not while a newer one runs). */
  function failed(name) {
    const e = S.errs[name];
    return e && e.url === URLS[name]() && !got(name) ? e.text : "";
  }
  let D = null;          // the dashboard views (money-dash.js), made in start

  async function fetchOne(name) {
    const url = URLS[name]();
    const mine = (fetchSeq[name] = (fetchSeq[name] || 0) + 1);
    const r = await request("GET", url);
    if (fetchSeq[name] !== mine) return null;  // a newer fetch of it is on its way
    if (r.status === 200) {
      S.d[name] = { url, body: r.body };
      delete S.errs[name];
      S.stale.delete(name);
      if (name === "sources") S.sources = r.body.sources;
      if (name === "categories") S.taxonomy = r.body.taxonomy;
    } else if (!(r.status === 403 && r.body && r.body.error === "not_connected")) S.errs[name] = { url, text: C.errorText(r.status, r.body) };
    return r;
  }

  async function loadAll() {
    const ch = await request("GET", "/api/money/changes");
    if (ch.status === 200) S.cursor = ch.body.cursor;
    S.stale = new Set(Object.keys(S.d));
    await Promise.all([loadPage(), S.tab === "transactions" ? loadTxns() : null]);
  }

  /** What the view on screen needs and doesn't have (or has stale): fetched together, then one render.
   *  The screen keeps what it shows meanwhile. */
  async function loadPage() {
    const names = wanted().filter((n) => !got(n) || S.stale.has(n));
    if (!names.length) { render(); return; }
    const results = await Promise.all(names.map(async (n) => [n, await fetchOne(n)]));
    if (results.some(([, r]) => r && r.status === 403 && r.body && r.body.error === "not_connected")) { setEnabled(false); return; }
    const ov = results.find(([n]) => n === "overview");
    if (ov && ov[1] && ov[1].status !== 200) {
      S.error = C.errorText(ov[1].status, ov[1].body);
      if (!S.loaded) { render(); return; }
      toast(S.error);
    } else if (ov && ov[1]) S.error = "";
    if (got("overview")) S.loaded = true;
    render();
    schedulePoll();
  }

  async function loadTxns({ more = false, keep = false } = {}) {
    const mine = ++txSeq;
    S.txDirty = false;
    const limit = keep ? Math.min(200, Math.max(PAGE, S.txns.length)) : PAGE;
    const query = C.filtersToQuery(S.f, S.month, { limit, cursor: more ? S.next : "" });
    S.txLoading = true;
    if (!more && !keep) { S.txns = []; S.next = null; S.txLoaded = false; renderTxns(); }
    else if (more) renderMore();
    const r = await request("GET", `/api/money/transactions?${query}`);
    if (mine !== txSeq) return;
    S.txLoading = false;
    if (r.status === 200) {
      S.txns = more ? C.mergeTxns(S.txns, r.body.transactions) : r.body.transactions;
      S.next = r.body.next_cursor;
      S.txError = "";
      S.txLoaded = true;
    } else S.txError = C.errorText(r.status, r.body);
    renderTxns();
  }

  async function loadDetail(id) {
    const mine = ++detailSeq;
    const r = await request("GET", `/api/money/transactions/${encodeURIComponent(id)}`);
    if (mine !== detailSeq || S.openId !== id) return;
    if (r.status === 200) { S.detail = r.body; S.detailError = ""; }
    else if (r.status === 404) { closeDetail(); toast("That transaction isn't there any more."); return; }
    else S.detailError = C.errorText(r.status, r.body);
    renderDetail();
  }

  async function loadSources() {
    const [r] = await Promise.all([fetchOne("sources"), loadImportAccounts(), loadCompanies()]);
    if (r && r.status === 200) render();
  }

  async function loadImportAccounts() {
    const r = await request("GET", "/api/money/import/accounts");
    if (r.status === 200) S.importAccts = r.body.accounts;
    return S.importAccts;
  }

  async function loadCompanies() {
    if (S.companies) return S.companies;
    const r = await request("GET", "/api/money/companies");
    if (r.status === 200) S.companies = r.body.companies;
    return S.companies;
  }

  /** What changed elsewhere (a sync, the phone, Dana): refetch what is on screen, keeping its place. */
  function refresh() {
    S.stale = new Set(Object.keys(S.d));
    loadPage();
    if (S.tab === "transactions") loadTxns({ keep: true });
    else S.txDirty = true;
    if (S.openId) loadDetail(S.openId);
    if (S.afford.query && S.afford.result) runAfford(S.afford.query, S.afford.resultLabel, true);
  }

  // ---------- live ----------

  const anyBusy = () => (S.sources || []).some(C.busy) || Object.keys(S.syncBusy).length > 0;
  function schedulePoll() {
    clearTimeout(pollTimer);
    if (!S.visible || S.enabled !== true) return;
    const fast = anyBusy() || Date.now() < S.fastUntil;
    pollTimer = setTimeout(poll, fast ? FAST_MS : POLL_MS);
  }
  async function poll() {
    if (!S.visible || S.enabled !== true) return;
    if (document.hidden) { schedulePoll(); return; }
    const r = await request("GET", `/api/money/changes${S.cursor ? `?since=${encodeURIComponent(S.cursor)}` : ""}`);
    if (r.status === 200) {
      const changed = r.body.changed && S.cursor !== null;
      S.cursor = r.body.cursor;
      if (changed) { S.syncBusy = {}; refresh(); }
      else renderTop();  // "Synced 2 h ago" moves on
    }
    schedulePoll();
  }
  const goFast = () => { S.fastUntil = Date.now() + FAST_FOR_MS; schedulePoll(); };

  /** Once a second while a code request is open: the countdowns (only their text, so a typed code stays). */
  function tick() {
    document.querySelectorAll("#panel-money [data-countdown]").forEach((n) => {
      const left = C.countdown(n.dataset.countdown, Date.now());
      n.textContent = left;
      if (left === "0:00" && !n.dataset.over) { n.dataset.over = "1"; setTimeout(loadSources, 1500); }
    });
  }

  // ---------- state ----------

  function syncHash() {
    if (!S.visible) return;
    const h = C.stateToHash(S, thisMonth());
    if (location.hash !== h) history.replaceState(history.state, "", location.pathname + location.search + h);
  }
  function setMonth(m) {
    if (!C.isMonth(m) || m > thisMonth() || m === S.month) return;
    S.month = m;
    if (S.sheet && S.sheet.type === "detail") S.sheet = null;
    S.openId = null; S.detail = null;
    S.openBills.clear();
    S.flowPeriod = "month"; S.paydayOpen = false;
    S.txns = []; S.next = null; S.txLoaded = false; S.txDirty = true;
    syncHash();
    render();
    loadPage();
    if (S.tab === "transactions") loadTxns();
  }
  function setFilter(patch) {
    S.f = C.cleanFilters({ ...S.f, ...patch });
    syncHash();
    if (S.tab === "transactions") { renderTxTools(); loadTxns(); }
    else { S.txDirty = true; renderView(); if (S.tab === "spending") loadPage(); }
  }
  /** One of the views (C.TABS). `anchor`: an element id to scroll to once it is drawn. */
  function setTab(tab, { anchor = null } = {}) {
    tab = C.tabOf(tab);
    if (!tab) return;
    const same = tab === S.tab;
    S.tab = tab;
    syncHash();
    if (!same && !wide() && S.sheet && S.sheet.type === "detail") { S.sheet = null; S.openId = null; renderSheet(); }
    render();
    const sc = $("mny-scroll");
    if (anchor) setTimeout(() => $(anchor)?.scrollIntoView({ behavior: "smooth", block: "start" }), 60);
    else if (sc && !same) sc.scrollTop = 0;
    loadPage();
    if (tab === "transactions" && (S.txDirty || !S.txLoaded)) loadTxns();
  }
  function setView(v) {
    S.view = v;
    syncHash();
    render();
    const sc = $("mny-scroll");
    if (sc) sc.scrollTop = 0;
    if (v === "sources") loadSources();
    else loadPage();
  }
  function setHorizon(days) {
    if (S.horizon === days) return;
    S.horizon = days;
    renderView();
    loadPage();
  }
  /** The Flow chart's period (C.flowPeriods' key) or split (kind | account): a new chart, skeleton first. A dive stays
   *  open over another period, not over the other split. */
  function setFlow(patch) {
    const next = { period: S.flowPeriod, by: S.flowBy, ...patch };
    if (next.period === S.flowPeriod && next.by === S.flowBy) return;
    if (next.by !== S.flowBy) S.flowPath = null;
    S.flowPeriod = next.period; S.flowBy = next.by;
    renderView();
    loadPage();
  }
  /** Dive the Flow chart to a path, or back to the whole of it (null). */
  function setFlowPath(path) {
    S.flowPath = path;
    renderView();
    loadPage().then(() => D.focusFlow(true));
    D.focusFlow();
  }
  /** "Can I afford it?": the form's answer (GET afford), its words drawn by money-dash.js. `quiet`: a refetch
   *  after a change elsewhere, which keeps the last answer on screen meanwhile. */
  async function runAfford(query, label, quiet = false) {
    const mine = ++affordSeq;
    Object.assign(S.afford, { busy: !quiet, error: quiet ? S.afford.error : "", query });
    if (!quiet) renderPlan();
    const r = await request("GET", `/api/money/afford?${query}`);
    if (mine !== affordSeq) return;
    S.afford.busy = false;
    if (r.status === 200) Object.assign(S.afford, { result: r.body, resultLabel: label, error: "" });
    else Object.assign(S.afford, { result: null, error: C.affordError(r.status, r.body) });
    renderPlan();
  }
  /** Plan redrawn keeping what is typed in the form. */
  function renderPlan() { if (S.tab === "plan" && S.view === "page") { keepFocus(() => renderView()); } }
  /** A bill's "Ways to save": that item opened in the Save view. */
  function openSaving(key) {
    S.saveOpen = key;
    setTab("save");
    setTimeout(() => { S.saveKeys = true; focusSaving(key); }, 80);
  }
  /** An insight's link: a view, with a category to focus Spending on or a transaction to open. */
  function followLink(view, category, id) {
    if (category) S.f = C.cleanFilters({ ...S.f, category, all: false });
    if (id) { openTxn(id); return; }
    setTab(C.tabOf(view) || "overview");
  }
  /** A transaction from a dashboard view: the Transactions view's pane on a wide screen, a sheet in place on a narrow one. */
  function openTxn(id) {
    if (wide()) { if (S.tab !== "transactions") setTab("transactions"); }
    openDetail(id);
  }
  function setEnabled(on) {
    S.enabled = on;
    render();
  }

  // ---------- render: frame ----------

  function render() {
    if (!$("mny-root")) return;
    renderTop();
    const root = $("mny-root");
    if (S.enabled === false) {
      root.innerHTML = `<div class="mny-off mny-card"><span class="mny-off-icon">${icon("wallet")}</span><h2>Money is off</h2>
        <p>Turn on Money in Addons to bring in your bank and card transactions.</p>
        <button class="btn-primary" data-act="addons">${icon("plug")}<span>Open Addons</span></button></div>`;
      icons();
      return;
    }
    if (S.error && !S.loaded) {
      root.innerHTML = `<div class="mny-off mny-card"><h2>Couldn't load Money</h2><p>${esc(S.error)}</p>
        <button class="btn-secondary" data-act="retry">${icon("refresh-cw")}<span>Try again</span></button></div>`;
      icons();
      return;
    }
    ensureFrame();
    renderTop();                     // again: the toolbar's month switcher is part of the frame
    root.classList.toggle("view-sources", S.view === "sources");
    root.dataset.tab = S.tab;
    $("mny-page").classList.toggle("hidden", S.view !== "page");
    $("mny-sources").classList.toggle("hidden", S.view !== "sources");
    renderBanners();
    renderTabs();
    if (S.view === "sources") renderSources();
    else renderPageBody();
    // A background refresh redraws only the detail sheet: a form or picker keeps what is typed and its scroll.
    if (S.sheet && S.sheet.type === "detail") renderSheet();
    icons();
  }

  function ensureFrame() {
    const root = $("mny-root");
    if ($("mny-page")) return;
    root.innerHTML = `
      <div class="mny-bar" id="mny-bar">
        <nav class="mny-tabs" id="mny-tabs" role="tablist" aria-label="Money views">${C.TABS.map((t) =>
          `<button role="tab" data-tab-go="${t}" id="mny-tab-${t}" aria-controls="mny-view-${t}">${esc(C.TAB_LABELS[t])}</button>`).join("")}<button role="tab" data-act="view-sources" id="mny-tab-accounts" aria-controls="mny-sources">Accounts<span class="mny-dot hidden"></span></button></nav>
        <div class="mny-month" id="mny-month" role="group" aria-label="Month"></div>
      </div>
      <div id="mny-banners" class="mny-banners"></div>
      <div id="mny-page">
        <div id="mny-welcome"></div>
        <div id="mny-body">
          <div class="mny-view" id="mny-view-overview" role="tabpanel" aria-labelledby="mny-tab-overview"></div>
          <div class="mny-view" id="mny-view-spending" role="tabpanel" aria-labelledby="mny-tab-spending"></div>
          <div class="mny-view" id="mny-view-plan" role="tabpanel" aria-labelledby="mny-tab-plan"></div>
          <div class="mny-view" id="mny-view-save" role="tabpanel" aria-labelledby="mny-tab-save"></div>
          <div class="mny-view" id="mny-view-investments" role="tabpanel" aria-labelledby="mny-tab-investments"></div>
          <div class="mny-view" id="mny-view-meals" role="tabpanel" aria-labelledby="mny-tab-meals"></div>
          <div class="mny-view" id="mny-view-transactions" role="tabpanel" aria-labelledby="mny-tab-transactions">
            <div class="mny-tx">
              <section class="mny-tx-list" aria-label="Transactions"><div id="mny-txtools"></div><div id="mny-txns"></div></section>
              <aside class="mny-tx-detail" id="mny-detail" aria-label="Transaction details"></aside>
            </div>
          </div>
        </div>
      </div>
      <div id="mny-sources" class="hidden"></div>`;
  }

  /** The header (title, "Synced …", Add on Accounts) and the toolbar's month switcher: always in the same place,
   *  kept but hidden (its room stays) on the views that aren't tied to a month and on Accounts. */
  function renderTop() {
    const title = $("mny-title"), month = $("mny-month"), status = $("mny-status");
    if (!title) return;
    const sources = S.view === "sources";
    const acc = $("mny-tab-accounts");
    const attention = (S.sources || []).some((s) => ["needs_attention", "needs_code", "failing"].includes(s.state));
    acc?.querySelector(".mny-dot")?.classList.toggle("hidden", !attention);
    if (!month) return;
    const monthless = sources || !C.usesMonth(S.tab);
    month.classList.toggle("off", monthless);
    month.setAttribute("aria-hidden", String(monthless));
    if (S.enabled === true) {
      const m = S.month;
      const next = C.shiftMonth(m, 1);
      const tab = monthless ? ` tabindex="-1"` : "";
      month.innerHTML = `<button class="mny-mbtn" data-month="${C.shiftMonth(m, -1)}" aria-label="Previous month" title="${esc(C.monthLabel(C.shiftMonth(m, -1)))}"${tab}>${icon("chevron-left")}</button>
        <button class="mny-mlabel${isCurrent() ? "" : " past"}" data-act="this-month" title="${isCurrent() ? "This month" : "Back to this month"}"${tab}>${esc(C.monthLabel(m))}</button>
        <button class="mny-mbtn" data-month="${next}" aria-label="Next month" ${next > thisMonth() ? "disabled" : ""} title="${esc(C.monthLabel(next))}"${tab}>${icon("chevron-right")}</button>`;
    }
    const hs = C.headerStatus(S.sources, Date.now());
    status.innerHTML = S.enabled === true && hs.text
      ? `<span class="mny-state tone-${hs.tone}">${hs.tone === "busy" ? `<span class="mny-spin"></span>` : `<span class="mny-sdot"></span>`}<span class="mny-state-t">${esc(hs.text)}</span></span>` : "";
  }

  function renderPageBody() {
    const ov = got("overview");
    const welcome = $("mny-welcome"), body = $("mny-body");
    const sources = S.sources || [];
    const cf = got("cashflow");
    const anything = (ov && ((ov.spent && ov.spent.count) || (ov.income && ov.income.count))) || (cf && cf.months.some((m) => m.income || m.spent)) || S.txns.length;
    if (S.loaded && ov && !sources.length && !anything) {
      welcome.innerHTML = welcomeHtml();
      body.classList.add("hidden");
      return;
    }
    const firstSync = S.loaded && sources.length && sources.every((s) => !s.last_ok_at) && !anything;
    welcome.innerHTML = firstSync ? firstSyncHtml() : "";
    body.classList.toggle("hidden", Boolean(firstSync));
    if (firstSync) return;
    renderTabs();
    renderView();
  }

  function renderTabs() {
    const shown = C.visibleTabs({ investments: hasInvestments(), meals: hasMeals() }, S.tab);
    const acc = $("mny-tab-accounts");
    if (acc) { const on = S.view === "sources"; acc.classList.toggle("on", on); acc.setAttribute("aria-selected", String(on)); acc.tabIndex = on ? 0 : -1; }
    C.TABS.forEach((t) => {
      const on = t === S.tab && S.view !== "sources";
      const b = $(`mny-tab-${t}`);
      if (b) { b.classList.toggle("on", on); b.classList.toggle("hidden", !shown.includes(t)); b.setAttribute("aria-selected", String(on)); b.tabIndex = on ? 0 : -1; }
      $(`mny-view-${t}`)?.classList.toggle("hidden", !on);
    });
    // A narrow screen scrolls the strip of views: keep the one on screen in sight.
    const nav = $("mny-tabs"), cur = S.view === "sources" ? acc : $(`mny-tab-${S.tab}`);
    if (nav && cur && nav.scrollWidth > nav.clientWidth) nav.scrollLeft = Math.max(0, cur.offsetLeft - (nav.clientWidth - cur.offsetWidth) / 2);
  }

  /** The view on screen, from what is loaded (skeletons for the rest). */
  function renderView() {
    if (!$("mny-body") || S.view !== "page") return;
    const el = $(`mny-view-${S.tab}`);
    if (S.tab === "overview") D.overview(el);
    else if (S.tab === "spending") D.spending(el);
    else if (S.tab === "plan") keepFocus(() => D.plan(el));
    else if (S.tab === "investments") D.investments(el);
    else if (S.tab === "meals") D.meals(el);
    else if (S.tab === "save") { keepFocus(() => D.save(el)); watchChecks(); }
    else { renderTxTools(); renderTxns(); renderDetail(); }
    icons();
  }

  function welcomeHtml() {
    const logins = (S.companies || []).length > 0;
    if (S.companies === null) loadCompanies().then((list) => { if (list && list.length) render(); });
    return `<div class="mny-welcome mny-card">
      <span class="mny-off-icon">${icon("wallet")}</span>
      <h2>Bring in your bank and cards</h2>
      <p>${logins ? `Dana can sign in for you twice a day and read the transactions (login details are stored encrypted and never
         shown again), or you` : "You"} can import the statement your bank's or card company's site downloads: CSV, OFX or QIF.
         Dana sorts the transactions into categories and keeps an eye out for anything odd.</p>
      <div class="mny-welcome-btns">${logins ? `<button class="btn-primary" data-act="add-source">${icon("plus")}<span>Add a bank or card</span></button>` : ""}
        <button class="${logins ? "btn-secondary" : "btn-primary"}" data-act="import">${icon("file-up")}<span>Import a statement file</span></button></div>
    </div>`;
  }
  function firstSyncHtml() {
    const rows = (S.sources || []).map((s) => {
      const st = C.sourceStatus(s, Date.now());
      return `<li><span class="mny-state tone-${st.tone}">${st.tone === "busy" ? `<span class="mny-spin"></span>` : `<span class="mny-sdot"></span>`}<strong>${esc(s.company_name)}</strong>&nbsp;· ${esc(st.label)}</span>
        ${st.detail && !/first sync reads/.test(st.detail) ? `<div class="mny-muted">${esc(st.detail)}</div>` : ""}</li>`;
    }).join("");
    return `<div class="mny-welcome mny-card">
      <span class="mny-off-icon">${icon("loader")}</span>
      <h2>Getting your transactions</h2>
      <p>The first sync reads a year back and takes a few minutes. This page fills in by itself.</p>
      <ul class="mny-firstsync">${rows}</ul>
      <div class="mny-welcome-btns"><button class="btn-secondary" data-act="view-sources">${icon("landmark")}<span>Banks &amp; cards</span></button></div>
    </div>`;
  }

  // ---------- banners ----------

  function renderBanners() {
    const el = $("mny-banners");
    if (!el) return;
    const out = [];
    const sources = S.sources || [];
    sources.filter((s) => s.code_request).forEach((s) => {
      const req = s.code_request, id = req.id;
      const sent = S.codeSent[id];
      out.push(`<div class="mny-banner code" data-banner="code-${esc(id)}">
        <span class="mny-banner-icon">${icon("message-square-lock")}</span>
        <div class="mny-banner-body">
          <strong>${esc(s.company_name)} sent you a sign-in code</strong>
          <span>${sent ? "Thanks — signing in…" : "The phone usually hands it over by itself. If it doesn't, type it here."}
            ${sent ? "" : `<span class="mny-countdown" title="Time left">${icon("timer")}<span data-countdown="${esc(req.expires_at)}">${C.countdown(req.expires_at, Date.now())}</span></span>`}</span>
          ${sent ? "" : `<form class="mny-code" data-code-form="${esc(id)}">
            <input class="form-control" name="code" data-keep="code-${esc(id)}" data-code-input="${esc(id)}" inputmode="numeric" autocomplete="one-time-code"
                   pattern="[0-9]{4,8}" maxlength="8" placeholder="Code" aria-label="${esc(s.company_name)} sign-in code" value="${esc(S.codeDrafts[id] || "")}">
            <button class="btn-primary" type="submit" ${S.codeBusy[id] ? "disabled" : ""}>${S.codeBusy[id] ? "Sending…" : "Send"}</button></form>
            ${S.codeError[id] ? `<span class="mny-err" role="alert">${esc(S.codeError[id])}</span>` : ""}`}
        </div></div>`);
    });
    const coded = new Set(sources.filter((s) => s.code_request).map((s) => s.id));
    const lov = lastOverview();
    const attention = (lov && lov.attention) || sources.filter((s) => ["needs_attention", "failing", "needs_code"].includes(s.state))
      .map((s) => ({ source_id: s.id, name: s.company_name, state: s.state, reason: s.state_reason }));
    attention.filter((a) => !coded.has(a.source_id)).forEach((a) => {
      const bad = a.state === "needs_attention";
      const src = sources.find((s) => s.id === a.source_id);
      const st = src ? src.state : a.state;
      if (st === "syncing" || st === "ok") return;
      const syncBtn = `<button class="btn-secondary" data-sync="${esc(a.source_id)}" ${S.syncBusy[a.source_id] ? "disabled" : ""}>${icon("refresh-cw")}<span>Sync now</span></button>`;
      const editBtn = `<button class="btn-secondary" data-edit-source="${esc(a.source_id)}">Update login</button>`;
      const byHand = bad && Boolean(src && src.can_sync);
      out.push(`<div class="mny-banner ${bad ? "bad" : "warn"}">
        <span class="mny-banner-icon">${icon(bad ? "key-round" : "triangle-alert")}</span>
        <div class="mny-banner-body"><strong>${esc(a.name)}: ${byHand ? "Dana stopped signing in" : bad ? "the login needs fixing" : st === "needs_code" ? "waiting for a sign-in code" : "the last sync failed"}</strong>
          <span>${esc(a.reason || "")}</span></div>
        <div class="mny-banner-act">${byHand ? syncBtn + editBtn : bad ? editBtn : syncBtn}</div>
      </div>`);
    });
    keepFocus(() => { el.innerHTML = out.join(""); });
    clearInterval(tickTimer);
    if (sources.some((s) => s.code_request)) tickTimer = setInterval(tick, 1000);
  }

  // ---------- transactions ----------

  function renderTxTools() {
    const el = $("mny-txtools");
    if (!el) return;
    const f = S.f;
    const chip = (key, label, value, iconName) => value
      ? `<span class="mny-fchip on"><button data-open="${key}">${icon(iconName)}<span>${esc(value)}</span></button><button class="x" data-clear="${key}" aria-label="Clear ${esc(label)}">${icon("x")}</button></span>`
      : `<span class="mny-fchip"><button data-open="${key}">${icon(iconName)}<span>${esc(label)}</span>${icon("chevron-down", "mny-dd")}</button></span>`;
    const chips = C.filterChips(f, { categoryLabel: catLabel, accountLabel: (id) => C.accountName(acctOf(id)) });
    const val = (k) => (chips.find((c) => c.key === k) || {}).label || "";
    const monthName = C.monthLabel(S.month, { short: true });
    keepFocus(() => {
      el.innerHTML = `<div class="mny-tx-head">
        <div class="mny-card-head"><span>Transactions</span>${C.hasFilters(f) ? `<button class="mny-link" data-act="clear-filters">Clear filters</button>` : ""}</div>
        <div class="mny-search">${icon("search")}<input type="search" id="mny-q" data-keep="mny-q" value="${esc(f.q)}" autocomplete="off" dir="auto"
          placeholder="Search merchant, memo, note or amount" aria-label="${f.all ? "Search every transaction" : `Search ${esc(C.monthLabel(S.month))}`}"><kbd>/</kbd></div>
        <div class="mny-fchips">
          <span class="mny-seg" role="radiogroup" aria-label="Which months">
            <button role="radio" aria-checked="${!f.all}" class="${f.all ? "" : "on"}" data-scope="month">${esc(monthName)}</button>
            <button role="radio" aria-checked="${f.all}" class="${f.all ? "on" : ""}" data-scope="all">All time</button></span>
          ${f.category === "uncategorized" ? "" : chip("category", "Category", val("category"), "tag")}
          ${chip("account", "Account", val("account"), "credit-card")}
          ${chip("amount", "Amount", val("amount"), "arrow-up-down")}
          <button class="mny-fchip-toggle${f.category === "uncategorized" ? " on" : ""}" data-act="toggle-uncat" aria-pressed="${f.category === "uncategorized"}">${icon("circle-help")}<span>Only uncategorized</span></button>
        </div></div>`;
    });
    icons();
  }

  /** A transaction as a joined row: the group's icon · the payee (its own direction) over one line of words
   *  (category, what matters, account, time) · the amount at the end (sage for money in). */
  function rowHtml(t) {
    const [ic, cls] = rowIcon(t);
    const tone = C.amountTone(t);
    const line = C.rowLine(t, { company: companyOf(t), account: acctName(t), time: C.timeOf(t.occurred_at) });
    const title = esc(C.statusExplain(t, companyOf(t)) || "");
    return `<div class="dn-item mny-row dn-row${S.openId === t.id ? " selected" : ""}${t.status === "unmatched" ? " unmatched" : ""}" role="button" tabindex="0" data-open-txn="${esc(t.id)}"${S.openId === t.id ? ` aria-current="true"` : ""}>
      <span class="dn-item-lead mny-row-icon ${cls}">${icon(ic)}</span>
      <span class="dn-item-text"><bdi dir="auto" class="dn-item-title mny-merchant">${esc(t.merchant || t.description || "—")}</bdi>
        <span class="dn-item-sub"${title ? ` title="${title}"` : ""}>${line.parts.map((p, i) => `<span class="${i === 0 && line.sort ? "mny-sort-word" : ""}"${i === 0 ? "" : ` dir="auto"`}>${esc(p)}</span>`).join(" · ")}${t.note ? ` · ${icon("sticky-note", "mny-note-i")}` : ""}</span></span>
      <span class="dn-item-trail mny-amt-trail ${tone}">${C.moneyHtml(t.amount, { sign: tone === "in" ? "plus" : "none" })}</span>
    </div>`;
  }

  function renderTxns() {
    const el = $("mny-txns");
    if (!el) return;
    if (!S.txLoaded && !S.txError) { el.innerHTML = `<div class="mny-day-head skel dn-shimmer"></div>` + `<div class="mny-row-skel dn-shimmer tall"></div>`.repeat(6); return; }
    if (S.txError && !S.txns.length) { el.innerHTML = `<div class="mny-empty">${esc(S.txError)} <button class="mny-link" data-act="retry-tx">Try again</button></div>`; return; }
    const shown = S.f.category === "uncategorized" ? S.txns.filter(C.needsCategory) : S.txns;
    if (!shown.length && !S.next) {
      const where = S.f.all ? "" : ` in ${C.monthLabel(S.month)}`;
      el.innerHTML = `<div class="mny-empty big">${icon(C.hasFilters(S.f) ? "search-x" : "inbox")}<span>${C.hasFilters(S.f) ? `Nothing matches${esc(where)}.` : `Nothing${esc(where)} yet.`}</span>
        ${C.hasFilters(S.f) ? `<button class="mny-link" data-act="clear-filters">Clear filters</button>` : ""}${!S.f.all && C.hasFilters(S.f) ? `<button class="mny-link" data-scope="all">Search all time</button>` : ""}</div>`;
      icons();
      return;
    }
    const days = C.groupByDay(shown);
    el.innerHTML = days.map((d) => {
      const meta = `${d.income ? `<span class="in" title="Money in">${C.moneyHtml(d.income, { sign: "plus" })}</span>` : ""}${d.income && d.spent ? " · " : ""}${d.spent > 0 ? `<span title="Spent">${C.moneyHtml(d.spent, { sign: "none" })}</span>`
        : d.spent < 0 ? `<span class="in" title="Refunds, more than was spent">${C.moneyHtml(-d.spent, { sign: "plus" })}</span>` : ""}`;
      return `<section class="dn-section mny-day"><div class="dn-section-head"><h3 class="dn-section-title" title="${esc(C.longDate(d.date))}">${esc(C.dayLabel(d.date, today()))}</h3>${meta ? `<span class="dn-section-meta mny-day-sum">${meta}</span>` : ""}</div>
        <div class="dn-group">${d.items.map(rowHtml).join("")}</div></section>`;
    }).join("") + `<div id="mny-more-slot">${moreHtml()}</div>`;
    icons();
    observeMore();
  }
  function moreHtml() {
    if (S.next) return `<button class="chip mny-more-chip" data-more ${S.txLoading ? "disabled" : ""}>${S.txLoading ? "Loading…" : "Show more"}</button>`;
    return S.txns.length > 8 ? `<div class="mny-end">That's everything${S.f.all ? "" : ` in ${esc(C.monthLabel(S.month))}`}.</div>` : "";
  }
  function renderMore() { const slot = $("mny-more-slot"); if (slot) slot.innerHTML = moreHtml(); }
  let moreObserver = null;
  function observeMore() {
    if (!("IntersectionObserver" in window)) return;
    moreObserver?.disconnect();
    const btn = document.querySelector("#mny-more-slot [data-more]");
    if (!btn) return;
    moreObserver = new IntersectionObserver((entries) => {
      if (entries.some((e) => e.isIntersecting) && S.next && !S.txLoading) loadTxns({ more: true });
    }, { root: $("mny-scroll"), rootMargin: "300px" });
    moreObserver.observe(btn);
  }

  // ---------- detail ----------

  function openDetail(id) {
    S.openId = id;
    S.detail = null;
    S.detailError = "";
    document.querySelectorAll("#mny-txns .mny-row.open").forEach((n) => n.classList.remove("open"));
    document.querySelector(`#mny-txns .mny-row[data-open-txn="${CSS.escape(id)}"]`)?.classList.add("open");
    if (!wide()) S.sheet = { type: "detail" };
    renderDetail();
    renderSheet();
    loadDetail(id);
  }
  function closeDetail() {
    S.openId = null; S.detail = null;
    document.querySelectorAll("#mny-txns .mny-row.open").forEach((n) => n.classList.remove("open"));
    if (S.sheet && S.sheet.type === "detail") S.sheet = null;
    renderDetail();
    renderSheet();
  }
  const currentTxn = () => (S.detail && S.detail.id === S.openId ? S.detail : S.txns.find((t) => t.id === S.openId) || null);

  function detailHtml(inSheet) {
    const t = currentTxn();
    if (!t) return `<div class="mny-detail-empty">${S.detailError ? esc(S.detailError) : "Loading…"}</div>`;
    const full = S.detail && S.detail.id === t.id ? S.detail : null;
    const tone = C.amountTone(t);
    const company = companyOf(t);
    const explain = C.statusExplain(t, company);
    const flow = C.flowChip(t);
    const time = C.timeOf(t.occurred_at);
    const facts = [];
    if (t.description && t.description !== t.merchant) facts.push(["As the bank wrote it", `<bdi dir="auto">${esc(t.description)}</bdi>`]);
    else if (full) facts.push(["Description", `<bdi dir="auto">${esc(t.description || "—")}</bdi>`]);
    if (t.memo) facts.push(["Memo", `<bdi dir="auto">${esc(t.memo)}</bdi>`]);
    facts.push(["Bought", `${esc(C.longDate(t.purchase_date))}${time ? `, ${time}` : ""}`]);
    if (t.charge_date && t.charge_date !== t.purchase_date) facts.push(["Charged", esc(C.longDate(t.charge_date))]);
    facts.push(["Account", esc(acctName(t))]);
    if (full && full.installment) {
      const i = full.installment;
      facts.push(["Installments", `Payment ${i.number} of ${i.total}${i.purchase_amount ? ` · ${C.moneyHtml(i.purchase_amount, { sign: "none" })} in all` : ""}`]);
    }
    if (full && full.foreign && C.currencyCode(full.foreign.currency) !== C.currency()) facts.push(["Paid in", `<bdi dir="ltr">${esc(C.foreignText(full.foreign.amount, full.foreign.currency))}</bdi> → ${C.moneyHtml(t.amount, { sign: "none" })}`]);
    if (full && full.bank_category) facts.push([`${company || "Card"}'s category`, `<bdi dir="auto">${esc(full.bank_category)}</bdi>`]);
    if (full && full.same_merchant && full.same_merchant.count > 1) {
      const sm = full.same_merchant;
      facts.push(["History", `${sm.count} charges, ${C.moneyHtml(Math.abs(sm.total), { sign: "none" })} since ${esc(C.shortDate(sm.first_date, today()))}
        <button class="mny-link" data-merchant="${esc(t.merchant)}">See them</button>`]);
    } else if (full && full.same_merchant && full.same_merchant.count === 1) facts.push(["History", "The first charge from this merchant"]);
    if (full && full.meal_cycle) {
      const mc = full.meal_cycle;
      facts.push(["Meal card", `What the budget did not cover, ${esc(C.cycleLabel(mc, today()))}: ${mc.meals.length} ${mc.meals.length === 1 ? "meal" : "meals"}
        (${mc.meals.slice(0, 3).map((x) => `<bdi dir="auto">${esc(x.place || "—")}</bdi>`).join(", ")}${mc.meals.length > 3 ? ", …" : ""})
        <button class="mny-link" data-tab-go="meals">See the meal card</button>`]);
    }
    const draft = S.noteDraft[t.id];
    const note = draft !== undefined ? draft : t.note || "";
    const dirty = draft !== undefined && draft !== (t.note || "");
    return `<div class="mny-detail">
      <div class="mny-d-top">
        <span class="mny-row-icon big ${rowIcon(t)[1]}">${icon(rowIcon(t)[0])}</span>
        <button class="icon-btn mny-d-close" data-act="close-detail" aria-label="Close" title="Close (Esc)">${icon("x")}</button>
      </div>
      <h3 class="mny-d-merchant"><bdi dir="auto">${esc(t.merchant || t.description || "—")}</bdi></h3>
      <div class="mny-d-amount ${tone}">${C.moneyHtml(t.amount, { sign: tone === "in" ? "plus" : "minus" })}</div>
      <div class="mny-d-when">${esc(C.longDate(t.purchase_date))}${time ? ` · ${time}` : ""} · ${esc(acctName(t))}</div>
      <div class="mny-d-badges">${C.badges(t, company).map((b) => `<span class="mny-badge b-${b.type}" title="${esc(b.title)}">${b.type === "provisional" ? icon("zap") : ""}${esc(b.text)}</span>`).join("")}</div>
      ${explain ? `<div class="mny-d-explain">${icon("info")}<span>${esc(explain)}</span></div>` : ""}
      ${full ? whyHtml(full) : ""}
      <div class="mny-d-section"><div class="mny-d-label">Category</div>
        <div class="mny-d-cat">${flow ? `<span class="mny-catchip flow big">${esc(flow)}</span>`
          : `<button class="mny-catchip big${t.category ? "" : " none"}" data-cat-for="${esc(t.id)}">${t.group ? `<span class="mny-sw ${seriesCls(t.group)}"></span>` : ""}${esc(t.category ? t.category_label : "Pick a category")}${icon("pencil", "mny-edit-i")}</button>`}
          ${t.category_source ? `<span class="mny-muted">${esc(C.categorySourceLabel(t.category_source))}</span>` : ""}</div></div>
      ${full ? countsHtml(full) : ""}
      <dl class="mny-facts">${facts.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${v}</dd>`).join("")}</dl>
      <div class="mny-d-section"><label class="mny-d-label" for="mny-note-${esc(t.id)}">Note</label>
        <textarea class="form-control mny-note" id="mny-note-${esc(t.id)}" data-keep="note-${inSheet ? "s" : "p"}-${esc(t.id)}" data-note-for="${esc(t.id)}" rows="2" dir="auto"
          placeholder="Add a note — who it was with, what it was for">${esc(note)}</textarea>
        <div class="mny-note-btns${dirty ? "" : " hidden"}"><button class="btn-primary" data-act="save-note" ${S.noteBusy ? "disabled" : ""}>${S.noteBusy ? "Saving…" : "Save note"}</button>
          <button class="btn-secondary" data-act="cancel-note">Cancel</button></div></div>
      <div class="mny-d-actions"><button class="btn-secondary" data-act="ask">${icon("sparkles")}<span>Ask Dana</span></button></div>
    </div>`;
  }

  /** Where a charge may come from (the same amount said on a call, an email, a project's price), why it stands out,
   *  and what the user said about it (or the choices to answer it with). */
  function whyHtml(t) {
    const ex = t.explanation;
    const evidence = ex ? `<div class="mny-d-section"><div class="mny-d-label">Where it may come from</div>
        <div class="mny-d-explain">${icon("link")}<span>${esc(ex.text)}</span></div>
        <dl class="mny-facts">${ex.matches.map((m) => `<dt>${esc(C.evidenceText(m, today()))}</dt><dd><bdi dir="auto">${esc(m.detail)}</bdi></dd>`).join("")}</dl></div>` : "";
    if (!t.flag && !t.choice) return evidence;
    const said = t.choice ? `<div class="mny-d-row"><span>You said: ${esc(t.choice.choice_label)}${t.choice.scope === "merchant" ? " (every charge from them)" : ""}</span>
        <button class="btn-secondary" data-choice-remove="${esc(t.choice.id)}">Take back</button></div>`
      : `<div class="mny-seg mny-choice" role="group" aria-label="This charge is">${C.CHARGE_CHOICES.map((c) =>
          `<button data-choice-for="${esc(t.id)}" data-choice="${c.value}">${esc(c.label)}</button>`).join("")}</div>`;
    const why = t.flag ? `<div class="mny-d-explain">${icon("triangle-alert")}<span>${esc(C.flagText(t.flag))}${ex ? " — explained, so Dana doesn't flag it" : ""}</span></div>` : "";
    return `${evidence}<div class="mny-d-section"><div class="mny-d-label">Flagged</div>${why}${said}</div>`;
  }

  /** Counts as (the flow), One-off and Yearly (yes / no / Dana decides): each a PATCH with Undo. A card
   *  bill's bank line keeps its flow (the card's rows are the spending); the marks only for spending. */
  function countsHtml(t) {
    const flowCtl = t.flow === "card_bill" ? "" : `<div class="mny-d-row"><label class="mny-d-label" for="mny-flow-${esc(t.id)}">Counts as</label>
        <select class="form-control mny-flow" id="mny-flow-${esc(t.id)}" data-flow-for="${esc(t.id)}">
          ${C.FLOW_LABELS[t.flow] ? "" : `<option value="" selected disabled>Not set</option>`}
          ${C.flowChoices(t).map((o) => `<option value="${esc(o.flow)}"${o.flow === t.flow ? " selected" : ""}>${esc(o.label)}</option>`).join("")}
        </select></div>`;
    const tri = (mark, label) => {
      const st = C.markState(t[mark]);
      const btn = (v, text) => `<button role="radio" aria-checked="${st === v}" class="${st === v ? "on" : ""}" data-mark="${mark}" data-mark-value="${v}" data-mark-for="${esc(t.id)}">${text}</button>`;
      return `<div class="mny-d-row"><span class="mny-d-label" id="mny-${mark}-l">${label}</span>
        <span class="mny-seg mny-tri" role="radiogroup" aria-labelledby="mny-${mark}-l">${btn("yes", "Yes")}${btn("no", "No")}${btn("auto", "Automatic")}</span></div>`;
    };
    const marks = t.spending || t.kind ? `${tri("one_off", "One-off")}${tri("yearly", "Yearly")}
      <div class="mny-hint">${esc(C.kindText(t.kind))} One-offs are left out of everyday spending and the forecast; yearly charges count a twelfth a month in fixed costs.</div>` : "";
    if (!flowCtl && !marks) return "";
    return `<div class="mny-d-section mny-counts">${flowCtl}${marks}</div>`;
  }

  function renderDetail() {
    const el = $("mny-detail");
    if (!el) return;
    if (wide()) {
      if (S.openId) keepFocus(() => { el.innerHTML = detailHtml(false); });
      else el.innerHTML = `<div class="mny-detail-idle"><div class="mny-detail-hint">${icon("mouse-pointer-click")}<span>Pick a transaction to see everything about it, change its category or add a note.</span></div></div>`;
    } else el.innerHTML = "";
    if (S.sheet && S.sheet.type === "detail") renderSheet();
    icons();
  }

  // ---------- sources ----------

  /** Accounts: each login a section (its state as the meta, its accounts as joined rows, its actions under them),
   *  the statement files, then the ways to add one as rows. */
  function renderSources() {
    const el = $("mny-sources");
    const list = S.sources;
    if (!list) { el.innerHTML = `<section class="dn-section"><div class="dn-group">${`<div class="dn-item mny-item-skel"><span class="dn-shimmer"></span></div>`.repeat(3)}</div></section>`; return; }
    const now = Date.now();
    const acctRow = (a, name, right, sub) => {
      const imp = a.kind === "bank" || a.kind === "card"
        ? `<button class="icon-btn mny-acct-imp" data-import="${esc(a.id)}" title="Import a statement file" aria-label="Import a statement file into ${esc(name)}">${icon("file-up")}</button>` : "";
      return `<div class="dn-item mny-acct"><span class="dn-item-lead">${icon(C.kindIcon(a.kind))}</span>
        <span class="dn-item-text"><bdi class="dn-item-title" dir="auto">${esc(name)}</bdi>${sub ? `<span class="dn-item-sub">${esc(sub)}</span>` : ""}</span>
        <span class="dn-item-trail">${right ? `<span class="mny-amt-trail">${right}</span>` : ""}${imp}</span></div>`;
    };
    const cards = list.map((s) => {
      const st = C.sourceStatus(s, now);
      const accts = (s.accounts || []).map((a) => {
        const name = C.accountName({ ...a, company_name: s.company_name });
        if (a.kind === "meal") return acctRow(a, name, a.balance != null ? C.moneyHtml(a.balance, { cents: false }) : "", a.balance != null ? `Left, as of ${C.when(a.balance_at, now)}` : "Meal card");
        if (a.kind === "bank" || a.kind === "investment") return acctRow(a, name, a.balance != null ? C.moneyHtml(a.balance, a.kind === "investment" ? { cents: false } : {}) : "",
          a.balance != null ? `${a.kind === "investment" ? "Worth, as" : "As"} of ${C.when(a.balance_at, now)}` : C.kindWord(a.kind));
        return acctRow(a, name, a.next_charge ? C.moneyHtml(a.next_charge, { sign: "none" }) : "", a.next_charge ? `Bill on ${C.shortDate(a.next_charge_date, today())}` : "No bill coming");
      }).join("");
      const times = [s.last_ok_at ? `Last good sync ${C.when(s.last_ok_at, now)}` : "Never synced yet",
                     s.next_sync_at && !["syncing", "needs_attention"].includes(s.state) ? `next ${C.when(s.next_sync_at, now)} (${C.until(s.next_sync_at, now)})` : ""].filter(Boolean).join(" · ");
      const busy = s.state === "syncing" || s.state === "new" || Boolean(S.syncBusy[s.id]);
      const noSync = busy || s.state === "needs_code" || (s.state === "needs_attention" && !s.can_sync);
      const tone = busy ? "busy" : st.tone;
      return `<section class="dn-section mny-src">
        <div class="dn-section-head"><h3 class="dn-section-title">${esc(s.company_name)}${s.label ? ` <span class="mny-src-label">· <bdi dir="auto">${esc(s.label)}</bdi></span>` : ""}</h3>
          <span class="dn-section-meta mny-state tone-${tone}">${busy ? `<span class="mny-spin"></span>` : ""}${esc(busy && st.tone !== "busy" ? "Syncing…" : st.label)}</span></div>
        <div class="dn-group">
          <div class="dn-item mny-src-status"><span class="dn-item-lead">${icon(C.kindIcon(sourceKind(s)))}</span>
            <span class="dn-item-text"><span class="dn-item-title">${esc(times)}</span>${st.detail ? `<span class="dn-item-sub mny-wrap">${esc(st.detail)}</span>` : ""}</span></div>
          ${accts || `<div class="dn-item"><span class="dn-item-text"><span class="dn-item-sub">No accounts yet: they appear after the first sync.</span></span></div>`}
        </div>
        <div class="ibx-btns mny-src-btns">
          <button class="btn-tonal" data-sync="${esc(s.id)}" ${noSync ? "disabled" : ""} title="${s.state === "needs_attention" && !s.can_sync ? "Update the login first" : s.state === "needs_code" ? "Signing in: waiting for the code" : busy ? "Syncing now" : "Sync now"}">${icon("refresh-cw")}<span>Sync now</span></button>
          <button class="btn-text" data-edit-source="${esc(s.id)}">Update login</button>
          <button class="btn-ghost-danger" data-remove-source="${esc(s.id)}">Remove</button>
        </div></section>`;
    }).join("");
    const files = filesHtml(now);
    const logins = (S.companies || []).length > 0;
    el.innerHTML = `${cards || (files ? "" : welcomeHtml())}
      ${files}
      ${list.length || files ? `<section class="dn-section mny-add"><div class="dn-group">
          ${logins ? `<button class="dn-item mny-add-row-btn" data-act="add-source"><span class="dn-item-lead">${icon("plus")}</span><span class="dn-item-text"><span class="dn-item-title">Add a bank or card</span><span class="dn-item-sub">Dana signs in twice a day; login details are stored encrypted</span></span></button>` : ""}
          <button class="dn-item mny-add-row-btn" data-act="import"><span class="dn-item-lead">${icon("file-up")}</span><span class="dn-item-text"><span class="dn-item-title">Import a statement file</span><span class="dn-item-sub">CSV, OFX or QIF from your bank's or card company's site</span></span></button>
        </div></section>` : ""}`;
    icons();
  }

  /** The accounts filled only from statement files (no login), each with its Import button. */
  function filesHtml(now) {
    const manual = (S.importAccts || []).filter((a) => a.manual);
    if (!manual.length) return "";
    const rows = manual.map((a) => {
      const right = a.kind === "bank" && a.balance != null ? C.moneyHtml(a.balance) : "";
      return `<div class="dn-item mny-acct"><span class="dn-item-lead">${icon(C.kindIcon(a.kind))}</span>
        <span class="dn-item-text"><bdi class="dn-item-title" dir="auto">${esc(a.label)}</bdi><span class="dn-item-sub">${right ? `As of ${esc(C.when(a.balance_at, now))}` : esc(C.kindWord(a.kind))}</span></span>
        <span class="dn-item-trail">${right ? `<span class="mny-amt-trail">${right}</span>` : ""}<button class="icon-btn mny-acct-imp" data-import="${esc(a.id)}" title="Import a statement file" aria-label="Import a statement file into ${esc(a.label)}">${icon("file-up")}</button></span></div>`;
    }).join("");
    return `<section class="dn-section mny-src">
      <div class="dn-section-head"><h3 class="dn-section-title">Statement files</h3><span class="dn-section-meta">Filled from the files you import</span></div>
      <div class="dn-group">${rows}</div></section>`;
  }

  // ---------- sheets: pickers, forms, the phone's detail ----------

  function openSheet(sheet) { S.sheet = sheet; renderSheet(); setTimeout(() => $("mny-sheet")?.querySelector("[data-autofocus]")?.focus(), 30); }
  function closeSheet() {
    const back = S.sheet && S.sheet.back;
    S.sheet = back || null;
    if (!S.sheet && S.openId && !wide()) S.openId = null;
    renderSheet();
    if (!S.sheet) document.querySelectorAll("#mny-txns .mny-row.open").forEach((n) => { if (n.dataset.openTxn !== S.openId) n.classList.remove("open"); });
  }

  function renderSheet() {
    const sheet = $("mny-sheet"), scrim = $("mny-scrim");
    if (!sheet) return;
    const s = S.sheet;
    if (!s || !S.visible) { sheet.classList.add("hidden"); scrim.classList.add("hidden"); sheet.innerHTML = ""; return; }
    let html = "";
    if (s.type === "detail") html = detailHtml(true);
    else if (s.type === "picker" || s.type === "filter-category") html = pickerHtml(s);
    else if (s.type === "account") html = accountSheetHtml();
    else if (s.type === "amount") html = amountSheetHtml();
    else if (s.type === "companies") html = companiesHtml(s);
    else if (s.type === "source-form") html = sourceFormHtml(s);
    else if (s.type === "remove") html = removeHtml(s);
    else if (s.type === "import") html = importSheetHtml(s);
    sheet.className = `mny-sheet t-${s.type}`;
    keepFocus(() => { sheet.innerHTML = html; });
    scrim.classList.remove("hidden");
    icons();
  }

  function sheetHead(title, sub) {
    return `<div class="mny-sheet-head"><div><h3>${title}</h3>${sub ? `<div class="mny-sheet-sub">${sub}</div>` : ""}</div>
      <button class="icon-btn" data-act="sheet-close" aria-label="Close">${icon("x")}</button></div>`;
  }

  function pickerHtml(s) {
    const t = s.type === "picker" ? (S.txns.find((x) => x.id === s.txnId) || (S.detail && S.detail.id === s.txnId ? S.detail : null)) : null;
    const filter = s.type === "filter-category";
    const head = filter ? sheetHead("Show a category")
      : sheetHead("Category", t ? `<bdi dir="auto">${esc(t.merchant)}</bdi> · ${C.moneyHtml(t.amount)} · ${esc(C.shortDate(t.purchase_date, today()))}` : "");
    const scope = !filter && t ? `<div class="mny-seg wide" role="radiogroup" aria-label="Apply to">
        <button role="radio" aria-checked="${s.forMerchant}" class="${s.forMerchant ? "on" : ""}" data-pscope="merchant">Always for <bdi dir="auto">${esc(t.merchant)}</bdi></button>
        <button role="radio" aria-checked="${!s.forMerchant}" class="${s.forMerchant ? "" : "on"}" data-pscope="one">Only this one</button></div>
        <div class="mny-hint">${s.forMerchant ? "Its other charges change too (unless you set them by hand), and new ones get it as they arrive." : "Only this transaction changes."}</div>` : "";
    return `${head}${scope}
      <div class="mny-search in-sheet">${icon("search")}<input type="search" data-keep="picker-q" data-picker-q value="${esc(s.q || "")}" placeholder="Search categories" autocomplete="off" dir="auto" data-autofocus></div>
      <div class="mny-pick-list" id="mny-pick-list">${pickerListHtml(s, t)}</div>`;
  }
  function pickerListHtml(s, t) {
    const filter = s.type === "filter-category";
    const groups = C.pickerGroups(S.taxonomy, s.q, { income: t ? t.amount > 0 : false });
    const current = filter ? S.f.category : t && t.category;
    if (!S.taxonomy) return `<div class="mny-empty">Loading…</div>`;
    const out = groups.map((g) => {
      const cls = seriesCls(g.income ? "income" : g.key);
      const head = filter
        ? `<button class="mny-pick ghead${current === g.key ? " on" : ""}" data-pick="${esc(g.key)}"><span class="mny-sw ${cls}"></span><span class="mny-pick-en">${esc(g.label)}</span><span class="mny-pick-he" dir="rtl" lang="he">${esc(g.label_he)}</span><span class="mny-pick-all">all</span></button>`
        : `<div class="mny-pick-ghead"><span class="mny-sw ${cls}"></span><span>${esc(g.label)}</span><span class="mny-pick-he" dir="rtl" lang="he">${esc(g.label_he)}</span></div>`;
      return `<div class="mny-pick-group">${head}${g.categories.map((c) => `<button class="mny-pick${current === c.key ? " on" : ""}" data-pick="${esc(c.key)}">
        <span class="mny-pick-en">${esc(c.label)}</span><span class="mny-pick-he" dir="rtl" lang="he">${esc(c.label_he)}</span>${current === c.key ? icon("check", "mny-pick-ok") : ""}</button>`).join("")}</div>`;
    }).join("");
    const uncat = filter && (!s.q || "uncategorized".includes(String(s.q).toLowerCase()))
      ? `<div class="mny-pick-group"><button class="mny-pick ghead${current === "uncategorized" ? " on" : ""}" data-pick="uncategorized"><span class="mny-sw g-uncategorized"></span><span class="mny-pick-en">Uncategorized</span></button></div>` : "";
    return uncat + out || `<div class="mny-empty">No category matches “${esc(s.q)}”.</div>`;
  }

  function accountSheetHtml() {
    const list = Object.values(accounts()).filter((a) => a.kind !== "investment").sort((a, b) => (a.kind === b.kind ? 0 : a.kind === "bank" ? -1 : 1));
    return `${sheetHead("Show one account")}
      <div class="mny-pick-list">
        <button class="mny-pick${S.f.account ? "" : " on"}" data-pick-account=""><span class="mny-pick-en">Every account</span></button>
        ${list.map((a) => `<button class="mny-pick${S.f.account === a.id ? " on" : ""}" data-pick-account="${esc(a.id)}">${icon(C.kindIcon(a.kind), "mny-pick-i")}<span class="mny-pick-en">${esc(C.accountName(a))}</span>${S.f.account === a.id ? icon("check", "mny-pick-ok") : ""}</button>`).join("")}
      </div>`;
  }
  function amountSheetHtml() {
    return `${sheetHead("Amount", "Absolute shekels: money out and in alike")}
      <form class="mny-form" data-form="amount">
        <div class="ibx-row2">
          <label class="ibx-field">At least (${esc(C.currencySymbol())})<input class="form-control" name="min" type="number" min="0" step="1" inputmode="decimal" value="${esc(S.f.min)}" data-autofocus></label>
          <label class="ibx-field">At most (${esc(C.currencySymbol())})<input class="form-control" name="max" type="number" min="0" step="1" inputmode="decimal" value="${esc(S.f.max)}"></label>
        </div>
        <div class="mny-form-btns"><button class="btn-secondary" type="button" data-clear="amount">Clear</button><button class="btn-primary" type="submit">Show</button></div>
      </form>`;
  }

  function companiesHtml(s) {
    const list = S.companies;
    return `${sheetHead("Add a bank or card")}
      ${!list ? `<div class="mny-empty">Loading…</div>` : `<div class="mny-pick-list">${list.map((c) => `<button class="mny-pick company" data-company="${esc(c.id)}">
        ${icon(C.kindIcon(c.kind), "mny-pick-i")}<span class="mny-pick-en">${esc(c.name)}</span><span class="mny-muted">${esc(C.kindWord(c.kind))}</span>${icon("chevron-right", "mny-chev")}</button>`).join("")}</div>`}
      ${s.error ? `<div class="mny-err" role="alert">${esc(s.error)}</div>` : ""}`;
  }

  function sourceFormHtml(s) {
    const company = (S.companies || []).find((c) => c.id === s.company);
    if (!company) return `${sheetHead("Login")}<div class="mny-empty">Loading…</div>`;
    const source = s.sourceId ? (S.sources || []).find((x) => x.id === s.sourceId) : null;
    const fields = company.fields.map((f, i) => `<label class="ibx-field">${esc(f.label)}
        <input class="form-control" name="cred:${esc(f.name)}" type="${f.secret ? "password" : "text"}" autocomplete="${f.secret ? "new-password" : "off"}"
               autocapitalize="off" spellcheck="false" ${i === 0 ? "data-autofocus" : ""} ${s.sourceId ? "" : "required"} dir="ltr">
        <span class="mny-err" data-field-error="${esc(f.name)}"></span></label>`).join("");
    const title = s.sourceId ? `Update the ${esc(company.name)} login` : `Add ${esc(company.name)}`;
    return `${sheetHead(title, s.sourceId ? "Type the login again: saved details are never shown." : `The same details you use on ${esc(company.name)}'s site.`)}
      <form class="mny-form" data-form="source" autocomplete="off">
        ${fields}
        <label class="ibx-field">Name (optional)<input class="form-control" name="label" type="text" value="${esc(source ? source.label || "" : "")}" placeholder="e.g. Joint account" dir="auto"></label>
        ${company.sign_in_code && !s.sourceId ? `<div class="mny-hint">${icon("message-square-lock")}<span>${esc(company.name)} sends an SMS code the first time Dana signs in. Your phone hands it over by itself; if not, a box for it shows up here.</span></div>` : ""}
        <div class="mny-err" role="alert" data-form-error>${esc(s.error || "")}</div>
        <div class="mny-form-btns">${s.sourceId ? "" : `<button class="btn-secondary" type="button" data-act="back-companies">Back</button>`}
          <button class="btn-primary" type="submit" data-form-submit>${s.sourceId ? "Save and sync" : "Add and sync"}</button></div>
        <p class="mny-fine">${icon("lock")}<span>Stored encrypted on your Dana server and used only to sign in for you.</span></p>
      </form>`;
  }

  function removeHtml(s) {
    const src = (S.sources || []).find((x) => x.id === s.sourceId);
    if (!src) return `${sheetHead("Remove")}<div class="mny-empty">It's already gone.</div>`;
    const n = (src.accounts || []).length;
    return `${sheetHead(`Remove ${esc(src.company_name)}?`)}
      <form class="mny-form" data-form="remove">
        <p class="mny-body-text">Dana stops signing in to ${esc(src.company_name)} and forgets the login.</p>
        <label class="mny-check"><input type="checkbox" name="transactions"><span>Also delete ${n ? `its ${n} account${n === 1 ? "" : "s"} and their transactions` : "its transactions"}</span></label>
        <div class="mny-hint">Otherwise they stay here, without new ones.</div>
        ${s.error ? `<div class="mny-err" role="alert">${esc(s.error)}</div>` : ""}
        <div class="mny-form-btns"><button class="btn-secondary" type="button" data-act="sheet-close">Cancel</button>
          <button class="btn-destructive-outline" type="submit" ${s.busy ? "disabled" : ""}>${s.busy ? "Removing…" : "Remove"}</button></div>
      </form>`;
  }

  // ---------- the import sheet: a file → a preview (its CSV columns) → import ----------

  const DATE_ORDERS = [["dmy", "Day first (31/12/2026)"], ["mdy", "Month first (12/31/2026)"], ["ymd", "Year first (2026-12-31)"]];
  const DECIMALS = [["auto", "As the file writes them"], [".", "1,234.50"], [",", "1.234,50"]];

  async function openImport(accountId) {
    openSheet({ type: "import", account: accountId || "", newLabel: "", newKind: "", file: null, preview: null, mapping: null,
                mapTouched: false, mapOpen: false, busy: "", error: "" });
    await loadImportAccounts();
    const s = S.sheet;
    if (s && s.type === "import") {
      if (!s.account) s.account = ((S.importAccts || [])[0] || {}).id || "new";
      renderSheet();
    }
  }

  function importSheetHtml(s) {
    const accts = S.importAccts || [];
    const target = s.account || (accts.length ? "" : "new");
    const p = s.preview;
    const problem = s.mapping ? C.mappingProblem(s.mapping) : "";
    const options = accts.map((a) => `<option value="${esc(a.id)}" ${target === a.id ? "selected" : ""}>${esc(a.label)} · ${esc(C.kindWord(a.kind))}</option>`).join("");
    const kinds = [["", "As the file says"], ["bank", C.kindWord("bank")], ["card", C.kindWord("card")]]
      .map(([v, l]) => `<option value="${v}" ${s.newKind === v ? "selected" : ""}>${esc(l)}</option>`).join("");
    const label = s.busy === "import" ? "Importing…" : !p || !p.count ? "Import" : p.new ? `Import ${p.new} new` : "Nothing new";
    return `${sheetHead("Import a statement file", "CSV, OFX (QFX) or QIF, as your bank's or card company's site downloads it")}
      <form class="mny-form" data-form="import">
        <label class="ibx-field">Into<select class="form-control" data-import-field="account" data-autofocus>${options}
          <option value="new" ${target === "new" ? "selected" : ""}>A new account…</option></select></label>
        ${target === "new" ? `<div class="ibx-row2">
          <label class="ibx-field">Name<input class="form-control" type="text" data-keep="import-label" data-import-field="newLabel" value="${esc(s.newLabel)}" maxlength="60" placeholder="e.g. Everyday account" dir="auto"></label>
          <label class="ibx-field">Kind<select class="form-control" data-import-field="newKind">${kinds}</select></label></div>` : ""}
        <label class="ibx-field">File<input class="form-control" type="file" data-import-file accept=".csv,.ofx,.qfx,.qif,.txt,text/csv"></label>
        ${s.file ? `<div class="mny-muted mny-imp-file">${icon("file-text")}<span>${esc(s.file.name)}</span></div>` : `<div class="mny-hint">${icon("info")}<span>Up to 5 MB. Rows already here (the same date, amount and description) are left out, so importing a file twice adds nothing.</span></div>`}
        ${s.busy === "preview" ? `<div class="mny-empty">Reading the file…</div>` : ""}
        ${p ? importPreviewHtml(s) : ""}
        <div class="mny-err" role="alert">${esc(s.error || problem)}</div>
        <div class="mny-form-btns"><button class="btn-secondary" type="button" data-act="sheet-close">Cancel</button>
          <button class="btn-primary" type="submit" ${!p || !p.new || s.busy || problem ? "disabled" : ""}>${label}</button></div>
      </form>`;
  }

  function importPreviewHtml(s) {
    const p = s.preview, m = s.mapping;
    const cols = (p.columns || []).map((name, i) => `<option value="${i}">${esc(name)}</option>`);
    const pick = (role) => {
      const opts = cols.map((o, i) => (m && m[role.key] === i ? o.replace("<option ", "<option selected ") : o)).join("");
      return `<label class="ibx-field">${esc(role.label)}<select class="form-control" data-import-map="${role.key}">
        <option value="" ${m && m[role.key] == null ? "selected" : ""}>${role.required ? "Choose…" : "—"}</option>${opts}</select></label>`;
    };
    const choice = (key, list) => list.map(([v, l]) => `<option value="${esc(v)}" ${m && String(m[key]) === v ? "selected" : ""}>${esc(l)}</option>`).join("");
    const headers = (p.sample || []).slice(0, 15).map((r, i) => `<option value="${i}" ${m && m.header === i ? "selected" : ""}>Row ${i + 1}: ${esc(r.filter(Boolean).slice(0, 3).join(" · ").slice(0, 40))}</option>`).join("");
    const columns = p.format === "csv" && m ? `<details class="mny-imp-map"${s.mapOpen ? " open" : ""}><summary>Columns</summary>
        <div class="mny-imp-grid">${C.IMPORT_ROLES.map(pick).join("")}
          <label class="ibx-field">Column names<select class="form-control" data-import-map="header"><option value="-1" ${m.header === -1 ? "selected" : ""}>None: the data starts at once</option>${headers}</select></label>
          <label class="ibx-field">Dates<select class="form-control" data-import-map="date_format">${m.date_format === "auto" ? `<option value="auto" selected>As the file writes them</option>` : ""}${choice("date_format", DATE_ORDERS)}</select></label>
          <label class="ibx-field">Decimals<select class="form-control" data-import-map="decimal">${choice("decimal", DECIMALS)}</select></label></div>
        <label class="mny-check"><input type="checkbox" data-import-map="negate" ${m.negate ? "checked" : ""}><span>Money out is written as a positive amount (as card statements often do)</span></label>
      </details>` : "";
    const withBalance = (p.rows || []).some((r) => r.balance != null);
    const rows = (p.rows || []).map((r) => `<tr><td>${esc(C.shortDate(r.date, today()))}</td><td><bdi dir="auto">${esc(r.description)}</bdi>${r.memo ? `<div class="mny-muted"><bdi dir="auto">${esc(r.memo)}</bdi></div>` : ""}</td>
        <td class="num">${C.moneyHtml(r.amount)}</td>${withBalance ? `<td class="num mny-muted">${r.balance != null ? C.moneyHtml(r.balance) : ""}</td>` : ""}</tr>`).join("");
    return `${p.count ? `<div class="mny-imp-sum">${esc(C.importSummary(p))}</div>` : ""}${columns}
      ${rows ? `<div class="mny-imp-rows"><table><thead><tr><th>Date</th><th>Description</th><th class="num">Amount</th>${withBalance ? `<th class="num">Balance</th>` : ""}</tr></thead>
        <tbody>${rows}</tbody></table>${p.count > p.rows.length ? `<div class="mny-muted">and ${p.count - p.rows.length} more</div>` : ""}</div>` : ""}`;
  }

  /** The form for a preview or an import: the file, its account (a new one only when importing) and,
   *  for a CSV, the mapping (on a preview only once changed here, else the account's remembered one). */
  function importForm(s, importing) {
    const form = new FormData();
    form.append("file", s.file, s.file.name);
    if (s.account && s.account !== "new") form.append("account", s.account);
    else if (importing) { form.append("new_label", s.newLabel || ""); form.append("new_kind", s.newKind || ""); }
    if (s.mapping && s.preview && s.preview.format === "csv" && (importing || s.mapTouched)) form.append("mapping", JSON.stringify(s.mapping));
    return form;
  }

  async function previewImport() {
    const s = S.sheet;
    if (!s || s.type !== "import" || !s.file) return;
    const seq = ++importSeq;
    s.busy = "preview"; s.error = ""; renderSheet();
    const r = await upload("/api/money/import/preview", importForm(s, false));
    if (S.sheet !== s || seq !== importSeq) return;
    s.busy = "";
    if (r.status === 200) { s.preview = r.body; s.mapping = r.body.mapping; }
    else if (r.body && r.body.error === "bad_file" && r.body.columns) {
      // A CSV whose columns could not be read: choose them by hand.
      s.preview = { format: "csv", count: 0, new: 0, duplicates: 0, skipped: 0, rows: [], columns: r.body.columns, sample: r.body.sample };
      s.mapping = s.mapTouched && s.mapping ? s.mapping : { date: null, description: null, amount: null, debit: null, credit: null, balance: null, memo: null,
                                                           header: 0, delimiter: r.body.delimiter || ",", date_format: "auto", decimal: "auto", negate: false };
      s.mapOpen = true;
      s.error = r.body.message;
    } else {
      if (r.body && r.body.error === "bad_file") { s.preview = null; s.mapping = null; }
      s.error = C.errorText(r.status, r.body);
    }
    renderSheet();
  }

  async function runImport() {
    const s = S.sheet;
    if (!s || s.type !== "import" || !s.preview || !s.file || s.busy) return;
    if (s.account === "new" && !String(s.newLabel || "").trim()) { s.error = "Give the new account a name."; renderSheet(); return; }
    s.busy = "import"; s.error = ""; renderSheet();
    const r = await upload("/api/money/import", importForm(s, true));
    if (S.sheet !== s) return;
    s.busy = "";
    if (r.status === 200) {
      S.sheet = null; renderSheet();
      toast(C.importResultText(r.body));
      refresh();
      loadSources();
      return;
    }
    s.error = C.errorText(r.status, r.body);
    renderSheet();
  }

  /** A change in the import sheet; true when it was one. */
  function onImportChange(t) {
    const s = S.sheet;
    if (!s || s.type !== "import") return false;
    if (t.dataset.importFile !== undefined) {
      Object.assign(s, { file: (t.files && t.files[0]) || null, preview: null, mapping: null, mapTouched: false, error: "" });
      if (s.file) previewImport(); else renderSheet();
      return true;
    }
    if (t.dataset.importField) {
      s[t.dataset.importField] = t.value;
      if (t.dataset.importField === "account") {
        Object.assign(s, { mapping: null, mapTouched: false });
        if (s.file) previewImport(); else renderSheet();
      }
      return true;
    }
    if (t.dataset.importMap) {
      s.mapping = C.setMapping(s.mapping, t.dataset.importMap, t.type === "checkbox" ? t.checked : t.value);
      s.mapTouched = true; s.mapOpen = true;
      if (C.mappingProblem(s.mapping)) renderSheet(); else previewImport();
      return true;
    }
    return false;
  }

  // ---------- actions ----------

  async function setCategory(txnId, category, forMerchant) {
    const r = await request("PATCH", `/api/money/transactions/${encodeURIComponent(txnId)}`, { category, for_merchant: forMerchant });
    if (r.status !== 200) { toast(C.errorText(r.status, r.body)); return; }
    const t = r.body.transaction;
    S.txns = S.txns.map((x) => (x.id === t.id ? { ...x, ...pickItem(t) } : x));
    if (S.detail && S.detail.id === t.id) S.detail = t;
    renderTxns();
    renderDetail();
    toast(C.undoText(r.body, t.category_label, forMerchant), r.body.undo_id);
    refresh();
  }
  /** PATCH {flow} / {one_off} / {yearly}: the row and the detail take the answer, a toast offers Undo,
   *  and the views refetch (what counts as spending moved). */
  async function patchTxn(txnId, body, words) {
    const r = await request("PATCH", `/api/money/transactions/${encodeURIComponent(txnId)}`, body);
    if (r.status !== 200) { toast(C.errorText(r.status, r.body)); renderDetail(); return; }
    const t = r.body.transaction;
    S.txns = S.txns.map((x) => (x.id === t.id ? { ...x, ...pickItem(t) } : x));
    if (S.detail && S.detail.id === t.id) S.detail = t;
    if (S.tab === "transactions") renderTxns();
    renderDetail();
    toast(words(r.body), r.body.undo_id);
    refresh();
  }
  function setMark(txnId, mark, state) {
    const value = state === "yes" ? true : state === "no" ? false : null;
    patchTxn(txnId, { [mark]: value }, (b) => C.markText(b, mark, value));
  }
  const pickItem = (t) => { const { memo, source, notification_id, installment, foreign, bank_category, created_at, updated_at, same_merchant, meal_cycle, flag, explanation, choice, ...item } = t; return { ...item, memo }; };

  /** Answer a flagged charge (expected / one-off / not mine / don't flag the merchant): one Undo. */
  async function choose(txnId, choice) {
    const r = await request("POST", `/api/money/transactions/${encodeURIComponent(txnId)}/choice`, { choice });
    if (r.status !== 200) { toast(C.errorText(r.status, r.body)); return; }
    toast(`${r.body.choice.choice_label}: ${r.body.choice.label}`, r.body.undo_id);
    if (S.openId === txnId) loadDetail(txnId);
    refresh();
  }
  async function removeChoice(id) {
    const r = await request("DELETE", `/api/money/choices/${encodeURIComponent(id)}`);
    if (r.status !== 200) { toast(C.errorText(r.status, r.body)); return; }
    toast(`Took back “${r.body.removed.choice_label}”`, r.body.undo_id);
    if (S.openId) loadDetail(S.openId);
    refresh();
  }

  async function saveNote() {
    const id = S.openId;
    const note = S.noteDraft[id];
    if (note === undefined) return;
    S.noteBusy = true; renderDetail();
    const r = await request("PATCH", `/api/money/transactions/${encodeURIComponent(id)}`, { note });
    S.noteBusy = false;
    if (r.status !== 200) { toast(C.errorText(r.status, r.body)); renderDetail(); return; }
    delete S.noteDraft[id];
    const t = r.body.transaction;
    S.txns = S.txns.map((x) => (x.id === t.id ? { ...x, note: t.note } : x));
    if (S.detail && S.detail.id === t.id) S.detail = t;
    renderDetail();
    renderTxns();
    toast(C.undoText(r.body, null), r.body.undo_id);
  }

  async function undo(id) {
    const r = await request("POST", `/api/undo/${encodeURIComponent(id)}`);
    if (r.status === 200) { toast("Undone"); refresh(); }
    else toast(C.errorText(r.status, r.body));
  }

  async function askDana() {
    const id = S.openId;
    if (!id) return;
    const r = await request("POST", "/api/chat/context", { kind: "transaction", id });
    if (r.status === 200 && r.body && r.body.session_id) { S.sheet = null; renderSheet(); A.openSession(r.body.session_id); }
    else toast(C.errorText(r.status, r.body));
  }

  // ---------- save: ways to save, spending to watch ----------

  const savingItem = (key) => ((got("savings") || {}).items || []).find((it) => it.key === key) || null;
  /** An item's newer copy (a PATCH's answer, a poll) in the loaded list, so the card changes in place. */
  function putSaving(item) {
    const sv = got("savings");
    if (!sv || !item) return;
    sv.items = sv.items.map((it) => (it.key === item.key ? item : it));
  }
  const savingUrl = (key) => `/api/money/savings/${encodeURIComponent(key)}`;
  /** After a redraw: the card in view, and the keyboard's focus back on its head (S.saveKeys: the last
   *  press came from the keyboard; a mouse click leaves no focus ring behind). */
  function focusSaving(key) {
    const head = document.querySelector(`#mny-view-save [data-save-toggle="${CSS.escape(key)}"]`);
    if (!head) return;
    if (S.saveKeys) head.focus({ preventScroll: true });
    head.closest(".mny-sv")?.scrollIntoView({ block: "nearest" });
  }
  function toggleSaving(key) {
    S.saveOpen = S.saveOpen === key ? null : key;
    if (S.saveTarget && S.saveTarget !== S.saveOpen) { S.saveTarget = null; S.saveTargetError = ""; }
    renderView();
    focusSaving(key);
  }
  /** One write (status, answers, target, a subscription line): the card takes the answer at once, the
   *  toast offers Undo, and the page refetches (the totals move). A card stays open only while it is
   *  being worked on (doing, a target, an answer, a line); one that moves to another section closes. */
  async function patchSaving(key, body) {
    if (S.saveBusy[key]) return;
    S.saveBusy[key] = true;
    renderView();
    const r = await request("PATCH", savingUrl(key), body);
    delete S.saveBusy[key];
    if (r.status !== 200 || !r.body || !r.body.item) { toast(C.errorText(r.status, r.body)); renderView(); return; }
    const item = r.body.item;
    putSaving(item);
    if ("target" in body || body.status) { S.saveTarget = null; S.saveTargetError = ""; delete S.saveDraft[key]; }
    if (body.status && body.status !== "doing" && S.saveOpen === key) S.saveOpen = null;
    renderView();
    if (S.saveOpen === key) focusSaving(key);
    toast(C.saveToast(item, body), r.body.undo_id);
    refresh();
  }
  /** "Check prices": only ever on this press. 202 (or 409, one already runs) → poll the item. */
  async function startCheck(key) {
    if (S.saveBusy[key]) return;
    delete S.checkNote[key];
    S.pollGaveUp.delete(key);
    S.saveBusy[key] = true;
    renderView();
    const r = await request("POST", `${savingUrl(key)}/check`);
    delete S.saveBusy[key];
    const reply = C.checkReply(r.status, r.body);
    const it = savingItem(key);
    if (reply.kind === "checking") {
      if (it && it.market) putSaving({ ...it, market: { ...it.market, state: "checking", error: null } });
      pollCheck(key);
    } else {
      // A question the check needs shows in the Prices block itself; anything else is said in words there.
      if (reply.kind === "question" && reply.question && it && it.market) {
        const has = (it.questions || []).some((q) => q.id === reply.question.id);
        putSaving({ ...it, market: { ...it.market, needs_answer: reply.question.id }, questions: has ? it.questions : [...(it.questions || []), reply.question] });
      } else S.checkNote[key] = reply;
    }
    renderView();
  }
  /** GET the item every 3 s while its check runs, for up to 90 s; then the list refetches. */
  function pollCheck(key) {
    if (S.savePolls[key]) return;
    const started = Date.now();
    const step = async () => {
      if (!S.visible || S.enabled !== true) { delete S.savePolls[key]; return; }
      const r = await request("GET", savingUrl(key));
      if (r.status === 200 && r.body) {
        putSaving(r.body);
        if (!r.body.market || r.body.market.state !== "checking") { delete S.savePolls[key]; renderView(); refresh(); return; }
      } else if (r.status === 404 || r.status === 403) { delete S.savePolls[key]; refresh(); return; }
      if (Date.now() - started >= CHECK_POLL_FOR_MS) {
        delete S.savePolls[key];
        S.pollGaveUp.add(key);
        S.checkNote[key] = { kind: "wait", text: "Still checking. The offers show up here when it's done: come back in a few minutes." };
        renderView();
        return;
      }
      S.savePolls[key] = setTimeout(step, CHECK_POLL_MS);
    };
    S.savePolls[key] = setTimeout(step, CHECK_POLL_MS);
  }
  /** A check already running when the list arrives (started earlier or elsewhere) is followed the same way. */
  function watchChecks() {
    ((got("savings") || {}).items || []).forEach((it) => {
      if (it.market && it.market.state === "checking" && !S.savePolls[it.key] && !S.pollGaveUp.has(it.key)) pollCheck(it.key);
    });
  }
  function stopChecks() {
    Object.values(S.savePolls).forEach((t) => clearTimeout(t));
    S.savePolls = {};
  }
  async function copyScript(key) {
    const it = savingItem(key);
    const text = it && it.script && it.script.text;
    if (!text) return;
    try { await navigator.clipboard.writeText(text); toast("Copied"); }
    catch (_) { toast("Couldn't copy here: select the text and copy it yourself."); }
  }
  function followSavingLink(key) {
    const it = savingItem(key);
    const l = it && C.savingLink(it.evidence && it.evidence.link);
    if (!l) return;
    if (l.f) { S.f = l.f; S.txDirty = true; }
    setTab(l.tab);
  }
  function openTarget(key) {
    S.saveOpen = key;
    S.saveTarget = key;
    S.saveTargetError = "";
    renderView();
    const input = document.querySelector(`#mny-view-save [data-save-target-form="${CSS.escape(key)}"] input`);
    if (input) { input.focus(); input.select(); input.closest(".mny-sv")?.scrollIntoView({ block: "nearest" }); }
  }
  function closeTarget() {
    const key = S.saveTarget;
    S.saveTarget = null; S.saveTargetError = "";
    if (key) delete S.saveDraft[key];
    renderView();
    if (key) focusSaving(key);
  }

  async function syncNow(id) {
    S.syncBusy[id] = true;
    render();
    const r = await request("POST", `/api/money/sources/${encodeURIComponent(id)}/sync`);
    if (r.status === 202) { toast("Syncing — new transactions show up here by themselves."); goFast(); setTimeout(loadSources, 1200); return; }
    delete S.syncBusy[id];
    toast(C.errorText(r.status, r.body));
    render();
  }

  async function sendCode(id, form) {
    const code = String(form.code.value || "").replace(/\s+/g, "");
    if (!/^\d{4,8}$/.test(code)) { S.codeError[id] = "The code is 4 to 8 digits."; renderBanners(); icons(); return; }
    S.codeBusy[id] = true; S.codeError[id] = ""; renderBanners(); icons();
    const r = await request("POST", `/api/money/code-requests/${encodeURIComponent(id)}`, { code });
    S.codeBusy[id] = false;
    if (r.status === 200) { S.codeSent[id] = true; delete S.codeDrafts[id]; goFast(); }
    else S.codeError[id] = C.errorText(r.status, r.body);
    renderBanners(); icons();
    if (r.status === 200 || r.status === 409) setTimeout(loadSources, 1500);
  }

  async function openAdd() {
    openSheet({ type: "companies" });
    await loadCompanies();
    if (S.sheet && S.sheet.type === "companies") { if (!S.companies) S.sheet.error = "Couldn't load the list of banks and cards."; renderSheet(); }
  }
  async function openEdit(sourceId) {
    const src = (S.sources || []).find((s) => s.id === sourceId);
    if (!src) return;
    openSheet({ type: "source-form", company: src.company, sourceId });
    await loadCompanies();
    if (S.sheet && S.sheet.type === "source-form") renderSheet();
  }

  /** The login form's state, set in place: a re-render would wipe what was typed. */
  function formState(form, { busy = false, error = "", field = null } = {}) {
    const btn = form.querySelector("[data-form-submit]");
    if (btn) { btn.disabled = busy; btn.textContent = busy ? "Saving…" : S.sheet && S.sheet.sourceId ? "Save and sync" : "Add and sync"; }
    const err = form.querySelector("[data-form-error]");
    if (err) err.textContent = error;
    form.querySelectorAll("[data-field-error]").forEach((n) => { n.textContent = field && n.dataset.fieldError === field.field ? field.message : ""; });
  }

  async function submitSource(form) {
    const s = S.sheet;
    const company = (S.companies || []).find((c) => c.id === s.company);
    if (!company) return;
    const credentials = {};
    company.fields.forEach((f) => { credentials[f.name] = form.elements[`cred:${f.name}`].value; });
    const filled = company.fields.filter((f) => credentials[f.name] !== "");
    const label = form.elements.label.value.trim();
    let body;
    if (s.sourceId) {
      if (filled.length && filled.length < company.fields.length) { formState(form, { error: "Fill in every field to change the login." }); return; }
      body = filled.length ? { credentials, label } : { label };
    } else {
      if (filled.length < company.fields.length) { formState(form, { error: "Fill in every field." }); return; }
      body = { company: company.id, credentials, ...(label ? { label } : {}) };
    }
    formState(form, { busy: true });
    const r = s.sourceId ? await request("PATCH", `/api/money/sources/${encodeURIComponent(s.sourceId)}`, body)
                         : await request("POST", "/api/money/sources", body);
    if (r.status === 200 || r.status === 201) {
      form.reset();  // the typed login leaves the page
      if (S.sheet === s) { S.sheet = null; renderSheet(); }
      toast(s.sourceId ? (filled.length ? `${company.name}: login updated, syncing now` : "Saved") : `${company.name} added — the first sync has started`);
      goFast();
      if (!s.sourceId && S.view !== "sources") setView("sources");
      loadSources();
      loadPage();
      return;
    }
    formState(form, r.status === 400 && r.body && r.body.field ? { field: { field: r.body.field, message: r.body.message } }
                                                               : { error: C.errorText(r.status, r.body) });
  }

  async function submitRemove(form) {
    const s = S.sheet;
    s.busy = true; renderSheet();
    const r = await request("DELETE", `/api/money/sources/${encodeURIComponent(s.sourceId)}${form.transactions.checked ? "?transactions=1" : ""}`);
    s.busy = false;
    if (r.status === 200) { S.sheet = null; renderSheet(); toast("Removed"); refresh(); return; }
    s.error = C.errorText(r.status, r.body);
    renderSheet();
  }

  // ---------- toast, focus ----------

  function toast(text, undoId) {
    const el = $("mny-toast");
    if (!el) return;
    clearTimeout(toastTimer);
    el.innerHTML = `<span>${esc(text)}</span>${undoId ? `<button data-undo="${esc(undoId)}">Undo</button>` : ""}`;
    el.classList.remove("hidden");
    toastTimer = setTimeout(() => el.classList.add("hidden"), undoId ? 7000 : 3500);
  }

  /** Re-render without losing what is typed: the focused [data-keep] field keeps its value, focus and caret. */
  function keepFocus(fn) {
    const a = document.activeElement;
    const key = a && a.dataset ? a.dataset.keep : null;
    const val = key ? a.value : null;
    let s0 = null, s1 = null;
    try { if (key) { s0 = a.selectionStart; s1 = a.selectionEnd; } } catch (_) { /* not a text field */ }
    fn();
    if (!key) return;
    const n = document.querySelector(`[data-keep="${CSS.escape(key)}"]`);
    if (n && n !== a) { n.value = val; n.focus(); try { if (s0 !== null) n.setSelectionRange(s0, s1); } catch (_) { /* ignore */ } }
  }

  function focusRow(dir) {
    const rows = [...document.querySelectorAll("#mny-txns .mny-row")];
    if (!rows.length) return;
    const i = rows.indexOf(document.activeElement);
    const next = rows[Math.max(0, Math.min(rows.length - 1, i < 0 ? 0 : i + dir))];
    next.focus();
    next.scrollIntoView({ block: "nearest" });
  }

  // ---------- events ----------

  function onClick(ev) {
    const t = ev.target;
    let n;
    if ((n = t.closest("[data-undo]"))) { $("mny-toast").classList.add("hidden"); undo(n.dataset.undo); return; }
    if (t.closest("#mny-view-save") && onSaveClick(t, ev)) return;
    if ((n = t.closest("[data-month]"))) { setMonth(n.dataset.month); return; }
    if ((n = t.closest("[data-choice-for]"))) { choose(n.dataset.choiceFor, n.dataset.choice); return; }
    if ((n = t.closest("[data-choice-remove]"))) { removeChoice(n.dataset.choiceRemove); return; }
    if ((n = t.closest("[data-cat-for]"))) {
      ev.stopPropagation();
      const back = S.sheet && S.sheet.type === "detail" ? S.sheet : null;
      openSheet({ type: "picker", txnId: n.dataset.catFor, q: "", forMerchant: true, back });
      return;
    }
    if ((n = t.closest("[data-pick]"))) {
      const s = S.sheet;
      const key = n.dataset.pick;
      if (s.type === "filter-category") { S.sheet = null; renderSheet(); setFilter({ category: key }); }
      else { const { txnId, forMerchant, back } = s; S.sheet = back || null; renderSheet(); setCategory(txnId, key, forMerchant); }
      return;
    }
    if ((n = t.closest("[data-pscope]"))) { S.sheet.forMerchant = n.dataset.pscope === "merchant"; renderSheet(); return; }
    if ((n = t.closest("[data-pick-account]"))) { S.sheet = null; renderSheet(); setFilter({ account: n.dataset.pickAccount }); return; }
    if ((n = t.closest("[data-company]"))) { openSheet({ type: "source-form", company: n.dataset.company }); return; }
    if ((n = t.closest("[data-open]"))) {
      const k = n.dataset.open;
      openSheet(k === "category" ? { type: "filter-category", q: "" } : { type: k });
      return;
    }
    if ((n = t.closest("[data-clear]"))) {
      const k = n.dataset.clear;
      if (S.sheet && S.sheet.type === "amount") { S.sheet = null; renderSheet(); }
      setFilter(k === "amount" ? { min: "", max: "" } : { [k]: "" });
      return;
    }
    if ((n = t.closest("[data-scope]"))) { setFilter({ all: n.dataset.scope === "all" }); return; }
    if ((n = t.closest("[data-tab-go]"))) { if (S.view === "sources") { S.view = "page"; render(); loadPage(); } setTab(n.dataset.tabGo); return; }
    if ((n = t.closest("[data-go]"))) { setTab(n.dataset.go, { anchor: n.dataset.anchor || null }); return; }
    if ((n = t.closest("[data-link-view]"))) { followLink(n.dataset.linkView, n.dataset.linkCategory || "", n.dataset.linkId || ""); return; }
    if ((n = t.closest("[data-focus]"))) {
      setFilter({ category: n.dataset.focus, all: false });
      return;
    }
    if ((n = t.closest("[data-bill]"))) {
      const k = n.dataset.bill;
      if (S.openBills.has(k)) S.openBills.delete(k); else S.openBills.add(k);
      renderView();
      return;
    }
    if ((n = t.closest("[data-horizon]"))) { setHorizon(Number(n.dataset.horizon)); return; }
    if ((n = t.closest("[data-payday-toggle]"))) {
      S.paydayOpen = !S.paydayOpen;
      renderView();
      document.querySelector("#mny-view-overview [data-payday-toggle]")?.focus({ preventScroll: true });
      return;
    }
    if ((n = t.closest("[data-flow-period]"))) { setFlow({ period: n.dataset.flowPeriod }); return; }
    if ((n = t.closest("[data-flow-by]"))) { setFlow({ by: n.dataset.flowBy }); return; }
    if ((n = t.closest("[data-fl-go]"))) { setFlowPath(JSON.parse(n.dataset.flGo)); return; }
    if ((n = t.closest("[data-fl-up]"))) {
      // The first levels of the path asked for, even while its slice loads.
      const kept = Object.entries(S.flowPath || {}).slice(0, Number(n.dataset.flUp) + 1);
      setFlowPath(kept.length ? Object.fromEntries(kept) : null);
      return;
    }
    if ((n = t.closest("[data-bills-section]"))) {
      const k = n.dataset.billsSection;
      if (S.billsCollapsed.has(k)) S.billsCollapsed.delete(k); else S.billsCollapsed.add(k);
      renderView();
      document.querySelector(`#mny-view-plan [data-bills-section="${CSS.escape(k)}"]`)?.focus({ preventScroll: true });
      return;
    }
    if ((n = t.closest("[data-save-open]"))) { openSaving(n.dataset.saveOpen); return; }
    if ((n = t.closest("[data-afford-on]"))) {
      S.afford.on = n.dataset.affordOn;
      renderPlan();
      document.querySelector(`#mny-view-plan [data-afford-on="${n.dataset.affordOn}"]`)?.focus({ preventScroll: true });
      return;
    }
    if ((n = t.closest("[data-inv-range]"))) { S.invDays = Number(n.dataset.invRange); renderView(); return; }
    if ((n = t.closest("[data-spend-mode]"))) { S.spendMode = n.dataset.spendMode; renderView(); loadPage(); return; }
    if ((n = t.closest("[data-xp-drill]"))) {
      const x = got("explore");
      if (x) { setXp(C.exploreDrill(x, n.dataset.xpDrill)); if (n.dataset.xpMonth) setMonth(n.dataset.xpMonth); D.focusExplore(); }
      return;
    }
    if ((n = t.closest("[data-xp-up]"))) { const x = got("explore"); if (x) { setXp(C.exploreUp(x, Number(n.dataset.xpUp))); D.focusExplore(); } return; }
    if ((n = t.closest("[data-xp-tx]"))) {
      S.sheet = null; renderSheet();
      if (!wide()) closeDetail();
      const x = got("explore");
      const m = x && x.level === "merchant" ? x.path[x.path.length - 1].label : "";
      S.f = C.cleanFilters(m ? { q: m, category: S.f.category } : { category: S.f.category });
      S.txDirty = true;
      setTab("transactions");
      return;
    }
    if ((n = t.closest("[data-month-bar]"))) { setMonth(n.dataset.monthBar); return; }
    if ((n = t.closest("[data-oneoff-no]"))) { const id = n.dataset.oneoffNo; n.disabled = true; patchTxn(id, { one_off: false }, (b) => C.markText(b, "one_off", false)); return; }
    if ((n = t.closest("[data-mark]"))) { setMark(n.dataset.markFor, n.dataset.mark, n.dataset.markValue); return; }
    if ((n = t.closest("[data-txn-go]"))) { openTxn(n.dataset.txnGo); return; }
    if ((n = t.closest("[data-merchant]"))) {
      S.sheet = null; renderSheet();
      if (!wide()) closeDetail();
      S.f = C.cleanFilters({ q: n.dataset.merchant, all: true });
      S.txDirty = true;
      setTab("transactions");
      return;
    }
    if (t.closest("[data-more]")) { loadTxns({ more: true }); return; }
    if ((n = t.closest("[data-sync]"))) { syncNow(n.dataset.sync); return; }
    if ((n = t.closest("[data-edit-source]"))) { openEdit(n.dataset.editSource); return; }
    if ((n = t.closest("[data-remove-source]"))) { openSheet({ type: "remove", sourceId: n.dataset.removeSource }); return; }
    if ((n = t.closest("[data-import]"))) { openImport(n.dataset.import); return; }
    if (t.closest(".mny-imp-map > summary") && S.sheet && S.sheet.type === "import") { S.sheet.mapOpen = !S.sheet.mapOpen; return; }
    if ((n = t.closest("[data-open-txn]"))) {
      if (t.closest("button, a, textarea, input") && !t.closest("button[data-open-txn]")) return;
      const id = n.dataset.openTxn;
      if (S.openId === id && wide()) closeDetail(); else openDetail(id);
      return;
    }
    if ((n = t.closest("[data-act]"))) act(n.dataset.act, n);
  }

  /** The Save view's clicks; true when one was handled. */
  function onSaveClick(t, ev) {
    let n;
    S.saveKeys = ev.detail === 0;  // a click from Enter / Space
    if ((n = t.closest("[data-save-toggle]"))) { toggleSaving(n.dataset.saveToggle); return true; }
    if ((n = t.closest("[data-save-section]"))) {
      const id = n.dataset.saveSection;
      if (S.saveCollapsed.has(id)) S.saveCollapsed.delete(id); else S.saveCollapsed.add(id);
      renderView();
      document.querySelector(`#mny-view-save [data-save-section="${CSS.escape(id)}"]`)?.focus();
      return true;
    }
    if ((n = t.closest("[data-save-act]"))) {
      const it = savingItem(n.dataset.saveAct);
      const a = it && C.statusActions(it)[Number(n.dataset.actI)];
      if (a && a.body) patchSaving(it.key, a.body);
      return true;
    }
    if ((n = t.closest("[data-save-target]"))) { openTarget(n.dataset.saveTarget); return true; }
    if (t.closest("[data-save-target-cancel]")) { closeTarget(); return true; }
    if ((n = t.closest("[data-save-answer]"))) {
      const it = savingItem(n.dataset.saveAnswer);
      const q = it && (it.questions || []).find((x) => x.id === n.dataset.q);
      const o = q && (q.options || [])[Number(n.dataset.i)];
      if (o && String(o.value) !== String(q.answer)) { delete S.checkNote[it.key]; patchSaving(it.key, { answers: { [q.id]: o.value } }); }
      return true;
    }
    if ((n = t.closest("[data-save-sub]"))) {
      const it = savingItem(n.dataset.saveSub);
      const sub = it && (it.subitems || [])[Number(n.dataset.subI)];
      if (sub) patchSaving(it.key, { subitem: { key: sub.key, choice: sub.choice === n.dataset.choice ? null : n.dataset.choice } });
      return true;
    }
    if ((n = t.closest("[data-save-check]"))) { startCheck(n.dataset.saveCheck); return true; }
    if ((n = t.closest("[data-save-copy]"))) { copyScript(n.dataset.saveCopy); return true; }
    if ((n = t.closest("[data-save-link]"))) { followSavingLink(n.dataset.saveLink); return true; }
    return false;
  }

  function act(a, n) {
    switch (a) {
      case "addons": A.open("addons"); break;
      case "retry": S.error = ""; loadAll(); break;
      case "retry-tx": loadTxns(); break;
      case "this-month": setMonth(thisMonth()); break;
      case "goto-uncat": S.f = C.cleanFilters({ category: "uncategorized" }); S.txDirty = true; setTab("transactions"); break;
      case "focus-tx": S.f = C.cleanFilters({ category: S.f.category }); S.txDirty = true; setTab("transactions"); break;
      case "toggle-uncat": setFilter({ category: S.f.category === "uncategorized" ? "" : "uncategorized" }); break;
      case "clear-filters": setFilter({ ...C.EMPTY_FILTERS }); break;
      case "close-detail": closeDetail(); break;
      case "save-note": saveNote(); break;
      case "cancel-note": delete S.noteDraft[S.openId]; renderDetail(); break;
      case "ask": askDana(); break;
      case "sheet-close": closeSheet(); break;
      case "add-source": openAdd(); break;
      case "import": openImport(""); break;
      case "back-companies": openSheet({ type: "companies" }); break;
      case "view-sources": setView("sources"); break;
      case "up-all": S.upAll = true; renderView(); break;
      default: break;
    }
  }
  /** The flow picker in the detail ("Counts as"). */
  function onChange(ev) {
    const t = ev.target;
    if (t.closest && t.closest("#mny-sheet") && onImportChange(t)) return;
    if (t.dataset && t.dataset.flowFor && t.value) patchTxn(t.dataset.flowFor, { flow: t.value }, C.flowText);
  }

  function onInput(ev) {
    const t = ev.target;
    if (t.id === "mny-q") {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => {
        S.f = C.cleanFilters({ ...S.f, q: t.value });
        syncHash();
        loadTxns();
      }, 280);
      return;
    }
    if (t.dataset.pickerQ !== undefined && S.sheet) {
      S.sheet.q = t.value;
      const list = $("mny-pick-list");
      const txn = S.sheet.type === "picker" ? (S.txns.find((x) => x.id === S.sheet.txnId) || S.detail) : null;
      if (list) { list.innerHTML = pickerListHtml(S.sheet, txn); icons(); }
      return;
    }
    if (t.dataset.codeInput) { S.codeDrafts[t.dataset.codeInput] = t.value; return; }
    if (t.dataset.importField === "newLabel" && S.sheet && S.sheet.type === "import") { S.sheet.newLabel = t.value; return; }
    if (t.dataset.saveDraft) { S.saveDraft[t.dataset.saveDraft] = t.value; return; }
    if (t.dataset.affordField) { S.afford[t.dataset.affordField] = t.value; return; }
    if (t.dataset.noteFor) {
      S.noteDraft[t.dataset.noteFor] = t.value;
      const tx = currentTxn();
      const dirty = t.value !== ((tx && tx.note) || "");
      t.closest(".mny-d-section")?.querySelector(".mny-note-btns")?.classList.toggle("hidden", !dirty);
    }
  }

  function onSubmit(ev) {
    const form = ev.target;
    if (form.dataset.codeForm) { ev.preventDefault(); sendCode(form.dataset.codeForm, form); return; }
    if (form.dataset.saveTargetForm) {
      ev.preventDefault();
      const key = form.dataset.saveTargetForm;
      const target = C.targetAgorot(form.elements.amount.value);
      if (target == null) { S.saveTargetError = "Type the most to spend a month in whole shekels, for example 650."; renderView(); return; }
      S.saveTargetError = "";
      patchSaving(key, { target });
      return;
    }
    if (form.dataset.affordForm !== undefined) {
      ev.preventDefault();
      ["amount", "payments", "date", "label"].forEach((k) => { if (form.elements[k]) S.afford[k] = form.elements[k].value; });
      const q = C.affordQuery(S.afford, today());
      if (q.error) { Object.assign(S.afford, { error: q.error, result: null }); renderPlan(); return; }
      runAfford(q.query, S.afford.label.trim());
      return;
    }
    if (form.dataset.form === "amount") {
      ev.preventDefault();
      const min = form.min.value, max = form.max.value;
      S.sheet = null; renderSheet();
      setFilter({ min, max });
      return;
    }
    if (form.dataset.form === "source") { ev.preventDefault(); submitSource(form); return; }
    if (form.dataset.form === "remove") { ev.preventDefault(); submitRemove(form); return; }
    if (form.dataset.form === "import") { ev.preventDefault(); runImport(); }
  }

  function onKey(ev) {
    if (!S.visible) return;
    const typing = ev.target.matches?.("input, textarea, select, [contenteditable]");
    if (ev.key === "Escape") {
      if (S.sheet) { ev.preventDefault(); closeSheet(); return; }
      if (typing && ev.target.id === "mny-q" && ev.target.value) return;
      if (S.tab === "save" && S.view === "page" && (S.saveTarget || S.saveOpen)) {
        ev.preventDefault();
        S.saveKeys = true;
        if (S.saveTarget) closeTarget();
        else { const key = S.saveOpen; S.saveOpen = null; renderView(); focusSaving(key); }
        return;
      }
      if (S.tab === "overview" && S.view === "page" && S.paydayOpen) {
        ev.preventDefault();
        S.paydayOpen = false;
        renderView();
        document.querySelector("#mny-view-overview [data-payday-toggle]")?.focus({ preventScroll: true });
        return;
      }
      if (S.openId) { ev.preventDefault(); closeDetail(); }
      return;
    }
    const flowNode = ev.target.closest?.("#mny-fl-wrap [data-fl-node][role=button]");
    if (flowNode && (ev.key === "Enter" || ev.key === " ")) { ev.preventDefault(); onClick({ target: flowNode, detail: 0 }); return; }
    if (ev.target.dataset && ev.target.dataset.noteFor && ev.key === "Enter" && (ev.ctrlKey || ev.metaKey)) { ev.preventDefault(); saveNote(); return; }
    if (typing || ev.ctrlKey || ev.metaKey || ev.altKey || S.sheet) return;
    if (ev.key === "/") { ev.preventDefault(); if (S.tab !== "transactions") setTab("transactions"); setTimeout(() => $("mny-q")?.focus(), 0); return; }
    if (S.tab !== "transactions" || S.view !== "page") return;
    const row = ev.target.closest?.(".mny-row");
    if (row && (ev.key === "Enter" || ev.key === " ")) { ev.preventDefault(); openDetail(row.dataset.openTxn); return; }
    if (ev.key === "ArrowDown" || ev.key === "j") { if (row || ev.key === "j") { ev.preventDefault(); focusRow(1); } return; }
    if (ev.key === "ArrowUp" || ev.key === "k") { if (row || ev.key === "k") { ev.preventDefault(); focusRow(-1); } }
  }

  function wire() {
    const panel = $("panel-money");
    panel.addEventListener("click", onClick);
    panel.addEventListener("input", onInput);
    panel.addEventListener("submit", onSubmit);
    panel.addEventListener("change", onChange);
    $("mny-scrim").addEventListener("click", closeSheet);
    $("mny-refresh").addEventListener("click", () => { if (S.enabled) { refresh(); if (S.view === "sources") loadSources(); } });
    document.addEventListener("keydown", onKey);
    document.addEventListener("visibilitychange", () => { if (S.visible && !document.hidden && S.enabled) poll(); });
    window.addEventListener("focus", () => { if (S.visible && S.enabled) poll(); });
    let resizeTimer = null, wasWide = wide();
    window.addEventListener("resize", () => {
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(() => {
        if (!S.visible || S.view !== "page" || !S.loaded) return;
        const nowWide = wide();
        if (nowWide !== wasWide) {
          wasWide = nowWide;
          if (S.sheet && S.sheet.type === "detail" && nowWide) S.sheet = null;
          else if (S.openId && !nowWide && !S.sheet) S.sheet = { type: "detail" };
          renderDetail(); renderSheet();
        }
        D.redraw();
      }, 150);
    });
  }

  // ---------- start ----------

  function show() {
    const was = S.visible;
    S.visible = true;
    syncHash();
    if (S.enabled === true) { if (!was) loadAll(); }
    else render();
  }
  function hide() {
    if (!S.visible) return;
    S.visible = false;
    clearTimeout(pollTimer);
    clearInterval(tickTimer);
    stopChecks();
    S.sheet = null;
    renderSheet();
    $("mny-toast")?.classList.add("hidden");
    if (location.hash.startsWith("#money")) history.replaceState(history.state, "", location.pathname + location.search);
  }

  const TEMPLATE = `
    <header class="top-bar mny-top">
        <div class="ibx-titles mny-titles">
            <span class="top-bar-title" id="mny-title">Money</span>
            <span class="mny-status" id="mny-status" aria-live="polite"></span>
        </div>
        <div class="top-bar-actions">
            <button class="icon-btn mny-refresh" id="mny-refresh" title="Refresh" aria-label="Refresh"><i data-lucide="refresh-cw"></i></button>
        </div>
    </header>
    <div class="mny-scroll" id="mny-scroll">
        <div class="mny-inner" id="mny-root"></div>
    </div>
    <div class="mny-toast hidden" id="mny-toast" role="status" aria-live="polite"></div>
    <div class="mny-scrim hidden" id="mny-scrim"></div>
    <div class="mny-sheet hidden" id="mny-sheet" role="dialog" aria-modal="true" aria-label="Money"></div>

  `;

  Dana.panel({
    scripts: ["money-core.js", "money-dash.js"],
    start(api) {
      A = api;
      C = window.DanaMoneyCore;
      C.setCurrency(api.me && api.me.currency, navigator.language);   // amounts in the user's currency
      D = window.DanaMoneyDash({ S, C, got, failed, esc, icon, icons, today, isCurrent, seriesCls, acctOf, catLabel });
      S.month = C.monthOf();
      S.f = { ...C.EMPTY_FILTERS };
      // Opened at #money/…: the view, month and filters it names (the shell opens the page).
      const fromHash = C.stateFromHash(location.hash);
      if (fromHash) {
        if (fromHash.month && fromHash.month <= thisMonth()) S.month = fromHash.month;
        S.view = fromHash.view;
        S.tab = fromHash.tab;
        S.f = fromHash.f;
      }
      S.enabled = true;       // the shell lists this page only for a user with money on
    },
    mount(el) {
      if (!S.wired) { el.innerHTML = TEMPLATE; wire(); S.wired = true; }
      show();
    },
    unmount: hide,
  });
})();
