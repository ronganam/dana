/* The web app — the Settings screen (static/app.js says how the app's scripts fit together).
 *
 * Settings is a hub (server/docs/web-design.md, "Settings"): its first screen lists the settings pages (Profile &
 * zones, Notifications, Hidden cards, Theme & display, Model, Backups) and the admin screens (Add-ons, Devices, Connected apps,
 * Household, Usage, Needs attention, What Dana did, Debug) as grouped rows. A settings page (#settings/<page>) shows its
 * cards under the page header with the back arrow to the hub, each card as sections (a title, then one group:
 * zones.css, "Settings pages"); the admin screens are screens of their own.
 *
 * The theme of this browser: Like the day (the default: light, and dark at night), System, Dark or Light
 * (static/tone.js, which applies it before the first paint). The browser signs in with its session
 * cookie (/login), so the web keeps no server address or token.
 */

// Theme: html[data-theme] and html[data-tone] (static/tone.js).
const themeChoices = document.getElementById("settings-theme");
const readTheme = () => window.danaTheme.get();
function applyTheme(choice) {
    themeChoices?.querySelectorAll("[data-theme-choice]").forEach(b => {
        const on = b.dataset.themeChoice === choice;
        b.classList.toggle("active", on);
        b.setAttribute("aria-checked", String(on));
    });
    if (typeof wakeSphere === "function") wakeSphere();
    paintSettingsHub();
}
themeChoices?.addEventListener("click", (e) => {
    const b = e.target.closest("[data-theme-choice]");
    if (!b) return;
    window.danaTheme.set(b.dataset.themeChoice);
    applyTheme(b.dataset.themeChoice);
});

// ── The hub ──
const SETTINGS_PAGES = {
    profile: { title: "Profile & zones", cards: ["profile-card", "zones-card"] },
    notifications: { title: "Notifications", cards: ["notify-card"] },
    hidden: { title: "Hidden cards", cards: ["hidden-card"] },
    display: { title: "Theme & display", cards: ["theme-card"] },
    model: { title: "Model", cards: ["llm-card"] },
    backups: { title: "Backups", cards: ["backups-card"] },
};
const THEME_WORDS = { day: "Like the day", system: "Follows the system", dark: "Dark", light: "Light" };

/** The hub's rows that depend on who is signed in (Household, Debug, Backups) and the theme's word. */
function paintSettingsHub() {
    const me = (typeof panelHost !== "undefined" && panelHost.me) || null;
    const can = (c) => Boolean(me && Array.isArray(me.capabilities) && me.capabilities.includes(c));
    document.getElementById("settings-row-debug")?.classList.toggle("hidden", !can("manage_server"));
    const backups = document.getElementById("backups-card");
    document.getElementById("settings-row-backups")?.classList.toggle("hidden", !backups || backups.classList.contains("hidden"));
    const theme = document.getElementById("settings-theme-now");
    if (theme) theme.textContent = THEME_WORDS[readTheme()] || THEME_WORDS.system;
}

/** Shows the hub, or one settings page (`page`: a key of SETTINGS_PAGES). */
function showSettings(page) {
    const panel = document.getElementById("panel-settings");
    if (!panel) return;
    const def = page && Object.prototype.hasOwnProperty.call(SETTINGS_PAGES, page) ? SETTINGS_PAGES[page] : null;
    panel.dataset.view = def ? page : "hub";
    document.getElementById("settings-head")?.classList.toggle("page-header", Boolean(def));
    const back = document.getElementById("settings-back");
    if (back) back.hidden = !def;
    document.getElementById("settings-title").textContent = def ? def.title : "Settings";
    panel.querySelectorAll(".settings-card").forEach(c => c.classList.toggle("on-view", Boolean(def && def.cards.includes(c.id))));
    if (/^#settings/.test(location.hash)) history.replaceState(null, "", location.pathname + (def ? `#settings/${page}` : "#settings"));
    if (page === "hidden") loadHidden();   // app-now.js
    paintSettingsHub();
    panel.querySelector(".settings-container")?.scrollTo?.(0, 0);
}

document.getElementById("settings-hub")?.addEventListener("click", (e) => {
    const go = e.target.closest("[data-settings-go]");
    if (go) { window.danaSwitchTab?.("settings", go.dataset.settingsGo); return; }
    const screen = e.target.closest("[data-screen]");
    if (screen) window.danaSwitchTab?.(screen.dataset.screen);
});

applyTheme(readTheme());
// /#settings and /#settings/<page> open here.
(() => {
    const m = /^#settings(?:\/([a-z]+))?$/.exec(location.hash);
    if (m) setTimeout(() => window.danaSwitchTab?.("settings", m[1] || null), 0);
})();
