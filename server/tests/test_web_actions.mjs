/**
 * Contract test for Settings → What Dana did (static/actions.js).
 *
 * Feeds it the payload GET /api/actions/log answered, captured in tests/fixtures/action_log_web.json by
 * `WRITE_WEB_FIXTURE=1 bin/test test_action_log` (an action a watch did with its Undo, an approval denied on the
 * web, a coding agent's request approved from a live activity).
 *
 * Checks: the day groups ("Today", "Yesterday", a date), the time from the server's zone, why and what came of
 * it in words, the outcome's hue, Undo only while possible, the details, user text escaped, the views' and
 * filters' query strings, the retention choices, the empty states and "Show older".
 *
 * Run: bin/test test_web_actions [path-to-fixture]
 */

import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const SERVER = path.join(here, "..");
const FIXTURE = process.argv[2] || path.join(SERVER, "tests", "fixtures", "action_log_web.json");
const F = JSON.parse(fs.readFileSync(FIXTURE, "utf8"));

const sandbox = { console, URL, URLSearchParams, Set, Map, JSON, Object, Array, String, Number, Boolean, RegExp, Math, Date };
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(SERVER, "static/actions.js"), "utf8"), sandbox, { filename: "static/actions.js" });
const A = sandbox.DanaActionsCore;
const plain = (v) => JSON.parse(JSON.stringify(v));

let pass = 0;
const failures = [];
function check(name, cond, detail = "") {
    if (cond) { pass++; console.log(`[PASS] ${name}`); }
    else { failures.push(name); console.log(`[FAIL] ${name}${detail ? " — " + String(detail).slice(0, 400) : ""}`); }
}

// The fixture's rows are of the morning of 5 Dec 2026 (+02:00); "now" is that evening.
const NOW = Date.parse("2026-12-05T20:00:00+02:00");

const groups = A.groupsOf(F.entries, NOW);
check("days: the fixture's rows are all today's, newest first",
      groups.length === 1 && groups[0].label === "Today" && groups[0].items.map((i) => i.id[0]).join("") === "cba", plain(groups));
const [agent, denied, watch] = groups[0].items;
check("row: why · what came of it · the time in the server's zone",
      watch.meta.join(" · ") === "Watch “Bins on Thursday” · Done · 09:30"
      && denied.meta.join(" · ") === "In a chat · Denied on the web · 09:35"
      && agent.meta.join(" · ") === "Claude Code · site · Approved from a live activity · 09:39", plain([watch, denied, agent]));
check("row: the outcome's role and icon (done / approved done, denied neutral, failed error, waiting warm)",
      watch.tone === "done" && agent.tone === "done" && denied.tone === "neutral" && watch.icon === "check" && denied.icon === "ban"
      && A.groupsOf([{ id: "f", at: "2026-12-05T09:00:00+02:00", outcome: "failed" }], NOW)[0].items[0].tone === "error"
      && A.groupsOf([{ id: "w", at: "2026-12-05T09:00:00+02:00", outcome: "asked" }], NOW)[0].items[0].tone === "warm");
check("row: Undo while possible, none otherwise",
      watch.undo && watch.undo.id === "0123456789ab" && denied.undo === null && agent.undo === null);
check("days: yesterday, then a date (with the year when it is another's)",
      A.dayLabel("2026-12-04T23:30:00+02:00", NOW) === "Yesterday" && A.dayLabel("2026-12-03T08:00:00+02:00", NOW) === "Thu 3 Dec"
      && A.dayLabel("2025-12-03T08:00:00+02:00", NOW) === "Wed 3 Dec 2025"
      && A.dayLabel("2026-12-05T00:10:00+02:00", Date.parse("2026-12-04T22:20:00Z")) === "Today");
check("why in words: a job's row says which job, and points at it",
      A.whyText({ kind: "jobs", ref: "12", label: "Dishwasher repair" }) === "Job · Dishwasher repair" && A.whyText({ kind: "jobs" }) === "A job"
      && JSON.stringify(A.refOf({ kind: "jobs", ref: "12" })) === '{"type":"job","id":"12"}' && A.refOf({ kind: "jobs", ref: 12 }).id === "12"
      && A.refOf({ kind: "jobs" }) === null && A.refOf({ kind: "watch", ref: "3" }) === null && A.refOf({ kind: "jobs", ref: "../x" }) === null
      && A.WHY_WORDS.jobs === "Jobs"
      && A.groupsOf([{ id: "j", at: "2026-12-05T09:00:00+02:00", outcome: "done", why: { kind: "jobs", ref: "12", label: "Dishwasher repair" } }], NOW)[0].items[0].ref.id === "12");
check("why in words: every kind",
      A.whyText({ kind: "job" }) === "On a schedule" && A.whyText({ kind: "event" }) === "When something happened"
      && A.whyText({ kind: "live", label: "Train 17:46" }) === "From “Train 17:46”"
      && A.whyText({ kind: "shortcut", label: "lights off" }) === "Your phrase “lights off”"
      && A.whyText({ kind: "background" }) === "In the background" && A.whyText(undefined) === "In the background");
check("outcome in words", A.outcomeText({ outcome: "failed" }) === "Didn't work" && A.outcomeText({ outcome: "asked" }) === "Waiting for your OK"
      && A.outcomeText({ outcome: "no_answer" }) === "Not answered"
      && A.outcomeText({ outcome: "approved", surface: "live", result: "for this session" }) === "Approved from a live activity for the session"
      && A.outcomeText({ outcome: "approved", surface: "telegram" }) === "Approved on Telegram");

const html = A.renderList(groups, {});
check("html: a section per day (sentence-case title), each row's title, one Undo pill, a ⋯ per row",
      html.includes('class="dn-section-title" id="act-d0">Today<') && html.includes('class="dn-group act-list"') && html.includes("Add the reminder “Take the bins out”")
      && (html.match(/data-undo=/g) || []).length === 1 && (html.match(/data-more=/g) || []).length === 3);
check("html: details only for the open row", !html.includes("act-details")
      && A.renderRow(agent, { open: agent.id }).includes("In /home/robin/projects/site")
      && A.renderRow(agent, { open: agent.id }).includes(">Bash<"));
check("html: user text is escaped", !A.renderRow({ ...watch, title: "<img src=x>", meta: ["<b>"] }, {}).includes("<img")
      && !A.renderRow({ ...watch, title: "t", meta: ["<b>"] }, {}).includes("<b>"));
check("html: an undo in progress is disabled, its result shows on its row",
      A.renderRow(watch, { busy: watch.id }).includes("disabled")
      && A.renderRow(watch, { status: { id: watch.id, tone: "ok", text: "Undone: Added it" } }).includes("Undone: Added it"));
check("html: Show older when there is more", A.renderList(groups, { next: "x" }).includes('id="act-older"')
      && !html.includes('id="act-older"'));
check("html: a failure's words are in the error colour, never a success word",
      A.renderRow(A.groupsOf([{ id: "f", at: "2026-12-05T09:00:00+02:00", outcome: "failed", title: "Send it" }], NOW)[0].items[0], {})
        .includes('<bdi class="act-outcome error">Didn&#39;t work</bdi>'));
check("html: empty → what the page is for; filtered → nothing matches",
      A.renderList([], {}).includes("Nothing yet.") && A.renderList([], {}).includes("dn-empty") && A.renderList([], { filtered: true }).includes("Nothing matches"));

check("query: a view, the why filter, the search, the cursor",
      A.queryOf("approvals", "", "", "") === "kind=approval&limit=50"
      && A.queryOf("failed", "watch", "  bins ", "c|1") === "outcome=failed&limit=50&why=watch&q=bins&before=c%7C1"
      && A.queryOf("nope", "", "", "") === "limit=50");
const keep = A.keepChoices(180);
check("retention: the choices with the current one marked",
      keep.map((c) => c.label).join(", ") === "Keep 30 days, Keep 90 days, Keep 180 days, Keep 1 year, Keep 2 years"
      && keep.filter((c) => c.current).map((c) => c.days).join() === "180");
check("fixture: the paging fields the controller reads", F.next === null && F.retention_days === 180
      && typeof F.can_change_retention === "boolean");

console.log(`\n${pass}/${pass + failures.length} passed`);
if (failures.length) process.exit(1);
