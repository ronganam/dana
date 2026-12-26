/* The web app — the Day screen (static/app.js says how the app's scripts fit together).
 *
 * The screen the app opens on, from GET /api/now (server/docs/now.md; a core composer, so the shell names it): one
 * line through the user's day (server/docs/day.md, "On screen"; docs/design.md, "The line"), always in this order:
 * the header (Today, the date, the server's lede), **Earlier** folded (what happened, each entry with its Undo or
 * "Not done"), the **Now** block at the current time (how many things need the user, then each: a live
 * activity that asks (static/app-live.js), the queue: approvals answered in place: the question naming the
 * target, the exact words, the filled yes and the text no; a connected app's held calls among them, answered on
 * POST /api/connector/held/{id}; the first other card open with its buttons, the rest one line each, opening in
 * place; then the briefing row, what is happening, what runs, "N good to know"; "N can wait" with what waits and the quiet suggestions; the home controls), what is **ahead**,
 * **Tomorrow** folded, and the reminders without a time. Acting is optimistic, with Undo.
 *
 * Refreshed when it opens, when the window comes back, and every minute while it is on screen (never in the
 * background); a refresh redraws only what changed, keeps what was opened open and the focus where it was, and only
 * new cards rise in. Keyboard: j / k (or the arrows on a card) between cards, Enter = open a folded card, else its
 * primary action (else its menu), e = details, m = the menu. The hidden cards (GET /api/now/hidden) are listed in
 * Settings, "Hidden cards", drawn here. The pure part is DanaNow (static/app-now-core.js); the approval card is
 * DanaCards' (static/app-cards-core.js). server/docs/web-design.md, "Day".
 */

// ══════════════════════════════════════════════════════════════════════
// THE DAY
// ══════════════════════════════════════════════════════════════════════

const NOW_REFRESH_MS = 60000;

const nowState = {
    data: null,            // the last payload that answered
    fetchedAt: 0,          // when it was fetched (ms): the line's clock runs on from its `now`
    lastOk: 0,
    failed: false,         // the last refresh failed: the "Updated … ago" note shows
    items: [],             // the cards on screen, what asks first, then what can wait (without the ones being acted on)
    rest: new Set(),       // the ids among them that can wait
    quiet: [],             // the quiet suggestions, under "N can wait" too
    someday: [],           // the day's suggestion for a reminder without a time: none or one card
    line: null,            // DanaNow.lineView of the payload
    pending: new Set(),    // ids being acted on: kept off screen until the server answers
    expanded: new Set(),   // cards with their details (blocks) open
    forms: {},             // id → {choices: {key: index}, checks: {key: [index]}}
    drafted: new Set(),    // the cards whose details opened by themselves, for a prepared answer
    errors: {},            // id → the message of a failed action, shown on the card
    iconsShown: new Set(), // app packages whose icon loaded (redrawn cards show it at once)
    iconsMissing: new Set(), // app packages with no icon on the server (not asked again until a reload)
    auto: null,            // the card open by itself: the first that asks (it stays the one while it is there)
    open: new Map(),       // id → whether the user opened (true) or folded (false) that card
    folds: {},             // "earlier" / "wait" / "tomorrow" → whether the user opened it
    hidden: null,          // GET /api/now/hidden, read when Settings shows the hidden cards
    jobs: null,            // GET /api/jobs, read with Now when the user has the page that opens jobs
    jobsPage: null,        // that page's id
    drawn: false,          // the first data is on screen (rows rise in only then)
    loading: null,
    timer: null,
};

const nowEl = (id) => document.getElementById(id);
// User text lays out in its own direction (the first strong letter decides: "Call · אמא · 20 min ago" stays LTR).
const nowRtl = () => ' dir="auto"';
// A source line ("Call · אמא · 20 min ago"): each part isolated, so a Hebrew name never reorders its neighbours.
const nowSource = (text) => String(text || "").split(" · ").map(part => `<bdi>${escapeHtml(part)}</bdi>`).join(" · ");

async function nowRequest(method, path, body) {
    const init = { method, cache: "no-store", credentials: "same-origin", headers: {} };
    if (body !== undefined) { init.headers["Content-Type"] = "application/json"; init.body = JSON.stringify(body); }
    let r;
    try { r = await fetch(path, init); } catch (_) { return { status: 0, body: null }; }
    let data = null;
    try { data = await r.json(); } catch (_) { /* empty */ }
    return { status: r.status, body: data };
}

// ── Showing, refreshing ────────────────────────────────────────────────

function showNow() {
    nowSkeleton();
    refreshNow();
    liveShow();
    clearInterval(nowState.timer);
    nowState.timer = setInterval(() => { if (activeTab === "now" && !document.hidden) refreshNow(); }, NOW_REFRESH_MS);
}

function hideNow() {
    clearInterval(nowState.timer);
    nowState.timer = null;
    liveHide();
}

window.addEventListener("focus", () => { if (activeTab === "now") refreshNow(); });
document.addEventListener("visibilitychange", () => { if (!document.hidden && activeTab === "now") refreshNow(); });

function refreshNow() {
    if (nowState.loading) return nowState.loading;
    nowState.loading = (async () => {
        refreshJobs();
        const r = await nowRequest("GET", "/api/now");
        nowState.loading = null;
        if (r.status !== 200 || !r.body) {
            nowState.failed = true;
            if (!nowState.data) nowFailedFirst();
            else paintStale();
            return;
        }
        nowState.failed = false;
        nowState.data = r.body;
        nowState.fetchedAt = nowState.lastOk = Date.now();
        drawNow();
    })();
    return nowState.loading;
}

/** "Dana is on it" (server/docs/jobs.md, "Now"): GET /api/jobs, read with Now once the pages have loaded and only
 *  when the user has the page that opens jobs; a failed read keeps the rows it had. */
async function refreshJobs() {
    await null;   // the first Now opens before app.js starts the pages (panelHost.ready is set right after)
    if (panelHost.ready) await panelHost.ready;
    const page = panelOpening("job");
    const r = page ? await nowRequest("GET", "/api/jobs") : null;
    if (!page || (r && r.status === 403)) nowState.jobs = null;
    else if (r && r.status === 200 && r.body && Array.isArray(r.body.jobs)) nowState.jobs = r.body;
    nowState.jobsPage = page;
    // The pages have said what they open by now: the line's items become buttons.
    if (nowState.drawn && nowEl("now-jobs")) { drawJobs(); drawLine(); refreshIcons(); }
}

function nowSkeleton() {
    const root = nowEl("now-root");
    if (!root || nowState.data || root.dataset.state === "skeleton") return;
    root.dataset.state = "skeleton";
    root.innerHTML = `<div class="now-skel" aria-hidden="true"><div class="now-skel-line short dn-shimmer"></div>
        <div class="now-skel-line wide dn-shimmer"></div><div class="now-skel-card dn-shimmer"></div>
        <div class="now-skel-card dn-shimmer"></div></div><p class="nav-sr-only" role="status">Loading your day</p>`;
}

function nowFailedFirst() {
    const root = nowEl("now-root");
    if (!root) return;
    root.dataset.state = "error";
    root.innerHTML = `<div class="now-offline"><p class="now-title-place">Your day couldn't be loaded.</p>
        <p class="dn-support">Check the connection; Dana keeps trying while this screen is open.</p>
        <button type="button" class="btn-secondary" data-now-retry>Try again</button></div>`;
}

/** The screen's frame, drawn once; each refresh fills its parts, in the fixed order of docs/day.md. */
function nowFrame() {
    const root = nowEl("now-root");
    if (root.dataset.state === "ready") return root;
    root.dataset.state = "ready";
    root.innerHTML = `
        <header class="now-head">
            <div class="now-head-text">
                <h1 class="now-title-place" id="now-greet" tabindex="-1"></h1>
                <p class="now-date-row"><span class="now-date" id="now-date"></span><span class="now-stale" id="now-stale" hidden></span></p>
            </div>
            <div class="now-head-acts top-bar-actions">
                <button type="button" class="icon-btn now-refresh" id="now-refresh" aria-label="Refresh" title="Refresh"><i data-lucide="rotate-cw" aria-hidden="true"></i></button>
            </div>
            <p class="now-lede" id="now-lede" hidden></p>
        </header>
        <div class="day-line">
            <section class="day-part" id="day-earlier" aria-label="Earlier" hidden></section>
            <section class="day-row day-now" aria-labelledby="day-now-h">
                <span class="day-time" id="day-clock"></span><span class="day-node" aria-hidden="true"></span>
                <h2 class="day-now-title" id="day-now-h">Now</h2>
                <div class="day-block">
                    <div class="now-needs" id="now-needs" hidden>
                        <h3 class="now-needs-h" id="now-needs-n" aria-live="polite"></h3>
                        <div class="now-approvals" id="now-approvals" hidden></div>
                        <div class="now-list" id="now-list" hidden></div>
                    </div>
                    <p class="now-calm" id="now-calm" hidden></p>
                    <div class="now-brief" id="now-brief" hidden></div>
                    <div class="day-happening" id="day-happening" hidden></div>
                    <section class="now-live" id="now-live" aria-labelledby="now-live-h" hidden></section>
                    <div class="now-know" id="now-know" hidden></div>
                    <section class="now-wait" id="now-wait" aria-label="Can wait" hidden>
                        <button type="button" class="day-fold" id="now-wait-toggle" data-fold="wait" aria-expanded="false" aria-controls="now-wait-body">
                            <span id="now-wait-n"></span><i data-lucide="chevron-down" aria-hidden="true"></i></button>
                        <div id="now-wait-body" hidden>
                            <div class="now-list" id="now-rest"></div>
                            <div class="now-quiet-list" id="now-quiet-list"></div>
                            <button type="button" class="btn-text now-quiet-all" id="now-quiet-all" hidden></button>
                        </div>
                    </section>
                    <section class="now-jobs" id="now-jobs" aria-labelledby="now-jobs-h" hidden></section>
                    <section class="now-home" id="now-home" aria-label="Home controls" hidden>
                        <p class="now-home-note" id="now-home-note" hidden></p>
                        <div class="now-tiles" id="now-tiles"></div>
                    </section>
                </div>
            </section>
            <section class="day-part" id="day-ahead" aria-label="Ahead" hidden></section>
            <section class="day-part" id="day-tomorrow" aria-label="Tomorrow" hidden></section>
            <section class="day-part" id="day-someday" aria-label="Without a time" hidden></section>
        </div>`;
    return root;
}

function drawNow() {
    const C = window.DanaNow;
    const d = nowState.data;
    const first = !nowState.drawn;
    const root = nowFrame();
    if (first) { window.Dana.motion.arrive(root); liveDraw(); }   // the live activities (static/app-live.js)

    const head = C.header(d);
    nowEl("now-greet").textContent = head.title;
    nowEl("now-date").textContent = head.date;
    const brief = C.briefingRow(d);
    const lede = C.ledeBesides(head.lede, brief);
    const ledeEl = nowEl("now-lede");
    if (ledeEl.textContent !== lede) {
        window.Dana.text(ledeEl, lede);
        if (!first && lede) window.Dana.motion.flash(ledeEl);
    }
    ledeEl.hidden = !lede;
    drawBriefRow(brief);
    paintStale();

    const minutes = C.minutesNow(d.now, nowState.fetchedAt, Date.now());
    nowEl("day-clock").textContent = minutes === null ? "" : C.clock(minutes);
    nowState.line = C.lineView(d, minutes);
    const queue = C.queueOf(d);
    nowState.rest = new Set(queue.rest.map(c => c.id));
    const rec = C.reconcile(nowState.items, [...queue.first, ...queue.rest], nowState.pending);
    nowState.items = rec.items;
    for (const id of rec.removed) { nowState.expanded.delete(id); nowState.open.delete(id); delete nowState.forms[id]; delete nowState.errors[id]; }
    nowState.quiet = (d.quiet || []).filter(q => !nowState.pending.has(q.id));
    const idea = nowState.line.someday && nowState.line.someday.suggestion;
    nowState.someday = idea && !nowState.pending.has(idea.id) ? [idea] : [];
    drawCards(rec, first);
    drawQuiet();
    drawJobs();
    drawHome();
    drawLine();
    // The Messages badge: people waiting for an answer (the page that opens notifications, or the place it belongs to).
    const page = panelOpening("notification");
    if (page && d.notifications) setPanelBadge(nav.owners[page] || page, Number(d.notifications.people) || "");
    nowState.drawn = true;
    refreshIcons();
}

/** The line's points around the Now block's cards. */
function drawLine() {
    drawEarlier();
    drawHappening();
    drawAhead();
    drawTomorrow();
    drawSomeday();
}

/** Fills `el` with `html` unless it already shows it; the focus stays on the control with the same data-k. */
function nowFill(el, html) {
    el.hidden = !html;
    if (el.dayHtml === html) return false;
    const at = el.contains(document.activeElement) ? document.activeElement.closest("[data-k]")?.dataset.k : null;
    el.innerHTML = html;
    el.dayHtml = html;
    if (!at) return true;
    const to = el.querySelector(`[data-k="${CSS.escape(at)}"]`) || el;
    (to.matches("button") ? to : to.querySelector("button"))?.focus();
    return true;
}

// ── The line: its points ───────────────────────────────────────────────

/** An item of the line: the title and one supporting line, a button when something opens it (`data-ref`, or
 *  `data-path`: a path inside Dana), then `trail`. */
function lineItemHtml(it, k, trail = "") {
    const opens = window.DanaNow.refTarget(it.ref, panelOpening);
    const text = `<span class="day-title" dir="auto">${escapeHtml(it.title)}</span>`
        + (it.failed ? `<span class="day-sub day-failed" dir="auto">${escapeHtml(it.sub || "Didn't work")}</span>`
            : it.sub ? `<span class="day-sub">${nowSource(it.sub)}</span>` : "");
    const main = opens
        ? `<button type="button" class="day-item" data-k="${escapeHtml(k)}" data-ref-type="${escapeHtml(it.ref.type)}" data-ref-id="${escapeHtml(it.ref.id)}">${text}</button>`
        : it.open ? `<button type="button" class="day-item" data-k="${escapeHtml(k)}" data-path="${escapeHtml(it.open)}">${text}</button>`
        : `<div class="day-item">${text}</div>`;
    return `<div class="day-item-row">${main}${trail}</div>`;
}

/** A point of the line: the time column, the node, the content. */
const dayRow = (cls, time, body) => `<div class="day-row${cls ? ` ${cls}` : ""}"><span class="day-time">${escapeHtml(time)}</span>`
    + `<span class="day-node" aria-hidden="true"></span><div class="day-body">${body}</div></div>`;

/** A folded part's button: its words, what it holds on a second line, the chevron. */
const foldBtn = (name, title, sub, open) => `<button type="button" class="day-fold" data-fold="${name}" data-k="fold:${name}" aria-expanded="${open}">`
    + `<span class="day-fold-text"><span class="day-title" dir="auto">${escapeHtml(title)}</span>${sub ? `<span class="day-sub" dir="auto">${escapeHtml(sub)}</span>` : ""}</span>`
    + `<i data-lucide="chevron-down" aria-hidden="true"></i></button>`;

function drawEarlier() {
    const e = nowState.line.earlier;
    const open = Boolean(nowState.folds.earlier);
    let html = "";
    if (e) {
        html = dayRow("past fold", "", foldBtn("earlier", "Earlier", e.summary, open));
        if (open) html += e.entries.map((x, i) => {
            if (x.answers.length) {
                const buttons = x.answers.map((a, n) => `<button type="button" class="btn-text day-undo" data-k="answer:${i}:${n}" data-entry="${i}" data-answer="${n}" aria-label="${escapeHtml(`${a.label}: ${x.title}`)}">${escapeHtml(a.label)}</button>`).join("");
                return dayRow("past", x.when, `${lineItemHtml(x, `earlier:${i}`)}<div class="day-answers">${buttons}</div>`);
            }
            const say = x.undo ? x.undo.label : x.act ? x.act.label : "";
            const trail = say ? `<button type="button" class="btn-text day-undo" data-k="undo:${i}" data-entry="${i}" aria-label="${escapeHtml(`${say}: ${x.title}`)}">${escapeHtml(say)}</button>` : "";
            return dayRow(`past${x.failed ? " failed" : ""}`, x.when, lineItemHtml(x, `earlier:${i}`, trail));
        }).join("");
    }
    nowFill(nowEl("day-earlier"), html);
}

function drawHappening() {
    const list = nowState.line.happening;
    nowFill(nowEl("day-happening"), list.map((it, i) => lineItemHtml(it, `on:${i}`)).join(""));
}

function drawAhead() {
    const v = nowState.line;
    const items = (list, k) => list.map((it, i) => lineItemHtml(it, `${k}:${i}`)).join("");
    let html = "";
    if (v.anytime.length) html += dayRow("moment", "", `<h3 class="day-label">Today, no set time</h3>${items(v.anytime, "any")}`);
    for (const p of v.ahead) {
        html += p.label
            ? dayRow("moment", "", `<h3 class="day-label"><span dir="auto">${escapeHtml(p.label)}</span>${p.about ? `<span class="day-about">${escapeHtml(p.about)}</span>` : ""}</h3>${items(p.items, p.key)}`)
            : dayRow("", p.time, items(p.items, p.key));
    }
    if (v.calendarNote) html += dayRow("moment", "", `<p class="now-cal-note"><i data-lucide="calendar-x" aria-hidden="true"></i>Your calendar couldn't be read.</p>`);
    nowFill(nowEl("day-ahead"), html);
}

function drawTomorrow() {
    const t = nowState.line.tomorrow;
    const open = nowState.folds.tomorrow === undefined ? Boolean(t && t.open) : nowState.folds.tomorrow;
    let html = "";
    if (t) {
        html = dayRow("fold", "", foldBtn("tomorrow", "Tomorrow", open ? t.date : t.first, open));
        // A moment's name ("When you wake up") is a label over its items, a time stands in the time column.
        let label = "";
        if (open) html += t.items.map((it, i) => {
            const timed = /^\d{1,2}:\d{2}$/.test(it.when);
            const head = !timed && it.when && it.when !== label ? `<h3 class="day-label">${escapeHtml(it.when)}</h3>` : "";
            label = timed ? "" : it.when;
            return dayRow(timed ? "" : head || !it.when ? "moment" : "same", timed ? it.when : "", head + lineItemHtml(it, `tomorrow:${i}`));
        }).join("");
    }
    nowFill(nowEl("day-tomorrow"), html);
}

/** The reminders without a time: today's suggestion as a card, then how many there are, opening Reminders. */
function drawSomeday() {
    const el = nowEl("day-someday");
    const s = nowState.line.someday;
    const page = panelOpening("task");
    const card = nowState.someday[0];
    const key = JSON.stringify([s && s.text, card || null, card ? [nowState.errors[card.id], nowState.expanded.has(card.id)] : 0, page]);
    el.hidden = !(s && (s.text || card));
    if (el.hidden) { el.replaceChildren(); delete el.dataset.key; return; }
    if (el.dataset.key === key) return;
    el.dataset.key = key;
    const text = s.text ? `<span class="day-title">${escapeHtml(s.text)}</span>` : "";
    el.innerHTML = dayRow("moment", "", `<div class="now-list" id="now-someday"></div>`
        + (!text ? "" : page ? `<button type="button" class="day-item day-more" data-ref-type="task" data-ref-id="">${text}<i data-lucide="chevron-right" aria-hidden="true"></i></button>`
            : `<div class="day-item">${text}</div>`));
    if (card) nowEl("now-someday").append(cardEl(card)); else nowEl("now-someday").remove();
}

/** Opens what an item of the line stands for (DanaNow.refTarget). */
function openRef(ref) {
    const t = window.DanaNow.refTarget(ref, panelOpening);
    if (!t) return;
    if (t.type === "context") openContext(t.kind, t.id);
    else openScreen(t.id, t.arg ?? null);
}

/** Undo, "Not done" or an answer (`act`) on an entry of Earlier. */
async function earlierUndo(entry, btn, act = entry.act) {
    btn.disabled = true;
    if (entry.undo) { await nowUndo(entry.undo.id); btn.disabled = false; return; }
    const r = await nowRequest("POST", "/api/now/act", { id: act.id, action: act.action });
    btn.disabled = false;
    const ok = r.status === 200 && r.body && r.body.ok !== false;
    nowToast((r.body && (r.body.message || r.body.error)) || (ok ? "Done" : r.status ? "That didn't work" : "No connection: nothing changed"), ok ? r.body.undo_id || null : null);
    refreshNow();
}

// ── Dana is on it: the active jobs (server/docs/jobs.md, "Now") ─────────

function drawJobs() {
    const el = nowEl("now-jobs");
    if (!el) return;
    // A job whose card asks above is not said twice.
    const asked = nowState.items.filter(i => !nowState.rest.has(i.id) && i.ref && i.ref.type === "job").map(i => String(i.ref.id));
    const v = nowState.jobs && nowState.jobsPage ? window.DanaNow.jobsView(nowState.jobs, asked) : { show: false };
    el.hidden = !v.show;
    if (!v.show) { el.replaceChildren(); delete el.dataset.key; return; }
    const key = JSON.stringify(v);
    if (el.dataset.key === key) return;
    const had = Boolean(el.dataset.key);
    el.dataset.key = key;
    const page = escapeHtml(nowState.jobsPage);
    const row = (r) => `<button type="button" class="dn-item now-job" data-day-page="${page}" data-day-arg="${escapeHtml(r.id)}">`
        + `<span class="dn-item-text"><span class="dn-item-title" dir="auto">${escapeHtml(r.title)}</span>`
        + (r.state ? `<span class="dn-item-sub" dir="auto">${escapeHtml(r.state)}</span>` : "") + `</span>`
        + (r.chip ? `<span class="dn-item-trail"><span class="dn-status" data-tone="${escapeHtml(r.chip.tone)}">${escapeHtml(r.chip.label)}</span></span>` : "")
        + `</button>`;
    const more = v.more ? `<button type="button" class="dn-item now-job-all" data-day-page="${page}"><span class="dn-item-text"><span class="dn-item-title">${escapeHtml(v.more)}</span></span>`
        + `<span class="dn-item-trail"><i data-lucide="chevron-right" aria-hidden="true"></i></span></button>` : "";
    el.innerHTML = `<h3 class="nav-sr-only" id="now-jobs-h">Dana is on it</h3><div class="now-jobs-list">${v.rows.map(row).join("")}${more}</div>`;
    if (had) window.Dana.motion.flash(el.querySelector(".now-jobs-list"));
}

/** The briefing row: opens the full-screen briefing (static/briefing.js). */
function drawBriefRow(row) {
    const el = nowEl("now-brief");
    if (!el) return;
    el.hidden = !row;
    if (!row) { el.innerHTML = ""; delete el.dataset.key; return; }
    const key = JSON.stringify(row);
    if (el.dataset.key === key) return;
    el.dataset.key = key;
    el.innerHTML = `<button type="button" class="dn-item now-brief-row" data-edition="${row.edition}">
        <span class="dn-item-lead round now-brief-lead" aria-hidden="true"><i data-lucide="${row.edition === "evening" ? "moon" : "sunrise"}"></i></span>
        <span class="dn-item-text"><span class="dn-item-title">${escapeHtml(row.title)}</span><span class="dn-item-sub" dir="auto">${escapeHtml(row.sub)}</span></span>
        <span class="dn-item-trail"><span class="dn-pill">${escapeHtml(row.action)}</span></span></button>`;
    el.querySelector("button").addEventListener("click", () => window.danaSwitchTab?.("briefing", row.edition));
    refreshIcons();
}

function paintStale() {
    const el = nowEl("now-stale");
    if (!el) return;
    el.hidden = !nowState.failed;
    if (nowState.failed) el.textContent = window.DanaNow.updatedAgo(nowState.lastOk, Date.now());
}

// ── Cards ──────────────────────────────────────────────────────────────

const cardDomId = (id) => "now-c-" + String(id).replace(/[^a-zA-Z0-9_-]/g, "_");

// A row's glyph by its kind (an addon's own kind gets the neutral dot).
const NOW_GLYPHS = { note: "bell", approval: "list-checks", suggestion: "lightbulb", reminder: "bell", money: "wallet", check: "wrench",
                     reconnect: "plug-zap", review: "calendar-check", loops: "messages-square", budget: "piggy-bank",
                     notification: "message-circle", job: "briefcase", someday: "calendar-clock" };

function blockHtml(b, item, bi) {
    const C = window.DanaNow;
    const form = nowState.forms[item.id];
    const label = b.label ? `<div class="now-block-label">${escapeHtml(b.label)}</div>` : "";
    switch (b.type) {
        case "lines":
            return `<div class="now-block lines">${label}<div class="now-lines">${(b.lines || []).map(l =>
                `<p class="now-line${l.hit ? " hit" : ""}"${nowRtl(l.text)}>${l.who ? `<span class="now-who">${escapeHtml(l.who)}</span> ` : ""}${escapeHtml(l.text)}</p>`).join("")}</div></div>`;
        case "chat":
            return `<div class="now-block chat">${label}<div class="now-chat">${(b.messages || []).map(m =>
                `<div class="now-msg${m.mine ? " mine" : ""}"${nowRtl(m.text)}>${m.who ? `<span class="now-who">${escapeHtml(m.who)}</span>` : ""}<span>${escapeHtml(m.text)}</span></div>`).join("")}</div></div>`;
        case "facts":
            return `<div class="now-block facts">${label}<ul class="now-facts">${(b.items || []).map(f =>
                `<li${nowRtl(f)}>${escapeHtml(f)}</li>`).join("")}</ul></div>`;
        case "text":
            return `<div class="now-block text">${label}<p class="now-text"${nowRtl(b.text)}>${escapeHtml(b.text)}</p></div>`;
        case "week":
            return `<div class="now-block week">${label}<ol class="now-week">${(b.cells || []).map(c =>
                `<li class="now-week-cell ${c.ok === true ? "ok" : c.ok === false ? "bad" : "unknown"}" title="${escapeHtml(`${c.label}: ${c.value ?? ""}`)}">`
                + `<span class="now-week-mark" aria-hidden="true"></span><span class="now-week-label">${escapeHtml(c.label)}</span>`
                + `<span class="now-week-value">${escapeHtml(c.value ?? "")}</span>`
                + `<span class="nav-sr-only">${c.ok === true ? "fine" : c.ok === false ? "missed" : "not known yet"}</span></li>`).join("")}</ol></div>`;
        case "choices": {
            const sel = C.chosen(b, form);
            const name = `${cardDomId(item.id)}-b${bi}`;
            return `<fieldset class="now-block choices"><legend class="now-block-label">${escapeHtml(b.label || "Choose")}</legend><div class="now-choices">${(b.options || []).map((o, i) =>
                `<label class="now-choice${i === sel ? " on" : ""}"><input type="radio" name="${name}" data-choice="${bi}" value="${i}"${i === sel ? " checked" : ""}><span${nowRtl(o.label)}>${escapeHtml(o.label)}</span></label>`).join("")}</div></fieldset>`;
        }
        case "checks":
            return `<fieldset class="now-block checks"><legend class="now-block-label">${escapeHtml(b.label || "Choose")}</legend><div class="now-checks">${(b.options || []).map((o, i) =>
                `<label class="now-check"><input type="checkbox" data-check="${bi}" value="${i}"${C.isChecked(b, i, form) ? " checked" : ""}><span${nowRtl(o.label)}>${String(o.label ?? "").split(" · ").map(p => `<bdi>${escapeHtml(p)}</bdi>`).join(" · ")}</span></label>`
                + (o.draft ? `<div class="now-check-more">${o.detail ? `<p class="now-quote" dir="auto">${escapeHtml(o.detail)}</p>` : ""}${window.DanaDraft.html(o.draft)}</div>` : "")).join("")}</div></fieldset>`;
        case "draft":
            return `<div class="now-block draft">${window.DanaDraft.html(b)}</div>`;
        default:
            // A block type this screen does not know yet: its label and any text it carries.
            return b.text ? `<div class="now-block text">${label}<p class="now-text"${nowRtl(b.text)}>${escapeHtml(b.text)}</p></div>` : "";
    }
}

// "Fewer like this" turns a kind of card down; not a question, nor the day's one suggestion for a loose reminder.
const canFewer = (item) => Boolean(item.kind) && !["approval", "job", "someday"].includes(item.kind);

/** The row's "⋯" menu: the actions it has no button for (`shown`: the indexes of those that have; a reply the web
 *  cannot send drawn disabled), then "Fewer like this". */
function cardMenu(item, anchor, shown = []) {
    const C = window.DanaNow;
    const id = item.id;
    const items = [];
    const acts = [...(item.primary && !C.canDo(item.primary) ? [[item.primary, "p"]] : []),
                  ...(item.secondary || []).map((a, i) => [a, String(i)]).filter(([, i]) => !shown.includes(Number(i)))];
    for (const [a, which] of acts) {
        if (!C.canDo(a)) items.push({ label: `${a.label || "Reply"} on phone`, hint: "Phone only", icon: "smartphone", disabled: true });
        else items.push({ label: a.label || a.action, onSelect: () => nowAct(id, which) });
    }
    if (canFewer(item)) {
        if (items.length) items.push(null);
        items.push({ label: "Fewer like this", icon: "minus-circle", onSelect: () => nowFewer(item.kind, true) });
    }
    window.Dana.menu(anchor, items, { label: `More for ${item.title || "this"}` });
}

/** Whether a row has anything for its menu. */
const hasMenu = (item, shown = []) => canFewer(item) || (item.secondary || []).length > shown.length
    || Boolean(item.primary && !window.DanaNow.canDo(item.primary));

/** The visible primary: a quiet pill (an ember fill for an approval), or nothing when the web cannot do it. */
function primaryPill(item, small) {
    const C = window.DanaNow;
    if (!item.primary || !C.canDo(item.primary)) return "";
    const label = C.primaryLabel(item, nowState.forms[item.id]);
    return `<button type="button" class="dn-pill${item.kind === "approval" ? " solid" : ""}${small ? " small" : ""}" data-act="p">${escapeHtml(label)}</button>`;
}

const overflowBtn = (item) => `<button type="button" class="dn-overflow" data-menu aria-haspopup="menu" aria-expanded="false"`
    + ` aria-label="More for ${escapeHtml(item.title || "this")}" title="More"><i data-lucide="more-horizontal" aria-hidden="true"></i></button>`;

/** The row's 40 px leading tile: a notification's app icon over its letter (the letter stays when the icon
 *  fails), else the kind's glyph on its hue's tint. */
function markHtml(item) {
    const icon = window.DanaNow.appIcon(item);
    if (!icon) return `<span class="now-lead" aria-hidden="true"><i data-lucide="${NOW_GLYPHS[item.kind] || "circle-dot"}"></i></span>`;
    const src = icon.src && !nowState.iconsMissing.has(icon.package) ? icon.src : "";
    const shown = src && nowState.iconsShown.has(icon.package);
    return `<span class="now-lead now-icon${shown ? " loaded" : ""}" data-icon="${escapeHtml(icon.package)}" aria-hidden="true">`
        + `<span class="now-icon-letter">${escapeHtml(icon.letter)}</span>`
        + (src ? `<img src="${escapeHtml(src)}" alt="" decoding="async">` : "") + `</span>`;
}

/** An approval answered in place (docs/design.md, "Approval card"; the same card as the conversation's). */
function approvalEl(item, ap) {
    const dom = cardDomId(item.id);
    const el = document.createElement("div");
    el.className = "now-card now-approval";
    el.id = dom;
    el.dataset.id = item.id;
    el.dataset.kind = "approval";
    el.tabIndex = -1;
    const open = ap.open !== null && ap.open !== undefined
        ? `<button type="button" class="btn-text now-approval-open" data-act="${ap.open}">${escapeHtml(ap.openLabel)}</button>`
        : item.primary && item.primary.client ? `<button type="button" class="btn-text now-approval-open" data-act="p">Open the conversation</button>` : "";
    el.innerHTML = window.DanaCards.approvalHtml(ap.view, { id: `${dom}-card`, error: nowState.errors[item.id] || "", extra: open });
    el.querySelector('[data-approve="yes"]')?.setAttribute("data-act", String(ap.yes));
    el.querySelector('[data-approve="no"]')?.setAttribute("data-act", String(ap.no));
    return el;
}

/** Whether a card shows its buttons: what the user last did with it, else only the one open by itself. An approval, the
 *  suggestion for a reminder without a time and a card with an error always do. */
const cardFixed = (item) => window.DanaNow.isApproval(item) || item.kind === "someday";
const cardOpen = (item) => cardFixed(item) || Boolean(nowState.errors[item.id])
    || (nowState.open.has(item.id) ? nowState.open.get(item.id) : item.id === nowState.auto);

function cardEl(item) {
    const C = window.DanaNow;
    const ap = C.approvalOf(item);
    if (ap && window.DanaCards) return approvalEl(item, ap);
    const dom = cardDomId(item.id);
    const blocks = Array.isArray(item.blocks) ? item.blocks : [];
    const open = cardOpen(item);
    // A card with an answer to send comes with its details open, until the user folds them.
    if (C.draftsOf(item).length && !nowState.drafted.has(item.id)) { nowState.drafted.add(item.id); nowState.expanded.add(item.id); }
    const details = nowState.expanded.has(item.id);
    const el = document.createElement("article");
    el.className = "now-card" + (open ? " open" : " folded");
    el.id = dom;
    el.dataset.id = item.id;
    el.dataset.open = String(open);
    if (item.kind) el.dataset.kind = item.kind;
    el.tabIndex = -1;
    el.setAttribute("aria-labelledby", `${dom}-t`);
    el.style.setProperty("--hue", `var(--${C.hueOf(item)})`);
    const title = `<span class="now-title" id="${dom}-t" dir="auto">${escapeHtml(item.title || "")}</span>`;
    const holds = open ? "" : C.holds(nowState.data, item.id);
    const words = holds ? `<span class="now-head-text">${title}<span class="now-qsrc" dir="auto">${escapeHtml(holds)}</span></span>` : title;
    // The head opens and folds the card in place; one that is always whole has plain text.
    const head = cardFixed(item) ? `<h3 class="now-card-head">${markHtml(item)}${title}</h3>`
        : `<h3><button type="button" class="now-card-head" data-toggle aria-expanded="${open}"${open ? ` aria-controls="${dom}-body"` : ""}>${markHtml(item)}${words}`
            + `<i data-lucide="chevron-down" class="now-card-chev" aria-hidden="true"></i></button></h3>`;
    if (!open) { el.innerHTML = head; return el; }
    const err = nowState.errors[item.id];
    const side = C.sideActs(item);
    const sideBtns = side.map(i => `<button type="button" class="btn-text" data-act="${i}">${escapeHtml(item.secondary[i].label || item.secondary[i].action)}</button>`).join("");
    const meta = [item.source ? `<span class="now-src">${nowSource(item.source)}</span>` : "",
                  item.why ? `<span class="now-why" dir="auto">${escapeHtml(item.why)}</span>` : ""].filter(Boolean);
    el.innerHTML = `${head}
        <div class="now-body" id="${dom}-body">
            ${meta.length ? `<p class="now-meta">${meta.join('<span class="now-sep" aria-hidden="true"> · </span>')}</p>` : ""}
            ${blocks.length ? `<div class="now-blocks" id="${dom}-b"${details ? "" : " hidden"}>${blocks.map((b, i) => blockHtml(b, item, i)).join("")}</div>` : ""}
            <p class="now-err" role="alert"${err ? "" : " hidden"}>${escapeHtml(err || "")}</p>
            <div class="now-acts">${primaryPill(item)}${sideBtns}${blocks.length ? `<button type="button" class="btn-text" data-details aria-expanded="${details}" aria-controls="${dom}-b">${details ? "Less" : "Details"}</button>` : ""}${hasMenu(item, side) ? overflowBtn(item) : ""}</div>
        </div>`;
    return el;
}

/** The cards in server order: approvals whole, the others that ask, then what can wait under its fold. An element stays
 *  as it is unless its card (or whether it is open) changed; new ones rise in (except on the first load, where the
 *  whole screen arrives). */
function drawCards(rec, first) {
    const C = window.DanaNow;
    const lists = { approval: nowEl("now-approvals"), row: nowEl("now-list"), rest: nowEl("now-rest") };
    const have = new Map(Object.values(lists).flatMap(l => [...l.children]).map(el => [el.dataset.id, el]));
    const changed = new Set(rec.changed);
    const added = new Set(rec.added);
    const placed = { approval: [], row: [], rest: [] };
    const where = (item) => (C.approvalOf(item) && window.DanaCards ? "approval" : nowState.rest.has(item.id) ? "rest" : "row");
    nowState.auto = C.autoOpen(nowState.auto, nowState.items.filter(i => where(i) === "row"));
    for (const item of nowState.items) {
        let el = have.get(item.id);
        const stale = el && el.dataset.open !== undefined && el.dataset.open !== String(cardOpen(item));
        if (el && (changed.has(item.id) || stale) && window.DanaDraft.typing(el, C.draftsOf(item))) el.dataset.open = "later";   // drawn by a later refresh
        else if (!el || changed.has(item.id) || stale) {
            const old = el;
            el = cardEl(item);
            if (old) { swapCard(old, el); if (!first && changed.has(item.id)) window.Dana.motion.flash(el); }
            else if (!first && added.has(item.id) && !window.Dana.motion.reduced()) {
                const fresh = el;
                fresh.classList.add("dn-new");
                fresh.addEventListener("animationend", () => fresh.classList.remove("dn-new"), { once: true });
            }
        }
        placed[where(item)].push(el);
    }
    for (const [key, list] of Object.entries(lists)) {
        const keep = new Set(placed[key]);
        const at = list.contains(document.activeElement) ? document.activeElement : null;
        for (const el of [...list.children]) if (!keep.has(el)) el.remove();
        let cursor = list.firstChild;
        for (const el of placed[key]) {
            if (el === cursor) cursor = cursor.nextSibling;
            else list.insertBefore(el, cursor);
        }
        if (at && at.isConnected && document.activeElement !== at) at.focus();   // moving an element drops its focus
    }
    paintQueue();
}

/** What shows when: the lists that hold a card, the calm sentence when nothing asks, "N can wait". */
function paintQueue() {
    const C = window.DanaNow;
    for (const id of ["now-approvals", "now-list"]) nowEl(id).hidden = !nowEl(id).children.length;
    const needs = nowState.data ? C.needsOf(nowState.data, new Set([...nowState.pending, ...liveState.gone])) : [];
    const asks = nowState.items.filter(i => !nowState.rest.has(i.id));
    window.Dana.motion.number(nowEl("now-needs-n"), C.needLine(needs.length));
    nowEl("now-needs-n").hidden = !needs.length;
    nowEl("now-needs").hidden = !needs.length && !asks.length;
    placeLive(needs);
    drawKnow(C.knowRow(nowState.data));
    const calm = nowState.data ? C.calmLine([...asks, ...needs]) : "";
    nowEl("now-calm").textContent = calm;
    nowEl("now-calm").hidden = !calm;
    const d = nowState.data || {};
    const shown = nowState.quiet.length;
    const total = Math.max(shown, (Number(d.quiet_total) || 0) - ((d.quiet || []).length - shown));
    const text = C.waitLine(nowState.items.filter(i => nowState.rest.has(i.id)), nowState.quiet, total);
    const open = Boolean(nowState.folds.wait);
    window.Dana.motion.number(nowEl("now-wait-n"), text);
    nowEl("now-wait").hidden = !text;
    nowEl("now-wait-toggle").setAttribute("aria-expanded", String(open));
    nowEl("now-wait-body").hidden = !open;
}

/** The live activities: under the heading while one of them asks, else under what is happening. */
function placeLive(needs) {
    const live = nowEl("now-live");
    const asks = needs.some(n => String(n.key).startsWith("live:"));
    if (asks === (live.parentElement.id === "now-needs")) return;
    if (live.contains(document.activeElement)) return;   // moving it would drop the focus: at the next refresh
    if (asks) nowEl("now-needs-n").after(live); else nowEl("day-happening").after(live);
}

/** What Dana told quietly since the user last looked: one row, gone once opened. */
function drawKnow(row) {
    const el = nowEl("now-know");
    el.hidden = !row;
    const key = JSON.stringify(row);
    if (el.dataset.key === key) return;
    el.dataset.key = key;
    if (!row) { el.innerHTML = ""; return; }
    el.innerHTML = `<button type="button" class="dn-item now-know-row">
        <span class="dn-item-lead round" aria-hidden="true"><i data-lucide="info"></i></span>
        <span class="dn-item-text"><span class="dn-item-title">${escapeHtml(row.title)}</span><span class="dn-item-sub" dir="auto">${escapeHtml(row.sub)}</span></span></button>`;
    el.querySelector("button").addEventListener("click", async () => {
        openPath(row.open);
        await nowRequest("POST", "/api/shade/seen", { ids: row.ids });
        refreshNow();
    });
    refreshIcons();
}

/** Opens a path inside Dana ("/loops", "/chat/main"). */
function openPath(path) {
    const to = window.DanaLive ? window.DanaLive.openTarget(path) : null;
    if (!to) return;
    if (to.type === "url") window.open(to.url, "_blank", "noopener");
    else openScreen(to.id, to.arg);
}

/** Puts `fresh` in the place of the card `old`; the focus stays on the same control. */
function swapCard(old, fresh) {
    const at = old.contains(document.activeElement) ? document.activeElement : null;
    const draft = window.DanaDraft.spot(at);
    old.replaceWith(fresh);
    if (!at || (draft && window.DanaDraft.focus(draft))) return;
    const sel = at.dataset.act ? `[data-act="${at.dataset.act}"]` : ["data-menu", "data-toggle", "data-details"].filter(a => at.hasAttribute(a)).map(a => `[${a}]`)[0]
        || (at.name && at.value !== undefined ? `[name="${CSS.escape(at.name)}"][value="${CSS.escape(at.value)}"]` : "");
    refreshIcons();
    ((sel && fresh.querySelector(sel)) || fresh).focus();
}

function redrawCard(id) {
    const item = NOW_LISTS.flatMap(k => nowState[k]).find(i => i.id === id);
    const old = nowEl(cardDomId(id));
    if (!item || !old) return null;
    const fresh = cardEl(item);
    swapCard(old, fresh);
    refreshIcons();
    return fresh;
}

/** Opens a folded card in place, whole; or folds it back to its line. */
function toggleOpen(id, open) {
    nowState.open.set(id, open);
    if (open) nowState.expanded.add(id); else nowState.expanded.delete(id);
    delete nowState.errors[id];
    redrawCard(id);
}

/** Shows or hides a card's details (its blocks). */
function toggleCard(id, open) {
    const want = open === undefined ? !nowState.expanded.has(id) : open;
    if (want) nowState.expanded.add(id); else nowState.expanded.delete(id);
    const item = NOW_LISTS.flatMap(k => nowState[k]).find(i => i.id === id);
    if (item && !cardFixed(item)) nowState.open.set(id, true);
    const el = redrawCard(id);
    const blocks = el && el.querySelector(".now-blocks:not([hidden])");
    if (blocks && !window.Dana.motion.reduced()) blocks.classList.add("dn-new");
}

// ── Acting ─────────────────────────────────────────────────────────────

// The lists a card can be in: the queue, the quiet suggestions, the suggestion for a reminder without a time.
const NOW_LISTS = ["items", "quiet", "someday"];

let nowToastTimer = null;
function nowToast(text, undoId) {
    const el = nowEl("now-toast");
    if (!el) return;
    el.innerHTML = `<span${nowRtl(text)}>${escapeHtml(text)}</span>` + (undoId ? `<button type="button" data-undo="${escapeHtml(undoId)}">Undo</button>` : "");
    el.classList.remove("hidden");
    clearTimeout(nowToastTimer);
    nowToastTimer = setTimeout(() => el.classList.add("hidden"), undoId ? 8000 : 4000);
}

async function nowUndo(undoId) {
    nowEl("now-toast")?.classList.add("hidden");
    const r = await nowRequest("POST", `/api/undo/${encodeURIComponent(undoId)}`);
    if (r.status === 200) nowToast((r.body && r.body.message) || "Undone");
    else nowToast(r.status === 404 ? "Too late to undo" : (r.body && r.body.error) || "Couldn't undo");
    refreshNow();
}

/** Opens what a client action points at (DanaNow.clientTarget). */
async function nowClient(item, action) {
    const t = window.DanaNow.clientTarget(item, action, { expanded: nowState.expanded.has(item.id), opens: panelOpening });
    if (t.type === "expand") { toggleCard(item.id); return; }
    if (t.type === "session") { window.danaOpenSession(t.id); return; }
    if (t.type === "screen" || t.type === "page") { openScreen(t.id, t.arg ?? null); return; }
    if (t.type === "connect") { window.DanaAddons?.openAddon(t.addon); return; }
    if (t.type === "url") { window.open(t.url, "_blank", "noopener"); return; }
    if (t.type === "path") {
        openPath(t.path);
        await nowRequest("POST", "/api/now/act", { id: item.id, action: "done" });
        refreshNow();
        return;
    }
    if (t.type === "context") openContext(t.kind, t.id);
}

/** The chat about a thing (a charge, a saving): made on the server, opened here. */
async function openContext(kind, id) {
    const r = await nowRequest("POST", "/api/chat/context", { kind, id });
    if (r.status === 200 && r.body && r.body.session_id) window.danaOpenSession(r.body.session_id);
    else nowToast((r.body && (r.body.message || r.body.error)) || "Couldn't open the chat");
}

/** The card `el` as it is now (it may have been drawn again since), or null. */
const focusNext = (el) => (!el ? null : el.isConnected ? el : el.id ? nowEl(el.id) : null);

/** Carry out action `which` ("p" or a secondary's index) of card `id`. `read`: it is the approval card's yes, which acts
 *  only once its whole text shows (DanaCards.approvalHtml), so the request says so (server/docs/connector.md). */
async function nowAct(id, which, read) {
    const C = window.DanaNow;
    const list = NOW_LISTS.find(k => nowState[k].some(i => i.id === id));   // the list the card is in
    const item = list && nowState[list].find(i => i.id === id);
    if (!item || nowState.pending.has(id)) return;
    const action = which === "p" ? item.primary : (item.secondary || [])[Number(which)];
    if (!action) return;
    if (action.client) { nowClient(item, action); return; }
    const body = C.actBody(item, action, nowState.forms[id], which === "p", read);
    nowState.pending.add(id);
    delete nowState.errors[id];
    const el = list === "quiet" ? document.querySelector(`.now-qrow[data-id="${CSS.escape(id)}"]`) : nowEl(cardDomId(id));
    // Keep the keyboard on the list: the next card (or the one before) takes focus once this one is gone.
    const hadFocus = el && el.contains(document.activeElement);
    const neighbour = el && (el.nextElementSibling || el.previousElementSibling);
    const held = C.heldRequest(item, action, read);   // a connected app's call: answered on its own route
    const request = held ? nowRequest("POST", held.path, held.body) : nowRequest("POST", "/api/now/act", body);
    await window.Dana.motion.complete(el);
    const out = C.removeItem(nowState[list], id);
    nowState[list] = out.items;
    el?.remove();
    // The next card that asks opens by itself.
    if (list === "items") drawCards({ items: nowState.items, added: [], changed: [], removed: [id] }, false);
    else if (list === "someday") drawSomeday();
    else { nowEl("now-quiet-list").dayHtml = null; paintQueue(); }
    refreshIcons();
    if (hadFocus) (focusNext(neighbour) || nowEl("now-greet"))?.focus?.();
    const r = await request;
    nowState.pending.delete(id);
    const answered = held ? C.heldOutcome(r.status, r.body) : null;
    if (answered ? answered.ok : (r.status === 200 && r.body && r.body.ok !== false)) {
        if (answered) nowToast(answered.message);
        else nowToast(r.body.message || C.chosenMessage(item, nowState.forms[id]) || "Done", r.body.undo_id || null);
        refreshNow();
        return;
    }
    // The card comes back with the message.
    const msg = answered ? answered.message : (r.body && (r.body.error || r.body.message))
        || (r.status ? `Couldn't do that (${r.status})` : "No connection: nothing changed");
    nowState[list] = C.restoreItem(nowState[list], item, out.index);
    if (list === "quiet") {
        drawQuiet();
        nowToast(msg);
    } else {
        nowState.errors[id] = msg;
        if (list === "someday") drawSomeday();
        else drawCards({ items: nowState.items, added: [], changed: [id], removed: [] }, true);
        window.Dana.motion.flash(nowEl(cardDomId(id)));
    }
    refreshIcons();
    if (r.status === 404 || r.status === 409) refreshNow();   // the card's object is gone or already handled
}

/** A prepared answer was sent, or its question changed (static/app-draft.js): Now is read again. */
document.addEventListener("dana:draft", (e) => {
    if (activeTab !== "now") return;
    if (e.detail.message) nowToast(e.detail.message);
    refreshNow();
});

async function nowDismissAllQuiet() {
    const rows = [...document.querySelectorAll(".now-qrow")];
    const ids = nowState.quiet.map(q => q.id);
    ids.forEach(id => nowState.pending.add(id));
    const request = nowRequest("POST", "/api/now/act", { id: "quiet:all", action: "dismiss" });
    await Promise.all(rows.map(r => window.Dana.motion.complete(r)));
    const before = nowState.quiet;
    nowState.quiet = [];
    drawQuiet();
    const r = await request;
    ids.forEach(id => nowState.pending.delete(id));
    if (r.status === 200 && r.body && r.body.ok !== false) {
        nowToast(r.body.message || "Dismissed", r.body.undo_id || null);
    } else {
        nowState.quiet = before;
        drawQuiet();
        nowToast((r.body && r.body.error) || "Couldn't dismiss them");
    }
    refreshNow();
}

// ── Hidden cards (Settings): cards hidden from the day and kinds turned down, each with the way back ──

async function loadHidden() {
    const r = await nowRequest("GET", "/api/now/hidden");
    nowState.hidden = r.status === 200 && r.body ? r.body : { items: [], fewer: [], failed: true };
    drawHidden();
}

/** "Hidden for good", "Until 18:00" (today), "Until 2026-12-06 08:00". */
function hiddenWhen(h) {
    if (!h.until) return "Hidden for good";
    const day = h.until.slice(0, 10), time = h.until.slice(11, 16);
    return `Until ${day === String(nowState.data?.now || "").slice(0, 10) ? time : `${day} ${time}`}`;
}

/** A compact row (a quiet suggestion, a hidden card): the kind's glyph, the title, one line, the trailing actions. */
function qrowHtml(attrs, item, title, sub, acts) {
    const hue = window.DanaNow.hueOf(item || {});
    return `<div class="now-qrow" ${attrs} style="--hue: var(--${hue})">`
        + `<span class="now-lead small" aria-hidden="true"><i data-lucide="${NOW_GLYPHS[(item || {}).kind] || "circle-dot"}"></i></span>`
        + `<div class="now-qtext"><span class="now-qtitle" dir="auto">${title}</span>`
        + (sub ? `<span class="now-qsrc">${sub}</span>` : "") + `</div>`
        + `<div class="now-acts">${acts}</div></div>`;
}

function drawHidden() {
    const list = nowEl("hidden-list");
    const h = nowState.hidden;
    if (!list) return;
    const note = !h ? "Loading…" : h.failed ? "Couldn't read what is hidden."
        : !(h.items || []).length && !(h.fewer || []).length ? "Nothing is hidden." : "";
    if (note) { list.innerHTML = `<p class="now-fold-note">${note}</p>`; return; }
    list.innerHTML = (h.fewer || []).map(f => qrowHtml(`data-fewer="${escapeHtml(f.kind)}"`, { kind: f.kind },
            `Fewer ${escapeHtml(String(f.label || f.kind).toLowerCase())}`, "One at a time on your day",
            `<button type="button" class="dn-pill small" data-fewer-off>Show all</button>`)).join("")
        + (h.items || []).map(i => qrowHtml(`data-hidden="${escapeHtml(i.id)}"`, i, escapeHtml(i.title),
            `${i.source ? `${nowSource(i.source)} · ` : ""}${escapeHtml(hiddenWhen(i))}`,
            `<button type="button" class="dn-pill small" data-restore>Bring back</button>`)).join("");
    refreshIcons();
}

async function nowRestore(id) {
    const r = await nowRequest("POST", "/api/now/hidden/restore", { id });
    showAppToast((r.body && (r.body.message || r.body.error)) || (r.status === 200 ? "Back on your day" : "Couldn't bring it back"));
    loadHidden();
}

async function nowFewer(kind, on) {
    const r = await nowRequest("POST", "/api/now/fewer", { kind, on });
    const said = (r.body && (r.body.message || r.body.error)) || "Couldn't change that";
    if (activeTab !== "now") { showAppToast(said); loadHidden(); return; }
    nowToast(said, r.body && r.body.undo_id || null);
    refreshNow();
}

nowEl("hidden-list")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-restore], [data-fewer-off]");
    if (!btn) return;
    btn.disabled = true;
    if (btn.hasAttribute("data-restore")) nowRestore(btn.closest("[data-hidden]").dataset.hidden);
    else nowFewer(btn.closest("[data-fewer]").dataset.fewer, false);
});

// ── The quiet suggestions, under "N can wait" ──────────────────────────

function drawQuiet() {
    nowFill(nowEl("now-quiet-list"), nowState.quiet.map(q => qrowHtml(`data-id="${escapeHtml(q.id)}" data-k="${escapeHtml(q.id)}"`, q, escapeHtml(q.title || ""),
        q.source ? nowSource(q.source) : "", `${primaryPill(q, true)}${hasMenu(q) ? overflowBtn(q) : ""}`)).join(""));
    const all = nowEl("now-quiet-all");
    all.hidden = nowState.quiet.length < 2;
    all.textContent = "Dismiss all suggestions";
    paintQueue();
}

// ── Home: the pinned Home Assistant controls (docs/design.md, "Home controls"; docs/access.md) ─────

const homeState = {
    overrides: {},       // entity id → the tile as the tap made it, until Home Assistant answers
    busy: new Set(),     // entity ids waiting for Home Assistant
    failed: {},          // entity id → the sentence of a toggle that failed (the tile says so)
};
const HOME_PIN_DOMAINS = "light,switch,fan,cover,climate,media_player,input_boolean,lock,vacuum,automation";

function homeRaw() {
    const home = nowState.data && nowState.data.home;
    return home && Array.isArray(home.pinned) ? home : null;
}

function drawHome() {
    const C = window.DanaNow;
    const sec = nowEl("now-home");
    const raw = homeRaw();
    if (!raw) { sec.hidden = true; return; }
    const v = C.homeView({ ...raw, pinned: raw.pinned.map(t => homeState.overrides[t.entity_id] || t) });
    sec.hidden = !v.show;
    const note = nowEl("now-home-note");
    const noteText = !v.reachable && v.tiles.length ? "Home Assistant didn't answer. These are the last states Dana read." : "";
    note.textContent = noteText;
    note.hidden = !noteText;
    note.classList.toggle("warn", !v.reachable && v.tiles.length > 0);
    const html = v.tiles.map(t => {
        const failed = homeState.failed[t.id];
        const busy = homeState.busy.has(t.id);
        const cls = `now-tile${t.on ? " on" : ""}${t.disabled ? " disabled" : ""}${busy ? " busy" : ""}${failed ? " failed" : ""}`;
        const inner = `<span class="now-tile-icon"><i data-lucide="${escapeHtml(t.icon)}" aria-hidden="true"></i></span>`
            + `<span class="now-tile-text"><span class="now-tile-name" dir="auto">${escapeHtml(t.name)}</span>`
            + `<span class="now-tile-state">${escapeHtml(failed ? "Couldn't switch" : t.state)}</span></span>`;
        return t.canToggle
            ? `<button type="button" class="${cls}" data-tile="${escapeHtml(t.id)}" data-k="${escapeHtml(t.id)}" aria-pressed="${t.on}"${t.disabled ? " disabled" : ""}`
                + ` title="${escapeHtml(failed || (t.on ? "Tap to turn off" : "Tap to turn on"))}">${inner}</button>`
            : `<div class="${cls} static" role="group" aria-label="${escapeHtml(`${t.name}: ${t.state}`)}">${inner}</div>`;
    }).join("") + `<button type="button" class="now-tile edit" id="now-home-edit" data-k="edit" aria-label="Edit home controls"><span class="now-tile-icon"><i data-lucide="${v.tiles.length ? "sliders-horizontal" : "plus"}" aria-hidden="true"></i></span>`
        + `<span class="now-tile-text"><span class="now-tile-name">${v.tiles.length ? "Edit" : "Add controls"}</span></span></button>`;
    nowFill(nowEl("now-tiles"), html);
}

/** A tap: the tile flips at once, Home Assistant is asked, the answer settles it (a receipt) or puts it back
 *  (the tile and a snackbar say it failed). */
async function homeToggle(id) {
    const C = window.DanaNow;
    const raw = homeRaw();
    const tile = raw && raw.pinned.find(t => t.entity_id === id);
    if (!tile || homeState.busy.has(id)) return;
    homeState.busy.add(id);
    delete homeState.failed[id];
    homeState.overrides[id] = C.toggled(tile);
    drawHome();
    refreshIcons();
    const r = await nowRequest("POST", "/api/ha/pinned/toggle", { entity_id: id });
    homeState.busy.delete(id);
    delete homeState.overrides[id];
    const now = homeRaw();
    if (r.status === 200 && r.body && r.body.tile) {
        if (now) now.pinned = now.pinned.map(t => (t.entity_id === id ? r.body.tile : t));
        nowToast(C.toggleReceipt(r.body.tile));
    } else {
        const why = (r.body && (r.body.detail || r.body.message)) || (r.status ? "Home Assistant didn't answer." : "No connection: nothing changed.");
        homeState.failed[id] = `Couldn't switch ${tile.name || id}: ${why}`;
        nowToast(homeState.failed[id]);
    }
    drawHome();
    refreshIcons();
    if (homeState.failed[id]) window.Dana.motion.flash(document.querySelector(`.now-tile[data-tile="${CSS.escape(id)}"]`));
}

/** Edit: a sheet with a checklist of Home Assistant's entities, the pinned ones first in their order. */
async function homeEdit(opener) {
    const C = window.DanaNow;
    const raw = homeRaw();
    if (!raw) return;
    const overlay = document.createElement("div");
    overlay.className = "modal-overlay open now-pin-sheet";
    overlay.innerHTML = `<div class="modal-sheet" role="dialog" aria-modal="true" aria-labelledby="now-pin-h">
        <div class="modal-header"><h2 class="modal-title" id="now-pin-h">Home controls</h2></div>
        <div class="modal-body"><p class="dn-support">Pick the controls your day shows, in this order.</p>
            <div class="dn-group now-pin-list" id="now-pin-list"><p class="now-fold-note">Loading…</p></div>
            <p class="now-pin-err" role="alert" hidden></p></div>
        <div class="modal-footer"><button type="button" class="btn-text now-pin-reset" data-pin="reset">Use the defaults</button>
            <button type="button" class="btn-text" data-pin="cancel">Cancel</button>
            <button type="button" class="btn-primary" data-pin="save">Save</button></div></div>`;
    document.body.appendChild(overlay);
    const close = () => { overlay.remove(); document.removeEventListener("keydown", onKey, true); opener?.focus?.(); };
    const onKey = (e) => { if (e.key === "Escape") { e.preventDefault(); close(); } };
    document.addEventListener("keydown", onKey, true);
    overlay.querySelector('[data-pin="cancel"]').focus();
    const list = overlay.querySelector("#now-pin-list");
    const err = overlay.querySelector(".now-pin-err");
    const r = await nowRequest("GET", `/api/ha/states?domains=${HOME_PIN_DOMAINS}`);
    const entities = r.status === 200 && Array.isArray(r.body) ? r.body : [];
    if (r.status !== 200) { err.textContent = "Home Assistant didn't answer: only the pinned controls are listed."; err.hidden = false; }
    const rows = C.pinChoices(entities, raw.pinned);
    list.innerHTML = rows.length ? rows.map(c => `<label class="now-pin-row"><input type="checkbox" value="${escapeHtml(c.entity_id)}"${c.checked ? " checked" : ""}>`
        + `<span class="now-lead small" aria-hidden="true"><i data-lucide="${C.DOMAIN_ICONS[c.domain] || "circle-dot"}"></i></span>`
        + `<span class="now-pin-text"><span class="now-pin-name" dir="auto">${escapeHtml(c.name)}</span><span class="now-pin-id">${escapeHtml(c.entity_id)}</span></span></label>`).join("")
        : `<p class="now-fold-note">Home Assistant has no controls Dana can show yet.</p>`;
    refreshIcons();
    const save = async (ids) => {
        overlay.querySelectorAll("button").forEach(b => { b.disabled = true; });
        const res = await nowRequest("PUT", "/api/ha/pinned", { entity_ids: ids });
        if (res.status === 200 && res.body && Array.isArray(res.body.pinned)) {
            if (nowState.data) nowState.data.home = res.body;
            drawHome();
            refreshIcons();
            close();
            nowToast(ids === null ? "Home controls back to the defaults" : "Home controls saved");
            return;
        }
        overlay.querySelectorAll("button").forEach(b => { b.disabled = false; });
        err.textContent = (res.body && (res.body.error || res.body.message)) || "Couldn't save the controls.";
        err.hidden = false;
    };
    overlay.addEventListener("click", (e) => {
        if (e.target === overlay) { close(); return; }
        const b = e.target.closest("[data-pin]");
        if (!b) return;
        if (b.dataset.pin === "cancel") close();
        else if (b.dataset.pin === "reset") save(null);
        else save([...list.querySelectorAll("input:checked")].map(i => i.value));
    });
}

/** Opens the menu of the row `holder` (a card or a quiet suggestion) under its "⋯" button. */
function openRowMenu(holder, anchor) {
    const id = holder.dataset.id;
    const item = NOW_LISTS.flatMap(k => nowState[k]).find(i => i.id === id);
    if (item) cardMenu(item, anchor, holder.classList.contains("now-card") ? window.DanaNow.sideActs(item) : []);
}

/** Opens or folds Earlier, "N can wait" or Tomorrow (kept through refreshes while the app is open). */
function toggleFold(name) {
    const was = document.querySelector(`#now-root [data-fold="${name}"]`)?.getAttribute("aria-expanded") === "true";
    nowState.folds[name] = !was;
    if (name === "earlier") drawEarlier(); else if (name === "tomorrow") drawTomorrow(); else paintQueue();
    refreshIcons();
}

// ── Events ─────────────────────────────────────────────────────────────

(() => {
    const panel = nowEl("panel-now");
    if (!panel) return;
    panel.addEventListener("click", (e) => {
        const t = e.target;
        if (t.closest("[data-now-retry]")) { refreshNow(); return; }
        if (t.closest("#now-refresh")) { refreshNow(); return; }
        const undo = t.closest("[data-undo]");
        if (undo) { nowUndo(undo.dataset.undo); return; }
        const act = t.closest("[data-act]");
        const holder = t.closest("[data-id]");
        if (act && holder && !act.disabled) { nowAct(holder.dataset.id, act.dataset.act, act.matches('.dn-approval [data-approve="yes"]')); return; }
        const menuBtn = t.closest("[data-menu]");
        if (menuBtn && holder) { openRowMenu(holder, menuBtn); return; }
        const day = t.closest("[data-day-page]");
        if (day) { openScreen(day.dataset.dayPage, day.dataset.dayArg || null); return; }
        const tile = t.closest("[data-tile]");
        if (tile && !tile.disabled) { homeToggle(tile.dataset.tile); return; }
        const edit = t.closest("#now-home-edit");
        if (edit) { homeEdit(edit); return; }
        if (t.closest("#now-quiet-all")) { nowDismissAllQuiet(); return; }
        const fold = t.closest("[data-fold]");
        if (fold) { toggleFold(fold.dataset.fold); return; }
        const toggle = t.closest("[data-toggle]");
        if (toggle && holder) { toggleOpen(holder.dataset.id, toggle.getAttribute("aria-expanded") !== "true"); return; }
        if (t.closest("[data-details]") && holder) { toggleCard(holder.dataset.id); return; }
        const entry = t.closest("[data-entry]");
        if (entry) {
            const x = nowState.line.earlier.entries[Number(entry.dataset.entry)];
            earlierUndo(x, entry, entry.dataset.answer ? x.answers[Number(entry.dataset.answer)] : x.act);
            return;
        }
        const path = t.closest("[data-path]");
        if (path) {
            openPath(path.dataset.path);
            return;
        }
        const ref = t.closest("[data-ref-type]");
        if (ref) openRef({ type: ref.dataset.refType, id: ref.dataset.refId });
    });
    // An app icon loaded or failed (neither event bubbles: caught on the way down).
    panel.addEventListener("load", (e) => {
        const mark = e.target.tagName === "IMG" && e.target.closest(".now-icon");
        if (!mark) return;
        nowState.iconsShown.add(mark.dataset.icon);
        mark.classList.add("loaded");
    }, true);
    panel.addEventListener("error", (e) => {
        const mark = e.target.tagName === "IMG" && e.target.closest(".now-icon");
        if (!mark) return;
        nowState.iconsMissing.add(mark.dataset.icon);
        nowState.iconsShown.delete(mark.dataset.icon);
        mark.classList.remove("loaded");
        e.target.remove();
    }, true);
    panel.addEventListener("change", (e) => {
        const input = e.target;
        const card = input.closest(".now-card");
        if (!card) return;
        const id = card.dataset.id;
        const item = [...nowState.items, ...nowState.someday].find(i => i.id === id);
        if (!item) return;
        const form = nowState.forms[id] || (nowState.forms[id] = { choices: {}, checks: {} });
        if (input.dataset.choice !== undefined) {
            const b = item.blocks[Number(input.dataset.choice)];
            form.choices[b.key] = Number(input.value);
            card.querySelectorAll(`[data-choice="${input.dataset.choice}"]`).forEach(r => r.closest(".now-choice")?.classList.toggle("on", r.checked));
            const p = card.querySelector('[data-act="p"]');
            if (p) p.textContent = window.DanaNow.primaryLabel(item, form);
        } else if (input.dataset.check !== undefined) {
            const b = item.blocks[Number(input.dataset.check)];
            form.checks[b.key] = [...card.querySelectorAll(`[data-check="${input.dataset.check}"]`)].filter(c => c.checked).map(c => Number(c.value));
        }
    });
})();

// The keyboard: j / k between cards (the arrows too, on a card), Enter = open a folded card, else its primary (else its
// menu), m = the menu, e = the details.
document.addEventListener("keydown", (e) => {
    if (activeTab !== "now" || e.altKey || e.ctrlKey || e.metaKey) return;
    const t = e.target;
    if (t && (/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || t.isContentEditable)) return;
    if (document.querySelector("#nav-more:not([hidden])")) return;
    const cards = [...document.querySelectorAll("#now-list .now-card, #now-wait-body:not([hidden]) #now-rest .now-card")];
    const current = t && t.closest ? t.closest(".now-card") : null;
    const onCard = current && t === current;
    const index = current ? cards.indexOf(current) : -1;
    const down = e.key === "j" || (onCard && e.key === "ArrowDown");
    const up = e.key === "k" || (onCard && e.key === "ArrowUp");
    if (down || up) {
        const i = window.DanaNow.step(index, down ? 1 : -1, cards.length);
        if (i >= 0) { e.preventDefault(); cards[i].focus(); cards[i].scrollIntoView({ block: "nearest" }); }
        return;
    }
    if (!current) return;
    if (e.key === "e") { e.preventDefault(); toggleCard(current.dataset.id); return; }
    const menuBtn = current.querySelector("[data-menu]");
    if (e.key === "m" && menuBtn) { e.preventDefault(); openRowMenu(current, menuBtn); return; }
    if (e.key === "Enter" && onCard) {
        e.preventDefault();
        const p = current.querySelector('[data-act="p"]:not(:disabled)');
        if (current.classList.contains("folded")) { toggleOpen(current.dataset.id, true); nowEl(cardDomId(current.dataset.id))?.focus(); }
        else if (p) p.click(); else if (menuBtn) openRowMenu(current, menuBtn); else toggleCard(current.dataset.id);
    }
});
