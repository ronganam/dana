/* The web app — navigation (static/app.js says how the app's scripts fit together).
 *
 * The phone's places (docs/design.md; server/docs/web-design.md, "Navigation"), drawn from app-places.js: Day ·
 * Messages · Library, in the rail from 840 px (Settings also at its foot) and in the bottom bar below it. The Library
 * lists every other screen by name, Settings last: a flyout beside the rail, its own screen (#more) on a phone; Edit
 * there pins, unpins and orders the places in the bar (kept per browser and user with Dana.store). Settings is a hub:
 * the admin screens are reached from it and show Settings as current.
 * The docked field (#ask-dock, "Ask Dana" and a microphone) is the way in to the conversation, at the foot of every
 * place: a tap opens it with the cursor in its field, the microphone starts listening. From 1200 px the shared
 * conversation is a pane at the end (body.chat-pane-on); hidden from its header, the dock is back and opens it
 * again. Below that the dock opens Chat (#chat).
 * Then switchTab (which screen shows, each core screen's load, the addon pages' mount / unmount through
 * app-panels.js) and the hooks the self-contained core screens call: window.danaSwitchTab (a core screen or an
 * addon page by id), window.danaBack (the screen before) and window.danaOpenSession. Addon pages reach the same
 * through their Dana api (static/dana.js). An add-on's screen (addon-screen.js) is the core screen `screens` with the
 * screen's address as its argument; the Library lists it as the place `screens/<addon>/<id>`.
 */

// ══════════════════════════════════════════════════════════════════════
// NAVIGATION CONTROLLER (Rail + Bottom bar + Library + the dock and the conversation pane)
// ══════════════════════════════════════════════════════════════════════

// The shell's own screens (core/addons/hooks.py, CORE_SCREENS: no addon page may take one of these ids);
// every other screen is an addon's page (app-panels.js).
const CORE_SCREENS = ["now", "chat", "settings", "attention", "actions", "addons", "devices", "connector", "household", "usage", "debug", "review", "briefing", "more", "screens"];

// Screens that are no place, and the place each shows as current: the admin screens live in Settings.
const SETTINGS_SCREENS = ["attention", "actions", "addons", "devices", "connector", "household", "usage", "debug"];
const SCREEN_OWNERS = Object.fromEntries([...SETTINGS_SCREENS.map(id => [id, "settings"]), ["review", "now"], ["briefing", "now"]]);

// Core pieces an addon page can host in an element of its own (api.piece(name, el), static/dana.js).
const CORE_PIECES = {
    // The morning briefing and the weekly-review banner (static/review.js).
    today: (el) => window.DanaToday?.show(el),
};

// Core screens drawn full-screen over the navigation (static/moments.js): no place is current under them.
const MOMENT_SCREENS = ["briefing", "review"];

let previousTab = null;
const visitedScreens = new Set();   // screens opened once: their rows rise in only the first time

// The lead place (Day, the screen the app opens on) and the core group (Settings, at the rail's foot).
const NAV_LEAD = [{ id: "now", label: "Day", icon: "calendar-days", order: -2 }];
const NAV_CORE = [{ id: "settings", label: "Settings", icon: "settings" }];
// A badge another place's badge stands in for: Settings shows Needs attention's count.
const BADGE_ALIAS = { settings: "attention" };

const nav = {
    me: null,
    entries: [],
    places: navPlaces(NAV_LEAD, [], NAV_CORE),
    primary: [],                      // the primary ids
    layout: { primary: [], rest: [], core: [] },
    more: [],                         // the ids the Library lists
    owners: { ...SCREEN_OWNERS },     // screen → the place it shows as current
    current: "now",                   // the place shown as current
    order: [],                        // every id in navigation order (the direction a screen slides in)
    sheet: null,                      // the open Library flyout: {editing, opener}
    editing: false,                   // the Library screen in Edit
};

const navChoiceKey = () => "dana_nav_places_v3" + (nav.me && nav.me.id ? `_${nav.me.id}` : "");
const savedNavChoice = () => parseChoice(window.Dana.store.get(navChoiceKey()));
function saveNavChoice(ids) {
    if (ids) window.Dana.store.set(navChoiceKey(), JSON.stringify(ids));
    else window.Dana.store.remove(navChoiceKey());
}

/** The places change (the user's pages, who they are): draw the navigation again. */
function setNavPlaces(entries, me) {
    if (me) nav.me = me;
    nav.entries = entries || [];
    nav.places = navPlaces(NAV_LEAD, nav.entries, NAV_CORE);
    // A page without a navigation entry (a view of another, like a board of a list) shows its addon's first place.
    const firstPlace = new Map();
    for (const e of nav.entries) if (e.nav && !firstPlace.has(e.addon)) firstPlace.set(e.addon, e.id);
    nav.owners = { ...SCREEN_OWNERS };
    for (const e of nav.entries) if (!e.nav && firstPlace.has(e.addon)) nav.owners[e.id] = firstPlace.get(e.addon);
    renderNav();
    window.DanaScreens?.navChanged();
}

function renderNav() {
    nav.primary = applyChoice(nav.places.main, savedNavChoice());
    nav.layout = navLayout(nav.places, nav.primary);
    nav.more = morePlaces(nav.layout);
    nav.order = [...nav.layout.primary.map(p => p.id), "more", ...nav.layout.rest.map(p => p.id), ...nav.layout.core.map(p => p.id)];
    renderBottomNav();
    renderRail();
    renderMoreScreen();
    if (nav.sheet) renderNavSheet();
    afterNavDrawn();
}

function afterNavDrawn() {
    highlightNav(activeTab);
    if (typeof paintBadges === "function") paintBadges();
    refreshIcons();
}

function navButton(place, cls) {
    const el = document.createElement(place.href ? "a" : "button");
    el.className = cls;
    if (place.href) el.href = place.href;
    else { el.type = "button"; el.dataset.tab = place.id; }
    el.innerHTML = `<i data-lucide="${escapeHtml(place.icon)}" aria-hidden="true"></i>`
        + `<span class="nav-label">${escapeHtml(place.label)}</span>`
        + `<span class="nav-badge hidden" data-badge="${escapeHtml(place.id)}"></span>`;
    return el;
}

function moreButton(cls, mode) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = `${cls} nav-more-btn`;
    b.id = mode === "phone" ? "bottom-more" : "rail-more";
    if (mode === "rail") {
        b.setAttribute("aria-haspopup", "dialog");
        b.setAttribute("aria-controls", "nav-more");
        b.setAttribute("aria-expanded", String(Boolean(nav.sheet)));
    }
    b.innerHTML = `<i data-lucide="library" aria-hidden="true"></i><span class="nav-label">Library</span>`
        + `<span class="nav-badge hidden" data-more-badge></span>`;
    b.addEventListener("click", () => (mode === "phone" ? openScreen("more") : openNavSheet(false)));
    return b;
}

function renderBottomNav() {
    const bar = document.getElementById("bottom-nav");
    if (!bar) return;
    bar.replaceChildren(...nav.layout.primary.map(p => navButton(p, "bottom-nav-btn")), moreButton("bottom-nav-btn", "phone"));
}

function renderRail() {
    const list = document.getElementById("rail-places");
    const core = document.getElementById("rail-core");
    if (!list || !core) return;
    const items = nav.layout.primary.map(p => navButton(p, "rail-btn"));
    if (nav.layout.rest.length) items.push(moreButton("rail-btn", "rail"));
    list.replaceChildren(...items);
    core.replaceChildren(...nav.layout.core.map(p => navButton(p, "rail-btn")));
}

/** The place an add-on's screen (static/addon-screen.js) shows as current: its own row in the Library; for one opened
 *  from another, the add-on's place it came from, else the add-on's first. */
function screenPlace() {
    const ref = window.DanaScreens?.current();
    const own = ref ? nav.entries.filter(e => e.nav && e.addon === ref.addon) : [];
    const id = ref ? `screens/${ref.addon}/${ref.id}` : "";
    return (own.find(e => e.id === id) || own.find(e => e.id === nav.current) || own[0] || {}).id || "";
}
const placeIdOf = (tabId) => (tabId === "screens" ? screenPlace() : tabId);

/** A screen's place in the navigation; -1 when it has none. */
function navIndex(screen) {
    const tabId = placeIdOf(screen);
    const at = nav.order.indexOf(tabId);
    return at >= 0 ? at : nav.order.indexOf(nav.owners[tabId] || "");
}

function highlightNav(tabId) {
    const found = placeOf(placeIdOf(tabId), nav.layout, nav.owners);
    if (found) nav.current = found.id;
    const id = nav.current;
    document.querySelectorAll("#nav-rail [data-tab], #bottom-nav [data-tab], #nav-more [data-tab], #panel-more [data-tab]").forEach(btn => {
        const on = btn.getAttribute("data-tab") === id;
        btn.classList.toggle("active", on);
        if (on) btn.setAttribute("aria-current", "page"); else btn.removeAttribute("aria-current");
    });
    // The current place is listed in the Library: the Library shows it (on the rail Settings has its own row).
    const phone = placeOf(id, nav.layout, nav.owners, false);
    const rail = placeOf(id, nav.layout, nav.owners, true);
    document.getElementById("bottom-more")?.classList.toggle("active", Boolean(phone && phone.more));
    document.getElementById("rail-more")?.classList.toggle("active", Boolean(rail && rail.more));
}

/** The Library's button on the phone's bar: a quiet dot while Settings has something to fix (its count is on its row;
 *  the rail has Settings at its foot). What needs the user is on Day and Messages. */
function paintMoreBadges(badges) {
    const el = document.getElementById("bottom-more")?.querySelector("[data-more-badge]");
    if (!el) return;
    const m = moreBadge(nav.layout.core.map(p => p.id), { get: (id) => badges.get(id) || badges.get(BADGE_ALIAS[id]) });
    const on = Boolean(m.text || m.dot);
    el.classList.toggle("dot", on);
    el.classList.toggle("hidden", !on);
}

// ── The Library: its rows (the flyout and its screen) and Edit ─────────

/** The Library's rows: every other place by name, Settings last, as one list (or Edit's lists). */
function moreListHtml(editing, where) {
    const row = (p) => `<button type="button" class="dn-item nav-row" data-tab="${escapeHtml(p.id)}">`
        + `<span class="dn-item-lead"><i data-lucide="${escapeHtml(p.icon)}" aria-hidden="true"></i></span>`
        + `<span class="dn-item-text"><span class="nav-label">${escapeHtml(p.label)}</span>${p.text ? `<span class="dn-item-sub">${escapeHtml(p.text)}</span>` : ""}</span>`
        + `<span class="nav-badge hidden" data-badge="${escapeHtml(p.id)}"></span>`
        + `<i data-lucide="chevron-right" class="nav-row-chev" aria-hidden="true"></i></button>`;
    if (!editing) {
        return `<div class="nav-more-list"><div class="dn-group">${[...nav.layout.rest, ...nav.layout.core].map(row).join("")}</div></div>`;
    }
    const primary = nav.layout.primary;
    const full = primary.length >= NAV_MAX_PRIMARY;
    const place = where === "bar" ? "the bar" : "the rail";
    const edRow = (p, buttons) => `<li class="dn-item nav-edit-row" data-id="${escapeHtml(p.id)}">`
        + `<span class="dn-item-lead"><i data-lucide="${escapeHtml(p.icon)}" aria-hidden="true"></i></span><span class="nav-edit-label">${escapeHtml(p.label)}</span>`
        + `<span class="nav-edit-acts">${buttons}</span></li>`;
    const act = (name, icon, label, disabled) =>
        `<button type="button" class="icon-btn" data-act="${name}" aria-label="${escapeHtml(label)}" title="${escapeHtml(label)}"${disabled ? " disabled" : ""}>`
        + `<i data-lucide="${icon}" aria-hidden="true"></i></button>`;
    return `<p class="nav-edit-hint">Up to ${NAV_MAX_PRIMARY} places sit in ${place}; the others are listed in the Library.</p>`
        + `<div class="nav-more-list"><section class="dn-section"><h3 class="dn-section-head" id="nav-edit-primary-${where}"><span class="dn-section-title">In ${place}</span><span class="dn-section-meta">${primary.length} of ${NAV_MAX_PRIMARY}</span></h3>`
        + `<ol class="dn-group nav-edit-list" aria-labelledby="nav-edit-primary-${where}">${primary.map((p, i) => edRow(p,
            act("up", "chevron-up", `Move ${p.label} up`, i === 0)
            + act("down", "chevron-down", `Move ${p.label} down`, i === primary.length - 1)
            + act("unpin", "circle-minus", `Remove ${p.label} from ${place}`, primary.length <= 1))).join("")}</ol></section>`
        + (nav.layout.rest.length ? `<section class="dn-section"><h3 class="dn-section-head" id="nav-edit-rest-${where}"><span class="dn-section-title">Other places</span></h3>`
            + `<ul class="dn-group nav-edit-list" aria-labelledby="nav-edit-rest-${where}">${nav.layout.rest.map(p => edRow(p,
                act("pin", "circle-plus", full ? `${p.label}: ${place} is full` : `Add ${p.label} to ${place}`, full))).join("")}</ul></section>`
            : "")
        + `</div><button type="button" class="btn-text nav-edit-reset" data-act="reset"><i data-lucide="rotate-ccw" aria-hidden="true"></i>Default places</button>`;
}

function renderMoreScreen() {
    const body = document.getElementById("more-body");
    if (!body) return;
    body.innerHTML = moreListHtml(nav.editing, "bar");
    const edit = document.getElementById("more-edit");
    if (edit) { edit.textContent = nav.editing ? "Done" : "Edit"; edit.setAttribute("aria-pressed", String(nav.editing)); }
}

const navSheetEl = () => document.getElementById("nav-more");
const navOpener = () => document.getElementById("rail-more");

function openNavSheet(editing) {
    const dlg = navSheetEl();
    if (!dlg) return;
    if (nav.sheet && !editing) { closeNavSheet(); return; }
    nav.sheet = { editing };
    dlg.hidden = false;
    dlg.classList.remove("closing");
    dlg.classList.add("pop");
    navOpener()?.setAttribute("aria-expanded", "true");
    renderNavSheet();
    afterNavDrawn();
    const first = dlg.querySelector("#nav-more-body [aria-current='page']")
        || dlg.querySelector("#nav-more-body button:not(:disabled), #nav-more-body a")
        || document.getElementById("nav-more-edit");
    first?.focus();
}

/** The flyout beside the rail: its foot level with the Library's button, moved up as far as it must to stay on screen. */
function placeNavPop() {
    const dlg = navSheetEl();
    const card = dlg && dlg.querySelector(".nav-sheet-card");
    const opener = navOpener();
    if (!card || !opener) return;
    const wanted = Math.max(8, Math.round(window.innerHeight - opener.getBoundingClientRect().bottom));
    const room = window.innerHeight - card.offsetHeight - 8;
    dlg.style.setProperty("--pop-bottom", `${Math.max(8, Math.min(wanted, room))}px`);
}

function closeNavSheet(restoreFocus = true) {
    const dlg = navSheetEl();
    if (!nav.sheet || !dlg) return;
    nav.sheet = null;
    dlg.classList.add("closing");
    navOpener()?.setAttribute("aria-expanded", "false");
    setTimeout(() => { if (!nav.sheet) { dlg.hidden = true; dlg.classList.remove("closing"); } },
        window.Dana.motion.reduced() ? 0 : 160);
    if (restoreFocus) navOpener()?.focus();
}

function renderNavSheet() {
    const s = nav.sheet;
    const body = document.getElementById("nav-more-body");
    if (!s || !body) return;
    document.getElementById("nav-more-title").textContent = s.editing ? "Edit places" : "Library";
    const edit = document.getElementById("nav-more-edit");
    edit.textContent = s.editing ? "Done" : "Edit";
    edit.setAttribute("aria-pressed", String(s.editing));
    body.innerHTML = moreListHtml(s.editing, "rail");
    refreshIcons();
    placeNavPop();
}

function navEditAction(act, id, container) {
    let ids = nav.primary.slice();
    const label = (nav.places.main.find(p => p.id === id) || {}).label || "";
    let said = "";
    if (act === "up") { ids = movePlace(ids, id, -1); said = `${label} moved up`; }
    else if (act === "down") { ids = movePlace(ids, id, 1); said = `${label} moved down`; }
    else if (act === "pin") { ids = pinPlace(ids, id); said = `${label} added`; }
    else if (act === "unpin") { ids = unpinPlace(ids, id); said = `${label} removed`; }
    else if (act === "reset") { ids = null; said = "Default places"; }
    saveNavChoice(ids);
    renderNav();
    const status = document.getElementById("nav-more-status");
    if (status) status.textContent = said;
    // Keep the keyboard where it was: the same button on the row, else another one of the row.
    const body = document.getElementById(container);
    if (!body) return;
    const rowEl = id ? body.querySelector(`.nav-edit-row[data-id="${CSS.escape(id)}"]`) : null;
    const target = (rowEl && (rowEl.querySelector(`[data-act="${act}"]:not(:disabled)`) || rowEl.querySelector("button:not(:disabled)")))
        || body.querySelector(`[data-act="${act}"]`);
    target?.focus();
}

(() => {
    const dlg = navSheetEl();
    if (dlg) {
        dlg.addEventListener("click", (e) => {
            if (e.target.closest("[data-close]")) { closeNavSheet(); return; }
            const place = e.target.closest("[data-tab]");
            if (place) { closeNavSheet(false); openScreen(place.dataset.tab); return; }
            const actBtn = e.target.closest("[data-act]");
            if (actBtn && !actBtn.disabled) navEditAction(actBtn.dataset.act, actBtn.closest(".nav-edit-row")?.dataset.id || "", "nav-more-body");
        });
        document.getElementById("nav-more-close")?.addEventListener("click", () => closeNavSheet());
        document.getElementById("nav-more-edit")?.addEventListener("click", () => {
            if (!nav.sheet) return;
            nav.sheet.editing = !nav.sheet.editing;
            renderNavSheet();
            afterNavDrawn();
            document.getElementById("nav-more-edit")?.focus();
        });
        dlg.addEventListener("keydown", (e) => {
            if (e.key === "Escape") { e.preventDefault(); closeNavSheet(); return; }
            if (e.key !== "Tab") return;
            // Focus stays in the flyout.
            const items = [...dlg.querySelectorAll(".nav-sheet-card button:not(:disabled), .nav-sheet-card a[href]")]
                .filter(el => el.offsetParent !== null);
            if (!items.length) return;
            const first = items[0], last = items[items.length - 1];
            if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
            else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
        });
    }
    // The Library screen (a phone): the same rows, Edit in its header.
    const panel = document.getElementById("panel-more");
    panel?.addEventListener("click", (e) => {
        const place = e.target.closest("[data-tab]");
        if (place) { openScreen(place.dataset.tab); return; }
        const actBtn = e.target.closest("[data-act]");
        if (actBtn && !actBtn.disabled) navEditAction(actBtn.dataset.act, actBtn.closest(".nav-edit-row")?.dataset.id || "", "more-body");
    });
    document.getElementById("more-edit")?.addEventListener("click", () => {
        nav.editing = !nav.editing;
        renderMoreScreen();
        afterNavDrawn();
    });
})();

// ── The conversation: a pane from 1200 px, else the Chat screen ────────

const CHAT_PANE_KEY = "dana_chat_pane";
const chatPaneWide = window.matchMedia("(min-width: 1200px)");
/** Whether the shared conversation shows as the pane beside the current place. */
const chatPaneOn = () => chatPaneWide.matches && window.Dana.store.get(CHAT_PANE_KEY) !== "off";

function applyChatPane(starting = false) {
    const on = chatPaneOn();
    const was = document.body.classList.contains("chat-pane-on");
    document.body.classList.toggle("chat-pane-on", on);
    // The pane opened while Chat was the screen: the place before it comes back beside the pane.
    if (on && !starting && activeTab === "chat") switchTab(previousTab && previousTab !== "chat" ? previousTab : "now");
    if (on && !was) {
        const list = document.getElementById("chat-messages");
        if (list) list.scrollTop = list.scrollHeight;
    }
    paintDock();
}
chatPaneWide.addEventListener?.("change", () => applyChatPane());

/** The docked field shows on every screen but the conversation itself and the full-screen moments. */
function paintDock() {
    const on = !chatPaneOn() && activeTab !== "chat" && !MOMENT_SCREENS.includes(activeTab);
    document.body.classList.toggle("dock-on", on);
}

/** Opens the conversation: shows the pane (wide) or Chat, with the cursor in its field. */
function openConversation() {
    if (chatPaneWide.matches) {
        window.Dana.store.remove(CHAT_PANE_KEY);
        applyChatPane();
    } else openScreen("chat");
    document.getElementById("chat-text-input")?.focus();   // at once: a phone opens its keyboard only within the tap
}
function hideChatPane() {
    window.Dana.store.set(CHAT_PANE_KEY, "off");
    applyChatPane();
}

// ── Switching screens ──────────────────────────────────────────────────

function switchTab(tabId, arg = null) {
    // With the pane open the conversation is beside every place: Chat is never the screen.
    if (tabId === "chat" && chatPaneOn()) {
        if (activeTab === "chat") switchTab(previousTab && previousTab !== "chat" ? previousTab : "now");
        openConversation();
        return;
    }
    // The screen arriving slides in from the side it lies on in the navigation (styles.css, Motion).
    const dir = navIndex(tabId) < navIndex(activeTab) ? -1 : 1;
    if (tabId !== activeTab) previousTab = activeTab;
    activeTab = tabId;
    highlightNav(tabId);
    document.querySelectorAll(".screen-panel").forEach(panel => {
        const on = panel.id === `panel-${tabId}`;
        if (on) panel.style.setProperty("--dn-dir", dir);
        panel.classList.toggle("active", on);
    });
    if (!visitedScreens.has(tabId)) {
        visitedScreens.add(tabId);
        window.Dana?.motion.arrive(document.getElementById(`panel-${tabId}`));
    }

    // An add-on's screen has an address of its own: it goes before the arriving page writes its hash.
    if (tabId !== "screens") window.DanaScreens?.hide(tabId);
    if (tabId !== "now" && tabId !== "screens") window.DanaIdeas.leave(tabId);
    // Trigger screen data loading
    if (tabId !== "debug") stopDebugPolling();
    switchPanels(tabId, arg);
    if (tabId === "review") window.DanaReview?.show(); else window.DanaReview?.hide();
    if (tabId === "briefing") window.DanaBriefing?.show(arg); else window.DanaBriefing?.hide();
    if (tabId === "usage") window.DanaUsage?.show(); else window.DanaUsage?.hide();
    if (tabId === "attention") window.DanaAttention?.show(arg); else window.DanaAttention?.hide();
    if (tabId === "actions") window.DanaActions?.show(); else window.DanaActions?.hide();
    if (tabId === "addons") window.DanaAddons?.show(); else window.DanaAddons?.hide();
    if (tabId === "devices") window.DanaDevices?.show(); else window.DanaDevices?.hide();
    if (tabId === "connector") window.DanaConnector?.show(); else window.DanaConnector?.hide();
    if (tabId === "household") window.DanaHousehold?.show(); else window.DanaHousehold?.hide();
    if (tabId === "screens") window.DanaScreens?.show(arg, previousTab);
    if (tabId === "settings") showSettings(arg);
    if (tabId === "more") { nav.editing = false; renderMoreScreen(); afterNavDrawn(); }
    if (tabId === "now") { showNow(); window.DanaDemo?.refresh(); } else hideNow();
    if (tabId === "debug") { loadDebugData(); startDebugPolling(); }
    else if (tabId === "chat") {
        const chatMessagesEl = document.getElementById("chat-messages");
        if (chatMessagesEl) chatMessagesEl.scrollTop = chatMessagesEl.scrollHeight;
    }
    paintDock();
    refreshIcons();
}

/** Opens a core screen or an addon page by id (`arg` reaches the page's mount). */
function openScreen(id, arg = null) {
    // "/chat/<session id>" (a live activity's open): that session in the chat.
    if (id === "chat" && arg) { window.danaOpenSession(arg); return Promise.resolve(true); }
    // A place in the Library that is an add-on's screen: "screens/<addon>/<id>".
    if (id.startsWith("screens/")) { switchTab("screens", id); return Promise.resolve(true); }
    if (id === "ideas") { window.DanaIdeas.open(arg || ""); return Promise.resolve(true); }   // a page of the Day (app-ideas.js)
    if (CORE_SCREENS.includes(id)) { switchTab(id, arg); return Promise.resolve(true); }
    return openPanelById(id, arg);
}

// A chat about something (a notification, a person, a review) opens here: in the pane when it shows.
// `words`: put in the empty composer, for the user to send.
window.danaOpenSession = (sid, words = "") => {
    if (chatPaneOn()) openConversation(); else switchTab("chat");
    loadSession(sid);
    if (!words || !chatTextInput || chatTextInput.value.trim()) return;
    chatTextInput.value = words;
    updateComposer();
    chatTextInput.focus();
};
window.danaSwitchTab = openScreen;
// Back to the screen shown before this one (a full-screen moment's close: the briefing, the weekly review).
window.danaBack = () => openScreen(previousTab && previousTab !== activeTab && !MOMENT_SCREENS.includes(previousTab) ? previousTab : "now");

// A place in the rail or the bar opens its screen (the buttons are drawn again and again: one listener each).
for (const id of ["nav-rail", "bottom-nav"]) {
    document.getElementById(id)?.addEventListener("click", (e) => {
        const btn = e.target.closest("[data-tab]");
        if (btn) openScreen(btn.getAttribute("data-tab"));
    });
}
// A page header's back arrow that names where it goes (data-back="settings").
document.addEventListener("click", (e) => {
    const back = e.target.closest("[data-back]");
    if (back && back.dataset.back) openScreen(back.dataset.back);
});

document.getElementById("rail-brand")?.addEventListener("click", () => switchTab("now"));
document.getElementById("ask-open")?.addEventListener("click", openConversation);
// The microphone: the conversation opens listening (its own mic then says Stop); not while Dana answers.
document.getElementById("ask-mic")?.addEventListener("click", () => {
    if (assistantStreamAbort || isRecording || isCallActive) { openConversation(); return; }
    if (chatPaneWide.matches) { window.Dana.store.remove(CHAT_PANE_KEY); applyChatPane(); } else openScreen("chat");
    startVoiceRecording();
});
document.getElementById("btn-chat-pane-hide")?.addEventListener("click", hideChatPane);

applyChatPane(true);
renderNav();
