/* Loops — what is waiting on the user and what they are waiting on (the phone addon's page, Dana.panel,
 * static/dana.js; docs/notifications.md, "Open loops"). Opened from the Board's "Loops" button, from Now's
 * Open loops section ("All loops": ref type "loops") or with a loop's id (ref type "loop").
 *
 * Views: Waiting on you · Waiting on them · Snoozed · Done · Dismissed. A row: the dot (ember: on you, sky:
 * on them), the title, one muted line (who · app · age · due · "done?"), one visible action (Done; Restore in
 * the closed views) and the "⋯" menu (Snooze until tomorrow / for a week, Dismiss, Not done yet, Restore).
 * Every action has an Undo (toast).
 *
 *   GET  /api/loops?state=&direction=      (+ counts)
 *   POST /api/loops/{id}/act {action, minutes?, until?}   → {loop, message, undo_id}
 *   POST /api/undo/{undo_id}
 */
(() => {
  "use strict";

  const VIEWS = [
    { id: "me", label: "Waiting on you", state: "open", direction: "waiting_on_me", count: "waiting_on_me" },
    { id: "them", label: "Waiting on them", state: "open", direction: "waiting_on_them", count: "waiting_on_them" },
    { id: "snoozed", label: "Snoozed", state: "snoozed", count: "snoozed" },
    { id: "done", label: "Done", state: "done", count: "done" },
    { id: "dismissed", label: "Dismissed", state: "dismissed", count: "dismissed" },
  ];
  const CLOSED_BY = { you: "by you", reply: "you replied", call: "you spoke", expired: "expired" };
  const S = { view: "me", loops: [], counts: {}, focus: null, undo: null };
  let A = null;
  let root = null;
  let toastTimer = null;
  const $ = (id) => root.querySelector(`#${id}`);
  const esc = (s) => A.esc(s);

  function ago(iso) {
    const t = new Date(iso || "").getTime();
    if (!t) return "";
    const m = Math.max(0, Math.round((Date.now() - t) / 60000));
    if (m < 60) return `${m} min ago`;
    const h = Math.round(m / 60);
    return h < 48 ? `${h} h ago` : `${Math.round(h / 24)} days ago`;
  }

  function line(l) {
    const bits = [];
    if (l.who && !String(l.title).includes(l.who)) bits.push(l.who);
    if (l.app) bits.push(l.app);
    if (l.count > 1) bits.push(`${l.count} calls`);
    bits.push(ago(l.opened_at));
    if (l.deadline) bits.push(`due ${l.deadline}`);
    if (l.state === "snoozed" && l.snoozed_until) bits.push(`back ${new Date(l.snoozed_until).toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit" })}`);
    if ((l.state === "done" || l.state === "dismissed") && l.closed_by) bits.push(CLOSED_BY[l.closed_by] || l.closed_by);
    if (l.proposal) bits.push(`${l.proposal} — done?`);
    return bits.filter(Boolean).join(" · ");
  }

  function row(l) {
    const open = l.state === "open" || l.state === "snoozed";
    const pill = open ? "Done" : "Restore";
    return `<div class="lp-row dn-row${S.focus === l.id ? " selected" : ""}" data-id="${esc(l.id)}">
      <span class="lp-dot ${l.direction === "waiting_on_me" ? "me" : "them"}"></span>
      <div class="lp-text"><div class="lp-title" dir="auto">${esc(l.title)}</div>
        <div class="lp-line" dir="auto">${esc(line(l))}</div>
        ${l.detail ? `<div class="lp-detail" dir="auto">${esc(l.detail)}</div>` : ""}</div>
      <button class="dn-pill small" data-act="${open ? "done" : "restore"}">${pill}</button>
      <button class="dn-overflow" aria-haspopup="menu" aria-expanded="false" title="More"><i data-lucide="more-horizontal"></i></button>
    </div>`;
  }

  function draw() {
    const view = VIEWS.find((v) => v.id === S.view) || VIEWS[0];
    $("lp-views").innerHTML = VIEWS.map((v) => `<button class="chip${v.id === S.view ? " active" : ""}" data-view="${v.id}">${esc(v.label)} <span class="n">${S.counts[v.count] || 0}</span></button>`).join("");
    const empty = { me: "Nothing is waiting on you.", them: "You're not waiting on anyone.", snoozed: "Nothing snoozed.",
                    done: "Nothing done yet.", dismissed: "Nothing dismissed." }[view.id];
    $("lp-list").innerHTML = S.loops.length ? S.loops.map(row).join("")
      : `<div class="ibx-empty"><i data-lucide="check-circle-2"></i><strong>${esc(empty)}</strong>Loops show two hours after a question, a missed call or a promise, and clear themselves when you reply or talk.</div>`;
    const c = S.counts;
    $("lp-kicker").textContent = `${c.waiting_on_me || 0} on you · ${c.waiting_on_them || 0} on others`;
    A.icons();
  }

  async function load() {
    const view = VIEWS.find((v) => v.id === S.view) || VIEWS[0];
    const qs = new URLSearchParams({ state: view.state, ...(view.direction ? { direction: view.direction } : {}) });
    const r = await A.json("GET", `/api/loops?${qs}`);
    if (r.status !== 200) { A.toast("Couldn't load your loops"); return; }
    S.loops = r.body.loops || [];
    S.counts = r.body.counts || {};
    draw();
  }

  function toast(text, undoId) {
    const el = $("lp-toast");
    el.innerHTML = `<span>${esc(text)}</span>${undoId ? '<button class="ibx-link" id="lp-undo">Undo</button>' : ""}`;
    el.classList.remove("hidden");
    S.undo = undoId || null;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add("hidden"), 5000);
  }

  async function act(id, action, extra) {
    try {
      const r = await A.call(`/api/loops/${encodeURIComponent(id)}/act`, { body: { action, ...(extra || {}) } });
      toast(r.message, r.undo_id);
    } catch (e) {
      A.toast(e.message);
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

  const TEMPLATE = `
    <header class="top-bar">
      <div class="ibx-titles"><span class="top-bar-title">Loops</span><span class="ibx-kicker" id="lp-kicker"></span></div>
      <div class="top-bar-actions">
        <button class="icon-btn" id="lp-refresh" title="Refresh"><i data-lucide="refresh-cw"></i></button>
        <button class="chip" id="lp-board" title="The Inbox"><i data-lucide="inbox" style="width:14px;height:14px"></i><span>Inbox</span></button>
      </div>
    </header>
    <div class="lp-wrap">
      <div class="ibx-views lp-views" id="lp-views"></div>
      <div class="lp-list" id="lp-list"></div>
    </div>
    <div class="lp-toast hidden" id="lp-toast" role="status"></div>`;

  Dana.panel({
    opens: ["loops", "loop"],
    async mount(el, api, arg) {
      A = api;
      if (!root) {
        root = el;
        el.innerHTML = TEMPLATE;
        $("lp-views").addEventListener("click", (e) => {
          const b = e.target.closest("[data-view]");
          if (b) { S.view = b.dataset.view; A.store.set("lp.view", S.view); load(); }
        });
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
        $("lp-board").addEventListener("click", () => A.open("board"));
        $("lp-toast").addEventListener("click", async (e) => {
          if (!e.target.closest("#lp-undo") || !S.undo) return;
          const r = await A.json("POST", `/api/undo/${encodeURIComponent(S.undo)}`);
          $("lp-toast").classList.add("hidden");
          if (r.status !== 200) A.toast("Undo failed");
          await load();
        });
      }
      S.view = A.store.get("lp.view", "me") || "me";
      S.focus = arg && arg !== "open" ? String(arg) : null;
      await load();
    },
  });
})();
