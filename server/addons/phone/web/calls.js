/* Calls — the phone addon's second page (Dana.panel, static/dana.js): call recordings as a list and a detail
 * (docs/calls.md, "The page"). Opened with a call's id (api.open("calls", id): a Now card, a person's timeline,
 * the Usage screen) it shows that call.
 *
 * The list: day sections ("Today", "Yesterday", "Thu 3 Dec") of joined rows (the person's initials on their
 * hue, the name, one line of gist, the time). The detail: a page header with the person (the back arrow on a
 * phone), the title, Ask Dana (a chat about this call) and Copy for AI (the call as Markdown), the player, the
 * summary (its first lines; the rest and the key facts open), Suggestions, Tasks from the call, and the
 * conversation as a chat: the user at the end, the other side at the start.
 *
 *   GET  /api/calls · GET /api/calls/{id} · GET /api/calls/{id}/audio · DELETE /api/calls/{id}
 *   POST /api/calls/upload (form: audio, caller, receiver, instructions)
 *   POST /api/calls/{id}/reanalyze {instructions} · POST /api/chat/context {kind: "call", id}
 *   POST /api/suggestions/{id}/accept|dismiss|restore · PUT /api/suggestions/{id} · POST /api/undo/{id}
 *
 * The pure part is calls-core.js (DanaCallsCore; tests/test_web_calls.mjs).
 */
(() => {
  "use strict";
  let A = null;
  let C = null;
  let root = null;
  const S = { calls: [], selected: null, detail: null, playing: null, q: "", summaryOpen: null };
  const audio = new Audio();
  let toastTimer = null;
  let pollTimer = null;
  const $ = (id) => root.querySelector(`#${id}`);
  const esc = (s) => A.esc(s);
  const wide = () => window.innerWidth > 900;

  const TEMPLATE = `
    <header class="top-bar">
      <h1 class="top-bar-title">Calls</h1>
      <div class="top-bar-actions">
        <button class="btn-tonal" data-open="call-upload-modal"><i data-lucide="upload"></i><span>Upload</span></button>
      </div>
    </header>
    <div class="ibx calls" id="calls-root">
      <div class="ibx-list-pane">
        <div class="ibx-toolbar">
          <label class="ibx-search"><i data-lucide="search"></i>
            <input type="search" id="calls-search-input" placeholder="Search people and summaries" aria-label="Search calls" autocomplete="off" dir="auto"></label>
        </div>
        <div class="ibx-scroll" id="calls-master-list"></div>
      </div>
      <div class="ibx-detail-pane" id="calls-detail-pane"></div>
    </div>
    <div class="ibx-toast hidden" id="calls-toast" role="status" aria-live="polite"></div>

    <div class="modal-overlay" id="call-upload-modal">
      <div class="modal-sheet" role="dialog" aria-modal="true" aria-labelledby="call-upload-title">
        <div class="modal-header"><h3 class="modal-title" id="call-upload-title">Upload a recording</h3><button class="icon-btn" data-close="call-upload-modal" title="Close"><i data-lucide="x"></i></button></div>
        <form id="call-upload-form" class="modal-body">
          <p class="dn-support">Dana transcribes it, writes a summary and suggests what to do next.</p>
          <div class="form-group"><label class="form-label" for="call-file">Audio file</label><input type="file" class="form-control" id="call-file" accept="audio/*" required></div>
          <div class="calls-two">
            <div class="form-group"><label class="form-label" for="call-caller">Caller</label><input type="text" class="form-control" id="call-caller" placeholder="Name or number"></div>
            <div class="form-group"><label class="form-label" for="call-receiver">Receiver</label><input type="text" class="form-control" id="call-receiver" placeholder="Me"></div>
          </div>
          <div class="form-group"><label class="form-label" for="call-instructions">Instructions (optional)</label>
            <textarea class="form-control" id="call-instructions" rows="2" placeholder="Focus on action items, keep it short…"></textarea></div>
        </form>
        <div class="modal-footer"><button class="btn-text" data-close="call-upload-modal">Cancel</button><button class="btn-primary" id="btn-call-upload-submit">Upload</button></div>
      </div>
    </div>

    <div class="modal-overlay" id="call-reanalyze-modal">
      <div class="modal-sheet" role="dialog" aria-modal="true" aria-labelledby="call-reanalyze-title">
        <div class="modal-header"><h3 class="modal-title" id="call-reanalyze-title">Write the summary again</h3><button class="icon-btn" data-close="call-reanalyze-modal" title="Close"><i data-lucide="x"></i></button></div>
        <div class="modal-body">
          <p class="dn-support" id="reanalyze-call-label"></p>
          <div class="form-group"><label class="form-label" for="reanalyze-instructions">Instructions (optional)</label>
            <textarea class="form-control" id="reanalyze-instructions" rows="3" placeholder="Focus on dates and prices…"></textarea></div>
        </div>
        <div class="modal-footer"><button class="btn-text" data-close="call-reanalyze-modal">Cancel</button><button class="btn-primary" id="btn-reanalyze-submit">Write again</button></div>
      </div>
    </div>`;

  // ---------- data ----------
  async function load() {
    const r = await A.json("GET", "/api/calls?transcripts=0");
    if (r.status === 200 && Array.isArray(r.body)) S.calls = r.body;
    else if (!S.calls.length) { renderListError(r); return; }
    if (!S.selected && wide() && S.calls.length) S.selected = S.calls[0].id;
    renderList();
    if (S.selected) await loadDetail(S.selected); else renderDetail();
  }

  async function loadDetail(id) {
    S.selected = id;
    if (!S.detail || S.detail.id !== id) $("calls-detail-pane").innerHTML = `<div class="calls-detail"><div class="calls-skel dn-shimmer"></div></div>`;
    const r = await A.json("GET", `/api/calls/${encodeURIComponent(id)}`);
    if (S.selected !== id) return;
    S.detail = r.status === 200 ? r.body : { id, missing: true, error: (r.body && r.body.error) || "Couldn't load this call" };
    renderDetail();
    clearTimeout(pollTimer);   // the summary and the names arrive by themselves
    if (S.detail.status === "processing") pollTimer = setTimeout(async () => {
      if (S.selected !== id || !A.visible()) return;
      await loadDetail(id);
      if (S.detail && S.detail.id === id && S.detail.status !== "processing") refreshListQuietly();
    }, 3000);
  }

  // ---------- list ----------
  function avatar(contact, cls = "") {
    const hue = C.avatarColor(contact);
    return `<span class="dn-item-lead round calls-avatar ${cls}" style="background:var(--${hue}-tint);color:var(--${hue}-text)" aria-hidden="true">${esc(C.initials(contact))}</span>`;
  }

  function renderListError(r) {
    $("calls-master-list").innerHTML = `<div class="dn-empty calls-pad">Couldn't load the calls${r && r.status ? ` (HTTP ${r.status})` : ""}.
      <button class="btn-tonal" data-reload>Try again</button></div>`;
  }

  function renderList() {
    const list = $("calls-master-list");
    const shown = C.filterCalls(S.calls, S.q);
    if (!S.calls.length) {
      list.innerHTML = `<div class="dn-empty calls-pad">Calls recorded on your phone show up here, each with a summary and what to do next.
        <button class="btn-tonal" data-open="call-upload-modal"><i data-lucide="upload"></i><span>Upload a recording</span></button></div>`;
      A.icons();
      return;
    }
    if (!shown.length) { list.innerHTML = `<div class="dn-empty calls-pad">No call mentions “${A.bdi(S.q)}”.</div>`; return; }
    list.innerHTML = `<div class="calls-days">${C.groupByDay(shown).map((g) => `
      <section class="dn-section" aria-label="${esc(g.label)}">
        <div class="dn-section-head"><h2 class="dn-section-title">${esc(g.label)}</h2></div>
        <div class="dn-group" role="list">${g.calls.map(rowHtml).join("")}</div>
      </section>`).join("")}</div>`;
    A.icons();
  }

  function rowHtml(c) {
    const contact = C.contactOf(c);
    const g = C.gist(c);
    const sel = c.id === S.selected;
    const pending = c.pending_suggestions > 0;
    return `<button class="dn-item dn-row calls-row ${sel ? "selected" : ""}" role="listitem" data-id="${esc(c.id)}" ${sel ? 'aria-current="true"' : ""}>
        ${avatar(contact)}
        <span class="dn-item-text"><span class="dn-item-title" dir="auto">${esc(contact)}</span>
          <span class="dn-item-sub ${g.tone === "error" ? "calls-error" : ""}" dir="auto">${esc(g.text)}</span></span>
        <span class="dn-item-trail">${pending ? `<span class="calls-pending" title="${c.pending_suggestions} suggestion${c.pending_suggestions === 1 ? "" : "s"} waiting"><span class="calls-dot"></span>${c.pending_suggestions}</span>` : ""}
          <span class="tabular">${esc(C.timeOf(c.call_timestamp))}</span></span>
      </button>`;
  }

  // ---------- detail ----------
  function renderDetail() {
    const pane = $("calls-detail-pane");
    const call = S.detail && S.detail.id === S.selected ? S.detail : null;
    root.querySelector("#calls-root").classList.toggle("detail-open", Boolean(S.selected));
    root.querySelectorAll(".calls-row").forEach((r) => {
      const on = r.dataset.id === S.selected;
      r.classList.toggle("selected", on);
      if (on) r.setAttribute("aria-current", "true"); else r.removeAttribute("aria-current");
    });
    if (!S.selected || !call) {
      pane.innerHTML = S.selected ? pane.innerHTML : `<div class="dn-empty center">Pick a call to hear it and read what was said.</div>`;
      return;
    }
    if (call.missing) {
      pane.innerHTML = `<div class="calls-detail">${headHtml(null)}<div class="dn-empty">${esc(call.error)}</div></div>`;
      A.icons();
      return;
    }
    const contact = C.contactOf(call);
    const summaryHtml = call.summary
      ? (window.marked && window.DOMPurify ? window.DOMPurify.sanitize(window.marked.parse(call.summary)) : `<p>${esc(call.summary)}</p>`)
      : "";
    const facts = C.factTexts(call.key_facts, call.summary);
    const suggestions = call.suggestions || [];
    const tasks = call.tasks || [];
    const chat = C.chatOf(call.turns);
    const open = S.summaryOpen === call.id || !chat.length;
    const g = C.gist(call);
    pane.innerHTML = `<div class="calls-detail">
      ${headHtml(call)}
      <div class="calls-top">
        <div class="calls-who-title" dir="auto">${esc(call.title || "Phone call")}</div>
        <div class="calls-acts">
          <button class="btn-primary" data-ask-call><i data-lucide="message-circle"></i><span>Ask Dana</span></button>
          ${chat.length || call.summary ? `<button class="btn-tonal" data-copy-call title="The details, summary and every word, ready to paste into an AI chat"><i data-lucide="copy"></i><span>Copy for AI</span></button>` : ""}
        </div>
      </div>
      ${playerHtml(call)}
      ${call.status !== "ready" ? `<p class="dn-support ${g.tone === "error" ? "calls-error" : ""}" dir="auto">${esc(g.text)}</p>` : ""}
      ${call.security_alert ? `<div class="calls-alert" dir="auto"><i data-lucide="shield-alert"></i><span>${esc(typeof call.security_alert === "string" ? call.security_alert : call.security_alert.reason || "This call looks like a scam.")}</span></div>` : ""}
      ${summaryHtml ? `<section class="dn-section">
        <div class="dn-section-head"><h3 class="dn-section-title">Summary</h3></div>
        <div class="calls-panel"><div class="markdown-body calls-summary ${open ? "" : "is-short"}" id="calls-summary" dir="auto">${summaryHtml}</div>
          ${open && facts.length ? `<ul class="calls-facts">${facts.map((f) => `<li dir="auto">${esc(f)}</li>`).join("")}</ul>` : ""}
          ${chat.length ? `<button class="btn-text calls-more" data-summary-more aria-expanded="${open}" aria-controls="calls-summary">${open ? "Show less" : "Show all"}</button>` : ""}</div>
      </section>` : ""}
      ${suggestions.length ? `<section class="dn-section">
        <div class="dn-section-head"><h3 class="dn-section-title">Suggestions</h3>
          ${pendingCount(suggestions) ? `<span class="dn-section-meta warm">${pendingCount(suggestions)} waiting</span>` : ""}</div>
        <div class="dn-group">${suggestions.map(suggestionHtml).join("")}</div>
      </section>` : ""}
      ${tasks.length ? `<section class="dn-section">
        <div class="dn-section-head"><h3 class="dn-section-title">Reminders from this call</h3></div>
        <div class="dn-group">${tasks.map((t) => `<div class="dn-item"><span class="dn-item-lead"><i data-lucide="${t.completed || t.status === "done" ? "check-circle-2" : "circle"}"></i></span>
          <span class="dn-item-text"><span class="dn-item-title" dir="auto">${esc(t.title)}</span>${t.due_date ? `<span class="dn-item-sub">Due ${esc(t.due_date)}</span>` : ""}</span></div>`).join("")}</div>
      </section>` : ""}
      ${chat.length ? conversationHtml(call, chat) : ""}
    </div>`;
    // "Show all" only when there is more than what shows.
    const more = pane.querySelector("[data-summary-more]");
    const box = $("calls-summary");
    if (more && !open && box.scrollHeight <= box.clientHeight + 2) {
      box.classList.remove("is-short");
      if (!facts.length) more.remove();
    }
    A.icons();
    syncPlayer();
  }

  function conversationHtml(call, chat) {
    const names = C.isChat(call.turns);
    const offer = call.can_name_speakers && call.status === "ready" ? `<div class="calls-offer">
        <span>This call is from before Dana told the voices apart.</span>
        <button class="btn-tonal" data-name-speakers>Show who said what</button></div>` : "";
    return `<section class="dn-section">
        <div class="dn-section-head"><h3 class="dn-section-title">${names ? "Conversation" : "Transcript"}</h3></div>
        ${offer}
        ${names ? `<ol class="calls-chat">${chat.map((m) => `<li class="calls-msg ${m.side}">
          ${m.name ? `<span class="calls-speaker" ${m.hue ? `style="color:var(--${m.hue}-text)"` : ""} dir="auto">${esc(m.name)}</span>`
            : m.speaker ? `<span class="nav-sr-only">${esc(m.speaker)}:</span>` : ""}<p dir="auto">${esc(m.text)}</p></li>`).join("")}</ol>`
          : `<div class="calls-panel calls-words">${chat.map((m) => `<p dir="auto">${esc(m.text)}</p>`).join("")}</div>`}
      </section>`;
  }

  const pendingCount = (list) => list.filter((s) => s.status === "pending").length;

  function headHtml(call) {
    return `<div class="calls-head">
      <button class="icon-btn dn-back calls-back" data-back-list title="Back to calls" aria-label="Back to calls"><i data-lucide="arrow-left"></i></button>
      ${call ? avatar(C.contactOf(call)) : ""}
      <div class="calls-head-text"><h2 class="calls-head-title">${call ? A.bdi(C.contactOf(call)) : "Call"}</h2>
        ${call ? `<div class="dn-item-sub">${esc(C.metaLine(call))}</div>` : ""}</div>
      ${call ? `<button class="dn-overflow" data-call-menu title="More" aria-label="More for this call" aria-haspopup="menu" aria-expanded="false"><i data-lucide="more-horizontal"></i></button>` : ""}
    </div>`;
  }

  function playerHtml(call) {
    if (!call.audio_available) {
      return `<p class="dn-support calls-noaudio">${call.audio_deleted_at ? "The recording was removed after the retention period; the summary and transcript stay." : "No recording kept for this call."}</p>`;
    }
    const on = S.playing === call.id;
    return `<div class="calls-player">
      <button class="calls-play" data-play="${esc(call.id)}" title="${on ? "Pause" : "Play"}" aria-label="${on ? "Pause" : "Play"} the recording"><i data-lucide="${on ? "pause" : "play"}"></i></button>
      <input type="range" class="calls-seek" id="call-audio-seek" min="0" max="1000" value="0" aria-label="Position in the recording">
      <span class="calls-time tabular" id="call-audio-time">0:00 / ${esc(C.duration(call.duration_seconds))}</span>
    </div>`;
  }

  function suggestionHtml(s) {
    const r = C.suggestionRow(s);
    const trail = r.state === "pending"
      ? `<button class="dn-pill small" data-sugg-act="accept">${esc(r.action)}</button>
         <button class="dn-overflow" data-sugg-menu title="More" aria-label="More for ${esc(r.title)}" aria-haspopup="menu" aria-expanded="false"><i data-lucide="more-horizontal"></i></button>`
      : r.state === "dismissed" ? `<button class="btn-text" data-sugg-act="restore">Restore</button>`
      : `<span class="calls-done"><i data-lucide="check"></i>Added</span>`;
    return `<div class="dn-item calls-sugg ${r.state !== "pending" ? "is-" + r.state : ""}" data-sugg="${esc(s.id)}">
      <span class="dn-item-lead"><i data-lucide="${r.icon}"></i></span>
      <span class="dn-item-text"><span class="dn-item-title" dir="auto">${esc(r.title)}</span><span class="dn-item-sub">${esc(r.sub)}</span></span>
      <span class="dn-item-trail">${trail}</span></div>`;
  }

  // ---------- player ----------
  function togglePlay(id) {
    if (S.playing === id) { audio.pause(); S.playing = null; }
    else {
      audio.src = `/api/calls/${encodeURIComponent(id)}/audio`;
      audio.play().catch(() => { S.playing = null; renderDetail(); toast("Couldn't play the recording"); });
      S.playing = id;
    }
    renderDetail();
  }
  function syncPlayer() {
    const seek = $("call-audio-seek");
    const time = $("call-audio-time");
    const total = audio.duration && isFinite(audio.duration) ? audio.duration : (S.detail && S.detail.duration_seconds) || 0;
    const mine = S.playing && S.detail && S.playing === S.detail.id;
    if (seek) seek.value = mine && total ? String(Math.round((audio.currentTime / total) * 1000)) : "0";
    if (time) time.textContent = `${C.duration(mine ? audio.currentTime : 0)} / ${C.duration(total)}`;
  }
  audio.onended = () => { S.playing = null; if (root) renderDetail(); };
  audio.ontimeupdate = () => { if (root) syncPlayer(); };

  // ---------- snackbar ----------
  function toast(text, undoId) {
    const el = $("calls-toast");
    el.innerHTML = `<span dir="auto">${esc(text)}</span>${undoId ? `<button data-undo="${esc(undoId)}">Undo</button>` : ""}`;
    el.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add("hidden"), undoId ? 8000 : 4000);
  }

  // ---------- actions ----------
  async function actSuggestion(id, action, body) {
    const r = await A.json(action === "edit" ? "PUT" : "POST", action === "edit" ? `/api/suggestions/${encodeURIComponent(id)}` : `/api/suggestions/${encodeURIComponent(id)}/${action}`, body || {});
    if (r.status < 200 || r.status >= 300) { toast((r.body && r.body.error) || "That didn't work"); return; }
    const words = { accept: (r.body && r.body.message) || "Added", dismiss: "Dismissed · it stays listed here", restore: "Restored", edit: "Changed" };
    toast(words[action], action === "accept" ? r.body && r.body.undo_id : null);
    await Promise.all([loadDetail(S.selected), refreshListQuietly()]);
  }

  async function refreshListQuietly() {
    const r = await A.json("GET", "/api/calls?transcripts=0");
    if (r.status === 200 && Array.isArray(r.body)) { S.calls = r.body; renderList(); }
  }

  function callMenu(btn) {
    const call = S.detail;
    if (!call) return;
    const watches = A.me && (A.me.addons || []).includes("watches");
    const items = [{ label: "Write the summary again…", icon: "refresh-cw", onSelect: () => {
      $("reanalyze-call-label").innerHTML = `The call with ${A.bdi(C.contactOf(call))}. Dana reads the transcript again.`;
      $("call-reanalyze-modal").classList.add("open");
    } }];
    if (watches) items.push({ label: "Watch for follow-ups", icon: "radar", onSelect: () => A.open("watches", { watch_this: { event_type: "phone.call.ended", id: call.id, label: call.title || C.contactOf(call) } }) });
    if (call.audio_available) items.push({ label: "Download the recording", icon: "download", onSelect: () => { window.open(`/api/calls/${encodeURIComponent(call.id)}/audio`, "_blank"); } });
    items.push(null, { label: "Delete the call", icon: "trash-2", danger: true, onSelect: deleteCall });
    A.menu(btn, items, { label: `More for the call with ${C.contactOf(call)}` });
  }

  /** A chat with Dana that has this call in front of her. */
  async function askDana(btn) {
    btn.disabled = true;
    const r = await A.json("POST", "/api/chat/context", { kind: "call", id: S.detail.id });
    btn.disabled = false;
    if (r.status === 200 && r.body.session_id) A.openSession(r.body.session_id); else toast("Couldn't open a chat");
  }

  function copyCall() {
    const failed = () => toast("Couldn't copy the call");
    try { navigator.clipboard.writeText(S.detail.copy_text).then(() => toast("Copied: paste it into any AI chat"), failed); }
    catch (_) { failed(); }   // no clipboard on plain http
  }

  async function nameSpeakers(btn) {
    btn.disabled = true;
    const r = await A.json("POST", `/api/calls/${encodeURIComponent(S.detail.id)}/reanalyze`, {});
    if (r.status >= 200 && r.status < 300) { toast("Listening again: the names and a new summary come in a minute"); loadDetail(S.selected); }
    else { btn.disabled = false; toast("Couldn't start"); }
  }

  async function deleteCall() {
    const call = S.detail;
    if (!call || !confirm(`Delete the call with ${C.contactOf(call)}? The recording, transcript and summary go for good.`)) return;
    const r = await A.json("DELETE", `/api/calls/${encodeURIComponent(call.id)}`);
    if (r.status >= 300) { toast("Couldn't delete the call"); return; }
    if (S.playing === call.id) { audio.pause(); S.playing = null; }
    S.selected = null; S.detail = null;
    toast("Call deleted");
    load();
  }

  function suggestionMenu(btn, id) {
    const s = (S.detail.suggestions || []).find((x) => x.id === id);
    if (!s) return;
    const r = C.suggestionRow(s);
    A.menu(btn, [
      { label: "Edit the title…", icon: "pencil", onSelect: () => {
        const v = prompt("Title", r.title);
        if (v !== null && v.trim()) actSuggestion(id, "edit", { title: v.trim() });
      } },
      { label: "Ask Dana about it", icon: "message-circle", onSelect: async () => {
        const res = await A.json("POST", "/api/chat/context", { kind: "suggestion", id });
        if (res.status === 200 && res.body.session_id) A.openSession(res.body.session_id); else toast("Couldn't open a chat");
      } },
      { label: "Dismiss", icon: "x", onSelect: () => actSuggestion(id, "dismiss") },
    ], { label: `More for ${r.title}` });
  }

  async function upload() {
    const file = $("call-file").files?.[0];
    if (!file) { $("call-file").focus(); return; }
    const fd = new FormData();
    fd.append("audio", file);
    fd.append("caller", $("call-caller").value.trim() || "Unknown");
    fd.append("receiver", $("call-receiver").value.trim() || "Me");
    fd.append("instructions", $("call-instructions").value.trim());
    const btn = $("btn-call-upload-submit");
    btn.disabled = true;
    btn.textContent = "Uploading…";
    try {
      const r = await A.fetch("/api/calls/upload", { method: "POST", body: fd });
      if (r.ok) { $("call-upload-modal").classList.remove("open"); $("call-upload-form").reset(); toast((await r.json()).duplicate ? "You already uploaded this one" : "Uploaded · Dana is transcribing it"); load(); }
      else toast("The upload failed");
    } catch (_) {
      toast("The upload failed");
    } finally {
      btn.disabled = false;
      btn.textContent = "Upload";
    }
  }

  async function reanalyze() {
    const call = S.detail;
    if (!call) return;
    const btn = $("btn-reanalyze-submit");
    btn.disabled = true;
    btn.textContent = "Writing…";
    const r = await A.json("POST", `/api/calls/${encodeURIComponent(call.id)}/reanalyze`, { instructions: $("reanalyze-instructions").value.trim() || null });
    btn.disabled = false;
    btn.textContent = "Write again";
    if (r.status >= 200 && r.status < 300) { $("call-reanalyze-modal").classList.remove("open"); toast("Writing the summary again"); load(); }
    else toast("Couldn't write the summary again");
  }

  function wire() {
    root.addEventListener("click", async (ev) => {
      const t = ev.target;
      const close = t.closest("[data-close]");
      if (close) { $(close.dataset.close).classList.remove("open"); return; }
      if (t.classList.contains("modal-overlay")) { t.classList.remove("open"); return; }
      const open = t.closest("[data-open]");
      if (open) { $(open.dataset.open).classList.add("open"); $(open.dataset.open).querySelector("input, textarea")?.focus(); return; }
      const play = t.closest("[data-play]");
      if (play) { togglePlay(play.dataset.play); return; }
      const undo = t.closest("[data-undo]");
      if (undo) {
        $("calls-toast").classList.add("hidden");
        const r = await A.json("POST", `/api/undo/${encodeURIComponent(undo.dataset.undo)}`, {});
        toast(r.status < 300 ? "Undone" : "Couldn't undo");
        loadDetail(S.selected); refreshListQuietly();
        return;
      }
      const row = t.closest(".calls-row");
      if (row) { loadDetail(row.dataset.id); renderDetail(); return; }
      if (t.closest("[data-back-list]")) { S.selected = null; S.detail = null; renderDetail(); renderList(); return; }
      if (t.closest("[data-reload]")) { load(); return; }
      const ask = t.closest("[data-ask-call]");
      if (ask) { askDana(ask); return; }
      if (t.closest("[data-copy-call]")) { copyCall(); return; }
      if (t.closest("[data-summary-more]")) { S.summaryOpen = S.summaryOpen === S.selected ? null : S.selected; renderDetail(); return; }
      const ns = t.closest("[data-name-speakers]");
      if (ns) { nameSpeakers(ns); return; }
      const cm = t.closest("[data-call-menu]");
      if (cm) { callMenu(cm); return; }
      const sm = t.closest("[data-sugg-menu]");
      if (sm) { suggestionMenu(sm, sm.closest("[data-sugg]").dataset.sugg); return; }
      const sa = t.closest("[data-sugg-act]");
      if (sa) { sa.disabled = true; actSuggestion(sa.closest("[data-sugg]").dataset.sugg, sa.dataset.suggAct); return; }
      if (t.closest("#btn-call-upload-submit")) { upload(); return; }
      if (t.closest("#btn-reanalyze-submit")) { reanalyze(); return; }
    });
    root.addEventListener("input", (ev) => {
      if (ev.target.id === "call-audio-seek" && audio.duration && S.playing) audio.currentTime = (Number(ev.target.value) / 1000) * audio.duration;
    });
    let timer = null;
    $("calls-search-input").addEventListener("input", (ev) => {
      clearTimeout(timer);
      timer = setTimeout(() => { S.q = ev.target.value; renderList(); }, 120);
    });
    document.addEventListener("keydown", (ev) => {
      if (ev.key !== "Escape" || !A.visible()) return;
      root.querySelectorAll(".modal-overlay.open").forEach((m) => m.classList.remove("open"));
    });
  }

  Dana.panel({
    scripts: ["calls-core.js"],
    opens: ["call"],
    start(api) { A = api; C = window.DanaCallsCore; },
    async mount(el, api, callId) {
      if (!root) { root = el; el.innerHTML = TEMPLATE; A.icons(); wire(); }
      if (callId) { S.selected = String(callId); S.detail = null; }
      await load();
    },
  });
})();
