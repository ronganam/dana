/*
 * A prepared answer on the web (static/app-draft.js, DanaDraft): the block from the server's own fixture (tests/fixtures/loops_web.json) drawn as text only, what the user typed kept while pages redraw, by answer, and over a newer block; an older poll changes nothing; what each answer of the server does (sent, answered, moved on, failed, gone, no connection); the day's card and the Open loops page host it.
 *
 * Run: bin/test test_web_draft
 */
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const SERVER = path.join(here, "..");
const read = (f) => fs.readFileSync(path.join(SERVER, f), "utf8");
let pass = 0;
const failures = [];
function check(name, ok, detail = "") {
  if (ok) pass++; else failures.push(name);
  console.log(`[${ok ? "PASS" : "FAIL"}] ${name}${ok || !detail ? "" : ` — ${detail}`}`);
}

const sb = { console };
vm.createContext(sb);
vm.runInContext(read("static/app-draft.js"), sb);
vm.runInContext(read("static/app-now-core.js"), sb);
const D = sb.DanaDraft;
const CARD = JSON.parse(read("tests/fixtures/loops_web.json")).now_card;
const BLOCK = CARD.blocks[0].options[0].draft;
const later = (more) => ({ ...BLOCK, made_at: "2026-12-05T11:30:00+00:00", ...more });

// --- Drawn --------------------------------------------------------------------------------------
const html = D.html(BLOCK);
check("the fixture's block: whom it goes to and where, the first answer in the field, both answers, what is missing, both buttons",
  html.includes("To <bdi>Dor Example</bdi> on WhatsApp") && />Yes, I looked at them last night\. The kitchen<\/textarea>/.test(html) && html.includes('dir="auto"')
  && (html.match(/data-draft-pick/g) || []).length === 2 && html.includes("You need to add: <bdi>what you think of the kitchen</bdi>")
  && />Send<\/button>/.test(html) && /data-draft-more>Write another<\/button>/.test(html), html);
const one = D.html({ ...BLOCK, loop_id: "one", options: [{ label: "", text: "ok" }], missing: [], note: "" });
check("one answer: no switch, nothing missing", !one.includes("dn-seg") && !one.includes("You need to add") && !one.includes("data-draft-find"));
check("what the user has that day shows with the answer, as text", D.html({ ...BLOCK, loop_id: "n", note: "Tomorrow: 09:00–11:30 <b>Dentist</b>" }).includes("Tomorrow: 09:00–11:30 &lt;b&gt;Dentist") && !one.includes("dn-draft-note"));
check("with something missing, Dana can be asked to find it", />Ask Dana to find it<\/button>/.test(html));
const evil = D.html({ ...BLOCK, loop_id: '"><img src=x>', to: "<b>Dor</b>", options: [{ label: "<i>", text: "</textarea><script>x</script>" }], missing: ["<u>"] });
check("the words of others and the model's are text, never markup", !/<img|<b>|<i>|<script|<u>/.test(evil), evil);
check("nothing to draw without an answer", D.html(null) === "" && D.html({ ...BLOCK, options: [] }) === "");
check("the day's card finds its answers; a card without any has none",
  sb.DanaNow.draftsOf(CARD).length === 1 && sb.DanaNow.draftsOf({ blocks: [{ type: "draft", loop_id: "x" }] }).length === 1 && sb.DanaNow.draftsOf({ blocks: [{ type: "text", text: "x" }] }).length === 0);

// --- What is typed stays ----------------------------------------------------------------------------
let d = D.take(undefined, BLOCK);
d.texts[0] = "Yes! I love the kitchen";
check("the same block again (a poll): the words typed stay", D.take(d, { ...BLOCK }) === d && D.view(d).text === "Yes! I love the kitchen");
d.picked = 1;
check("the other answer is as it was written", D.view(d).text === "Not yet, I'll look tonight");
d.picked = 0;
let newer = D.take(d, later({ options: [{ label: "Yes", text: "Both of us will come" }] }));
check("a newer block: the user's own words stay in the field", D.view(newer).text === "Yes! I love the kitchen" && newer.block.made_at === "2026-12-05T11:30:00+00:00");
newer = D.take(D.take(undefined, BLOCK), later({ options: [{ label: "Yes", text: "Both of us will come" }] }));
check("… and an answer nobody changed gives way to the newer one", D.view(newer).text === "Both of us will come");
check("an older poll that was on its way changes nothing", D.take(newer, BLOCK) === newer);
d.texts[0] = "  ";
check("an empty field can't be sent", D.view(d).canSend === false && D.view(newer).canSend === true);

// --- What the server answered -------------------------------------------------------------------------
const typed = { ...D.take(undefined, BLOCK), texts: ["My own words"], busy: "send" };
let o = D.outcome(typed, "send", 200, { ok: true, message: "Sent to Dor Example" });
check("sent: the block goes, the host says so", o.state === null && o.tell.outcome === "sent" && o.tell.message === "Sent to Dor Example");
o = D.outcome(typed, "send", 409, { ok: false, error: "You already answered Dor Example.", code: "answered" });
check("answered elsewhere: the block goes, with the server's sentence", o.state === null && o.tell.outcome === "answered" && o.tell.message.startsWith("You already"));
o = D.outcome(typed, "send", 409, { ok: false, error: "Dor Example wrote more. Read it before you send.", code: "moved_on", block: later({}) });
check("they wrote more: the new block, the words typed, the sentence beside them; the page is read again for the message",
  o.state.block.made_at === later({}).made_at && D.view(o.state).text === "My own words" && o.state.error.includes("wrote more") && !o.state.busy && o.tell.outcome === "changed");
o = D.outcome(typed, "send", 503, { ok: false, error: "WhatsApp did not take the message. Nothing was sent." });
check("it failed: the words stay and the reason shows", o.tell === null && D.view(o.state).text === "My own words" && D.view(o.state).canSend && o.state.error.startsWith("WhatsApp did not"));
o = D.outcome(typed, "send", 0, null);
check("no answer from Dana: it may have been sent, the words stay", /may have been sent/.test(o.state.error) && D.view(o.state).text === "My own words");
o = D.outcome(typed, "send", 404, { ok: false, error: "This question is gone." });
check("the question is gone: the block goes", o.state === null && o.tell.outcome === "gone");
o = D.outcome({ ...typed, busy: "more" }, "more", 200, { ok: true, message: "Here is another one", block: later({ options: [{ label: "", text: "Another" }] }) });
check("write another: the new one takes the field, also over typed words", D.view(o.state).text === "Another" && o.tell.outcome === "changed");

// --- Where it is ----------------------------------------------------------------------------------------
const index = read("static/index.html");
check("the page loads it before the day's screen, and the service worker keeps it",
  index.indexOf("app-draft.js") > 0 && index.indexOf("app-draft.js") < index.indexOf("app-now.js") && read("static/sw.js").includes('"/static/app-draft.js"'));
check("the day's card and the Open loops page draw it and read again after it", ["static/app-now.js", "addons/phone/web/loops.js"].every((f) =>
  /(DanaDraft|A\.draft)\.html\(/.test(read(f)) && read(f).includes('addEventListener("dana:draft"')));

console.log(`\n${pass}/${pass + failures.length} passed`);
if (failures.length) process.exit(1);
