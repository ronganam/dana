/**
 * The Calls page's pure part (addons/phone/web/calls-core.js, DanaCallsCore): the other side of a call,
 * a steady avatar colour, the search over caller / receiver / title / summary, durations and the
 * right-to-left test, day sections, times, the gist, transcript turns and suggestion rows.
 *
 * Run: bin/test test_web_calls
 */

import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const SERVER = path.join(here, "..", "..", "..");
const sandbox = { console, JSON, Object, Array, String, Number, Math, isNaN, Date };
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(SERVER, "addons/phone/web/calls-core.js"), "utf8"), sandbox);
const C = sandbox.DanaCallsCore;

let pass = 0;
const failures = [];
function check(name, cond, detail) {
  if (cond) { pass++; console.log(`[PASS] ${name}`); }
  else { failures.push(name); console.log(`[FAIL] ${name}${detail !== undefined ? " — " + JSON.stringify(detail) : ""}`); }
}
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);

const calls = [
  { id: "c1", caller: "Me", receiver: "Noa Levi", title: "Dentist appointment", summary: "Moved to Thursday." },
  { id: "c2", caller: "Gal", receiver: "Me", title: "Weekend plans", summary: "Hiking on Saturday." },
  { id: "c3", caller: "", receiver: "", title: "", summary: null },
  { id: "c4", caller: "Me", receiver: null, title: "Voice memo", summary: "שיחה עם הבנק" },
];

check("contact: the receiver when I called, the caller when they did, Unknown for nobody",
  eq(calls.map(C.contactOf), ["Noa Levi", "Gal", "Unknown", "Unknown"]));
check("avatar colour: steady for a name, one of the palette", C.avatarColor("Gal") === C.avatarColor("Gal")
  && /^(rose|sky|sage|plum|amber|teal)$/.test(C.avatarColor("Noa Levi")) && /^(rose|sky|sage|plum|amber|teal)$/.test(C.avatarColor("")));
check("search: none gives every call, a copy", eq(C.filterCalls(calls, "").map((c) => c.id), ["c1", "c2", "c3", "c4"]) && C.filterCalls(calls, "") !== calls);
check("search: caller, receiver, title or summary, any case",
  eq(C.filterCalls(calls, "noa").map((c) => c.id), ["c1"]) && eq(C.filterCalls(calls, " GAL ").map((c) => c.id), ["c2"])
  && eq(C.filterCalls(calls, "saturday").map((c) => c.id), ["c2"]) && eq(C.filterCalls(calls, "memo").map((c) => c.id), ["c4"])
  && eq(C.filterCalls(calls, "zzz"), []) && eq(C.filterCalls(null, "x"), []));
check("duration: m:ss, 0:00 for none", C.duration(0) === "0:00" && C.duration(null) === "0:00" && C.duration(65) === "1:05" && C.duration(600.7) === "10:00");
check("right to left: Hebrew yes, English no", C.isRtl(calls[3].summary) === true && C.isRtl(calls[0].summary) === false && C.isRtl(null) === false);

// Day sections and times (local time, as the browser shows them).
const now = new Date(2026, 11, 6, 15, 0);
const at = (d, h, m) => new Date(2026, 11, d, h, m).toISOString();
check("day label: Today, Yesterday, then weekday day month", C.dayLabel(at(6, 9, 5), now) === "Today"
  && C.dayLabel(at(5, 23, 59), now) === "Yesterday" && C.dayLabel(at(3, 10, 0), now) === "Thu 3 Dec"
  && C.dayLabel(new Date(2025, 0, 2, 9).toISOString(), now) === "Thu 2 Jan 2025" && C.dayLabel("nope", now) === "Earlier");
check("time of day: 24 h with zeros", C.timeOf(at(6, 9, 5)) === "09:05" && C.timeOf("") === "");
const grouped = C.groupByDay([{ id: "a", call_timestamp: at(6, 13, 0) }, { id: "b", call_timestamp: at(6, 9, 0) },
  { id: "c", call_timestamp: at(5, 20, 0) }, { id: "d", call_timestamp: at(3, 8, 0) }], now);
check("group by day: one section per day, in order", eq(grouped.map((g) => [g.label, g.calls.map((c) => c.id)]),
  [["Today", ["a", "b"]], ["Yesterday", ["c"]], ["Thu 3 Dec", ["d"]]]) && eq(C.groupByDay([], now), []));
check("initials: two letters, titles skipped, # for a number", C.initials("Dr. Morgan Hale") === "MH" && C.initials("Gal") === "G"
  && C.initials("+972 50") === "#" && C.initials("נועה לוי") === "נל");
check("gist: the title, still working, or the failure in words", eq(C.gist({ title: "Weekend", status: "ready" }), { text: "Weekend", tone: "" })
  && C.gist({ status: "processing" }).text === "Transcribing…"
  && eq(C.gist({ status: "failed", error: "No model" }), { text: "Couldn't analyse: No model", tone: "error" })
  && C.gist({ summary: "S" }).text === "S" && C.gist({}).text === "Phone call");
check("meta line: direction, day and time, length", C.metaLine({ direction: "incoming", call_timestamp: at(6, 13, 25), duration_seconds: 74 }, now) === "Incoming · Today, 13:25 · 1 min"
  && C.metaLine({ call_timestamp: at(3, 8, 0), duration_seconds: 40 }, now) === "Thu 3 Dec, 08:00 · 40 s");
check("a call's facts are their sentences, never an object; the summary is not repeated",
  eq(C.factTexts([{ kind: "date", text: "Monday at nine" }, "Plain", { kind: "x" }, null, "Sum"], "Sum"), ["Monday at nine", "Plain"]) && eq(C.factTexts(undefined), []));
check("transcript turns: lines with speakers", eq(C.transcriptTurns("Gal: Hi\n\nMe: Hello there"), [{ speaker: "Gal", text: "Hi" }, { speaker: "Me", text: "Hello there" }]));
check("transcript turns: one line split at dashes, none for empty", eq(C.transcriptTurns("Hi — Monday works. — Great"), [{ speaker: "", text: "Hi" },
  { speaker: "", text: "Monday works." }, { speaker: "", text: "Great" }]) && eq(C.transcriptTurns(""), []) && eq(C.transcriptTurns(null), []));
check("transcript turns: a Hebrew speaker, a URL is no speaker", eq(C.transcriptTurns("נועה: שלום"), [{ speaker: "נועה", text: "שלום" }])
  && C.transcriptTurns("https://example.com/x is the link")[0].speaker === "");
const sr = C.suggestionRow({ kind: "task", status: "pending", payload: { title: "Call back", due_date: "2026-12-08" } });
check("suggestion row: title, kind and due, the action", sr.title === "Call back" && sr.sub === "Reminder · due 2026-12-08" && sr.action === "Add reminder" && sr.state === "pending");
check("suggestion row: an event, an expired one, an addon's label", C.suggestionRow({ kind: "event", payload: { title: "Dinner" } }).action === "Add to calendar"
  && C.suggestionRow({ kind: "task", status: "dismissed", result_ref: "expired", payload: { title: "x" } }).sub === "Reminder · expired"
  && C.suggestionRow({ kind: "entry_update", payload: { title: "y", action_label: "Update the page" } }).action === "Update the page");

console.log(`\n${failures.length ? `${failures.length} check(s) failed` : "All checks passed"} (${pass} passed)`);
process.exit(failures.length ? 1 : 0);
