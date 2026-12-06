/* About you — what Dana remembers about the user, the about addon's page (Dana.panel, static/dana.js;
 * docs/about.md, "The About you page"):
 *
 *   Facts            GET /api/about: proposals to accept (POST …/facts/{id}/accept | dismiss), the facts by
 *                    section (PUT / DELETE …/facts/{id}, POST …/facts), dismissed and removed ones (…/restore)
 *   Learned phrases  GET /api/shortcuts, DELETE /api/shortcuts/{id}
 *   Conversations    GET /api/about/conversations?q=&before= (past conversations, searchable), GET …/{id},
 *                    DELETE …/{id}, PUT …/keep {keep}, DELETE /api/about/conversations {confirm: true}
 *
 * One centred column (≤ 720 px) of sections and groups (server/docs/web-design.md): a fact is an editable row
 * (saved when it loses focus, Enter saves, Escape puts it back; Forget in its "⋯"), its line only when Dana
 * learned it. A past conversation opens in the same column under a page header. Pure part: about-core.js.
 */
(() => {
  "use strict";

  const SECTION_NAMES = [["people", "People"], ["home", "Home"], ["habits", "Habits"], ["other", "Other"]];
  const C = () => globalThis.DanaAboutCore;

  const S = { about: null, phrases: null, showRemoved: false, q: "", convs: [], before: null, keepDays: null,
              keepChoices: ["forever"], conv: null };
  let A = null;          // the page's Dana api (static/dana.js)
  let $ = {};
  let searchTimer = null;
  let toastTimer = null;
  const esc = (s) => A.esc(s);

  // ---------- helpers ----------
  async function call(method, path, body) {
    const r = await A.json(method, path, body);
    if (r.status < 200 || r.status >= 300) throw new Error((r.body && r.body.error) || `HTTP ${r.status || "offline"}`);
    return r.body || {};
  }

  function toast(text, undoId) {
    $.toast.innerHTML = `<span>${esc(text)}</span>${undoId ? `<button type="button" data-undo="${esc(undoId)}">Undo</button>` : ""}`;
    $.toast.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => $.toast.classList.add("hidden"), 6000);
  }

  const clock = (ts) => { const d = new Date(ts * 1000); return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`; };
  const overflow = (label, attrs = "") => `<button type="button" class="dn-overflow" data-act="menu" ${attrs} aria-haspopup="menu" aria-expanded="false" aria-label="More for ${esc(label)}" title="More"><i data-lucide="more-horizontal" aria-hidden="true"></i></button>`;
  const sectionHead = (title, meta = "", extra = "") => `<div class="dn-section-head"><h2 class="dn-section-title">${title}</h2>${meta ? `<span class="dn-section-meta">${meta}</span>` : ""}${extra}</div>`;

  // ---------- facts ----------
  function factRow(f, { editable = true, pill = null } = {}) {
    const line = f.status === "dismissed" || f.status === "removed" || f.status === "forgotten"
      ? [f.status === "dismissed" ? "Dismissed" : "Removed", C().factLine(f)].filter(Boolean).join(" · ") : C().factLine(f);
    const title = editable
      ? `<textarea class="abt-fact-input" rows="1" maxlength="280" dir="auto" data-fact="${esc(f.id)}" aria-label="Fact">${esc(f.text)}</textarea>`
      : `<span class="dn-item-title" dir="auto">${esc(f.text)}</span>`;
    return `<div class="dn-item abt-fact dn-row" data-id="${esc(f.id)}">
      <span class="dn-item-text">${title}${line ? `<span class="dn-item-sub abt-line" dir="auto">${esc(line)}</span>` : ""}</span>
      <span class="dn-item-trail">${pill ? `<button type="button" class="dn-pill small" data-act="${pill.act}">${esc(pill.label)}</button>` : ""}${pill && pill.act === "restore" ? "" : overflow(f.text)}</span>
    </div>`;
  }

  function factsHtml() {
    const a = S.about;
    if (!a) return `<div class="abt-skel dn-shimmer"></div>`;
    const parts = [];
    if (a.proposed.length) {
      parts.push(`<section class="dn-section">${sectionHead("To check", `${a.proposed.length}`)}
        <p class="dn-support abt-pad">Dana picked these up from other people's words or isn't sure of them. They stay out of what Dana knows until you accept them.</p>
        <div class="dn-group">${a.proposed.map((f) => factRow(f, { editable: false, pill: { act: "accept", label: "Accept" } })).join("")}</div></section>`);
    }
    let any = false;
    for (const s of a.sections) {
      if (!s.facts.length) continue;
      any = true;
      parts.push(`<section class="dn-section">${sectionHead(esc(s.label), `${s.facts.length}`)}
        <div class="dn-group">${s.facts.map((f) => factRow(f)).join("")}</div></section>`);
    }
    if (!any && !a.proposed.length) {
      parts.push(`<div class="dn-empty">Dana learns short facts from your chats: who people are, what names mean, what you prefer. Add one yourself with Add a fact.</div>`);
    } else {
      const u = C().usage(a.used_chars, a.max_chars);
      parts.push(`<div class="abt-usage"><span class="abt-meter" aria-hidden="true"><span style="width:${(u.share * 100).toFixed(1)}%"></span></span><span class="dn-support">${esc(u.text)}</span></div>`);
    }
    if (a.removed.length) {
      parts.push(`<section class="dn-section">
        <button type="button" class="abt-fold" data-act="fold" aria-expanded="${S.showRemoved}">${sectionHead("Dismissed and removed", `${a.removed.length}`, `<i data-lucide="${S.showRemoved ? "chevron-up" : "chevron-down"}" aria-hidden="true"></i>`)}</button>
        ${S.showRemoved ? `<div class="dn-group">${a.removed.map((f) => factRow(f, { editable: false, pill: { act: "restore", label: "Restore" } })).join("")}</div>` : ""}
      </section>`);
    }
    return parts.join("");
  }

  const findFact = (id) => {
    const a = S.about || { sections: [], proposed: [], removed: [] };
    for (const s of a.sections) { const f = s.facts.find((x) => x.id === id); if (f) return { ...f, section: s.key }; }
    return a.proposed.find((x) => x.id === id) || a.removed.find((x) => x.id === id) || null;
  };

  async function factAction(act, id, btn) {
    const f = findFact(id);
    if (!f) return;
    try {
      if (act === "menu") {
        const items = f.status === "proposed"
          ? [{ label: "Edit and accept", icon: "pencil", onSelect: () => editModal(f, "accept") },
             null, { label: "Dismiss", icon: "x", danger: true, onSelect: () => factAction("dismiss", id) }]
          : [{ label: "Move to another section", icon: "folder-input", onSelect: () => editModal(f, "edit") },
             null, { label: "Forget", icon: "trash-2", danger: true, onSelect: () => factAction("remove", id) }];
        return A.menu(btn, items, { label: "Fact actions" });
      }
      let r = null;
      if (act === "accept") { r = await call("POST", `/api/about/facts/${id}/accept`, {}); toast(r.accepted ? "Accepted" : "Already known", r.undo_id); }
      if (act === "dismiss") { r = await call("POST", `/api/about/facts/${id}/dismiss`); toast("Dismissed · still listed under Dismissed and removed", r.undo_id); }
      if (act === "remove") { r = await call("DELETE", `/api/about/facts/${id}`); toast("Forgotten · still listed under Dismissed and removed", r.undo_id); }
      if (act === "restore") { r = await call("POST", `/api/about/facts/${id}/restore`); toast(f.status === "dismissed" ? "Back in To check" : "Restored", r.undo_id); }
      if (r) await loadAll();
    } catch (e) { toast(e.message); }
  }

  async function saveInline(input) {
    const f = findFact(input.dataset.fact);
    if (!f) return;
    const text = C().changedText(f.text, input.value);
    if (!text) { input.value = f.text; return; }
    try {
      const r = await call("PUT", `/api/about/facts/${f.id}`, { text, section: f.section });
      toast("Saved", r.undo_id);
      await loadAll();
    } catch (e) { input.value = f.text; toast(`Couldn't save: ${e.message}`); }
  }

  function grow(el) { el.style.height = "auto"; el.style.height = `${el.scrollHeight}px`; }

  function editModal(f, mode) {
    const title = mode === "accept" ? "Edit and accept" : f ? "Edit fact" : "Add a fact";
    const current = f ? f.section : "";
    $.modal.innerHTML = `<div class="ibx-modal-card" role="dialog" aria-modal="true" aria-labelledby="abt-modal-title">
      <h3 id="abt-modal-title">${title}</h3>
      <label class="ibx-field">Fact<textarea class="form-control" id="abt-text" rows="3" maxlength="280" dir="auto" placeholder="One short sentence, e.g. Dan is Maya's brother">${esc(f ? f.text : "")}</textarea></label>
      <label class="ibx-field">Section<select class="form-control" id="abt-section">
        ${f ? "" : `<option value="">Guess for me</option>`}
        ${SECTION_NAMES.map(([k, l]) => `<option value="${k}"${k === current ? " selected" : ""}>${l}</option>`).join("")}
      </select></label>
      <div class="ibx-btns"><button type="button" class="btn-text" data-act="close">Cancel</button><button type="button" class="btn-primary" data-act="save">${mode === "accept" ? "Accept" : f ? "Save" : "Add"}</button></div>
    </div>`;
    $.modal.classList.remove("hidden");
    $.modal.querySelector("#abt-text").focus();
    $.modal.onclick = async (e) => {
      const act = e.target.closest("[data-act]")?.dataset.act;
      if (e.target === $.modal || act === "close") return closeModal();
      if (act !== "save") return;
      const text = $.modal.querySelector("#abt-text").value.trim();
      const section = $.modal.querySelector("#abt-section").value || undefined;
      if (!text) return;
      try {
        let r;
        if (mode === "accept") { r = await call("POST", `/api/about/facts/${f.id}/accept`, { text, section }); toast("Accepted", r.undo_id); }
        else if (f) { r = await call("PUT", `/api/about/facts/${f.id}`, { text, section }); toast("Saved", r.undo_id); }
        else { r = await call("POST", "/api/about/facts", { text, section }); toast(r.created ? "Added" : "Already known", r.undo_id); }
        closeModal();
        await loadAll();
      } catch (err) { toast(err.message); }
    };
  }

  function closeModal() { $.modal.classList.add("hidden"); $.modal.innerHTML = ""; $.modal.onclick = null; }

  // ---------- learned phrases ----------
  function phrasesHtml() {
    const p = S.phrases;
    if (!p || !p.enabled) return "";
    const rows = (p.shortcuts || []).map((sc) => `<div class="dn-item dn-row" data-phrase="${esc(sc.id)}">
        <span class="dn-item-lead round"><i data-lucide="${sc.active ? "zap" : "hourglass"}"></i></span>
        <span class="dn-item-text"><span class="dn-item-title" dir="auto">“${esc(sc.phrase)}”</span><span class="dn-item-sub" dir="auto">${esc(C().phraseLine(sc))}</span></span>
        <span class="dn-item-trail">${overflow(sc.phrase, `data-phrase-menu="${esc(sc.id)}"`)}</span></div>`).join("");
    return `<section class="dn-section">${sectionHead("Learned phrases", p.shortcuts && p.shortcuts.length ? `${p.shortcuts.length}` : "")}
      ${rows ? `<div class="dn-group">${rows}</div>` : `<div class="dn-empty">A short command that did the same thing ${p.learn_after || 3} times runs at once the next time, without waiting for the model. Those phrases are listed here.</div>`}
    </section>`;
  }

  async function forgetPhrase(id) {
    try {
      await call("DELETE", `/api/shortcuts/${encodeURIComponent(id)}`);
      toast("Forgotten · Dana learns it again if you keep using it");
      await loadPhrases(); render();
    } catch (e) { toast(e.message); }
  }

  // ---------- conversations ----------
  function convsHtml() {
    const rows = S.convs.map((c) => `<button type="button" class="dn-item dn-row abt-conv" data-conv="${esc(String(c.id))}">
        <span class="dn-item-text"><span class="dn-item-title">${esc(C().convTitle(c))}</span><span class="dn-item-sub abt-line" dir="auto">${esc(C().convLine(c))}</span></span>
        <span class="dn-item-trail"><i data-lucide="chevron-right"></i></span></button>`).join("");
    const { keep, options } = C().keepOptions(S.keepChoices, S.keepDays);
    const list = rows ? `<div class="dn-group">${rows}</div>${S.before ? `<button type="button" class="btn-text abt-older" data-act="more">Show older conversations</button>` : ""}`
      : `<div class="dn-empty">${S.q ? `No past conversation mentions “${A.bdi(S.q)}”.` : "When your conversation with Dana grows long, its older parts are kept here, summarised and searchable."}</div>`;
    return `<section class="dn-section">${sectionHead("Past conversations")}
        <label class="ibx-search abt-search"><i data-lucide="search"></i><input type="search" id="abt-search" placeholder="Search past conversations" aria-label="Search past conversations" autocomplete="off" dir="auto" value="${esc(S.q)}"></label>
        ${list}
      </section>
      <section class="dn-section">${sectionHead("Conversation history")}
        <div class="dn-group">
          <label class="dn-item abt-keep"><span class="dn-item-text"><span class="dn-item-title">Keep past conversations</span></span>
            <span class="dn-item-trail"><select class="form-control" id="abt-keep">${options.map((o) => `<option value="${esc(o.value)}"${o.value === keep ? " selected" : ""}>${esc(o.label)}</option>`).join("")}</select></span></label>
          <button type="button" class="dn-item abt-danger" data-act="delete-all"><span class="dn-item-text"><span class="dn-item-title">Delete all conversation history…</span>
            <span class="dn-item-sub">Every message on every device; your facts stay</span></span></button>
        </div>
      </section>`;
  }

  async function openConversation(id) {
    S.conv = { loading: true };
    render();
    try {
      S.conv = (await call("GET", `/api/about/conversations/${id}`)).conversation;
    } catch (e) {
      S.conv = null; render(); toast(`Couldn't open it: ${e.message}`);
      return;
    }
    render();
    $.scroll.scrollTo?.(0, 0);
  }

  function conversationHtml() {
    const c = S.conv;
    if (c.loading) return `<div class="abt-skel dn-shimmer"></div>`;
    const me = (A.me && A.me.name) || "You";
    return `${c.summary ? `<section class="dn-section">${sectionHead("Summary")}<div class="dn-group"><p class="abt-prose" dir="auto">${esc(c.summary)}</p></div></section>` : ""}
      <section class="dn-section">${sectionHead("Messages", `${c.messages}${c.devices.length ? " · " + esc(c.devices.join(", ")) : ""}`)}
        <div class="dn-group"><ol class="abt-msgs">${c.entries.map((m) => `<li class="abt-msg ${m.role === "user" ? "me" : "dana"}">
          <div class="abt-msg-who">${esc(m.role === "user" ? me : "Dana")} · <span class="tabular">${clock(m.ts)}</span></div>
          <div class="abt-msg-text" dir="auto">${esc(m.text)}</div></li>`).join("")}</ol></div></section>`;
  }

  async function deleteConversation(id) {
    try {
      await call("DELETE", `/api/about/conversations/${id}`);
      S.convs = S.convs.filter((c) => String(c.id) !== String(id));
      S.conv = null;
      render();
      toast("Conversation deleted");
    } catch (e) { toast(e.message); }
  }

  async function setKeep(value) {
    try {
      const r = await call("PUT", "/api/about/conversations/keep", { keep: value });
      toast(r.keep_days ? `Past conversations are kept ${r.keep_days} days` : "Past conversations are kept forever");
      await loadConversations(); render();
    } catch (e) { toast(e.message); }
  }

  function confirmDeleteAll() {
    $.modal.innerHTML = `<div class="ibx-modal-card" role="alertdialog" aria-modal="true" aria-labelledby="abt-del-title" aria-describedby="abt-del-body">
      <h3 id="abt-del-title">Delete your conversation history?</h3>
      <p class="dn-support abt-confirm" id="abt-del-body">This deletes every message of your conversation with Dana on all your devices: the chat you see now and every past conversation kept here. Dana won't be able to recall any of it. What Dana knows about you (your facts) stays. This can't be undone.</p>
      <div class="ibx-btns"><button type="button" class="btn-text" data-act="close">Cancel</button><button type="button" class="btn-primary danger" data-act="confirm">Delete everything</button></div>
    </div>`;
    $.modal.classList.remove("hidden");
    $.modal.querySelector('[data-act="close"]').focus();
    $.modal.onclick = async (e) => {
      const act = e.target.closest("[data-act]")?.dataset.act;
      if (e.target === $.modal || act === "close") return closeModal();
      if (act !== "confirm") return;
      try {
        await call("DELETE", "/api/about/conversations", { confirm: true });
        closeModal();
        S.conv = null;
        toast("Conversation history deleted");
        await loadConversations(); render();
      } catch (err) { closeModal(); toast(err.message); }
    };
  }

  // ---------- loading and drawing ----------
  async function loadFacts() {
    try { S.about = await call("GET", "/api/about"); } catch (e) { S.about = null; toast(`Couldn't load what Dana knows: ${e.message}`); }
  }
  async function loadPhrases() {
    try { S.phrases = await call("GET", "/api/shortcuts"); } catch (_) { S.phrases = null; }
  }
  async function loadConversations(more = false) {
    const qs = new URLSearchParams();
    if (S.q) qs.set("q", S.q);
    if (more && S.before) qs.set("before", S.before);
    try {
      const r = await call("GET", `/api/about/conversations?${qs}`);
      S.convs = more ? S.convs.concat(r.conversations) : r.conversations;
      S.before = r.before; S.keepDays = r.keep_days; S.keepChoices = r.keep_choices || ["forever"];
    } catch (e) { toast(`Couldn't load past conversations: ${e.message}`); }
  }
  async function loadAll() {
    await Promise.all([loadFacts(), loadPhrases(), loadConversations()]);
    render();
  }

  function render() {
    const inConv = Boolean(S.conv);
    $.head.classList.toggle("page-header", inConv);
    $.back.hidden = !inConv;
    $.title.textContent = inConv ? (S.conv.loading ? "Conversation" : C().convTitle(S.conv)) : "About you";
    $.kicker.textContent = inConv ? "" : "What Dana remembers";
    $.add.classList.toggle("hidden", inConv);
    $.convMore.classList.toggle("hidden", !inConv || Boolean(S.conv.loading));
    const focused = document.activeElement && document.activeElement.id === "abt-search";
    $.col.innerHTML = inConv ? conversationHtml() : factsHtml() + phrasesHtml() + convsHtml();
    $.col.querySelectorAll(".abt-fact-input").forEach(grow);
    if (focused) { const s = $.col.querySelector("#abt-search"); s?.focus(); s?.setSelectionRange(s.value.length, s.value.length); }
    A.icons();
  }

  function onColClick(e) {
    const b = e.target.closest("[data-act]");
    const pm = e.target.closest("[data-phrase-menu]");
    if (pm) return A.menu(pm, [{ label: "Forget this phrase", icon: "trash-2", danger: true, onSelect: () => forgetPhrase(pm.dataset.phraseMenu) }], { label: "Phrase actions" });
    if (b) {
      const act = b.dataset.act;
      if (act === "fold") { S.showRemoved = !S.showRemoved; return render(); }
      if (act === "more") return loadConversations(true).then(render);
      if (act === "delete-all") return confirmDeleteAll();
      const rowEl = b.closest(".abt-fact");
      if (rowEl) return factAction(act, rowEl.dataset.id, b);
      return;
    }
    const conv = e.target.closest("[data-conv]");
    if (conv) openConversation(conv.dataset.conv);
  }

  const TEMPLATE = `
    <header class="top-bar" id="abt-head">
        <button type="button" class="icon-btn dn-back" id="abt-back" title="Back to About you" aria-label="Back to About you" hidden><i data-lucide="arrow-left"></i></button>
        <div class="ibx-titles">
            <h1 class="top-bar-title" id="abt-title">About you</h1>
            <span class="ibx-kicker" id="abt-kicker">What Dana remembers</span>
        </div>
        <div class="top-bar-actions">
            <button class="btn-tonal" id="abt-add"><i data-lucide="plus"></i><span>Add a fact</span></button>
            <button class="icon-btn hidden" id="abt-conv-more" title="More" aria-label="More for this conversation" aria-haspopup="menu" aria-expanded="false"><i data-lucide="more-horizontal"></i></button>
        </div>
    </header>
    <div class="abt-scroll" id="abt-scroll"><div class="abt-col" id="abt-col"></div></div>
    <div class="ibx-toast hidden" id="abt-toast" role="status" aria-live="polite"></div>
    <div class="ibx-modal hidden" id="abt-modal"></div>
  `;

  function wire(el) {
    const q = (sel) => el.querySelector(sel);
    $ = { head: q("#abt-head"), back: q("#abt-back"), title: q("#abt-title"), kicker: q("#abt-kicker"), add: q("#abt-add"), convMore: q("#abt-conv-more"),
          scroll: q("#abt-scroll"), col: q("#abt-col"), toast: q("#abt-toast"), modal: q("#abt-modal") };
    $.add.addEventListener("click", () => editModal(null, "add"));
    $.back.addEventListener("click", () => { S.conv = null; render(); });
    $.convMore.addEventListener("click", () => {
      if (!S.conv || S.conv.loading) return;
      A.menu($.convMore, [{ label: "Delete this conversation", icon: "trash-2", danger: true, onSelect: () => deleteConversation(String(S.conv.id)) }], { label: "Conversation actions" });
    });
    $.col.addEventListener("click", onColClick);
    $.col.addEventListener("input", (e) => {
      if (e.target.classList.contains("abt-fact-input")) grow(e.target);
      if (e.target.id === "abt-search") { clearTimeout(searchTimer); searchTimer = setTimeout(() => { S.q = e.target.value.trim(); loadConversations().then(render); }, 250); }
    });
    $.col.addEventListener("change", (e) => { if (e.target.id === "abt-keep") setKeep(e.target.value); });
    $.col.addEventListener("keydown", (e) => {
      const t = e.target;
      if (!t.classList.contains("abt-fact-input")) return;
      if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); t.blur(); }
      if (e.key === "Escape") { const f = findFact(t.dataset.fact); if (f) t.value = f.text; t.blur(); }
    });
    $.col.addEventListener("focusout", (e) => { if (e.target.classList.contains("abt-fact-input")) saveInline(e.target); });
    $.toast.addEventListener("click", async (e) => {
      const id = e.target.closest("[data-undo]")?.dataset.undo;
      if (!id) return;
      $.toast.classList.add("hidden");
      try { await call("POST", `/api/undo/${encodeURIComponent(id)}`); } catch (err) { toast(err.message); }
      loadAll();
    });
    el.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$.modal.classList.contains("hidden")) closeModal(); });
  }

  Dana.panel({
    scripts: ["about-core.js"],
    mount(el, api) {
      A = api;
      if (!el.firstChild) { el.innerHTML = TEMPLATE; wire(el); A.icons(); }
      loadAll();
    },
  });
})();
