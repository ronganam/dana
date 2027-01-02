/* The web app's service worker (registered by static/app.js; served by core/pages_api.py, which puts the
 * release in RELEASE: a digest of the shell's files and of every loaded addon's web/ files, so any change
 * to either is a new worker with a new cache).
 *
 * Kept, one cache per release: the shell (SHELL, fetched fresh when a release installs) and each addon
 * page's files under /addons/<name>/web/ (cached when first loaded). The page itself is network-first,
 * falling back to the last good copy offline. Everything else (the API, live streams, other pages) always
 * goes to the network: nobody's data is kept on the device. A new release's worker takes over at once and
 * deletes the older caches; the page then reloads onto it (app.js).
 *
 * Web push (core/webpush.py; turned on in Settings → Notifications, static/notifications.js): a push carries
 * {kind, title, body, tag, url, actions, data}, shown as a notification. A click focuses an open Dana window (it
 * gets {type: "dana-open", url, data} to open the chat) or opens `url`; Approve / Deny on an answer Dana waits for
 * post POST /api/followup/answer with the push's action token, then say how it went; the answers of something Dana
 * said unasked (`data.say`), and opening it, post POST /api/says/{id}.
 */
const RELEASE = "__DANA_RELEASE__";
const CACHE_NAME = `dana-${RELEASE}`;
// Pages ("/", "/shopping") are not pre-cached: they require sign-in, and an unauthenticated install would
// cache the login redirect in their place.
const SHELL = [
  "/static/styles.css",
  "/static/kit.css",
  "/static/today.css",
  "/static/tones.css",
  "/static/moments.css",
  "/static/usage.css",
  "/static/attention.css",
  "/static/actions.css",
  "/static/addons.css",
  "/static/devices.css",
  "/static/connector.css",
  "/static/household.css",
  "/static/zones.css",
  "/static/llm.css",
  "/static/backups.css",
  "/static/addon-screen.css",
  "/static/ideas.css",
  "/static/dana.js",
  "/static/app-core.js",
  "/static/app-places.js",
  "/static/app-nav.js",
  "/static/app-panels.js",
  "/static/app-cards-core.js",
  "/static/answer-ui-core.js",
  "/static/app-stream.js",
  "/static/app-thread.js",
  "/static/app-chat.js",
  "/static/app-voice.js",
  "/static/app-settings.js",
  "/static/app-debug.js",
  "/static/app-draft.js",
  "/static/app-ideas.js",
  "/static/app-now-core.js",
  "/static/app-now.js",
  "/static/app-day.js",
  "/static/tone.js",
  "/static/app-live-core.js",
  "/static/app-live.js",
  "/static/notifications.js",
  "/static/addon-screen.js",
  "/static/app.js",
  "/static/moments-core.js",
  "/static/moments.js",
  "/static/briefing.js",
  "/static/today.js",
  "/static/usage.js",
  "/static/attention.js",
  "/static/actions.js",
  "/static/addons.js",
  "/static/profile.js",
  "/static/devices.js",
  "/static/connector.js",
  "/static/dashboard-editor.js",
  "/static/household.js",
  "/static/demo.js",
  "/static/zones.js",
  "/static/llm.js",
  "/static/backups.js",
  "/static/favicon.png",
  "/static/icons/icon-192x192.png",
  "/static/icons/dana-mark.svg",
  "/static/vendor/lucide.min.js",
  "/static/vendor/marked.min.js",
  "/static/vendor/purify.min.js",
  "/static/vendor/qrcode.js",
  "/static/vendor/fonts/figtree-latin.woff2",
  "/static/vendor/fonts/figtree-latin-ext.woff2",
  "/static/vendor/fonts/noto-sans-hebrew.woff2",
  "/manifest.json"
];

// A page of the shell ("/", "/shopping"): kept for offline. Not a file opened in a tab (a project's PDF, a downloaded
// video, a debug export): nobody's data is kept on the device.
const isPage = (url, response) => !/^\/(api|media)\//.test(url.pathname)
  && (response.headers.get("Content-Type") || "").startsWith("text/html");

// Only successful, non-redirected answers are kept, so a 401 or a redirect to /login never replaces good content.
const cacheable = (response) => response && response.ok && !response.redirected && response.type === "basic";

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then((cache) => cache.addAll(SHELL.map((url) => new Request(url, { cache: "reload" }))))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((names) => Promise.all(names.filter((name) => name !== CACHE_NAME).map((name) => caches.delete(name))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  // The page: network-first so sign-in redirects and new releases apply at once; the last good copy offline.
  if (request.mode === "navigate") {
    event.respondWith(
      fetch(request)
        .then((response) => {
          if (cacheable(response) && isPage(url, response)) {
            const copy = response.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(request, copy));
          }
          return response;
        })
        .catch(() => caches.match(request))
    );
    return;
  }

  // The shell and the addon pages' files: from this release's cache, else the network (then kept).
  const shell = SHELL.includes(url.pathname);
  const addonPage = /^\/addons\/[a-z0-9_]+\/web\//.test(url.pathname);
  if (!shell && !addonPage) return;
  event.respondWith(
    caches.open(CACHE_NAME).then((cache) =>
      cache.match(request).then((hit) => hit || fetch(request).then((response) => {
        if (cacheable(response)) cache.put(request, response.clone());
        return response;
      })))
  );
});

self.addEventListener("push", (event) => {
  let msg = {};
  try { msg = event.data ? event.data.json() : {}; } catch (_) { msg = { title: "Dana", body: event.data ? event.data.text() : "" }; }
  const title = msg.title || "Dana";
  event.waitUntil(self.registration.showNotification(title, {
    body: msg.body || "",
    tag: msg.tag || undefined,
    renotify: Boolean(msg.tag),
    icon: "/static/icons/icon-192x192.png",
    badge: "/static/icons/icon-192x192.png",
    actions: Array.isArray(msg.actions) ? msg.actions.slice(0, 2) : [],
    data: { url: msg.url || "/", kind: msg.kind || "", ...(msg.data || {}) },
  }));
});

async function answer(data, action) {
  try {
    const r = await fetch("/api/followup/answer", {
      method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token: data.action_token, session_id: data.session_id, call_id: data.call_id, action }),
    });
    const body = await r.json().catch(() => ({}));
    const text = r.ok ? (action === "approve" ? "Approved. Dana is on it." : "Denied.") : (body.message || "That didn't work.");
    await self.registration.showNotification("Dana", { body: text, tag: `dana-${data.session_id || "main"}`, icon: "/static/icons/icon-192x192.png" });
  } catch (_) {
    await self.registration.showNotification("Dana", { body: "No connection. Open Dana to answer.", icon: "/static/icons/icon-192x192.png" });
  }
}

/** An answer to something Dana said unasked ("Useful", "Less like this": docs/speak.md). */
async function answerSay(say, given) {
  let text = "No connection. Open Dana to answer.";
  try {
    const r = await fetch(`/api/says/${encodeURIComponent(say.id)}`, {
      method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ answer: given }),
    });
    const body = await r.json().catch(() => ({}));
    text = body.message || body.error || (r.ok ? "" : "That didn't work.");
    if (r.ok && given !== "less") return;
  } catch (_) { /* said below */ }
  if (text && given !== "open") await self.registration.showNotification("Dana", { body: text, tag: `say-${say.id}`, icon: "/static/icons/icon-192x192.png" });
}

async function openDana(data) {
  const url = new URL(data.url || "/", self.location.origin).href;
  const open = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
  for (const client of open) {
    if (new URL(client.url).origin !== self.location.origin) continue;
    client.postMessage({ type: "dana-open", url: data.url || "/", data });
    return client.focus();
  }
  return self.clients.openWindow(url);
}

self.addEventListener("notificationclick", (event) => {
  const data = event.notification.data || {};
  event.notification.close();
  if ((event.action === "approve" || event.action === "deny") && data.action_token) {
    event.waitUntil(answer(data, event.action));
    return;
  }
  if (data.say && event.action.startsWith("say:")) {
    event.waitUntil(answerSay(data.say, event.action.slice(4)));
    return;
  }
  event.waitUntil(data.say ? Promise.all([openDana(data), answerSay(data.say, "open")]) : openDana(data));
});
