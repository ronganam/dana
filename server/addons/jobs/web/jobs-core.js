/* The Jobs page's pure part (globalThis.DanaJobsCore): what the page draws from GET /api/jobs and
 * GET /api/jobs/{id} (server/docs/jobs.md, "Routes"; the shared fixture tests/fixtures/jobs_web.json), the
 * bodies it sends, and when a followed run has ended. No DOM; tested by tests/test_web_jobs.mjs.
 *
 * Labels the server writes (`chip.label`, every `*_label`, `state`, `ask`) are shown as they are: nothing here
 * formats a time or names a status in its own words.
 */
(() => {
  "use strict";

  const TONES = ["needs", "working", "waiting", "ok", "done", "stopped"];
  const STEP_ICONS = {
    note: "notebook-pen", reply: "message-circle", you: "user", event: "zap", start: "flag", done: "circle-check-big",
    stopped: "octagon", reopened: "rotate-ccw", stuck: "triangle-alert", action: "check", approval: "shield-check",
  };
  // What came of an action or an approval, in words (as "What Dana did" says it), with its role and icon.
  const OUTCOMES = {
    done: ["Done", "done", "check"], failed: ["Didn't work", "error", "circle-x"], asked: ["Waiting for your OK", "warm", "hourglass"],
    approved: ["Approved", "done", "check"], denied: ["Denied", "neutral", "ban"], no_answer: ["Not answered", "neutral", "clock"],
  };

  const str = (v) => (v === null || v === undefined ? "" : String(v));
  const esc = (s) => str(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const list = (v) => (Array.isArray(v) ? v : []);

  /** A chip as the server sent it: {label, tone}; a tone this page does not know draws as "ok" (never invented
   *  words: the label stays the server's). Null when there is no label. */
  function chipOf(card) {
    const c = card && card.chip;
    if (!c || !str(c.label).trim()) return null;
    return { label: str(c.label), tone: TONES.includes(c.tone) ? c.tone : "ok" };
  }

  /** Whether a job needs the user (its chip says so, or it waits on them). */
  const needsYou = (job) => Boolean(job) && ((job.chip && job.chip.tone === "needs") || job.waiting_on === "you");

  /** A comparable key of a local or UTC ISO time (its wall clock as written). */
  const timeKey = (iso) => str(iso).replace(" ", "T").slice(0, 16);

  /** One job as a list row: {id, title, line, chip, due, open, closed}. Active: the state line; closed: the
   *  outcome (else the state) and when it closed. */
  function rowOf(card) {
    const closed = card.status === "done" || card.status === "stopped";
    return {
      id: str(card.id),
      title: str(card.title),
      line: closed ? str(card.outcome || card.state) : str(card.state),
      when: closed ? str(card.closed_label) : "",
      due: closed ? "" : str(card.due_label),
      chip: chipOf(card),
      running: Boolean(card.running),
      open: str(card.open) || `/jobs/${str(card.id)}`,
      closed,
    };
  }

  /** The list: {active: [row], closed: [row], counts: {active, needs_you}, empty}. Active jobs stay in the
   *  server's order (it puts those needing the user first); closed ones newest first as sent. */
  function listView(payload) {
    const p = payload || {};
    const active = list(p.jobs).filter((j) => j && j.id !== undefined).map(rowOf);
    const closed = list(p.closed).filter((j) => j && j.id !== undefined).map(rowOf);
    const c = p.counts || {};
    const counts = {
      active: Number.isFinite(c.active) ? c.active : active.length,
      needs_you: Number.isFinite(c.needs_you) ? c.needs_you : list(p.jobs).filter(needsYou).length,
    };
    return { active, closed, counts, empty: !active.length && !closed.length };
  }

  /** Dana's offers to take a task (payload ``offers``), as the list shows them: {title, note, resume (the pause can be
   *  ended), declined: [{id, title}]}; null when there is nothing to change. */
  function offersView(payload) {
    const o = payload && payload.offers;
    if (!o || !o.on) return null;
    const declined = list(o.declined).filter((d) => d && d.id !== undefined).map((d) => ({ id: String(d.id), title: str(d.title) }));
    const until = o.paused_until ? new Date(o.paused_until) : null;
    if (!until && !declined.length) return null;
    const day = until ? until.toLocaleDateString("en-GB", { day: "numeric", month: "long" }) : "";
    return { title: "Tasks Dana offered to take", note: until ? `You said no three times in a row, so she won't offer any until ${day}.` : "", resume: Boolean(until), declined };
  }

  /** The place header's line, in words: "4 active · 2 need you"; "" with none. */
  function summary(counts) {
    const a = Number(counts && counts.active) || 0;
    const n = Number(counts && counts.needs_you) || 0;
    if (!a) return "";
    return [`${a} active`, n ? `${n} ${n === 1 ? "needs" : "need"} you` : ""].filter(Boolean).join(" · ");
  }

  /** A pending approval as the approval card draws it: {question, why, bodyLabel, body, facts: [[k, v]], yes,
   *  no}. The card is core's approval text (question, body_label, body, facts, yes, no); a card that has only
   *  `title` and `lines` (the fixture's short form) reads its title as the words and each "Label: value" line
   *  as a fact. */
  function approvalOf(pending) {
    if (!pending || pending.kind !== "approval") return null;
    const card = pending.card && typeof pending.card === "object" ? pending.card : {};
    const question = str(card.question || pending.question || card.title || "Go ahead?");
    let body = str(card.body);
    if (!body && !("body" in card) && card.title && str(card.title).replace(/\?$/, "") !== question.replace(/\?$/, "")) body = str(card.title);
    const facts = [];
    for (const f of list(card.facts)) {
      if (Array.isArray(f) && f.length >= 2) facts.push([str(f[0]), str(f[1])]);
      else if (f && typeof f === "object" && f.label) facts.push([str(f.label), str(f.value)]);
    }
    for (const line of list(card.lines)) {
      const m = /^([^:]{1,40}):\s*(.+)$/.exec(str(line));
      if (m) facts.push([m[1], m[2]]); else if (str(line).trim()) facts.push(["", str(line)]);
    }
    const yesWord = str(card.yes).toLowerCase();
    const send = /^(send|forward|reply)/.test(yesWord) || /^send\b/i.test(question);
    return {
      question,
      why: "Nothing goes out until you say so.",
      bodyLabel: str(card.body_label),
      body,
      facts,
      yes: str(card.yes) || (send ? "Send" : "Approve"),
      no: str(card.no) || (send ? "Don't send" : "Deny"),
      icon: send ? "send" : /^(delete|remove|trash)/.test(yesWord) ? "trash-2" : "shield-check",
      callId: str(pending.call_id),
    };
  }

  /** What the job needs from the user: {kind: "approval", card} · {kind: "selection", question, options,
   *  multiple, callId} · {kind: "ask", question} · null. */
  function needsOf(job) {
    const p = job && job.pending;
    if (p && p.kind === "approval") return { kind: "approval", card: approvalOf(p) };
    if (p && p.kind === "selection") {
      return { kind: "selection", question: str(p.question), options: list(p.options).map(str), multiple: Boolean(p.multiple), callId: str(p.call_id) };
    }
    if (job && job.waiting_on === "you" && str(job.ask).trim()) return { kind: "ask", question: str(job.ask) };
    return null;
  }

  /** The Next section's lines: the next step ({kind: "next", text, when}), Dana's own check ("Dana looks again
   *  Wed 19:00: See if Noam confirmed"), then each open wait ({kind: "wait", id, text, open}, removable). A
   *  next step the server derived from the check or a wait (the same words and time) is not said twice, nor a
   *  check at the next step's own time. */
  function nextLines(job) {
    const j = job || {};
    const out = [];
    const waits = list(j.waits).filter((w) => w && (w.status === "waiting" || !w.status));
    const check = j.check && j.check.at ? j.check : null;
    const next = j.next && str(j.next.text).trim() ? j.next : null;
    const fromCheck = next && check && str(next.text) === str(check.why) && timeKey(next.when) === timeKey(check.at);
    const fromWait = next && /^Waiting: /.test(str(next.text)) && waits.some((w) => str(next.text).includes(str(w.condition)));
    if (next && !fromCheck && !fromWait) out.push({ kind: "next", text: str(next.text), when: str(next.when_label) });
    // A check at the very time of the next step is that step (Dana looks again then): said once.
    const checkIsNext = next && !fromCheck && !fromWait && check && timeKey(next.when) === timeKey(check.at);
    if (check && !checkIsNext) {
      const at = str(check.at_label);
      const why = str(check.why);
      out.push({ kind: "check", text: `Dana looks again${at ? ` ${at}` : ""}${why ? `: ${why}` : ""}`, when: "" });
    }
    for (const w of waits) {
      out.push({ kind: "wait", id: str(w.id), condition: str(w.condition), until: str(w.until_label), open: str(w.open) });
    }
    return out;
  }

  /** The timeline as rows, newest first as sent: {id, when, kind, text, detail, icon, tone, outcome, undoId,
   *  reply (Dana's words), mine (the user's)}. */
  function timelineRows(timeline) {
    return list(timeline).filter((s) => s && s.id !== undefined).map((s) => {
      const o = OUTCOMES[s.outcome] || null;
      const kind = str(s.kind) || "note";
      return {
        id: str(s.id),
        when: str(s.at_label),
        kind,
        text: str(s.text),
        detail: str(s.detail),
        icon: (o && (kind === "action" || kind === "approval") && s.outcome !== "done") ? o[2] : (STEP_ICONS[kind] || "circle-dot"),
        tone: o ? o[1] : kind === "stuck" ? "error" : kind === "done" ? "done" : kind === "reply" ? "accent" : "neutral",
        outcome: o ? o[0] : "",
        undoId: s.undo_id ? str(s.undo_id) : "",
        reply: kind === "reply",
        mine: kind === "you",
      };
    });
  }

  /** The footer's actions, in order: {id, label, danger?}. Active: Open the conversation, Check now, Mark done,
   *  Stop job, Edit; closed: Open the conversation, Reopen, Edit, Delete. */
  function footerActions(job) {
    const closed = job && (job.status === "done" || job.status === "stopped");
    const open = { id: "conversation", label: "Open the conversation" };
    const edit = { id: "edit", label: "Edit" };
    return closed
      ? [open, { id: "reopen", label: "Reopen" }, edit, { id: "delete", label: "Delete", danger: true }]
      : [open, { id: "check_now", label: "Check now" }, { id: "done", label: "Mark done" }, { id: "stop", label: "Stop job" }, edit];
  }

  /** The whole job as the page draws it. */
  function jobView(job) {
    const j = job || {};
    const closed = j.status === "done" || j.status === "stopped";
    return {
      id: str(j.id),
      title: str(j.title),
      chip: chipOf(j),
      due: str(j.due_label),
      state: str(j.state),
      outcome: str(j.outcome),
      closedLabel: str(j.closed_label),
      goal: str(j.goal),
      sessionId: str(j.session_id) || (j.id !== undefined ? `job-${j.id}` : ""),
      running: Boolean(j.running),
      closed,
      needs: closed ? null : needsOf(j),
      next: closed ? [] : nextLines(j),
      timeline: timelineRows(j.timeline),
      timelineTitle: closed ? "What happened" : "Done so far",
      actions: footerActions(j),
    };
  }

  /** The job id a page argument names: 12, "12", "12/anything" → "12"; null when none. */
  function idOf(arg) {
    if (arg === null || arg === undefined) return null;
    if (typeof arg === "object") return arg.id === undefined || arg.id === null ? null : str(arg.id);
    const m = /^\s*([A-Za-z0-9_-]+)/.exec(str(arg));
    return m ? m[1] : null;
  }

  // --- Requests --------------------------------------------------------------------------------------------

  /** POST /api/jobs: {request, due} (due a local date "YYYY-MM-DD" or null). Null when there are no words. */
  function createBody(text, due) {
    const request = str(text).trim();
    if (!request) return null;
    const d = /^\d{4}-\d{2}-\d{2}$/.test(str(due)) ? str(due) : null;
    return { request, due: d };
  }

  /** PATCH /api/jobs/{id}: only what the edit changed ({title?, goal?, due?}); null when nothing did. A
   *  cleared due is sent as null. */
  function patchBody(job, draft) {
    const j = job || {}, d = draft || {};
    const out = {};
    const title = str(d.title).trim();
    if (title && title !== str(j.title)) out.title = title;
    const goal = str(d.goal).trim();
    if (goal && goal !== str(j.goal)) out.goal = goal;
    const was = str(j.due).slice(0, 10);
    const due = str(d.due).slice(0, 10);
    if (due !== was) out.due = due ? due : null;
    return Object.keys(out).length ? out : null;
  }

  /** POST /api/jobs/{id}/answer for an approval or a choice. */
  function answerBody(needs, action, selected) {
    if (!needs) return null;
    if (needs.kind === "approval") return { action: action === "deny" ? "deny" : "approve", call_id: needs.card.callId };
    if (needs.kind === "selection") return { action: "select", call_id: needs.callId, selected: list(selected).map(str) };
    return null;
  }

  /** The followed run's stream (GET /api/sessions/job-<id>/stream?run_id=…): what one frame means.
   *  {end: true} on the run's end (`run_end`) or the closing `state` frame (sent alone when there is no run
   *  to follow); `final`'s text is Dana's reply as it lands. */
  function streamStep(frame) {
    const f = frame && typeof frame === "object" ? frame : {};
    if (f.type === "run_end" || f.type === "state") return { end: true, status: str(f.status || (f.type === "state" ? "" : "done")) };
    if (f.type === "final") return { end: false, reply: str(f.content) };
    if (f.type === "error") return { end: false, error: str(f.message) };
    return { end: false };
  }

  /** The followed run's stream URL. */
  const streamUrl = (sessionId, runId) => `/api/sessions/${encodeURIComponent(sessionId)}/stream${runId ? `?run_id=${encodeURIComponent(runId)}` : ""}`;

  /** A failed request in words (the server's message first). */
  function errorText(status, body, fallback) {
    const b = body || {};
    const code = str(b.code || b.error);
    const words = /^[a-z_]*$/.test(str(b.error)) ? "" : str(b.error);
    if (b.message) return str(b.message);
    if (!status) return "No connection: nothing changed.";
    if (status === 403) return "Jobs isn't on for you.";
    if (status === 404) return "This job is gone.";
    if (code === "too_many") return "You have 30 active jobs. Close one to start another.";
    if (code === "gone") return "That was already answered somewhere else.";
    if (code === "busy") return "Dana is working on it right now.";
    if (code === "active") return "Stop the job or mark it done before deleting it.";
    if (code === "prompt_open") return "Answer Dana's question first.";
    return words || fallback || "That didn't work.";
  }

  /** How long to wait before following a running job's stream again after `fails` dropped streams in a
   *  row: at once, then 1 s, 2 s, 4 s; past that null (stop streaming: read the job every POLL_MS). */
  const FOLLOW_TRIES = 3;
  const POLL_MS = 15000;
  function followDelay(fails) {
    const n = Number(fails) || 0;
    if (n <= 0) return 0;
    return n > FOLLOW_TRIES ? null : 1000 * 2 ** (n - 1);
  }

  /** The receipt of a footer action (a snackbar). */
  const ACT_RECEIPTS = { done: "Marked done", stop: "Stopped the job", reopen: "Reopened", check_now: "Dana is looking at it now" };

  globalThis.DanaJobsCore = {
    TONES, esc, chipOf, needsYou, rowOf, listView, offersView, summary, approvalOf, needsOf, nextLines, timelineRows,
    footerActions, jobView, idOf, createBody, patchBody, answerBody, streamStep, streamUrl, errorText, ACT_RECEIPTS,
    followDelay, POLL_MS,
  };
})();
