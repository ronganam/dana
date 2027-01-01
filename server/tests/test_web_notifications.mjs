/**
 * Settings → Notifications' pure part (static/notifications.js, DanaNotifyCore): the other browsers that get Dana's
 * messages, without this one, each with its Remove and its name escaped; nothing when there are none. And the page:
 * a Remove the server had nothing for is not called done.
 *
 * Run: bin/test test_web_notifications
 */

import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const SERVER = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const sandbox = { console, URL, atob, Uint8Array };
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(SERVER, "static/notifications.js"), "utf8"), sandbox);
const N = sandbox.DanaNotifyCore;

let failed = 0;
function check(name, cond, detail = "") {
    console.log(`[${cond ? "PASS" : "FAIL"}] ${name}${cond ? "" : ` — ${detail}`}`);
    if (!cond) failed++;
}

const browsers = [
    { id: "a1", browser: "Firefox on Linux", created_at: "2026-12-01T10:00:00+00:00", last_ok_at: null },
    { id: "b2", browser: "<img src=x>", created_at: "2026-11-01T10:00:00+00:00", last_ok_at: "2026-12-20T10:00:00+00:00" },
];
const html = N.otherBrowsers(browsers, "a1");
check("this browser is left out, the other has its Remove", !html.includes("a1") && html.includes('data-forget="b2"'), html);
check("a browser's name is escaped", html.includes("&lt;img src=x&gt;") && !html.includes("<img"), html);
check("this browser unknown (push is off here): all are listed", N.otherBrowsers(browsers, null).split("data-forget").length === 3);
check("none besides this one: nothing", N.otherBrowsers([browsers[0]], "a1") === "" && N.otherBrowsers(undefined, null) === "");

// The page on a list read before the laptop's subscription changed: its Remove finds nothing on the server.
const elements = {};
const button = { dataset: { forget: "b2" }, addEventListener: (_, fn) => { button.click = fn; } };
for (const id of ["notify-box", "notify-status"]) {
    elements[id] = { innerHTML: "", textContent: "", querySelectorAll: (q) => (q === "[data-forget]" ? [button] : []) };
}
let listed = [{ ...browsers[1], browser: "Old list" }], removed = { ok: false }, ready = null;
const page = {
    console, URL, atob, Uint8Array, navigator: { userAgent: "Firefox" },
    document: { getElementById: (id) => elements[id] || null, addEventListener: (_, fn) => { ready = fn; } },
    fetch: async (url, { method }) => ({ status: 200, json: async () => (method === "DELETE" ? removed
        : { kinds: [], prefs: { webpush_kinds: [], glance_kinds: [] }, browsers: listed }) }),
};
page.window = { isSecureContext: true };
vm.createContext(page);
vm.runInContext(fs.readFileSync(path.join(SERVER, "static/notifications.js"), "utf8"), page);
await ready();
listed = [{ ...browsers[1], id: "b3", browser: "New list" }];
await button.click();
check("Remove that removed nothing: says so and reads the list again",
    elements["notify-status"].textContent.startsWith("Nothing was removed") && elements["notify-box"].innerHTML.includes("New list"),
    elements["notify-status"].textContent);
removed = { ok: true };
button.dataset.forget = "b3";
await button.click();
await new Promise((done) => setTimeout(done, 5));
check("Remove that removed it: the row goes", elements["notify-status"].textContent === "That browser no longer gets Dana's messages."
    && !elements["notify-box"].innerHTML.includes("New list"), elements["notify-status"].textContent);

process.exit(failed ? 1 : 0);
