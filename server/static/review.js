/* The weekly review as a full-screen moment (core screen `review`, `#review`) + the Today strip.
 *
 *   GET  /api/review/latest · POST /api/review/generate · POST /api/review/{id}/apply | /dismiss
 *   POST /api/undo/{id} (one applied change) · GET /api/briefing/today (the strip)
 *   POST /api/chat/context {kind: "review", id}
 * The flow (server/docs/web-design.md, "Moments"): Dana's headline; "Needs your OK", one question per proposal that
 * deletes or commits to something, never applied without a yes; "Dana will", the rest by what happens to it, one row
 * per verb that unfolds into its items, each with its change as one control (a menu of the allowed actions; a dated
 * one opens the date picker, a group move the groups); what stays as it is; the week (finished, spending, the coming
 * days). One filled button under everything says exactly what it does. Wide: the questions and the week on the left,
 * what Dana will do on the right. After Apply: what changed, each with its Undo. What it shows is worked out by
 * DanaMoments (static/moments-core.js); the frame (✕, Esc, the hash, snackbars, rows) is DanaMomentKit
 * (static/moments.js). Exposes window.DanaReview = {show, hide} and window.DanaToday = {show(el)}. The Today strip is
 * a core piece: an addon page hosts it with api.piece("today", el) (static/dana.js; the tasks page does).
 */
(() => {
  "use strict";

  const M = window.DanaMoments;
  const K = window.DanaMomentKit;
  const { esc, icon } = K;
  const rtlAttr = (s) => (M.rtl(s) ? ' dir="auto"' : "");

  // ======================= Weekly review =======================
  const R = { review: null, edits: {}, busy: false, visible: false, state: "idle", error: "", open: new Set(), day: null, undone: new Set() };
  let $r = {};

  const item = (it) => M.withEdits(it, R.edits);
  const base = (ref) => R.review.items.find((i) => i.ref === ref);
  const group = (rows) => `<ul class="dn-group">${rows}</ul>`;

  /** The change of an item as one control (its menu holds every allowed action) and its hidden date picker. */
  function controlHtml(it, quiet) {
    const btn = quiet
      ? `<button type="button" class="dn-overflow" data-change="${esc(it.ref)}" aria-haspopup="menu" aria-expanded="false" aria-label="Something else for ${esc(it.title)}" title="Something else">${icon("more-horizontal")}</button>`
      : `<button type="button" class="rv-change" data-change="${esc(it.ref)}" aria-haspopup="menu" aria-expanded="false" aria-label="${esc(M.changeLabel(it))}: ${esc(it.title)}. Change it"><span>${esc(M.changeLabel(it))}</span>${icon("chevron-down")}</button>`;
    return `<span class="rv-ctl">${btn}<input type="date" class="rv-date" data-date="${esc(it.ref)}" value="${esc(it.due_date || "")}" min="${esc(M.isoDay(new Date()))}" tabindex="-1" aria-hidden="true"></span>`;
  }

  function itemHtml(it, titled = true) {
    const facts = M.factsLine(it);
    const on = M.isOn(it);
    return `<li class="dn-item rv-item${on ? "" : " off"}"><span class="dn-item-text">
        ${titled ? `<span class="dn-item-title" dir="auto">${esc(it.title)}</span>` : ""}
        ${it.reason ? `<span class="dn-item-sub" dir="auto">${esc(it.reason)}</span>` : ""}
        ${facts ? `<span class="dn-item-sub mute" dir="auto">${esc(facts)}</span>` : ""}</span>${controlHtml(it)}</li>`;
  }

  function askHtml(it) {
    const q = M.question(base(it.ref)), ic = it.type === "saving" ? "piggy-bank" : q.danger ? "trash-2" : "circle-help";
    if (it.answer !== null) {
      return K.row({ icon: it.answer ? ic : "minus", title: it.title, lines: [M.willDo(it)], off: !it.answer,
                     trail: `<button type="button" class="btn-text" data-reopen="${esc(it.ref)}" aria-label="Change: ${esc(it.title)}">Change</button>` });
    }
    const facts = M.factsLine(it);
    return `<li class="dn-item rv-ask"><span class="mo-icon ${q.danger ? "bad" : "warm"}">${icon(ic)}</span><div class="dn-item-text">
        <span class="dn-item-title" dir="auto">${esc(q.text)}</span>
        ${it.reason ? `<span class="dn-item-sub" dir="auto">${esc(it.reason)}</span>` : ""}${facts ? `<span class="dn-item-sub mute" dir="auto">${esc(facts)}</span>` : ""}
        <div class="rv-answers"><button type="button" class="${q.danger ? "btn-destructive-outline" : "btn-tonal"}" data-yes="${esc(it.ref)}" aria-label="${esc(q.yes)}: ${esc(it.title)}">${esc(q.yes)}</button>
          <button type="button" class="btn-text" data-no="${esc(it.ref)}" aria-label="${esc(q.no)}: ${esc(it.title)}">${esc(q.no)}</button>${controlHtml(it, true)}</div></div></li>`;
  }

  function asksHtml(plan) {
    if (!plan.ask.length) return "";
    const open = plan.ask.filter((i) => i.answer === null).length;
    return K.section("asks", "Needs your OK", group(plan.ask.map(askHtml).join("")), open ? String(open) : "", true);
  }

  function changesHtml(plan) {
    const rows = plan.groups.map((g) => {
      const open = R.open.has(g.key);
      return K.fold(g.key, g, open) + (open ? g.items.map((i) => itemHtml(i, !g.one)).join("") : "");
    }).join("");
    const stays = [...plan.kept.map((i) => i.title), ...plan.leftOut];
    const open = R.open.has("kept"), changed = plan.kept.filter(M.isOn).length;
    const kept = !stays.length ? "" : group(K.fold("kept", { icon: "pin", title: stays.length === 1 ? "1 stays as it is" : `${stays.length} stay as they are`,
                                                             sub: (changed ? `${changed} changed · ` : "") + stays.join(" · ") }, open)
      + (open ? plan.kept.map((i) => itemHtml(i)).join("") + plan.leftOut.map((t) => `<li class="dn-item rv-item off"><span class="dn-item-text"><span class="dn-item-title" dir="auto">${esc(t)}</span><span class="dn-item-sub">No change to suggest</span></span></li>`).join("") : ""));
    return rows ? K.section("will", "Dana will", group(rows) + kept) : kept;
  }

  function weekHtml(rv) {
    const w = M.weekView(rv), rows = [];
    if (w.done) {
      const open = R.open.has("done"), can = w.done.titles.length > 0;
      rows.push(can ? K.fold("done", { icon: "circle-check", title: w.done.title, sub: w.done.sub }, open) : K.row({ icon: "circle-check", title: w.done.title, lines: [w.done.sub] }));
      if (can && open) rows.push(`<li class="rv-titles"><ul>${w.done.titles.map((t) => `<li dir="auto">${esc(t)}</li>`).join("")}${w.done.more ? `<li class="mute">and ${w.done.more} more</li>` : ""}</ul></li>`);
    }
    if (w.money) {
      const m = w.money, pct = (v) => `${(v * 100).toFixed(1)}%`;
      rows.push(`<li class="dn-item mo-row rv-money"><span class="mo-icon">${icon("banknote")}</span><div class="dn-item-text"><span class="dn-item-title">${esc(m.title)}</span>
          ${m.sub ? `<span class="dn-item-sub">${esc(m.sub)}</span>` : ""}
          <span class="rv-bar" aria-hidden="true"><span class="rv-bar-track"><span style="width:${pct(m.fill)}"></span></span>${m.mark !== null ? `<span class="rv-bar-mark" style="inset-inline-start:calc(${pct(m.mark)} - 2px)" title="A usual week"></span>` : ""}</span>
          ${m.top ? `<span class="dn-item-sub" dir="auto">${esc(m.top)}</span>` : ""}</div></li>`);
    }
    let next = "";
    if (w.days.length) {
      const day = w.days.find((d) => d.date === R.day) || w.days.find((d) => d.date === w.busiest) || w.days.find((d) => d.count) || w.days[0];
      const bars = w.days.map((d) => `<button type="button" class="rv-day" data-day="${esc(d.date)}" aria-pressed="${d === day}" aria-label="${esc(d.label)}: ${d.count} ${d.count === 1 ? "event" : "events"}">
          <span class="rv-day-n">${d.count}</span><span class="rv-day-bar" style="height:${Math.round(4 + 64 * d.height)}px"></span><span class="rv-day-name">${esc(d.weekday)}</span></button>`).join("");
      next = K.section("next", "Next week", `<div class="rv-days-room"><div class="rv-days" role="group" aria-label="The days of next week">${bars}</div>
          <div aria-live="polite"><p class="rv-day-title">${esc(day.label)}${day.date === w.busiest ? " · the busiest" : ""}</p>
          ${day.count ? `<ul class="rv-day-list">${day.titles.map((t) => `<li dir="auto">${esc(t)}</li>`).join("")}${day.more ? `<li class="mute">and ${day.more} more</li>` : ""}</ul>` : `<p class="rv-day-list mute">Nothing planned</p>`}</div></div>`,
                       `${w.events} ${w.events === 1 ? "event" : "events"}`);
    }
    return (rows.length ? K.section("week", "Your week", group(rows.join(""))) : "") + next;
  }

  const headHtml = (rv, title, lines) => `<header class="mo-head"><p class="mo-kicker">Your week · ${esc(M.weekTitle(rv.week))}</p>
      <h1 class="mo-headline" tabindex="-1" dir="auto">${esc(title)}</h1>${lines.filter(Boolean).map((l) => `<p class="mb-sub" dir="auto">${esc(l)}</p>`).join("")}</header>`;
  const cols = (a, b) => (K.wide() && a && b ? `<div class="mo-cols even"><div class="mo-col">${a}</div><div class="mo-col">${b}</div></div>` : `<div class="mo-col">${a}${b}</div>`);

  function dockHtml(rv, plan) {
    const n = M.changeCount(rv, R.edits), open = plan.ask.filter((i) => i.answer === null).length;
    const note = !open ? "" : open === 1 ? "1 unanswered stays as it is" : `${open} unanswered stay as they are`;
    return `<div class="rv-dock-inner">${note ? `<p>${note}</p>` : ""}<button type="button" class="btn-primary rv-apply-btn" data-apply ${R.busy || !n ? "disabled" : ""}>${R.busy ? "Applying…" : esc(M.applyLabel(rv, R.edits))}</button></div>`;
  }

  function finishedHtml(rv) {
    const v = M.resultView(rv);
    const rows = v.rows.map((x) => {
      const back = R.undone.has(x.ref);
      return K.row({ icon: back ? "undo-2" : x.state === "ok" ? "check" : x.state === "failed" ? "circle-alert" : "minus", accent: x.state === "ok" && !back, bad: x.state === "failed",
                     off: back, title: x.title, lines: [back ? "Undone" : x.text],
                     trail: x.undo && !back ? `<button type="button" class="btn-text" data-undo="${esc(x.undo)}" data-undo-ref="${esc(x.ref)}" aria-label="Undo: ${esc(x.title)}">Undo</button>` : "" });
    }).join("");
    return headHtml(rv, v.title, [v.line]) + `<div class="mb-acts"><button type="button" class="btn-tonal" data-close>Close</button><button type="button" class="btn-text" data-generate>Make a new review</button></div>`
      + cols(rows ? K.section("made", "What changed", group(rows)) : "", weekHtml(rv));
  }

  function render() {
    if (!$r.root) return;
    const rv = R.review;
    $r.title.textContent = "Weekly review";
    $r.dock.innerHTML = "";
    $r.panel.classList.remove("rv-has-dock");
    const say = (title, line, act) => `<header class="mo-head"><h1 class="mo-headline" tabindex="-1">${title}</h1><p class="mb-sub" dir="auto">${line}</p>${act ? `<div class="mb-acts">${act}</div>` : ""}</header>`;
    if (R.state === "loading" || R.state === "idle") {
      $r.root.innerHTML = `<div class="mb-skel" aria-hidden="true"><div class="mb-skel-line short dn-shimmer"></div><div class="mb-skel-line big dn-shimmer"></div><div class="mb-skel-card dn-shimmer"></div></div><p class="nav-sr-only" role="status">Loading the review</p>`;
      return;
    }
    if (R.state === "generating") {
      $r.root.innerHTML = `<div role="status">${say("Looking at your week…", "Dana is reading your reminders, suggestions and people. This takes a few seconds.")}</div><div class="mb-skel-card dn-shimmer"></div>`;
      return;
    }
    if (R.state === "error" && !rv) {
      $r.root.innerHTML = say("The review couldn't be loaded", esc(R.error), `<button type="button" class="btn-tonal" data-retry>Try again</button>`);
      return;
    }
    if (!rv) {
      $r.root.innerHTML = say("No review yet", "Dana makes one every Saturday evening: what you finished, what's stuck, and a change to propose for each.",
                              `<button type="button" class="btn-primary" data-generate>Make one now</button>`);
      return;
    }
    if (rv.status !== "pending") { K.paint($r.root, finishedHtml(rv)); return; }
    const plan = M.reviewPlan(rv, R.edits);
    const head = headHtml(rv, rv.headline || "Your week", rv.summary || []);
    const asks = asksHtml(plan), changes = changesHtml(plan), week = weekHtml(rv);
    if (!asks && !changes) {
      K.paint($r.root, head + `<p class="mb-sub">Nothing to decide this week: your list is in good shape.</p><div class="mb-acts"><button type="button" class="btn-tonal" data-apply>Done</button></div>` + cols(week, ""));
      return;
    }
    K.paint($r.root, head + (K.wide() ? (changes ? cols(asks + week, changes) : cols(asks, week)) : cols(asks + changes, week)));
    $r.dock.innerHTML = dockHtml(rv, plan);
    $r.panel.classList.add("rv-has-dock");
  }

  async function load() {
    R.state = "loading";
    render();
    try {
      R.review = (await K.api("/api/review/latest")).review;
      R.edits = {};
      R.open = new Set();
      R.undone = new Set();
      R.day = null;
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
      R.open = new Set();
      R.undone = new Set();
      R.day = null;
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
      const res = await K.api(`/api/review/${encodeURIComponent(R.review.id)}/apply`, { body: M.applyBody(R.review, R.edits) });
      // Only this answer says how to undo each change; the edits name what was chosen.
      const chosen = R.review.items.map(item);
      R.review = { ...R.review, status: "applied", items: chosen, result: { applied: res.applied, failed: res.failed, items: res.items || [] } };
      R.open = new Set();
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

  /** The edit of item `ref` changes. */
  function edit(ref, change) {
    R.edits[ref] = { ...(R.edits[ref] || {}), ...change };
    render();
  }

  /** The user's answer to a question; null asks again. */
  function answer(ref, yes) {
    if (yes === null) { delete R.edits[ref]; render(); } else edit(ref, yes ? { action: base(ref).action, enabled: true } : { action: "keep", enabled: false });
  }

  async function undoChange(id, ref) {
    try {
      await K.api(`/api/undo/${encodeURIComponent(id)}`, { body: {} });
      R.undone.add(ref);
      render();
    } catch (e) { K.toast($r.toast, `Couldn't undo: ${e.message}`, null, { sticky: true }); }
  }

  function pickAction(ref, action) {
    const now = new Date();
    R.edits[ref] = M.pickAction(base(ref), R.edits[ref], action, M.isoDay(now), now.getDay(), R.review.groups);
    render();
    if (M.DATED.includes(action)) openDate(ref);
    else if (action === "move_group" && (R.review.groups || []).length > 1) setTimeout(() => groupMenu(ref), 0);
  }

  const find = (name, ref) => $r.root.querySelector(`[data-${name}="${CSS.escape(ref)}"]`);

  function openDate(ref) {
    const input = find("date", ref);
    if (!input) return;
    try { input.showPicker(); } catch (_) { input.focus(); }
  }

  function groupMenu(ref) {
    const btn = find("change", ref) || find("reopen", ref);
    const it = item(base(ref));
    window.Dana?.menu(btn, (R.review.groups || []).map((g) => ({
      label: g, icon: "folder", hint: g === it.group ? "Chosen" : "", onSelect: () => edit(ref, { action: "move_group", group: g, enabled: true }),
    })), { label: "Move to which group" });
  }

  function changeMenu(btn, ref) {
    const it = item(base(ref));
    const acts = it.actions && it.actions.length ? it.actions : ["keep"];
    const items = acts.map((a) => ({ label: M.actionLabel(a), icon: M.actionIcon(a), danger: a === "delete",
                                     hint: a === it.action ? "Chosen" : "", onSelect: () => pickAction(ref, a) }));
    if (M.DATED.includes(it.action)) items.push(null, { label: "Change the date…", icon: "calendar-days", onSelect: () => openDate(ref) });
    if (it.action === "move_group") items.push(null, { label: "Change the group…", icon: "folder-input", onSelect: () => setTimeout(() => groupMenu(ref), 0) });
    window.Dana?.menu(btn, items, { label: `What to do with ${it.title}` });
  }

  function initReview() {
    $r = { panel: document.getElementById("panel-review"), root: document.getElementById("rv-root"), scroll: document.getElementById("rv-scroll"),
           title: document.getElementById("rv-bar-title"), dock: document.getElementById("rv-dock"), toast: document.getElementById("rv-toast") };
    if (!$r.root) return;
    $r.root.addEventListener("change", (ev) => {
      const ref = ev.target.dataset.date;
      if (ref && ev.target.value) edit(ref, { due_date: ev.target.value, enabled: true });
    });
    const onClick = (ev) => {
      const b = ev.target.closest("button");
      if (!b) return;
      const d = b.dataset;
      if ("generate" in d) return generate();
      if ("retry" in d) return load();
      if ("close" in d) return K.close();
      if ("apply" in d) return apply();
      if (d.undo) return undoChange(d.undo, d.undoRef);
      if (d.fold) { if (!R.open.delete(d.fold)) R.open.add(d.fold); return render(); }
      if (d.day) { R.day = d.day; return render(); }
      if (d.yes) return answer(d.yes, true);
      if (d.no) return answer(d.no, false);
      if (d.reopen) return answer(d.reopen, null);
      if (d.change) changeMenu(b, d.change);
    };
    $r.root.addEventListener("click", onClick);
    $r.dock.addEventListener("click", onClick);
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
