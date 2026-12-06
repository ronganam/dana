/* Weekly review + the Today strip (the morning briefing and the weekly-review banner).
 *
 *   GET  /api/review/latest · POST /api/review/generate · POST /api/review/{id}/apply | /dismiss
 *   GET  /api/briefing/today
 *   POST /api/chat/context {kind: "review"}
 * Exposes window.DanaReview = {show, hide} and window.DanaToday = {show(el)}. The Today strip is a core
 * piece: an addon page hosts it with api.piece("today", el) (static/dana.js; the tasks page does).
 */
(() => {
  "use strict";

  const LABELS = {
    complete: "Mark done", reschedule: "Reschedule", delete: "Delete", move_group: "Move to group", keep: "Keep as is",
    remind_at_moment: "Remind me at a natural moment", to_project: "Make it a project note",
    accept: "Accept", dismiss: "Dismiss", reach_out: "Remind me to reach out", snooze: "Snooze until",
  };
  // The actions that take a date (snooze: until when; the rest: the new due date).
  const DATED = ["reschedule", "reach_out", "snooze"];
  const label = (a) => LABELS[a] || String(a).replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
  /** The review's sections in order, each with its items: the server's `sections`, else by each item's `section`. */
  function sectionsOf(rv) {
    const listed = (rv.sections || []).map((s) => ({ ...s, items: rv.items.filter((i) => i.section === s.key) }));
    const known = new Set(listed.map((s) => s.key));
    const rest = rv.items.filter((i) => !known.has(i.section));
    if (rest.length) listed.push({ key: "", title: "Other", more: 0, items: rest });
    return listed.filter((s) => s.items.length);
  }

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const icons = () => { try { window.lucide?.createIcons(); } catch (_) { /* ignore */ } };
  const rtl = (s) => /[֐-׿]/.test(String(s || "")) ? ' dir="auto"' : "";
  const store = (k, v) => { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (_) { return null; } };

  async function api(path, opts = {}) {
    const init = { method: opts.method || "GET", headers: {} };
    if (opts.body !== undefined) { init.method = "POST"; init.headers["Content-Type"] = "application/json"; init.body = JSON.stringify(opts.body); }
    const r = await fetch(path, init);
    let data = null;
    try { data = await r.json(); } catch (_) { /* empty */ }
    if (!r.ok) throw new Error((data && data.error) || `HTTP ${r.status}`);
    return data;
  }

  // ======================= Weekly review =======================
  const R = { review: null, edits: {}, busy: false, visible: false };
  let $r = {};
  let toastTimer = null;

  function toast(msg) {
    $r.toast.textContent = msg;
    $r.toast.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => $r.toast.classList.add("hidden"), 3500);
  }

  const item = (it) => ({ ...it, ...(R.edits[it.ref] || {}) });
  const today = () => new Date().toISOString().slice(0, 10);

  /** One proposal as a row of its section's group: the checkbox in the leading slot, the title, one supporting line
   *  (facts · why), and the change it would make (with its date or group) at the end; under the text on a phone. */
  function itemHtml(raw) {
    const it = item(raw);
    const acts = it.actions && it.actions.length ? it.actions : ["keep"];
    const id = `rv-${String(it.ref).replace(/[^a-zA-Z0-9_-]/g, "_")}`;
    const dateCtl = DATED.includes(it.action)
      ? `<input class="dn-input rv-ctl" type="date" data-f="due_date" value="${esc(it.due_date || "")}" min="${today()}" aria-label="Date for ${esc(it.title)}">` : "";
    const groupCtl = it.action === "move_group"
      ? `<select class="settings-input rv-ctl" data-f="group" aria-label="Group for ${esc(it.title)}">${(R.review.groups || []).map((g) => `<option ${g === it.group ? "selected" : ""}>${esc(g)}</option>`).join("")}</select>` : "";
    const line = [(it.facts || []).join(" · "), it.reason].filter(Boolean);
    return `<li class="dn-item rv-item${it.enabled ? "" : " off"}" data-ref="${esc(it.ref)}">
      <span class="dn-item-lead rv-check"><input type="checkbox" id="${esc(id)}" data-f="enabled" ${it.enabled ? "checked" : ""} aria-label="Apply this change to ${esc(it.title)}"></span>
      <label class="dn-item-text" for="${esc(id)}">
        <span class="dn-item-title" dir="auto">${esc(it.title)}</span>
        ${line.length ? `<span class="dn-item-sub rv-line">${line.map((x) => `<bdi>${esc(x)}</bdi>`).join(" · ")}</span>` : ""}
      </label>
      <span class="dn-item-trail rv-ctls"><select class="settings-input rv-ctl" data-f="action" aria-label="What to do with ${esc(it.title)}">${acts.map((a) => `<option value="${esc(a)}" ${a === it.action ? "selected" : ""}>${esc(label(a))}</option>`).join("")}</select>${dateCtl}${groupCtl}</span>
    </li>`;
  }

  const plural = (n, one, many) => `${n} ${n === 1 ? one : (many || one + "s")}`;

  function render() {
    const rv = R.review;
    if (!rv) {
      $r.kicker.textContent = "";
      $r.root.innerHTML = `<div class="dn-place"><div class="dn-empty">No review yet. Dana makes one every Saturday evening.
        <button type="button" class="btn-primary" data-generate>Make one now</button></div></div>`;
      return;
    }
    const wk = /^(\d{4})-W(\d{1,2})$/.exec(rv.week || "");
    $r.kicker.textContent = wk ? `Week ${Number(wk[2])}` : (rv.week || "");
    if (rv.status !== "pending") {
      const res = rv.result;
      const failed = res ? (res.items || []).filter((x) => !x.ok) : [];
      $r.root.innerHTML = `<div class="dn-place">
        <section class="dn-section">
          <div class="dn-section-head"><h2 class="dn-section-title">${rv.status === "applied" ? "Applied" : "Skipped this week"}</h2></div>
          <p class="dn-support rv-headline" dir="auto">${esc(rv.headline)}</p>
          ${res ? `<p class="dn-support">${plural(res.applied, "change")} made${res.failed ? `, <span class="rv-bad">${plural(res.failed, "change")} couldn't be made</span>` : ""}.</p>` : ""}
          ${failed.length ? `<ul class="dn-group">${failed.map((x) => `<li class="dn-item"><span class="dn-item-lead rv-lead-bad"><i data-lucide="circle-x"></i></span>
            <span class="dn-item-text"><span class="dn-item-title" dir="auto">${esc(x.title || x.ref)}</span><span class="dn-item-sub rv-bad rv-line" dir="auto">Couldn't: ${esc(x.error)}</span></span></li>`).join("")}</ul>` : ""}
          <div><button type="button" class="btn-tonal" data-generate>Make a new one</button></div>
        </section></div>`;
      icons();
      return;
    }
    const groups = sectionsOf(rv);
    const on = rv.items.map(item).filter((i) => i.enabled && i.action !== "keep").length;
    const st = rv.stats || {};
    const nw = rv.next_week;
    const points = [...(rv.summary || []),
      ...(nw && nw.busiest ? [`Next week: ${nw.events} events, busiest ${nw.busiest.weekday} (${nw.busiest.count})`] : []),
      ...(st.done_titles && st.done_titles.length ? [`Done: ${st.done_titles.slice(0, 5).join(", ")}${st.done > 5 ? "…" : ""}`] : [])];
    $r.root.innerHTML = `<div class="dn-place rv-place">
      <div class="rv-hero">
        <h2 class="rv-headline-big" dir="auto">${esc(rv.headline)}</h2>
        ${points.length ? `<ul class="rv-points">${points.map((x) => `<li dir="auto">${esc(x)}</li>`).join("")}</ul>` : ""}
      </div>
      ${rv.items.length ? groups.map((g, i) => `<section class="dn-section" aria-labelledby="rv-s${i}">
          <div class="dn-section-head"><h2 class="dn-section-title" id="rv-s${i}">${esc(g.title)}</h2><span class="dn-section-meta">${g.items.length}${g.more ? ` of ${g.items.length + g.more}` : ""}</span></div>
          <ul class="dn-group">${g.items.map(itemHtml).join("")}</ul></section>`).join("")
        : `<p class="dn-empty">Nothing to decide: your list is in good shape.</p>`}
      ${rv.items.length ? `<div class="rv-bar" role="region" aria-label="Apply the review"><span class="rv-bar-count" aria-live="polite">${plural(on, "change")} selected</span>
        <button type="button" class="btn-text" data-dismiss>Skip this week</button>
        <button type="button" class="btn-primary" data-apply ${R.busy || !on ? "disabled" : ""}>${R.busy ? "Applying…" : `Apply ${on}`}</button></div>` : ""}
    </div>`;
    icons();
  }

  async function load() {
    try {
      R.review = (await api("/api/review/latest")).review;
      R.edits = {};
    } catch (e) { toast(e.message); }
    render();
  }

  async function generate() {
    $r.root.innerHTML = `<div class="dn-place"><p class="dn-empty" role="status">Looking at your week… This takes a few seconds.</p></div>`;
    try {
      R.review = (await api("/api/review/generate", { body: {} })).review;
      R.edits = {};
    } catch (e) { toast(e.message); }
    render();
  }

  async function apply() {
    R.busy = true;
    render();
    const items = R.review.items.map((i) => {
      const x = item(i);
      return { ref: x.ref, action: x.action, due_date: x.due_date, group: x.group, enabled: !!x.enabled };
    });
    try {
      const res = await api(`/api/review/${R.review.id}/apply`, { body: { items } });
      toast(`${res.applied} change(s) made${res.failed ? `, ${res.failed} failed` : ""}`);
      window.DanaToday?.show();
    } catch (e) { toast(e.message); }
    R.busy = false;
    await load();
  }

  function initReview() {
    $r = { root: document.getElementById("rv-root"), kicker: document.getElementById("rv-kicker"), toast: document.getElementById("rv-toast") };
    if (!$r.root) return;
    $r.root.addEventListener("change", (ev) => {
      const row = ev.target.closest(".rv-item");
      const f = ev.target.dataset.f;
      if (!row || !f) return;
      const e = (R.edits[row.dataset.ref] = R.edits[row.dataset.ref] || {});
      e[f] = f === "enabled" ? ev.target.checked : ev.target.value;
      if (f === "action") {
        e.enabled = ev.target.value !== "keep";
        const base = R.review.items.find((i) => i.ref === row.dataset.ref);
        // Snooze starts at two weeks out, whatever date the proposal had; the others keep the proposal's date.
        if (e.action === "snooze" ? !e.due_date || e.due_date === base.due_date : DATED.includes(e.action) && !(e.due_date || base.due_date)) {
          const d = new Date();
          d.setDate(d.getDate() + (e.action === "snooze" ? 14 : ((7 - d.getDay()) % 7 || 7)));
          e.due_date = d.toISOString().slice(0, 10);
        }
        if (e.action === "move_group" && !e.group) e.group = (R.review.groups || [])[0];
      }
      render();
    });
    $r.root.addEventListener("click", async (ev) => {
      if (ev.target.closest("[data-generate]")) generate();
      else if (ev.target.closest("[data-apply]")) apply();
      else if (ev.target.closest("[data-dismiss]")) {
        try { await api(`/api/review/${R.review.id}/dismiss`, { body: {} }); } catch (e) { toast(e.message); }
        load();
        window.DanaToday?.show();
      }
    });
    document.getElementById("rv-back")?.addEventListener("click", () => window.danaBack?.());
    document.getElementById("rv-more")?.addEventListener("click", (ev) => {
      window.Dana?.menu(ev.currentTarget, [
        { label: "Make a fresh review", icon: "refresh-cw", onSelect: () => { if (!R.review || R.review.status !== "pending" || confirm("Make a fresh review now? Unapplied choices are replaced.")) generate(); } },
      ], { label: "More for the review" });
    });
    document.getElementById("rv-ask")?.addEventListener("click", async () => {
      if (!R.review) return;
      try { window.danaOpenSession?.((await api("/api/chat/context", { body: { kind: "review", id: R.review.id } })).session_id); }
      catch (e) { toast(e.message); }
    });
    if (location.hash === "#review") setTimeout(() => window.danaSwitchTab?.("review"), 0);
  }

  window.DanaReview = { show() { R.visible = true; load(); }, hide() { R.visible = false; } };

  // ======================= Today strip (a core piece an addon page hosts) =======================
  let todayHost = null;

  /** Draws the strip into `el` (and keeps drawing there); no `el`: draws again where it was. */
  async function showToday(el) {
    if (el && el !== todayHost) {
      todayHost = el;
      el.classList.add("today-strip");
      el.addEventListener("click", (ev) => {
        const h = ev.target.closest("[data-hide-brief]");
        if (h) { store("today.hidden", h.dataset.hideBrief); showToday(); return; }
        if (ev.target.closest("[data-open-review]")) window.danaSwitchTab?.("review");
      });
    }
    const host = todayHost;
    if (!host) return;
    const [b, r] = await Promise.all([api("/api/briefing/today").catch(() => null), api("/api/review/latest").catch(() => null)]);
    const cards = [];
    const brief = b && b.briefing;
    const hour = new Date().getHours();
    if (brief && hour < 14 && store("today.hidden") !== brief.date) {
      cards.push(`<div class="today-card"><div class="main"><div class="dn-eyebrow">This morning</div><div class="head"${rtl(brief.headline)}>${esc(brief.headline)}</div>
        <div class="pts">${brief.points.map((p) => `<span${rtl(p)}>${esc(p)}</span>`).join("")}</div></div>
        <div class="acts"><button class="dn-overflow" data-hide-brief="${esc(brief.date)}" title="Hide for today" aria-label="Hide the briefing for today"><i data-lucide="x"></i></button></div></div>`);
    }
    const rv = r && r.review;
    if (rv && rv.status === "pending" && rv.items.length) {
      cards.push(`<div class="today-card"><div class="main"><div class="dn-eyebrow">Weekly review</div><div class="head">Your week is ready to review</div>
        <div class="pts"><span${rtl(rv.headline)}>${esc(rv.headline)}</span><span>${rv.items.length} items to decide</span></div></div>
        <div class="acts"><button type="button" class="dn-pill" data-open-review>Review</button></div></div>`);
    }
    host.innerHTML = cards.join("");
    host.classList.toggle("hidden", !cards.length);
    icons();
  }

  window.DanaToday = { show: showToday };

  function init() { initReview(); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
