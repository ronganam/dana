/**
 * The People page's pure part (addons/people/web/people-core.js, DanaPeopleCore): the hue of a name, the sort,
 * the cadence and birthday words, who needs you, a row's line, the contact sentence and its nudge, the list's
 * sections, the timeline's days, the phone digits and an entry's icon.
 *
 * Run: bin/test test_web_people
 */

import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const SERVER = path.join(here, "..", "..", "..");
const sandbox = { console, JSON, Object, Array, String, Number, Math, isNaN, isFinite, Date };
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(SERVER, "addons/people/web/people-core.js"), "utf8"), sandbox);
const P = sandbox.DanaPeopleCore;
// Calls and Household hash names the same way, so a person has one colour everywhere.
const csandbox = { console, JSON, Object, Array, String, Number, Math, isNaN, Date };
vm.createContext(csandbox);
vm.runInContext(fs.readFileSync(path.join(SERVER, "addons/phone/web/calls-core.js"), "utf8"), csandbox);

let pass = 0;
const failures = [];
function check(name, cond, detail) {
  if (cond) { pass++; console.log(`[PASS] ${name}`); }
  else { failures.push(name); console.log(`[FAIL] ${name}${detail !== undefined ? " — " + JSON.stringify(detail) : ""}`); }
}
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);

const names = ["Robin", "Gal", "Maya", "Noa Levi", "Sam Carter", "Riley Brooks", "Grandma Rose", "Taylor Quinn", "גל"];
check("hue: steady, one of the six", names.every((n) => P.hue(n) === P.hue(n) && /^(amber|sage|teal|sky|plum|rose)$/.test(P.hue(n))));
check("hue: spread (at least four hues over nine names)", new Set(names.map(P.hue)).size >= 4, names.map(P.hue));
check("hue: the same as Calls' avatar colour", names.every((n) => P.hue(n) === csandbox.DanaCallsCore.avatarColor(n)));
const hh = fs.readFileSync(path.join(SERVER, "static/household.js"), "utf8");
check("hue: Household hashes the same way (FNV-1a)", hh.includes("2166136261") && hh.includes("16777619"));

check("sort: known kept, old 'pinned' and junk read as recent", P.sortOf("name") === "name" && P.sortOf("pinned") === "recent" && P.sortOf(null) === "recent");
check("sort: one select of three", eq(P.SORTS.map((s) => s.id), ["recent", "drifting", "name"]));

check("cadence: words", P.cadence(1) === "usually daily" && P.cadence(7) === "usually weekly" && P.cadence(14) === "usually every two weeks"
  && P.cadence(30) === "usually monthly" && P.cadence(10.4) === "usually every 10 days" && P.cadence(null) === "" && P.cadence(0) === "");
check("birthday words", P.birthdayWords(0) === "Birthday today" && P.birthdayWords(1) === "Birthday tomorrow" && P.birthdayWords(5) === "Birthday in 5 days"
  && P.birthdayWords(20) === "" && P.birthdayWords(null) === "" && P.birthdayWords(5, 3) === "");

const gal = { name: "Gal", relation: "sister", pinned: true, birthday_in_days: null,
  stats: { last_contact_ago: "3 days ago", last_contact_kind: "call", typical_gap_days: 7, calls: 4, messages: 1, drifting: false, days_since: 3 } };
const maya = { name: "Maya", relation: "", pinned: false, birthday_in_days: 2,
  stats: { last_contact_ago: "", typical_gap_days: null, calls: 0, messages: 0, drifting: false } };
const noa = { name: "Noa Levi", relation: "friend", pinned: false, birthday_in_days: null,
  stats: { last_contact_ago: "40 days ago", last_contact_kind: "message", typical_gap_days: 14, calls: 0, messages: 0, drifting: true, days_since: 40 } };

check("needs you: drifting or a birthday within three days only", !P.needsYou(gal) && P.needsYou(maya) && P.needsYou(noa));
check("row line: relation · last in touch", eq(P.rowLine(gal), ["sister", "spoke 3 days ago"]), P.rowLine(gal));
check("row line: no contact and a birthday", eq(P.rowLine(maya), ["no contact yet", "birthday in 2 days"]), P.rowLine(maya));
check("row line: drifting says how long", eq(P.rowLine(noa), ["friend", "messaged 40 days ago", "40 days, usually every two weeks"]), P.rowLine(noa));

check("contact sentence: one sentence, no stat wall", P.contactSentence(gal) === "Last in touch 3 days ago · usually weekly · 4 calls, 1 message this month", P.contactSentence(gal));
check("contact sentence: nothing yet", P.contactSentence(maya) === "No calls or messages yet");
check("nudge: drifting in words, a birthday, else none", P.nudge(noa) === "It's been 40 days; you usually talk every 14." && P.nudge(maya) === "Birthday in 2 days" && P.nudge(gal) === "");

const secs = P.sections([gal, maya, noa], "recent");
check("sections: Pinned then Everyone else", eq(secs.map((s) => [s.title, s.people.length]), [["Pinned", 1], ["Everyone else", 2]]));
check("sections: no pinned → titled by the sort", eq(P.sections([maya], "name").map((s) => s.title), ["A–Z"]) && eq(P.sections([maya], "recent").map((s) => s.title), ["Recent"]));
check("sections: drifting is one section, empty for none", eq(P.sections([noa], "drifting").map((s) => s.title), ["Drifting"]) && P.sections([], "drifting").length === 0);

const now = new Date(2026, 11, 6, 15, 0);
check("day label", P.dayLabel(new Date(2026, 11, 6, 9).toISOString(), now) === "Today" && P.dayLabel(new Date(2026, 11, 5, 9).toISOString(), now) === "Yesterday"
  && P.dayLabel(new Date(2026, 11, 3, 9).toISOString(), now) === "Thu 3 Dec" && P.dayLabel(new Date(2025, 0, 2, 9).toISOString(), now) === "Thu 2 Jan 2025");
const tl = P.timelineDays([{ at: new Date(2026, 11, 6, 10).toISOString() }, { at: new Date(2026, 11, 6, 8).toISOString() }, { at: new Date(2026, 11, 1, 8).toISOString() }], now);
check("timeline: grouped by day in order", eq(tl.map((d) => [d.day, d.items.length]), [["Today", 2], ["Tue 1 Dec", 1]]), tl);

check("phone digits", P.phoneDigits({ phones: ["972 50-123"] }) === "97250123" && P.phoneDigits({ phones: [] }) === "");
check("event icon", P.eventIcon({ type: "call", direction: "missed" }) === "phone-missed" && P.eventIcon({ type: "call", direction: "outgoing" }) === "phone-outgoing"
  && P.eventIcon({ type: "call" }) === "phone-incoming" && P.eventIcon({ type: "message" }) === "message-circle");

console.log(`\n${pass} passed, ${failures.length} failed`);
if (failures.length) process.exit(1);
