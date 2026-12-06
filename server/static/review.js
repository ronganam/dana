/* The weekly review as a full-screen moment (core screen `review`, `#review`) + the Today strip.
 *
 *   GET  /api/review/latest · POST /api/review/generate · POST /api/review/{id}/apply | /dismiss
 *   GET  /api/briefing/today (the strip)
 *   POST /api/chat/context {kind: "review", id}
 * A guided flow (server/docs/web-design.md, "Moments"): the week in one sentence, Dana's take, the one filled
 * "Apply N changes", then the proposals by section, one row each: the checkbox, the title and why, the change as
 * one tonal control (a menu of the allowed actions; a dated one opens the date picker, a group move the groups).
 * Wide: the week, Apply and the sections with their progress on the left, the chosen section's proposals on the
 * right; a phone: the sections one under another and Apply in a bar at the bottom. After Apply: what changed
 * (and what couldn't); no review: "Make one now". What it shows is worked out by DanaMoments
 * (static/moments-core.js); the frame (✕, Esc, the hash, snackbars) is DanaMomentKit (static/moments.js).
 * Exposes window.DanaReview = {show, hide} and window.DanaToday = {show(el)}. The Today strip is a core piece: an
 * addon page hosts it with api.piece("today", el) (static/dana.js; the tasks page does).
 */
(() => {
  "use strict";

  const M = window.DanaMoments;
  const K = window.DanaMomentKit;
  const { esc } = K;
  const rtlAttr = (s) => (M.rtl(s) ? ' dir="auto"' : "");

  // ======================= Weekly review =======================
  const R = { review: null, edits: {}, busy: false, visible: false, state: "idle", error: "", current: null, seen: new Set() };
  let $r = {};

  const wide = () => window.matchMedia("(min-width: 1000px)").matches;
  const item = (it) => M.withEdits(it, R.edits);
  const icon = (name) => `<i data-lucide="${esc(name)}" aria-hidden="true"></i>`;
  const safeId = (s) => String(s).replace(/[^a-zA-Z0-9_-]/g, "_");

  /** One proposal: the checkbox, the title and why (one line each), the change as one tonal control. */
  function itemHtml(raw) {
    const it = item(raw);
    const on = M.isOn(it);
    const id = `rv-${safeId(it.ref)}`;
    const why = M.whyLine(it);
    return `<li class="dn-item rv-item${on ? "" : " off"}" data-ref="${esc(it.ref)}">
      <span class="rv-check"><input type="checkbox" id="${esc(id)}" data-f="enabled" ${on ? "checked" : ""} aria-label="Apply: ${esc(M.changeLabel(it))}, ${esc(it.title)}"><span class="rv-box" aria-hidden="true">${icon("check")}</span></span>
      <label class="dn-item-text" for="${esc(id)}">
        <span class="dn-item-title rv-one" dir="auto">${esc(it.title)}</span>
        ${why ? `<span class="dn-item-sub" dir="auto">${esc(why)}</span>` : ""}
      </label>
      <span class="rv-ctl">
        <button type="button" class="rv-change" data-change aria-haspopup="menu" aria-expanded="false" title="Change what happens to it">${icon(M.actionIcon(it.action))}<span>${esc(M.changeLabel(it))}</span>${icon("chevron-down")}</button>
        <input type="date" class="rv-date" data-f="due_date" value="${esc(it.due_date || "")}" min="${esc(M.isoDay(new Date()))}" tabindex="-1" aria-hidden="true">
      </span>
    </li>`;
  }

  function sectionHtml(g, i, opts = {}) {
    const st = M.sectionState(g, R.edits, R.seen);
    const all = st.on === st.total;
    return `<section class="dn-section rv-section" aria-labelledby="rv-s${i}" data-section="${esc(g.key)}">
        <div class="dn-section-head rv-section-head">
          <h2 class="dn-section-title" id="rv-s${i}">${esc(g.title)}</h2>
          <span class="dn-section-meta">${st.on} of ${st.total}${g.more ? ` · ${g.more} more next time` : ""}</span>
          <button type="button" class="btn-text rv-all" data-all="${all ? "none" : "all"}" data-key="${esc(g.key)}">${all ? "Clear" : "Choose all"}</button>
        </div>
        <ul class="dn-group rv-list">${g.items.map(itemHtml).join("")}</ul>
        ${opts.next ? `<div class="rv-next"><button type="button" class="btn-tonal" data-goto="${esc(opts.next.key)}"><span>Next: ${esc(opts.next.title)}</span>${icon("arrow-right")}</button></div>` : ""}
        ${opts.last ? `<p class="rv-last">That's every section. Apply when the choices look right.</p>` : ""}
      </section>`;
  }

  function weekHtml(rv) {
    const take = [rv.headline, ...(rv.summary || [])].filter(Boolean);
    const nw = M.nextWeekLine(rv.next_week);
    return `<div class="rv-week">
        <p class="rv-kicker">${esc(M.weekTitle(rv.week))}</p>
        <h1 class="rv-sentence" tabindex="-1">${esc(M.weekSentence(rv.stats))}</h1>
        ${take.length || nw ? `<ul class="rv-take">${take.map((x) => `<li dir="auto">${esc(x)}</li>`).join("")}${nw ? `<li>${esc(nw)}</li>` : ""}</ul>` : ""}
      </div>`;
  }

  function applyHtml(n, where) {
    return `<div class="rv-apply rv-apply-${where}">
        <button type="button" class="btn-primary rv-apply-btn" data-apply ${R.busy || !n ? "disabled" : ""}>${R.busy ? "Applying…" : n ? `Apply ${n} ${n === 1 ? "change" : "changes"}` : "Nothing chosen"}</button>
        <button type="button" class="btn-text" data-dismiss ${R.busy ? "disabled" : ""}>Skip this week</button>
      </div>`;
  }

  function navHtml(groups) {
    const seenCount = groups.filter((g) => R.seen.has(g.key)).length;
    const rows = groups.map((g, i) => {
      const st = M.sectionState(g, R.edits, R.seen);
      const cur = g.key === R.current;
      return `<button type="button" class="dn-item rv-nav-row${cur ? " selected" : ""}" data-goto="${esc(g.key)}" ${cur ? 'aria-current="step"' : ""}>
          <span class="dn-item-lead round rv-step${st.done ? " done" : ""}">${st.done ? icon("check") : `<span>${i + 1}</span>`}</span>
          <span class="dn-item-text"><span class="dn-item-title">${esc(g.title)}</span><span class="dn-item-sub">${st.on} of ${st.total} chosen</span></span>
          <span class="dn-item-trail">${icon("chevron-right")}</span>
        </button>`;
    }).join("");
    return `<section class="dn-section rv-nav" aria-labelledby="rv-nav-h">
        <div class="dn-section-head"><h2 class="dn-section-title" id="rv-nav-h">Sections</h2><span class="dn-section-meta">${seenCount} of ${groups.length} looked at</span></div>
        <div class="dn-group">${rows}</div></section>`;
  }

  function finishedHtml(rv) {
    const v = M.resultView(rv);
    const rows = (list, bad) => list.map((x) => `<li class="dn-item"><span class="dn-item-lead round ${bad ? "rv-lead-bad" : "rv-lead-ok"}">${icon(bad ? "circle-x" : "check")}</span>
        <span class="dn-item-text"><span class="dn-item-title rv-one" dir="auto">${esc(x.title)}</span><span class="dn-item-sub${bad ? " rv-bad" : ""}" dir="auto">${esc(x.text)}</span></span></li>`).join("");
    return `<div class="rv-done">
        <p class="rv-kicker">${esc(M.weekTitle(rv.week))}</p>
        <h1 class="rv-sentence" tabindex="-1">${esc(v.title)}</h1>
        ${v.line ? `<p class="rv-done-line">${esc(v.line)}</p>` : ""}
        ${v.made.length ? `<section class="dn-section" aria-labelledby="rv-made-h"><div class="dn-section-head"><h2 class="dn-section-title" id="rv-made-h">What changed</h2><span class="dn-section-meta">${v.made.length}</span></div><ul class="dn-group">${rows(v.made, false)}</ul></section>` : ""}
        ${v.failed.length ? `<section class="dn-section" aria-labelledby="rv-fail-h"><div class="dn-section-head"><h2 class="dn-section-title" id="rv-fail-h">Couldn't be made</h2><span class="dn-section-meta warm">${v.failed.length}</span></div><ul class="dn-group">${rows(v.failed, true)}</ul></section>` : ""}
        <div class="rv-done-acts"><button type="button" class="btn-primary" data-close>Close</button><button type="button" class="btn-text" data-generate>Make a new review</button></div>
      </div>`;
  }

  function render() {
    if (!$r.root) return;
    const rv = R.review;
    $r.title.textContent = rv ? `Weekly review · ${M.weekTitle(rv.week)}` : "Weekly review";
    $r.dock.innerHTML = "";
    $r.panel.classList.remove("rv-has-dock");
    if (R.state === "loading" || R.state === "idle") {
      $r.root.innerHTML = `<div class="rv-solo" aria-hidden="true"><div class="mb-skel-line short dn-shimmer"></div><div class="mb-skel-line big dn-shimmer"></div><div class="mb-skel-card dn-shimmer"></div></div><p class="nav-sr-only" role="status">Loading the review</p>`;
      return;
    }
    if (R.state === "generating") {
      $r.root.innerHTML = `<div class="rv-solo"><p class="rv-kicker">Weekly review</p><h1 class="rv-sentence">Looking at your week…</h1>
          <p class="rv-done-line" role="status">Dana is reading your reminders, suggestions and people. This takes a few seconds.</p><div class="mb-skel-card dn-shimmer"></div></div>`;
      return;
    }
    if (R.state === "error" && !rv) {
      $r.root.innerHTML = `<div class="rv-solo"><h1 class="rv-sentence">The review couldn't be loaded.</h1><p class="rv-done-line" dir="auto">${esc(R.error)}</p>
          <div class="rv-done-acts"><button type="button" class="btn-tonal" data-retry>Try again</button></div></div>`;
      return;
    }
    if (!rv) {
      $r.root.innerHTML = `<div class="rv-solo"><p class="rv-kicker">Weekly review</p><h1 class="rv-sentence" tabindex="-1">No review yet.</h1>
          <p class="rv-done-line">Dana makes one every Saturday evening: what you finished, what's stuck, and a change to propose for each.</p>
          <div class="rv-done-acts"><button type="button" class="btn-primary" data-generate>Make one now</button></div></div>`;
      return;
    }
    if (rv.status !== "pending") {
      $r.root.innerHTML = finishedHtml(rv);
      K.icons();
      return;
    }
    const groups = M.sectionsOf(rv);
    const n = M.changeCount(rv, R.edits);
    if (!groups.length) {
      $r.root.innerHTML = `<div class="rv-solo">${weekHtml(rv)}<p class="rv-done-line">Nothing to decide this week: your list is in good shape.</p>
          <div class="rv-done-acts"><button type="button" class="btn-primary" data-apply>Done</button></div></div>`;
      return;
    }
    if (!groups.some((g) => g.key === R.current)) R.current = groups[0].key;
    if (wide()) {
      const i = groups.findIndex((g) => g.key === R.current);
      const g = groups[i];
      $r.root.innerHTML = `<div class="rv-grid">
          <aside class="rv-side">${weekHtml(rv)}${applyHtml(n, "side")}${navHtml(groups)}</aside>
          <div class="rv-main">${sectionHtml(g, i, { next: groups[i + 1], last: i === groups.length - 1 && groups.length > 1 })}</div>
        </div>`;
    } else {
      $r.root.innerHTML = `<div class="rv-stack">${weekHtml(rv)}${groups.map((g, i) => sectionHtml(g, i)).join("")}</div>`;
      $r.dock.innerHTML = `<div class="rv-dock-inner"><span class="rv-dock-count" aria-live="polite">${n ? `${n} ${n === 1 ? "change" : "changes"} chosen` : "Nothing chosen"}</span>${applyHtml(n, "dock")}</div>`;
      $r.panel.classList.add("rv-has-dock");
    }
    K.icons();
  }

  async function load() {
    R.state = "loading";
    render();
    try {
      R.review = (await K.api("/api/review/latest")).review;
      R.edits = {};
      R.seen = new Set();
      R.current = null;
      R.state = "ready";
    } catch (e) {
      R.state = "error";
      R.error = e.message;
    }
    render();
  }

  async function generate() {
    if (R.review && R.review.status === "pending" && Object.keys(R.edits).length
        && !confirm("Make a fresh review now? The choices you made here are replaced.")) return;
    R.state = "generating";
    render();
    try {
      R.review = (await K.api("/api/review/generate", { body: {} })).review;
      R.edits = {};
      R.seen = new Set();
      R.current = null;
      R.state = "ready";
    } catch (e) {
      R.state = R.review ? "ready" : "error";
      R.error = e.message;
      K.toast($r.toast, `Couldn't make the review: ${e.message}`, null, { sticky: true });
    }
    render();
    $r.scroll.scrollTop = 0;
  }

  async function apply() {
    R.busy = true;
    render();
    try {
      await K.api(`/api/review/${encodeURIComponent(R.review.id)}/apply`, { body: M.applyBody(R.review, R.edits) });
      R.review = (await K.api(`/api/review/${encodeURIComponent(R.review.id)}`)).review;
      window.DanaToday?.show();
    } catch (e) {
      K.toast($r.toast, `Couldn't apply the review: ${e.message}`, null, { sticky: true });
    }
    R.busy = false;
    render();
    $r.scroll.scrollTop = 0;
  }

  async function skip() {
    const id = R.review.id;
    try {
      await K.api(`/api/review/${encodeURIComponent(id)}/dismiss`, { body: {} });
      R.review = (await K.api(`/api/review/${encodeURIComponent(id)}`)).review;
      window.DanaToday?.show();
    } catch (e) { K.toast($r.toast, e.message, null, { sticky: true }); }
    render();
  }

  /** The edit of row `ref` changes; `then` runs after the row is drawn again (the date picker). */
  function edit(ref, change) {
    R.edits[ref] = { ...(R.edits[ref] || {}), ...change };
    render();
  }

  function pickAction(ref, action, anchorRef) {
    const base = R.review.items.find((i) => i.ref === ref);
    const now = new Date();
    R.edits[ref] = M.pickAction(base, R.edits[ref], action, M.isoDay(now), now.getDay(), R.review.groups);
    render();
    if (M.DATED.includes(action)) openDate(ref);
    else if (action === "move_group" && (R.review.groups || []).length > 1) setTimeout(() => groupMenu(ref), 0);
  }

  const rowOf = (ref) => [...$r.root.querySelectorAll(".rv-item")].find((r) => r.dataset.ref === ref);

  function openDate(ref) {
    const input = rowOf(ref)?.querySelector(".rv-date");
    if (!input) return;
    try { input.showPicker(); } catch (_) { input.focus(); }
  }

  function groupMenu(ref) {
    const btn = rowOf(ref)?.querySelector("[data-change]");
    const it = item(R.review.items.find((i) => i.ref === ref));
    window.Dana?.menu(btn, (R.review.groups || []).map((g) => ({
      label: g, icon: "folder", hint: g === it.group ? "Chosen" : "", onSelect: () => edit(ref, { action: "move_group", group: g, enabled: true }),
    })), { label: "Move to which group" });
  }

  function changeMenu(btn, ref) {
    const base = R.review.items.find((i) => i.ref === ref);
    const it = item(base);
    const acts = it.actions && it.actions.length ? it.actions : ["keep"];
    const items = acts.map((a) => ({ label: M.actionLabel(a), icon: M.actionIcon(a), danger: a === "delete",
                                     hint: a === it.action ? "Chosen" : "", onSelect: () => pickAction(ref, a) }));
    if (M.DATED.includes(it.action)) items.push(null, { label: "Change the date…", icon: "calendar-days", onSelect: () => openDate(ref) });
    if (it.action === "move_group") items.push(null, { label: "Change the group…", icon: "folder-input", onSelect: () => setTimeout(() => groupMenu(ref), 0) });
    window.Dana?.menu(btn, items, { label: `What to do with ${it.title}` });
  }

  function goTo(key) {
    if (R.current && R.current !== key) R.seen.add(R.current);
    R.current = key;
    render();
    if (wide()) $r.root.querySelector(".rv-main")?.scrollIntoView?.({ block: "nearest" });
    else $r.root.querySelector(`[data-section="${CSS.escape(key)}"]`)?.scrollIntoView?.({ behavior: "smooth", block: "start" });
  }

  function initReview() {
    $r = { panel: document.getElementById("panel-review"), root: document.getElementById("rv-root"), scroll: document.getElementById("rv-scroll"),
           title: document.getElementById("rv-bar-title"), dock: document.getElementById("rv-dock"), toast: document.getElementById("rv-toast") };
    if (!$r.root) return;
    const onChange = (ev) => {
      const row = ev.target.closest(".rv-item");
      const f = ev.target.dataset.f;
      if (!row || !f) return;
      if (f === "enabled") {
        const base = R.review.items.find((i) => i.ref === row.dataset.ref);
        const cur = item(base);
        // Ticking a "keep" proposal picks its first real action.
        if (ev.target.checked && cur.action === "keep") pickAction(row.dataset.ref, (cur.actions || []).find((a) => a !== "keep") || "keep");
        else edit(row.dataset.ref, { enabled: ev.target.checked });
      } else if (f === "due_date" && ev.target.value) edit(row.dataset.ref, { due_date: ev.target.value, enabled: true });
    };
    $r.root.addEventListener("change", onChange);
    $r.root.addEventListener("click", (ev) => {
      const t = ev.target;
      if (t.closest("[data-generate]")) return generate();
      if (t.closest("[data-retry]")) return load();
      if (t.closest("[data-close]")) return K.close();
      if (t.closest("[data-apply]")) return apply();
      if (t.closest("[data-dismiss]")) return skip();
      const ch = t.closest("[data-change]");
      if (ch) return changeMenu(ch, ch.closest(".rv-item").dataset.ref);
      const go = t.closest("[data-goto]");
      if (go) return goTo(go.dataset.goto);
      const all = t.closest("[data-all]");
      if (all) {
        const on = all.dataset.all === "all";
        const g = M.sectionsOf(R.review).find((s) => s.key === all.dataset.key);
        for (const it of (g ? g.items : [])) {
          const cur = item(it);
          if (on && cur.action === "keep") {
            const a = (cur.actions || []).find((x) => x !== "keep");
            if (a) { const now = new Date(); R.edits[it.ref] = M.pickAction(it, R.edits[it.ref], a, M.isoDay(now), now.getDay(), R.review.groups); }
          } else R.edits[it.ref] = { ...(R.edits[it.ref] || {}), enabled: on };
        }
        render();
      }
    });
    $r.dock.addEventListener("click", (ev) => {
      if (ev.target.closest("[data-apply]")) apply();
      else if (ev.target.closest("[data-dismiss]")) skip();
    });
    document.getElementById("rv-close")?.addEventListener("click", K.close);
    document.getElementById("rv-more")?.addEventListener("click", (ev) => {
      const pending = R.review && R.review.status === "pending";
      window.Dana?.menu(ev.currentTarget, [
        R.review ? { label: "Ask Dana about this review", icon: "message-circle", onSelect: askDana } : null,
        { label: "Make a fresh review", icon: "refresh-cw", onSelect: generate },
        pending ? { label: "Skip this week", icon: "skip-forward", onSelect: skip } : null,
      ].filter(Boolean), { label: "More for the review" });
    });
    window.matchMedia("(min-width: 1000px)").addEventListener?.("change", () => { if (R.visible) render(); });
    if (location.hash === "#review") setTimeout(() => window.danaSwitchTab?.("review"), 0);
  }

  async function askDana() {
    if (!R.review) return;
    try {
      const sid = (await K.api("/api/chat/context", { body: { kind: "review", id: R.review.id } })).session_id;
      K.close();
      window.danaOpenSession?.(sid);
    } catch (e) { K.toast($r.toast, e.message); }
  }

  window.DanaReview = {
    show() { R.visible = true; load(); K.opened("review"); },
    hide() { if (R.visible) K.closed("review"); R.visible = false; },
  };

  // ======================= Today strip (a core piece an addon page hosts) =======================
  let todayHost = null;
  const store = (k, v) => { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (_) { return null; } };

  /** Draws the strip into `el` (and keeps drawing there); no `el`: draws again where it was. */
  async function showToday(el) {
    if (el && el !== todayHost) {
      todayHost = el;
      el.classList.add("today-strip");
      el.addEventListener("click", (ev) => {
        const h = ev.target.closest("[data-hide-brief]");
        if (h) { store("today.hidden", h.dataset.hideBrief); showToday(); return; }
        if (ev.target.closest("[data-open-review]")) window.danaSwitchTab?.("review");
        else if (ev.target.closest("[data-open-brief]")) window.danaSwitchTab?.("briefing");
      });
    }
    const host = todayHost;
    if (!host) return;
    const [b, r] = await Promise.all([K.api("/api/briefing/today").catch(() => null), K.api("/api/review/latest").catch(() => null)]);
    const cards = [];
    const brief = b && b.briefing;
    const hour = new Date().getHours();
    if (brief && hour < 14 && store("today.hidden") !== brief.date) {
      cards.push(`<div class="today-card"><div class="main"><div class="dn-eyebrow">This morning</div><div class="head"${rtlAttr(brief.headline)}>${esc(brief.headline)}</div>
        <div class="pts">${brief.points.map((p) => `<span${rtlAttr(p)}>${esc(p)}</span>`).join("")}</div></div>
        <div class="acts"><button type="button" class="dn-pill" data-open-brief>Open</button><button class="dn-overflow" data-hide-brief="${esc(brief.date)}" title="Hide for today" aria-label="Hide the briefing for today"><i data-lucide="x"></i></button></div></div>`);
    }
    const rv = r && r.review;
    if (rv && rv.status === "pending" && rv.items.length) {
      cards.push(`<div class="today-card"><div class="main"><div class="dn-eyebrow">Weekly review</div><div class="head">Your week is ready to review</div>
        <div class="pts"><span${rtlAttr(rv.headline)}>${esc(rv.headline)}</span><span>${rv.items.length} items to decide</span></div></div>
        <div class="acts"><button type="button" class="dn-pill" data-open-review>Review</button></div></div>`);
    }
    host.innerHTML = cards.join("");
    host.classList.toggle("hidden", !cards.length);
    K.icons();
  }

  window.DanaToday = { show: showToday };

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", initReview); else initReview();
})();
