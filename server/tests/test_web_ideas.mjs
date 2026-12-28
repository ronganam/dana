/*
 * What Dana suggests on the web (static/app-ideas.js, DanaIdeas), from the server's own fixture (tests/fixtures/ideas_web.json): the row on the Day; an idea drawn as text only, with all its step will do before the button; what the user typed kept while the day is read again; two presses make one request; what each answer of the server does; an answered idea stays as one line until a later reading.
 *
 * Run: bin/test test_web_ideas
 */
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const SERVER = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (f) => fs.readFileSync(path.join(SERVER, f), "utf8");
let pass = 0;
const failures = [];
function check(name, ok, detail = "") {
  if (ok) pass++; else failures.push(name);
  console.log(`[${ok ? "PASS" : "FAIL"}] ${name}${ok || !detail ? "" : ` — ${detail}`}`);
}

const asked = [];
let answer = null;   // resolves the request on its way
const sb = { console, setTimeout, clearTimeout,
  fetch: (url, init) => new Promise((done) => { asked.push({ url, body: JSON.parse(init.body || "{}") }); answer = (status, body) => done({ status, json: async () => body }); }) };
vm.createContext(sb);
vm.runInContext(read("static/app-ideas.js"), sb);
const D = sb.DanaIdeas, S = D.state;
const IDEAS = JSON.parse(read("tests/fixtures/ideas_web.json"));
const fresh = () => JSON.parse(JSON.stringify(IDEAS));
const NOW = Date.parse("2026-12-28T12:10:00+00:00");
const [reply, warranty, framing] = IDEAS.items;

// --- Drawn --------------------------------------------------------------------------------------
D.take(fresh());
check("the Day's row: the first idea, how many more, something new", JSON.stringify(D.row()) === JSON.stringify({ title: reply.title, more: 2, fresh: true }));
const html = D.ideaHtml(reply, true, NOW);
check("a message: whom it goes to, its words in a field, both steps, one filled button, the quiet ones",
  html.includes("To <bdi>⁨Gal⁩</bdi> on WhatsApp") && />Friday works, 19:30 at yours\?<\/textarea>/.test(html) && (html.match(/data-idea-step/g) || []).length === 2
  && (html.match(/btn-primary/g) || []).length === 1 && />Send<\/button>/.test(html) && ["ask", "later", "no"].every((b) => html.includes(`data-idea-${b}`)), html);
const remind = D.ideaHtml(framing, true, NOW);
check("anything else: all it will do stands before the button", remind.includes("Add the reminder") && remind.indexOf("Thursday, 31 December") > 0
  && remind.indexOf("Thursday, 31 December") < remind.indexOf("data-idea-do"), remind);
const page = D.ideaHtml(warranty, true, NOW);
check("something to read and nothing to do: the page, and Done", page.includes("BL-20418") && page.includes("data-idea-done") && !page.includes("btn-primary"));
check("folded: one line, with its time only when that is near", D.ideaHtml(reply, false, NOW).includes(">by 18:05<") && !D.ideaHtml(warranty, false, NOW).includes("idea-by"));
const evil = D.ideaHtml({ ...reply, title: "<img src=x>", why: "<b>", result: "<i>", steps: [{ label: "<u>", button: "<s>", text: "</textarea><script>", calls: [{ title: "Send a WhatsApp message to <q>", facts: [["<a>", "<em>"]] }] }] }, true, NOW);
check("the words of others and the model's are text, never markup", !/<(img|b|i|u|s|script|q|a|em)[ >]/.test(evil.replace(/<i data-lucide="[a-z-]+" aria-hidden="true"><\/i>/g, "")), evil);

// --- What is typed stays, and one press is one request --------------------------------------------
S.typed.set(reply.id, ["Yes! 19:30, at mine"]);
D.take(fresh());
check("the day is read again: the words typed stay", D.ideaHtml(S.rows[0], true, NOW).includes(">Yes! 19:30, at mine</textarea>"));
let one = D.doIt(reply.id);
D.doIt(reply.id);
check("pressed twice: one request, with the words of the field", asked.length === 1 && asked[0].body.id === "idea:idea1" && asked[0].body.action === "do"
  && asked[0].body.args.step === 0 && asked[0].body.args.text === "Yes! 19:30, at mine", JSON.stringify(asked));
check("on its way the button is busy", /data-idea-do data-k="do" aria-disabled="true">Sending…/.test(D.ideaHtml(S.rows[0], true, NOW)));
D.take({ ...fresh(), items: fresh().items.slice(1) });
check("a reading while it is on its way keeps it in its place", S.rows[0].id === reply.id && S.rows.length === 3);
answer(502, { ok: false, error: "WhatsApp is not connected. Nothing was sent." });
await one;
const failed = D.ideaHtml(S.rows[0], true, NOW);
check("it failed: why, the words typed and the button are there", failed.includes("Nothing was sent.") && failed.includes("Yes! 19:30, at mine") && />Send<\/button>/.test(failed));
one = D.doIt(reply.id);
answer(200, { ok: true, message: "Sent" });
await one;
check("sent: one line in its place, the next one opens, the row says what is left", D.ideaHtml(S.rows[0], false, NOW).includes("<b>Sent</b>") && S.open === warranty.id && D.row().more === 1);

// --- No ------------------------------------------------------------------------------------------
one = D.act(warranty.id, "no");
answer(200, { ok: true, message: "Gone", undo_id: "u1" });
await one;
const gone = D.ideaHtml(warranty, false, NOW);
check("no: Gone, Undo and every reason", gone.includes("<b>Gone</b>") && gone.includes("data-idea-undo") && IDEAS.reasons.every((r) => gone.includes(`data-idea-reason="${r.reason}"`)));
S.answered.get(warranty.id).at -= 60000;
D.take({ ...fresh(), items: [fresh().items[2]] });
check("… and a later reading takes it away", !S.rows.some((i) => i.id === warranty.id));
D.take(undefined);
S.answered.clear();
D.take(undefined);
check("no ideas: no row", D.row() === null && S.rows.length === 0);

// --- Words ---------------------------------------------------------------------------------------
check("no answer from Dana: it may have happened", /may have happened/.test(D.outcome("do", 0, null).error) && D.outcome("later", 0, null).error.includes("nothing changed"));
check("when she looked", D.lookedAt("2026-12-28T12:00:04+02:00", "2026-12-28T15:00:00+02:00") === "Looked at 12:00" && D.lookedAt("2026-12-27T20:30:00+02:00", "2026-12-28T15:00:00+02:00") === "Looked yesterday at 20:30"
  && D.lookedAt("2026-12-24T20:30:00+02:00", "2026-12-28T15:00:00+02:00") === "Looked on 24 December" && D.lookedAt(null, "2026-12-28").includes("hasn't"));
check("another tool's title stands as it is", D.toWhom("Move the event ‘Dentist’").join("") === "Move the event ‘Dentist’" && D.toWhom("Send an email to Maya").join("") === "To Maya by email");
const el = {};
D.briefing(el, IDEAS);
check("in the briefing: what and why, each opening its idea", (el.innerHTML.match(/data-idea-go=/g) || []).length === 3 && el.innerHTML.includes(reply.why.split(".")[0]));

const index = read("static/index.html"), sw = read("static/sw.js");
check("the page loads it before the Day, and the service worker keeps it", index.indexOf("app-ideas.js") > 0 && index.indexOf("app-ideas.js") < index.indexOf("app-now.js") && index.includes("ideas.css")
  && sw.includes('"/static/app-ideas.js"') && sw.includes('"/static/ideas.css"'));
sb.document = undefined;
vm.runInContext(read("static/notifications.js"), sb);
check("a push opens the idea it names", sb.DanaNotifyCore.pushPath("/ideas/3f2a90bc11de", {}) === "/ideas/3f2a90bc11de" && sb.DanaNotifyCore.pushPath("/ideas", null) === "/ideas");

console.log(`\n${pass}/${pass + failures.length} passed`);
if (failures.length) process.exit(1);
