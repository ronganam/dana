/**
 * The Reminders page's pure part (addons/tasks/web/tasks-core.js, DanaTasksCore): triggers read from the
 * API's JSON string, the moment sections (the server's `moment`, computed alike without it) and their order,
 * a row's "when · list" line in words (no ISO dates), wall-clock times (a date-only due date never becomes
 * 02:00), the list's named hue, the editor's state, quick times and the triggers / body a save sends.
 *
 * Run: bin/test test_web_tasks
 */

import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const SERVER = path.join(here, "..", "..", "..");
const sandbox = { console, JSON, Object, Array, String, Number, Boolean, Math, Date, Map, isNaN, parseInt };
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(SERVER, "addons/tasks/web/tasks-core.js"), "utf8"), sandbox);
const C = sandbox.DanaTasksCore;

let pass = 0;
const failures = [];
function check(name, cond, detail) {
  if (cond) { pass++; console.log(`[PASS] ${name}`); }
  else { failures.push(name); console.log(`[FAIL] ${name}${detail !== undefined ? " — " + JSON.stringify(detail) : ""}`); }
}
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);

const NOW = new Date(2026, 10, 18, 9, 30);   // Wednesday 18 November 2026, 09:30 on the browser's clock
const tasks = [
  { id: "t1", title: "Buy milk", status: "needs_action", group_id: "g-home", triggers: '{"time": "2026-11-18T18:00"}' },
  { id: "t2", title: "Call the plumber", status: "needs_action", triggers: '{"location": {"location": "home", "event": "arrive"}}' },
  { id: "t3", title: "Send the report", status: "needs_action", groupId: "g-work", triggers: '{"car": "enter", "wake": true}' },
  { id: "t4", title: "Plan the trip", status: "needs_action", group_id: "g-home", triggers: "not json", due_date: "2026-12-20" },
  { id: "t5", title: "Old chore", status: "completed", group_id: "g-home", triggers: '{"time": "2026-11-01T08:00"}' },
  { id: "t6", title: "לשלם ארנונה", status: "needs_action", triggers: null },
  { id: "t7", title: "Water the plants", status: "needs_action", triggers: '{"time": "2026-11-18T08:00:00+02:00"}' },
  { id: "t8", title: "Book the dentist", status: "needs_action", triggers: "{}", due_date: "2026-11-18" },
  { id: "t9", title: "Pay the bill", status: "needs_action", triggers: "{}", due_date: "2026-11-16" },
  { id: "t10", title: "Renew the passport", status: "needs_action", triggers: '{"time": "2026-11-21T10:00"}' },
];

check("triggers: from the API's JSON string, an object as is, {} for broken or none",
  eq(C.triggersOf(tasks[0]), { time: "2026-11-18T18:00" }) && eq(C.triggersOf({ triggers: { car: "leave" } }), { car: "leave" })
  && eq(C.triggersOf(tasks[3]), {}) && eq(C.triggersOf(tasks[5]), {}) && eq(C.triggersOf({ triggers: "[1]" }), {}));
check("group: group_id or groupId, else the fallback", C.groupOf(tasks[0]) === "g-home" && C.groupOf(tasks[2]) === "g-work"
  && C.groupOf(tasks[1]) === "general" && C.groupOf(tasks[1], "u-general") === "u-general");
const mine = [{ id: "g-maya-general", name: "General", is_default: true }, { id: "g-home", name: "Home" }];
check("the default list: the one marked is_default, else general",
  C.defaultGroupId(mine) === "g-maya-general" && C.defaultGroupId([{ id: "x" }]) === "general" && C.defaultGroupId(null) === "general");

// Wall clock: what the server wrote, never shifted through the browser's zone.
check("wall: a time with or without seconds / zone, a date alone (time false), junk null",
  eq(C.wall("2026-12-06T20:00:00+02:00"), { y: 2026, mo: 12, d: 6, h: 20, mi: 0, time: true })
  && eq(C.wall("2026-12-06 07:05"), { y: 2026, mo: 12, d: 6, h: 7, mi: 5, time: true })
  && C.wall("2026-12-06").time === false && C.wall("soon") === null && C.wall(null) === null);
check("editor values: a date-only due date stays a date (no 02:00), an unset one stays empty",
  C.localDate("2026-12-06") === "2026-12-06" && C.localDatetime("2026-12-06") === "2026-12-06T00:00"
  && C.localDate(null) === "" && C.localDate("") === "" && C.localDatetime("2026-11-18T18:00:00+02:00") === "2026-11-18T18:00");

check("time words: today / tomorrow / yesterday with the time, this week by weekday, then the date; a date alone has no time",
  C.timeWords("2026-11-18T20:00", NOW) === "Today 20:00" && C.timeWords("2026-11-19T09:00", NOW) === "Tomorrow 09:00"
  && C.timeWords("2026-11-17T08:00", NOW) === "Yesterday 08:00" && C.timeWords("2026-11-21T10:00", NOW) === "Sat 10:00"
  && C.timeWords("2026-12-12T08:15", NOW) === "Sat 12 Dec 08:15" && C.timeWords("2026-11-19", NOW) === "Tomorrow"
  && C.timeWords("2027-01-02", NOW) === "Sat 2 Jan 2027" && C.timeWords("", NOW) === "");
check("due words", C.dueWords("2026-11-18", NOW) === "Due today" && C.dueWords("2026-11-17", NOW) === "Due yesterday"
  && C.dueWords("2026-11-20", NOW) === "Due Fri" && C.dueWords("2026-12-20", NOW) === "Due Sun 20 Dec");

// Moments: the server's when it sent one, the same rule without it.
const m = (t) => C.momentOf(t, NOW);
{
  const t = { status: "needs_action", triggers: { train: "leave" } };
  check("the train: in words, among the places, kept by a save",
    C.moments(t, NOW)[0].text === "Getting off the train" && C.momentOf(t, NOW) === "places"
    && C.editorState(t, []).train === "leave" && eq(C.triggersFrom({}, { train: "enter" }), { train: "enter" }));
}
check("moment computed: a time later today → today; passed alone → late; wake (+car) → on waking; a place → places",
  m(tasks[0]) === "today" && m(tasks[6]) === "late" && m(tasks[2]) === "on_waking" && m(tasks[1]) === "places");
check("moment computed: no moment → by due date (late / today / later) or none; a later time → later; done → null",
  m(tasks[8]) === "late" && m(tasks[7]) === "today" && m(tasks[3]) === "later" && m(tasks[5]) === "none"
  && m(tasks[9]) === "later" && m(tasks[4]) === null);
check("moment: a passed time next to a wake trigger stays on waking",
  m({ status: "needs_action", triggers: { time: "2026-11-18T07:00", wake: true } }) === "on_waking");
check("moment: the server's word wins", m({ ...tasks[0], moment: "later" }) === "later" && m({ ...tasks[0], moment: "bogus" }) === "today");

const secs = C.momentSections(tasks, NOW);
check("sections: the server's order, empty ones left out, each sorted by when it reaches you",
  eq(secs.map((s) => [s.key, s.tasks.map((t) => t.id)]),
    [["late", ["t9", "t7"]], ["on_waking", ["t3"]], ["today", ["t1", "t8"]], ["places", ["t2"]], ["later", ["t10", "t4"]], ["none", ["t6"]]]),
  secs.map((s) => [s.key, s.tasks.map((t) => t.id)]));
check("section titles and metas in words",
  eq(secs.map((s) => s.title), ["Late", "On waking", "Today", "Places & car", "Later", "No moment"])
  && secs[0].meta === "2 late" && secs[2].meta === "Next at 18:00" && secs[4].meta === "From Sat"
  && secs[5].meta === "These won't reach you on their own" && secs[3].meta === "");
check("sections of one list: a task without a list is under the user's own General",
  eq(C.momentSections(tasks, NOW, { group: "g-home" }).map((s) => s.key), ["today", "later"])
  && C.momentSections(tasks, NOW, { group: "u-gen", fallback: "u-gen" }).flatMap((s) => s.tasks).length === 6);
check("done: finished ones of the list", eq(C.doneTasks(tasks).map((t) => t.id), ["t5"]) && C.doneTasks(tasks, { group: "g-work" }).length === 0);
check("done line: Dana's own completion says so with its reason, anyone else's shows the list",
  C.doneLine({ status: "completed", done_by: "dana", done_why: "the shop confirmed the parcel was collected" }, "Home")
    === "Dana marked it done · the shop confirmed the parcel was collected"
  && C.doneLine({ status: "completed", done_by: "dana" }, "Home") === "Dana marked it done"
  && C.doneLine({ status: "completed" }, "Home") === "Home");
check("summary: late, today, then all open; nothing open", C.summary(secs) === "2 late · 2 today · 9 open" && C.summary([]) === "Nothing open");

check("row line: when · list, in words",
  C.rowLine(tasks[0], NOW, "Home", "today") === "Today 18:00 · Home"
  && C.rowLine(tasks[6], NOW, "General", "late") === "Was today 08:00 · General"
  && C.rowLine(tasks[1], NOW, "", "places") === "Arriving at Home"
  && C.rowLine(tasks[3], NOW, "Home", "later") === "Due Sun 20 Dec · Home"
  && C.rowLine(tasks[5], NOW, "General", "none") === "General");
check("row line: several moments joined with or, the section's own moment left out, snoozes counted",
  C.rowLine(tasks[2], NOW, "Work", "on_waking") === "Getting into the car · Work"
  && C.rowLine({ triggers: { wake: true } }, NOW, "Home", "on_waking") === "Home"
  && C.rowLine({ triggers: { wake: true } }, NOW, "Home") === "On waking · Home"
  && C.rowLine({ triggers: { time: "2026-11-19T09:00", location: { location: "office", event: "leave" } }, snooze_count: 3 }, NOW, "Work", "places")
    === "Tomorrow 09:00 or leaving Office · Work · snoozed 3×");
check("row line: a task a connected app wrote says so at the end",
  C.rowLine({ added_by_app: "Claude" }, NOW, "Home") === "Home · added by Claude"
  && C.rowLine({ added_by_app: null }, NOW, "Home") === "Home");
check("row line: the older place trigger form", C.rowLine({ triggers: { location_arrive: "zone.home" } }, NOW, "Home") === "Arriving at Home · Home");

check("hue: stored list colours map to the named hues; none or grey → amber",
  C.hueOf("#10b981") === "sage" && C.hueOf("#3b82f6") === "sky" && C.hueOf("#ef4444") === "rose" && C.hueOf("#f59e0b") === "amber"
  && C.hueOf("#a855f7") === "plum" && C.hueOf("#3DBFB3") === "teal" && C.hueOf("#6366f1") === "sky" && C.hueOf("") === "amber"
  && C.hueOf("#888888") === "amber" && C.hueOf("blue") === "amber");

check("quick times: Tonight 20:00 until 19:30, Tomorrow 09:00 always, as the stored wall clock",
  eq(C.quickTimes(NOW).map((q) => [q.key, q.value]), [["tonight", "2026-11-18T20:00"], ["tomorrow", "2026-11-19T09:00"]])
  && eq(C.quickTimes(new Date(2026, 10, 30, 21, 0)).map((q) => q.value), ["2026-12-01T09:00"]));

const zones = [{ name: "Gym", entity_id: "zone.gym" }, { name: "Home", entity_id: "zone.home" }];
check("home zone: is_home / zone.home, else one named home, else none",
  C.homeZone(zones) === "Home" && C.homeZone([{ name: "Flat", is_home: true }]) === "Flat" && C.homeZone([{ name: "home" }]) === "home"
  && C.homeZone([{ name: "Gym" }]) === null && C.homeZone(null) === null);
const st = C.editorState({ ...tasks[2], description: "Q4", priority: "High" }, zones, "general");
check("editor state: notes, priority, list, moments; no time / due date stays empty",
  st.notes === "Q4" && st.priority === "high" && st.group === "g-work" && st.time === "" && st.due === ""
  && st.train === null && st.wake === true && st.car === "enter" && st.home === false && st.place === null);
const sh = C.editorState(tasks[1], zones);
const so = C.editorState({ triggers: { location: { location: "gym", event: "leave" } } }, zones);
check("editor state: arriving home is the Home toggle; another place is kept as its own",
  sh.home === true && sh.place === null && so.home === false && eq(so.place, { location: "gym", event: "leave" }));

check("triggers sent: the editor's moments, other keys kept, arriving home over another place",
  eq(C.triggersFrom({ location_arrive: "zone.home", time: "x" }, { time: "2026-11-20T08:00", wake: true, car: "leave" }),
    { location_arrive: "zone.home", time: "2026-11-20T08:00", wake: true, car: "leave" })
  && eq(C.triggersFrom({}, { home: true, homeName: "Home", place: { location: "gym" } }), { location: { location: "Home", event: "arrive" } })
  && eq(C.triggersFrom({}, { place: { location: "gym", event: "leave" } }), { location: { location: "gym", event: "leave" } })
  && eq(C.triggersFrom({ time: "2026-11-20T08:00" }, {}), {}));
const body = C.saveBody(tasks[3], { ...C.editorState(tasks[3], zones), title: "  Plan the trip ", due: "" });
check("save body: trimmed title, no notes → null, an emptied due date → null (unset stays unset)",
  body.title === "Plan the trip" && body.description === null && body.due_date === null && body.group_id === "g-home" && eq(body.triggers, {}));

console.log(`\n${failures.length ? `${failures.length} check(s) failed` : "All checks passed"} (${pass} passed)`);
process.exit(failures.length ? 1 : 0);
