/**
 * The full-screen moments' pure part (static/moments-core.js, DanaMoments): the routes the pushes open (#briefing,
 * #briefing/evening, #review), the morning briefing's page (the weather line, the day with its free stretches and the
 * time now, Dana's points with what each is about, what needs you, what can wait; nothing said twice) and the weekly
 * review's (what needs a yes, what Dana will do by verb, the labels, Apply's count and body, the week, the result).
 * On the fixture the Android tests read too: tests/fixtures/moments_web.json.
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
check("moments-core.js sets globalThis.DanaMoments", Boolean(M && M.briefingView && M.reviewPlan));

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
check("weather: one quiet line, rain from 20%", w.text === "Partly cloudy, 17°, up to 21° · 30% chance of rain" && w.icon === "cloud-sun", w);
check("weather: low rain left out, an unknown condition kept as words, none without a temperature",
      M.weatherLine({ condition: "sunny", temperature: 25, rain_chance: 10 }).text === "Sunny, 25°"
      && M.weatherLine({ condition: "smoky_haze", temperature: 20 }).text === "Smoky haze, 20°" && M.weatherLine(null) === null
      && M.weatherLine({ condition: "sunny" }) === null);

const fx = JSON.parse(fs.readFileSync(path.join(SERVER, "tests/fixtures/moments_web.json"), "utf8"));
const at = { today: "2026-12-09", hour: 8, nowMinutes: 8 * 60 + 20 };
const live = Array.isArray(fx.suggestions) ? fx.suggestions : fx.suggestions.suggestions;
const v = M.briefingView(fx.briefing, { ...at, live });
check("view: the greeting and date, Dana's headline, when it was made",
      v.kicker === "Good morning · Wednesday, 9 December" && v.headline === fx.briefing.headline && v.madeAt === "Made at 07:12" && v.dayTitle === "Today" && v.made, v.kicker);
check("matters: each point with its item's icon and action; the day and the sky, drawn elsewhere, last",
      eq(v.matters.map((r) => r.kind), ["reply", "bill", "birthday", "unusual", "event", "weather"])
      && eq(v.matters[0].done, { kind: "loop", id: "l1", title: "Sign the lease" }) && v.matters[4].act === null && v.matters[5].icon === "cloud-rain", v.matters);
const said = new Set(v.matters.map((r) => r.ref).filter(Boolean));
check("nothing is said twice", [...v.needs, ...v.also.flatMap((g) => g.rows)].every((r) => !said.has(r.ref)));
check("needs: a job, a watch, then late reminders; the rest of the loops and the Inbox counted",
      eq(v.needs.slice(0, 3).map((r) => r.kind), ["job", "ok", "late"]) && v.needs[2].warm && v.moreLoops === 9 && v.inbox.title === "16 notifications need you", v.needs);
check("can wait: one group per kind, suggestions with their ids",
      v.also.find((g) => g.key === "suggestions").rows.length === live.length && v.also.find((g) => g.key === "suggestions").rows.every((r) => r.suggestion));
const done = M.briefingView(fx.briefing, { ...at, handled: new Set(["loops/l1"]) }).matters[0];
const gone = M.briefingView(fx.briefing_live, at).matters[0];
check("finished here, or dealt with since", done.handled && done.here && gone.handled && !gone.here);
check("the day: all-day titles, now with what is free, the free stretches, what is next",
      v.day.allDay.length === 2 && eq(v.day.entries[0], { type: "now", time: "08:20", text: "Free until 09:30" })
      && eq(v.day.entries.filter((e) => e.type === "free").map((e) => e.text), ["Free 09:45–11:00", "Free 13:30–16:15", "Free 16:45–18:00"])
      && v.day.entries.find((e) => e.next).title === "Standup", v.day);
check("the day: what is over folds in the afternoon; another day has no now",
      M.dayPlan(fx.briefing.data, 15 * 60).earlier.length > 1 && M.dayPlan(fx.briefing.data, null).entries.every((e) => e.type !== "now"));
const ev = M.briefingView({ ...fx.briefing, edition: "evening", data: { ...fx.briefing.data, for_date: "2026-12-10" } }, { ...at, hour: 21 });
check("view: the evening edition is tomorrow's", ev.evening && ev.kicker === "Tomorrow · Thursday, 10 December" && ev.dayTitle === "Tomorrow" && ev.day.entries.every((e) => !e.past));
const none = M.briefingView(null, at);
check("view: no briefing yet", !none.made && none.headline === "Good morning" && !none.matters.length && !none.needs.length && !none.also.length);
check("view: no briefing of the evening yet → tomorrow's date",
      M.briefingView(null, { edition: "evening", today: "2026-12-07", hour: 21 }).kicker === "Tomorrow · Tuesday, 8 December");

// --- Weekly review --------------------------------------------------------------------------------
const rv = fx.review;
const plan = M.reviewPlan(rv, {});
check("plan: what needs a yes, unanswered; nothing of it in Apply",
      eq(plan.ask.map((i) => [i.action, i.answer]), [["delete", null], ["accept", null], ["target", null]]) && M.changeCount(rv, {}) === 11, plan.ask);
check("plan: one row per verb, the thing itself when there is one",
      plan.groups[0].title === "Give 3 reminders new dates" && plan.groups[1].title === "Renew the passport" && plan.groups[1].sub.startsWith("Comes back at a good moment · ")
      && plan.groups.find((g) => g.type === "person_proposal").sub.startsWith("Robin's birthday"), plan.groups.map((g) => [g.title, g.sub]));
check("plan: what stays as it is", plan.kept.length === 1 && plan.leftOut.length === 1);
const edits = { a1: { action: "keep", enabled: false }, a5: { action: "delete", enabled: true }, d1: { action: "keep", enabled: false } };
const ed = M.reviewPlan(rv, edits);
check("plan: a changed choice stays in its place; answers are read from the edits",
      ed.groups[0].items.length === 3 && ed.groups[0].on === 2 && eq(ed.ask.map((i) => i.answer), [true, false, null]));
check("question: names the thing", M.question(rv.items.find((i) => i.ref === "a5")).text === "Delete ‘Call about the old phone plan’?" && M.question(rv.items.find((i) => i.ref === "a5")).danger);
check("apply: deletions are said apart", M.applyLabel(rv, {}) === "Apply 11 changes" && M.applyLabel(rv, edits) === "Apply 10 changes and 1 deletion"
      && M.applyLabel({ items: [] }, {}) === "Nothing to apply", M.applyLabel(rv, edits));
check("apply: the body carries every item with the user's edits",
      M.applyBody(rv, edits).items.length === rv.items.length && M.applyBody(rv, edits).items.find((i) => i.ref === "a5").enabled === true);
check("change label: the change in words with its date or group",
      M.changeLabel({ action: "reschedule", due_date: "2026-12-14" }) === "Move to Mon 14 Dec" && M.changeLabel({ action: "move_group", group: "Home" }) === "Move to Home"
      && M.changeLabel({ action: "snooze" }) === "Snooze for two weeks" && M.changeLabel({ action: "keep" }) === "Keep");
check("facts in words", M.factsLine({ facts: ["due 2026-12-02 (10 days ago)", "snoozed 2×"] }) === "Due Wed 2 Dec (10 days ago) · Snoozed 2×");

const today = "2026-12-07", groups = ["General", "Home", "Work"];   // a Monday (weekday 1)
const dated = { ref: "a", action: "reschedule", due_date: "2026-12-14", group: "General" }, loose = { ref: "b", action: "keep", group: "General" };
check("pick: snooze is two weeks out, whatever date the proposal had", M.pickAction(dated, undefined, "snooze", today, 1, groups).due_date === "2026-12-21");
check("pick: a dated action keeps a date it has, else the next week's first day",
      M.withEdits(dated, { a: M.pickAction(dated, undefined, "reschedule", today, 1, groups) }).due_date === "2026-12-14"
      && M.pickAction(loose, undefined, "reschedule", today, 1, groups).due_date === "2026-12-13");
check("pick: a group move gets the first group that is not the item's own; keep unticks",
      M.pickAction(loose, undefined, "move_group", today, 1, groups).group === "Home" && M.pickAction(dated, undefined, "keep", today, 1, groups).enabled === false
      && M.pickAction(loose, undefined, "complete", today, 1, groups).enabled === true);

const wk = M.weekView(rv);
check("week: finished, spending against a usual week, every day of the next one",
      wk.done.title === "9 things finished" && wk.money.sub === "₪448 less than a usual week" && wk.days.length === 7 && wk.busiest === "2026-12-15" && M.weekTitle("2026-W50") === "Week 50", wk);
check("week: no day stands out when two are as busy", M.weekView({ next_week: { days: [{ date: "2026-12-13", count: 2 }, { date: "2026-12-14", count: 2 }] } }).busiest === null);

const res = M.resultView({ ...rv, status: "applied", result: fx.apply_answer });
check("finished: what changed in the past tense with its undo; what was dealt with since isn't a failure",
      res.title === "4 changes made" && res.line === "1 was already dealt with." && res.rows[0].state === "settled"
      && eq(res.rows.slice(1).map((x) => [x.text, x.undo]), [["Moved to Sun 13 Dec", "u1"], ["Deleted", "u2"], ["First step added: Clear one shelf", "u3"], ["Saved", "u4"]]), res);
check("finished: a real failure says why",
      M.resultView({ ...rv, status: "applied", result: { applied: 0, failed: 1, items: [{ ref: "a1", action: "complete", ok: false, error: "no connection" }] } }).rows[0].text === "Couldn't: no connection");
check("finished: a skipped week says so; nothing chosen", M.resultView({ ...rv, status: "dismissed" }).title === "Skipped this week"
      && M.resultView({ ...rv, status: "applied", result: { applied: 0, failed: 0, items: [] } }).title === "Nothing to change");

console.log(`\n${pass} passed, ${failures.length} failed`);
if (failures.length) process.exit(1);
