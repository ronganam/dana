/* The web app — the Now screen (static/app.js says how the app's scripts fit together).
 *
 * The screen the app opens on, from GET /api/now (server/docs/now.md; a core composer, so the shell names it),
 * in a fixed order so position carries meaning (docs/design.md; the phone's Now): the place header (a greeting,
 * the date, the server's lede as one plain line), **Needs you** (approvals answered in place: the question
 * naming the target, the exact words, the filled yes and the text no; a connected app's held calls among them,
 * saying which app asks and answered on POST /api/connector/held/{id}; then the other cards as joined rows: a
 * 40 px leading tile, the title, one supporting line, the one visible primary and every other action in the
 * row's "⋯" menu, details folded, acted on optimistically with Undo), **Dana is on it** (the active jobs from
 * GET /api/jobs, read with Now when the user has the page that opens jobs: title, state line, the server's chip;
 * a tap opens the job), **Home** (the pinned Home Assistant controls as tiles: a tap toggles at once with a
 * receipt; Edit picks them), **Going on** (live activities, static/app-live.js), **Today** (what is left today as a timeline), **Can wait**, the folded "Dana needs
 * setup · N" row, the notifications line and Hidden. Nothing needs you: one plain sentence. Refreshed when it
 * opens, when the window comes back, and every minute while it is on screen (never in the background); a
 * refresh keeps the cards on screen as they are and only new ones rise in. "Hidden" lists the cards hidden
 * from Now and the kinds turned down with "Fewer like this" (GET /api/now/hidden, read when it opens), each
 * with the way back. Keyboard: j / k (or the arrows on a card) between cards, Enter = its primary action
 * (else its menu), e = details, m = the menu. The pure part is DanaNow (static/app-now-core.js); the approval
 * card is DanaCards' (static/app-cards-core.js). server/docs/web-design.md, "Now".
 */

// ══════════════════════════════════════════════════════════════════════
// NOW
// ══════════════════════════════════════════════════════════════════════

const NOW_REFRESH_MS = 60000;

const nowState = {
    data: null,            // the last payload that answered
    fetchedAt: 0,          // when it was fetched (ms): the day strip's clock runs on from its `now`
    lastOk: 0,
    failed: false,         // the last refresh failed: the "Updated … ago" note shows
    items: [],             // the needs-you cards on screen (the payload's, without the ones being acted on)
    quiet: [],
    setup: [],             // Dana's own failing self-checks (`setup`, docs/now.md): one folded row after the queue
    pending: new Set(),    // ids being acted on: kept off screen until the server answers
    expanded: new Set(),   // cards with their blocks open
    forms: {},             // id → {choices: {key: index}, checks: {key: [index]}}
    errors: {},            // id → the message of a failed action, shown on the card
    iconsShown: new Set(), // app packages whose icon loaded (redrawn cards show it at once)
    iconsMissing: new Set(), // app packages with no icon on the server (not asked again until a reload)
    quietOpen: false,
    setupOpen: false,
    hiddenOpen: false,
    hidden: null,          // GET /api/now/hidden while "Hidden" is open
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
    if (nowState.drawn && nowEl("now-jobs")) { drawJobs(); refreshIcons(); }
}

function nowSkeleton() {
    const root = nowEl("now-root");
    if (!root || nowState.data || root.dataset.state === "skeleton") return;
    root.dataset.state = "skeleton";
    root.innerHTML = `<div class="now-skel" aria-hidden="true"><div class="now-skel-line short dn-shimmer"></div>
        <div class="now-skel-line wide dn-shimmer"></div><div class="now-skel-card dn-shimmer"></div>
        <div class="now-skel-card dn-shimmer"></div></div><p class="nav-sr-only" role="status">Loading Now</p>`;
}

function nowFailedFirst() {
    const root = nowEl("now-root");
    if (!root) return;
    root.dataset.state = "error";
    root.innerHTML = `<div class="now-offline"><p class="now-title-place">Now couldn't be loaded.</p>
        <p class="dn-support">Check the connection; Dana keeps trying while this screen is open.</p>
        <button type="button" class="btn-secondary" data-now-retry>Try again</button></div>`;
}

/** The screen's frame, drawn once; each refresh fills its parts, in the fixed order of docs/design.md. */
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
        <div class="dn-group now-brief" id="now-brief" hidden></div>
        <p class="now-calm" id="now-calm" hidden></p>
        <section class="dn-section now-needs" id="now-needs" aria-labelledby="now-needs-h" hidden>
            <div class="dn-section-head"><h2 class="dn-section-title" id="now-needs-h">Needs you</h2><span class="dn-section-meta warm" id="now-count"></span></div>
            <div class="now-approvals" id="now-approvals"></div>
            <div class="dn-group now-list" id="now-list"></div>
        </section>
        <section class="dn-section now-jobs" id="now-jobs" aria-labelledby="now-jobs-h" hidden></section>
        <section class="dn-section now-home" id="now-home" aria-labelledby="now-home-h" hidden>
            <div class="dn-section-head"><h2 class="dn-section-title" id="now-home-h">Home</h2>
                <button type="button" class="btn-text now-home-edit" id="now-home-edit" aria-label="Edit home controls">Edit</button></div>
            <p class="now-home-note" id="now-home-note" hidden></p>
            <div class="now-tiles" id="now-tiles"></div>
        </section>
        <section class="dn-section now-live" id="now-live" aria-labelledby="now-live-h" hidden></section>
        <section class="dn-section now-next" id="now-day" aria-labelledby="now-next-h" hidden></section>
        <section class="dn-section now-quiet" id="now-quiet" hidden>
            <div class="dn-section-head now-quiet-head">
                <button type="button" class="now-quiet-toggle" id="now-quiet-toggle" aria-expanded="false" aria-controls="now-quiet-list">
                    <span>Can wait</span><span class="dn-section-meta" id="now-quiet-n"></span><i data-lucide="chevron-down" aria-hidden="true"></i>
                </button>
                <button type="button" class="btn-text" id="now-quiet-all" hidden>Dismiss all</button>
            </div>
            <div class="dn-group now-quiet-list" id="now-quiet-list" hidden></div>
        </section>
        <div class="dn-group now-folds">
            <section class="now-fold now-setup" id="now-setup" hidden>
                <button type="button" class="now-fold-row" id="now-setup-toggle" aria-expanded="false" aria-controls="now-setup-list">
                    <span class="now-lead" aria-hidden="true"><i data-lucide="wrench"></i></span>
                    <span class="now-fold-text"><span class="now-fold-title">Dana needs setup<span class="now-fold-n" id="now-setup-n"></span></span>
                    <span class="now-fold-sub">What Dana can't do yet without you</span></span>
                    <i data-lucide="chevron-down" class="now-fold-chev" aria-hidden="true"></i>
                </button>
                <div class="now-fold-list" id="now-setup-list" hidden></div>
            </section>
            <button type="button" class="now-fold-row now-notifs" id="now-notifs" hidden>
                <span class="now-lead" aria-hidden="true"><i data-lucide="bell"></i></span>
                <span class="now-fold-text"><span class="now-fold-title">Notifications</span><span class="now-fold-sub" id="now-notifs-text"></span></span>
                <i data-lucide="chevron-right" class="now-fold-chev" aria-hidden="true"></i>
            </button>
            <section class="now-fold now-hidden" id="now-hidden">
                <button type="button" class="now-fold-row" id="now-hidden-toggle" aria-expanded="false" aria-controls="now-hidden-list">
                    <span class="now-lead" aria-hidden="true"><i data-lucide="eye-off"></i></span>
                    <span class="now-fold-text"><span class="now-fold-title">Hidden<span class="now-fold-n" id="now-hidden-n"></span></span>
                    <span class="now-fold-sub">Cards you hid or turned down, with the way back</span></span>
                    <i data-lucide="chevron-down" class="now-fold-chev" aria-hidden="true"></i>
                </button>
                <div class="now-fold-list" id="now-hidden-list" hidden></div>
            </section>
        </div>`;
    return root;
}

function drawNow() {
    const C = window.DanaNow;
    const d = nowState.data;
    const first = !nowState.drawn;
    const root = nowFrame();
    if (first) { window.Dana.motion.arrive(root); liveDraw(); }   // Going on (static/app-live.js)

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

    const rec = C.reconcile(nowState.items, C.needsItems(d), nowState.pending);
    nowState.items = rec.items;
    for (const id of rec.removed) { nowState.expanded.delete(id); delete nowState.forms[id]; delete nowState.errors[id]; }
    drawCards(rec, first);
    drawJobs();
    drawHome();
    nowState.quiet = (d.quiet || []).filter(q => !nowState.pending.has(q.id));
    drawQuiet();
    nowState.setup = (Array.isArray(d.setup) ? d.setup : []).filter(q => !nowState.pending.has(q.id));
    drawSetup();
    drawDay();
    drawNotifs();
    nowState.drawn = true;
    refreshIcons();
}

// ── Dana is on it: the active jobs (server/docs/jobs.md, "Now") ─────────

function drawJobs() {
    const el = nowEl("now-jobs");
    if (!el) return;
    const v = nowState.jobs && nowState.jobsPage ? window.DanaNow.jobsView(nowState.jobs) : { show: false };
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
    el.innerHTML = `<div class="dn-section-head"><h2 class="dn-section-title" id="now-jobs-h">Dana is on it</h2>`
        + `<span class="dn-section-meta">${escapeHtml(String(v.count))}</span></div>`
        + `<div class="dn-group now-jobs-list">${v.rows.map(row).join("")}${more}</div>`;
    if (had) window.Dana.motion.flash(el.querySelector(".now-jobs-list"));
}

/** The briefing row under the header: opens the full-screen briefing (static/briefing.js). */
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

// ── Today: what is left today, as a timeline ────────────────────────────

function drawDay() {
    const C = window.DanaNow;
    const d = nowState.data;
    const minutes = C.minutesNow(d.now, nowState.fetchedAt, Date.now());
    const el = nowEl("now-day");
    const next = C.nextRows(d.day, minutes);
    el.hidden = !next.show && !next.calendarNote;
    if (el.hidden) { el.replaceChildren(); return; }
    const upcoming = next.rows.filter(r => !r.past).length;
    const nextRow = next.rows.find(r => r.next);
    const meta = nextRow ? `Next at ${nextRow.when}` : upcoming ? `${upcoming} left` : "";
    const row = (r) => {
        const page = r.ref ? panelOpening(r.ref.type) : null;
        const cls = `now-tl${r.past ? " past" : ""}${r.next ? " next" : ""}${r.allDay ? " allday" : ""}`;
        const icon = r.moment === "home" ? "house" : r.moment === "wake" ? "sunrise" : "";
        const inner = `<span class="now-tl-when">${icon ? `<i data-lucide="${icon}" aria-hidden="true"></i>` : ""}${escapeHtml(r.when)}</span>`
            + `<span class="now-tl-node" style="--hue: var(--${r.hue})" aria-hidden="true"></span>`
            + `<span class="now-tl-title" dir="auto">${escapeHtml(r.title)}</span>`
            + (r.past ? `<span class="nav-sr-only">, done</span>` : "");
        return `<li>${page
            ? `<button type="button" class="${cls}" data-day-page="${escapeHtml(page)}" data-day-arg="${escapeHtml(r.ref.id)}"${r.next ? ' aria-current="time"' : ""}>${inner}</button>`
            : `<div class="${cls}"${r.next ? ' aria-current="time"' : ""}>${inner}</div>`}</li>`;
    };
    el.innerHTML = `<div class="dn-section-head"><h2 class="dn-section-title" id="now-next-h">Today</h2>`
        + (meta ? `<span class="dn-section-meta">${escapeHtml(meta)}</span>` : "") + `</div>`
        + (next.show ? `<ul class="dn-group now-timeline">${next.rows.map(row).join("")}</ul>` : "")
        + (next.calendarNote ? `<p class="now-cal-note"><i data-lucide="calendar-x" aria-hidden="true"></i>Your calendar couldn't be read.</p>` : "");
}

// ── Cards ──────────────────────────────────────────────────────────────

const cardDomId = (id) => "now-c-" + String(id).replace(/[^a-zA-Z0-9_-]/g, "_");

// A row's glyph by its kind (an addon's own kind gets the neutral dot).
const NOW_GLYPHS = { approval: "list-checks", suggestion: "lightbulb", reminder: "bell", money: "wallet", check: "wrench",
                     reconnect: "plug-zap", review: "calendar-check", loops: "messages-square", budget: "piggy-bank",
                     notification: "message-circle", job: "briefcase" };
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
                `<label class="now-check"><input type="checkbox" data-check="${bi}" value="${i}"${C.isChecked(b, i, form) ? " checked" : ""}><span${nowRtl(o.label)}>${escapeHtml(o.label)}</span></label>`).join("")}</div></fieldset>`;
        default:
            // A block type this screen does not know yet: its label and any text it carries.
            return b.text ? `<div class="now-block text">${label}<p class="now-text"${nowRtl(b.text)}>${escapeHtml(b.text)}</p></div>` : "";
    }
}

/** The row's "⋯" menu: every action but the primary (a reply the web cannot send drawn disabled), then the
 *  details when the card has blocks. */
function cardMenu(item, holder, anchor) {
    const C = window.DanaNow;
    const id = item.id;
    const items = [];
    const acts = [...(item.primary && !C.canDo(item.primary) ? [[item.primary, "p"]] : []),
                  ...(item.secondary || []).map((a, i) => [a, String(i)])];
    for (const [a, which] of acts) {
        if (!C.canDo(a)) items.push({ label: `${a.label || "Reply"} on phone`, hint: "Phone only", icon: "smartphone", disabled: true });
        else items.push({ label: a.label || a.action, onSelect: () => nowAct(id, which) });
    }
    if (item.kind && item.kind !== "approval" && item.kind !== "job") {
        if (items.length) items.push(null);
        items.push({ label: "Fewer like this", icon: "minus-circle", onSelect: () => nowFewer(item.kind, true) });
    }
    if (Array.isArray(item.blocks) && item.blocks.length && holder) {
        if (items.length) items.push(null);
        const open = nowState.expanded.has(id);
        items.push({ label: open ? "Hide details" : "Show details", icon: open ? "chevron-up" : "chevron-down", onSelect: () => toggleCard(id) });
    }
    window.Dana.menu(anchor, items, { label: `More for ${item.title || "this"}` });
}

/** Whether a row has anything for its menu (other actions, a reply on phone, details). */
const hasMenu = (item, withDetails) => Boolean((item.secondary || []).length
    || (item.primary && !window.DanaNow.canDo(item.primary)) || (withDetails && Array.isArray(item.blocks) && item.blocks.length));

/** The visible primary: a quiet pill (an ember fill for an approval), or nothing when the web cannot do it. */
function primaryPill(item, small) {
    const C = window.DanaNow;
    if (!item.primary || !C.canDo(item.primary)) return "";
    const label = C.primaryLabel(item, nowState.forms[item.id]);
    return `<button type="button" class="dn-pill${item.kind === "approval" ? " solid" : ""}${small ? " small" : ""}" data-act="p">${escapeHtml(label)}</button>`;
}

const overflowBtn = (item, dom) => `<button type="button" class="dn-overflow" data-menu aria-haspopup="menu" aria-expanded="false"`
    + ` aria-label="More for ${escapeHtml(item.title || "this")}"${dom ? ` aria-controls="${dom}-b"` : ""} title="More"><i data-lucide="more-horizontal" aria-hidden="true"></i></button>`;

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

function cardEl(item) {
    const C = window.DanaNow;
    const ap = C.approvalOf(item);
    if (ap && window.DanaCards) return approvalEl(item, ap);
    const dom = cardDomId(item.id);
    const blocks = Array.isArray(item.blocks) ? item.blocks : [];
    const open = nowState.expanded.has(item.id);
    const el = document.createElement("article");
    el.className = "now-card" + (open ? " open" : "") + (blocks.length ? " has-details" : "")
        + (C.appIcon(item) ? " has-icon" : "");
    el.id = dom;
    el.dataset.id = item.id;
    if (item.kind) el.dataset.kind = item.kind;
    el.tabIndex = -1;
    el.setAttribute("role", "region");
    el.setAttribute("aria-labelledby", `${dom}-t`);
    el.style.setProperty("--hue", `var(--${C.hueOf(item)})`);
    const err = nowState.errors[item.id];
    const source = item.source || "";
    const meta = [source ? `<span class="now-src">${nowSource(source)}</span>` : "",
                  item.why ? `<span class="now-why"${nowRtl(item.why)}>${escapeHtml(item.why)}</span>` : ""].filter(Boolean);
    el.innerHTML = `
        ${markHtml(item)}
        <div class="now-body">
            <h3 class="now-title" id="${dom}-t"${nowRtl(item.title)}>${escapeHtml(item.title || "")}</h3>
            ${meta.length ? `<p class="now-meta">${meta.join('<span class="now-sep" aria-hidden="true"> · </span>')}</p>` : ""}
            ${blocks.length ? `<div class="now-blocks" id="${dom}-b"${open ? "" : " hidden"}>${blocks.map((b, i) => blockHtml(b, item, i)).join("")}</div>` : ""}
            <p class="now-err" role="alert"${err ? "" : " hidden"}>${escapeHtml(err || "")}</p>
        </div>
        <div class="now-acts">${primaryPill(item)}${hasMenu(item, true) ? overflowBtn(item, blocks.length ? dom : "") : ""}</div>`;
    return el;
}

/** The cards in server order (approvals answered in place above the joined rows): an element kept as it is
 *  unless its card changed; new ones rise in (except on the first load, where the whole screen arrives). */
function drawCards(rec, first) {
    const C = window.DanaNow;
    const lists = { approval: nowEl("now-approvals"), row: nowEl("now-list") };
    const have = new Map([...lists.approval.children, ...lists.row.children].map(el => [el.dataset.id, el]));
    const changed = new Set(rec.changed);
    const added = new Set(rec.added);
    const placed = { approval: [], row: [] };
    for (const item of nowState.items) {
        let el = have.get(item.id);
        if (!el || changed.has(item.id)) {
            const fresh = cardEl(item);
            if (el) { el.replaceWith(fresh); if (!first) window.Dana.motion.flash(fresh); }
            else if (!first && added.has(item.id) && !window.Dana.motion.reduced()) {
                fresh.classList.add("dn-new");
                fresh.addEventListener("animationend", () => fresh.classList.remove("dn-new"), { once: true });
            }
            el = fresh;
        }
        placed[el.classList.contains("now-approval") ? "approval" : "row"].push(el);
    }
    for (const [key, list] of Object.entries(lists)) {
        const keep = new Set(placed[key]);
        for (const el of [...list.children]) if (!keep.has(el)) el.remove();
        let cursor = list.firstChild;
        for (const el of placed[key]) {
            if (el === cursor) cursor = cursor.nextSibling;
            else list.insertBefore(el, cursor);
        }
        list.hidden = !placed[key].length;
    }
    paintNeedsCount();
}

function paintNeedsCount() {
    const n = nowState.items.length;
    window.Dana.motion.number(nowEl("now-count"), n ? String(n) : "");
    nowEl("now-approvals").hidden = !nowEl("now-approvals").children.length;
    nowEl("now-list").hidden = !nowEl("now-list").children.length;
    nowEl("now-needs").hidden = !n;
    const calm = nowState.data ? window.DanaNow.calmLine(nowState.data, nowState.items) : "";
    const calmEl = nowEl("now-calm");
    calmEl.textContent = calm;
    calmEl.hidden = !calm;
    nowEl("now-root").classList.toggle("clear", Boolean(calm));
}

function redrawCard(id) {
    const item = nowState.items.find(i => i.id === id);
    const old = nowEl(cardDomId(id));
    if (!item || !old) return null;
    const focused = document.activeElement && old.contains(document.activeElement) ? document.activeElement : null;
    const sel = focused ? (focused.dataset.act ? `[data-act="${focused.dataset.act}"]` : focused.hasAttribute("data-menu") ? "[data-menu]" : null) : null;
    const fresh = cardEl(item);
    old.replaceWith(fresh);
    refreshIcons();
    if (focused) (sel && fresh.querySelector(sel) || fresh).focus();
    return fresh;
}

function toggleCard(id, open) {
    const want = open === undefined ? !nowState.expanded.has(id) : open;
    if (want) nowState.expanded.add(id); else nowState.expanded.delete(id);
    const el = nowEl(cardDomId(id));
    if (!el) return;
    el.classList.toggle("open", want);
    const blocks = el.querySelector(".now-blocks");
    if (blocks) {
        blocks.hidden = !want;
        if (want && !window.Dana.motion.reduced()) {
            blocks.classList.remove("dn-new");
            void blocks.offsetWidth;
            blocks.classList.add("dn-new");
        }
    }
}

// ── Acting ─────────────────────────────────────────────────────────────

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
    if (t.type === "context") {
        const r = await nowRequest("POST", "/api/chat/context", { kind: t.kind, id: t.id });
        if (r.status === 200 && r.body && r.body.session_id) window.danaOpenSession(r.body.session_id);
        else nowToast((r.body && (r.body.message || r.body.error)) || "Couldn't open the chat");
    }
}

/** Carry out action `which` ("p" or a secondary's index) of card `id`. `read`: it is the approval card's yes, which acts
 *  only once its whole text shows (DanaCards.approvalHtml), so the request says so (server/docs/connector.md). */
async function nowAct(id, which, read) {
    const C = window.DanaNow;
    const inQuiet = !nowState.items.some(i => i.id === id);
    const inSetup = inQuiet && nowState.setup.some(i => i.id === id);
    const folded = () => (inSetup ? nowState.setup : nowState.quiet);   // the folded list the row is in
    const item = (inQuiet ? folded() : nowState.items).find(i => i.id === id);
    if (!item || nowState.pending.has(id)) return;
    const action = which === "p" ? item.primary : (item.secondary || [])[Number(which)];
    if (!action) return;
    if (action.client) { nowClient(item, action); return; }
    const body = C.actBody(item, action, nowState.forms[id], which === "p", read);
    nowState.pending.add(id);
    delete nowState.errors[id];
    const el = inQuiet ? document.querySelector(`.now-qrow[data-id="${CSS.escape(id)}"]`) : nowEl(cardDomId(id));
    // Keep the keyboard on the list: the next card (or the one before) takes focus once this one is gone.
    const hadFocus = el && el.contains(document.activeElement);
    const neighbour = el && (el.nextElementSibling || el.previousElementSibling);
    const held = C.heldRequest(item, action, read);   // a connected app's call: answered on its own route
    const request = held ? nowRequest("POST", held.path, held.body) : nowRequest("POST", "/api/now/act", body);
    await window.Dana.motion.complete(el);
    const out = C.removeItem(inQuiet ? folded() : nowState.items, id);
    if (inSetup) nowState.setup = out.items; else if (inQuiet) nowState.quiet = out.items; else nowState.items = out.items;
    el?.remove();
    if (hadFocus) (neighbour && neighbour.isConnected ? neighbour : nowEl("now-greet"))?.focus?.();
    if (inSetup) paintSetupCount(); else if (inQuiet) paintQuietCount(); else paintNeedsCount();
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
    if (inSetup) {
        nowState.setup = C.restoreItem(nowState.setup, item, out.index);
        drawSetup();
        nowToast(msg);
    } else if (inQuiet) {
        nowState.quiet = C.restoreItem(nowState.quiet, item, out.index);
        drawQuiet();
        nowToast(msg);
    } else {
        nowState.errors[id] = msg;
        nowState.items = C.restoreItem(nowState.items, item, out.index);
        drawCards({ items: nowState.items, added: [], changed: [id], removed: [] }, true);
        refreshIcons();
        window.Dana.motion.flash(nowEl(cardDomId(id)));
    }
    if (r.status === 404 || r.status === 409) refreshNow();   // the card's object is gone or already handled
}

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

// ── Hidden: cards hidden from Now and kinds turned down, each with the way back ──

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

/** A compact row of a folded list (Can wait, Dana needs setup, Hidden): the kind's glyph, the title, one line,
 *  the trailing actions. */
function qrowHtml(attrs, item, title, sub, acts) {
    const hue = window.DanaNow.hueOf(item || {});
    return `<div class="now-qrow" ${attrs} style="--hue: var(--${hue})">`
        + `<span class="now-lead small" aria-hidden="true"><i data-lucide="${NOW_GLYPHS[(item || {}).kind] || "circle-dot"}"></i></span>`
        + `<div class="now-qtext"><span class="now-qtitle" dir="auto">${title}</span>`
        + (sub ? `<span class="now-qsrc">${sub}</span>` : "") + `</div>`
        + `<div class="now-acts">${acts}</div></div>`;
}

function drawHidden() {
    const list = nowEl("now-hidden-list");
    if (!list) return;
    const toggle = nowEl("now-hidden-toggle");
    toggle.setAttribute("aria-expanded", String(nowState.hiddenOpen));
    nowEl("now-hidden").classList.toggle("open", nowState.hiddenOpen);
    list.hidden = !nowState.hiddenOpen;
    const h = nowState.hidden;
    const n = h ? (h.items || []).length + (h.fewer || []).length : 0;
    nowEl("now-hidden-n").textContent = h && n ? ` · ${n}` : "";
    if (!nowState.hiddenOpen) return;
    if (!h) { list.innerHTML = `<p class="now-fold-note">Loading…</p>`; return; }
    if (h.failed) { list.innerHTML = `<p class="now-fold-note">Couldn't read what is hidden.</p>`; return; }
    if (!n) { list.innerHTML = `<p class="now-fold-note">Nothing is hidden.</p>`; return; }
    list.innerHTML = (h.fewer || []).map(f => qrowHtml(`data-fewer="${escapeHtml(f.kind)}"`, { kind: f.kind },
            `Fewer ${escapeHtml(String(f.label || f.kind).toLowerCase())}`, "One at a time on Now",
            `<button type="button" class="dn-pill small" data-fewer-off>Show all</button>`)).join("")
        + (h.items || []).map(i => qrowHtml(`data-hidden="${escapeHtml(i.id)}"`, i, escapeHtml(i.title),
            `${i.source ? `${nowSource(i.source)} · ` : ""}${escapeHtml(hiddenWhen(i))}`,
            `<button type="button" class="dn-pill small" data-restore>Bring back</button>`)).join("");
    refreshIcons();
}

async function nowRestore(id) {
    const r = await nowRequest("POST", "/api/now/hidden/restore", { id });
    nowToast((r.body && (r.body.message || r.body.error)) || (r.status === 200 ? "Back on Now" : "Couldn't bring it back"),
             r.body && r.body.undo_id || null);
    loadHidden();
    refreshNow();
}

async function nowFewer(kind, on) {
    const r = await nowRequest("POST", "/api/now/fewer", { kind, on });
    nowToast((r.body && (r.body.message || r.body.error)) || "Couldn't change that", r.body && r.body.undo_id || null);
    if (nowState.hiddenOpen) loadHidden(); else nowState.hidden = null;
    refreshNow();
}

// ── Can wait, the notifications line ───────────────────────────────────

function paintQuietCount() {
    const d = nowState.data || {};
    const shown = nowState.quiet.length;
    const total = Math.max(shown, Number(d.quiet_total) || 0) - ((d.quiet || []).length - shown);
    window.Dana.motion.number(nowEl("now-quiet-n"), total > 0 ? String(total) : "");
    nowEl("now-quiet").hidden = total <= 0;
}

function drawQuiet() {
    const list = nowEl("now-quiet-list");
    const toggle = nowEl("now-quiet-toggle");
    toggle.setAttribute("aria-expanded", String(nowState.quietOpen));
    nowEl("now-quiet").classList.toggle("open", nowState.quietOpen);
    list.hidden = !nowState.quietOpen;
    nowEl("now-quiet-all").hidden = !nowState.quietOpen || nowState.quiet.length < 2;
    list.innerHTML = nowState.quiet.map(q => qrowHtml(`data-id="${escapeHtml(q.id)}"`, q, escapeHtml(q.title || ""),
        q.source ? nowSource(q.source) : "", `${primaryPill(q, true)}${hasMenu(q, false) ? overflowBtn(q, "") : ""}`)).join("");
    paintQuietCount();
}

/** "Dana needs setup · N": Dana's own failing checks, one folded row after the queue; open, compact rows. */
function paintSetupCount() {
    const n = nowState.setup.length;
    window.Dana.motion.number(nowEl("now-setup-n"), n > 0 ? ` · ${n}` : "");
    nowEl("now-setup").hidden = n <= 0;
}

function drawSetup() {
    const list = nowEl("now-setup-list");
    nowEl("now-setup-toggle").setAttribute("aria-expanded", String(nowState.setupOpen));
    nowEl("now-setup").classList.toggle("open", nowState.setupOpen);
    list.hidden = !nowState.setupOpen;
    list.innerHTML = nowState.setup.map(q => qrowHtml(`data-id="${escapeHtml(q.id)}"`, q, escapeHtml(q.title || ""),
        q.why ? `<span dir="auto">${escapeHtml(q.why)}</span>` : "", `${primaryPill(q, true)}${hasMenu(q, false) ? overflowBtn(q, "") : ""}`)).join("");
    paintSetupCount();
}

function drawNotifs() {
    const n = (nowState.data && nowState.data.notifications) || {};
    const text = window.DanaNow.notificationsLine(n);
    const el = nowEl("now-notifs");
    const page = panelOpening("notification");
    el.hidden = !text;
    el.disabled = !page;
    el.classList.toggle("loud", Number(n.needs_you) > 0);
    window.Dana.motion.number(nowEl("now-notifs-text"), text);
    if (page) el.dataset.page = page; else delete el.dataset.page;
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
    const noteText = !v.tiles.length ? "Nothing pinned yet. Edit picks the controls you want here."
        : !v.reachable ? "Home Assistant didn't answer. These are the last states Dana read." : "";
    note.textContent = noteText;
    note.hidden = !noteText;
    note.classList.toggle("warn", !v.reachable && v.tiles.length > 0);
    const tiles = nowEl("now-tiles");
    tiles.innerHTML = v.tiles.map(t => {
        const failed = homeState.failed[t.id];
        const busy = homeState.busy.has(t.id);
        const cls = `now-tile${t.on ? " on" : ""}${t.disabled ? " disabled" : ""}${busy ? " busy" : ""}${failed ? " failed" : ""}`;
        const inner = `<span class="now-tile-icon"><i data-lucide="${escapeHtml(t.icon)}" aria-hidden="true"></i></span>`
            + `<span class="now-tile-text"><span class="now-tile-name" dir="auto">${escapeHtml(t.name)}</span>`
            + `<span class="now-tile-state">${escapeHtml(failed ? "Couldn't switch" : t.state)}</span></span>`;
        return t.canToggle
            ? `<button type="button" class="${cls}" data-tile="${escapeHtml(t.id)}" aria-pressed="${t.on}"${t.disabled ? " disabled" : ""}`
                + ` title="${escapeHtml(failed || (t.on ? "Tap to turn off" : "Tap to turn on"))}">${inner}</button>`
            : `<div class="${cls} static" role="group" aria-label="${escapeHtml(`${t.name}: ${t.state}`)}">${inner}</div>`;
    }).join("");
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
        <div class="modal-body"><p class="dn-support">Pick the controls Now shows, in this order.</p>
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

/** Opens the menu of the row `holder` (a needs-you card or a Can wait row) under its "⋯" button. */
function openRowMenu(holder, anchor) {
    const id = holder.dataset.id;
    const item = nowState.items.find(i => i.id === id) || nowState.quiet.find(i => i.id === id) || nowState.setup.find(i => i.id === id);
    if (item) cardMenu(item, holder.classList.contains("now-card") ? holder : null, anchor);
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
        if (t.closest("#now-quiet-toggle")) { nowState.quietOpen = !nowState.quietOpen; drawQuiet(); refreshIcons(); return; }
        if (t.closest("#now-quiet-all")) { nowDismissAllQuiet(); return; }
        if (t.closest("#now-setup-toggle")) { nowState.setupOpen = !nowState.setupOpen; drawSetup(); refreshIcons(); return; }
        if (t.closest("#now-hidden-toggle")) {
            nowState.hiddenOpen = !nowState.hiddenOpen;
            drawHidden();
            if (nowState.hiddenOpen) loadHidden();
            return;
        }
        const restore = t.closest("[data-restore]");
        if (restore) { restore.disabled = true; nowRestore(restore.closest("[data-hidden]").dataset.hidden); return; }
        const fewerOff = t.closest("[data-fewer-off]");
        if (fewerOff) { fewerOff.disabled = true; nowFewer(fewerOff.closest("[data-fewer]").dataset.fewer, false); return; }
        const notifs = t.closest("#now-notifs");
        if (notifs && notifs.dataset.page) openScreen(notifs.dataset.page);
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
        const item = nowState.items.find(i => i.id === id);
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

// The keyboard: j / k between cards (the arrows too, on a card), Enter = the card's primary (else its menu), m = the menu, e = the details.
document.addEventListener("keydown", (e) => {
    if (activeTab !== "now" || e.altKey || e.ctrlKey || e.metaKey) return;
    const t = e.target;
    if (t && (/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || t.isContentEditable)) return;
    if (document.querySelector("#nav-more:not([hidden])")) return;
    const cards = [...document.querySelectorAll("#now-list .now-card")];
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
        if (p) p.click(); else if (menuBtn) openRowMenu(current, menuBtn); else toggleCard(current.dataset.id);
    }
});
