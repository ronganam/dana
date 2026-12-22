/**
 * Jobs on the web (server/docs/jobs.md) against the shared fixture tests/fixtures/jobs_web.json:
 *
 *   - the Jobs page's pure part (addons/jobs/web/jobs-core.js, DanaJobsCore): the list (active in the server's
 *     order, as sent; closed with their outcome), chips exactly as sent, a job's view (needs you as the approval card / a choice / the ask; Next
 *     without saying a step twice; the timeline's rows with Undo and outcomes in words; the footer), the bodies
 *     it sends (new job, edit, answer), the followed run's end, errors in words, page arguments;
 *   - Now (static/app-now-core.js, DanaNow): "Dana is on it" (at most 5 rows, then "All jobs · N"), the job's
 *     decision card as the approval card it is, "Open job" opening the job;
 *   - routing: a push's Dana path (static/notifications.js), and the page's files (one filled button per region,
 *     no uppercase labels, the strings the spec names).
 *
 * Run: bin/test test_web_jobs
 */

import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const SERVER = path.join(here, "..");
const read = (p) => fs.readFileSync(path.join(SERVER, p), "utf8");

let pass = 0;
const failures = [];
function check(name, cond, detail) {
    if (cond) { pass++; console.log(`[PASS] ${name}`); }
    else { failures.push(name); console.log(`[FAIL] ${name}${detail !== undefined ? " — " + JSON.stringify(detail) : ""}`); }
}
const plain = (v) => JSON.parse(JSON.stringify(v));
const eq = (a, b) => JSON.stringify(plain(a)) === JSON.stringify(plain(b));
const clone = (v) => JSON.parse(JSON.stringify(v));

const FX = JSON.parse(read("tests/fixtures/jobs_web.json"));

const sb = { console, atob, Uint8Array };
vm.createContext(sb);
vm.runInContext(read("addons/jobs/web/jobs-core.js"), sb);
vm.runInContext(read("static/app-cards-core.js"), sb);
vm.runInContext(read("static/app-now-core.js"), sb);
vm.runInContext(read("static/notifications.js"), sb);
const C = sb.DanaJobsCore;
const N = sb.DanaNow;
check("jobs-core.js sets globalThis.DanaJobsCore", Boolean(C && C.listView && C.jobView && C.streamStep));

// --- The list ------------------------------------------------------------------------------------------
const offers = C.offersView({ offers: FX.offers });
check("offers: the pause with its day and the tasks the user said no to, each to take back",
      offers.resume && offers.note.includes("15 January") && eq(offers.declined, [{ id: "3", title: "Compare internet plans" }]), offers);
check("offers: nothing to change shows nothing", C.offersView(FX.list) === null
      && C.offersView({ offers: { on: true, paused_until: null, declined: [] } }) === null && C.offersView({ offers: { ...FX.offers, on: false } }) === null);
const list = C.listView(FX.list);
check("list: every active job, in the server's order", eq(list.active.map((r) => r.id), ["12", "16", "15", "14"]), list.active.map((r) => r.id));
check("list: needs you counts the chip and waiting_on", C.needsYou(FX.list.jobs[0]) && !C.needsYou(FX.list.jobs[2]) && C.needsYou({ chip: { tone: "working" }, waiting_on: "you" }));
check("list: a row is the title, the state line and the chip as sent",
      eq(list.active[0], { id: "12", title: "Dishwasher repair", line: "Noam comes Thursday 10:00–12:00, about ₪350.", when: "", due: "",
                           chip: { label: "Needs you", tone: "needs" }, running: false, open: "/jobs/12", closed: false }), list.active[0]);
check("list: every chip's words are the server's", list.active.every((r, i) => r.chip.label === FX.list.jobs[i].chip.label && r.chip.tone === FX.list.jobs[i].chip.tone));
check("list: a due job carries its label", list.active[2].due === "Fri 18 Dec");
check("list: closed jobs show what came of it and when",
      list.closed.length === 1 && list.closed[0].line === FX.list.closed[0].outcome && list.closed[0].when === "2 Dec" && list.closed[0].closed);
check("list: counts as sent, and the header line in words",
      eq(list.counts, { active: 4, needs_you: 2 }) && C.summary(list.counts) === "4 active · 2 need you"
      && C.summary({ active: 1, needs_you: 1 }) === "1 active · 1 needs you" && C.summary({ active: 3, needs_you: 0 }) === "3 active"
      && C.summary({ active: 0 }) === "");
check("list: empty and broken payloads", C.listView({ jobs: [], closed: [] }).empty === true && C.listView(null).empty === true && C.listView({}).active.length === 0);
check("chips: an unknown tone draws as on track, the label kept; no label, no chip",
      eq(C.chipOf({ chip: { label: "Paused", tone: "sleepy" } }), { label: "Paused", tone: "ok" }) && C.chipOf({ chip: { label: "", tone: "ok" } }) === null
      && C.chipOf({}) === null && FX.chip_tones.every((t) => C.TONES.includes(t)));

// --- A job ---------------------------------------------------------------------------------------------
const job = C.jobView(FX.job);
check("job: title, chip, state, session", job.title === "Dishwasher repair" && eq(job.chip, FX.job.chip) && job.state === FX.job.state
      && job.sessionId === "job-12" && job.closed === false && job.timelineTitle === "Done so far");
check("job: the approval as its card: the question, the exact words, to whom, Send / Don't send",
      job.needs.kind === "approval" && job.needs.card.question === "Send a WhatsApp to Noam?"
      && job.needs.card.body === "Hi Noam, it's a Bosch SMS4HTI45E. See you Thursday, 10–12."
      && eq(job.needs.card.facts, [["To", "Noam (dishwasher technician)"]]) && job.needs.card.yes === "Send" && job.needs.card.no === "Don't send"
      && job.needs.card.callId === "toolu_01", job.needs);
{
    const core = C.approvalOf({ kind: "approval", call_id: "c1", question: "Delete the reminder?",
                                card: { question: "Delete the reminder ‘Pay’?", title: "Delete the reminder ‘Pay’", body_label: "", body: "",
                                        facts: [["List", "Home"]], yes: "Delete", no: "Keep it" } });
    check("job: core's approval text reads as it is (its words, facts and buttons; a title is not the body)",
          core.question === "Delete the reminder ‘Pay’?" && core.body === "" && eq(core.facts, [["List", "Home"]])
          && core.yes === "Delete" && core.no === "Keep it" && core.icon === "trash-2");
    check("job: an approval with no words of its own says Approve / Deny",
          (() => { const v = C.approvalOf({ kind: "approval", call_id: "x", question: "Book it?", card: null }); return v.yes === "Approve" && v.no === "Deny" && v.question === "Book it?"; })());
}
{
    const j = clone(FX.job);
    j.pending = FX.job_selection_pending;
    const v = C.jobView(j);
    check("job: a choice's question and options", v.needs.kind === "selection" && v.needs.question === "Which plumber should I book?"
          && eq(v.needs.options, FX.job_selection_pending.options) && v.needs.multiple === false && v.needs.callId === "toolu_02");
    check("answer: a choice sends the picked options", eq(C.answerBody(v.needs, "select", ["Dor, Wednesday 16:00, ₪250"]),
          { action: "select", call_id: "toolu_02", selected: ["Dor, Wednesday 16:00, ₪250"] }));
    const ask = clone(FX.job);
    ask.pending = null;
    ask.ask = FX.list.jobs[1].ask;
    check("job: with no prompt open, Dana's question", eq(C.jobView(ask).needs, { kind: "ask", question: FX.list.jobs[1].ask }));
    ask.waiting_on = "them";
    check("job: nothing needed when it waits on others", C.jobView(ask).needs === null);
}
check("answer: approve and deny bodies", eq(C.answerBody(job.needs, "approve"), FX.answer_request)
      && eq(C.answerBody(job.needs, "deny"), { action: "deny", call_id: "toolu_01" }) && C.answerBody(null, "approve") === null);

check("next: the next step with its time (a check at that very time is that step), then each open wait",
      eq(job.next, [
          { kind: "next", text: "Check with Noam if he hasn't confirmed", when: "Wed 19:00" },
          { kind: "wait", id: "3", condition: "Noam replies on WhatsApp", until: "Wed 19:00", open: "/watching/41" },
      ]), job.next);
{
    const j = clone(FX.job);
    j.check = { at: "2026-12-17T09:00:00+02:00", at_label: "Thu 09:00", why: "See if the visit is still on" };
    check("next: a check at another time is said as Dana looking again",
          eq(C.jobView(j).next[1], { kind: "check", text: "Dana looks again Thu 09:00: See if the visit is still on", when: "" }),
          C.jobView(j).next);
}
{
    const j = clone(FX.job);
    j.next = { text: "See if Noam confirmed", when: j.check.at, when_label: "Wed 19:00" };
    check("next: a step the server took from the check is said once", C.jobView(j).next.filter((l) => l.kind !== "wait").length === 1);
    j.next = { text: "Waiting: Noam replies on WhatsApp", when: j.waits[0].until, when_label: "Wed 19:00" };
    j.check = null;
    check("next: a step the server took from a wait is said once", eq(C.jobView(j).next.map((l) => l.kind), ["wait"]));
    j.waits[0].status = "happened";
    check("next: only open waits are listed", C.jobView(j).next.length === 1 && C.jobView(j).next[0].kind === "next");
}

const tl = job.timeline;
check("timeline: every step, newest first as sent", eq(tl.map((s) => s.id), FX.job.timeline.map((s) => s.id)));
check("timeline: Dana's reply reads as her words", tl[0].reply === true && tl[0].text.startsWith("Noam can come") && tl[0].tone === "accent");
check("timeline: an approval asked is waiting for the OK, in warm", tl[1].kind === "approval" && tl[1].outcome === "Waiting for your OK" && tl[1].tone === "warm"
      && tl[1].icon === "hourglass" && tl[1].detail === FX.job.timeline[1].detail);
check("timeline: an action done, with Undo while possible", tl[2].outcome === "Done" && tl[2].undoId === "u_3f9a2c" && tl[2].tone === "done" && tl[2].when === "Today 14:06");
check("timeline: notes and the start have no outcome and no Undo", tl.slice(3).every((s) => s.outcome === "" && s.undoId === "") && tl[5].icon === "flag");
check("timeline: every step kind has its icon, and the user's own lines are marked",
      FX.step_kinds.every((k) => C.timelineRows([{ id: "x", kind: k, text: "t" }])[0].icon !== "circle-dot")
      && C.timelineRows([{ id: "y", kind: "you", text: "Friday works too" }])[0].mine === true
      && C.timelineRows([{ id: "z", kind: "stuck", text: "Dana got stuck" }])[0].tone === "error"
      && C.timelineRows([{ id: "f", kind: "action", text: "Sent", outcome: "failed" }])[0].outcome === "Didn't work");
check("footer: an active job's actions", eq(job.actions.map((a) => a.label), ["Open the conversation", "Check now", "Mark done", "Stop job", "Edit"]));
{
    const closed = C.jobView(FX.list.closed[0]);
    check("closed job: Reopen and Delete (destructive), What happened, nothing needed, no Next",
          eq(closed.actions.map((a) => a.label), ["Open the conversation", "Reopen", "Edit", "Delete"]) && closed.actions[3].danger === true
          && closed.timelineTitle === "What happened" && closed.needs === null && closed.next.length === 0 && closed.outcome === FX.list.closed[0].outcome
          && closed.closedLabel === "2 Dec" && closed.sessionId === "job-9");
}

// --- Requests ------------------------------------------------------------------------------------------
check("new job: the words and an optional date", eq(C.createBody(FX.create_request.request, ""), FX.create_request)
      && eq(C.createBody("  Renew the insurance ", "2026-12-20"), { request: "Renew the insurance", due: "2026-12-20" })
      && C.createBody("   ", "2026-12-20") === null && C.createBody("x", "Thursday").due === null);
check("edit: only what changed; a cleared due is null; nothing changed is nothing sent",
      eq(C.patchBody(FX.job, { title: "Dishwasher fixed", goal: FX.job.goal, due: "" }), { title: "Dishwasher fixed" })
      && eq(C.patchBody(FX.job, { title: FX.job.title, goal: FX.job.goal, due: "2026-12-18" }), { due: "2026-12-18" })
      && eq(C.patchBody(FX.list.jobs[2], { title: FX.list.jobs[2].title, goal: "", due: "" }), { due: null })
      && C.patchBody(FX.job, { title: FX.job.title, goal: FX.job.goal, due: "" }) === null);
check("tell: the fixture's request is just the words", eq(Object.keys(FX.tell_request), ["text"]) && eq(Object.keys(FX.act_request), ["action"]));

// --- Following a run -----------------------------------------------------------------------------------
check("stream: the run's end and the closing state frame end it",
      C.streamStep({ type: "run_end", status: "done", seq: 9 }).end === true && C.streamStep({ type: "state", state: {} }).end === true);
check("stream: steps, deltas, prompts and the reply do not",
      ["tool_start", "tool_end", "delta", "approval_required", "selection_required", "retry"].every((t) => C.streamStep({ type: t }).end === false)
      && C.streamStep({ type: "final", content: "Done." }).reply === "Done." && C.streamStep(null).end === false && C.streamStep("x").end === false);
check("stream: the URL follows the run the tell started",
      C.streamUrl("job-12", "r_1") === "/api/sessions/job-12/stream?run_id=r_1" && C.streamUrl("job-12", null) === "/api/sessions/job-12/stream");

// --- Errors, arguments ---------------------------------------------------------------------------------
check("errors in words",
      C.errorText(409, { error: "gone" }) === "That was already answered somewhere else." && C.errorText(409, { error: "busy" }) === "Dana is working on it right now."
      && C.errorText(409, { error: "too_many" }).startsWith("You have 30 active jobs") && C.errorText(403, { error: "not_connected" }) === "Jobs isn't on for you."
      && C.errorText(0, null) === "No connection: nothing changed." && C.errorText(400, { message: "Say what Dana should do." }) === "Say what Dana should do."
      && C.errorText(500, { error: "internal_error" }, "Couldn't start the job.") === "Couldn't start the job.");
check("errors: the server's code and words (prompt_open: answer first)",
      C.errorText(409, { error: "Answer Dana's question first.", code: "prompt_open" }, "That didn't work.") === "Answer Dana's question first."
      && C.errorText(409, { error: "Dana is already working on it.", code: "busy" }) === "Dana is working on it right now."
      && C.errorText(409, { error: "The job is closed; reopen it first.", code: "closed" }, "That didn't work.") === "The job is closed; reopen it first.");
check("following a running job again: at once, then 1, 2, 4 s, then reading it every 15 s",
      C.followDelay(0) === 0 && C.followDelay(1) === 1000 && C.followDelay(2) === 2000 && C.followDelay(3) === 4000
      && C.followDelay(4) === null && C.followDelay(9) === null && C.POLL_MS === 15000);
check("page argument: an id, a number, a path's rest", C.idOf("12") === "12" && C.idOf(12) === "12" && C.idOf("12/answer") === "12" && C.idOf(null) === null
      && C.idOf({ id: 7 }) === "7" && C.idOf("") === null);
check("HTML escaping", C.esc(`<b>"x"&'`) === "&lt;b&gt;&quot;x&quot;&amp;&#39;");

// --- Now -----------------------------------------------------------------------------------------------
{
    const v = N.jobsView(FX.list);
    check("Now: Dana is on it lists the active jobs: title, state, chip, path", v.show && v.count === 4 && v.rows.length === 4 && v.more === ""
          && eq(v.rows[0], { id: "12", title: "Dishwasher repair", state: FX.list.jobs[0].state, chip: { label: "Needs you", tone: "needs" }, open: "/jobs/12" }));
    const many = clone(FX.list);
    for (let i = 0; i < 4; i++) many.jobs.push({ ...clone(FX.list.jobs[2]), id: 100 + i });
    many.counts.active = 8;
    const m = N.jobsView(many);
    check("Now: at most 5 rows, then All jobs · N", m.rows.length === 5 && m.more === "All jobs · 8");
    const asked = N.jobsView(FX.list, ["12"]);
    check("Now: a job that asks in the queue is not listed again", asked.rows.length === 3 && asked.count === 3 && !asked.rows.some((r) => r.id === "12"));
    check("Now: no active job, no section", N.jobsView({ jobs: [], closed: FX.list.closed, counts: { active: 0, needs_you: 0 } }).show === false
          && N.jobsView(null).show === false);
}
{
    const card = FX.now_card;
    const ap = N.approvalOf(card);
    check("Now: a job's approval is the approval card: the question, the words, Send (the primary) / Don't send, Open job",
          ap && ap.view.question === "Send a WhatsApp to Noam?" && ap.view.body === card.blocks[0].text && ap.view.yes === "Send" && ap.view.no === "Don't send"
          && ap.yes === "p" && ap.no === 0 && ap.open === 1 && ap.openLabel === "Open job", ap && plain(ap));
    const opens = (t) => (t === "job" ? "jobs" : null);
    check("Now: Open job opens the job, even with its words folded",
          eq(N.clientTarget(card, card.secondary[1], { expanded: false, opens }), { type: "page", id: "jobs", arg: "12" })
          && eq(N.clientTarget(card, card.secondary[1], { expanded: false, opens: () => null }), { type: "none" }));
    const answer = { ...clone(card), title: "Which day suits you?", primary: { action: "open", label: "Answer", client: true }, secondary: [], blocks: [] };
    check("Now: a job's question is a row whose Answer opens the job", N.approvalOf(answer) === null
          && eq(N.clientTarget(answer, answer.primary, { opens }), { type: "page", id: "jobs", arg: "12" }));
    const withArgs = (a) => (a.args ? { args: a.args } : {});
    check("Now: approve / deny send the card's id, action and the server's args (the call they answer)",
          eq(N.actBody(card, card.primary, null, true), { id: "job:12", action: "approve", ...withArgs(card.primary) })
          && eq(N.actBody(card, card.secondary[0], null, false), { id: "job:12", action: "deny", ...withArgs(card.secondary[0]) }));
    check("Now: a job card takes the warm hue", N.hueOf(card) === "ember");
}

// --- Routing -------------------------------------------------------------------------------------------
{
    const P = sb.DanaNotifyCore.pushPath;
    check("push: a reply's Dana path opens it (data.open first, then the url)",
          P("/jobs/12", {}) === "/jobs/12" && P("/#chat", { open: "/jobs/12" }) === "/jobs/12" && P("/chat/job-12", null) === "/chat/job-12");
    check("push: the root, a hash route or a foreign URL is no path", P("/", {}) === null && P("/#chat", {}) === null && P("/#briefing", null) === null
          && P("https://example.com/jobs/1", {}) === null && P("/jobs/1/x/y", {}) === null);
}

// --- The page's files ----------------------------------------------------------------------------------
{
    const js = read("addons/jobs/web/jobs.js");
    const css = read("addons/jobs/web/jobs.css");
    check("page: registers with Dana.panel, loads its core, opens jobs", /Dana\.panel\(\{\s*scripts: \["jobs-core\.js"\],\s*opens: \["job"\]/.test(js));
    for (const s of ["New job", "What should Dana take care of?", "Get the dishwasher fixed. Noam the technician needs the model number.", "By when",
                     "Ask Dana to take care of something that takes a few days, like getting a repair done or a refund back.", "Needs you", "Next",
                     "Tell Dana about this job", "Dana is working on it…", "Closed"]) {
        check(`page: says “${s}”`, js.includes(s) || read("addons/jobs/web/jobs-core.js").includes(s));
    }
    check("page: leaving it forgets the job, so opening it again (Now's Answer, a push) starts over and focuses the box",
          /unmount\(\) \{[^}]*S\.jobId = null/.test(js) && /openJob\(id, null, \{ fresh: true \}\)/.test(js));
    check("page: a stream that drops is followed again only after a back-off", js.includes("C.followDelay(S.followFails)")
          && !/addEventListener\("error", \(\) => \{?\s*follow\(/.test(js));
    check("page: a deleted job opened from What Dana did says so in a snackbar", js.includes('toast("That job was deleted.")'));
    check("page: the routes it calls", ["/api/jobs", "/tell", "/answer", "/act", "/waits/", "/api/undo/"].every((r) => js.includes(r)));
    check("page: no uppercase or letter-spaced labels", !/text-transform:\s*uppercase/.test(css) && !/letter-spacing:\s*[1-9]/.test(css));
    check("page: content takes its own direction", (js.match(/dir="auto"/g) || []).length >= 10);
    const filledPerTemplate = (re) => (js.match(re) || []).length;
    check("page: one filled button per region (New job, Start job, Approve, Choose, Save, the confirm)",
          filledPerTemplate(/class="btn-primary[^"]*"/g) <= 7 && !/btn-primary[^"]*"[^>]*>Check now/.test(js));
    const now = read("static/app-now.js");
    check("Now: the section sits after what asks and what can wait, before Home",
          now.indexOf('id="now-wait"') > 0 && now.indexOf('id="now-wait"') < now.indexOf('id="now-jobs"') && now.indexOf('id="now-jobs"') < now.indexOf('id="now-home"'));
    check("Now: Dana is on it reads GET /api/jobs only with the page that opens jobs", /panelOpening\("job"\)/.test(now) && now.includes('"/api/jobs"'));
    const styles = read("static/styles.css");
    check("styles: the server's chip tones are drawn", ["needs", "working", "ok", "done"].every((t) => styles.includes(`.dn-status[data-tone="${t}"]`)));
}

console.log(`\n${failures.length ? `${failures.length} FAILED: ${failures.join("; ")}` : `All checks passed (${pass} passed)`}`);
process.exit(failures.length ? 1 : 0);
