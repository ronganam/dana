/**
 * The web Now screen's pure part (static/app-now-core.js, DanaNow): hues by kind (unknown kinds sky), the date line and the lede's fallback, the day's items (past / next, refs, hidden when empty, the calendar note), the header (greeting, date, lede) and the calm line, Next's timeline rows (today first, past / next), approvals answered in place (a connected app's held call too, from the server's now_web.json), the Home tiles (state words, disabled when unreachable, the optimistic toggle and its receipt, the Edit checklist), the primary's label and body with choices / checks, what client actions open, acting optimistically and restoring, reconciling a refresh (only new cards are added), the notifications line, "Updated … ago", keyboard steps, a notification's app icon (src, letter fallback, other kinds keep the dot).
 *
 * Run: bin/test test_web_now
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
vm.runInContext(fs.readFileSync(path.join(SERVER, "static/app-cards-core.js"), "utf8"), sb);
vm.runInContext(fs.readFileSync(path.join(SERVER, "static/app-now-core.js"), "utf8"), sb);
const N = sb.DanaNow;
check("app-now-core.js sets globalThis.DanaNow", Boolean(N && N.dayCells && N.reconcile));

// --- Hues -----------------------------------------------------------------------------------------
const hue = (kind, ref) => N.hueOf({ kind, ref });
check("approval ember, notification teal, reminder amber, check rose, review sky",
      [hue("approval"), hue("notification"), hue("reminder"), hue("check"), hue("review")].join() === "ember,teal,amber,rose,sky");
check("a suggestion is plum, a call's suggestion sage",
      hue("suggestion", { type: "notification", id: "n1" }) === "plum" && hue("suggestion", { type: "call", id: "c1" }) === "sage");
check("money: a charge that stands out rose, a saving sage",
      hue("money", { type: "transaction", id: "1" }) === "rose" && hue("money", { type: "saving", id: "x" }) === "sage");
check("a kind Dana does not know (an addon's own, e.g. trains) is sky", hue("israel_rail") === "sky" && hue(undefined) === "sky");
check("day items: reminders amber, events and anything else sky",
      N.dayHue({ kind: "reminder" }) === "amber" && N.dayHue({ kind: "event" }) === "sky" && N.dayHue({ kind: "train" }) === "sky");

// --- Header ---------------------------------------------------------------------------------------
check("the date line in sentence case from the server's own clock", N.dateLine("2026-11-22T14:58:55+02:00") === "Sunday, 22 November", N.dateLine("2026-11-22T14:58:55+02:00"));
check("the date line ignores the browser's zone (late at night, a +14 offset)", N.dateLine("2026-01-01T23:59:00+14:00") === "Thursday, 1 January");
check("an unreadable time gives no date line", N.dateLine("soon") === "" && N.dateLine(null) === "");
check("the lede is the server's when it has one", N.ledeLine({ lede: "Noa at 19:30.", items: [] }) === "Noa at 19:30.");
check("no lede and nothing waiting: \"Nothing needs you right now.\"",
      N.ledeLine({ lede: null, items: [], now: "2026-11-22T09:00:00+02:00" }) === "Nothing needs you right now.");
check("no lede but cards waiting: a line from the time of day, never \"Nothing needs you\"",
      N.ledeLine({ lede: null, items: [{ id: "x" }], now: "2026-11-22T09:00:00+02:00" }) === "Good morning."
      && N.ledeLine({ lede: "  ", items: [{ id: "x" }], now: "2026-11-22T20:00:00+02:00" }) === "Good evening.");
check("the clock runs on from the payload's now", N.minutesNow("2026-11-22T14:58:00+02:00", 1000, 1000 + 5 * 60000) === 15 * 60 + 3
      && N.clock(15 * 60 + 3) === "15:03");

// --- Day strip ------------------------------------------------------------------------------------
const slot = (key, items = []) => ({ key, label: /^\d+$/.test(key) ? `${key.padStart(2, "0")}:00` : key, items });
const DAY = { calendar: true, slots: [
    slot("15", [{ title: "Call the plumber", kind: "reminder", task_id: "t9", time: "15:10" }]),
    slot("16"), slot("17"), slot("18"),
    slot("19", [{ title: "Dinner with Noa", kind: "event", time: "19:30", event_id: "e1" }, { title: "Train to Haifa", kind: "train", time: "19:45" }]),
    slot("20"), slot("21"),
    slot("home", [{ title: "Take out the trash", kind: "reminder", task_id: "t2" }]),
    slot("wake"),
] };
const day = N.dayCells(DAY, 15 * 60 + 20);
check("cells: the hours with items and At home; empty hours and an empty On waking left out",
      eq(day.cells.map(c => c.type), ["hour", "hour", "home"]), plain(day.cells.map(c => c.type)));
check("an item whose time has gone by on the user's clock is past", day.cells[0].items[0].past === true);
check("the next one is the first timed item still to come", day.cells[1].items[0].next === true
      && day.cells.flatMap(c => c.items).filter(i => i.next).length === 1);
check("refs come from <type>_id fields; none without one",
      eq(day.cells[1].items[0].ref, { type: "event", id: "e1" }) && day.cells[1].items[1].ref === null
      && eq(day.cells[2].items[0].ref, { type: "task", id: "t2" }));
check("items carry their hue", day.cells[0].items[0].hue === "amber" && day.cells[1].items[0].hue === "sky");
// --- Header, calm -----------------------------------------------------------------------------------
check("the greeting follows the user's clock",
      N.greeting("2026-11-22T09:00:00+02:00") === "Good morning" && N.greeting("2026-11-22T14:00:00+02:00") === "Good afternoon"
      && N.greeting("2026-11-22T20:00:00+02:00") === "Good evening" && N.greeting("2026-11-22T02:00:00+02:00") === "Still up");
check("the header: greeting, date and the server's lede (\"\" without one)",
      eq(N.header({ now: "2026-11-22T20:00:00+02:00", lede: " Noa at 19:30. " }), { title: "Good evening", date: "Sunday, 22 November", lede: "Noa at 19:30." })
      && N.header({ now: "2026-11-22T20:00:00+02:00", lede: null }).lede === "");
check("the calm line only when nothing needs you",
      N.calmLine({ items: [] }) === "Nothing needs you right now." && N.calmLine({ items: [{ id: "a" }] }) === ""
      && N.calmLine({ items: [{ id: "a" }] }, []) === "Nothing needs you right now.");

// --- Next: the timeline ------------------------------------------------------------------------------
const NEXT = { ...DAY, today: [{ title: "יום הולדת לגל", kind: "event", all_day: true, event_id: "e7" }, { title: "Pay the bill", kind: "reminder", task_id: "t5" }] };
const next = N.nextRows(NEXT, 15 * 60 + 20);
check("Next: today's untimed items first as \"Today\", then by time, then At home",
      eq(next.rows.map(r => r.when), ["Today", "Today", "15:10", "19:30", "19:45", "At home"]), plain(next.rows.map(r => r.when)));
check("Next: a passed time is past, the first timed one to come is next (one only)",
      next.rows[2].past === true && next.rows[3].next === true && next.rows.filter(r => r.next).length === 1);
check("Next: all-day items are never past nor next, and keep their refs",
      next.rows[0].allDay && !next.rows[0].past && !next.rows[0].next && eq(next.rows[0].ref, { type: "event", id: "e7" })
      && eq(next.rows[1].ref, { type: "task", id: "t5" }) && next.rows[1].hue === "amber");
check("Next: an hour slot item without its own time is past only once its hour is over",
      N.nextRows({ slots: [slot("15", [{ title: "x" }])] }, 15 * 60 + 30).rows[0].past === false
      && N.nextRows({ slots: [slot("15", [{ title: "x" }])] }, 16 * 60).rows[0].past === true);
check("Next: nothing today hides it; the calendar note still says so",
      N.nextRows({ slots: [], today: [], calendar: false }, 900).show === false && N.nextRows({ calendar: false }, 900).calendarNote === true);

// --- Approvals answered in place ------------------------------------------------------------------
const APPROVAL = {
    id: "approval:main", kind: "approval", title: "Send a WhatsApp message to ⁨גל⁩", asked: "תגידי לגל שאני מאחר",
    card: { title: "Send a WhatsApp message to ⁨גל⁩", question: "Send a WhatsApp message to ⁨גל⁩?", body_label: "Message",
            body: "אני מאחר בעשר דקות", facts: [["To", "גל"]], yes: "Send", no: "Don't send" },
    primary: { action: "open", label: "Review", client: true },
    secondary: [{ action: "approve", label: "Send", args: { call_id: "c1" } }, { action: "deny", label: "Don't send", args: { call_id: "c1" } }],
    ref: { type: "thread", id: "main" },
};
const ap = N.approvalOf(APPROVAL);
check("an approval with its card is answered in place: the question, the exact words, the yes / no words and their actions",
      ap && ap.view.question === "Send a WhatsApp message to ⁨גל⁩?" && ap.view.body === "אני מאחר בעשר דקות"
      && ap.view.yes === "Send" && ap.view.no === "Don't send" && ap.yes === 0 && ap.no === 1, plain(ap));
check("the user's request is kept apart (one muted line), the facts as pairs",
      ap.view.asked === "תגידי לגל שאני מאחר" && eq(ap.view.facts, [["To", "גל"]]));
check("a pick or a card without approve / deny stays a row (its pill opens the thread)",
      N.approvalOf({ ...APPROVAL, card: undefined }) === null && N.approvalOf({ ...APPROVAL, secondary: [] }) === null
      && N.approvalOf({ kind: "notification" }) === null && N.approvalOf(null) === null);

// --- A connected app's held call (the server's fixture, tests/fixtures/now_web.json) ----------------------
const HELD = JSON.parse(fs.readFileSync(path.join(here, "fixtures/now_web.json"), "utf8")).held[0];
check("held calls come first among what needs you; a payload without the key is as before",
      eq(N.needsItems({ held: [HELD], items: [APPROVAL] }).map(i => i.id), [HELD.id, "approval:main"])
      && N.needsItems({ items: [APPROVAL] }).length === 1 && N.needsItems(null).length === 0);
const hp = N.approvalOf(HELD);
check("a held call is answered in place like a chat approval: its card says which app asks",
      hp && hp.view.question === HELD.card.question && HELD.card.question.includes("Claude")
      && hp.view.yes === HELD.card.yes && hp.view.no === HELD.card.no && hp.yes === 0 && hp.no === 1, plain(hp));
check("its Approve / Deny go to the connector's answer, not /api/now/act",
      eq(N.heldRequest(HELD, HELD.secondary[0]), { path: HELD.answer, body: { action: "approve" } })
      && eq(N.heldRequest(HELD, HELD.secondary[1]), { path: HELD.answer, body: { action: "deny" } })
      && N.heldRequest(APPROVAL, APPROVAL.secondary[0]) === null && N.heldRequest(HELD, { action: "open" }) === null);
check("only the card's yes (its whole text shown) says read: the server refuses an approve without it",
      eq(N.heldRequest(HELD, HELD.secondary[0], true), { path: HELD.answer, body: { action: "approve", read: true } })
      && eq(N.heldRequest(HELD, HELD.secondary[1], true), { path: HELD.answer, body: { action: "deny" } })
      && eq(N.actBody(APPROVAL, APPROVAL.secondary[0], null, false, true).args, { ...(APPROVAL.secondary[0].args || {}), read: true })
      && !("read" in (N.actBody(APPROVAL, APPROVAL.secondary[0], null, false).args || {}))
      && !("read" in (N.actBody(APPROVAL, APPROVAL.secondary[1], null, false, true).args || {})));
check("a refusal with the server's sentence (read first, paused) shows that sentence",
      N.heldOutcome(409, { error: "read_first", detail: "Open this request in Dana." }).message === "Open this request in Dana."
      && N.heldOutcome(409, { error: "paused", detail: "Every connected app is paused." }).message === "Every connected app is paused.");
check("answering it: done / denied keep the card gone; already answered or expired brings no retry",
      N.heldOutcome(200, { held: { status: "approved" } }).ok && N.heldOutcome(200, { held: { status: "denied" } }).message === "Denied"
      && !N.heldOutcome(409, {}).ok && !N.heldOutcome(404, {}).ok && !N.heldOutcome(0, null).ok);

// --- Home tiles -------------------------------------------------------------------------------------
const HOME = { reachable: true, custom: false, pinned: [
    { entity_id: "light.living_room", name: "Living room light", domain: "light", state: "on", is_on: true, can_toggle: true },
    { entity_id: "cover.gate", name: "Gate", domain: "cover", state: "closed", is_on: false, can_toggle: true },
    { entity_id: "climate.ac", name: "AC", domain: "climate", state: "cool", is_on: true, can_toggle: false, current_temperature: 25.5 },
    { entity_id: "media_player.tv", name: "TV", domain: "media_player", state: "playing", is_on: true, can_toggle: true },
    { entity_id: "sensor.temp", name: "Outside", domain: "sensor", state: "21.4", is_on: null, can_toggle: false, unit: "°C" },
    { entity_id: "switch.gone", name: "Old plug", domain: "switch", state: "unavailable", is_on: null, can_toggle: true },
] };
const hv = N.homeView(HOME);
check("Home: one tile per pinned entity with its state in words",
      eq(hv.tiles.map(t => t.state), ["On", "Closed", "Cool · 25.5°", "Playing", "21.4 °C", "Unavailable"]), plain(hv.tiles.map(t => t.state)));
check("Home: icons by domain, toggles only where Home Assistant can, an unavailable one disabled",
      hv.tiles[0].icon === "lightbulb" && hv.tiles[1].icon === "blinds" && hv.tiles[0].canToggle && !hv.tiles[2].canToggle
      && hv.tiles[5].disabled && !hv.tiles[5].canToggle && !hv.tiles[0].disabled);
check("Home: Home Assistant not answering disables every tile (the last states read)",
      N.homeView({ ...HOME, reachable: false }).tiles.every(t => t.disabled) && N.homeView({ ...HOME, reachable: false }).reachable === false);
check("Home: no `home` (no add-on) shows nothing", N.homeView(undefined).show === false && N.homeView({}).show === false);
const flipped = N.toggled(HOME.pinned[0]);
check("a toggle flips the tile at once, with its receipt",
      flipped.is_on === false && flipped.state === "off" && N.toggleReceipt(flipped) === "Living room light off"
      && N.toggleReceipt(N.toggled(HOME.pinned[1])) === "Gate open" && HOME.pinned[0].is_on === true);
const choices = N.pinChoices([{ entity_id: "switch.kettle", name: "Kettle", domain: "switch" }, { entity_id: "light.living_room", name: "Living room light", domain: "light" },
                              { entity_id: "fan.office", name: "Office fan", domain: "fan" }], HOME.pinned.slice(0, 2));
check("the Edit checklist: the pinned first (checked) in their order, then the rest by domain and name",
      eq(choices.map(c => [c.entity_id, c.checked]), [["light.living_room", true], ["cover.gate", true], ["fan.office", false], ["switch.kettle", false]]),
      plain(choices.map(c => c.entity_id)));
const empty = N.dayCells({ calendar: true, slots: [slot("15"), slot("home"), slot("wake")] }, 900);
check("nothing in any slot: the strip hides", empty.show === false && empty.cells.length === 0 && empty.calendarNote === false);
check("the calendar couldn't be read: the note shows even with an empty day", N.dayCells({ calendar: false, slots: [] }, 900).calendarNote === true);
check("no day at all is an empty strip", N.dayCells(undefined, null).show === false);

// --- Actions --------------------------------------------------------------------------------------
const SUG = {
    id: "sug:cs1", kind: "suggestion", title: "Bring the ladder", ref: { type: "call", id: "c1" },
    primary: { action: "accept", label: "Add to reminders", args: { triggers: {} } },
    secondary: [{ action: "dismiss", label: "Dismiss" }],
    blocks: [{ type: "text", label: "From the call", text: "…" },
             { type: "choices", label: "Remind me", key: "triggers", options: [
                 { label: "No reminder", value: {}, selected: true, action_label: "Add to reminders", message: "Added" },
                 { label: "Tomorrow 09:00", value: { time: "2026-11-23 09:00" }, selected: false, action_label: "Remind me tomorrow 09:00", message: "Reminder set · tomorrow 09:00" }] }],
};
check("the primary's label follows the server's selected choice", N.primaryLabel(SUG, null) === "Add to reminders");
const picked = { choices: { triggers: 1 }, checks: {} };
check("picking another choice changes the primary's label and the promised message",
      N.primaryLabel(SUG, picked) === "Remind me tomorrow 09:00" && N.chosenMessage(SUG, picked) === "Reminder set · tomorrow 09:00");
check("the primary sends the chosen value as args[key], over its own args",
      eq(N.actBody(SUG, SUG.primary, picked, true), { id: "sug:cs1", action: "accept", args: { triggers: { time: "2026-11-23 09:00" } } }));
check("a secondary action sends only its own args", eq(N.actBody(SUG, SUG.secondary[0], picked, false), { id: "sug:cs1", action: "dismiss" }));
check("snooze args are carried", eq(N.actBody({ id: "task:t1" }, { action: "snooze", args: { minutes: 60 } }, null, false),
      { id: "task:t1", action: "snooze", args: { minutes: 60 } }));
const REVIEW = { id: "review:3", kind: "review", primary: { action: "apply", label: "Apply" }, ref: { type: "review", id: "3" },
                 blocks: [{ type: "checks", label: "Proposed", key: "items", options: [
                     { label: "a", value: "task:1", checked: true }, { label: "b", value: "task:2", checked: false }, { label: "c", value: "task:3", checked: true }] }] };
check("checks: the server's checked values by default", eq(N.actBody(REVIEW, REVIEW.primary, null, true).args, { items: ["task:1", "task:3"] }));
check("checks: the user's own ticks", eq(N.actBody(REVIEW, REVIEW.primary, { checks: { items: [1] } }, true).args, { items: ["task:2"] }));

const opens = (type) => ({ task: "tasks", call: "calls" }[type] || null);
const target = (item, action, expanded) => plain(N.clientTarget(item, action, { expanded, opens }));
check("reply cannot be done on the web", target({ id: "notif:1", ref: { type: "notification" } }, { action: "reply", client: true }).type === "reply"
      && N.canDo({ action: "reply", client: true }) === false && N.canDo({ action: "dismiss" }) === true);
check("an approval's open goes to its thread", eq(target({ ref: { type: "thread", id: "main" } }, { action: "open", client: true }), { type: "session", id: "main" }));
check("a review's open goes to the review screen", target({ ref: { type: "review", id: "3" }, blocks: [{}] }, { action: "open" }).id === "review");
check("Ask Dana on a charge or a saving starts its context chat",
      eq(target({ ref: { type: "transaction", id: 7 }, blocks: [{}] }, { action: "open" }), { type: "context", kind: "transaction", id: "7" })
      && target({ ref: { type: "saving", id: "phone_plan" } }, { action: "open" }).kind === "saving");
check("open on a folded card with blocks expands it first", target({ ref: { type: "check", id: "wake" }, blocks: [{}] }, { action: "open" }, false).type === "expand");
check("open on an expanded card goes to the page that opens its ref, with the id",
      eq(target({ ref: { type: "task", id: "t1" }, blocks: [{}] }, { action: "open" }, true), { type: "page", id: "tasks", arg: "t1" }));
check("open with no page for the ref folds an expanded card back, else does nothing",
      target({ ref: { type: "alert", id: "a1" }, blocks: [{}] }, { action: "open" }, true).type === "expand"
      && target({ ref: { type: "alert", id: "a1" } }, { action: "open" }, false).type === "none");
check("a self-check's card opens Needs attention on its check once unfolded",
      eq(target({ ref: { type: "check", id: "wake" }, blocks: [{}] }, { action: "open" }, true), { type: "screen", id: "attention", arg: "wake" })
      && eq(target({ ref: { type: "check", id: "reconnect:calendar" } }, { action: "open" }, false), { type: "screen", id: "attention", arg: "reconnect:calendar" }));
check("a fix's client actions: the addon's connect flow, a screen, an https link (nothing else)",
      eq(target({ ref: { type: "check", id: "reconnect:calendar" } }, { action: "connect", args: { addon: "calendar" }, client: true }), { type: "connect", addon: "calendar" })
      && eq(target({ ref: { type: "check", id: "push" } }, { action: "screen", args: { screen: "devices" }, client: true }), { type: "screen", id: "devices" })
      && eq(target({}, { action: "url", args: { url: "https://example.com/help" }, client: true }), { type: "url", url: "https://example.com/help" })
      && target({}, { action: "url", args: { url: "javascript:alert(1)" }, client: true }).type === "none"
      && target({}, { action: "connect", args: {}, client: true }).type === "none");
check("a reconnect card is rose", N.hueOf({ kind: "reconnect" }) === "rose");

// --- Optimistic acting, refreshes ---------------------------------------------------------------------
const A = { id: "a", title: "A" }, B = { id: "b", title: "B" }, Cc = { id: "c", title: "C" };
const out = N.removeItem([A, B, Cc], "b");
check("acting removes the card at once and remembers where it was", eq(out.items.map(i => i.id), ["a", "c"]) && out.index === 1 && out.removed.id === "b");
check("removing a card that is not there changes nothing", N.removeItem([A], "zz").index === -1 && N.removeItem([A], "zz").items.length === 1);
check("an error puts it back where it was", eq(N.restoreItem(out.items, out.removed, out.index).map(i => i.id), ["a", "b", "c"]));
check("…unless a refresh brought it back already", eq(N.restoreItem([A, B, Cc], B, 0).map(i => i.id), ["a", "b", "c"]));
check("…and past the end it goes last", eq(N.restoreItem([A], B, 9).map(i => i.id), ["a", "b"]));
const rec = N.reconcile([A, B], [A, { id: "b", title: "B2" }, Cc], new Set());
check("a refresh: new cards are added, changed ones redrawn, unchanged ones kept",
      eq(rec.added, ["c"]) && eq(rec.changed, ["b"]) && eq(rec.removed, []) && rec.items.length === 3);
const rec2 = N.reconcile([A, B, Cc], [A, B, Cc, { id: "d" }], ["b"]);
check("a card being acted on stays off screen even if the server still has it, and is not \"removed\"",
      eq(rec2.items.map(i => i.id), ["a", "c", "d"]) && eq(rec2.added, ["d"]) && eq(rec2.removed, []));
check("a card the server dropped is removed", eq(N.reconcile([A, B], [A], []).removed, ["b"]));
check("the same payload twice: nothing added or changed (no arrival again)",
      (() => { const r = N.reconcile([A, B], [A, B], []); return !r.added.length && !r.changed.length && !r.removed.length; })());

// --- The rest -----------------------------------------------------------------------------------------
check("the notifications line", N.notificationsLine({ total: 17, needs_you: 1, noise: 11 }) === "17 notifications · 1 needs you · 11 noise"
      && N.notificationsLine({ total: 1, needs_you: 0, noise: 0 }) === "1 notification"
      && N.notificationsLine({ total: 3, needs_you: 2, noise: 0 }) === "3 notifications · 2 need you");
check("no notifications: no line", N.notificationsLine({ total: 0 }) === "" && N.notificationsLine(undefined) === "");
check("Updated … ago", N.updatedAgo(0, 20000) === "Updated just now" && N.updatedAgo(0, 125000) === "Updated 2 min ago"
      && N.updatedAgo(0, 3 * 3600000 + 5) === "Updated 3 h ago");
check("keyboard steps stay inside the list", N.step(-1, 1, 3) === 0 && N.step(-1, -1, 3) === 2 && N.step(2, 1, 3) === 2
      && N.step(0, -1, 3) === 0 && N.step(1, 1, 3) === 2 && N.step(0, 1, 0) === -1);
check("Hebrew is right-to-left", N.isRtl("להזמין טכנאי") === true && N.isRtl("Call Sam") === false);

// --- App icons ------------------------------------------------------------------------------------------
const notif = (notification) => ({ id: "notif:1", kind: "notification", notification });
check("a notification card gets its app's icon and letter",
      eq(N.appIcon(notif({ package: "com.whatsapp", app: "WhatsApp" })),
         { package: "com.whatsapp", src: "/api/phone/app-icons/com.whatsapp.png", letter: "W" }));
check("no app name: the letter is the package's last part",
      N.appIcon(notif({ package: "com.example.bank" })).letter === "B");
check("a package the server refuses: no src, the letter tile only",
      eq(N.appIcon(notif({ package: "../x", app: "x" })), { package: "../x", src: "", letter: "X" })
      && N.appIcon(notif({ package: "a." + "b".repeat(200), app: "Long" })).src === "");
check("other kinds and a notification without a package keep the dot",
      N.appIcon({ kind: "suggestion", notification: { package: "com.whatsapp" } }) === null
      && N.appIcon(notif({})) === null && N.appIcon({ kind: "notification" }) === null && N.appIcon(null) === null);

// --- The shell names no addon page in the Now files ----------------------------------------------------
const src = ["app-now-core.js", "app-now.js"].map(f => fs.readFileSync(path.join(SERVER, "static", f), "utf8")).join("\n");
const named = ["tasks", "inbox", "calls", "calendar", "money", "people", "shopping", "projects", "memory"].filter(p => src.includes(`"${p}"`));
check("the Now screen names no addon page (it opens pages by the ref types they declare)", !named.length, named);

// --- The briefing row (opens the full-screen briefing) --------------------------------------------
const br = N.briefingRow({ briefing: { edition: "morning", date: "2026-12-07", headline: "יום עמוס" } });
check("briefing row: the morning's headline, Open",
      br && br.edition === "morning" && br.made && br.title === "Your morning briefing" && br.sub === "יום עמוס" && br.action === "Open", br);
const notYet = N.briefingRow({ briefing: { edition: "morning", headline: null } });
check("briefing row: not made yet → Make it", notYet && !notYet.made && notYet.action === "Make it");
check("briefing row: the evening edition is tomorrow's; none without the field",
      N.briefingRow({ briefing: { edition: "evening", headline: "Rain tomorrow" } }).title === "Tomorrow's briefing"
      && N.briefingRow({}) === null && N.briefingRow({ briefing: null }) === null);
check("briefing row: the lede that only repeats its headline is left out; another lede stays",
      N.ledeBesides("יום עמוס.", br) === "" && N.ledeBesides("Noa at 19:30.", br) === "Noa at 19:30." && N.ledeBesides("יום עמוס.", notYet) === "יום עמוס.");

console.log(`\n${failures.length ? `${failures.length} check(s) failed` : "All checks passed"} (${pass} passed)`);
process.exit(failures.length ? 1 : 0);
