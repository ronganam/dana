/* Notifications — where Dana's messages reach you, on the Settings screen (server/docs/access.md, "Delivery
 * channels"; static/app.js says how the app's scripts fit together).
 *
 *   GET    /api/notify                 {public_key, kinds, prefs: {webpush_kinds, glance_kinds}, browsers, phone, telegram}
 *   PUT    /api/notify/prefs           {webpush_kinds?, glance_kinds?}
 *   POST   /api/notify/webpush         {subscription}    DELETE /api/notify/webpush {endpoint}
 *   POST   /api/notify/test
 *
 * "This browser" turns web push on (PushManager.subscribe with the server's key; the subscription is sent again on
 * every load so the server keeps it). On an iPhone or iPad, push works only in Dana added to the Home Screen, so a
 * Safari tab gets those steps instead of the button. Messages go to the browser when no phone reaches you, and for
 * the kinds ticked under "Also on this browser"; "On tablets and TVs" picks what room screens show.
 *
 * Also: a click on a notification (static/sw.js posts {type: "dana-open"}) opens the chat here.
 *
 * DanaNotifyCore (pure, tested by tests/test_web_notifications.mjs): the browser's support and the key's bytes.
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

  globalThis.DanaNotifyCore = { support, keyBytes };
  if (typeof document === "undefined") return;

  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  let info = null;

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
    status("This browser no longer gets Dana's messages.");
    draw();
  }

  function kindChecks(name, chosen) {
    return `<div class="nt-kinds" data-pref="${name}">${(info.kinds || []).map((k) =>
      `<label class="nt-kind"><input type="checkbox" value="${esc(k.kind)}"${chosen.includes(k.kind) ? " checked" : ""}> ${esc(k.label)}</label>`).join("")}</div>`;
  }

  async function draw() {
    const box = $("notify-box");
    if (!box || !info) return;
    const can = state();
    const sub = can === "ok" ? await current() : null;
    const where = info.phone ? "your phone" : (info.telegram ? "Telegram" : "");
    let browser;
    if (can === "ios_home_screen") {
      browser = `<p class="profile-hint">On an iPhone or iPad, Dana can notify you once it is on your Home Screen: tap Share, then `
        + `<strong>Add to Home Screen</strong>, open Dana from that icon and come back here.</p>`;
    } else if (can === "insecure") {
      browser = `<p class="profile-hint">Notifications need Dana opened over https.</p>`;
    } else if (can === "unsupported") {
      browser = `<p class="profile-hint">This browser cannot show Dana's notifications.</p>`;
    } else if (sub) {
      browser = `<div class="nt-row"><span>This browser gets Dana's messages.</span>`
        + `<button type="button" class="btn-secondary" id="notify-test">Send a test</button>`
        + `<button type="button" class="btn-secondary" id="notify-off">Turn off</button></div>`;
    } else {
      browser = `<div class="nt-row"><span>Get Dana's answers, reminders and briefings on this browser.</span>`
        + `<button type="button" class="btn-primary" id="notify-on">Turn on</button></div>`;
    }
    box.innerHTML = `<p class="profile-hint">${where ? `Dana reaches you on ${esc(where)}.` : "Nothing reaches you yet: turn this browser on, or pair your phone."}</p>`
      + browser
      + (sub && info.phone ? `<span class="settings-label">Also on this browser</span>${kindChecks("webpush_kinds", info.prefs.webpush_kinds)}` : "")
      + `<span class="settings-label">On tablets and TVs</span>${kindChecks("glance_kinds", info.prefs.glance_kinds)}`;
    $("notify-on")?.addEventListener("click", enable);
    $("notify-off")?.addEventListener("click", disable);
    $("notify-test")?.addEventListener("click", async () => {
      const r = await call("POST", "/api/notify/test");
      status(r.body && r.body.ok ? "Sent. It should show in a moment." : "The browser's push service did not take it.");
    });
    box.querySelectorAll("[data-pref]").forEach((group) => group.addEventListener("change", async () => {
      const kinds = [...group.querySelectorAll("input:checked")].map((i) => i.value);
      const r = await call("PUT", "/api/notify/prefs", { [group.dataset.pref]: kinds });
      if (r.status === 200) { info.prefs = r.body; status("Saved."); } else status("Could not save that.");
    }));
  }

  async function load() {
    if (!$("notify-box")) return;
    const r = await call("GET", "/api/notify");
    if (r.status !== 200 || !r.body) return;
    info = r.body;
    const sub = state() === "ok" ? await current() : null;
    if (sub) call("POST", "/api/notify/webpush", { subscription: sub.toJSON() });   // keep the server in step
    draw();
  }

  // A notification click while Dana is open: go to the chat (the thread, or the session the push names).
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.addEventListener("message", (e) => {
      const m = e.data || {};
      if (m.type !== "dana-open") return;
      const sid = m.data && m.data.session_id;
      if (sid && sid !== "main" && typeof window.danaOpenSession === "function") window.danaOpenSession(sid);
      else if (typeof switchTab === "function") switchTab(String(m.url || "").includes("chat") ? "chat" : "now");
    });
  }

  document.addEventListener("DOMContentLoaded", load);
})();
