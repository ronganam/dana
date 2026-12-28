/* The web app (static/index.html) — starts it: opens the Day (Chat for `#chat`), lists the user's addon pages,
 * registers the service worker.
 *
 * The shell is classic scripts sharing one global scope, no build step, one area each:
 *   dana.js          the SDK addon pages are written against (Dana.panel; tested by test_web_panels.mjs)
 *   app-core.js      shared state and helpers
 *   app-places.js    the navigation's places, pure: primary / rest / core, what fits, Library's dot
 *                    (tested by test_web_places.mjs)
 *   app-nav.js       the rail / bottom bar / Library / the dock and Edit, switchTab, the core screens and the
 *                    core pieces pages host
 *   app-panels.js    addons' pages: the navigation from GET /api/addons, loading, mount / unmount
 *                    (its pure part is tested by test_web_panels.mjs)
 *   app-cards-core.js the cards the Day and the conversation share: approval card, step line, suggestions
 *                    (pure: DanaCards, tested by test_web_cards.mjs)
 *   answer-ui-core.js answers with UI: a reply's charts, lists, tables, facts and buttons
 *                    (pure: DanaAnswerUi, tested by test_web_answer_ui.mjs)
 *   app-stream.js    the assistant stream client (its run model is pure, tested by test_web_stream.mjs)
 *   app-thread.js    the shared conversation's memory line (pure, tested by test_web_thread.mjs)
 *                    and the open chat's cost
 *   app-chat.js      the Chat screen and its chats sidebar
 *   app-ideas.js     what Dana suggests, a page of the Day: DanaIdeas (tested by test_web_ideas.mjs)
 *   app-now-core.js  the Day's pure part: DanaNow (tested by test_web_now.mjs)
 *   app-now.js       the Day, the screen the app opens on
 *   app-live-core.js live activities' pure part: DanaLive (tested by test_web_live.mjs)
 *   app-live.js      the Day's live activities
 *   app-voice.js     the orb, voice messages, realtime calls
 *   app-settings.js, app-debug.js   one screen each
 *   addon-screen.js  the screens add-ons describe as data, `/screens/<addon>/<id>` (tested by test_web_screens.mjs)
 *   app.js           this file, last
 * index.html loads them in this order, `defer`, before the self-contained core screens (moments.js with
 * moments-core.js, briefing.js, today.js,
 * usage.js, addons.js, profile.js, devices.js, household.js, demo.js, zones.js, llm.js, backups.js): Chat is open and window.danaSwitchTab is set before any of those asks
 * for its own tab (`#briefing`, `#addons`). While it loads, a script only uses what the scripts before it
 * declared; functions may call any of them later. Addon pages are not listed here: each addon ships its
 * own from its web/ folder (server/docs/writing-an-addon.md, "Pages"). A new shell file goes in
 * index.html and in sw.js's SHELL list.
 */

// ══════════════════════════════════════════════════════════════════════
// INITIALIZATION
// ══════════════════════════════════════════════════════════════════════
if (routeOf(location.pathname, location.hash) === "chat") openScreen("chat", routeArgOf(location.pathname, location.hash));   // "/chat/<id>": that chat
else if (window.DanaScreens?.here()) openScreen("screens", window.DanaScreens.here());   // "/screens/<addon>/<id>"
else if (window.DanaIdeas.here() !== null) window.DanaIdeas.open(window.DanaIdeas.here());   // "/ideas", "/ideas/<id>": a page of the Day
else switchTab("now");
refreshIcons();
startPanels();

// A user who has not finished the first-run wizard (a new user's first sign-in, or the admin setup mode
// made) goes to it; it picks up at the step they reached (static/setup.js, server/docs/devices.md).
fetch("/api/wizard", { cache: "no-store", credentials: "same-origin" })
    .then(r => (r.ok ? r.json() : null))
    .then(w => { if (w && !w.finished) location.replace("/setup"); })
    .catch(() => { /* offline: stay */ });

// The service worker (sw.js) keeps the shell and the addon pages' files for offline use, one cache per
// release. When a new release's worker takes over a page that an older one served, the page reloads so
// the shell and the pages it loads are of one release; while someone is typing it only offers to.
if ("serviceWorker" in navigator) {
    const hadWorker = Boolean(navigator.serviceWorker.controller);
    navigator.serviceWorker.addEventListener("controllerchange", () => {
        if (!hadWorker) return;
        const typing = document.activeElement && /^(INPUT|TEXTAREA)$/.test(document.activeElement.tagName)
            && document.activeElement.value;
        if (!typing) { location.reload(); return; }
        const toast = document.getElementById("app-toast");
        if (!toast) return;
        toast.innerHTML = `Dana was updated <button type="button">Reload</button>`;
        toast.querySelector("button").addEventListener("click", () => location.reload());
        toast.classList.remove("hidden");
    });
    navigator.serviceWorker.register("/sw.js").catch(err => console.warn("[dana] no service worker", err));
}
