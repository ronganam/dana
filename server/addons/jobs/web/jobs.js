/* Jobs — the jobs add-on's page (Dana.panel, static/dana.js; server/docs/jobs.md, "The Jobs page").
 *
 *   The list:  the place header ("Jobs", "4 active · 2 need you"), a filled "New job" that opens one box ("What
 *              should Dana take care of?" and an optional "By when" date), the active jobs as joined rows (title,
 *              the state line, the chip as the server sends it), then "Closed" (title, outcome, when it closed),
 *              then the tasks Dana offered to take and the user said no to (Offer it again).
 *   A job:     a page header back to the list with the job's title; the chip and due, the state line large;
 *              Needs you (the approval card answered in place, a choice's options, or Dana's question with the
 *              box below focused); Next (the next step, when Dana looks again, each open wait, removable); Tell
 *              Dana about this job (a box; the run it starts is followed on its stream and the job read again
 *              when it ends); Done so far / What happened (the timeline, Undo while possible); the footer (Open
 *              the conversation, Check now, Mark done, Stop job; closed: Reopen, Delete; Edit).
 *
 *   GET    /api/jobs · GET /api/jobs/{id} · POST /api/jobs {request, due} · PATCH /api/jobs/{id} {title?, goal?, due?}
 *   POST   /api/jobs/{id}/tell {text} → {job, run_id, session_id} · POST /api/jobs/{id}/answer {action, call_id, selected?}
 *   POST   /api/jobs/{id}/act {action} → {job, undo_id?} · DELETE /api/jobs/{id} · DELETE /api/jobs/{id}/waits/{wait_id}
 *   POST   /api/jobs/offers {resume: true} | {again} → {offers}
 *   GET    /api/sessions/job-<id>/stream (the run a tell or an answer started) · POST /api/undo/{id}
 *
 * `/jobs/<id>` opens a job (app-panels.js routeOf passes the id as the page's argument). The pure part is
 * jobs-core.js (DanaJobsCore; tests/test_web_jobs.mjs).
 */
(() => {
  "use strict";
  let A = null;           // the page's api
  let C = null;           // DanaJobsCore
  let root = null;        // the page's <section>
  const S = {
    list: null,           // GET /api/jobs
    listError: "",
    jobId: null,          // the job on screen (null: the list)
    job: null,            // GET /api/jobs/{id}
    jobError: "",
    composing: false,     // the New job box is open
    creating: false,
    busy: "",             // an action in flight ("tell", "answer", "act:<id>", "wait:<id>")
    error: "",            // the job's last failed action, shown in its region
    errorAt: "",          // "needs" | "tell" | "footer" | "next" | "timeline"
    following: null,      // the stream being followed {close}
    followFails: 0,       // streams that dropped in a row (C.followDelay)
    followTimer: null,    // the next follow or read of a running job
    confirmDelete: false,
    focusTell: false,     // put the cursor in the box after the next draw
    selection: [],        // a choice's picked indices
  };
  const $ = (id) => root.querySelector(`#${id}`);
  const esc = (s) => A.esc(s == null ? "" : String(s));
  const icon = (name, cls = "") => `<i data-lucide="${name}"${cls ? ` class="${cls}"` : ""} aria-hidden="true"></i>`;
  const ok = (r) => r.status >= 200 && r.status < 300;

  const TEMPLATE = `
    <header class="top-bar jb-top" id="jb-top"></header>
    <div class="jb-body" id="jb-body"><div class="jb-col" id="jb-col"></div></div>
    <div class="ibx-toast jb-toast hidden" id="jb-toast" role="status" aria-live="polite"></div>`;

  // =====================================================================================================
  // data
  // =====================================================================================================

  async function loadList() {
    const r = await A.json("GET", "/api/jobs");
    if (r.status === 200 && r.body && Array.isArray(r.body.jobs)) { S.list = r.body; S.listError = ""; }
    else if (!S.list) S.listError = C.errorText(r.status, r.body, "Couldn't load your jobs.");
    if (S.jobId === null) render();
  }

  async function loadJob(id, { quiet = false } = {}) {
    const r = await A.json("GET", `/api/jobs/${encodeURIComponent(id)}`);
    if (S.jobId !== id) return;
    if (r.status === 404 && !S.job) {
      // Opened from a row of "What Dana did" (or an old link) for a job deleted since.
      showList();
      toast("That job was deleted.");
      return;
    }
    if (r.status === 200 && r.body && r.body.job) { S.job = r.body.job; S.jobError = ""; }
    else if (!quiet || !S.job) { S.job = null; S.jobError = C.errorText(r.status, r.body, "Couldn't load this job."); }
    render();
    if (S.job && S.job.running && !S.following) followAgain();
    else if (S.job && !S.job.running) S.followFails = 0;
  }

  /** The job the server answered with (every write returns it). */
  function took(job) {
    if (!job || String(job.id) !== S.jobId) return;
    S.job = job;
  }

  // =====================================================================================================
  // following a run
  // =====================================================================================================

  function stopFollowing() {
    if (S.following) { try { S.following.close(); } catch (_) { /* closed */ } }
    S.following = null;
    clearTimeout(S.followTimer);
    S.followTimer = null;
  }

  /** The job still runs but nothing follows it: follow its stream again, after a back-off when streams keep
   *  dropping; past a few tries, read the job every C.POLL_MS until the run ends. */
  function followAgain() {
    if (S.followTimer) return;
    const id = S.jobId;
    const delay = C.followDelay(S.followFails);
    if (delay === 0) { follow(null); return; }
    S.followTimer = setTimeout(() => {
      S.followTimer = null;
      if (S.jobId !== id || S.following) return;
      if (delay === null) loadJob(id, { quiet: true });
      else if (S.job && S.job.running) follow(null);
    }, delay === null ? C.POLL_MS : delay);
  }

  /** Follows the job's run (`runId`, else its latest) until it ends, then reads the job again. */
  function follow(runId) {
    stopFollowing();
    if (!S.job) return;
    const id = S.jobId;
    const sid = S.job.session_id || `job-${id}`;
    let ended = false;
    let finished = false;   // the run's end came on the stream
    const end = () => {
      if (ended) return;
      ended = true;
      stopFollowing();
      S.followFails = finished ? 0 : S.followFails + 1;
      if (S.jobId === id) { loadJob(id, { quiet: true }); loadList(); }
    };
    let handle;
    try {
      handle = A.stream(C.streamUrl(sid, runId), { message: (data) => { if (C.streamStep(data).end) { finished = true; end(); } } });
    } catch (_) { end(); return; }
    // The server closes the stream after its last frame; a dropped connection reads the job again too
    // (EventSource would reconnect and replay the run otherwise), and a run still going is followed again
    // after a back-off (followAgain), never in a tight loop.
    if (handle.source) handle.source.addEventListener("error", () => end());
    S.following = handle;
    render();   // "Dana is working on it…"
  }

  // =====================================================================================================
  // the snackbar
  // =====================================================================================================

  let toastTimer = null;
  let toastUndo = null;
  function toast(text, undoId) {
    const el = $("jb-toast");
    toastUndo = undoId || null;
    el.innerHTML = `<span dir="auto">${esc(text)}</span>` + (undoId ? `<button type="button" data-toast-undo>Undo</button>` : "");
    el.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add("hidden"), undoId ? 8000 : 4000);
  }

  async function undo(undoId, after) {
    $("jb-toast").classList.add("hidden");
    const r = await A.json("POST", `/api/undo/${encodeURIComponent(undoId)}`);
    toast(r.status === 200 ? ((r.body && r.body.message) || "Undone") : r.status === 404 ? "Too late to undo that" : C.errorText(r.status, r.body, "Couldn't undo that."));
    if (after) after();
    if (S.jobId !== null) loadJob(S.jobId, { quiet: true });
    loadList();
  }

  // =====================================================================================================
  // drawing
  // =====================================================================================================

  const chipHtml = (chip) => (chip ? `<span class="dn-status" data-tone="${esc(chip.tone)}">${esc(chip.label)}</span>` : "");

  function render() {
    if (!root) return;
    if (S.jobId === null) renderList(); else renderJob();
    A.icons();
    if (S.focusTell) {
      S.focusTell = false;
      $("jb-tell-text")?.focus({ preventScroll: true });
    }
  }

  function skeleton(rows) {
    return `<div class="jb-skel" aria-hidden="true">${Array.from({ length: rows }, () => `<div class="jb-skel-row dn-shimmer"></div>`).join("")}</div><p class="nav-sr-only" role="status">Loading</p>`;
  }

  // ---------- the list ----------

  function rowHtml(r) {
    return `<button type="button" class="dn-item jb-row" data-job="${esc(r.id)}">
        <span class="dn-item-text">
          <span class="dn-item-title" dir="auto">${esc(r.title)}</span>
          ${r.line ? `<span class="dn-item-sub" dir="auto">${esc(r.line)}</span>` : ""}
        </span>
        <span class="dn-item-trail">${r.closed ? (r.when ? `<span class="jb-when">${esc(r.when)}</span>` : "") : chipHtml(r.chip)}</span>
      </button>`;
  }

  function newBoxHtml() {
    return `<form class="jb-new" id="jb-new" autocomplete="off">
        <label class="form-label" for="jb-new-text">What should Dana take care of?</label>
        <textarea class="dn-input jb-new-text" id="jb-new-text" rows="3" dir="auto" maxlength="4000"
          placeholder="Get the dishwasher fixed. Noam the technician needs the model number."></textarea>
        <div class="jb-new-row">
          <label class="jb-due"><span class="form-label">By when</span>
            <input type="date" class="dn-input jb-due-input" id="jb-new-due"></label>
          <div class="jb-new-acts">
            <button type="button" class="btn-text" data-new-cancel>Cancel</button>
            <button type="submit" class="btn-primary" id="jb-new-go"${S.creating ? " disabled" : ""}>Start job</button>
          </div>
        </div>
        <p class="jb-err" id="jb-new-err" role="alert" hidden></p>
      </form>`;
  }

  /** The tasks the user said no to, and the pause after three noes: both can be taken back. */
  function offersHtml() {
    const o = C.offersView(S.list);
    if (!o) return "";
    const row = (title, attr, label) => `<div class="dn-item"><span class="dn-item-text"><span class="dn-item-title" dir="auto">${esc(title)}</span></span>`
      + `<span class="dn-item-trail"><button type="button" class="btn-text" ${attr}>${esc(label)}</button></span></div>`;
    return `<section class="dn-section" aria-labelledby="jb-offers-h"><div class="dn-section-head"><h2 class="dn-section-title" id="jb-offers-h">${esc(o.title)}</h2></div>`
      + `<div class="dn-group jb-list">${o.resume ? row(o.note, "data-offers-resume", "Offer again") : ""}`
      + `${o.declined.map((d) => row(d.title, `data-offer-again="${esc(d.id)}"`, "Offer it again")).join("")}</div></section>`;
  }

  async function changeOffers(body, said) {
    const r = await A.json("POST", "/api/jobs/offers", body);
    if (ok(r) && r.body && r.body.offers) { S.list = { ...S.list, offers: r.body.offers }; render(); toast(said); }
    else toast(C.errorText(r.status, r.body, "Couldn't change it."));
  }

  function renderList() {
    const v = S.list ? C.listView(S.list) : null;
    $("jb-top").className = "top-bar jb-top";
    $("jb-top").innerHTML = `<div class="top-bar-title-group"><h1 class="top-bar-title">Jobs</h1>
        <span class="top-bar-subtitle" aria-live="polite">${esc(v ? C.summary(v.counts) : "")}</span></div>
        <div class="top-bar-actions"></div>`;
    const col = $("jb-col");
    if (!v) {
      col.innerHTML = S.listError
        ? `<div class="dn-empty"><p>${esc(S.listError)}</p><button type="button" class="btn-secondary" data-retry>Try again</button></div>`
        : skeleton(4);
      return;
    }
    const newBtn = S.composing ? "" : `<button type="button" class="btn-primary jb-new-btn" data-new>${icon("plus")}New job</button>`;
    let html = "";
    if (v.empty && !S.composing) {
      html = `<div class="dn-empty jb-empty"><p>Ask Dana to take care of something that takes a few days, like getting a repair done or a refund back.</p>${newBtn}</div>`;
    } else {
      html = S.composing ? newBoxHtml() : `<div class="jb-list-head">${newBtn}</div>`;
      if (v.active.length) {
        html += `<section class="dn-section" aria-labelledby="jb-active-h"><div class="dn-section-head"><h2 class="dn-section-title" id="jb-active-h">Active</h2>`
          + `<span class="dn-section-meta">${v.active.length}</span></div>`
          + `<div class="dn-group jb-list">${v.active.map(rowHtml).join("")}</div></section>`;
      }
      if (v.closed.length) {
        html += `<section class="dn-section" aria-labelledby="jb-closed-h"><div class="dn-section-head"><h2 class="dn-section-title" id="jb-closed-h">Closed</h2></div>`
          + `<div class="dn-group jb-list jb-closed">${v.closed.map(rowHtml).join("")}</div></section>`;
      }
    }
    html += offersHtml();
    const hadDraft = $("jb-new-text") ? { text: $("jb-new-text").value, due: $("jb-new-due").value } : null;
    col.innerHTML = html;
    if (hadDraft && $("jb-new-text")) { $("jb-new-text").value = hadDraft.text; $("jb-new-due").value = hadDraft.due; }
  }

  // ---------- a job ----------

  function errLine(at) {
    return S.error && S.errorAt === at ? `<p class="jb-err" role="alert">${esc(S.error)}</p>` : "";
  }

  function approvalHtml(card) {
    const busy = S.busy === "answer";
    const facts = card.facts.length
      ? `<dl class="dn-approval-facts">${card.facts.map(([k, val]) => `<dt>${esc(k)}</dt><dd>${String(val).split(" · ").map((p) => `<bdi>${esc(p)}</bdi>`).join(" · ")}</dd>`).join("")}</dl>` : "";
    return `<article class="dn-approval jb-approval" role="group" aria-labelledby="jb-ap-q">
        <span class="dn-approval-icon" aria-hidden="true">${icon(card.icon)}</span>
        <div class="dn-approval-body"><h3 class="dn-approval-q" id="jb-ap-q" dir="auto">${esc(card.question)}</h3>
          <p class="dn-approval-why">${esc(card.why)}</p></div>
        ${card.body ? `<div class="dn-approval-quote-wrap">${card.bodyLabel ? `<span class="dn-approval-label">${esc(card.bodyLabel)}</span>` : ""}<blockquote class="dn-approval-quote" dir="auto">${esc(card.body)}</blockquote></div>` : ""}
        ${facts}${errLine("needs").replace("jb-err", "jb-err dn-approval-err")}
        <div class="dn-approval-acts">
          <button type="button" class="btn-primary" data-answer="approve"${busy ? " disabled" : ""}>${esc(card.yes)}</button>
          <button type="button" class="btn-text" data-answer="deny"${busy ? " disabled" : ""}>${esc(card.no)}</button>
        </div></article>`;
  }

  function selectionHtml(n) {
    const type = n.multiple ? "checkbox" : "radio";
    const busy = S.busy === "answer";
    return `<div class="jb-ask jb-choice">
        <p class="jb-ask-q" dir="auto">${esc(n.question)}</p>
        <div class="dn-group jb-options" role="${n.multiple ? "group" : "radiogroup"}" aria-label="${esc(n.question)}">
          ${n.options.map((o, i) => `<label class="dn-item jb-option"><input type="${type}" name="jb-opt" value="${i}"${S.selection.includes(i) ? " checked" : ""}><span class="dn-item-text"><span class="dn-item-title" dir="auto">${esc(o)}</span></span></label>`).join("")}
        </div>
        ${errLine("needs")}
        <div class="jb-ask-acts"><button type="button" class="btn-primary" data-choose${busy || !S.selection.length ? " disabled" : ""}>Choose</button></div>
      </div>`;
  }

  function needsHtml(v) {
    const n = v.needs;
    if (!n) return "";
    const body = n.kind === "approval" ? approvalHtml(n.card)
      : n.kind === "selection" ? selectionHtml(n)
      : `<div class="jb-ask"><p class="jb-ask-q" dir="auto">${esc(n.question)}</p></div>`;
    return `<section class="dn-section jb-needs" aria-labelledby="jb-needs-h"><div class="dn-section-head"><h2 class="dn-section-title" id="jb-needs-h">Needs you</h2></div>${body}</section>`;
  }

  function nextHtml(v) {
    if (!v.next.length) return "";
    const rows = v.next.map((l) => {
      if (l.kind === "wait") {
        return `<div class="dn-item jb-line">
            <span class="dn-item-lead" aria-hidden="true">${icon("hourglass")}</span>
            <span class="dn-item-text"><span class="dn-item-title">Waiting for <bdi>${esc(l.condition)}</bdi>${l.until ? ` · until ${esc(l.until)}` : ""}</span></span>
            <span class="dn-item-trail"><button type="button" class="dn-overflow" data-wait="${esc(l.id)}" aria-haspopup="menu" aria-expanded="false" aria-label="More for this wait" title="More">${icon("more-horizontal")}</button></span>
          </div>`;
      }
      const lead = l.kind === "check" ? "calendar-clock" : "arrow-right";
      return `<div class="dn-item jb-line">
          <span class="dn-item-lead" aria-hidden="true">${icon(lead)}</span>
          <span class="dn-item-text"><span class="dn-item-title" dir="auto">${esc(l.text)}</span>${l.when ? `<span class="dn-item-sub">${esc(l.when)}</span>` : ""}</span>
        </div>`;
    }).join("");
    return `<section class="dn-section" aria-labelledby="jb-next-h"><div class="dn-section-head"><h2 class="dn-section-title" id="jb-next-h">Next</h2></div>
      <div class="dn-group">${rows}</div>${errLine("next")}</section>`;
  }

  function tellHtml(v) {
    if (v.closed) return "";
    const busy = S.busy === "tell";
    return `<section class="dn-section jb-tell-sec" aria-labelledby="jb-tell-h"><div class="dn-section-head"><h2 class="dn-section-title" id="jb-tell-h">Tell Dana about this job</h2></div>
      <form class="jb-tell" id="jb-tell" autocomplete="off">
        <textarea class="jb-tell-text" id="jb-tell-text" rows="1" dir="auto" maxlength="4000" aria-labelledby="jb-tell-h"${busy ? " disabled" : ""}></textarea>
        <button type="submit" class="jb-send" id="jb-tell-go" title="Send" aria-label="Send"${busy ? " disabled" : ""}>${icon("send")}</button>
      </form>
      ${errLine("tell")}</section>`;
  }

  function timelineHtml(v) {
    if (!v.timeline.length) return "";
    const rows = v.timeline.map((s) => {
      const meta = [s.when, s.outcome].filter(Boolean).map((m, i) => `<bdi${i === 1 ? ` class="jb-outcome" data-tone="${esc(s.tone)}"` : ""}>${esc(m)}</bdi>`).join(" · ");
      const text = s.reply
        ? `<p class="jb-step-reply" dir="auto">${esc(s.text)}</p>`
        : `<span class="dn-item-title jb-step-title" dir="auto">${esc(s.text)}</span>`;
      return `<div class="dn-item jb-step" data-kind="${esc(s.kind)}" data-tone="${esc(s.tone)}">
          <span class="dn-item-lead jb-step-lead" aria-hidden="true">${icon(s.icon)}</span>
          <span class="dn-item-text">${text}
            ${s.detail ? `<span class="jb-step-detail" dir="auto">${esc(s.detail)}</span>` : ""}
            <span class="dn-item-sub">${meta}</span></span>
          ${s.undoId ? `<span class="dn-item-trail"><button type="button" class="dn-pill small" data-undo="${esc(s.undoId)}">Undo</button></span>` : ""}
        </div>`;
    }).join("");
    return `<section class="dn-section" aria-labelledby="jb-tl-h"><div class="dn-section-head"><h2 class="dn-section-title" id="jb-tl-h">${esc(v.timelineTitle)}</h2></div>
      <div class="dn-group jb-timeline">${rows}</div>${errLine("timeline")}</section>`;
  }

  function footerHtml(v) {
    if (S.confirmDelete) {
      return `<div class="jb-footer jb-confirm" role="group" aria-label="Delete this job">
          <p class="jb-confirm-q">Delete this job, its conversation and what it waits for?</p>
          <div class="jb-footer-acts"><button type="button" class="btn-text" data-delete-no>Cancel</button>
            <button type="button" class="btn-primary danger" data-delete-yes${S.busy ? " disabled" : ""}>Delete</button></div></div>`;
    }
    const btn = (a, i) => `<button type="button" class="${i === 0 ? "btn-tonal" : a.danger ? "btn-text jb-danger" : "btn-text"}" data-act="${esc(a.id)}"${S.busy ? " disabled" : ""}>${esc(a.label)}</button>`;
    return `<div class="jb-footer"><div class="jb-footer-acts">${v.actions.map(btn).join("")}</div>${errLine("footer")}</div>`;
  }

  function renderJob() {
    const top = $("jb-top");
    top.className = "top-bar page-header jb-top";
    const v = S.job ? C.jobView(S.job) : null;
    top.innerHTML = `<button type="button" class="icon-btn dn-back" data-back-list title="Back to Jobs" aria-label="Back to Jobs">${icon("arrow-left")}</button>
      <div class="top-bar-title-group"><h1 class="top-bar-title jb-title" dir="auto">${esc(v ? v.title : "")}</h1></div>
      <div class="top-bar-actions"></div>`;
    const col = $("jb-col");
    if (!v) {
      col.innerHTML = S.jobError
        ? `<div class="dn-empty"><p>${esc(S.jobError)}</p><button type="button" class="btn-secondary" data-back-list>All jobs</button></div>`
        : skeleton(3);
      return;
    }
    const meta = [chipHtml(v.chip), v.closed && v.closedLabel ? `<span class="jb-meta-text">${esc(v.closedLabel)}</span>` : "",
                  !v.closed && v.due ? `<span class="jb-meta-text">By ${esc(v.due)}</span>` : ""].filter(Boolean).join("");
    const lead = v.closed ? (v.outcome || v.state) : v.state;
    const keep = $("jb-tell-text") ? $("jb-tell-text").value : "";
    col.innerHTML = `<div class="jb-head">
        ${meta ? `<div class="jb-meta">${meta}</div>` : ""}
        ${lead ? `<p class="jb-state" dir="auto">${esc(lead)}</p>` : ""}
        ${!v.closed && (v.running || S.following) ? `<p class="jb-working" role="status"><span class="jb-spin" aria-hidden="true"></span>Dana is working on it…</p>` : ""}
      </div>`
      + needsHtml(v) + tellHtml(v) + nextHtml(v) + timelineHtml(v) + footerHtml(v);
    if (keep && $("jb-tell-text")) $("jb-tell-text").value = keep;
    fitTell();
  }

  function fitTell() {
    const t = $("jb-tell-text");
    if (!t) return;
    t.style.height = "auto";
    t.style.height = `${Math.min(t.scrollHeight, 200)}px`;
  }

  // =====================================================================================================
  // acting
  // =====================================================================================================

  function fail(at, r, fallback) {
    S.error = C.errorText(r.status, r.body, fallback);
    S.errorAt = at;
  }
  const clearError = () => { S.error = ""; S.errorAt = ""; };

  async function create() {
    const body = C.createBody($("jb-new-text").value, $("jb-new-due").value);
    const err = $("jb-new-err");
    if (!body) { $("jb-new-text").focus(); return; }
    S.creating = true;
    $("jb-new-go").disabled = true;
    const r = await A.json("POST", "/api/jobs", body);
    S.creating = false;
    if (ok(r) && r.body && r.body.job) {
      S.composing = false;
      loadList();
      openJob(String(r.body.job.id), r.body.job);
      return;
    }
    err.textContent = C.errorText(r.status, r.body, "Couldn't start the job.");
    err.hidden = false;
    $("jb-new-go").disabled = false;
  }

  async function tell() {
    const box = $("jb-tell-text");
    const text = (box.value || "").trim();
    if (!text || S.busy) return;
    S.busy = "tell";
    clearError();
    render();
    const r = await A.json("POST", `/api/jobs/${encodeURIComponent(S.jobId)}/tell`, { text });
    S.busy = "";
    if (ok(r) && r.body) {
      took(r.body.job);
      if ($("jb-tell-text")) $("jb-tell-text").value = "";
      render();
      if ($("jb-tell-text")) $("jb-tell-text").value = "";
      if (r.body.run_id) follow(r.body.run_id); else loadJob(S.jobId, { quiet: true });
      return;
    }
    fail("tell", r, "Couldn't tell Dana.");
    render();
    if ($("jb-tell-text")) $("jb-tell-text").value = text;
  }

  async function answer(action) {
    const v = C.jobView(S.job);
    const selected = S.selection.slice().sort((a, b) => a - b);
    const body = C.answerBody(v.needs, action, v.needs && v.needs.kind === "selection" ? selected.map((i) => v.needs.options[i]) : []);
    if (!body || S.busy) return;
    S.busy = "answer";
    clearError();
    render();
    const r = await A.json("POST", `/api/jobs/${encodeURIComponent(S.jobId)}/answer`, body);
    S.busy = "";
    if (ok(r) && r.body) {
      S.selection = [];
      took(r.body.job);
      render();
      if (r.body.run_id) follow(r.body.run_id); else loadJob(S.jobId, { quiet: true });
      loadList();
      return;
    }
    fail("needs", r, "Couldn't send your answer.");
    if (r.status === 409) loadJob(S.jobId, { quiet: true }); else render();
  }

  async function act(id) {
    const v = C.jobView(S.job);
    if (id === "conversation") { A.openSession(v.sessionId); return; }
    if (id === "edit") { editDialog(); return; }
    if (id === "delete") { S.confirmDelete = true; render(); root.querySelector("[data-delete-no]")?.focus(); return; }
    if (S.busy) return;
    S.busy = `act:${id}`;
    clearError();
    render();
    const r = await A.json("POST", `/api/jobs/${encodeURIComponent(S.jobId)}/act`, { action: id });
    S.busy = "";
    if (ok(r) && r.body) {
      took(r.body.job);
      render();
      toast(C.ACT_RECEIPTS[id] || "Done", r.body.undo_id || null);
      if (id === "check_now") follow(null);
      loadList();
      return;
    }
    fail("footer", r, "That didn't work.");
    render();
  }

  async function remove() {
    S.busy = "delete";
    render();
    const r = await A.json("DELETE", `/api/jobs/${encodeURIComponent(S.jobId)}`);
    S.busy = "";
    S.confirmDelete = false;
    if (ok(r)) {
      toast("Deleted the job");
      showList();
      return;
    }
    fail("footer", r, "Couldn't delete the job.");
    render();
  }

  async function cancelWait(waitId) {
    const r = await A.json("DELETE", `/api/jobs/${encodeURIComponent(S.jobId)}/waits/${encodeURIComponent(waitId)}`);
    if (ok(r)) {
      if (r.body && r.body.job) took(r.body.job); else await loadJob(S.jobId, { quiet: true });
      clearError();
      render();
      toast("Stopped waiting for that");
      return;
    }
    fail("next", r, "Couldn't stop waiting for that.");
    render();
  }

  function waitMenu(btn) {
    const w = ((S.job && S.job.waits) || []).find((x) => String(x.id) === btn.dataset.wait);
    if (!w) return;
    const items = [];
    // A wait is a watch of the watches add-on (which jobs needs): its `open` path ("/watching/41", the phone's
    // route) names the watch; the web opens it on the Watching page.
    const m = /^\/([a-z][a-z0-9_-]*)\/([A-Za-z0-9_-]+)$/.exec(String(w.open || ""));
    if (m) {
      items.push({ label: "Open the watch", icon: "radar", onSelect: async () => {
        const opened = (await A.open(m[1], m[2])) || (await A.open("watches", m[2]));
        if (!opened) toast("That opens in the phone app");
      } });
    }
    items.push({ label: "Stop waiting for this", icon: "x", danger: true, onSelect: () => cancelWait(String(w.id)) });
    A.menu(btn, items, { label: "This wait" });
  }

  /** Edit: a dialog with the title, the goal and the due date; Save sends only what changed. */
  function editDialog() {
    const j = S.job;
    if (!j) return;
    const opener = root.querySelector('[data-act="edit"]');
    const overlay = document.createElement("div");
    overlay.className = "modal-overlay open jb-edit";
    overlay.innerHTML = `<div class="modal-sheet" role="dialog" aria-modal="true" aria-labelledby="jb-edit-h">
        <div class="modal-header"><h2 class="modal-title" id="jb-edit-h">Edit the job</h2></div>
        <form class="modal-body jb-edit-form" id="jb-edit-form" autocomplete="off">
          <div class="form-group"><label class="form-label" for="jb-edit-title">Title</label>
            <input type="text" class="dn-input" id="jb-edit-title" maxlength="60" dir="auto" required></div>
          <div class="form-group"><label class="form-label" for="jb-edit-goal">Goal</label>
            <textarea class="dn-input" id="jb-edit-goal" rows="5" maxlength="4000" dir="auto"></textarea></div>
          <div class="form-group"><label class="form-label" for="jb-edit-due">By when</label>
            <input type="date" class="dn-input" id="jb-edit-due"></div>
          <p class="jb-err" id="jb-edit-err" role="alert" hidden></p>
        </form>
        <div class="modal-footer"><button type="button" class="btn-text" data-edit="cancel">Cancel</button>
          <button type="submit" form="jb-edit-form" class="btn-primary" data-edit="save">Save</button></div></div>`;
    document.body.appendChild(overlay);
    const q = (s) => overlay.querySelector(s);
    q("#jb-edit-title").value = j.title || "";
    q("#jb-edit-goal").value = j.goal || "";
    q("#jb-edit-due").value = String(j.due || "").slice(0, 10);
    const close = () => { overlay.remove(); document.removeEventListener("keydown", onKey, true); opener?.focus?.(); };
    const onKey = (e) => { if (e.key === "Escape") { e.preventDefault(); close(); } };
    document.addEventListener("keydown", onKey, true);
    q("#jb-edit-title").focus();
    overlay.addEventListener("click", (e) => {
      if (e.target === overlay || e.target.closest('[data-edit="cancel"]')) close();
    });
    q("#jb-edit-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const body = C.patchBody(j, { title: q("#jb-edit-title").value, goal: q("#jb-edit-goal").value, due: q("#jb-edit-due").value });
      if (!body) { close(); return; }
      overlay.querySelectorAll("button").forEach((b) => { b.disabled = true; });
      const r = await A.json("PATCH", `/api/jobs/${encodeURIComponent(j.id)}`, body);
      if (ok(r) && r.body && r.body.job) {
        took(r.body.job);
        close();
        render();
        toast("Saved");
        loadList();
        return;
      }
      overlay.querySelectorAll("button").forEach((b) => { b.disabled = false; });
      const err = q("#jb-edit-err");
      err.textContent = C.errorText(r.status, r.body, "Couldn't save the job.");
      err.hidden = false;
    });
  }

  // =====================================================================================================
  // navigating
  // =====================================================================================================

  function showList() {
    stopFollowing();
    S.jobId = null;
    S.job = null;
    S.jobError = "";
    S.confirmDelete = false;
    clearError();
    render();
    loadList();
    $("jb-body").scrollTop = 0;
  }

  /** Opens job `id` (`fresh`: opened anew, from a link, Now's "Answer" or a push: even the job on screen starts
   *  over, its question's box focused). */
  function openJob(id, known, { fresh = false } = {}) {
    stopFollowing();
    const same = S.jobId === id && !fresh;
    S.jobId = id;
    S.followFails = 0;
    if (!same) {
      S.job = known && String(known.id) === id ? known : null;
      S.jobError = "";
      S.confirmDelete = false;
      S.selection = [];
      S.busy = "";
      clearError();
      $("jb-body").scrollTop = 0;
    }
    render();
    loadJob(id).then(() => {
      // Dana's question with the box below it focused (docs/jobs.md, "A job").
      const v = S.job && C.jobView(S.job);
      if (v && v.needs && v.needs.kind === "ask" && !same) { S.focusTell = true; render(); }
    });
  }

  function wire() {
    root.addEventListener("click", (ev) => {
      const t = ev.target;
      if (t.closest("[data-retry]")) { S.listError = ""; render(); loadList(); return; }
      if (t.closest("[data-back-list]")) { showList(); return; }
      if (t.closest("[data-new]")) { S.composing = true; render(); $("jb-new-text")?.focus(); return; }
      if (t.closest("[data-new-cancel]")) { S.composing = false; render(); root.querySelector("[data-new]")?.focus(); return; }
      if (t.closest("[data-offers-resume]")) { changeOffers({ resume: true }, "Dana may offer tasks again"); return; }
      const again = t.closest("[data-offer-again]");
      if (again) { changeOffers({ again: again.dataset.offerAgain }, "Dana may offer it again"); return; }
      const row = t.closest("[data-job]");
      if (row) { openJob(row.dataset.job); return; }
      const ans = t.closest("[data-answer]");
      if (ans && !ans.disabled) { answer(ans.dataset.answer); return; }
      if (t.closest("[data-choose]")) { answer("select"); return; }
      const a = t.closest("[data-act]");
      if (a && !a.disabled) { act(a.dataset.act); return; }
      if (t.closest("[data-delete-no]")) { S.confirmDelete = false; render(); root.querySelector('[data-act="delete"]')?.focus(); return; }
      if (t.closest("[data-delete-yes]")) { remove(); return; }
      const u = t.closest("[data-undo]");
      if (u && !u.disabled) { u.disabled = true; undo(u.dataset.undo); return; }
      const w = t.closest("[data-wait]");
      if (w) { waitMenu(w); return; }
      if (t.closest("[data-toast-undo]") && toastUndo) { undo(toastUndo); }
    });
    root.addEventListener("change", (ev) => {
      const t = ev.target;
      if (t.name !== "jb-opt") return;
      const picked = [...root.querySelectorAll('input[name="jb-opt"]')].filter((i) => i.checked).map((i) => Number(i.value));
      S.selection = picked;
      const go = root.querySelector("[data-choose]");
      if (go) go.disabled = !picked.length || S.busy === "answer";
    });
    root.addEventListener("input", (ev) => { if (ev.target.id === "jb-tell-text") fitTell(); });
    root.addEventListener("submit", (ev) => {
      if (ev.target.id === "jb-new") { ev.preventDefault(); create(); }
      if (ev.target.id === "jb-tell") { ev.preventDefault(); tell(); }
    });
    root.addEventListener("keydown", (ev) => {
      // Enter sends a tell (Shift+Enter: a new line); Ctrl/Cmd+Enter starts a new job.
      if (ev.target.id === "jb-tell-text" && ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); tell(); }
      if (ev.target.id === "jb-new-text" && ev.key === "Enter" && (ev.ctrlKey || ev.metaKey)) { ev.preventDefault(); create(); }
      if (ev.key === "Escape" && S.composing && ev.target.closest && ev.target.closest("#jb-new")) { S.composing = false; render(); }
    });
  }

  Dana.panel({
    scripts: ["jobs-core.js"],
    opens: ["job"],
    start(api) { A = api; C = window.DanaJobsCore; },
    mount(el, api, arg) {
      if (!root) { root = el; el.classList.add("jb-page"); el.innerHTML = TEMPLATE; wire(); }
      const id = C.idOf(arg);
      if (id) openJob(id, null, { fresh: true });
      else showList();
    },
    // Leaving the page forgets the job on screen: opening it again (Now's "Answer", a push) starts over.
    unmount() { stopFollowing(); S.jobId = null; S.job = null; S.confirmDelete = false; },
  });
})();
