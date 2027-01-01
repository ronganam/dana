/* What the service worker (static/sw.js) keeps of the pages opened: the shell for offline, never a person's files.
 * Run: node tests/test_web_offline.mjs
 */
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const SERVER = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
let failed = 0;
const check = (name, ok, detail = "") => {
  console.log(`[${ok ? "PASS" : "FAIL"}] ${name}${ok ? "" : ` ${JSON.stringify(detail)}`}`);
  if (!ok) failed += 1;
};

const ORIGIN = "https://dana.example.com";
const handlers = {}, kept = new Map();
let online = true;
const answers = {
  "/": "text/html; charset=utf-8", "/shopping": "text/html; charset=utf-8",
  "/api/entries/e1/files/f1": "application/pdf", "/media/clip.mp4": "video/mp4", "/api/debug/export": "text/html; charset=utf-8",
  "/other.txt": "text/plain",
};
const cache = { put: async (request, response) => { kept.set(new URL(request.url).pathname, response); }, match: async () => undefined };
vm.runInNewContext(fs.readFileSync(path.join(SERVER, "static/sw.js"), "utf8"), {
  self: { addEventListener: (type, fn) => { handlers[type] = fn; }, location: { origin: ORIGIN } },
  caches: { open: async () => cache, match: async (request) => kept.get(new URL(request.url).pathname) },
  fetch: async (request) => {
    if (!online) throw new TypeError("offline");
    const response = new Response("its text", { headers: { "Content-Type": answers[new URL(request.url).pathname] } });
    Object.defineProperty(response, "type", { value: "basic" });
    return response;
  },
  URL, Request, Response, console,
});

const open = async (pathname) => {
  let answer;
  handlers.fetch({ request: { method: "GET", mode: "navigate", url: ORIGIN + pathname }, respondWith: (p) => { answer = p; } });
  const response = await answer;
  await new Promise((done) => setTimeout(done, 5));
  return response;
};

for (const pathname of Object.keys(answers)) check(`online: ${pathname} opens`, (await open(pathname)).ok);
check("kept: the app's own pages and nothing else", [...kept.keys()].sort().join() === "/,/shopping", [...kept.keys()]);
online = false;
check("offline: the app and the shopping list still open", (await open("/"))?.ok && (await open("/shopping"))?.ok);
check("offline: a file opened before is not there", (await open("/api/entries/e1/files/f1")) === undefined);

console.log(failed ? `${failed} check(s) failed` : "All checks passed");
process.exit(failed ? 1 : 0);
