/* Notifications — where Dana's messages reach you, on the Settings screen (server/docs/access.md, "Delivery
 * channels"; static/app.js says how the app's scripts fit together).
 *
 *   GET    /api/notify                 {public_key, kinds, prefs: {webpush_kinds, glance_kinds}, browsers, phone, telegram}
 *   PUT    /api/notify/prefs           {webpush_kinds?, glance_kinds?}
 *   POST   /api/notify/webpush         {subscription} → {id}    DELETE /api/notify/webpush {endpoint?, id?}
 *   POST   /api/notify/test
 *
 * "This browser" turns web push on (PushManager.subscribe with the server's key; the subscription is sent again on
 * every load so the server keeps it). On an iPhone or iPad, push works only in Dana added to the Home Screen, so a
 * Safari tab gets those steps instead of the button. Messages go to the browser when no phone reaches you, and for
 * the kinds ticked under "Also on this browser"; "On tablets and TVs" picks what room screens show. "Other
 * browsers" lists the rest that get them, each with Remove.
 *
 * Also: a click on a notification (static/sw.js posts {type: "dana-open"}) opens what it names here: a Dana path
 * (a `dana_reply`'s `open`: `/jobs/12` opens the job, `/chat/<id>` that chat), the briefing
 * (`/#briefing`) full screen, else the chat.
 *
 * DanaNotifyCore (pure, tested by tests/test_web_notifications.mjs): the browser's support, the key's bytes, the
 * Dana path a push opens and the other browsers' rows.
 */
(() => {
  "use strict";

  /** What this browser can do: "ok", "ios_home_screen" (an iPhone / iPad Safari tab: add to the Home Screen
   *  first), "unsupported" (no service worker, Push API or notifications), "insecure" (not https). */
  function support({ ua = "", standalone = false, secure = true, hasPush = true } = {}) {
    const ios = /iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && /Mobile\//.test(ua));
    if (ios && !standalone) return "ios_home_screen";
    if (!secure) return "insecure";
    return hasPush ? "ok" : "unsupported";
  }

  /** The bytes of a base64url key (PushManager.subscribe's applicationServerKey). */
  function keyBytes(b64u) {
    const s = String(b64u || "").replace(/-/g, "+").replace(/_/g, "/");
    const bin = atob(s + "=".repeat((4 - (s.length % 4)) % 4));
    return Uint8Array.from(bin, (c) => c.charCodeAt(0));
  }

  /** The Dana path a push opens (a `dana_reply`'s `open`, server/docs/jobs.md "Core pieces" 4: `/jobs/12`), from
   *  its data or its url; null for the root, a hash route or anything that is no Dana path. "/chat/<id>" is one too
   *  (that chat). */
  function pushPath(url, data) {
    for (const s of [data && data.open, url]) {
      const p = String(s || "").trim();
      if (/^\/screens\/[a-z][a-z0-9_]*\/[a-z][a-z0-9_-]*(?:\?[^\s#]*)?$/.test(p)) return p;   // an add-on's screen
      if (/^\/[a-z][a-z0-9_-]*(?:\/[A-Za-z0-9_%-]+)?\/?$/.test(p)) return p.replace(/\/$/, "");
    }
    return null;
  }

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  /** The rows of the browsers (`GET /api/notify` `browsers`) that get Dana's messages besides this one (`mine`: its
   *  id, or null), each with Remove; "" when there are none. */
  function otherBrowsers(browsers, mine) {
    const day = (iso) => { const t = Date.parse(iso || ""); return Number.isFinite(t) ? new Date(t).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : ""; };
    const rows = (browsers || []).filter((b) => b.id !== mine).map((b) => {
      const said = b.last_ok_at ? `Last message ${day(b.last_ok_at)}` : `Turned on ${day(b.created_at)}`;
      return `<div class="dn-item nt-row"><span class="dn-item-lead"><i data-lucide="globe"></i></span>
        <span class="dn-item-text"><span class="dn-item-title">${esc(b.browser || "Browser")}</span><span class="dn-item-sub">${esc(said)}</span></span>
        <span class="dn-item-trail"><button type="button" class="btn-ghost-danger" data-forget="${esc(b.id)}" aria-label="Remove ${esc(b.browser || "browser")}">Remove</button></span></div>`;
    });
    return rows.length ? `<div class="dn-group">${rows.join("")}</div>` : "";
  }

  globalThis.DanaNotifyCore = { support, keyBytes, pushPath, otherBrowsers };
  if (typeof document === "undefined") return;

  const $ = (id) => document.getElementById(id);
  let info = null, mine = null;   // mine: this browser's id among info.browsers

  async function call(method, path, body) {
    const r = await fetch(path, { method, credentials: "same-origin", cache: "no-store",
      headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
    let out = null;
    try { out = await r.json(); } catch (_) { /* empty */ }
    return { status: r.status, body: out };
  }

  const state = () => support({
    ua: navigator.userAgent,
    standalone: window.matchMedia?.("(display-mode: standalone)").matches || navigator.standalone === true,
    secure: window.isSecureContext,
    hasPush: "serviceWorker" in navigator && "PushManager" in window && "Notification" in window,
  });

  async function registration() {
    return "serviceWorker" in navigator ? navigator.serviceWorker.ready : null;
  }

  async function current() {
    try {
      const reg = await registration();
      return reg ? await reg.pushManager.getSubscription() : null;
    } catch (_) { return null; }
  }

  function status(text) { const el = $("notify-status"); if (el) el.textContent = text || ""; }

  async function enable() {
    status("");
    const perm = await Notification.requestPermission();
    if (perm !== "granted") return status("Notifications are blocked for Dana in this browser's settings.");
    try {
      const reg = await registration();
      const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(info.public_key) });
      const r = await call("POST", "/api/notify/webpush", { subscription: sub.toJSON() });
      if (r.status !== 200) throw new Error((r.body && r.body.message) || `HTTP ${r.status}`);
      mine = r.body.id;
      status("This browser gets Dana's messages now.");
    } catch (e) {
      status(`Could not turn it on: ${e.message || e}`);
    }
    draw();
  }

  async function disable() {
    const sub = await current();
    if (sub) {
      await call("DELETE", "/api/notify/webpush", { endpoint: sub.endpoint });
      try { await sub.unsubscribe(); } catch (_) { /* gone already */ }
    }
    info.browsers = (info.browsers || []).filter((b) => b.id !== mine);
    mine = null;
    status("This browser no longer gets Dana's messages.");
    draw();
  }

  /** A group of the kinds, one row each with its switch at the end (a checkbox; the change saves at once). */
  function kindChecks(name, chosen) {
    return `<div class="dn-group nt-kinds" data-pref="${name}">${(info.kinds || []).map((k) =>
      `<label class="dn-item nt-kind"><span class="dn-item-text"><span class="dn-item-title">${esc(k.label)}</span></span>
        <input type="checkbox" class="nt-switch" value="${esc(k.kind)}"${chosen.includes(k.kind) ? " checked" : ""}></label>`).join("")}</div>`;
  }

  const section = (title, body, support = "") => `<section class="dn-section"><div class="dn-section-head"><h2 class="dn-section-title">${esc(title)}</h2></div>
    ${support ? `<p class="profile-hint set-support">${support}</p>` : ""}${body}</section>`;

  async function draw() {
    const box = $("notify-box");
    if (!box || !info) return;
    const can = state();
    const sub = can === "ok" ? await current() : null;
    const where = info.phone ? "your phone" : (info.telegram ? "Telegram" : "");
    const row = (icon, title, sub2, trail) => `<div class="dn-group"><div class="dn-item nt-row"><span class="dn-item-lead"><i data-lucide="${icon}"></i></span>
      <span class="dn-item-text"><span class="dn-item-title">${title}</span>${sub2 ? `<span class="dn-item-sub nt-wrap">${sub2}</span>` : ""}</span>${trail ? `<span class="dn-item-trail">${trail}</span>` : ""}</div></div>`;
    const others = otherBrowsers(info.browsers, mine);
    let browser;
    if (can === "ios_home_screen") {
      browser = row("smartphone", "Add Dana to the Home Screen first", `On an iPhone or iPad, Dana can notify you once it is on your Home Screen: tap Share, then <strong>Add to Home Screen</strong>, open Dana from that icon and come back here.`);
    } else if (can === "insecure") {
      browser = row("lock", "Not available here", "Notifications need Dana opened over https.");
    } else if (can === "unsupported") {
      browser = row("bell-off", "Not available here", "This browser cannot show Dana's notifications.");
    } else if (sub) {
      browser = row("bell-ring", "On", "This browser gets Dana's messages.",
        `<button type="button" class="dn-pill small" id="notify-test">Send a test</button>
         <button type="button" class="dn-overflow" id="notify-more" title="More" aria-label="More for this browser" aria-haspopup="menu"><i data-lucide="more-horizontal"></i></button>`);
    } else {
      browser = row("bell", "Off", "Get Dana's answers, reminders and briefings on this browser.", `<button type="button" class="btn-primary" id="notify-on">Turn on</button>`);
    }
    box.innerHTML = section("This browser", browser,
        where ? `Dana reaches you on ${esc(where)}${sub || can !== "ok" ? "" : "; this browser can get them too"}.` : "Nothing reaches you yet: turn this browser on, or pair your phone.")
      + (sub && info.phone ? section("Also on this browser", kindChecks("webpush_kinds", info.prefs.webpush_kinds), "Besides your phone, these come here too.") : "")
      + (others ? section("Other browsers", others, "They get Dana's messages too. One that is still signed in turns itself on again when it opens Dana: remove it under Devices to sign it out.") : "")
      + section("On tablets and TVs", kindChecks("glance_kinds", info.prefs.glance_kinds), "What the room screens show, for everyone in the room to see.");
    try { window.lucide?.createIcons(); } catch (_) { /* ignore */ }
    $("notify-more")?.addEventListener("click", (e) => window.Dana.menu(e.currentTarget, [{ label: "Turn off for this browser", icon: "bell-off", onSelect: disable }], { label: "More for this browser" }));
    $("notify-on")?.addEventListener("click", enable);
    $("notify-test")?.addEventListener("click", async () => {
      const r = await call("POST", "/api/notify/test");
      status(r.body && r.body.ok ? "Sent. It should show in a moment." : "The browser's push service did not take it.");
    });
    box.querySelectorAll("[data-forget]").forEach((b) => b.addEventListener("click", async () => {
      const r = await call("DELETE", "/api/notify/webpush", { id: b.dataset.forget });
      if (r.status !== 200) return status("Could not remove that.");
      if (!r.body || !r.body.ok) {   // the list was old: the server has no such browser any more
        await load();
        return status("Nothing was removed: the list had changed. This is how it is now.");
      }
      info.browsers = info.browsers.filter((x) => x.id !== b.dataset.forget);
      status("That browser no longer gets Dana's messages.");
      draw();
    }));
    box.querySelectorAll("[data-pref]").forEach((group) => group.addEventListener("change", async () => {
      const kinds = [...group.querySelectorAll("input:checked")].map((i) => i.value);
      const r = await call("PUT", "/api/notify/prefs", { [group.dataset.pref]: kinds });
      if (r.status === 200) { info.prefs = r.body; status("Saved."); } else status("Could not save that.");
    }));
  }

  async function load() {
    if (!$("notify-box")) return;
    const sub = state() === "ok" ? await current() : null;
    if (sub) {   // keep the server in step, before the list names this browser
      const kept = await call("POST", "/api/notify/webpush", { subscription: sub.toJSON() });
      mine = kept.body && kept.body.id;
    }
    const r = await call("GET", "/api/notify");
    if (r.status !== 200 || !r.body) return;
    info = r.body;
    draw();
  }

  // A notification click while Dana is open: the Dana path it names (a job), the briefing, else the
  // chat (the thread, or the session the push names).
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.addEventListener("message", (e) => {
      const m = e.data || {};
      if (m.type !== "dana-open") return;
      const sid = m.data && m.data.session_id;
      const path = pushPath(m.url, m.data);
      const target = path && window.DanaLive ? window.DanaLive.openTarget(path) : null;
      const to = window.DanaMoments ? window.DanaMoments.route(m.url) : null;   // "/#briefing"
      if (target && target.type === "screen" && typeof window.danaSwitchTab === "function") {
        Promise.resolve(window.danaSwitchTab(target.id, target.arg)).then((opened) => {
          if (!opened && sid && typeof window.danaOpenSession === "function") window.danaOpenSession(sid);
        });
      } else if (to && to.screen === "briefing" && typeof window.danaSwitchTab === "function") window.danaSwitchTab(to.screen, to.arg);
      else if (sid && sid !== "main" && typeof window.danaOpenSession === "function") window.danaOpenSession(sid);
      else if (typeof switchTab === "function") switchTab(String(m.url || "").includes("chat") ? "chat" : "now");
    });
  }

  document.addEventListener("DOMContentLoaded", load);
})();
