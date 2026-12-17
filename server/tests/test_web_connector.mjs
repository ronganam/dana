/**
 * The web Connected apps page's pure part (static/connector.js, DanaConnectorCore) on the captured payloads
 * (tests/fixtures/connector_web.json): the list renders the apps (what each sees, its level and state, use), the
 * add form's body (reads only unless chosen), the token shown once with the steps for Claude and Claude Code, the
 * "without asking" switch only on allowable tools with the PATCH it sends, core's own tools and each add-on's line
 * on what it touches as the server gives them, a held call's card (the shared DanaCards renderer, the same view
 * Now draws for it) and its answers (approved, and 409 `decided`), the record's rows with the server's titles,
 * errors at their field.
 *
 * Run: bin/test test_web_connector
 */

import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const SERVER = path.join(here, "..");

let pass = 0;
const failures = [];
function check(name, cond, detail = "") {
    if (cond) { pass++; console.log(`[PASS] ${name}`); }
    else { failures.push(name); console.log(`[FAIL] ${name}${detail ? " — " + JSON.stringify(detail) : ""}`); }
}
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);

const F = JSON.parse(fs.readFileSync(path.join(here, "fixtures/connector_web.json"), "utf8"));
const sb = { console, Number, String, JSON, Map, Set, Array, Math, Date, Object };
sb.globalThis = sb;
vm.createContext(sb);
for (const f of ["static/app-cards-core.js", "static/app-now-core.js", "static/devices.js", "static/connector.js"]) {
    vm.runInContext(fs.readFileSync(path.join(SERVER, f), "utf8"), sb);
}
const C = sb.DanaConnectorCore;
const { apps, choices } = F.apps;
const now = Date.parse("2026-12-17T09:34:00+02:00");

check("core: loads without a page (no DOM)", C && typeof C.listHtml === "function");

// --- The list ---------------------------------------------------------------------------------------
const list = C.listHtml(apps, choices, now);
check("list: one row per app, each opening it", apps.every(a => list.includes(`data-open="${a.id}"`)) && (list.match(/data-open=/g) || []).length === apps.length);
check("list: names, what each sees by title, its level in words",
      list.includes("Claude") && list.includes("Reads and acts · Tasks, Lab") && list.includes("Reads only · Tasks"));
check("list: last used and today's calls, no address (the app's own view has it)", list.includes("Used 4 min ago · 25 calls today")
      && list.includes("1 call today") && !list.includes("127.0.0.1") && !list.includes("in 7 days"));
check("used: the app's own view says where from", C.usedLine(apps[0], now) === "Last used 4 min ago from 127.0.0.1");
check("list: the state as a word", C.stateOf(apps[0]).label === "On" && C.stateOf({ ...apps[0], state: "paused" }).label === "Paused"
      && C.stateOf({ ...apps[0], state: "paused", expired: true }).label === "Expired");
check("list: never the word MCP or connection", !/MCP|connection/.test(list), list);
const empty = C.listHtml([], choices, now);
check("list: empty is one sentence and the Add action", empty.includes("dn-empty") && empty.includes("data-add-empty") && empty.includes("connected app"));
check("used: an app never used says so", C.usedLine(F.created.app, now) === "Not used yet");

// --- Adding ------------------------------------------------------------------------------------------
check("add: the body (reads only by default; name trimmed)",
      eq(C.createBody({ name: " Claude Code ", addons: ["tasks"] }), { name: "Claude Code", addons: ["tasks"], level: "read" }));
check("add: reads and acts when chosen, with an end date",
      eq(C.createBody({ name: "Claude", addons: ["tasks", "lab"], level: "act", expires: "2027-01-31" }),
         { name: "Claude", addons: ["tasks", "lab"], level: "act", expires_at: "2027-01-31" }));
const picks = C.addonPicks(choices, new sb.Set(["lab"]), "");
const addonChoices = choices.filter(c => !c.core);
check("add: only the offered add-ons (never core's own), each with the server's line on what it touches",
      (picks.match(/name="addons"/g) || []).length === addonChoices.length && addonChoices.length === choices.length - 1
      && addonChoices.every(c => c.about && picks.includes(c.about.replace(/'/g, "&#39;"))) && !picks.includes('value=""')
      && /value="lab" checked/.test(picks) && !/value="tasks" checked/.test(picks));
check("add: no add-on to pick says what the app still has, from core's own tools",
      C.addonPicks(choices.filter(c => c.core), new sb.Set(), "").includes("Get context about you"));
check("add: the level picker starts on reads only", /data-level="read" aria-checked="true"/.test(C.levelPick("read")));

const origin = "https://dana.example";
const token = C.tokenHtml(F.created, origin);
check("token: shown, with copy, and said to be shown once", token.includes(F.created.token) && token.includes('data-copy="token"') && /only this once/.test(token));
const steps = C.clientSteps(origin + "/", F.created.path, F.created.token);
check("token: Claude's steps (Settings → Connectors → Add custom connector, the address)",
      steps.address === "https://dana.example/mcp" && steps.claude.join(" ").includes("Connectors") && steps.claude.join(" ").includes("Add custom connector") && steps.claude.join(" ").includes('"API key"') && steps.claudeNote.includes("public HTTPS")
      && token.includes("https://dana.example/mcp"));
check("token: the Claude Code command", steps.claudeCode === `claude mcp add --transport http dana https://dana.example/mcp --header "Authorization: Bearer ${F.created.token}"`
      && token.includes("claude mcp add --transport http dana"));
check("token: never in the list drawn after it", !C.listHtml([...apps, F.created.app], choices, now).includes(F.created.token));

// --- What it may do ----------------------------------------------------------------------------------
const claude = apps.find(a => a.name === "Claude");
const view = C.toolsView(claude, choices);
const switches = view.flatMap(g => g.tools.filter(t => t.switch).map(t => t.name));
check("tools: core's own first, then grouped by its add-ons", eq(view.map(g => g.title), ["Dana", "Tasks", "Lab"])
      && view[0].core && view.every(g => g.about));
check("tools: the switch only on the allowable tools", eq(switches, ["lab_switch", "lab_door"]));
check("tools: each class in words", eq(Object.fromEntries(view.flatMap(g => g.tools).map(t => [t.name, t.words])), {
    get_user_context: "Reads", search: "Reads", get_today_overview: "Reads", list_live_activities: "Reads",
    get_action_status: "Reads", ask_dana: "Dana answers with this app's tools only; anything outside Dana asks you first",
    add_task: "Changes, with Undo", update_task: "Changes, with Undo", delete_task: "Always asks you first", list_places: "Reads",
    list_tasks: "Reads", list_task_groups: "Reads", lab_read: "Reads", lab_framed: "Reads", lab_fail: "Reads",
    lab_switch: "Asks you first", lab_door: "Asks you first", lab_send: "Always asks you first", lab_plan: "Always asks you first" }));
const toolsHtml = C.toolsHtml(claude, choices);
check("tools: the switches drawn on, as the app's allowed list says", (toolsHtml.match(/data-allow=/g) || []).length === 2
      && /data-allow="lab_switch" checked/.test(toolsHtml) && /Without asking: /.test(toolsHtml));
check("tools: no switch on a tool that always asks", !/data-allow="lab_send"/.test(toolsHtml) && !/data-allow="delete_task"/.test(toolsHtml));
check("allow: turning one off sends the rest", eq(C.allowBody(claude, "lab_door", false), { allowed: ["lab_switch"] }));
const tasksOnly = apps.find(a => a.name === "Tasks only");
check("allow: turning one on adds it", eq(C.allowBody({ ...claude, allowed: [] }, "lab_door", true), { allowed: ["lab_door"] }));
check("tools: at reads only, only the reading tools and no switch",
      C.toolsView({ ...claude, level: "read" }, choices).flatMap(g => g.tools).every(t => t.words === "Reads" && !t.switch)
      && !C.toolsView({ ...claude, level: "read" }, choices)[0].tools.some(t => t.name === "ask_dana"));
check("tools: core's own tools and each add-on's line drawn from the payload",
      toolsHtml.includes("Get today&#39;s overview") && toolsHtml.includes(view[1].about));
check("tools: an app without lab has no switch", !C.toolsHtml(tasksOnly, choices).includes("data-allow"));

check("settings: only what changed is sent", eq(C.changesBody(claude, { name: "Claude ", addons: new sb.Set(["lab", "tasks"]), level: "read", expires: "" }), { level: "read" })
      && eq(C.changesBody(claude, { name: "Claude (laptop)", addons: ["tasks"], level: "act", expires: "2027-02-01" }),
            { name: "Claude (laptop)", addons: ["tasks"], expires_at: "2027-02-01" }));

// --- Waiting for you ---------------------------------------------------------------------------------
const held = F.held.held;
const heldHtml = C.heldHtml(held, {});
check("held: the shared approval card, its question (which names the app that asks) and buttons",
      heldHtml.includes("dn-approval") && heldHtml.includes(`data-held="${held[0].id}"`)
      && heldHtml.includes(`Let \u2068${held[0].card.asker}\u2069 lab send?`)
      && heldHtml.includes('data-approve="yes"') && heldHtml.includes('data-approve="no"') && !heldHtml.includes("asked for this"));
const nowItem = { id: `held:${held[0].id}`, kind: "approval", card: held[0].card,
                  secondary: [{ action: "approve", label: held[0].card.yes }, { action: "deny", label: held[0].card.no }] };
check("held: the same view and words as Now's card for the same call",
      eq(C.heldView(held[0]), sb.DanaNow.approvalOf(nowItem).view)
      && C.heldHtml(held, {}).includes(sb.DanaCards.approvalHtml(sb.DanaNow.approvalOf(nowItem).view, { id: `cn-held-${held[0].id}` })));
check("held: Waiting for you with the count", heldHtml.includes("Waiting for you") && heldHtml.includes('dn-section-meta warm">1<'));
check("held: none waiting draws nothing", C.heldHtml([], {}) === "");
const ok = C.answerText(200, F.answered);
check("held: approved shows what happened", ok.done && ok.text === "Approved. Sent to Gal.");
const decided = C.answerText(409, F.decided);
check("held: 409 decided closes the card with what happened", decided.done && decided.text === "Already approved elsewhere. Sent to Gal.");
check("held: denied, expired and gone in words", C.answerText(200, { held: { status: "denied" } }).text === "Denied. Nothing was done."
      && C.answerText(409, { error: "decided", held: { status: "expired" } }).text.startsWith("It expired")
      && C.answerText(404, { error: "not_found" }).done);
check("held: a failed request keeps the card with the error", !C.answerText(0, null).done && C.answerText(0, null).tone === "bad");
const closed = C.heldHtml(held, { [held[0].id]: decided });
check("held: an answered card is replaced by its line", !closed.includes("dn-approval") && closed.includes("Already approved elsewhere"));

// --- The record --------------------------------------------------------------------------------------
const rows = F.calls.calls.map(c => C.callRow(c, now));
check("record: the tool's title and the outcome in words", rows[0].title === "Send a lab message" && rows[0].outcome === "Refused" && rows[1].outcome === "Waiting for you");
check("record: every outcome has its words", ["ran", "held", "approved", "denied", "expired", "refused", "failed"].every(o => C.outcomeWords(o) !== o));
check("record: a tool no longer offered (no title) by its name", C.callRow({ id: "x", tool: "old_tool", title: "", outcome: "ran", arguments: {} }, now).title === "Old tool");
const callsHtml = C.callsHtml(rows, new sb.Set([rows[1].id]));
check("record: the arguments as recorded, on the opened row only", callsHtml.includes("Friend 4") && !callsHtml.includes("One more")
      && (callsHtml.match(/class="cn-args/g) || []).length === 1);
check("record: the arguments as label and value, not JSON", eq(C.argFacts({ chat_id: "1@c.us", text: "Hi", items: ["a", "b"], n: 2, data: { a: 1 } }),
      [["Chat id", "1@c.us"], ["Text", "Hi"], ["Items", "a, b"], ["N", "2"], ["Data", '{"a":1}']]) && !callsHtml.includes("<pre"));
check("record: what a call was about, from its arguments (the message, title, item…; its first line, not an id, at most 80)",
      C.argHint({ chat_id: "1@c.us", text: "Hi Noa\n\n1. Milk" }) === "Hi Noa" && C.argHint({ domain: "light", entity_id: "light.x" }) === ""
      && C.argHint({ item: "c2c12fae-9a13-47f6-8799-c236ebeddcb4" }) === "" && C.argHint({ item: "Book the dentist" }) === "Book the dentist"
      && C.argHint({ n: 2 }) === "" && C.argHint(null) === "" && C.argHint({ text: "word ".repeat(40) }).length === 80);
check("record: a row says when, then what about on its own line (its own direction); one with nothing to open keeps its outcome in line",
      C.callsHtml([C.callRow({ id: "h1", at: "2026-12-17T09:30:00", tool: "add_task", title: "Add a task", outcome: "ran", arguments: { title: "Milk" } }, now),
                   C.callRow({ id: "h2", at: "2026-12-17T09:31:00", tool: "list_tasks", title: "List tasks", outcome: "ran", arguments: {} }, now)], new sb.Set())
        .includes('<span class="dn-item-sub" dir="auto">Milk</span>') && C.callsHtml([C.callRow({ id: "h2", tool: "list_tasks", title: "List tasks", outcome: "ran", arguments: {} }, now)], new sb.Set())
        .includes('<span class="cn-chev" aria-hidden="true"></span>'));
check("record: empty in one sentence", C.callsHtml([], new sb.Set()).includes("dn-empty"));

// --- Errors ------------------------------------------------------------------------------------------
const bad = C.errorOf(400, { error: "invalid", field: "expires_at", detail: "expires_at is already past" });
check("errors: an invalid field's sentence, at that field", bad.field === "expires_at" && bad.text === "The end date is already past.");
const badAllow = C.errorOf(400, { error: "invalid", field: "allowed", detail: "lab_send: always asks first (it sends, deletes or must ask every time)" });
check("errors: a sentence that does not start with the field stays as it is", badAllow.text.startsWith("Lab_send: always asks first"), badAllow.text);
check("errors: 404 says the app is gone", C.errorOf(404, { error: "not_found" }).text.includes("removed"));

console.log(`\n${pass} passed, ${failures.length} failed`);
if (failures.length) { console.log(failures.map(f => `  - ${f}`).join("\n")); process.exit(1); }
