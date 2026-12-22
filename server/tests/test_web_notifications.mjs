/**
 * Web notifications' pure part (static/notifications.js, DanaNotifyCore): what a browser can do (an iPhone Safari
 * tab gets the Home Screen steps, plain http can't, no Push API can't), the server key's bytes; and the wiring: the
 * Settings card in index.html, the script in the service worker's shell, sw.js showing a push and answering
 * Approve / Deny with the push's token (the fields of tests/fixtures/reply_push_web.json), the Hidden section of
 * the web Now (static/app-now.js) on its API.
 *
 * Run: bin/test test_web_notifications
 */

import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const SERVER = path.join(here, "..");
const read = (p) => fs.readFileSync(path.join(SERVER, p), "utf8");

let pass = 0;
const failures = [];
function check(name, cond, detail = "") {
    if (cond) { pass++; console.log(`[PASS] ${name}`); }
    else { failures.push(name); console.log(`[FAIL] ${name}${detail !== "" ? " — " + JSON.stringify(detail) : ""}`); }
}

const sb = { console, atob, Uint8Array };
vm.createContext(sb);
vm.runInContext(read("static/notifications.js"), sb);
const N = sb.DanaNotifyCore;
check("notifications.js sets globalThis.DanaNotifyCore (and stops there without a document)", Boolean(N && N.support && N.keyBytes));

const iphone = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1";
const ipad = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1";
const chrome = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36";
check("an iPhone Safari tab: add to the Home Screen first", N.support({ ua: iphone }) === "ios_home_screen");
check("an iPad (a desktop user agent with Mobile/): the same", N.support({ ua: ipad }) === "ios_home_screen");
check("Dana opened from the Home Screen on an iPhone: ok", N.support({ ua: iphone, standalone: true }) === "ok");
check("a desktop browser over https: ok", N.support({ ua: chrome }) === "ok");
check("plain http: insecure", N.support({ ua: chrome, secure: false }) === "insecure");
check("no Push API: unsupported", N.support({ ua: chrome, hasPush: false }) === "unsupported");

const key = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4";
const bytes = N.keyBytes(key);
check("keyBytes: a P-256 public key is 65 bytes starting 0x04", bytes.length === 65 && bytes[0] === 4 && bytes[1] === 0x25, bytes.length);
check("keyBytes: base64url without padding", Array.from(N.keyBytes("_-8")).join() === "255,239");

const index = read("static/index.html");
const sw = read("static/sw.js");
check("Settings has the Notifications card; the script loads and is in the worker's shell",
      index.includes('id="notify-box"') && index.includes('id="notify-status"')
      && index.includes('src="/static/notifications.js"') && sw.includes('"/static/notifications.js"'));
check("sw.js shows a push and handles its click", sw.includes('addEventListener("push"') && sw.includes("showNotification")
      && sw.includes('addEventListener("notificationclick"'));

const fixture = JSON.parse(read("tests/fixtures/reply_push_web.json"));
check("sw.js answers Approve / Deny with the push's token and call (fields of reply_push_web.json)",
      sw.includes("/api/followup/answer") && ["action_token", "call_id", "session_id"].every((f) => sw.includes(f)
      && f in fixture.approval) && fixture.approval.actions.includes("approve"));
// The worker, run: a press of an answer posts it, opening the message posts "open" and opens its link.
const posted = [], opened = [], shown = [], on = {};
const worker = { addEventListener: (name, f) => { on[name] = f; }, location: { origin: "https://dana.example" }, skipWaiting() {},
                 registration: { showNotification: async (title, o) => { shown.push(o.body); } },
                 clients: { matchAll: async () => [], openWindow: async (u) => { opened.push(u); } } };
vm.runInNewContext(sw, { self: worker, URL, console, caches: {}, fetch: async (url, o) => { posted.push([url, JSON.parse(o.body)]);
  return { ok: true, json: async () => ({ ok: true, message: "These are shown quietly from now on" }) }; } });
const click = async (action) => { const waits = [];
  on.notificationclick({ action, notification: { close() {}, data: { url: "/money", say: { id: "s1" } } }, waitUntil: (p) => waits.push(p) }); await Promise.all(waits); };
await click("say:less");
await click("");
check("sw.js: an answer of what Dana says unasked is posted and what it changed is said; opening it is posted too",
      JSON.stringify(posted) === JSON.stringify([["/api/says/s1", { answer: "less" }], ["/api/says/s1", { answer: "open" }]])
      && shown.length === 1 && opened.join() === "https://dana.example/money", { posted, shown, opened });
check("notifications.js uses the notify API's routes",
      ["/api/notify", "/api/notify/prefs", "/api/notify/webpush", "/api/notify/test"].every((s) => read("static/notifications.js").includes(`"${s}"`)));

check("a push opens a page, a thing in it or an add-on's screen with its params; nothing else is a path",
      N.pushPath("/", { open: "/jobs/12" }) === "/jobs/12" && N.pushPath("/screens/garden/bed?id=1") === "/screens/garden/bed?id=1"
      && ["/", "/#briefing", "https://evil.example/screens/a/b", "/screens/garden/bed?id=1#x", "/a/b/c"].every((u) => N.pushPath(u) === null));

const nowJs = read("static/app-now.js");
check("Settings lists the hidden cards on their API (bring back, fewer like this), drawn by app-now.js",
      nowJs.includes('nowEl("hidden-list")') && ["/api/now/hidden", "/api/now/hidden/restore", "/api/now/fewer"].every((s) => nowJs.includes(s)));

console.log(`\n${failures.length ? `${failures.length} check(s) failed` : "All checks passed"} (${pass} passed)`);
process.exit(failures.length ? 1 : 0);
