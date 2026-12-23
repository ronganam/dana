/**
 * Add-on screens on the web (static/addon-screen.js), on the server's own payload (tests/fixtures/screens_web.json,
 * written by `WRITE_WEB_FIXTURE=1 bin/test test_screens`; the Android tests read it too).
 *
 * The pure part: routes, form values and their types, filters, the option search, a day in words. Then the whole
 * screen on a small document whose innerHTML refuses to be set: every part of the fixture drawn, someone's markup
 * shown as text, filters applied at once (the old answer dimmed, a late one ignored, a failed one taken back), a
 * form's values typed and its missing ones said, the confirm questions and the 409 round, Undo, what is being
 * typed kept through a refresh, Back, a screen that is gone.
 *
 * Run: bin/test test_web_screens
 */

import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const SERVER = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const F = JSON.parse(fs.readFileSync(path.join(SERVER, "tests", "fixtures", "screens_web.json"), "utf8"));

let pass = 0;
const failures = [];
function check(name, cond, detail = "") {
    if (cond) { pass++; console.log(`[PASS] ${name}`); }
    else { failures.push(name); console.log(`[FAIL] ${name}${detail !== "" ? " — " + JSON.stringify(detail) : ""}`); }
}
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const copy = (v) => JSON.parse(JSON.stringify(v));

// ---------- a small document ----------
let focused = null;
class El {
    constructor(tag) { this.tagName = tag.toUpperCase(); this.children = []; this.parentNode = null; this.attrs = new Map(); this.on = {}; this.own = ""; this.value = ""; this.checked = false; this.scrollTop = 0; }
    setAttribute(k, v) { this.attrs.set(k, String(v)); }
    getAttribute(k) { return this.attrs.has(k) ? this.attrs.get(k) : null; }
    removeAttribute(k) { this.attrs.delete(k); }
    get hidden() { return this.attrs.has("hidden"); }
    set hidden(v) { if (v) this.attrs.set("hidden", ""); else this.attrs.delete("hidden"); }
    get classList() {
        const all = () => (this.getAttribute("class") || "").split(/\s+/).filter(Boolean);
        return { contains: (c) => all().includes(c), toggle: (c, on) => this.setAttribute("class", [...all().filter((x) => x !== c), ...(on ? [c] : [])].join(" ")) };
    }
    set innerHTML(_) { throw new Error("a value was put in as HTML"); }
    set textContent(v) { this.children = []; this.own = String(v); }
    get textContent() { return this.own + this.children.map((c) => c.textContent).join(""); }
    appendChild(c) { return this.insertBefore(c, null); }
    insertBefore(c, before) {
        if (c.parentNode) c.remove();
        this.children.splice(before ? this.children.indexOf(before) : this.children.length, 0, c);
        c.parentNode = this;
        return c;
    }
    remove() {
        if (focused && this.contains(focused)) focused = null;
        if (this.parentNode) this.parentNode.children = this.parentNode.children.filter((x) => x !== this);
        this.parentNode = null;
    }
    contains(x) { for (let e = x; e; e = e.parentNode) if (e === this) return true; return false; }
    get isConnected() { return document.body.contains(this); }
    focus() { if (this.isConnected) focused = this; }
    addEventListener(name, fn) { (this.on[name] = this.on[name] || []).push(fn); }
    fire(name, more = {}) {
        const e = { target: this, defaultPrevented: false, stopped: false, preventDefault() { this.defaultPrevented = true; }, stopPropagation() { this.stopped = true; }, ...more };
        for (let el = this; el && !e.stopped; el = el.parentNode) { e.currentTarget = el; for (const fn of el.on[name] || []) fn(e); }
        return e;
    }
    click() { this.focus(); this.fire("click"); }
    matches(sel) {
        return sel.split(",").some((s) => {
            const m = /^([a-z0-9]*)((?:\.[a-z0-9-]+)*)(?:\[([a-z-]+)(?:="([^"]*)")?\])?$/i.exec(s.trim());
            return m && (!m[1] || this.tagName === m[1].toUpperCase()) && m[2].split(".").filter(Boolean).every((c) => this.classList.contains(c))
                && (!m[3] || (this.attrs.has(m[3]) && (m[4] === undefined || this.getAttribute(m[3]) === m[4])));
        });
    }
    querySelectorAll(sel) { return this.children.flatMap((c) => [...(c.matches(sel) ? [c] : []), ...c.querySelectorAll(sel)]); }
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}
const document = { body: new El("body"), hidden: false, createElement: (t) => new El(t), addEventListener() {}, get activeElement() { return focused || this.body; },
                   getElementById: (id) => document.body.querySelector(`[id="${id}"]`) };
const panel = new El("section");
panel.setAttribute("id", "panel-screens");
document.body.appendChild(panel);

// ---------- the shell around it ----------
const location = { pathname: "/", search: "", hash: "" };
const entries = [{ state: null, url: "/" }];
let at = 0;
const goTo = () => { const u = new URL(entries[at].url, "http://x/"); Object.assign(location, { pathname: u.pathname, search: u.search, hash: u.hash }); };
const winOn = {};
const history = {
    get state() { return entries[at].state; },
    pushState(state, _, url) { entries.splice(at + 1); entries.push({ state: copy(state), url }); at++; goTo(); },
    replaceState(state, _, url) { entries[at] = { state: copy(state), url: url || entries[at].url }; goTo(); },
    back() { queueMicrotask(() => { if (at > 0) { at--; goTo(); winOn.popstate(); } }); },
};
const toasts = [], menus = [], calls = [], timers = [];
let tab = "more";
let answer = () => ({ status: 200, body: F.screen });
const sb = {
    console, URLSearchParams, URL, Map, Set, Promise, JSON, Object, Array, String, Number, Boolean, Math, Date, RegExp, encodeURIComponent,
    document, location, history,
    addEventListener: (n, fn) => { winOn[n] = fn; },
    setTimeout: (fn, ms) => { timers.push({ fn, ms }); return timers.length; }, clearTimeout: (id) => { if (timers[id - 1]) timers[id - 1].off = true; },
    fetch: async (url, init) => {
        const call = { method: init.method, url, body: init.body ? JSON.parse(init.body) : undefined };
        calls.push(call);
        const r = await answer(call);
        if (!r) throw new TypeError("offline");
        return { status: r.status, json: async () => copy(r.body) };
    },
    showAppToast: (text, action, sticky) => toasts.push({ text, action, sticky: Boolean(sticky) }),
    nav: { entries: [{ addon: "garden", id: "screens/garden/beds", label: "Garden", nav: true }] },
    highlightNav() {},
    routeOf: () => null,
    openScreen: (id, arg) => {
        const from = tab;
        tab = id.split("/")[0];
        if (tab === "screens") sb.DanaScreens.show(arg || id, from); else sb.DanaScreens.hide(id);
    },
    Dana: { menu: (anchor, items) => menus.push(items), motion: { arrive() {} } },
};
sb.window = sb;
vm.createContext(sb);
vm.runInContext(fs.readFileSync(path.join(SERVER, "static/addon-screen.js"), "utf8"), sb, { filename: "static/addon-screen.js" });
const C = sb.DanaScreensCore;
const settle = async () => { for (let i = 0; i < 30; i++) await Promise.resolve(); };
const $ = (sel) => document.body.querySelector(sel);
const $$ = (sel) => document.body.querySelectorAll(sel);
const key = (k) => $(`[data-k="${k}"]`);
const texts = (sel) => $$(sel).map((e) => e.textContent);
const type = (el, v) => { el.focus(); el.value = v; el.fire("input"); };
const acts = () => calls.filter((c) => c.method === "POST").map((c) => [c.url, c.body]);
const reset = () => { calls.length = 0; toasts.length = 0; };

// ---------- the pure part ----------
check("a link names its screen and params, however it is written",
      eq(C.parse("/screens/garden/bed?id=1&name=a%26b"), { addon: "garden", id: "bed", params: { id: "1", name: "a&b" } })
      && eq(C.parse("garden/beds"), { addon: "garden", id: "beds", params: {} })
      && C.pathOf(C.parse("/screens/garden/bed?name=a%26b")) === "/screens/garden/bed?name=a%26b");
check("anything else is no screen", ["", null, "/screens/garden", "/jobs/12/x/y", "/screens/../x", "https://evil.example/a/b"].every((l) => C.parse(l) === null));
const inputs = [{ name: "name", type: "text", required: true }, { name: "days", type: "number", value: 3 }, { name: "wet", type: "toggle", value: true },
                { name: "notes", type: "multiline", value: "א\nb" }, { name: "photo", type: "photo", value: "x" }];
const start = C.initialValues(inputs);
check("a form starts with the server's values; an input of an unknown type is left out", eq(start, { name: "", days: "3", wet: true, notes: "א\nb" }), start);
check("an action gets the values typed over its own args; a long text keeps its line breaks",
      eq(C.argsFor({ args: { kind: "raised" } }, inputs, { ...start, name: "בזיליקום", days: " 2.5 " }), { kind: "raised", name: "בזיליקום", days: 2.5, wet: true, notes: "א\nb" }));
check("a screen gets them as text, a toggle as 1 / 0",
      eq(C.openFor("garden", { screen: "beds", params: { room: 4 } }, inputs.slice(0, 3), { ...start, name: " x " }), { addon: "garden", id: "beds", params: { room: "4", name: "x", days: "3", wet: "1" } }));
check("what is missing or no number is said by input", eq(Object.keys(C.problems(inputs, { ...start, name: " ", days: "two" })), ["name", "days"]) && eq(C.problems(inputs, { ...start, name: "x", days: "" }), {}));
check("a form whose required input cannot be drawn is not a form", C.needsUpdate([{ name: "p", type: "photo", required: true }]) && !C.needsUpdate(inputs));
const stations = [{ value: "1", label: "Tel Aviv-Savidor Center", hint: "תל אביב סבידור מרכז" }, { value: "2", label: "Haifa (Razi'el)", hint: "חיפה" }];
check("the option search: every word, in the label or the hint, quotes and dashes ignored",
      eq(["aviv sav", "חיפה", "raziel", " ", "eilat"].map((q) => C.matching(stations, q).map((o) => o.value).join()), ["1", "2", "2", "1,2", ""]));
const day = new Date(2026, 11, 31);
check("a day in words", eq(["2026-12-31", "2027-01-01", "2026-12-30", "2026-12-09", "2027-02-01", "soon"].map((d) => C.dayWords(d, day)),
      ["Today", "Tomorrow", "Yesterday", "Wed 9 Dec", "Mon 1 Feb 2027", ""]));

// ---------- every part of the fixture ----------
sb.openScreen("screens/garden/beds");
check("a screen opens with its own address over the place it came from",
      location.pathname === "/screens/garden/beds" && entries[0].state.danaTab === "more" && $(".ads-skel") !== null);
await settle();
const s = F.screen;
check("the header: title, subtitle, the one filled button, no arrow for a place of the Library",
      $("h1").textContent === s.title && $(".ibx-kicker").textContent === s.subtitle && key("primary").textContent === "Add a bed" && !key("back"));
check("the sections and rows, with initials, a value, a state in its tone, a button",
      eq(texts(".dn-section-title"), s.sections.map((x) => x.title)) && eq(texts(".dn-item-title"), s.sections[0].rows.map((r) => r.title))
      && $(".ads-initials").textContent === "HB" && $(".ads-value").textContent === "3 plants" && $(".ads-state").classList.contains("good") && key("r0.2").textContent === "Weed"
      && $(".ads-text").textContent === s.sections[1].text);
check("every input type has its control",
      eq(["season", "count", "wet", "day", "at", "name"].map((n) => { const e = key(`f2.${n}`); return e.tagName + ":" + e.getAttribute("type"); }),
         ["BUTTON:button", "INPUT:text", "INPUT:checkbox", "INPUT:date", "INPUT:time", "INPUT:text"])
      && key("f3.notes").tagName === "TEXTAREA" && key("f3.notes").value === "Stake the tall ones.\nלהשקות לפני תשע" && key("f3.notes").getAttribute("maxlength") === "4000");
check("someone's words take their own direction", $$(".dn-item-title, .dn-item-sub, .ads-text, .dn-section-title, h1, textarea").every((e) => e.getAttribute("dir") === "auto"));

// ---------- forms, the question, the 409, Undo ----------
reset();
key("f2").parentNode.fire("submit");
check("a form with a required input empty is not sent: it says so there and takes the keyboard to it",
      calls.length === 0 && focused === key("f2.name") && key("f2.name").getAttribute("aria-invalid") === "true");
answer = (c) => (c.method === "POST" ? { status: 400, body: { error: "refused", message: "Give the bed a name." } } : { status: 200, body: F.screen });
type(key("f3.bed"), "Herbs");
type(key("f3.notes"), "one\n\nשתיים");
key("f3").parentNode.fire("submit");
await settle();
check("a form sends its values to its action; a refusal shows beside it and what was written stays",
      eq(acts(), [["/api/screens/garden/act", { action: "note", args: { bed: "Herbs", notes: "one\n\nשתיים" }, confirmed: false }]])
      && $$(".ads-problem").some((e) => !e.hidden && e.textContent === "Give the bed a name.") && key("f3.notes").value === "one\n\nשתיים");
const typing = key("f3.notes");
typing.focus();
answer = () => ({ status: 200, body: { ...copy(F.screen), subtitle: "Season: late", sections: copy(F.screen.sections).map((x, i) => (i ? x : { ...x, rows: x.rows.slice(1) })) } });
const refresh = timers.filter((t) => !t.off).pop();
check("a screen with `refresh` reads itself again after that long", refresh.ms > 55000 && refresh.ms <= 60000, refresh.ms);
refresh.fn();
await settle();
check("its refresh draws the new rows and leaves the form being written alone",
      $(".ibx-kicker").textContent === "Season: late" && $$(".dn-item-title").length === 2 && key("f3.notes") === typing && focused === typing,
      [$(".ibx-kicker").textContent, texts(".dn-item-title"), key("f3.notes") === typing, focused === typing]);
reset();
answer = (c) => (c.method === "POST" ? { status: 200, body: { ok: true, message: "Saved", undo_id: "u1" } } : { status: 200, body: F.screen });
key("f3").parentNode.fire("submit");
await settle();
check("done: its message with Undo, the screen read again, the form started over",
      toasts[0].text === "Saved" && toasts[0].action.label === "Undo" && calls[1].url === "/api/screens/garden/beds" && key("f3.notes").value.startsWith("Stake"));
toasts[0].action.run();
await settle();
check("Undo undoes it and reads the screen again", calls[2].url === "/api/undo/u1" && toasts[1].text === "Undone" && calls[3].url === "/api/screens/garden/beds");

reset();
key("m0.1").click();
menus.pop()[0].onSelect();
await settle();
check("an action with a question asks first: nothing is sent, the keyboard is on the no of a destructive one",
      calls.length === 0 && $(".ads-question").textContent === F.screen.sections[0].rows[1].menu[0].confirm && focused.textContent === "Cancel");
focused.fire("keydown", { key: "Escape" });
await settle();
check("Escape is no, and the keyboard goes back", !$(".ibx-modal") && calls.length === 0 && focused === key("m0.1"));
key("m0.1").click();
menus.pop()[0].onSelect();
await settle();
$(".ibx-modal").querySelectorAll("button").find((b) => b.textContent === "Dig up").click();
await settle();
check("yes sends it as confirmed", eq(acts()[0], ["/api/screens/garden/act", { tool: "garden_dig_up", args: { bed: "Herbs" }, confirmed: true }]));

reset();
answer = (c) => (c.method !== "POST" ? { status: 200, body: F.screen } : c.body.confirmed ? { status: 200, body: { ok: true, message: "Weeded" } }
    : { status: 409, body: { error: "needs_confirmation", confirm: "Weed the back bed. Go ahead?" } });
key("r0.2").click();
await settle();
check("a 409 asks with the server's words", $(".ads-question").textContent === "Weed the back bed. Go ahead?" && acts().length === 1);
$(".ibx-modal").querySelectorAll("button").find((b) => b.textContent === "Weed").click();
await settle();
check("and yes sends the same again, confirmed", acts().length === 2 && acts()[1][1].confirmed === true && acts()[1][1].args.bed === "Back bed" && toasts[0].text === "Weeded");
reset();
answer = (c) => (c.method === "POST" ? null : { status: 200, body: F.screen });
key("r0.2").click();
await settle();
check("a row's button that failed says so until it is dismissed", toasts[0].sticky && /No connection/.test(toasts[0].text));

// ---------- filters ----------
reset();
let let1, let2;
const other = (from, subtitle) => { const w = copy(F.screen); w.subtitle = subtitle; w.filters.inputs[0].value = from; return { status: 200, body: w }; };
answer = (c) => new Promise((r) => { if (let1) let2 = r; else let1 = r; });
const deep = entries.length;
key("q-swap").click();
await settle();
check("the swap applies at once: every filter in the address, no new step for Back, the old answer dimmed and out of reach",
      calls[0].url === "/api/screens/garden/beds?from_bed=south&to_bed=north&when=now" && location.search === "?from_bed=south&to_bed=north&when=now"
      && entries.length === deep && $(".ads-body").classList.contains("stale") && $(".ads-body").inert === true && $(".dn-item-title") !== null
      && key("q-from_bed-1").getAttribute("aria-pressed") === "true");
key("q-when-1").click();
await settle();
check("a second change before the answer builds on the first", calls[1].url === "/api/screens/garden/beds?from_bed=south&to_bed=north&when=later", calls[1]);
let2(other("south", "second"));
await settle();
let1(other("south", "first, late"));
await settle();
check("only the last question's answer is drawn", $(".ibx-kicker").textContent === "second" && !$(".ads-body").classList.contains("stale"));
answer = () => ({ status: 400, body: { error: "refused", message: "No such day." } });
key("q-from_bed-0").click();
await settle();
check("a filter the screen refuses: its words, and the last answer with its own filters back",
      toasts.pop().text === "No such day." && $(".ibx-kicker").textContent === "second" && key("q-from_bed-1").getAttribute("aria-pressed") === "true" && location.search.includes("from_bed=south"));

// ---------- one of many ----------
const many = copy(F.screen);
many.filters.inputs[0].options = Array.from({ length: 12 }, (_, i) => ({ value: `b${i}`, label: `Bed ${i}`, hint: i === 7 ? "ערוגת ורדים" : "" }));
answer = () => ({ status: 200, body: many });
sb.openScreen("screens", "garden/beds?x=1");
await settle();
key("q-from_bed").click();
focused.value = "ורדים";
focused.fire("input");
check("a choice of many is searched by its hint too", eq(texts(".ads-option-label"), ["Bed 7"]));
calls.length = 0;
focused.fire("keydown", { key: "Enter" });
await settle();
check("Enter picks it", calls[0].url.includes("from_bed=b7") && !$(".ibx-modal") && focused === key("q-from_bed"));

// ---------- text, never HTML ----------
const EVIL = "<img src=x onerror=alert(1)>";
const evil = (v) => (typeof v === "string" ? EVIL : Array.isArray(v) ? v.map(evil) : v && typeof v === "object"
    ? Object.fromEntries(Object.entries(v).map(([k, x]) => [k, ["type", "name", "screen", "action", "tool", "tone"].includes(k) && typeof x === "string" ? x : k === "swap" ? x : evil(x)])) : v);
const lucide = (e) => e.getAttribute("data-lucide");
answer = () => ({ status: 200, body: evil(F.screen) });
sb.openScreen("screens", "garden/beds?x=2");
await settle();
check("markup in any value is shown as text (setting innerHTML throws here), and no icon or style takes it",
      $("h1").textContent === EVIL && $(".dn-item-title").textContent === EVIL && !$("img") && $$("[data-lucide]").every((e) => /^[a-z0-9-]+$/.test(lucide(e)))
      && $$("[style]").every((e) => /^background:var\(--[a-z]+-tint\);color:var\(--[a-z]+-text\)$/.test(e.getAttribute("style"))));

// ---------- a newer server ----------
answer = () => ({ status: 200, body: { version: 9, title: "New", primary: { label: "Go", play: "x" }, sections: [{ title: "A", chart: {}, rows: [{ title: "ok", trailing: { gauge: 3 } }, { text: "no title" }] },
    { title: "B", form: { inputs: [{ name: "p", label: "Photo", type: "photo", required: true }], submit: { label: "Send", action: "send" } } }] } });
sb.openScreen("screens", "garden/beds?x=3");
await settle();
check("what this page does not know is left out; a form it cannot complete is not offered",
      !key("primary") && eq(texts(".dn-item-title"), ["ok"]) && !$("form") && $(".ads-note").textContent === "Reload the page to edit this.");

// ---------- Back, gone, errors ----------
answer = (c) => ({ status: 200, body: c.url.includes("/bed?") ? F.detail : F.screen });
sb.openScreen("screens", "garden/beds");
await settle();
$(".ads-scroll").scrollTop = 240;
key("o0.0").click();
await settle();
check("a row opens its screen one level down, with an arrow back", location.pathname + location.search === "/screens/garden/bed?id=1" && $("h1").textContent === F.detail.title && key("back") !== null && $(".ads-scroll").scrollTop === 0);
key("back").click();
await settle();
check("Back: the screen before, where it was, the keyboard on the row that was opened",
      location.pathname === "/screens/garden/beds" && $("h1").textContent === "Garden" && $(".ads-scroll").scrollTop === 240 && focused === key("o0.0"));
answer = (c) => (c.url.includes("/bed?") ? { status: 404, body: { error: "refused", message: "No such bed." } } : { status: 200, body: F.screen });
key("o0.0").click();
await settle();
check("a screen that is gone says so and goes back a level", location.pathname === "/screens/garden/beds" && toasts.pop().text === "No such bed." && $("h1").textContent === "Garden");
sb.openScreen("now");
check("leaving gives the place its own address", location.pathname === "/" && history.state.danaTab === "now" && sb.DanaScreens.current() === null);
history.back();
await settle();
check("and Back from there returns to the screen", tab === "screens" && location.pathname === "/screens/garden/beds" && $("h1").textContent === "Garden");
at = 1; goTo(); winOn.popstate();
history.back();
await settle();
check("Back past the first screen is the place it was opened from", tab === "more" && location.pathname === "/");
for (const [status, words, retry] of [[404, "This isn't here any more.", false], [502, "This add-on's screen couldn't be drawn.", true], [0, "No connection.", true], [403, "This add-on is turned off.", false]]) {
    answer = () => (status ? { status, body: { error: "x" } } : null);
    sb.openScreen("screens", `garden/other${status}`);
    await settle();
    check(`nothing to show (${status || "offline"}): why, in words${retry ? ", and Try again" : ""}`, $(".dn-empty").textContent.startsWith(words) && Boolean(key("retry")) === retry && key("back") !== null);
}
answer = () => ({ status: 200, body: F.detail });
sb.openScreen("screens", "garden/other0");
await settle();
check("it opens once the server answers", $("h1").textContent === F.detail.title && !$(".dn-empty"));
sb.DanaLive = { openTarget: (link) => ({ type: "screen", id: link.slice(1), arg: null }) };
$$("button").find((b) => (b.getAttribute("aria-label") || "").endsWith(": What it cost")).click();
await settle();
check("a link opens its page, asking the server nothing", tab === "money" && location.pathname === "/" && !acts().length);

console.log(`\n${pass}/${pass + failures.length} passed`);
if (failures.length) process.exit(1);
