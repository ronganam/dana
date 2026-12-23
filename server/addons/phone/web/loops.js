/* Open loops — what is waiting on the user and what they are waiting on (the phone addon's page, Dana.panel,
 * static/dana.js; docs/notifications.md, "Open loops"). A page under Messages (its back arrow goes there),
 * opened from Messages' Open loops row, the Board, the day's Open loops card ("All loops": ref type "loops")
 * or with a loop's id (ref type "loop").
 *
 * The open view has two sections, Waiting on you and Waiting on them; Snoozed / Done / Dismissed are the
 * other views (a segmented control; a select on a phone). A row: the other person's initials (40 px), the
 * title (dir="auto"), one line (who · app · age · due · "done?"), one visible action (Done; Restore in the
 * closed views) and the "⋯" menu (Snooze until tomorrow / for a week, Dismiss, Not done yet, the person, the
 * call). Every action has an Undo (snackbar). A question with a prepared answer has it under the row, to change and
 * send (static/app-draft.js); what is sent has no Undo.
 *
 *   GET  /api/loops?state=      (+ counts)
 *   POST /api/loops/{id}/act {action, minutes?, until?}   → {loop, message, undo_id}
 *   POST /api/undo/{undo_id}
 */
(() => {
  "use strict";

  const C = () => window.DanaInboxCore;
  const S = { view: "open", loops: [], counts: {}, focus: null, undo: null, loaded: false };
  let A = null;
  let root = null;
  let toastTimer = null;
  const $ = (id) => root.querySelector(`#${id}`);
  const esc = (s) => A.esc(s);

  function row(l) {
    const open = l.state === "open" || l.state === "snoozed";
    const name = l.who || l.app || l.title;
    const h = C().nameHue(name);
    return `<div class="lp-row dn-item${S.focus === l.id ? " selected" : ""}" data-id="${esc(l.id)}">
      <span class="dn-item-lead round lp-av" style="--av:var(--${h}-tint);--av-text:var(--${h}-text)" aria-hidden="true">${esc(C().initials(name))}</span>
      <div class="dn-item-text">
        <div class="dn-item-title lp-title" dir="auto">${esc(l.title)}</div>
        <div class="dn-item-sub lp-line" dir="auto">${esc(C().loopLine(l, Date.now()))}</div>
        ${l.detail ? `<div class="lp-detail${l.draft ? " whole" : ""}" dir="auto">${esc(l.detail)}</div>` : ""}
      </div>
      <div class="dn-item-trail">
        <button type="button" class="dn-pill small" data-act="${open ? "done" : "restore"}">${open ? "Done" : "Restore"}</button>
        <button type="button" class="dn-overflow" aria-haspopup="menu" aria-expanded="false" aria-label="More for ${esc(l.title)}" title="More"><i data-lucide="more-horizontal" aria-hidden="true"></i></button>
      </div>
      ${l.draft ? `<div class="lp-draft">${A.draft.html(l.draft)}</div>` : ""}
    </div>`;
  }

  function draw() {
    const at = A.draft.spot(document.activeElement);
    const views = C().LOOP_VIEWS;
    const label = (v) => `${v.label}${v.count && S.counts[v.count] ? ` · ${S.counts[v.count]}` : ""}`;
    $("lp-views").innerHTML = views.map((v) => `<button type="button" class="dn-seg-btn" data-view="${v.id}" aria-pressed="${v.id === S.view}">${esc(label(v))}</button>`).join("");
    $("lp-select").innerHTML = views.map((v) => `<option value="${v.id}"${v.id === S.view ? " selected" : ""}>${esc(label(v))}</option>`).join("");
    $("lp-kicker").textContent = C().loopKicker(S.counts);
    const secs = C().loopSections(S.loops, S.view);
    const empty = { open: "Nothing is open. A question you did not answer shows here after 15 minutes, a missed call or a promise after two hours. Each clears itself when you reply or talk.",
                    snoozed: "Nothing snoozed.", done: "Nothing done yet.", dismissed: "Nothing dismissed." }[S.view];
    $("lp-list").innerHTML = !S.loaded ? "" : secs.length
      ? secs.map((s) => `<section class="dn-section"><div class="dn-section-head"><h2 class="dn-section-title">${esc(s.title)}</h2><span class="dn-section-meta">${s.loops.length}</span></div>
          <div class="dn-group">${s.loops.map(row).join("")}</div></section>`).join("")
      : `<p class="dn-empty">${esc(empty)}</p>`;
    A.icons();
    if (at) A.draft.focus(at);
  }

  async function load() {
    const view = C().LOOP_VIEWS.find((v) => v.id === S.view) || C().LOOP_VIEWS[0];
    const r = await A.json("GET", `/api/loops?${new URLSearchParams({ state: view.state })}`);
    if (r.status !== 200) { toast("Couldn't load your loops.", null, true); return; }
    S.loops = r.body.loops || [];
    S.counts = r.body.counts || {};
    S.loaded = true;
    draw();
  }

  function toast(text, undoId, error = false) {
    const el = $("lp-toast");
    el.innerHTML = `<span dir="auto">${esc(text)}</span>${undoId ? '<button type="button" id="lp-undo">Undo</button>' : ""}${error ? '<button type="button" id="lp-close">Close</button>' : ""}`;
    el.setAttribute("role", error ? "alert" : "status");
    el.classList.remove("hidden");
    S.undo = undoId || null;
    clearTimeout(toastTimer);
    if (!error) toastTimer = setTimeout(() => el.classList.add("hidden"), undoId ? 8000 : 4000);
  }

  async function act(id, action, extra) {
    const el = root.querySelector(`.lp-row[data-id="${CSS.escape(id)}"]`);
    try {
      const req = A.call(`/api/loops/${encodeURIComponent(id)}/act`, { body: { action, ...(extra || {}) } });
      if (el && A.motion) await A.motion.complete(el);
      const r = await req;
      toast(r.message || "Done", r.undo_id);
    } catch (e) {
      toast(`Couldn't change it: ${e.message}`, null, true);
    }
    await load();
  }

  function menu(btn, l) {
    const open = l.state === "open" || l.state === "snoozed";
    A.menu(btn, [
      open ? { label: "Snooze until tomorrow", icon: "alarm-clock", onSelect: () => act(l.id, "snooze") } : null,
      open ? { label: "Snooze for a week", icon: "calendar", onSelect: () => act(l.id, "snooze", { minutes: 7 * 24 * 60 }) } : null,
      open && l.proposal ? { label: "Not done yet", icon: "rotate-ccw", onSelect: () => act(l.id, "keep") } : null,
      open ? { label: "Dismiss", icon: "x", onSelect: () => act(l.id, "dismiss") } : null,
      !open ? { label: "Back to open", icon: "rotate-ccw", onSelect: () => act(l.id, "restore") } : null,
      l.person_id ? { label: "Open the person", icon: "user", onSelect: () => A.open("people", l.person_id) } : null,
      l.source === "call" && l.source_id ? { label: "Open the call", icon: "phone", onSelect: () => A.open("calls", l.source_id) } : null,
    ].filter(Boolean), { label: "Loop actions" });
  }

  function setView(id) {
    if (S.view === id) return;
    S.view = id;
    A.store.set("lp.view2", id);
    S.loaded = false;
    draw();
    load();
  }

  const TEMPLATE = `
    <header class="top-bar page-header">
      <button type="button" class="icon-btn dn-back" id="lp-back" aria-label="Back to Messages" title="Back to Messages"><i data-lucide="arrow-left"></i></button>
      <div class="ibx-titles"><h1 class="top-bar-title">Open loops</h1><span class="ibx-kicker" id="lp-kicker"></span></div>
      <div class="top-bar-actions">
        <button type="button" class="icon-btn" id="lp-refresh" title="Refresh"><i data-lucide="refresh-cw"></i></button>
      </div>
    </header>
    <div class="lp-wrap">
      <div class="lp-views-row">
        <div class="dn-seg lp-views" id="lp-views" role="group" aria-label="Show"></div>
        <select class="form-control lp-select" id="lp-select" aria-label="Show"></select>
      </div>
      <div class="lp-list" id="lp-list"></div>
    </div>
    <div class="ibx-toast hidden" id="lp-toast" role="status" aria-live="polite"></div>`;

  Dana.panel({
    scripts: ["inbox-core.js"],
    opens: ["loops", "loop"],
    async mount(el, api, arg) {
      A = api;
      if (!root) {
        root = el;
        el.innerHTML = TEMPLATE;
        $("lp-views").addEventListener("click", (e) => { const b = e.target.closest("[data-view]"); if (b) setView(b.dataset.view); });
        $("lp-select").addEventListener("change", (e) => setView(e.target.value));
        $("lp-list").addEventListener("click", (e) => {
          const r = e.target.closest(".lp-row");
          if (!r) return;
          const l = S.loops.find((x) => x.id === r.dataset.id);
          if (!l) return;
          const pill = e.target.closest("[data-act]");
          if (pill) { act(l.id, pill.dataset.act); return; }
          const more = e.target.closest(".dn-overflow");
          if (more) menu(more, l);
        });
        $("lp-refresh").addEventListener("click", load);
        document.addEventListener("dana:draft", (e) => {
          if (!A.visible()) return;
          if (e.detail.message) toast(e.detail.message);
          load();
        });
        $("lp-back").addEventListener("click", () => A.open("inbox"));
        $("lp-toast").addEventListener("click", async (e) => {
          if (e.target.closest("#lp-close")) { $("lp-toast").classList.add("hidden"); return; }
          if (!e.target.closest("#lp-undo") || !S.undo) return;
          const r = await A.json("POST", `/api/undo/${encodeURIComponent(S.undo)}`);
          $("lp-toast").classList.add("hidden");
          if (r.status !== 200) toast("Couldn't undo: it's too late.", null, true);
          await load();
        });
        A.icons();
      }
      const stored = A.store.get("lp.view2", "open") || "open";
      S.view = C().LOOP_VIEWS.some((v) => v.id === stored) ? stored : "open";
      S.focus = arg && arg !== "open" ? String(arg) : null;
      if (S.focus) S.view = "open";
      draw();
      await load();
    },
  });
})();
