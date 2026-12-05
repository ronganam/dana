/* About you — what Dana remembers about the user, the about addon's page (Dana.panel, static/dana.js;
 * docs/about.md, "The About you page"):
 *
 *   Facts           GET /api/about: proposals to accept (POST …/facts/{id}/accept | dismiss), the facts by
 *                   section (PUT / DELETE …/facts/{id}, POST …/facts), dismissed and removed ones (…/restore)
 *   Conversations   GET /api/about/conversations?q=&before= (past conversations, searchable), GET …/{id},
 *                   DELETE …/{id}, PUT …/keep {keep}, DELETE /api/about/conversations {confirm: true}
 *
 * Rows follow server/docs/web-design.md: a dot, the text, one muted line, at most one pill, the rest in "⋯".
 */
(() => {
  "use strict";

  const SECTION_HUES = { people: "plum", home: "sky", habits: "amber", other: "sage" };
  const SECTION_NAMES = [["people", "People"], ["home", "Home"], ["habits", "Habits"], ["other", "Other"]];
  const KEEP_LABELS = { forever: "Forever", 365: "1 year", 90: "90 days", 30: "30 days" };

  const S = { view: "facts", about: null, showRemoved: false, q: "", convs: [], before: null, keepDays: null,
              keepChoices: ["forever"], openId: null, conv: null, loaded: false };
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

  function day(value) {
    const d = typeof value === "number" ? new Date(value * 1000) : new Date(value);
    if (isNaN(d)) return "";
    const sameYear = d.getFullYear() === new Date().getFullYear();
    return d.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short", ...(sameYear ? {} : { year: "numeric" }) });
  }
  const clock = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  const span = (c) => `${day(c.started_at)} · ${clock(c.started_at)}–${clock(c.ended_at)}`;

  function overflow(label) {
    return `<button type="button" class="dn-overflow" data-act="menu" aria-haspopup="menu" aria-expanded="false" aria-label="More for ${esc(label)}" title="More"><i data-lucide="more-horizontal" aria-hidden="true"></i></button>`;
  }

  function row({ id, hue, title, meta, pill, menuLabel, open }) {
    return `<div class="abt-row dn-row${open ? " abt-open" : ""}${S.openId === id && S.view === "conversations" ? " active" : ""}" data-id="${esc(id)}" style="--hue: var(--${hue})"${open ? ' role="button" tabindex="0"' : ""}>
      <span class="abt-dot" aria-hidden="true"></span>
      <div class="abt-body"><div class="abt-title" dir="auto">${esc(title)}</div>${meta ? `<div class="abt-meta" dir="auto">${meta}</div>` : ""}</div>
      <div class="abt-acts">${pill ? `<button type="button" class="dn-pill small" data-act="${pill.act}">${esc(pill.label)}</button>` : ""}${menuLabel ? overflow(menuLabel) : ""}</div>
    </div>`;
  }

  // ---------- facts ----------
  async function loadFacts() {
    try {
      S.about = await call("GET", "/api/about");
    } catch (e) {
      $.list.innerHTML = `<div class="ibx-empty"><strong>Couldn't load what Dana knows</strong><span>${esc(e.message)}</span></div>`;
      return;
    }
    renderFacts();
  }

  function factMeta(f) {
    const when = day(f.learned_at);
    const from = f.source_kind === "owner" || f.source_kind === "edited" || f.source_kind === "told" ? f.source : `learned from ${f.source}`;
    return [from, when].filter(Boolean).map((x) => `<bdi>${esc(x)}</bdi>`).join(" · ");
  }

  function renderFacts() {
    if (S.view !== "facts" || !S.about) return;
    const a = S.about;
    const parts = [];
    if (a.proposed.length) {
      parts.push(`<section class="abt-group" aria-label="Proposed">
        <div class="dn-eyebrow abt-eyebrow">Proposed · ${a.proposed.length}</div>
        <p class="abt-note">Dana picked these up from other people's words or isn't sure of them. They stay out of what Dana knows until you accept them.</p>
        ${a.proposed.map((f) => row({ id: f.id, hue: "plum", title: f.text, meta: factMeta(f), pill: { act: "accept", label: "Accept" }, menuLabel: f.text })).join("")}
      </section>`);
    }
    let any = false;
    for (const s of a.sections) {
      if (!s.facts.length) continue;
      any = true;
      parts.push(`<section class="abt-group" aria-label="${esc(s.label)}">
        <div class="dn-eyebrow abt-eyebrow">${esc(s.label)} · ${s.facts.length}</div>
        ${s.facts.map((f) => row({ id: f.id, hue: SECTION_HUES[s.key] || "plum", title: f.text, meta: factMeta(f), menuLabel: f.text })).join("")}
      </section>`);
    }
    if (!any && !a.proposed.length) {
      parts.push(`<div class="ibx-empty"><i data-lucide="star"></i><strong>Nothing yet</strong><span>Dana learns short facts from your chats — who people are, what names mean, what you prefer. Add one yourself with “Add a fact”.</span></div>`);
    } else {
      parts.push(`<p class="abt-note abt-usage">Using ${a.used_chars.toLocaleString()} of ${a.max_chars.toLocaleString()} characters.</p>`);
    }
    if (a.removed.length) {
      parts.push(`<section class="abt-group" aria-label="Dismissed and removed">
        <button type="button" class="abt-fold" data-act="fold" aria-expanded="${S.showRemoved}"><span class="dn-eyebrow">Dismissed and removed · ${a.removed.length}</span><i data-lucide="${S.showRemoved ? "chevron-up" : "chevron-down"}" aria-hidden="true"></i></button>
        ${S.showRemoved ? a.removed.map((f) => row({ id: f.id, hue: "mute", title: f.text,
          meta: `<bdi>${f.status === "dismissed" ? "dismissed" : "removed"}</bdi> · ${factMeta(f)}`, pill: { act: "restore", label: "Restore" } })).join("") : ""}
      </section>`);
    }
    $.list.innerHTML = parts.join("");
    A.icons();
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
          : [{ label: "Edit", icon: "pencil", onSelect: () => editModal(f, "edit") },
             null, { label: "Remove", icon: "trash-2", danger: true, onSelect: () => factAction("remove", id) }];
        return A.menu(btn, items, { label: "Fact actions" });
      }
      let r = null;
      if (act === "accept") { r = await call("POST", `/api/about/facts/${id}/accept`, {}); toast(r.accepted ? "Accepted" : "Already known", r.undo_id); }
      if (act === "dismiss") { r = await call("POST", `/api/about/facts/${id}/dismiss`); toast("Dismissed — it stays under Dismissed and removed", r.undo_id); }
      if (act === "remove") { r = await call("DELETE", `/api/about/facts/${id}`); toast("Removed", r.undo_id); }
      if (act === "restore") { r = await call("POST", `/api/about/facts/${id}/restore`); toast(f.status === "dismissed" ? "Back in Proposed" : "Restored", r.undo_id); }
      if (r) await loadFacts();
    } catch (e) { toast(e.message); }
  }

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
      <div class="ibx-btns abt-modal-btns"><button type="button" class="btn-secondary" data-act="close">Cancel</button><button type="button" class="btn-primary" data-act="save">${mode === "accept" ? "Accept" : "Save"}</button></div>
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
        await loadFacts();
      } catch (err) { toast(err.message); }
    };
  }

  function closeModal() { $.modal.classList.add("hidden"); $.modal.innerHTML = ""; $.modal.onclick = null; }

  // ---------- conversations ----------
  async function loadConversations(more = false) {
    const qs = new URLSearchParams();
    if (S.q) qs.set("q", S.q);
    if (more && S.before) qs.set("before", S.before);
    let r;
    try {
      r = await call("GET", `/api/about/conversations?${qs}`);
    } catch (e) {
      $.list.innerHTML = `<div class="ibx-empty"><strong>Couldn't load past conversations</strong><span>${esc(e.message)}</span></div>`;
      return;
    }
    S.convs = more ? S.convs.concat(r.conversations) : r.conversations;
    S.before = r.before;
    S.keepDays = r.keep_days;
    S.keepChoices = r.keep_choices || ["forever"];
    renderConversations();
  }

  function convMeta(c) {
    const text = c.match === "message" ? c.snippet : c.summary || (c.match ? c.snippet : "");
    return esc(text || `${c.messages} messages · summary coming`);
  }

  function renderConversations() {
    if (S.view !== "conversations") return;
    const keep = S.keepDays ? String(S.keepDays) : "forever";
    const choices = S.keepChoices.includes(keep) ? S.keepChoices : [...S.keepChoices, keep];
    const list = S.convs.length
      ? S.convs.map((c) => row({ id: String(c.id), hue: "teal", title: span(c), meta: convMeta(c), menuLabel: span(c), open: true })).join("")
        + (S.before ? `<div class="abt-more"><button type="button" class="ibx-link" data-act="more">Show older conversations</button></div>` : "")
      : S.q ? `<div class="ibx-empty"><i data-lucide="search-x"></i><strong>Nothing matches “${esc(S.q)}”</strong><span>Try another word.</span></div>`
        : `<div class="ibx-empty"><i data-lucide="messages-square"></i><strong>No past conversations yet</strong><span>When your conversation with Dana grows long, older parts are kept here, summarised and searchable.</span></div>`;
    $.list.innerHTML = list + `<section class="abt-settings" aria-label="Conversation history">
      <div class="dn-eyebrow abt-eyebrow">Conversation history</div>
      <label class="abt-keep"><span>Keep past conversations</span>
        <select class="form-control" id="abt-keep">${choices.map((k) => `<option value="${esc(k)}"${k === keep ? " selected" : ""}>${esc(KEEP_LABELS[k] || `${k} days`)}</option>`).join("")}</select></label>
      <button type="button" class="btn-ghost-danger" data-act="delete-all">Delete all conversation history…</button>
    </section>`;
    $.list.querySelector("#abt-keep").addEventListener("change", (e) => setKeep(e.target.value));
    A.icons();
  }

  async function openConversation(id) {
    S.openId = id;
    $.root.classList.add("detail-open");
    $.list.querySelectorAll(".abt-row").forEach((r) => r.classList.toggle("active", r.dataset.id === id));
    $.detail.innerHTML = `<div class="abt-detail"><div class="abt-skel dn-shimmer"></div></div>`;
    try {
      S.conv = (await call("GET", `/api/about/conversations/${id}`)).conversation;
    } catch (e) {
      $.detail.innerHTML = `<div class="ibx-empty"><strong>Couldn't load</strong><span>${esc(e.message)}</span></div>`;
      return;
    }
    renderConversation();
  }

  function renderConversation() {
    const c = S.conv;
    if (!c) { $.detail.innerHTML = ""; return; }
    const me = (A.me && A.me.name) || "You";
    $.detail.innerHTML = `<div class="abt-detail">
      <div class="abt-detail-head">
        <button type="button" class="icon-btn ibx-close" data-act="close" aria-label="Back"><i data-lucide="arrow-left"></i></button>
        <div class="ibx-titles"><span class="abt-detail-title">${esc(span(c))}</span><span class="ibx-kicker">${c.messages} messages${c.devices.length ? " · " + esc(c.devices.join(", ")) : ""}</span></div>
        ${overflow("this conversation")}
      </div>
      ${c.summary ? `<p class="abt-summary" dir="auto">${esc(c.summary)}</p>` : ""}
      <ol class="abt-msgs">${c.entries.map((m) => `<li class="abt-msg ${m.role === "user" ? "me" : "dana"}">
        <div class="abt-msg-who">${esc(m.role === "user" ? me : "Dana")} · ${clock(m.ts)}</div>
        <div class="abt-msg-text" dir="auto">${esc(m.text)}</div></li>`).join("")}</ol>
    </div>`;
    A.icons();
  }

  async function deleteConversation(id) {
    try {
      await call("DELETE", `/api/about/conversations/${id}`);
      S.convs = S.convs.filter((c) => String(c.id) !== String(id));
      if (S.openId === String(id)) { S.openId = null; S.conv = null; $.root.classList.remove("detail-open"); renderConversation(); }
      renderConversations();
      toast("Conversation deleted");
    } catch (e) { toast(e.message); }
  }

  async function setKeep(value) {
    try {
      const r = await call("PUT", "/api/about/conversations/keep", { keep: value });
      toast(r.keep_days ? `Past conversations are kept ${r.keep_days} days` : "Past conversations are kept forever");
      await loadConversations();
    } catch (e) { toast(e.message); }
  }

  function confirmDeleteAll() {
    $.modal.innerHTML = `<div class="ibx-modal-card" role="alertdialog" aria-modal="true" aria-labelledby="abt-del-title" aria-describedby="abt-del-body">
      <h3 id="abt-del-title">Delete your conversation history?</h3>
      <p class="abt-confirm" id="abt-del-body">This deletes every message of your conversation with Dana on all your devices — the chat you see now and every past conversation kept here. Dana won't be able to recall any of it. What Dana knows about you (your facts) stays. This can't be undone.</p>
      <div class="ibx-btns abt-modal-btns"><button type="button" class="btn-secondary" data-act="close">Cancel</button><button type="button" class="btn-secondary danger" data-act="confirm">Delete everything</button></div>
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
        S.openId = null; S.conv = null; $.root.classList.remove("detail-open"); renderConversation();
        toast("Conversation history deleted");
        await loadConversations();
      } catch (err) { closeModal(); toast(err.message); }
    };
  }

  // ---------- page ----------
  function setView(view) {
    S.view = view;
    $.root.classList.toggle("abt-facts", view === "facts");
    $.root.classList.remove("detail-open");
    $.views.querySelectorAll("[data-view]").forEach((b) => { const on = b.dataset.view === view; b.classList.toggle("active", on); b.setAttribute("aria-selected", String(on)); });
    $.searchBox.classList.toggle("hidden", view !== "conversations");
    $.add.classList.toggle("hidden", view !== "facts");
    $.detail.innerHTML = "";
    if (view === "facts") loadFacts(); else loadConversations();
  }

  function onListClick(e) {
    const b = e.target.closest("[data-act]");
    const rowEl = e.target.closest(".abt-row");
    if (b) {
      const act = b.dataset.act;
      if (act === "fold") { S.showRemoved = !S.showRemoved; return renderFacts(); }
      if (act === "more") return loadConversations(true);
      if (act === "delete-all") return confirmDeleteAll();
      if (!rowEl) return;
      if (S.view === "facts") return factAction(act, rowEl.dataset.id, b);
      if (act === "menu") return A.menu(b, [{ label: "Delete conversation", icon: "trash-2", danger: true, onSelect: () => deleteConversation(rowEl.dataset.id) }], { label: "Conversation actions" });
      return;
    }
    if (rowEl && S.view === "conversations") openConversation(rowEl.dataset.id);
  }

  function onDetailClick(e) {
    const b = e.target.closest("[data-act]");
    if (!b || !S.conv) return;
    if (b.dataset.act === "close") { S.openId = null; $.root.classList.remove("detail-open"); return; }
    if (b.dataset.act === "menu") return A.menu(b, [{ label: "Delete conversation", icon: "trash-2", danger: true, onSelect: () => deleteConversation(String(S.conv.id)) }], { label: "Conversation actions" });
  }

  const TEMPLATE = `
    <header class="top-bar">
        <div class="ibx-titles">
            <span class="top-bar-title">About you</span>
            <span class="ibx-kicker">What Dana remembers</span>
        </div>
        <div class="top-bar-actions">
            <button class="btn-primary" id="abt-add"><i data-lucide="plus" style="width:16px;height:16px;"></i><span>Add a fact</span></button>
        </div>
    </header>
    <div class="ibx abt-facts" id="abt-root">
        <div class="ibx-list-pane">
            <div class="ibx-toolbar">
                <div class="ibx-views" id="abt-views" role="tablist">
                    <button class="chip active" role="tab" aria-selected="true" data-view="facts">Facts</button>
                    <button class="chip" role="tab" aria-selected="false" data-view="conversations">Conversations</button>
                </div>
                <div class="ibx-search hidden" id="abt-search-box">
                    <i data-lucide="search"></i>
                    <input type="search" id="abt-search" placeholder="Search past conversations" autocomplete="off">
                </div>
            </div>
            <div class="ibx-scroll" id="abt-list" tabindex="-1"></div>
        </div>
        <div class="ibx-detail-pane" id="abt-detail"></div>
    </div>
    <div class="ibx-toast hidden" id="abt-toast" role="status" aria-live="polite"></div>
    <div class="ibx-modal hidden" id="abt-modal"></div>
  `;

  function wire(el) {
    const q = (sel) => el.querySelector(sel);
    $ = { root: q("#abt-root"), list: q("#abt-list"), detail: q("#abt-detail"), views: q("#abt-views"), add: q("#abt-add"),
          searchBox: q("#abt-search-box"), search: q("#abt-search"), toast: q("#abt-toast"), modal: q("#abt-modal") };
    $.views.addEventListener("click", (e) => { const b = e.target.closest("[data-view]"); if (b && b.dataset.view !== S.view) setView(b.dataset.view); });
    $.add.addEventListener("click", () => editModal(null, "add"));
    $.list.addEventListener("click", onListClick);
    $.list.addEventListener("keydown", (e) => { if ((e.key === "Enter" || e.key === " ") && e.target.classList.contains("abt-open")) { e.preventDefault(); openConversation(e.target.dataset.id); } });
    $.detail.addEventListener("click", onDetailClick);
    $.search.addEventListener("input", () => { clearTimeout(searchTimer); searchTimer = setTimeout(() => { S.q = $.search.value.trim(); loadConversations(); }, 250); });
    $.toast.addEventListener("click", async (e) => {
      const id = e.target.closest("[data-undo]")?.dataset.undo;
      if (!id) return;
      $.toast.classList.add("hidden");
      try { await call("POST", `/api/undo/${encodeURIComponent(id)}`); } catch (err) { toast(err.message); }
      if (S.view === "facts") loadFacts(); else loadConversations();
    });
    el.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$.modal.classList.contains("hidden")) closeModal(); });
  }

  Dana.panel({
    mount(el, api) {
      A = api;
      if (!el.firstChild) { el.innerHTML = TEMPLATE; wire(el); A.icons(); }
      if (S.view === "facts") loadFacts(); else loadConversations();
    },
  });
})();
