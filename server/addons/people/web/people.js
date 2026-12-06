/* People — who the user talks to (calls + messages), from the web (docs/people.md, "The page").
 *
 *   GET    /api/people?sort=&q=&hidden=        list (+ stats, open task count)
 *   GET    /api/people/{id}                     detail: brief, timeline, tasks, suggestions
 *   POST   /api/people  · PUT/DELETE /api/people/{id}
 *   POST   /api/people/{id}/merge {other_id}    · GET /api/people/merge-candidates
 *   POST   /api/people/{id}/brief               rewrite the AI brief now
 *   POST   /api/chat/context {kind: "person"}   "Ask Dana" about them
 *   POST   /api/people/proposals/{id}/accept|dismiss|restore   proposals from calls (Save, Edit, Dismiss, Restore)
 *
 * List and detail (the kit's .ibx panes): the list is sections (Pinned, then the rest) of joined rows, a search and
 * one sort select; a person is a page header, one sentence of how you keep in touch, three tonal actions (Call,
 * WhatsApp, Ask Dana), then Brief, From your calls, Notes, Open tasks and Timeline as sections of groups. The pure
 * part is DanaPeopleCore (people-core.js). Opened with a person's id (api.open("people", id)) it shows that person.
 */
(() => {
  "use strict";

  const C = () => globalThis.DanaPeopleCore;
  const store = (k, v) => { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (_) { return null; } };

  const S = { sort: "recent", q: "", hidden: false, items: [], pairs: [], openId: null, person: null,
              loading: false, visible: false, briefBusy: false };
  let $ = {};
  let A = null;          // the page's Dana api (static/dana.js)
  let searchTimer = null;
  let toastTimer = null;

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const icons = () => { try { window.lucide?.createIcons(); } catch (_) { /* ignore */ } };
  const bdi = (s) => `<bdi>${esc(s)}</bdi>`;
  const more = (attr, label) => `<button class="dn-overflow" ${attr} title="${esc(label)}" aria-label="${esc(label)}" aria-haspopup="menu" aria-expanded="false"><i data-lucide="more-horizontal"></i></button>`;

  async function api(path, opts = {}) {
    const init = { method: opts.method || "GET", headers: {} };
    if (opts.body !== undefined) { init.method = opts.method || "POST"; init.headers["Content-Type"] = "application/json"; init.body = JSON.stringify(opts.body); }
    const r = await fetch(path, init);
    let data = null;
    try { data = await r.json(); } catch (_) { /* empty */ }
    if (!r.ok) throw new Error((data && data.error) || `HTTP ${r.status}`);
    return data;
  }

  function toast(msg) {
    if (!$.toast) return;
    $.toast.textContent = msg;
    $.toast.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => $.toast.classList.add("hidden"), 3200);
  }

  const fmtTime = (iso) => { const d = new Date(iso); return isNaN(d) ? "" : d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false }); };
  const fmtPhone = (p) => (p ? "+" + p : "");
  const dur = (s) => (!s ? "" : s < 60 ? `${s} s` : `${Math.round(s / 60)} min`);

  function avatar(p, size = "") {
    const h = C().hue(p.name);
    return `<span class="dn-item-lead round ppl-avatar ${size}" style="background:var(--${h}-tint);color:var(--${h}-text)" aria-hidden="true">${esc(p.initials || "?")}</span>`;
  }

  // ---------- list ----------
  async function loadList() {
    S.loading = true;
    try {
      const qs = new URLSearchParams({ sort: S.sort, q: S.q, ...(S.hidden ? { hidden: "1" } : {}) });
      const [list, pairs] = await Promise.all([api(`/api/people?${qs}`), S.pairs.length || S.q ? null : api("/api/people/merge-candidates").catch(() => null)]);
      S.items = list.people || [];
      if (pairs) {
        const skipped = new Set(JSON.parse(store("ppl.skip") || "[]"));  // pairs the user said aren't the same person
        S.pairs = (pairs.pairs || []).filter((x) => !skipped.has(`${x.a.id}|${x.b.id}`));
      }
    } catch (e) {
      $.list.innerHTML = `<div class="dn-empty ppl-pad">Couldn't load people: ${esc(e.message)}</div>`;
      return;
    } finally { S.loading = false; }
    renderList();
  }

  function rowHtml(p) {
    const warm = C().needsYou(p);
    const line = C().rowLine(p).map(bdi).join(" · ");
    const trail = p.open_tasks ? `<span class="dn-item-trail">${p.open_tasks} open</span>` : "";
    return `<button class="dn-item ppl-row dn-row${S.openId === p.id ? " selected" : ""}" data-id="${esc(p.id)}"${S.openId === p.id ? ' aria-current="true"' : ""}>
      ${avatar(p)}
      <span class="dn-item-text"><span class="dn-item-title" dir="auto">${esc(p.name)}</span>
        <span class="dn-item-sub${warm ? " ppl-warm" : ""}">${line}</span></span>
      ${trail}</button>`;
  }

  function renderList() {
    if ($.sort.value !== S.sort) $.sort.value = S.sort;
    const pairs = S.pairs.length && !S.q ? `<section class="dn-section"><div class="dn-section-head"><h2 class="dn-section-title">Possible duplicates</h2><span class="dn-section-meta">${S.pairs.length}</span></div>
        <div class="dn-group">${S.pairs.slice(0, 4).map((x) => `<div class="dn-item ppl-dupe">
          <span class="dn-item-lead round"><i data-lucide="users"></i></span>
          <span class="dn-item-text"><span class="dn-item-title">${bdi(x.a.name)} and ${bdi(x.b.name)}</span><span class="dn-item-sub">The same person?</span></span>
          <span class="dn-item-trail"><button class="dn-pill small" data-merge="${esc(x.a.id)}|${esc(x.b.id)}">Merge</button>
          ${more(`data-pair-more="${esc(x.a.id)}|${esc(x.b.id)}"`, "More")}</span></div>`).join("")}</div></section>` : "";
    const secs = C().sections(S.items, S.sort);
    if (!secs.length) {
      const msg = S.q ? `Nobody matches “${bdi(S.q)}”.`
        : S.sort === "drifting" ? "Nobody's drifting: you're in touch with everyone you usually talk to."
        : "People appear here from your calls and messages, or add someone yourself.";
      $.list.innerHTML = `<div class="ppl-sections">${pairs}<div class="dn-empty">${msg}</div></div>`;
    } else {
      $.list.innerHTML = `<div class="ppl-sections">${pairs}${secs.map((sec) => `<section class="dn-section">
        <div class="dn-section-head"><h2 class="dn-section-title">${esc(sec.title)}</h2><span class="dn-section-meta">${sec.people.length}</span></div>
        <div class="dn-group">${sec.people.map(rowHtml).join("")}</div></section>`).join("")}</div>`;
    }
    icons();
  }

  // ---------- detail ----------
  async function open(id) {
    S.openId = id;
    $.root.classList.add("detail-open");
    $.list.querySelectorAll(".ppl-row").forEach((r) => {
      const on = r.dataset.id === id;
      r.classList.toggle("selected", on);
      if (on) r.setAttribute("aria-current", "true"); else r.removeAttribute("aria-current");
    });
    $.detail.innerHTML = `<div class="ppl-detail"><div class="ppl-skel dn-shimmer"></div></div>`;
    try {
      S.person = await api(`/api/people/${id}`);
    } catch (e) {
      $.detail.innerHTML = `<div class="ppl-detail"><div class="dn-empty">Couldn't load this person: ${esc(e.message)}</div></div>`;
      return;
    }
    renderDetail();
  }

  const section = (title, body, meta = "") => `<section class="dn-section"><div class="dn-section-head"><h3 class="dn-section-title">${title}</h3>${meta}</div>${body}</section>`;

  function timelineHtml(items) {
    if (!items.length) return `<div class="dn-empty">No calls or messages on record.</div>`;
    return C().timelineDays(items).map((d) => `<div class="ppl-day"><h4 class="ppl-day-title">${esc(d.day)}</h4><div class="dn-group">${d.items.map((e) => {
      if (e.type === "call") {
        const sub = e.summary || [e.direction === "missed" ? "Missed" : e.direction === "outgoing" ? "Outgoing call" : "Incoming call", dur(e.duration_seconds)].filter(Boolean).join(" · ");
        return `<button class="dn-item ppl-ev" data-call="${esc(e.id)}">
          <span class="dn-item-lead round"><i data-lucide="${C().eventIcon(e)}"></i></span>
          <span class="dn-item-text"><span class="dn-item-title" dir="auto">${esc(e.title || "Call")}</span><span class="dn-item-sub ppl-wrap" dir="auto">${esc(sub)}</span></span>
          <span class="dn-item-trail">${fmtTime(e.at)}<i data-lucide="chevron-right"></i></span></button>`;
      }
      const texts = (e.texts || []).filter(Boolean);
      return `<div class="dn-item ppl-ev">
        <span class="dn-item-lead round"><i data-lucide="message-circle"></i></span>
        <span class="dn-item-text"><span class="dn-item-title">${e.count} message${e.count === 1 ? "" : "s"}${e.app ? ` on ${bdi(e.app)}` : ""}${e.chat ? ` · ${bdi(e.chat)}` : ""}</span>
          ${texts.map((t) => `<span class="dn-item-sub ppl-wrap ppl-quote" dir="auto">${esc(t)}</span>`).join("")}</span>
        <span class="dn-item-trail">${fmtTime(e.at)}</span></div>`;
    }).join("")}</div></div>`).join("");
  }

  const FIELD_LABELS = { relation: "Relation", name: "Name", notes: "Note", birthday: "Birthday", email: "Email" };

  // Proposals from calls: pending ones with Save (Edit / Dismiss in the menu); dismissed ones stay listed with Restore.
  function proposalsHtml(list) {
    const pending = list.filter((x) => x.status === "pending");
    const dismissed = list.filter((x) => x.status === "dismissed");
    if (!pending.length && !dismissed.length) return "";
    const row = (x) => `<div class="dn-item ppl-prop${x.status === "dismissed" ? " dim" : ""}" data-prop="${esc(x.id)}">
        <span class="dn-item-text"><span class="dn-item-title"><span class="ppl-prop-field">${esc(FIELD_LABELS[x.field] || x.field)}</span> <bdi dir="auto">${esc(x.value)}</bdi></span>
          <span class="dn-item-sub ppl-wrap" dir="auto">${esc(x.reason)}</span></span>
        <span class="dn-item-trail">${x.status === "pending"
          ? `<button class="dn-pill small" data-prop-act="accept">Save</button>${more("data-prop-more", `More for ${x.value}`)}`
          : `<button class="dn-pill small" data-prop-act="restore">Restore</button>`}</span>
      </div>`;
    const body = (pending.length ? `<div class="dn-group">${pending.map(row).join("")}</div>` : `<div class="dn-support ppl-pad-s">Nothing new to fill in.</div>`)
      + (dismissed.length ? `<details class="ppl-props-dismissed"><summary>Dismissed · ${dismissed.length}</summary><div class="dn-group">${dismissed.map(row).join("")}</div></details>` : "");
    return section("From your calls", body, pending.length ? `<span class="dn-section-meta">${pending.length} to check</span>` : "");
  }

  async function actProposal(id, action, value) {
    try {
      const body = action === "accept" && value !== undefined ? { value } : {};
      await api(`/api/people/proposals/${id}/${action}`, { body });
      toast(action === "accept" ? "Saved" : action === "dismiss" ? "Dismissed · still listed under From your calls" : "Restored");
      await Promise.all([open(S.openId), loadList()]);
    } catch (e) { toast(e.message); }
  }

  function renderDetail() {
    const p = S.person;
    if (!p) return;
    const b = p.brief || { points: [], open: [] };
    const digits = C().phoneDigits(p);
    const nudge = C().nudge(p);
    const briefBody = (b.points.length || b.open.length)
      ? `<div class="dn-group"><div class="ppl-prose">
          ${b.points.length ? `<ul class="ppl-points">${b.points.map((x) => `<li dir="auto">${esc(x)}</li>`).join("")}</ul>` : ""}
          ${b.open.length ? `<div class="ppl-sub">Open between you</div><ul class="ppl-points open">${b.open.map((x) => `<li dir="auto">${esc(x)}</li>`).join("")}</ul>` : ""}
        </div></div>`
      : `<div class="dn-support ppl-pad-s">${p.brief_stale ? "Writing a brief…" : "Not enough history for a brief yet."}</div>`;
    const facts = [p.relation && bdi(p.relation), ...p.phones.map((x) => `<a href="tel:+${esc(x)}" class="tabular">${esc(fmtPhone(x))}</a>`)].filter(Boolean);
    const tasks = p.tasks.length || p.suggestions.length ? section("Open tasks", `<div class="dn-group">
        ${p.tasks.map((t) => `<div class="dn-item"><span class="dn-item-lead round"><i data-lucide="circle"></i></span>
          <span class="dn-item-text"><span class="dn-item-title" dir="auto">${esc(t.title)}</span></span>${t.due_date ? `<span class="dn-item-trail">${esc(t.due_date)}</span>` : ""}</div>`).join("")}
        ${p.suggestions.map((s) => `<div class="dn-item"><span class="dn-item-lead round"><i data-lucide="lightbulb"></i></span>
          <span class="dn-item-text"><span class="dn-item-title" dir="auto">${esc(s.title)}</span><span class="dn-item-sub">Suggested from a call</span></span></div>`).join("")}
      </div>`) : "";
    $.detail.innerHTML = `<div class="ppl-detail">
      <header class="ppl-head">
        <button class="icon-btn dn-back ppl-back" data-close title="Back to People" aria-label="Back to People"><i data-lucide="arrow-left"></i></button>
        <h2 class="ppl-head-title" dir="auto">${esc(p.name)}</h2>
        ${more("data-person-more", `More for ${p.name}`)}
      </header>
      <div class="ppl-who">
        ${avatar(p, "lg")}
        <div class="ppl-who-text">
          <div class="ppl-facts">${facts.join(" · ") || "No details yet"}${p.pinned ? ` · Pinned` : ""}</div>
          ${p.aliases.length ? `<div class="ppl-aliases">Also ${p.aliases.map(bdi).join(", ")}</div>` : ""}
          <div class="ppl-sentence">${esc(C().contactSentence(p))}</div>
          ${nudge ? `<div class="ppl-sentence ppl-warm">${esc(nudge)}</div>` : ""}
        </div>
      </div>
      <div class="ppl-acts">
        ${digits ? `<a class="btn-tonal" href="tel:+${esc(digits)}"><i data-lucide="phone"></i><span>Call</span></a>
        <a class="btn-tonal" href="https://wa.me/${esc(digits)}" target="_blank" rel="noopener"><i data-lucide="message-circle"></i><span>WhatsApp</span></a>`
        : `<button class="btn-tonal" disabled title="No number saved"><i data-lucide="phone"></i><span>Call</span></button>
        <button class="btn-tonal" disabled title="No number saved"><i data-lucide="message-circle"></i><span>WhatsApp</span></button>`}
        <button class="btn-tonal" data-ask><i data-lucide="sparkles"></i><span>Ask Dana</span></button>
      </div>
      ${section("Brief", briefBody, `<button class="btn-text ppl-head-btn" data-brief ${S.briefBusy ? "disabled" : ""}>${S.briefBusy ? "Writing…" : "Write again"}</button>`)}
      ${proposalsHtml(p.proposals || [])}
      ${section("Notes", p.notes ? `<div class="dn-group"><p class="ppl-prose ppl-notes" dir="auto">${esc(p.notes)}</p></div>` : `<div class="dn-support ppl-pad-s">No notes yet.</div>`,
        `<button class="btn-text ppl-head-btn" data-edit>${p.notes ? "Edit" : "Add a note"}</button>`)}
      ${tasks}
      ${section("Timeline", timelineHtml(p.timeline || []))}
    </div>`;
    icons();
    if (p.brief_stale && !S.briefBusy) setTimeout(() => { if (S.openId === p.id && S.visible) refreshDetailQuietly(p.id); }, 6000);
  }

  async function refreshDetailQuietly(id) {
    try {
      const fresh = await api(`/api/people/${id}`);
      if (S.openId !== id) return;
      const changed = JSON.stringify(fresh.brief) !== JSON.stringify(S.person?.brief);
      S.person = fresh;
      if (changed || !fresh.brief_stale) renderDetail();
    } catch (_) { /* ignore */ }
  }

  // ---------- actions ----------
  async function save(changes) {
    try {
      await api(`/api/people/${S.openId}`, { method: "PUT", body: changes });
      await Promise.all([open(S.openId), loadList()]);
    } catch (e) { toast(e.message); }
  }

  async function remove(p) {
    if (!confirm(`Delete ${p.name}? Their calls and messages stay, unlinked.`)) return false;
    try { await api(`/api/people/${p.id}`, { method: "DELETE" }); } catch (e) { toast(e.message); return false; }
    S.openId = null; S.person = null; $.root.classList.remove("detail-open");
    $.detail.innerHTML = emptyDetail();
    loadList();
    return true;
  }

  function editModal(p) {
    const isNew = !p;
    p = p || { name: "", relation: "", phones: [], aliases: [], birthday: "", notes: "", hidden: false };
    $.modal.innerHTML = `<div class="ibx-modal-card" role="dialog" aria-modal="true" aria-labelledby="ppl-modal-title"><h3 id="ppl-modal-title">${isNew ? "Add a person" : `Edit ${bdi(p.name)}`}</h3>
      <label class="ibx-field">Name<input class="form-control" name="name" value="${esc(p.name)}" required dir="auto"></label>
      <div class="ibx-row2">
        <label class="ibx-field">Relation<input class="form-control" name="relation" value="${esc(p.relation)}" placeholder="mother, colleague…" dir="auto"></label>
        <label class="ibx-field">Birthday<input class="form-control" name="birthday" value="${esc(p.birthday)}" placeholder="YYYY-MM-DD or MM-DD"></label>
      </div>
      <label class="ibx-field">Phone numbers, separated by commas<input class="form-control" name="phones" value="${esc(p.phones.map(fmtPhone).join(", "))}"></label>
      <label class="ibx-field">Other names: spellings and nicknames, separated by commas<input class="form-control" name="aliases" value="${esc(p.aliases.join(", "))}" dir="auto"></label>
      <label class="ibx-field">Notes<textarea class="form-control" name="notes" rows="4" dir="auto">${esc(p.notes)}</textarea></label>
      ${isNew ? "" : `<label class="ppl-check"><input type="checkbox" name="hidden" ${p.hidden ? "checked" : ""}> Hide from the list (spam, services)</label>`}
      <div class="ibx-btns">
        <button class="btn-text" data-cancel>Cancel</button>
        <button class="btn-primary" data-save>${isNew ? "Add" : "Save"}</button>
      </div></div>`;
    $.modal.classList.remove("hidden");
    $.modal.querySelector("input[name=name]").focus();
    const val = (n) => $.modal.querySelector(`[name=${n}]`);
    const split = (s) => s.split(",").map((x) => x.trim()).filter(Boolean);
    $.modal.onclick = async (ev) => {
      if (ev.target === $.modal || ev.target.closest("[data-cancel]")) { $.modal.classList.add("hidden"); return; }
      if (!ev.target.closest("[data-save]")) return;
      const body = { name: val("name").value.trim(), relation: val("relation").value.trim(), birthday: val("birthday").value.trim(),
                     phones: split(val("phones").value), aliases: split(val("aliases").value), notes: val("notes").value };
      if (!isNew) body.hidden = val("hidden").checked;
      if (!body.name) { toast("A name is required"); return; }
      try {
        const res = isNew ? await api("/api/people", { body }) : await api(`/api/people/${p.id}`, { method: "PUT", body });
        $.modal.classList.add("hidden");
        await loadList();
        open(res.id);
      } catch (e) { toast(e.message); }
    };
  }

  async function ask() {
    try {
      const res = await api("/api/chat/context", { body: { kind: "person", id: S.openId } });
      A.openSession(res.session_id);
    } catch (e) { toast(e.message); }
  }

  async function refreshBrief() {
    S.briefBusy = true;
    renderDetail();
    try {
      const res = await api(`/api/people/${S.openId}/brief`, { body: {} });
      S.person = res.person;
    } catch (e) { toast(`Couldn't write the brief: ${e.message}`); }
    S.briefBusy = false;
    renderDetail();
  }

  async function merge(a, b) {
    const pa = S.items.find((x) => x.id === a) || { name: "the first" };
    const pb = S.items.find((x) => x.id === b) || { name: "the second" };
    if (!confirm(`Merge “${pb.name}” into “${pa.name}”? Numbers, names, calls and messages move over.`)) return;
    try {
      await api(`/api/people/${a}/merge`, { body: { other_id: b } });
      S.pairs = S.pairs.filter((x) => ![x.a.id, x.b.id].includes(b));
      await loadList();
      open(a);
    } catch (e) { toast(e.message); }
  }

  function skipPair(key) {
    const skipped = JSON.parse(store("ppl.skip") || "[]");
    skipped.push(key);
    store("ppl.skip", JSON.stringify(skipped.slice(-200)));
    S.pairs = S.pairs.filter((x) => `${x.a.id}|${x.b.id}` !== key);
    renderList();
  }

  const emptyDetail = () => `<div class="ppl-detail"><div class="dn-empty ppl-empty-detail">Pick someone to see their brief, open items and every call and message.</div></div>`;

  function closeDetail() {
    $.root.classList.remove("detail-open");
    S.openId = null;
    renderList();
    $.detail.innerHTML = emptyDetail();
  }

  // ---------- wiring ----------
  function init() {
    $ = {
      root: document.getElementById("ppl-root"), list: document.getElementById("ppl-list"), detail: document.getElementById("ppl-detail"),
      sort: document.getElementById("ppl-sort"), search: document.getElementById("ppl-search"), modal: document.getElementById("ppl-modal"),
      toast: document.getElementById("ppl-toast"),
    };
    if (!$.root) return;
    S.sort = C().sortOf(store("ppl.sort"));
    $.sort.innerHTML = C().SORTS.map((s) => `<option value="${s.id}">${s.label}</option>`).join("");
    $.sort.value = S.sort;
    $.detail.innerHTML = emptyDetail();
    $.sort.addEventListener("change", () => { S.sort = $.sort.value; store("ppl.sort", S.sort); loadList(); });
    $.search.addEventListener("input", () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => { S.q = $.search.value.trim(); loadList(); }, 220);
    });
    $.list.addEventListener("click", (ev) => {
      const m = ev.target.closest("[data-merge]");
      if (m) { const [a, b] = m.dataset.merge.split("|"); merge(a, b); return; }
      const pm = ev.target.closest("[data-pair-more]");
      if (pm) {
        const [a, b] = pm.dataset.pairMore.split("|");
        A.menu(pm, [
          { label: "Merge", icon: "merge", onSelect: () => merge(a, b) },
          { label: "Not the same person", icon: "x", onSelect: () => skipPair(pm.dataset.pairMore) },
        ], { label: "More for this pair" });
        return;
      }
      const row = ev.target.closest(".ppl-row");
      if (row) open(row.dataset.id);
    });
    $.detail.addEventListener("click", (ev) => {
      const t = ev.target;
      if (t.closest("[data-close]")) { closeDetail(); return; }
      if (t.closest("[data-edit]")) { editModal(S.person); return; }
      if (t.closest("[data-ask]")) { ask(); return; }
      if (t.closest("[data-brief]")) { refreshBrief(); return; }
      const menuBtn = t.closest("[data-person-more]");
      if (menuBtn) {
        const p = S.person;
        A.menu(menuBtn, [
          { label: p.pinned ? "Unpin" : "Pin to the top", icon: p.pinned ? "pin-off" : "pin", onSelect: () => save({ pinned: !p.pinned }) },
          { label: "Edit details", icon: "pencil", onSelect: () => editModal(p) },
          { label: "Write the brief again", icon: "refresh-cw", onSelect: () => refreshBrief() },
          { label: p.hidden ? "Show in the list" : "Hide from the list", icon: p.hidden ? "eye" : "eye-off", onSelect: () => save({ hidden: !p.hidden }) },
          null,
          { label: "Delete", icon: "trash-2", danger: true, onSelect: () => remove(p) },
        ], { label: `More for ${p.name}` });
        return;
      }
      const pa = t.closest("[data-prop-act]");
      if (pa) { actProposal(pa.closest("[data-prop]").dataset.prop, pa.dataset.propAct); return; }
      const pm = t.closest("[data-prop-more]");
      if (pm) {
        const id = pm.closest("[data-prop]").dataset.prop;
        const x = (S.person.proposals || []).find((y) => y.id === id);
        A.menu(pm, [
          { label: "Edit and save…", icon: "pencil", onSelect: () => { const v = prompt(FIELD_LABELS[x.field] || x.field, x.value); if (v !== null) actProposal(id, "accept", v); } },
          { label: "Dismiss", icon: "x", onSelect: () => actProposal(id, "dismiss") },
        ], { label: `More for ${x.value}` });
        return;
      }
      const c = t.closest("[data-call]");
      if (c) A.open("calls", c.dataset.call || null);
    });
    document.getElementById("ppl-add")?.addEventListener("click", () => editModal(null));
    const headMore = document.getElementById("ppl-more");
    headMore?.addEventListener("click", () => {
      A.menu(headMore, [
        { label: "Refresh", icon: "refresh-cw", onSelect: () => { S.pairs = []; loadList(); if (S.openId) open(S.openId); } },
        { label: S.hidden ? "Hide unnamed numbers" : "Show unnamed numbers", icon: S.hidden ? "eye-off" : "eye", onSelect: () => { S.hidden = !S.hidden; loadList(); } },
      ], { label: "More" });
    });
    document.addEventListener("keydown", (ev) => {
      if (!S.visible || ev.target.matches("input, textarea, select")) return;
      if (ev.key === "/") { ev.preventDefault(); $.search.focus(); }
      if (ev.key === "Escape") $.modal.classList.add("hidden");
    });
  }

  async function show() {
    S.visible = true;
    await loadList();
  }

  const TEMPLATE = `
    <header class="top-bar">
        <h1 class="top-bar-title">People</h1>
        <div class="top-bar-actions">
            <button class="btn-tonal" id="ppl-add"><i data-lucide="user-plus"></i><span>Add</span></button>
            <button class="icon-btn" id="ppl-more" title="More" aria-label="More" aria-haspopup="menu" aria-expanded="false"><i data-lucide="more-horizontal"></i></button>
        </div>
    </header>
    <div class="ibx ppl" id="ppl-root">
        <div class="ibx-list-pane">
            <div class="ibx-toolbar ppl-toolbar">
                <label class="ibx-search">
                    <i data-lucide="search"></i>
                    <input type="search" id="ppl-search" placeholder="Search people" aria-label="Search people by name, relation or number" autocomplete="off" dir="auto">
                </label>
                <label class="ppl-sort"><span class="ppl-sort-label">Sort</span><select class="form-control" id="ppl-sort" aria-label="Sort people"></select></label>
            </div>
            <div class="ibx-scroll" id="ppl-list"></div>
        </div>
        <div class="ibx-detail-pane" id="ppl-detail"></div>
    </div>
    <div class="ibx-toast hidden" id="ppl-toast" role="status" aria-live="polite"></div>
    <div class="ibx-modal hidden" id="ppl-modal"></div>
  `;

  Dana.panel({
    scripts: ["people-core.js"],
    async mount(el, api, personId) {
      A = api;
      if (!el.firstChild) { el.innerHTML = TEMPLATE; init(); }
      await show();
      if (personId) await open(personId);
    },
    unmount() { S.visible = false; },
  });
})();
