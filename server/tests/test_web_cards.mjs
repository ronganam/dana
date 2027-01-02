/**
 * The cards Now and the conversation share (static/app-cards-core.js, DanaCards): the approval card's view and HTML (the question naming the target, why it asks, the exact words, facts, the server's yes / no words, the user's request apart, escaping and direction), the step line's words (present while running, past when done, "Couldn't …" with the server's sentence on a failure, never a success verb; brand names), the folded steps summary, receipts and the empty conversation's suggestions.
 *
 * Run: bin/test test_web_cards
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
const C = sb.DanaCards;
check("app-cards-core.js sets globalThis.DanaCards", Boolean(C && C.approvalView && C.stepLine));

// --- The approval card -------------------------------------------------------------------------------
const CARD = { title: "Send a WhatsApp message to ⁨גל⁩", question: "Send a WhatsApp message to ⁨גל⁩?",
               body_label: "Message", body: "אני מאחר <b>בעשר</b> דקות", facts: [["To", "גל"], ["Account", "Personal"]], yes: "Send", no: "Don't send" };
const v = C.approvalView({ card: CARD, toolName: "send_whatsapp_message", asked: "tell Gal I'm late" });
check("the question names the target, as the server wrote it", v.question === CARD.question);
check("why it asks: a send waits for the user", v.kind === "send" && v.why === "Nothing goes out until you say so.");
check("the exact words and their label, the facts as pairs", v.body === CARD.body && v.bodyLabel === "Message" && eq(v.facts, [["To", "גל"], ["Account", "Personal"]]));
check("the server's yes / no words", v.yes === "Send" && v.no === "Don't send");
check("a title without a question mark gets one", C.approvalView({ card: { title: "Delete the reminder ‘x’" } }).question === "Delete the reminder ‘x’?");
check("the reason it asks wins (a shared screen, others' text)",
      C.approvalView({ card: CARD, reason: "device_screen" }).why === "Asking because the screen was shared."
      && C.approvalView({ card: CARD, reason: "untrusted_result" }).why === "Asking because this chat holds text others wrote.");
check("an older server without a card: the tool's name, the draft from its arguments, words by kind",
      (() => { const o = C.approvalView({ toolName: "delete_task", args: { task_id: "1" } });
               const s = C.approvalView({ toolName: "send_telegram_message", args: { chat: "x", text: "hi" } });
               return o.question === "Delete task?" && o.yes === "Delete" && o.no === "Keep it" && s.body === "hi" && s.yes === "Send"; })());
check("facts as \"Label: value\" lines read too", eq(C.factPairs(["When: Sun 09:00", "plain"]), [["When", "Sun 09:00"], ["", "plain"]]));
const html = C.approvalHtml(v, { id: "ap1" });
check("the HTML: question and quote take their own direction, the content is escaped",
      html.includes('id="ap1-q" dir="auto"') && html.includes('class="dn-approval-quote" dir="auto"')
      && html.includes("&lt;b&gt;בעשר&lt;/b&gt;") && !html.includes("<b>בעשר"));
check("the HTML: one filled yes, the no as text, the request isolated",
      (html.match(/btn-primary/g) || []).length === 1 && html.includes('class="btn-text" data-approve="no"')
      && html.includes("You asked: <bdi>tell Gal I&#39;m late</bdi>"));
check("the HTML: busy buttons wait, an error shows in the alert line",
      C.approvalHtml(v, { busy: true }).includes('data-approve="yes" disabled')
      && C.approvalHtml(v, { error: "Dana is still working." }).includes('role="alert">Dana is still working.'));
const longView = C.approvalView({ card: { title: "Send a WhatsApp message to Gal", body: "x".repeat(900) } });
check("a card that cannot be approved now (noYes) has no yes button at all, never a dead one; its no stays",
      !C.approvalHtml(v, { noYes: true }).includes('data-approve="yes"') && C.approvalHtml(v, { noYes: true }).includes('data-approve="no"'));
const longHtml = C.approvalHtml(longView, { id: "ap2" });
check("a long card: its words collapsed, \"Read it all\" in the place of the yes until they are open",
      C.approvalLong(longView) && !C.approvalLong(v) && longHtml.includes("data-collapsed") && longHtml.includes("data-approval-more")
      && longHtml.includes('data-approve="yes" disabled data-unread hidden') && longHtml.includes('class="btn-primary" data-approval-more') && !html.includes("data-approval-more"));

// --- The step line -------------------------------------------------------------------------------------
const run = (toolName, extra) => C.stepLine({ toolName, ...extra });
check("running: present tense", run("get_calendar_events", { isRunning: true }).text === "Checking the calendar…"
      && run("send_whatsapp_message", { isPreparing: true }).state === "running");
check("done: past tense", run("get_calendar_events", { ok: true }).text === "Checked the calendar"
      && run("search_calls", { ok: true }).text === "Searched calls");
const failed = run("send_whatsapp_message", { ok: false, error: "WhatsApp isn't connected." });
check("failed: \"Couldn't …\" and the server's sentence, never a success verb",
      failed.state === "failed" && failed.text === "Couldn't send a WhatsApp message" && failed.error === "WhatsApp isn't connected."
      && !/^Sent/.test(failed.text));
check("failed without a sentence: \"Something went wrong.\"", run("add_task", { ok: false }).error === "Something went wrong.");
check("denied: \"Didn't …: you said no\", not a failure",
      run("delete_task", { ok: false, error: "You said no." }).state === "denied"
      && run("delete_task", { approved: false }).text === "Didn't delete a reminder: you said no");
check("brand names keep their capitals", C.stepPhrases("forward_whatsapp_message")[1] === "Forwarded a WhatsApp message"
      && C.stepPhrases("read_gmail_thread")[1] === "Read a Gmail thread" && C.stepPhrases("call_ha_service")[0] === "Changing something at home");
C.setWatchScreens([{ id: "browser", watch: ["browse", "browser_continue"] }, { id: "plants", watch: [] }]);
check("a running step can be watched on the page that declares its tool (Page(watch=…)); other tools can't",
      C.watchScreen("browse") === "browser" && C.watchScreen("browser_continue") === "browser"
      && C.watchScreen("browser_tasks") === null && C.watchScreen("web_search") === null && C.watchScreen("toString") === null
      && run("browse", { isRunning: true }).text === "Browsing the web…");
check("an unknown tool reads as using it", run("zz_slow_lookup", { ok: true }).text === "Used zz slow lookup");
check("waiting for an approval says so", run("send_whatsapp_message", { requiresApproval: true }).state === "waiting");
check("the folded summary: the failure first, else the distinct past steps",
      C.stepsSummary([{ toolName: "get_weather", ok: true }, { toolName: "send_whatsapp_message", ok: false, error: "WhatsApp didn't answer." }])
        === "Couldn't send a WhatsApp message: WhatsApp didn't answer."
      && C.stepsSummary([{ toolName: "get_weather", ok: true }, { toolName: "get_weather", ok: true }, { toolName: "add_task", ok: true }])
        === "Checked the weather · Added a reminder");
check("a receipt label is sentence-cased", C.receiptLabel({ id: "u", label: "added ‘Buy flowers’" }) === "Added ‘Buy flowers’"
      && C.receiptLabel({}) === "Done");

// --- Suggestions ----------------------------------------------------------------------------------------
const labels = (a, h) => C.suggestions(a, h).map(s => s.label);
check("three narrow starters; the lights only with Home Assistant",
      eq(labels(["homeassistant", "tasks"], 10), ["What's next today?", "Turn off the lights", "Remind me…"])
      && !labels(["tasks"], 10).includes("Turn off the lights") && labels(["tasks"], 10).length === 3);
check("in the evening the day ahead is tomorrow", labels([], 21)[0] === "What's on tomorrow?");
check("\"Remind me…\" fills the composer instead of sending", C.suggestions(["tasks"], 10).find(s => s.label === "Remind me…").fill === true);
const about = { title: "Kitchen work", subtitle: "Call with Maya", status: null, quick_prompts: ["What did we agree on?", "b", "c", "d"] };
check("a chat about a call starts with the call's questions, sent as they are",
      eq(C.suggestions(["tasks"], 10, about).map(s => [s.text, s.fill]), [["What did we agree on?", false], ["b", false], ["c", false]])
      && C.suggestions([], 10, { ...about, status: "dismissed" })[0].label === "What's next today?");
check("and says what it is about", eq(C.emptyLine(about), { about: "Kitchen work", sub: "Call with Maya" }) && C.emptyLine(null) === null);

console.log(`\n${failures.length ? `${failures.length} check(s) failed` : "All checks passed"} (${pass} passed)`);
process.exit(failures.length ? 1 : 0);
