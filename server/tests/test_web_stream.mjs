/**
 * Contract test for the web assistant stream client.
 *
 * Feeds the *actual bytes* emitted by the Python server (captured in
 * tests/fixtures/golden.sse by `WRITE_GOLDEN=tests/fixtures/golden.sse python
 * test_run_stream.py`) through the real `readSseStream` / `applyAssistantEvent`
 * / `applyAssistantState` of static/app-stream.js (its run model is pure: the
 * file loads in Node as is, with no DOM), and asserts the resulting chatMessages
 * model. Also covers reattach de-duplication, retry, approval, selection,
 * cancellation and parser edge cases with synthetic events, and the functions
 * of static/app-chat.js that need no DOM (taken out of it by name).
 *
 * Run: node tests/test_web_stream.mjs [path-to-sse-fixture] (from server/)
 */

import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const SERVER = path.join(here, "..");  // the server folder
const GOLDEN = process.argv[2] || path.join(SERVER, "tests", "fixtures", "golden.sse");
const raw = fs.readFileSync(GOLDEN, "utf8");

const src = fs.readFileSync(path.join(SERVER, "static/app-stream.js"), "utf8");

let pass = 0;
const failures = [];
function check(name, cond, detail = "") {
    if (cond) { pass++; console.log(`[PASS] ${name}`); }
    else { failures.push(name); console.log(`[FAIL] ${name}${detail ? " — " + detail : ""}`); }
}

// A sandbox standing in for the app's shared globals the stream client uses (chat state, rendering).
function makeSandbox() {
    const sb = {
        console, JSON, TextDecoder, AbortController, Date, Map, Set, Object, Array,
        String, Number, Math, Error, Promise, URLSearchParams,
        isRtlText: () => false,
        escapeHtml: (s) => String(s),
        chatMessages: [],
        renderCount: 0,
        patchCount: 0,
        currentSessionId: "gold",
        assistantStreamAbort: null,
        chatSendBtn: null,
        chatMessagesEl: null,
        requestAnimationFrame: (fn) => { fn(); return 0; },
        cancelAnimationFrame() {},
        setTimeout: (fn) => { fn(); return 0; },
        renderChatMessages() { sb.renderCount++; },
        patchBubble() { sb.patchCount++; return true; },
        refreshIcons() {},
        async fetch() { throw new Error("fetch should not be called in this test"); },
    };
    sb.globalThis = sb;
    vm.createContext(sb);
    vm.runInContext(src, sb, { filename: "static/app-stream.js" });
    return sb;
}

function fakeResponse(bodyText, chunkSize = 37) {
    const bytes = Buffer.from(bodyText, "utf8");
    let pos = 0;
    return {
        body: {
            getReader() {
                return {
                    async read() {
                        if (pos >= bytes.length) return { done: true, value: undefined };
                        const slice = bytes.subarray(pos, pos + chunkSize);
                        pos += slice.length;
                        return { done: false, value: new Uint8Array(slice) };
                    },
                };
            },
        },
    };
}

function feed(sb, ctx, payloads) {
    for (const p of payloads) {
        if (p.type === "state") sb.applyAssistantState(ctx, p.state);
        else sb.applyAssistantEvent(ctx, p);
    }
}

// ── Golden stream from the real server ──────────────────────────────────
const sb = makeSandbox();
const ctx = sb.newRunContext();
const payloads = [];
await sb.readSseStream(fakeResponse(raw), (p) => payloads.push(p));
feed(sb, ctx, payloads);

const seen = payloads.map((p) => p.type);
check("parser: id: lines tolerated, every frame parsed", seen.length === raw.split("\n\n").filter((b) => b.includes("data:")).length);
check("parser: stream opens with run_start and closes with run_end + state",
    seen[0] === "run_start" && seen.slice(-2).join() === "run_end,state", JSON.stringify(seen));

const msgs = sb.chatMessages;
const byRole = (r) => msgs.filter((m) => m.role === r);
const assistants = byRole("assistant");
check("model: no thinking indicator left behind", assistants.every((m) => !m.isThinking), JSON.stringify(assistants));

const reasoningBubble = assistants.find((m) => m.reasoning);
check("model: reasoning streamed into a bubble",
    reasoningBubble && reasoningBubble.reasoning === "Thinking about which lookups to run.",
    reasoningBubble && reasoningBubble.reasoning);
check("model: reasoning collapses once tools start", reasoningBubble && reasoningBubble.reasoningOpen === false);

const tools = byRole("tool");
check("model: one card per tool call (tool_call + start + end merged)", tools.length === 2, `got ${tools.length}`);
check("model: tool cards keep the tool_call_id", tools.map((t) => t.toolCallId).join() === "call_a,call_b");
check("model: tools finished with results",
    tools.every((t) => !t.isRunning && !t.isPreparing && t.response.startsWith("result for")),
    JSON.stringify(tools.map((t) => [t.isRunning, t.isPreparing, t.response])));
check("model: tool args pretty-printed", tools[0] && tools[0].parameters.includes('"query"'));

const answer = assistants[assistants.length - 1];
check("model: answer text assembled from deltas", answer && answer.content === "Both lookups done.", answer && answer.content);
check("model: answer comes after the tool cards", msgs.indexOf(answer) > msgs.indexOf(tools[1]));
check("model: final reuses the streamed bubble (no duplicate answer)",
    assistants.filter((m) => m.content === "Both lookups done.").length === 1);
check("model: bubbles stop streaming at the end", assistants.every((m) => !m.streaming));
check("ctx: tracks run id and last seq",
    ctx.runId === payloads[0].run_id && ctx.lastSeq === payloads[payloads.length - 2].seq);
{
    // Text deltas return the bubble id so the scheduler patches just that bubble.
    const s = makeSandbox();
    const c = s.newRunContext();
    for (const p of payloads) {
        if (p.type === "state") continue;
        const id = s.applyAssistantEvent(c, p);
        s.scheduleRender(typeof id === "string" ? id : null);
    }
    const deltas = payloads.filter((p) => p.type === "text_delta" || p.type === "reasoning_delta").length;
    check("render: deltas patch one bubble instead of re-rendering the list",
        s.patchCount === deltas && s.renderCount === payloads.length - 1 - deltas,
        `patches=${s.patchCount} deltas=${deltas} renders=${s.renderCount}`);
}

// ── An answer names the prompt its card showed ──────────────────────────
{
    const body = (s, ...a) => JSON.parse(s.answerRequest("main", ...a).body);
    for (const [how, feedIn] of [
        ["the events", (s, c) => feed(s, c, [
            { type: "approval_required", id: "c1", name: "send", args: {} },
            { type: "selection_required", id: "c2", prompt: "Which?", options: [{ label: "A" }] },
            { type: "iterations_exceeded", id: "steps_3", summary: "Long" }])],
        ["the state", (s, c) => {
            s.applyAssistantState(c, { status: "waiting_approval", pending_approval: { tool_call_id: "c1", tool_name: "send" } });
            s.applyAssistantState(c, { status: "awaiting_selection", pending_approval: { tool_call_id: "c2" },
                selection_request: { prompt: "Which?", options: [{ label: "A" }] } });
            s.applyAssistantState(c, { status: "iterations_exceeded", pending_approval: { tool_call_id: "steps_3" }, extend_summary: "Long" });
        }],
    ]) {
        const s = makeSandbox();
        feedIn(s, s.newRunContext());
        const card = (role) => s.chatMessages.find((m) => m.role === role) || {};
        const sent = [body(s, "approve", card("tool").toolCallId, { read: true }),
            body(s, "select", card("selection").callId, { selection: [0] }), body(s, "extend_iterations", card("iteration").callId)];
        check(`answer: each card's prompt is named (from ${how})`,
            sent.map((b) => b.tool_call_id).join() === "c1,c2,steps_3" && sent[0].read === true && sent[1].selection[0] === 0,
            JSON.stringify(sent));
    }
    check("answer: an older server's prompt without an id sends none", !("tool_call_id" in body(makeSandbox(), "deny", "")));
}

// ── Reattach: replayed events must not render twice ─────────────────────
{
    const s = makeSandbox();
    const c = s.newRunContext();
    const half = payloads.slice(0, 10);
    feed(s, c, half);
    // Reconnect asks for after=lastSeq but a proxy may still resend a frame.
    feed(s, c, payloads.slice(8));
    const t = s.chatMessages.filter((m) => m.role === "tool");
    const a = s.chatMessages.filter((m) => m.role === "assistant" && m.content);
    check("reattach: overlapping replay is de-duplicated by seq",
        t.length === 2 && a.length === 1 && a[0].content === "Both lookups done.",
        JSON.stringify(s.chatMessages.map((m) => [m.role, m.content || m.toolName])));
}

// ── Retry discards the step's partial text ───────────────────────────────
{
    const s = makeSandbox();
    const c = s.newRunContext();
    let seq = 0;
    const ev = (o) => Object.assign({ run_id: "r1", seq: ++seq }, o);
    feed(s, c, [
        ev({ type: "run_start", model: { label: "Fast" } }),
        ev({ type: "step_start", iteration: 1, max_iterations: 10 }),
        ev({ type: "text_delta", iteration: 1, delta: "Half an ans" }),
        ev({ type: "retry", iteration: 1, attempt: 1, message: "boom" }),
        ev({ type: "text_delta", iteration: 1, delta: "Clean answer." }),
        ev({ type: "final", content: "Clean answer." }),
        ev({ type: "run_end", status: "idle" }),
    ]);
    const a = s.chatMessages.filter((m) => m.role === "assistant");
    check("retry: partial text dropped, only the clean answer remains",
        a.length === 1 && a[0].content === "Clean answer.", JSON.stringify(a));
}

// ── Approval: the pending tool card is expanded with buttons ─────────────
{
    const s = makeSandbox();
    const c = s.newRunContext();
    let seq = 0;
    const ev = (o) => Object.assign({ run_id: "r2", seq: ++seq }, o);
    feed(s, c, [
        ev({ type: "run_start" }),
        ev({ type: "step_start", iteration: 1, max_iterations: 10 }),
        ev({ type: "tool_call", id: "w1", name: "add_task", iteration: 1 }),
        ev({ type: "tool_start", id: "w1", name: "add_task", args: { title: "x" }, iteration: 1 }),
        ev({ type: "approval_required", id: "w1", name: "add_task", args: { title: "x" } }),
        ev({ type: "run_end", status: "waiting_approval" }),
        { type: "state", state: { status: "waiting_approval", pending_approval: { tool_call_id: "w1", tool_name: "add_task", tool_args: { title: "x" } } } },
    ]);
    const t = s.chatMessages.filter((m) => m.role === "tool");
    check("approval: exactly one card, needing approval, expanded, not running",
        t.length === 1 && t[0].requiresApproval && !t[0].isCollapsed && !t[0].isRunning, JSON.stringify(t));
}

// ── Selection: the tool card is replaced by a selection card ─────────────
{
    const s = makeSandbox();
    const c = s.newRunContext();
    let seq = 0;
    const ev = (o) => Object.assign({ run_id: "r3", seq: ++seq }, o);
    feed(s, c, [
        ev({ type: "tool_call", id: "s1", name: "request_user_selection", iteration: 1 }),
        ev({ type: "tool_start", id: "s1", name: "request_user_selection", args: {}, iteration: 1 }),
        ev({ type: "selection_required", id: "s1", prompt: "Which?", options: [{ label: "A", value: "a" }], multiple: false }),
        { type: "state", state: { status: "awaiting_selection", selection_request: { prompt: "Which?", options: [] } } },
    ]);
    check("selection: one selection card, no tool card",
        s.chatMessages.filter((m) => m.role === "selection").length === 1 &&
        s.chatMessages.filter((m) => m.role === "tool").length === 0,
        JSON.stringify(s.chatMessages.map((m) => m.role)));
}

// ── Iteration limit: event + state yield exactly one card ────────────────
{
    const s = makeSandbox();
    const c = s.newRunContext();
    s.applyAssistantEvent(c, { type: "iterations_exceeded", summary: "Reached 10 steps" });
    s.applyAssistantState(c, { status: "iterations_exceeded", extend_summary: "Reached 10 steps" });
    const cards = s.chatMessages.filter((m) => m.role === "iteration");
    check("iteration: exactly one card carrying the summary",
        cards.length === 1 && cards[0].summary === "Reached 10 steps", JSON.stringify(cards));
}

// ── Cancellation leaves a note and no spinner ────────────────────────────
{
    const s = makeSandbox();
    const c = s.newRunContext();
    s.startThinking(c, "Thinking…");
    feed(s, c, [
        { type: "run_start", run_id: "r4", seq: 1 },
        { type: "text_delta", run_id: "r4", seq: 2, iteration: 1, delta: "Partial" },
        { type: "cancelled", run_id: "r4", seq: 3 },
        { type: "run_end", run_id: "r4", seq: 4, status: "cancelled" },
    ]);
    check("cancel: 'Stopped.' note, nothing thinking or streaming",
        s.chatMessages.some((m) => m.isNote && m.content === "Stopped.") &&
        s.chatMessages.every((m) => !m.isThinking && !m.streaming),
        JSON.stringify(s.chatMessages));
}

// ── Ignored speech: the spoken message is marked with its stored seq, nothing else drawn ──
{
    const s = makeSandbox();
    const c = s.newRunContext();
    s.startThinking(c, "Thinking…");
    feed(s, c, [
        { type: "run_start", run_id: "r5", seq: 1 },
        { type: "transcription", run_id: "r5", seq: 2, text: "and then she left the keys" },
        { type: "ignored", run_id: "r5", seq: 3, text: "and then she left the keys", message_seq: 41, reason: "a conversation" },
        { type: "run_end", run_id: "r5", seq: 4, status: "idle" },
    ]);
    const users = s.chatMessages.filter((m) => m.role === "user");
    check("ignored: the transcript is kept, marked ignored with its thread seq; no reply, nothing thinking",
        users.length === 1 && users[0].ignored === true && users[0].seq === 41 &&
        s.chatMessages.every((m) => !m.isThinking) && s.chatMessages.length === 1,
        JSON.stringify(s.chatMessages));
}

// ── Answers with UI: the final's `ui` on the reply, words streamed before show replaced ──
const UI_FIXTURE = JSON.parse(fs.readFileSync(path.join(SERVER, "tests", "fixtures", "answer_ui_web.json"), "utf8"));
{
    const s = makeSandbox();
    const c = s.newRunContext();
    let seq = 0;
    const ev = (o) => Object.assign({ run_id: "r6", seq: ++seq }, o);
    feed(s, c, [
        ev({ type: "run_start" }),
        ev({ type: "step_start", iteration: 1, max_iterations: 10 }),
        ev({ type: "tool_call", id: "m1", name: "spending_by_month", iteration: 1 }),
        ev({ type: "tool_start", id: "m1", name: "spending_by_month", args: {}, iteration: 1 }),
        ev({ type: "tool_end", id: "m1", name: "spending_by_month", ok: true, result: "6 months" }),
        ev({ type: "step_start", iteration: 2, max_iterations: 10 }),
        ev({ type: "text_delta", iteration: 2, delta: "Here is the chart:" }),
        ev(UI_FIXTURE.final_event),
        ev({ type: "run_end", status: "idle" }),
    ]);
    const replies = s.chatMessages.filter((m) => m.role === "assistant");
    const steps = s.chatMessages.filter((m) => m.role === "tool");
    check("answer UI: one reply, its text exactly the final's (words streamed before show dropped)",
        replies.length === 1 && replies[0].content === UI_FIXTURE.final_event.content, JSON.stringify(replies.map((m) => m.content)));
    check("answer UI: the surface rides on that reply", replies[0].ui && replies[0].ui.id === "ui_0123456789ab" && replies[0].ui.blocks.length === 6);
    check("answer UI: the reply follows the tool's step line", steps.length === 1 && s.chatMessages.indexOf(replies[0]) > s.chatMessages.indexOf(steps[0]));
}
{
    // show after a tool step, with no words streamed in its step: a new reply after the step carries the surface.
    const s = makeSandbox();
    const c = s.newRunContext();
    feed(s, c, [
        { type: "text_delta", run_id: "r7", seq: 1, iteration: 1, delta: "Let me look." },
        { type: "tool_call", run_id: "r7", seq: 2, id: "m1", name: "spending_by_month", iteration: 1 },
        { type: "tool_end", run_id: "r7", seq: 3, id: "m1", name: "spending_by_month", ok: true, result: "6 months" },
        Object.assign({ run_id: "r7", seq: 4 }, UI_FIXTURE.final_event),
    ]);
    const replies = s.chatMessages.filter((m) => m.role === "assistant");
    check("answer UI: without words in show's step, a new reply with the text and the surface; the earlier words stay",
        replies.length === 2 && replies[0].content === "Let me look." && !replies[0].ui
        && replies[1].content === UI_FIXTURE.final_event.content && replies[1].ui, JSON.stringify(replies));
}
{
    const s = makeSandbox();
    const mapped = s.mapServerMessages([{ id: "u1", sender: "You", message: "Groceries?", isUser: true, ts: 1 }, UI_FIXTURE.state_message]);
    check("history: a stored reply keeps its ui", mapped[1].role === "assistant" && mapped[1].content === UI_FIXTURE.state_message.message
        && JSON.stringify(mapped[1].ui) === JSON.stringify(UI_FIXTURE.state_message.ui) && mapped[0].ui === null);
    const plain = s.mapServerMessages([{ id: "a2", message: "Hi", isUser: false }])[0];
    check("history: a reply without ui has none", plain.ui === null && plain.content === "Hi");
}
{
    // A refused tap (409 prompt_open) is not an active run to follow: the request says its own failure.
    const s = makeSandbox();
    s.fetch = async () => ({ ok: false, status: 409, body: null, text: async () => JSON.stringify({ error: "prompt_open" }) });
    const c = s.newRunContext();
    let refused = null;
    c.onRefused = (status, body) => { refused = [status, body.error]; };
    await s.runAssistantStream("/api/assistant/message", { method: "POST" }, c);
    check("tap refused: onRefused gets the status and code, nothing followed or pushed",
        JSON.stringify(refused) === JSON.stringify([409, "prompt_open"]) && s.chatMessages.length === 0, JSON.stringify([refused, s.chatMessages]));
    let calls = 0;
    s.fetch = async () => (++calls === 1
        ? { ok: false, status: 409, body: null, text: async () => JSON.stringify({ error: "session_busy", active_run: { run_id: "r9" } }) }
        : { ok: true, status: 200, body: fakeResponse('data: {"type":"state","state":{"status":"idle"}}\n\n').body });
    const c2 = s.newRunContext();
    c2.onRefused = () => { refused = "wrong"; };
    await s.runAssistantStream("/api/assistant/message", { method: "POST" }, c2);
    check("a busy session (409 with active_run) is still followed", calls === 2 && refused !== "wrong" && c2.gotState);
}

// ── A message sent while the chat is busy elsewhere was not accepted: it is given back ────────────────
const chatSrc = fs.readFileSync(path.join(SERVER, "static/app-chat.js"), "utf8");
const chatFn = (name) => new RegExp(`\\n(async )?function ${name}\\([^]*?\\n}\\n`).exec(chatSrc)[0];
{
    const busyThenRun = (s, sent, whileSending) => async (url) => {
        sent.push(url.split("?")[0]);
        if (sent.length > 1) return { ok: true, status: 200, body: fakeResponse('data: {"type":"state","state":{"status":"idle"}}\n\n').body };
        if (whileSending) whileSending();
        return { ok: false, status: 409, body: null,
            text: async () => JSON.stringify({ code: "session_busy", active_run: { run_id: "r9" } }) };
    };
    const composer = () => {
        const s = makeSandbox();
        const classes = new Set(["hidden"]);
        Object.assign(s, {
            chatTextInput: { value: "" }, pendingImageFile: null, selectedLlm: null, FormData, chatImgInput: { value: "" },
            chatAttachedPreview: { classList: { add: (c) => classes.add(c), remove: (c) => classes.delete(c) } },
            chatPreviewImg: { src: "" }, updateComposer() {}, previewShown: () => !classes.has("hidden"),
            THREAD_ID: "main", answerUiBusy: () => false,
            DanaAnswerUi: { tapBody: () => ({}), tapFailure: () => "failed" },
        });
        vm.runInContext(["sendChatMessage", "takeBack", "askFromAnswer", "runIgnoredMessage"].map((f) =>
            new RegExp(`function ${f}\\(`).test(chatSrc) ? chatFn(f) : "").join("\n"), s);
        return s;
    };
    const said = (s) => s.chatMessages.filter((m) => m.role === "user").map((m) => m.content);
    const notes = (s) => s.chatMessages.filter((m) => m.isNote).map((m) => m.content).join("|");

    let s = composer(), sent = [];
    s.fetch = busyThenRun(s, sent);
    s.chatTextInput.value = "Tell Gal I'm late";
    await s.sendChatMessage();
    check("busy: the text is back in the composer, its bubble is gone, and a note says it was not sent",
        s.chatTextInput.value === "Tell Gal I'm late" && said(s).length === 0 && /^Not sent/.test(notes(s)),
        JSON.stringify([s.chatTextInput.value, s.chatMessages]));
    check("busy: the other run is followed, nothing is sent again",
        sent.join() === "/api/assistant/message,/api/sessions/gold/stream", sent.join());

    s = composer(); sent = [];
    const picture = new Blob(["x"]);
    s.fetch = busyThenRun(s, sent, () => { s.chatTextInput.value = "and bring milk"; });
    Object.assign(s, { pendingImageFile: picture, chatPreviewImg: { src: "data:image/png;base64,AA" } });
    s.chatTextInput.value = "What is this?";
    await s.sendChatMessage();
    check("busy: the picture is back too, and what was typed meanwhile stays",
        s.pendingImageFile === picture && s.previewShown() && s.chatPreviewImg.src === "data:image/png;base64,AA"
        && s.chatTextInput.value === "What is this?\nand bring milk" && said(s).length === 0,
        JSON.stringify([s.previewShown(), s.chatTextInput.value]));

    s = composer(); sent = [];
    const newer = new Blob(["y"]);
    s.fetch = busyThenRun(s, sent, () => { s.pendingImageFile = newer; });
    s.pendingImageFile = picture;
    s.chatTextInput.value = "What is this?";
    await s.sendChatMessage();
    check("busy: another picture attached meanwhile stays, and the note says the first is not back",
        s.pendingImageFile === newer && /attach its picture again/.test(notes(s)), notes(s));

    s = composer();
    let stops = 0, sends = 0;
    const enter = /chatTextInput\?\.addEventListener\("keydown", (\(e\) => {[^]*?\n})\);/.exec(chatSrc)[1];
    Object.assign(s, { stopCurrentAssistantRun: () => { stops++; }, sendChatMessage: () => { sends++; }, showAppToast() {}, assistantStreamAbort: {} });
    const press = vm.runInContext(`(${enter})`, s);
    const key = { key: "Enter", shiftKey: false, preventDefault() {} };
    s.chatTextInput.value = "Tell Gal I'm late";
    press(key);
    check("Enter while Dana answers: words in the box neither stop her nor are sent", stops === 0 && sends === 0, `${stops} ${sends}`);
    s.chatTextInput.value = "";
    press(key);
    s.assistantStreamAbort = null;
    press(key);
    check("Enter: stops her from an empty box, sends when she is not answering", stops === 1 && sends === 1, `${stops} ${sends}`);

    s = composer(); sent = [];
    s.fetch = busyThenRun(s, sent);
    await s.askFromAnswer({}, { label: "Show May" });
    check("busy: a tapped answer button's message is taken back, and said", said(s).length === 0 && /^Not sent/.test(notes(s)),
        JSON.stringify(s.chatMessages));

    s = composer(); sent = [];
    s.fetch = busyThenRun(s, sent);
    const ignored = { id: "m4", role: "user", content: "turn it off", ignored: true };
    s.chatMessages = [ignored, { id: "m5", role: "assistant", content: "Later" }];
    await s.runIgnoredMessage(ignored);
    check("busy: \"Run it anyway\" stays offered where it was",
        s.chatMessages[0] === ignored && said(s).length === 1 && /^Not sent/.test(notes(s)), JSON.stringify(s.chatMessages));
}

// ── Opening another chat while one is still arriving ─────────────────────
{
    const s = makeSandbox();
    let arrive;
    const late = new Promise((done) => { arrive = done; });
    Object.assign(s, {
        localStorage: { setItem() {} }, threadInfo: null, openChatTitle: "", openChatContext: null, drawQuietOnce: false,
        THREAD_ID: "main", encodeURIComponent, detachChatStream() {}, forgetChatCost() {}, updateSessionBadge() {},
        applyThreadInfo() {}, takeChatCost() {}, attachUndos() {},
        fetch: async (url) => ({ ok: true, json: () => /\/(a|main)(\?|$)/.test(url) ? late
            : Promise.resolve({ messages: [{ id: "b1", message: "Of B", isUser: false }] }) }),
    });
    vm.runInContext(chatFn("loadSession") + chatFn("loadEarlierThreadMessages"), s);
    const first = s.loadSession("a");
    s.currentSessionId = "main";
    s.threadInfo = { before: 5 };
    const older = s.loadEarlierThreadMessages();
    await new Promise((done) => setImmediate(done));
    await s.loadSession("b");
    arrive({ messages: [{ id: "a1", message: "Of A", isUser: false }] });
    await Promise.all([first, older]);
    check("switching chats: a chat (or its older page) that arrives late is not drawn in the one open now",
        s.chatMessages.map((m) => m.content).join() === "Of B", JSON.stringify(s.chatMessages));
}

// ── A multiple-choice question: the box itself and its words choose ─────
{
    const handlers = /const optRows = card[^]*?\n        \}\);\n\n/.exec(chatSrc)[0];
    const row = (i) => {
        const box = { checked: false };
        const r = { box, getAttribute: () => String(i), querySelector: () => box,
            classList: { on: false, toggle(_, v) { this.on = v; }, add() { this.on = true; }, remove() { this.on = false; } },
            addEventListener: (_, fn) => { r.click = fn; } };
        return r;
    };
    const question = (multiple) => {
        const rows = [row(0), row(1)];
        const chosen = new Function("card", "msg", `let selectedIdxs = [];${handlers}; return () => selectedIdxs;`)(
            { querySelectorAll: () => rows }, { multiple });
        return { rows, chosen,
            clickBox: (r) => { r.box.checked = multiple ? !r.box.checked : true; r.click({ target: r.box }); },  // the browser ticks first
            clickWords: (r) => r.click({ target: {} }) };
    };
    const q = question(true);
    q.clickBox(q.rows[0]);
    q.clickWords(q.rows[1]);
    check("multiple choice: the box and the words both choose", q.chosen().join() === "0,1" && q.rows.every((r) => r.box.checked && r.classList.on),
        JSON.stringify(q.chosen()));
    q.clickWords(q.rows[0]);
    q.clickBox(q.rows[1]);
    check("multiple choice: and both take it back", q.chosen().length === 0 && q.rows.every((r) => !r.box.checked && !r.classList.on),
        JSON.stringify(q.chosen()));
    const one = question(false);
    one.clickBox(one.rows[0]);
    one.clickWords(one.rows[1]);
    check("single choice: the last one clicked", one.chosen().join() === "1" && !one.rows[0].box.checked && one.rows[1].box.checked);
}

// ── Parser edge cases ────────────────────────────────────────────────────
{
    const s = makeSandbox();
    const hb = "id: 1\ndata: {\"type\":\"step_start\",\"iteration\":1}\n\n: heartbeat\n\n: heartbeat\n\nid: 2\ndata: {\"type\":\"final\",\"content\":\"ok\"}\n\ndata: {\"type\":\"state\",\"state\":{\"status\":\"idle\"}}\n\n";
    const types = [];
    await s.readSseStream(fakeResponse(hb, 11), (p) => types.push(p.type));
    check("heartbeat: comment frames skipped, data frames kept",
        JSON.stringify(types) === JSON.stringify(["step_start", "final", "state"]), JSON.stringify(types));

    const hebrew = "id: 9\ndata: {\"type\":\"final\",\"content\":\"שלום עולם\"}\n\n";
    let got = null;
    await s.readSseStream(fakeResponse(hebrew, 5), (p) => { got = p.content; });
    check("utf8: multi-byte text survives being split across network chunks", got === "שלום עולם", String(got));
}

console.log("\n" + "=".repeat(60));
console.log(`${pass}/${pass + failures.length} checks passed`);
if (failures.length) {
    console.log("FAILED:");
    failures.forEach((f) => console.log("  - " + f));
    process.exit(1);
}
console.log("Web streaming client checks passed.");
