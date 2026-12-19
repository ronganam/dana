/**
 * The web Connected apps page's pure part (static/connector.js, DanaConnectorCore) on the captured payloads
 * (tests/fixtures/connector_web.json, and connector_cloud_web.json for apps used over the internet, limits and the
 * switch): the list renders the apps (where each runs, what it sees, its level and state, use, when it ends), the
 * add form's body (on your network and reads only unless chosen), the key shown once with the steps for that kind,
 * an app used over the internet (offered off with a plain sentence when it cannot be made; always ending; never
 * "without asking"), ending soon and renewing, limits only when near or reached, the switch that pauses every app
 * (its banner, the refused requests in words, waiting cards without a yes), the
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
const FC = JSON.parse(fs.readFileSync(path.join(here, "fixtures/connector_cloud_web.json"), "utf8"));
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
check("list: names, where each runs, what it sees by title, its level in words",
      list.includes("Claude") && list.includes("On your network · Reads and acts · Tasks, Lab") && list.includes("On your network · Reads only · Tasks")
      && list.includes('data-lucide="laptop"'));
check("list: last used and today's calls, no address (the app's own view has it)", list.includes("Used 4 min ago · 25 calls today")
      && list.includes("1 call today") && !list.includes("127.0.0.1") && !list.includes("in 7 days"));
check("used: the app's own view says where from", C.usedLine(apps[0], now) === "Last used 4 min ago from 127.0.0.1");
check("list: the state as a word", C.stateOf(apps[0]).label === "On" && C.stateOf({ ...apps[0], state: "paused" }).label === "Paused"
      && C.stateOf({ ...apps[0], state: "paused", expired: true }).label === "Ended"
      && C.stateOf(apps[0], true).label === "Paused");
check("list: never the word MCP or connection", !/MCP|connection/.test(list), list);
const empty = C.listHtml([], choices, now);
check("list: empty is one sentence and the Add action", empty.includes("dn-empty") && empty.includes("data-add-empty") && empty.includes("connected app"));
check("used: an app never used says so", C.usedLine(F.created.app, now) === "Not used yet");

// --- Adding ------------------------------------------------------------------------------------------
check("add: the body (on your network and reads only by default; name trimmed)",
      eq(C.createBody({ name: " Claude Code ", addons: ["tasks"] }), { name: "Claude Code", addons: ["tasks"], kind: "local", level: "read" }));
check("add: over the internet, reads and acts when chosen, with an end date",
      eq(C.createBody({ name: "Claude", kind: "cloud", addons: ["tasks", "lab"], level: "act", expires: "2027-01-31" }),
         { name: "Claude", addons: ["tasks", "lab"], kind: "cloud", level: "act", expires_at: "2027-01-31" }));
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
check("key: shown, with copy, and said to be shown once", token.includes(F.created.token) && token.includes('data-copy="token"') && /only this once/.test(token)
      && /Copy its key now/.test(token));
const steps = C.clientSteps(origin + "/", F.created);
check("key (on your network): the Claude Code command first, at this page's address",
      steps.kind === "local" && steps.address === "https://dana.example/mcp"
      && steps.claudeCode === `claude mcp add --transport http dana https://dana.example/mcp --header "Authorization: Bearer ${F.created.token}"`
      && token.indexOf("claude mcp add --transport http dana") < token.indexOf("data-address")
      && token.indexOf("In Claude Code") < token.indexOf("Another assistant"));
check("key (on your network): no Claude steps, and the note that Claude's own apps need one used over the internet",
      !token.includes("Add custom connector") && /Claude&#39;s own apps/.test(token) && /used over the internet/.test(token));
const cloudToken = C.tokenHtml(FC.created, origin);
const cloudSteps = C.clientSteps(origin, FC.created);
check("key (over the internet): the server's address and Claude's steps (Connectors → Add custom connector, \"API key\")",
      cloudSteps.kind === "cloud" && cloudSteps.address === FC.created.url && cloudToken.includes(FC.created.url)
      && cloudToken.includes("Add custom connector") && cloudToken.includes("&quot;API key&quot;") && cloudToken.includes("Connectors")
      && cloudToken.includes(FC.created.token));
check("key (over the internet): no Claude Code command, no note about public addresses, not this page's address",
      !cloudToken.includes("claude mcp add") && !/public/i.test(cloudToken) && !cloudToken.includes(origin));
check("key: never in the list drawn after it", !C.listHtml([...apps, F.created.app], choices, now).includes(F.created.token));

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

// --- Two kinds: on your network, over the internet (connector_cloud_web.json) ---------------------------------
const cloudApps = FC.apps.apps.map(a => a.kind === "cloud" ? { ...a, expires_at: "2027-03-10T23:59:59+02:00" } : a);
const cloudChoices = FC.apps.choices;
const words = (html) => html.replace(/<code[^>]*>[\s\S]*?<\/code>/g, "").replace(/<[^>]+>/g, " ");
const SAYS_NOT = /\b(MCP|cloud|local|CIDR|token)\b/i;
const both = C.listHtml(cloudApps, cloudChoices, now);
check("kinds: each row says where it runs, in words and by its icon",
      both.includes("Over the internet · Reads only · Gate") && both.includes("On your network · Reads and acts · Gate")
      && both.includes('data-lucide="globe"') && both.includes('data-lucide="laptop"'));
check("kinds: when one used over the internet ends, in days", C.endWords(cloudApps[1], now) === "Ends in 83 days" && both.includes("Ends in 83 days")
      && C.endWords({ expires_at: "2026-12-17T23:59:59+02:00" }, now) === "Ends today" && C.endWords({ expires_at: "2026-12-18T23:59:59+02:00" }, now) === "Ends tomorrow"
      && C.endWords({ expires_at: "2026-12-01T23:59:59+02:00", expired: true }, now) === `Ended ${C.dateWords("2026-12-01T23:59:59+02:00")}`
      && C.endWords({ expires_at: null }, now) === "");
check("kinds: the list says nothing a person does not know (MCP, cloud, local, CIDR, token)", !SAYS_NOT.test(words(both)), words(both).match(SAYS_NOT));
const off = C.kindPick("", { ...FC.apps.cloud, available: false, set_up: false, why: F.apps.cloud.why }, false);
check("add: where it runs comes first; over the internet stays offered, off, with one plain sentence on why and what the admin would do",
      /data-kind="cloud"[^>]*aria-disabled="true" disabled/.test(off) && /data-kind="local"/.test(off) && !/data-kind="local"[^>]*disabled/.test(off)
      && off.includes("Claude&#39;s own apps can&#39;t connect yet") && off.includes("server&#39;s admin can give it one")
      && !/CONNECTOR_|operations\.md|http/.test(off) && !SAYS_NOT.test(words(off)));
check("add: set up but a setting is wrong, in words (the log has the setting); an admin is told where to look",
      C.unavailableWords({ available: false, set_up: true, why: "CONNECTOR_ALLOWED_CIDRS names no range." }, false).includes("one of its settings is wrong")
      && C.unavailableWords({ available: false, set_up: true }, true).includes("Dana's log says which")
      && C.unavailableWords(FC.apps.cloud, true) === "");
check("add: when it can be made, the tile is on and no sentence", !C.kindPick("cloud", FC.apps.cloud, false).includes("disabled")
      && /data-kind="cloud" aria-checked="true"|aria-checked="true" data-kind="cloud"/.test(C.kindPick("cloud", FC.apps.cloud, false)));
const cloudFields = C.addFieldsHtml("cloud", cloudChoices, FC.apps.cloud, { level: "read" }, now);
check("add (over the internet): reads only to start, an end date (the default shown, at most the maximum, required), what it means said once",
      /data-level="read" aria-checked="true"/.test(cloudFields) && /name="expires" type="date" value="2026-12-17" min="2026-12-18" max="2027-03-17" required/.test(cloudFields)
      && cloudFields.split("travels through Anthropic").length === 2 && cloudFields.includes("asks you first, every time")
      && cloudFields.includes("Claude&#39;s servers will be able to read the add-ons you pick"));
const localFields = C.addFieldsHtml("local", cloudChoices, FC.apps.cloud, {}, now);
check("add (on your network): no end date asked, nothing about Anthropic", !localFields.includes('name="expires"') && !localFields.includes("Anthropic"));
check("end date: never cleared for one used over the internet", eq(C.changesBody(cloudApps[1], { name: cloudApps[1].name, addons: cloudApps[1].addons, level: "read", expires: "" }), {})
      && eq(C.changesBody(cloudApps[1], { name: cloudApps[1].name, addons: cloudApps[1].addons, level: "read", expires: "2027-04-01" }), { expires_at: "2027-04-01" }));
const acts = cloudApps.find(a => a.name === "Claude acts");
const actsTools = C.toolsHtml(acts, cloudChoices);
check("tools (over the internet, the server lets such apps act: may_allow): the \"without asking\" switch as on your network, and what it means over the internet said once",
      acts.may_allow === true && /data-allow="gate_open" checked/.test(actsTools)
      && C.toolsView(acts, cloudChoices).flatMap(g => g.tools).find(t => t.name === "gate_open").words === "Asks you first"
      && actsTools.split("its key is all that stands between").length === 2
      && C.toolsHtml(cloudApps[0], cloudChoices).includes('data-allow="gate_open"')
      && !C.toolsHtml(cloudApps[0], cloudChoices).includes("its key is all that stands between"));
const fixed = { ...acts, may_allow: false };
const fixedTools = C.toolsHtml(fixed, cloudChoices);
check("tools (nothing may be allowed for it: may_allow false): no switch; the row says it asks every time, and why, once at the top",
      !fixedTools.includes("data-allow") && C.toolsView(fixed, cloudChoices).flatMap(g => g.tools).find(t => t.name === "gate_open").words === "Asks you first, every time"
      && fixedTools.includes("It reaches Dana over the internet, so anything that acts outside Dana asks you first, every time."));

// Ending soon, renewing.
const soon = { ...cloudApps[1], expires_at: "2026-12-22T23:59:59+02:00", ends_soon: true };
const soonRow = C.appRow(soon, cloudChoices, now);
check("ending soon: a clear line on the list with the way to renew", soonRow.alert === "Ends in 5 days: renew it to keep it"
      && C.listHtml([soon], cloudChoices, now).includes('class="dn-item-sub cn-alert">Ends in 5 days: renew it to keep it'));
const cloudNext = { ...FC.apps.cloud, default_expires_at: "2027-03-17T23:59:59+02:00" };
check("renewing: a new end date, the server's default from today (the same key)", eq(C.renewal(soon, cloudNext), { body: { expires_at: "2027-03-17" }, until: C.dateWords("2027-03-17T23:59:59+02:00") })
      && eq(C.renewal({ ...soon, expired: true }, cloudNext).body, { expires_at: "2027-03-17" })
      && C.renewal({ ...soon, expires_at: "2027-05-01T23:59:59+02:00" }, cloudNext) === null);

// Limits: only near or reached.
const limited = (used) => ({ ...acts, limits: { ...acts.limits, held_per_day: 40 },
                             used: { calls_per_minute: 1, result_chars_per_day: 0, held_per_day: 0, sends_per_day: 0, asks_per_day: 0, model_calls_per_day: 0, ...used } });
check("limits: plain totals only, nothing about limits, when far from them", C.limitNotes(FC.apps.apps[0]).length === 0 && C.appRow(FC.apps.apps[0], cloudChoices, now).alert === "");
const reached = C.limitNotes(limited({ sends_per_day: 20 }));
check("limits: a reached one says so and when it resets; the list says it in a few words",
      reached.length === 1 && reached[0].reached && reached[0].text.startsWith("It reached its limit of 20 sends today") && reached[0].text.includes("midnight")
      && C.appRow(limited({ sends_per_day: 20 }), cloudChoices, now).alert === "Reached its limit of sends today");
const near = C.limitNotes(limited({ held_per_day: 35, result_chars_per_day: 1_700_000 }));
check("limits: a nearly reached one of the day's (not on the list)", near.length === 2 && near.every(n => !n.reached)
      && near[0].text === "It has asked you 35 times today, of the 40 it may." && near[1].text === "It has read 85% of what it may read today."
      && C.appRow(limited({ held_per_day: 35 }), cloudChoices, now).alert === "");
check("limits: questions to Dana and work that needs Dana's model, only when reached",
      C.limitNotes(limited({ asks_per_day: 49, model_calls_per_day: 99 })).length === 0
      && C.limitNotes(limited({ asks_per_day: 50 }))[0].text.startsWith("It reached its limit of 50 questions to Dana today")
      && C.limitNotes(limited({ model_calls_per_day: 100 }))[0].text.includes("need Dana to think")
      && C.appRow(limited({ asks_per_day: 50 }), cloudChoices, now).alert === "Reached its limit of questions to Dana today"
      && C.limitNotes(limited({ model_steps_per_day: 299 })).length === 0
      && C.limitNotes(limited({ model_steps_per_day: 300 }))[0].text.startsWith("It reached its limit of 300 steps of Dana's thinking today")
      && C.appRow(limited({ model_steps_per_day: 300 }), cloudChoices, now).alert === "Reached its limit of Dana's thinking today");
check("limits: the minute's count only when at its limit", C.limitNotes(limited({ calls_per_minute: 50 })).length === 0
      && C.limitNotes(limited({ calls_per_minute: 60 }))[0].text.includes("60 calls a minute"));

// The switch that pauses every app.
const stOff = FC.state;
const swOff = C.switchHtml(stOff, now, false);
check("switch: one control with what it does in a sentence; off: no banner", swOff.includes("Pause every connected app")
      && swOff.includes("No connected app can use Dana until you turn this back on. Nothing is removed.") && /data-pause-all aria-label/.test(swOff)
      && !swOff.includes("itg-note"));
const stOn = { ...stOff, paused: true, changed_at: "2026-12-17T09:30:00+02:00", changed_by_name: "Robin" };
const swOn = C.switchHtml(stOn, now, false);
check("switch: on, the banner says who paused it and when, and the switch is on", /data-pause-all checked/.test(swOn)
      && swOn.includes("Every connected app was paused by Robin at ") && /at [^.]*30/.test(C.switchView(true, stOn, now).banner)
      && swOn.includes("Nothing was removed.") && swOn.includes("itg-note warm"));
check("switch: the requests refused this week, quietly; opened, the reasons in words, the most first",
      swOff.includes("412 requests refused this week") && !swOff.includes("Claude&#39;s</li>") && !swOff.includes("cn-refused-list")
      && /came from an address that isn&#39;t Claude&#39;s[\s\S]*had a wrong or old key[\s\S]*asked for something other/.test(C.switchHtml(stOff, now, true))
      && !C.switchHtml(stOff, now, true).includes("came while every app was paused")
      && C.switchHtml({ ...stOff, refused: { week: 0, today: 0, by_reason: {} } }, now, false).indexOf("refused") === -1);
check("switch: everyone else sees the banner only", C.pausedHtml().includes("Every connected app is paused") && !C.pausedHtml().includes("data-pause-all"));
check("switch: the list says paused for an app that is on", C.listHtml(cloudApps, cloudChoices, now, true).includes('cn-state paused">Paused'));
const pausedHeld = FC.paused.held;
const heldWhilePaused = C.heldHtml([pausedHeld], {}, true);
check("switch: a waiting card while paused has no yes (no dead button), only the no, and a line saying why",
      !heldWhilePaused.includes('data-approve="yes"') && heldWhilePaused.includes('data-approve="no"')
      && heldWhilePaused.includes("be approved until that is turned back on") && C.heldHtml([pausedHeld], {}, false).includes('data-approve="yes"'));
const refusedPaused = C.answerText(409, FC.paused);
check("held: 409 paused keeps the card with the server's sentence", !refusedPaused.done && refusedPaused.text === FC.paused.detail);
const readFirst = C.answerText(409, { error: "read_first", detail: "Open this request in Dana and read all of it before you approve it.", held: pausedHeld });
check("held: 409 read_first keeps the card with the server's sentence", !readFirst.done && readFirst.text.startsWith("Open this request"));
check("errors: a refused kind in a person's words, never the server's settings", C.errorOf(400, FC.refused_kind).field === "kind"
      && !/CONNECTOR_/.test(C.errorOf(400, FC.refused_kind).text));
check("words: none of the page's parts says MCP, cloud, local, CIDR or token",
      [both, off, cloudFields, actsTools, swOn, C.switchHtml(stOff, now, true), heldWhilePaused, C.tokenHtml(FC.created, origin), token]
        .every(h => !SAYS_NOT.test(words(h))), [both, off, cloudFields, actsTools, swOn, C.tokenHtml(FC.created, origin), token].map(h => words(h).match(SAYS_NOT)));

const esc = (t) => String(t).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
// --- Apps over the internet read only (the server's setting off: cloud.levels without "act") -----------------
const RO = FC.reads_only;
const roFields = C.addFieldsHtml("cloud", RO.choices, RO.cloud, { level: "act" }, now);
check("reads only: adding one over the internet offers no level, only the server's sentence",
      !roFields.includes("data-level=\"act\"") && roFields.includes("data-reads-only")
      && roFields.includes(esc(RO.cloud.levels_why)) && C.readsOnlyWords(RO.cloud) === RO.cloud.levels_why
      && C.readsOnlyWords(FC.apps.cloud) === "" && /data-level="act"/.test(C.addFieldsHtml("local", RO.choices, RO.cloud, {}, now)));
check("reads only: the new app's body asks for reads only whatever the form held",
      C.createBody({ name: "Claude", kind: "cloud", addons: ["gate"], level: "act", expires: "2027-01-31" }, RO.cloud).level === "read"
      && C.createBody({ name: "Claude Code", kind: "local", addons: ["gate"], level: "act" }, RO.cloud).level === "act");
const roApp = RO.apps.find(a => a.stored_level !== a.level);
check("reads only: an app chosen to act reads only now, says so in its notes, and its tools are the reading ones",
      roApp && roApp.level === "read" && C.appRow(roApp, RO.choices, now).level === "Reads only"
      && C.appNotes(roApp, RO.cloud, now, false).includes(esc(roApp.level_note))
      && C.toolsView(roApp, RO.choices).flatMap(g => g.tools).every(t => t.words === "Reads")
      && roApp.may_allow === false && RO.cloud.may_allow === false && !C.toolsHtml(roApp, RO.choices).includes("data-allow"));
const roFull = RO.apps.find(a => a.stored_level === "full");
check("reads only: an app chosen to act like Dana reads only now and says so with its own level's name",
      roFull && C.appRow(roFull, RO.choices, now).level === "Reads only" && roFull.level_note.includes("Acts like Dana")
      && C.appNotes(roFull, RO.cloud, now, false).includes(esc(roFull.level_note)));
const roHeld = FC.held_reads_only.held[0];
const roHeldHtml = C.heldHtml([roHeld], {}, false);
check("reads only: its waiting call has no yes, only the no, and the server's sentence why",
      !roHeldHtml.includes('data-approve="yes"') && roHeldHtml.includes('data-approve="no"') && roHeldHtml.includes(esc(roHeld.blocked)));
check("reads only: none of it says MCP, cloud, local, CIDR or token", [roFields, roHeldHtml].every(h => !SAYS_NOT.test(words(h))));

// --- Acts like Dana (level full) ---------------------------------------------------------------------
check("acts like Dana: a third level, offered in the server's levels, with its sentence and its risk",
      C.levelLabel("full") === "Acts like Dana" && F.apps.levels.includes("full") && FC.apps.cloud.levels.includes("full")
      && C.levelPick("full").includes('data-level="full" aria-checked="true"')
      && C.levelPick("full").includes("only what Dana would ask you about asks first")
      && C.levelPick("full").includes("Whatever Claude read elsewhere could make it act, as if you typed it.")
      && !C.levelPick("act").includes("Whatever Claude read elsewhere"));
check("acts like Dana: the add body keeps it (and reads only over the internet while such apps only read)",
      C.createBody({ name: "Claude Code", addons: ["tasks"], level: "full" }).level === "full"
      && C.createBody({ name: "Claude", kind: "cloud", addons: ["gate"], level: "full", expires: "2027-01-31" }, RO.cloud).level === "read"
      && C.createBody({ name: "Claude", kind: "cloud", addons: ["gate"], level: "full", expires: "2027-01-31" }, FC.apps.cloud).level === "full");
const likeDana = { ...claude, level: "full", allowed: [] };
const fullView = C.toolsView(likeDana, choices);
check("acts like Dana: every tool an act app has, no switch, each in words: what Dana would ask about asks, the rest runs",
      fullView.flatMap(g => g.tools).length === view.flatMap(g => g.tools).length
      && !fullView.some(g => g.tools.some(t => t.switch))
      && eq(Object.fromEntries(fullView.flatMap(g => g.tools).filter(t => ["ask_dana", "add_task", "delete_task", "lab_switch", "lab_door", "lab_send"].includes(t.name)).map(t => [t.name, t.words])), {
          ask_dana: "Dana answers with this app's tools only, as if you asked her", add_task: "Changes, with Undo",
          delete_task: "Asks you first, as Dana would", lab_switch: "Runs at once, as if you asked Dana",
          lab_door: "Runs at once, as if you asked Dana", lab_send: "Asks you first, as Dana would" }));
const fullTools = C.toolsHtml(likeDana, choices);
check("acts like Dana: its tools say what it means and the risk, with no 'Without asking' switch",
      !fullTools.includes("data-allow") && fullTools.includes("It acts like Dana")
      && fullTools.includes("Whatever Claude read elsewhere could make it act, as if you typed it."));
check("acts like Dana: the list names the level", C.appRow(likeDana, choices, now).level === "Acts like Dana");

// --- Errors ------------------------------------------------------------------------------------------
const bad = C.errorOf(400, { error: "invalid", field: "expires_at", detail: "expires_at is already past" });
check("errors: an invalid field's sentence, at that field", bad.field === "expires_at" && bad.text === "The end date is already past.");
const badAllow = C.errorOf(400, { error: "invalid", field: "allowed", detail: "lab_send: always asks first (it sends, deletes or must ask every time)" });
check("errors: a sentence that does not start with the field stays as it is", badAllow.text.startsWith("Lab_send: always asks first"), badAllow.text);
check("errors: 404 says the app is gone", C.errorOf(404, { error: "not_found" }).text.includes("removed"));

console.log(`\n${pass} passed, ${failures.length} failed`);
if (failures.length) { console.log(failures.map(f => `  - ${f}`).join("\n")); process.exit(1); }
