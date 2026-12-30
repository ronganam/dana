/**
 * Messages', its Board's and Loops page's pure part (addons/phone/web/inbox-core.js, DanaInboxCore): the views
 * (an old stored view moves to the default), the default view's sections (Needs you ·
 * Everything else, what to clear counted apart), a row's two lines (sender / group / own title), times in
 * words on the writer's clock, initials and hues, the loops' sections and lines.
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
const out = C.sections(items);
check("sections: Waiting for you · Worth knowing · Everything else", eq(out.sections.map((s) => s.title), ["Waiting for you", "Worth knowing", "Everything else"]));
check("sections: people's messages wait for you, in server order", eq(out.sections[0].items.map((n) => n.id), ["a", "d"]));
{
  const t = Date.parse("2026-12-15T12:00:00Z");
  const old = C.sections([{ id: "new", bucket: "needs_you", sender: "Gal", posted_at: "2026-12-15T09:00:00+02:00" },
    { id: "old", bucket: "needs_you", sender: "Maya", posted_at: "2026-12-14T11:00:00+02:00" }], t);
  check("sections: after a day a message no longer waits, it is worth knowing",
    eq(old.sections.map((s) => [s.key, s.items.map((n) => n.id)]), [["needs", ["new"]], ["know", ["old"]]]));
}
check("sections: an app's notice is worth knowing", eq(out.sections[1].items.map((n) => n.id), ["n"]));
check("sections: everything else leaves out what to clear", eq(out.sections[2].items.map((n) => n.id), ["b", "e"]));
check("sections: what to clear is counted", out.clear === 1);
check("sections: empty ones are left out", eq(C.sections([{ id: "x", bucket: "normal" }]).sections.map((s) => s.key), ["rest"]));
check("sections: nothing → none", C.sections([]).sections.length === 0 && C.sections(null).clear === 0);
check("order: the rows of the sections", eq(C.order(out.sections).map((n) => n.id), ["a", "d", "n", "b", "e"]));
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
check("kicker: in words", C.kicker({ needs_you: 3, active: 9 }, 2) === "2 waiting for you · 9 in all");
check("kicker: notices alone are not somebody waiting", C.kicker({ needs_you: 1, active: 4 }, 0) === "4 in all");
check("kicker: nothing", C.kicker({}, 0) === "Nothing waiting");

// Loops
const loops = [
  { id: "1", direction: "waiting_on_them", title: "Send the quote", who: "Noa", app: "Phone", opened_at: "2026-12-06T12:00:00+02:00", count: 1 },
  { id: "2", direction: "waiting_on_me", title: "Reply to Dor", who: "Dor", app: "WhatsApp", opened_at: "2026-12-04T15:00:00+02:00", count: 1, proposal: "Dor wrote after this" },
];
const waits = [...loops, { id: "3", direction: "waiting_on_me", title: "Call back Dor", who: "dor ", source: "missed_call", app: "Phone", phone: "+972500000011", detail: "", opened_at: "2026-12-06T12:00:00+02:00", count: 2 }];
const [dor, ...nobody] = C.loopPeople(waits, "me", "3");
check("waiting: one card for each person, the one a link named first", nobody.length === 0 && eq(dor.loops.map((l) => l.id), ["3", "2"]) && dor.phone === "+972500000011" && dor.chat === "");
check("waiting: on others is the other view", eq(C.loopPeople(waits, "them").map((p) => p.name), ["Noa"]));
check("waiting: where it came from", C.loopFrom(waits[2], now) === "2 missed calls · 3 h ago", C.loopFrom(waits[2], now));
check("loops: line with who, app, age", C.loopLine(loops[0], now) === "Noa · Phone · 3 h ago", C.loopLine(loops[0], now));

// The reply under a message
check("earlier: what the notification says itself is not said twice", eq(C.earlier({ text: "Are you coming?\nTonight" }, [{ text: "Hi" }, { text: "Are you coming?" }, { text: "Tonight" }]), [{ text: "Hi" }])
  && eq(C.earlier({ text: "A long one that goes on" }, [{ text: "A long one…" }]), []) && eq(C.earlier({ text: "x" }, undefined), []));
const draft = { options: [{ label: "Yes", text: "Sure" }, { label: "No", text: "Sorry" }] };
check("reply: the answer picked fills the field", C.replyView({ draft, picked: 1 }).text === "Sorry" && C.replyView({ draft }).options.length === 2 && C.replyView({ draft }).more === "Write another");
check("reply: the user's own words stay, also when they emptied the field", C.replyView({ draft, typed: "Mine" }).text === "Mine" && C.replyView({ draft, typed: "" }).text === "");
check("reply: none yet, or being written", C.replyView({}).text === "" && C.replyView({}).more === "Suggest a reply" && C.replyView({ writing: true }).more === "Dana is writing a reply…");

console.log(`\n${pass} passed, ${failures.length} failed`);
if (failures.length) process.exit(1);
