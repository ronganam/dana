/**
 * Messages', its Board's and Loops page's pure part (addons/phone/web/inbox-core.js, DanaInboxCore): the views
 * (an old stored view moves to the default), the default view's sections (Needs you · Dana suggests ·
 * Everything else, what to clear counted apart), a row's two lines (sender / group / own title), times in
 * words on the writer's clock, initials and hues, suggestions in words, the loops' sections and lines.
 *
 * Run: bin/test test_web_inbox
 */

import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const SERVER = path.join(here, "..", "..", "..");
const sandbox = { console, JSON, Object, Array, String, Number, Math, Date, Map, Set, isNaN };
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(SERVER, "addons/phone/web/inbox-core.js"), "utf8"), sandbox);
const C = sandbox.DanaInboxCore;

let pass = 0;
const failures = [];
function check(name, cond, detail) {
  if (cond) { pass++; console.log(`[PASS] ${name}`); }
  else { failures.push(name); console.log(`[FAIL] ${name}${detail !== undefined ? " — " + JSON.stringify(detail) : ""}`); }
}
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// Views
check("views: the default first", C.VIEWS[0].id === "inbox");
check("views: old Needs you / Everything → inbox", C.viewId("needs") === "inbox" && C.viewId("all") === "inbox");
check("views: unknown → inbox, known kept", C.viewId("bogus") === "inbox" && C.viewId(null) === "inbox" && C.viewId("snoozed") === "snoozed");
check("views: labels in sentence case, no shouting", C.VIEWS.every((v) => v.label[0] === v.label[0].toUpperCase() && v.label.slice(1) === v.label.slice(1).toLowerCase()));

// Sections
const items = [
  { id: "a", bucket: "needs_you", sender: "Gal" }, { id: "b", bucket: "normal" }, { id: "c", bucket: "dismiss" },
  { id: "d", bucket: "needs_you", conversation: "ועד הבית" }, { id: "n", bucket: "needs_you", title: "New sign-in" }, { id: "e", bucket: "normal", sender: "Maya" },
];
const sugg = [{ id: "s1", kind: "task", payload: { title: "Call the plumber" } }];
const out = C.sections(items, sugg);
check("sections: Waiting for you · Worth knowing · Everything else", eq(out.sections.map((s) => s.title), ["Waiting for you", "Worth knowing", "Everything else"]));
check("sections: people's messages wait for you, in server order", eq(out.sections[0].items.map((n) => n.id), ["a", "d"]));
{
  const t = Date.parse("2026-12-15T12:00:00Z");
  const old = C.sections([{ id: "new", bucket: "needs_you", sender: "Gal", posted_at: "2026-12-15T09:00:00+02:00" },
    { id: "old", bucket: "needs_you", sender: "Maya", posted_at: "2026-12-14T11:00:00+02:00" }], [], t);
  check("sections: after a day a message no longer waits, it is worth knowing",
    eq(old.sections.map((s) => [s.key, s.items.map((n) => n.id)]), [["needs", ["new"]], ["know", ["old"]]]));
}
check("sections: an app's notice and Dana's suggestions are worth knowing", eq(out.sections[1].items.map((n) => n.id), ["n"]) && out.sections[1].suggestions.length === 1);
check("sections: everything else leaves out what to clear", eq(out.sections[2].items.map((n) => n.id), ["b", "e"]));
check("sections: what to clear is counted", out.clear === 1);
check("sections: empty ones are left out", eq(C.sections([{ id: "x", bucket: "normal" }], []).sections.map((s) => s.key), ["rest"]));
check("sections: nothing → none", C.sections([], []).sections.length === 0 && C.sections(null, null).clear === 0);
check("order: the rows of the sections, suggestions skipped", eq(C.order(out.sections).map((n) => n.id), ["a", "d", "n", "b", "e"]));
check("byApp: biggest group first", eq(C.byApp([{ package: "x", app_name: "X" }, { package: "y" }, { package: "y" }]).map((g) => [g.pkg, g.items.length]), [["y", 2], ["x", 1]]));

// Row text
check("row: sender is the title, text the line", eq(C.rowText({ sender: "Riley Brooks", title: "Riley Brooks", text: "On my way" }), { title: "Riley Brooks", line: "On my way" }));
check("row: a group shows the conversation, sender: text", eq(C.rowText({ sender: "מאיה", conversation: "ועד הבית", is_group: true, title: "ועד הבית", text: "אסיפה ביום חמישי" }),
  { title: "ועד הבית", line: "מאיה: אסיפה ביום חמישי" }));
check("row: no sender → its own title", eq(C.rowText({ title: "Out for delivery", text: "Arrives today", app_name: "Parcel" }), { title: "Out for delivery", line: "Arrives today" }));
check("row: a mail subject goes before the text", eq(C.rowText({ sender: "Northwind", title: "Your invoice", text: "Due Dec 15" }), { title: "Northwind", line: "Your invoice · Due Dec 15" }));
check("row: nothing but the app", eq(C.rowText({ package: "org.example.app" }), { title: "app", line: "app" }));
check("row: whitespace folded", C.rowText({ title: "T", text: "a\n\n b" }).line === "a b");

// Times on the writer's clock (+02:00), whatever zone runs the test
const now = Date.UTC(2026, 11, 6, 13, 0);   // 15:00 at +02:00, a Sunday
check("time: under a minute", C.timeLabel("2026-12-06T14:59:40+02:00", now) === "Now");
check("time: minutes", C.timeLabel("2026-12-06T14:45:00+02:00", now) === "15 min");
check("time: earlier today as a clock", C.timeLabel("2026-12-06T09:05:00+02:00", now) === "09:05");
check("time: yesterday", C.timeLabel("2026-12-05T23:30:00+02:00", now) === "Yesterday");
check("time: this week by weekday", C.timeLabel("2026-12-03T10:00:00+02:00", now) === "Thu");
check("time: older by date", C.timeLabel("2026-11-20T10:00:00+02:00", now) === "20 Nov");
check("time: unreadable → empty", C.timeLabel("soon", now) === "" && C.timeLabel(null, now) === "");
check("time: UTC Z is read", C.timeLabel("2026-12-06T12:30:00Z", now) === "30 min");
check("when: today / tomorrow / weekday / date",
  C.whenLabel("2026-12-06T20:00:00+02:00", now) === "Today 20:00" && C.whenLabel("2026-12-07T08:00:00+02:00", now) === "Tomorrow 08:00"
  && C.whenLabel("2026-12-10T08:00:00+02:00", now) === "Thu 08:00" && C.whenLabel("2026-12-24T08:00:00+02:00", now) === "24 Dec 08:00");

// Tiles
check("initials: two words", C.initials("Riley Brooks") === "RB");
check("initials: Hebrew one word", C.initials("גל") === "ג");
check("initials: symbols skipped, empty → ?", C.initials("  ") === "?" && C.initials("(Noa) Levi") === "NL");
check("hue: messaging apps teal, others steady", C.hue("com.whatsapp") === "teal" && C.hue("org.x.thing") === C.hue("org.x.thing"));

// Kicker
check("kicker: in words", C.kicker({ needs_you: 3, active: 9 }, 1, 2) === "2 waiting for you · 1 suggestion · 9 in all");
check("kicker: notices alone are not somebody waiting", C.kicker({ needs_you: 1, active: 4 }, 0, 0) === "4 in all");
check("kicker: nothing", C.kicker({}, 0) === "Nothing waiting");

// Suggestions
const st = C.suggText({ kind: "task", call: { contact: "Dr. Hale" }, payload: { title: "Book the dentist", triggers: { time: "2026-12-07T09:00:00+02:00" } } }, now);
check("suggestion: words, no emoji, no ISO", st.title === "Book the dentist" && st.line === "Reminder · from a call with Dr. Hale · Tomorrow 09:00" && st.action === "Add reminder", st);
check("suggestion: an event adds to the calendar", C.suggText({ kind: "event", payload: { title: "Dinner" } }, now).action === "Add to calendar");
check("suggestion: from a notification", C.suggText({ kind: "task", notification: { app_name: "WhatsApp", sender: "גל" }, payload: { title: "x", triggers: { wake: true } } }, now).line === "Reminder · from WhatsApp · גל · on waking");
check("suggestion: an update names the reminder it adds to", (() => { const u = C.suggText({ kind: "task_update", payload: { title: "x", task_title: "Cancel the gym" } }, now); return u.action === "Add to the reminder" && u.line.startsWith("Already on your list: Cancel the gym"); })());

// Loops
const loops = [
  { id: "1", direction: "waiting_on_them", title: "Send the quote", who: "Noa", app: "Phone", opened_at: "2026-12-06T12:00:00+02:00", count: 1 },
  { id: "2", direction: "waiting_on_me", title: "Reply to Dor", who: "Dor", app: "WhatsApp", opened_at: "2026-12-04T15:00:00+02:00", count: 1, proposal: "Dor wrote after this" },
];
const ls = C.loopSections(loops, "open");
check("loops: Waiting on you first", eq(ls.map((s) => s.title), ["Waiting on you", "Waiting on them"]));
check("loops: a closed view is one section", eq(C.loopSections(loops, "done").map((s) => s.title), ["Done"]) && C.loopSections([], "done").length === 0);
check("loops: line with who, app, age, done?", C.loopLine(loops[0], now) === "Noa · Phone · 3 h ago", C.loopLine(loops[0], now));
check("loops: the proposal asks", C.loopLine(loops[1], now).endsWith("Dor wrote after this — done?") && !C.loopLine(loops[1], now).includes("Dor · "));
check("loops: kicker", C.loopKicker({ waiting_on_me: 2, waiting_on_them: 1 }) === "2 waiting on you · 1 on others" && C.loopKicker({}) === "Nothing open");

// The reply under a message
check("earlier: what the notification says itself is not said twice", eq(C.earlier({ text: "Are you coming?\nTonight" }, [{ text: "Hi" }, { text: "Are you coming?" }, { text: "Tonight" }]), [{ text: "Hi" }])
  && eq(C.earlier({ text: "A long one that goes on" }, [{ text: "A long one…" }]), []) && eq(C.earlier({ text: "x" }, undefined), []));
const draft = { options: [{ label: "Yes", text: "Sure" }, { label: "No", text: "Sorry" }] };
check("reply: the answer picked fills the field", C.replyView({ draft, picked: 1 }).text === "Sorry" && C.replyView({ draft }).options.length === 2 && C.replyView({ draft }).more === "Write another");
check("reply: the user's own words stay, also when they emptied the field", C.replyView({ draft, typed: "Mine" }).text === "Mine" && C.replyView({ draft, typed: "" }).text === "");
check("reply: none yet, or being written", C.replyView({}).text === "" && C.replyView({}).more === "Suggest a reply" && C.replyView({ writing: true }).more === "Dana is writing a reply…");

console.log(`\n${pass} passed, ${failures.length} failed`);
if (failures.length) process.exit(1);
