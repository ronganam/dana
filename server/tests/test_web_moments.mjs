/**
 * The full-screen moments' pure part (static/moments-core.js, DanaMoments): the routes the pushes open (#briefing,
 * #briefing/evening, #review), the morning briefing's page (dates, greeting, the weather line, the timeline with
 * past / next, what needs you and what each row opens, people, suggestions live or from the briefing, an add-on's
 * sections from their plain lines, the evening edition titled for tomorrow, no briefing yet), and the weekly
 * review's flow (the week in words, sections, the change label, picking an action and its date / group, the
 * count and body of Apply, a section's progress, the finished view in the past tense).
 *
 * Run: bin/test test_web_moments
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
const plain = (v) => JSON.parse(JSON.stringify(v));
const eq = (a, b) => JSON.stringify(plain(a)) === JSON.stringify(b);

const sb = { console };
vm.createContext(sb);
vm.runInContext(fs.readFileSync(path.join(SERVER, "static/moments-core.js"), "utf8"), sb);
const M = sb.DanaMoments;
check("moments-core.js sets globalThis.DanaMoments", Boolean(M && M.briefingView && M.weekSentence));

// --- Routes ----------------------------------------------------------------------------------------
check("routes: the pushes' URLs open the moments",
      eq(M.route("/#briefing"), { screen: "briefing", arg: null }) && eq(M.route("#briefing/evening"), { screen: "briefing", arg: "evening" })
      && eq(M.route("/#review"), { screen: "review", arg: null }));
check("routes: nothing for a bare URL; an unknown edition is no edition",
      M.route("/") === null && M.route("") === null && eq(M.route("#briefing/x"), { screen: "briefing", arg: null }));
check("routes: the hash a moment shows", M.hashOf("briefing", null) === "#briefing" && M.hashOf("briefing", "evening") === "#briefing/evening"
      && M.hashOf("review") === "#review");

// --- Briefing ------------------------------------------------------------------------------------
check("dates: long and short", M.longDate("2026-12-07") === "Monday, 7 December" && M.shortDate("2026-12-14") === "Mon 14 Dec"
      && M.longDate("nope") === "" && M.addDays("2026-12-31", 1) === "2027-01-01");
check("greeting: by the hour; the evening edition always evening",
      M.greeting("morning", 8) === "Good morning" && M.greeting("morning", 13) === "Good afternoon" && M.greeting("evening", 8) === "Good evening");
const w = M.weatherLine({ condition: "partlycloudy", temperature: 17.4, high: 21, low: 12, rain_chance: 30 });
check("weather: one quiet line with high / low and rain from 20%",
      w.text === "Partly cloudy, 17° · high 21°, low 12° · 30% chance of rain" && w.icon === "cloud-sun", w);
check("weather: low rain left out, an unknown condition kept as words, none without a temperature",
      M.weatherLine({ condition: "sunny", temperature: 25, rain_chance: 10 }).text === "Sunny, 25°"
      && M.weatherLine({ condition: "smoky_haze", temperature: 20 }).text === "Smoky haze, 20°" && M.weatherLine(null) === null
      && M.weatherLine({ condition: "sunny" }) === null);

const data = {
    date: "2026-12-07", for_date: "2026-12-07", calendar_ok: true,
    weather: { condition: "rainy", temperature: 14, high: 16, low: 10, rain_chance: 80 },
    events: [{ title: "פגישה עם רואה החשבון", time: "11:00", end: "12:00", location: "תל אביב" },
             { title: "Standup", time: "09:30", end: "09:45", location: "Zoom" },
             { title: "Holiday", time: "all day", end: "", location: "" }],
    tasks: { due: [{ id: "t1", title: "Pay the bill", due_date: "2026-11-20", overdue: true },
                   { id: "t2", title: "Send slides", due_date: "2026-12-07", overdue: false }],
             high_priority: [{ id: "t3", title: "Call the bank" }], reminders_today: [{ id: "t4", title: "Water plants", time: "20:30" }] },
    inbox: { needs_you: 3, active: 7, points: ["גל שאלה על חמישי"] },
    loops: { waiting_on_me: 2, waiting_on_them: 1, top: [{ title: "Flight details", who: "Jamie" }] },
    suggestions: { count: 2, top: ["Photos for Grandma"] },
    people: { birthdays: [{ id: "p1", name: "Maya Cohen", in_days: 0 }], reach_out: [{ name: "Gal Levi", days_since: 34, typical_gap_days: 10 }] },
    watches: { waiting: ["Approve the transfer"], fired: [] },
    calls: { today: [{ title: "Dentist", kind: "event", pending: true }] },
    section_points: { events: ["x"], money: ["Electricity ₪312 due today"], israel_rail: ["הרכבת מתעכבת"], empty_one: [],
                      watches: ["Waiting for your OK: Approve the transfer", "Watch fired: Flights (2×)"] },
};
const tl = M.timeline(data, { nowMinutes: 10 * 60 });
check("timeline: all-day first, then events and today's reminders by time",
      eq(tl.map((r) => r.time), ["All day", "09:30", "11:00", "20:30"]) && tl[3].kind === "reminder" && eq(tl[3].ref, { type: "task", id: "t4" }), tl);
check("timeline: past and next from the moment it is read; the place and the end on the line under",
      tl[1].past && !tl[2].past && tl[2].next && !tl[3].next && !tl[0].past && tl[2].sub === "תל אביב · until 12:00", tl);
check("timeline: read for another day, nothing is past", M.timeline(data, {}).every((r) => !r.past && !r.next));

const needs = M.needs(data);
check("needs: Inbox, loops, tasks due and high priority, calls, watches, in that order",
      eq(needs.map((n) => n.key), ["inbox", "loops", "t0", "t1", "h0", "c0", "w0"]), needs.map((n) => n.key));
check("needs: counts in words, the Inbox's first point under it, its page by id",
      needs[0].title === "Three notifications need you" && needs[0].sub === "גל שאלה על חמישי" && needs[0].act.page === "inbox"
      && needs[1].title === "Two loops are waiting on you" && needs[1].sub === "Flight details · Jamie" && needs[1].act.opens === "loops");
check("needs: overdue warm with its date, due today amber; tasks open their page",
      needs[2].sub === "Overdue since 20 Nov" && needs[2].tone === "warm" && needs[3].sub === "Due today" && needs[3].tone === "amber"
      && eq(needs[2].act, { label: "Open", opens: "task", id: "t1" }));
check("needs: nothing at all → no rows", M.needs({}).length === 0);

const ppl = M.people(data);
check("people: a birthday today warm, then who to reach out to with the usual gap",
      ppl[0].sub === "Birthday today" && ppl[0].warm && ppl[1].sub === "Last in touch 34 days ago, usually every 10 days", ppl);
check("people: initials on a hashed hue, the same for the same name",
      M.initials("Maya Cohen") === "MC" && M.personHue("Maya Cohen") === M.personHue("Maya Cohen")
      && ["amber", "sage", "teal", "sky", "plum", "rose"].includes(M.personHue("גל")));

const sFromBrief = M.suggestions(data, null);
check("suggestions: without the live list, the briefing's titles with no actions",
      sFromBrief.count === 2 && sFromBrief.rows.length === 1 && sFromBrief.rows[0].id === null);
const live = [{ id: "s1", status: "pending", kind: "task", source_type: "call", payload: { title: "Photos" }, call: { contact: "Grandma Rose" } },
              { id: "s2", status: "accepted", kind: "task", payload: { title: "Done one" } },
              { id: "s3", status: "pending", kind: "event", source_type: "notification", payload: { title: "Dinner" } }];
const sLive = M.suggestions(data, live);
check("suggestions: the live pending ones, with ids and where they came from",
      sLive.count === 2 && eq(sLive.rows.map((r) => r.id), ["s1", "s3"]) && sLive.rows[0].sub === "Reminder, from a call with Grandma Rose"
      && sLive.rows[1].sub === "Event, from a notification", sLive);

const extra = M.extraSections(data);
check("other sections: money and an add-on's own from their lines; watches' fires (what waits is under Needs you); empty ones left out",
      eq(extra.map((x) => [x.key, x.title]), [["money", "Money"], ["israel_rail", "Israel rail"], ["watches", "Watching"]])
      && eq(extra[2].lines, ["Watch fired: Flights (2×)"]), extra);

const b = { date: "2026-12-07", edition: "morning", headline: "יום עמוס", points: ["One", "", "Two"], data, created_at: "2026-12-07T07:12:00+02:00" };
const v = M.briefingView(b, { today: "2026-12-07", hour: 8, nowMinutes: 8 * 60 });
check("view: the date, the greeting, Dana's headline and points, when it was made",
      v.dateLine === "Monday, 7 December" && v.greeting === "Good morning" && v.headline === "יום עמוס" && eq(v.points, ["One", "Two"])
      && v.madeAt === "Made at 07:12" && v.dayTitle === "Today" && v.hasDay && v.made, v);
const ev = M.briefingView({ ...b, edition: "evening", data: { ...data, for_date: "2026-12-08" } }, { today: "2026-12-07", hour: 21, nowMinutes: 21 * 60 });
check("view: the evening edition is titled for tomorrow, nothing in it past",
      ev.evening && ev.dateLine === "For Tuesday, 8 December" && ev.dayTitle === "Tomorrow" && ev.greeting === "Good evening"
      && ev.timeline.every((r) => !r.past), ev.dateLine);
const none = M.briefingView(null, { today: "2026-12-07", hour: 8 });
check("view: no briefing yet → not made, the day empty, today's date",
      !none.made && !none.hasDay && none.dateLine === "Monday, 7 December" && none.timeline.length === 0);
check("view: no briefing of the evening yet → tomorrow's date",
      M.briefingView(null, { edition: "evening", today: "2026-12-07", hour: 21 }).dateLine === "For Tuesday, 8 December");

// --- Weekly review --------------------------------------------------------------------------------
check("week: counts as words in a sentence",
      M.weekSentence({ done: 4, created: 6, overdue: 3 }) === "This week you finished four things and added six. Three are overdue."
      && M.weekSentence({ done: 1, created: 0, overdue: 0 }) === "This week you finished one thing."
      && M.weekSentence({ done: 0, created: 12, overdue: 1 }) === "This week nothing got finished, and you added 12. One is overdue.");
check("week: next week from the calendar, the title from the ISO week",
      M.nextWeekLine({ events: 12, busiest: { weekday: "Tue", count: 4 } }) === "Next week: 12 events, the busiest day Tue (4)."
      && M.nextWeekLine(null) === "" && M.weekTitle("2026-W50") === "Week 50");

const rv = {
    id: "r1", status: "pending", week: "2026-W50", groups: ["General", "Home", "Work"],
    sections: [{ key: "tasks", title: "Tasks", count: 2, more: 1 }, { key: "people", title: "People", count: 1, more: 0 }],
    items: [
        { ref: "a", type: "task", title: "Pay", section: "tasks", action: "reschedule", due_date: "2026-12-14", enabled: true, reason: "Overdue", facts: ["x"], actions: ["complete", "reschedule", "move_group", "snooze", "keep"], group: "General" },
        { ref: "b", type: "task", title: "Tap", section: "tasks", action: "keep", enabled: false, reason: "", facts: ["Untouched 24 days", "Home"], actions: ["complete", "move_group", "keep"], group: "General" },
        { ref: "c", type: "person", title: "Gal", section: "people", action: "reach_out", due_date: "2026-12-14", enabled: true, actions: ["reach_out", "snooze", "keep"] },
        { ref: "d", type: "x", title: "Loose", section: "gone", action: "keep", enabled: false, actions: ["keep"] },
    ],
};
const groups = M.sectionsOf(rv);
check("sections: the server's order, then the rest as Other", eq(groups.map((g) => [g.key, g.items.length]), [["tasks", 2], ["people", 1], ["", 1]]));
check("change label: the change in words with its date or group",
      M.changeLabel(rv.items[0]) === "Reschedule to Mon 14 Dec" && M.changeLabel({ action: "move_group", group: "Home" }) === "Move to Home"
      && M.changeLabel({ action: "snooze" }) === "Snooze for two weeks" && M.changeLabel(rv.items[2]) === "Reach out Mon 14 Dec"
      && M.changeLabel({ action: "keep" }) === "Keep as is" && M.changeLabel({ action: "complete" }) === "Mark done");
check("why: Dana's reason, else the facts", M.whyLine(rv.items[0]) === "Overdue" && M.whyLine(rv.items[1]) === "Untouched 24 days · Home");
check("apply: counts ticked changes (not keep)", M.changeCount(rv, {}) === 2 && M.changeCount(rv, { a: { enabled: false } }) === 1);
check("apply: the body carries every item with the user's edits",
      eq(M.applyBody(rv, { b: { action: "complete", enabled: true } }).items[1], { ref: "b", action: "complete", group: "General", enabled: true }));

const today = "2026-12-07";   // a Monday (weekday 1)
check("pick: snooze is two weeks out, whatever date the proposal had",
      M.pickAction(rv.items[0], undefined, "snooze", today, 1, rv.groups).due_date === "2026-12-21");
check("pick: a dated action keeps a date it has, else the next week's first day",
      M.withEdits(rv.items[0], { a: M.pickAction(rv.items[0], undefined, "reschedule", today, 1, rv.groups) }).due_date === "2026-12-14"
      && M.pickAction(rv.items[1], undefined, "reschedule", today, 1, rv.groups).due_date === "2026-12-13");
check("pick: a group move gets the first group that is not the item's own; keep unticks",
      M.pickAction(rv.items[1], undefined, "move_group", today, 1, rv.groups).group === "Home"
      && M.pickAction(rv.items[0], undefined, "keep", today, 1, rv.groups).enabled === false
      && M.pickAction(rv.items[1], undefined, "complete", today, 1, rv.groups).enabled === true);
const st = M.sectionState(groups[0], { b: { action: "complete", enabled: true } }, new Set(["tasks"]));
check("progress: a section's ticked count and whether it was looked at", eq(st, { on: 2, total: 2, done: true }));

const applied = { ...rv, status: "applied", result: { applied: 3, failed: 1, items: [
    { ref: "a", action: "reschedule", ok: true, result: "due 2026-12-15" },
    { ref: "b", action: "move_group", ok: true, result: "moved to Home" },
    { ref: "c", action: "reach_out", ok: true, result: "2be86dd4-d842-4fc2-b3ad-cd56ac29c087" },
    { ref: "d", action: "complete", ok: false, error: "it's gone" }] } };
const done = M.resultView(applied);
check("finished: the count, what changed in the past tense (the server's date and group), what couldn't",
      done.title === "Done: 3 changes made" && eq(done.made.map((x) => x.text), ["Rescheduled to Tue 15 Dec", "Moved to Home", "Reminder to reach out Mon 14 Dec"])
      && done.failed.length === 1 && done.failed[0].text === "Couldn't: it's gone" && done.line === "1 change couldn't be made.", done);
check("finished: a skipped week says so", M.resultView({ ...rv, status: "dismissed" }).title === "Skipped this week");
check("finished: nothing chosen", M.resultView({ ...rv, status: "applied", result: { applied: 0, failed: 0, items: [] } }).title === "Done: nothing to change");

console.log(`\n${pass} passed, ${failures.length} failed`);
if (failures.length) process.exit(1);
