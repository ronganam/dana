/**
 * The web Browser screen's pure part (addons/browser/web/browser-core.js, DanaBrowserCore) against the wire
 * contract (tests/fixtures/browser_web.json, docs/browser.md): every object of the fixture is understood (the
 * overview, each live view message, each input message), the status and ask mode in words, the rows and the
 * waiting step as HTML (escaped, the right buttons), where a pointer lands on the page, keys / text / wheel as
 * the browser takes them (printable characters and Hebrew as text, Enter as a key with "\r"), the steps diff,
 * the address field's URL, what the screen opens for a chat step's Watch, and the page's wiring (the panel
 * registers with its core, the chat's Watch opens the screen).
 *
 * Run: bin/test test_web_browser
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
    else { failures.push(name); console.log(`[FAIL] ${name}${detail !== "" ? " — " + JSON.stringify(detail) : ""}`); }
}
const plain = (v) => JSON.parse(JSON.stringify(v));
const eq = (a, b) => JSON.stringify(plain(a)) === JSON.stringify(b);

const sb = { console, URL };
vm.createContext(sb);
vm.runInContext(fs.readFileSync(path.join(SERVER, "addons/browser/web/browser-core.js"), "utf8"), sb);
const B = sb.DanaBrowserCore;
check("browser-core.js sets globalThis.DanaBrowserCore", Boolean(B && B.parseOverview && B.keyMessage));

const fx = JSON.parse(fs.readFileSync(path.join(SERVER, "tests/fixtures/browser_web.json"), "utf8"));
const NOW = "2026-12-08T09:45:00+02:00";

// --- The overview ------------------------------------------------------------------------------------
const ov = B.parseOverview(fx.overview);
check("the fixture's overview parses whole: settings, every profile, session and task",
      ov && ov.profiles.length === fx.overview.profiles.length && ov.sessions.length === fx.overview.sessions.length
      && ov.tasks.length === fx.overview.tasks.length && eq(ov.settings, fx.overview.settings));
check("each object of the overview is valid on its own",
      fx.overview.profiles.every(B.validProfile) && fx.overview.sessions.every(B.validSession) && fx.overview.tasks.every(B.validTask)
      && B.validSettings(fx.overview.settings));
check("bad entries are left out, a body without settings is no overview",
      B.parseOverview({ ...fx.overview, sessions: [null, { id: "x" }, ...fx.overview.sessions], tasks: [{ id: "k", status: "weird" }] }).sessions.length === 2
      && B.parseOverview({ ...fx.overview, tasks: [{ id: "k", status: "weird" }] }).tasks.length === 0
      && B.parseOverview({ sessions: [] }) === null && B.parseOverview(null) === null);
check("a task's pending is null, an approval or the user; anything else is refused",
      !B.validTask({ ...fx.overview.tasks[0], pending: { kind: "approval", action: "x", detail: "" } })
      && !B.validTask({ ...fx.overview.tasks[0], pending: { kind: "maybe" } })
      && B.validTask({ ...fx.overview.tasks[0], pending: null }));

const [cart, library] = ov.sessions;
const [order, signin, pool] = ov.tasks;

// --- Words --------------------------------------------------------------------------------------------
check("every status has words", eq(ov.tasks.map((t) => B.statusWords(t).label), ["Waiting for your OK", "Needs you", "Done"])
      && B.statusWords({ status: "running" }).label === "Working" && B.statusWords({ status: "failed" }).label === "Didn't finish"
      && B.statusWords({ status: "stopped" }).label === "Stopped");
check("active and waiting", B.statusWords(order).waiting && B.statusWords(signin).waiting && !B.statusWords(pool).active
      && B.isActive({ status: "running" }) && !B.isActive(pool));
check("the status line names what it waits on",
      B.statusLine(order) === "Waiting for your OK · Click “Place order”" && B.statusLine(signin) === "Needs you · Sign in to the library"
      && B.statusLine(pool) === "Done");
check("the ask modes in order, with words", eq(B.ASK_MODES.map((m) => m.key), ["never", "auto", "always"])
      && B.askLabel("never") === "Never ask" && B.askLabel("auto") === "Ask when it matters" && B.askLabel("always") === "Ask every step");
check("a session's name: its profile's or Sandbox; its page: the title, the host or New tab",
      B.sessionName(cart) === "Default" && B.sessionName(library) === "Sandbox"
      && B.pageLabel(cart.page) === "Your cart" && B.pageLabel(library.page) === "New tab"
      && B.pageLabel({ url: "https://www.shop.example/x", title: "" }) === "shop.example");
check("times: today's as hh:mm, yesterday, else the day",
      B.when("2026-12-08T09:32:10+02:00", NOW).length === 5 && B.when("2026-12-07T12:00:00+02:00", "2026-12-08T12:00:00+02:00") === "Yesterday"
      && B.when("2026-11-02T12:00:00+02:00", "2026-12-08T12:00:00+02:00") === "2 Nov" && B.when("", NOW) === "");

// --- The list ------------------------------------------------------------------------------------------
const lv = B.listView(ov);
check("the list: each session with its task, two waiting; recent tasks leave out what an open row shows",
      lv.sessions[0].task.id === order.id && lv.sessions[1].task.id === signin.id
      && eq(lv.tasks.map((t) => t.id), [pool.id]) && lv.waiting === 2);
check("recent tasks newest first once nothing is open",
      eq(B.listView({ ...ov, sessions: [] }).tasks.map((t) => t.id), [signin.id, order.id, pool.id]));
check("a session with no task_id shows its newest task", B.taskOfSession(library, ov.tasks).id === signin.id
      && B.taskOfSession({ ...library, id: "none" }, ov.tasks) === null);
check("the session shown first is one that waits on the user", B.pickSession(ov).id === cart.id
      && B.pickSession({ sessions: [], tasks: [] }) === null);
check("the kicker", B.kicker(ov) === "2 open · 2 need you" && B.kicker({ ...ov, sessions: [], tasks: [] }) === "Nothing open");

const rowCart = B.sessionRowHtml(cart, order, true);
check("a session row: its name, what it waits on in warm, selected, its id",
      rowCart.includes('data-session="s0123456789abcdef"') && rowCart.includes(">Default<") && rowCart.includes("Waiting for your OK · Click “Place order”")
      && rowCart.includes("brw-warm") && rowCart.includes('aria-current="true"') && rowCart.includes('data-lucide="globe"'));
const rowLib = B.sessionRowHtml(library, pool, false);
check("a sandbox row: the shield, the page when its task is done, You when the user has control",
      rowLib.includes('data-lucide="shield"') && rowLib.includes(">New tab<") && rowLib.includes(">You<") && !rowLib.includes("aria-current"));
const rowTask = B.taskRowHtml(pool, NOW);
check("a task row: the request (dir=auto), its status, when", rowTask.includes('data-task="kaaaabbbbcccc"')
      && rowTask.includes('dir="auto">What are the opening hours of the city pool?<') && rowTask.includes(">Done<"));
const prof = B.profileRowHtml(ov.profiles[0], NOW);
check("a profile row: Show when open, ⋯ with its name", prof.includes(">Show<") && prof.includes('aria-label="More for Default"')
      && prof.includes(">Open now<") && B.profileRowHtml(ov.profiles[1], NOW).includes("Not used yet")
      && B.profileRowHtml(ov.profiles[1], NOW).includes(">Open<"));
check("a profile row says where it is signed in, and nothing when nowhere",
      prof.includes("Signed in: <bdi>shop.example</bdi> as <bdi>robin@example.com</bdi>, <bdi>library.example</bdi><")
      && !B.profileRowHtml(ov.profiles[1], NOW).includes("Signed in"));
check("the stage's line says who drives", B.stageLine(cart) === "Your cart · Dana is browsing" && B.stageLine(library) === "New tab · You're in control"
      && B.stageLine(null) === "");
const evil = B.taskRowHtml({ ...pool, text: `<img src=x onerror=alert(1)>` }, NOW);
check("text is escaped", !evil.includes("<img") && evil.includes("&lt;img"));

// --- The task panel --------------------------------------------------------------------------------------
const appr = B.pendingHtml(order, cart);
check("a waiting step: the action and detail, Deny then Allow carrying the approval id",
      appr.includes("Click “Place order”") && appr.includes("Your cart · shop.example · total 42.00")
      && appr.includes('data-answer="yes" data-approval="a01234567"') && appr.includes('data-answer="no" data-approval="a01234567"')
      && appr.indexOf("Deny") < appr.indexOf("Allow"));
const need = B.pendingHtml(signin, library);
check("Needs you with the user in control: the reason and Continue, no Take over",
      need.includes("Sign in to the library") && need.includes('data-act="resume"') && !need.includes('data-act="take"'));
check("Needs you while the agent has control offers Take over too",
      B.pendingHtml(signin, { ...library, control: "agent" }).includes('data-act="take"'));
check("nothing waits: no banner", B.pendingHtml(pool, library) === "" && B.pendingHtml(null, cart) === "");
const sw = B.askSwitchHtml("auto");
check("the ask switch: three buttons, the current pressed", (sw.match(/dn-seg-btn/g) || []).length === 3
      && sw.includes('data-ask="auto" aria-pressed="true"') && sw.includes('data-ask="never" aria-pressed="false"'));
check("each step draws, a failed one marked",
      order.steps.every((st) => B.stepHtml(st, NOW).includes(B.esc(st.text)))
      && B.stepHtml({ ...order.steps[0], ok: false }, NOW).includes("failed"));
check("the ask field: off while Dana works, 'more' after a task, a start with none",
      !B.askField(cart, order).enabled && B.askField(library, pool).label === "Go on" && B.askField(library, null).label === "Start");

// --- Steps diff ------------------------------------------------------------------------------------------
const s5 = order.steps;
check("same steps: nothing to add", eq(B.diffSteps(s5, s5), { reset: false, append: [] }));
check("new steps are appended", eq(B.diffSteps(s5.slice(0, 3), s5).append.map((s) => s.text), [s5[3].text, s5[4].text]));
check("older steps dropped off the front still append", (() => {
    const d = B.diffSteps(s5.slice(0, 4), s5.slice(2));
    return !d.reset && d.append.length === 1 && d.append[0].text === s5[4].text && d.dropped === 2;
})());
check("another task's steps reset the list", B.diffSteps(s5, signin.steps).reset && B.diffSteps([], s5).reset);

// --- The live view's messages -----------------------------------------------------------------------------
const parsed = fx.view_messages.map((m) => B.parseViewMessage(JSON.stringify(m)));
check("every view message of the fixture is understood", parsed.every(Boolean) && eq(parsed.map((m) => m.type), ["viewport", "page", "closed"])
      && parsed[0].width === 1280 && parsed[2].reason === "Closed by the user");
check("Dana's own session and task messages are understood",
      B.parseViewMessage({ type: "session", session: cart }).session.id === cart.id && B.parseViewMessage({ type: "task", task: order }).task.id === order.id);
check("junk and unknown types are ignored", B.parseViewMessage("{nope") === null && B.parseViewMessage({ type: "viewport", width: 0, height: 5 }) === null
      && B.parseViewMessage({ type: "session", session: { id: "x" } }) === null && B.parseViewMessage({ type: "frame" }) === null);
check("every input message of the fixture is valid", fx.input_messages.every(B.validInput), fx.input_messages.filter((m) => !B.validInput(m)));
check("bad input is refused", !B.validInput({ type: "navigate", url: "javascript:alert(1)" }) && !B.validInput({ type: "resize", width: 100, height: 800 })
      && !B.validInput({ type: "mouse", action: "down", x: 1, y: 1, button: "left", clicks: 1, dx: 0, dy: 0, modifiers: 16 })
      && !B.validInput({ type: "text", text: "" }) && !B.validInput({ type: "tab" }) && B.validInput({ type: "back" }));

// --- Input -----------------------------------------------------------------------------------------------
const rect = { left: 100, top: 50, width: 640, height: 400 };
check("a pointer maps to the page's CSS pixels", eq(B.mapPoint(420, 250, rect, { width: 1280, height: 800 }), { x: 640, y: 400 })
      && eq(B.mapPoint(100, 50, rect, { width: 1280, height: 800 }), { x: 0, y: 0 }));
check("outside the canvas clamps to the page's edge", eq(B.mapPoint(2000, -10, rect, { width: 1280, height: 800 }), { x: 1279, y: 0 })
      && B.mapPoint(1, 1, { left: 0, top: 0, width: 0, height: 0 }, { width: 1, height: 1 }) === null);
check("the canvas fits the stage keeping the page's shape", eq(B.fit(1000, 1000, 1280, 800), { width: 1000, height: 625 })
      && eq(B.fit(400, 300, 412, 800), { width: 154, height: 300 }) && eq(B.fit(0, 10, 1, 1), { width: 0, height: 0 }));
check("the fixture's mouse down, as the screen builds it",
      eq(B.mouseMessage("down", { x: 640, y: 400 }, { button: B.buttonName(0), clicks: 1, modifiers: 0 }), fx.input_messages[0]));
check("the fixture's wheel turn (three lines down)",
      eq(B.mouseMessage("wheel", { x: 640, y: 400 }, { ...B.wheelDelta({ deltaMode: 1, deltaX: 0, deltaY: 6 }) }), fx.input_messages[1]));
check("a finger's drag: sideways holds the button (a slider), up or down scrolls",
      B.fingerDrag(20, 5) === "drag" && B.fingerDrag(-20, -5) === "drag" && B.fingerDrag(5, 20) === "scroll" && B.fingerDrag(10, 10) === "scroll");
check("modifiers as CDP counts them", B.modifiers({ altKey: true }) === 1 && B.modifiers({ ctrlKey: true, shiftKey: true }) === 10
      && B.modifiers({ metaKey: true }) === 4 && B.modifiers({}) === 0);
check("right and middle buttons", B.buttonName(2) === "right" && B.buttonName(1) === "middle" && B.buttonName(0) === "left");
const kd = (o) => B.keyMessage({ code: "", ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, ...o }, "down");
check("Enter is the fixture's key message", eq(kd({ key: "Enter", code: "Enter" }), fx.input_messages[2]));
check("a printable character goes as text on keydown, nothing on keyup",
      eq(kd({ key: "a", code: "KeyA" }), { type: "text", text: "a" }) && B.keyMessage({ key: "a", code: "KeyA" }, "up") === null
      && eq(kd({ key: "A", code: "KeyA", shiftKey: true }), { type: "text", text: "A" }));
check("Hebrew typed key by key arrives as text", eq(kd({ key: "ש", code: "KeyA" }), { type: "text", text: "ש" })
      && B.validInput({ type: "text", text: "שלום" }));
check("Ctrl+A is a key with its modifier; arrows and Backspace are keys",
      eq(kd({ key: "a", code: "KeyA", ctrlKey: true }), { type: "key", action: "down", key: "a", code: "KeyA", text: "", modifiers: 2 })
      && kd({ key: "ArrowDown", code: "ArrowDown" }).type === "key" && kd({ key: "Backspace", code: "Backspace" }).text === "");
check("while an IME composes, keys send nothing", kd({ key: "a", isComposing: true }) === null && kd({ key: "Process", keyCode: 229 }) === null
      && kd({ key: "Unidentified" }) === null && kd({ key: "Dead" }) === null);
check("an emoji is one character", eq(kd({ key: "😀" }), { type: "text", text: "😀" }));
check("resize stays within what the worker takes", eq(B.resizeMessage(412, 800), fx.input_messages[5])
      && eq(B.resizeMessage(200, 5000), { type: "resize", width: 320, height: 1600 }));
check("the address field: a URL as it is, a host made https, words searched, other schemes refused",
      B.addressUrl("https://example.com") === "https://example.com" && B.addressUrl("example.com") === "https://example.com"
      && B.addressUrl("shop.example/cart") === "https://shop.example/cart" && B.addressUrl("localhost:8080") === "https://localhost:8080"
      && B.addressUrl("aa batteries").startsWith("https://duckduckgo.com/?q=aa%20batteries")
      && B.addressUrl("javascript:alert(1)") === null && B.addressUrl("  ") === null
      && B.validInput({ type: "navigate", url: B.addressUrl("example.com") }));
check("reconnects back off to 10 s", eq([0, 1, 2, 5, 9].map(B.backoff), [500, 1000, 2000, 10000, 10000]));

// --- What the screen opens -----------------------------------------------------------------------------------
check("an id, {task_id} / {session_id}, a chat step's args, a chat step without one",
      eq(B.resolveArg(cart.id, ov), { session: cart.id }) && eq(B.resolveArg(pool.id, ov), { task: pool.id })
      && eq(B.resolveArg({ task_id: "k1" }, ov), { task: "k1" }) && eq(B.resolveArg({ session_id: "s1" }, ov), { session: "s1" })
      && eq(B.resolveArg({ tool: "browser_continue", args: { task_id: order.id, approve: true } }, ov), { task: order.id })
      && eq(B.resolveArg({ tool: "browse", args: { task: "find a pool" } }, ov), { active: true })
      && B.resolveArg(null, ov) === null && B.resolveArg("nope", ov) === null);
check("a profile name is trimmed and capped", B.profileName("  Work   stuff ") === "Work stuff" && B.profileName(" ") === ""
      && B.profileName("x".repeat(60)).length === 40);

// --- Wiring ----------------------------------------------------------------------------------------------
const panel = fs.readFileSync(path.join(SERVER, "addons/browser/web/browser.js"), "utf8");
check("the page registers with its core", /Dana\.panel\(\{\s*scripts: \["browser-core\.js"\]/.test(panel));
check("the live view is the session's WebSocket, frames as array buffers decoded with createImageBitmap",
      panel.includes("/api/browser/sessions/${encodeURIComponent(id)}/view") && panel.includes('binaryType = "arraybuffer"')
      && panel.includes("createImageBitmap(new Blob([buf]") && panel.includes('location.protocol === "https:" ? "wss:" : "ws:"'));
check("the list is polled every 20 s only while the page is shown", /setInterval\([^]*A\.visible\(\)[^]*20000\)/.test(panel));
check("browser.css exists beside it", fs.existsSync(path.join(SERVER, "addons/browser/web/browser.css")));
const chat = fs.readFileSync(path.join(SERVER, "static/app-chat.js"), "utf8");
check("the chat's running step offers Watch from DanaCards.watchScreen and opens that screen",
      chat.includes("DanaCards.watchScreen(msg.toolName)") && chat.includes("window.danaSwitchTab(watch, { tool: msg.toolName, args })"));

console.log(`\n${pass} passed, ${failures.length} failed`);
if (failures.length) { console.log("Failed:\n  " + failures.join("\n  ")); process.exit(1); }
