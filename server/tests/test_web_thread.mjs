/**
 * The web chat's memory line for the shared conversation (static/app-thread.js): where "Dana remembers
 * from here" goes given the messages, `context_from_seq` / `context_expires_at` and the time; and the open chat's
 * cost (the state's `cost`, the server's wire form in tests/fixtures/conversation_cost_web.json).
 *
 * Run: bin/test test_web_thread
 */

import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const SERVER = path.join(here, "..");  // the server folder
const sb = { console, Math, Number, String, JSON };
vm.createContext(sb);
vm.runInContext(fs.readFileSync(path.join(SERVER, "static/app-thread.js"), "utf8") +
    "\nthis.api = { threadSeqOf, applyThreadInfo, threadDivider, conversationRow, getInfo: () => threadInfo, applyChatCost,"
    + " costText, costShown, costLines, costSummary, getCost: () => chatCost };", sb);
const { threadSeqOf, applyThreadInfo, threadDivider, conversationRow, getInfo, applyChatCost, costText, costShown, costLines,
        costSummary, getCost } = sb.api;

let pass = 0;
const failures = [];
function check(name, cond, detail = "") {
    if (cond) { pass++; console.log(`[PASS] ${name}`); }
    else { failures.push(name); console.log(`[FAIL] ${name}${detail ? " — " + detail : ""}`); }
}
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);

check("seq: user, assistant and tool ids", threadSeqOf("msg_user_12") === 12 && threadSeqOf("msg_assistant_7") === 7
    && threadSeqOf("msg_tool_30_call_ab_1") === 30);
check("seq: live ids have none", threadSeqOf("msg_lx3k_1") === null && threadSeqOf("") === null && threadSeqOf(undefined) === null);

const stored = [
    { id: "msg_user_1", role: "user" }, { id: "msg_assistant_2", role: "assistant" },
    { id: "msg_user_3", role: "user" }, { id: "msg_tool_4_c1", role: "tool" }, { id: "msg_assistant_5", role: "assistant" },
];
const info = (fromSeq, expiresAt = 2000, extra = {}) => ({ fromSeq, expiresAt, known: true, ...extra });

check("line before the first remembered message", eq(threadDivider(stored, info(3), 1000), { index: 2, fresh: false }));
check("no line when everything shown is remembered", threadDivider(stored, info(1), 1000) === null);
check("memory reaching above the loaded page: no line", threadDivider(stored.slice(2), info(1), 1000) === null);
check("nothing remembered: the line goes after the last message",
    eq(threadDivider(stored, info(null, null), 1000), { index: 5, fresh: true }));
check("quiet gap ran out: starts fresh", eq(threadDivider(stored, info(3, 1500), 1600), { index: 5, fresh: true }));
check("before the gap runs out: still remembered", eq(threadDivider(stored, info(3, 1500), 1499), { index: 2, fresh: false }));

const live = stored.concat([{ id: "msg_k1_1", role: "user" }, { id: "msg_k1_2", role: "assistant" }]);
check("memory starting at a message sent from this page", eq(threadDivider(live, info(9), 1000), { index: 5, fresh: false }));
check("remembered stored message with live ones after it", eq(threadDivider(live, info(3), 1000), { index: 2, fresh: false }));

check("an older server (no fields): no line", threadDivider(stored, { fromSeq: null, expiresAt: null, known: false }, 1000) === null);
check("no messages: no line", threadDivider([], info(null, null), 1000) === null);
check("an ordinary chat: no line", threadDivider(stored, null, 1000) === null);

applyThreadInfo({ thread: true, context_from_seq: 3, context_expires_at: 99, has_more: true, before: 40 }, { page: true });
check("a loaded page keeps the paging cursor", eq(getInfo(), { fromSeq: 3, expiresAt: 99, hasMore: true, before: 40, known: true }));
applyThreadInfo({ thread: true, context_from_seq: null, context_expires_at: null, has_more: false, before: null });
check("a run's state updates the memory, not the cursor",
    eq(getInfo(), { fromSeq: null, expiresAt: null, hasMore: true, before: 40, known: true }));
applyThreadInfo({ thread: true, has_more: false, before: null }, { page: true });
check("an older server's page: unknown memory", getInfo().known === false);
applyThreadInfo({ session_id: "web_x", messages: [] }, { page: true });
check("an ordinary chat clears it", getInfo() === null);

const list = JSON.parse(fs.readFileSync(path.join(SERVER, "tests/fixtures/conversations_web.json"), "utf8")).conversations;
const rows = Object.fromEntries(list.map(c => [c.session_id, conversationRow(c, () => "2 h ago")]));
check("list: the shared thread reads as shared, with Dana's latest words", eq(rows.main,
    { id: "main", title: "Dana", line: "Dentist at 9:30 and lunch with Maya.", warm: false, meta: "Shared · 2 h ago",
      icon: "smartphone" }), JSON.stringify(rows.main));
check("list: an approval waiting in Telegram reads warm, in the card's words",
    rows.tg_4242.warm && rows.tg_4242.line === list[1].waiting.title && rows.tg_4242.meta === "Telegram · 2 h ago"
    && rows.tg_4242.icon === "send", JSON.stringify(rows.tg_4242));
check("list: a web chat at its step limit says so", rows.web_k3j9x2qa.warm
    && rows.web_k3j9x2qa.line === "Stopped at its step limit"
    && rows.web_k3j9x2qa.title === "Plan the trip to the north for the weekend");
const fromCall = rows["6f1c2b9e-1111-4222-8333-944455556666"];
check("list: a chat from a call names it; your own last words start with You",
    fromCall.meta === "From a call · 2 h ago" && fromCall.line === "You: What did Maya ask for?", JSON.stringify(fromCall));
check("list: a watch rule's run asks its question", rows["watch-7"].line === "Asks: Which list?"
    && rows["watch-7"].meta.startsWith("Watching"));
check("list: a running one says so", conversationRow({ session_id: "x", status: "running", snippet: "hi", source: "web" }).line
    === "Working…");
// The conversation's cost, from the server's own wire form.
const wire = JSON.parse(fs.readFileSync(path.join(SERVER, "tests/fixtures/conversation_cost_web.json"), "utf8"));
check("cost: money for the header", costText(0.8412) === "$0.84" && costText(0.004) === "<$0.01" && costText(0) === "$0.00"
    && costText(1234.4) === "$1,234" && costText(12.5) === "$12.50");
check("cost: the server's wire form applies and is shown", applyChatCost(wire) === true && costShown(getCost())
    && getCost().total === wire.total);
check("cost: the same cost again changes nothing", applyChatCost(JSON.parse(JSON.stringify(wire))) === false);
check("cost: breakdown, the costliest first, then the calls without a price",
    eq(costLines(getCost()), [{ label: "Browsing for you", value: "$2.75" }, { label: "Chat", value: "$1.00" },
                               { label: "1 call without a known price", value: "" }]), JSON.stringify(costLines(getCost())));
check("cost: one sentence for the tooltip",
    costSummary(getCost(), false) === "This chat has cost $3.75: Browsing for you $2.75, Chat $1.00, 1 call without a known price"
    && costSummary(getCost(), true).startsWith("This topic has cost $3.75"));
applyChatCost({ total: 0, unpriced: 0, since: null, parts: [] });
check("cost: nothing spent yet (a new chat or topic) shows nothing", !costShown(getCost()) && costLines(getCost()).length === 0
    && costSummary(getCost(), true) === "");
check("cost: an older server's state (no cost) keeps what is shown", applyChatCost(undefined) === false
    && applyChatCost({ total: "x" }) === false && getCost().total === 0);

console.log(`\n${pass}/${pass + failures.length} checks passed`);
if (failures.length) process.exit(1);
