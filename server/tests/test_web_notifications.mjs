/**
 * Settings → Notifications' pure part (static/notifications.js, DanaNotifyCore): the other browsers that get Dana's
 * messages, without this one, each with its Remove and its name escaped; nothing when there are none.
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

process.exit(failed ? 1 : 0);
