/* The morning briefing as a full-screen moment (core screen `briefing`; `#briefing`, `#briefing/evening`).
 *
 *   GET  /api/briefing/today?edition=morning|evening (&generate=1 makes the morning's)
 *   POST /api/briefing/generate (Make it again)
 *   GET  /api/suggestions?status=pending&source=all · POST /api/suggestions/{id}/accept | /dismiss | /restore
 *   POST /api/undo/{id}
 * Opens from Now's briefing row, the briefing push (core/webpush.py) and the Today strip. Wide: two columns
 * (the greeting, the weather, Dana's headline and points | the day: the timeline, what needs you,
 * suggestions, people, the other sections); a phone: one. What it shows is worked out by DanaMoments
 * (static/moments-core.js); the frame (✕, Esc, the hash, snackbars) is DanaMomentKit (static/moments.js).
 * Exposes window.DanaBriefing = {show(edition), hide}.
 */
(() => {
  "use strict";

  const M = window.DanaMoments;
  const K = window.DanaMomentKit;
  const { esc } = K;
  const S = { asked: null, edition: "morning", b: null, other: null, live: null, state: "idle", error: "", making: false, gone: new Set() };
  let $ = {};

  const fetchEdition = async (ed) => (await K.api(`/api/briefing/today?edition=${ed}`)).briefing;

  async function load(asked) {
    S.asked = asked || null;
    S.state = "loading";
    S.error = "";
    render();
    try {
      const [morning, evening] = await Promise.all([fetchEdition("morning"), fetchEdition("evening").catch(() => null)]);
      S.edition = asked || (evening ? "evening" : "morning");
      S.b = S.edition === "evening" ? evening : morning;
      S.other = S.edition === "evening" ? morning : evening;
      S.live = null;
      S.gone = new Set();
      if (S.b && Number(((S.b.data || {}).suggestions || {}).count) > 0) {
        S.live = await K.api("/api/suggestions?status=pending&source=all&limit=20").catch(() => null);
      }
      S.state = "ready";
      if (S.visible && !asked && S.edition === "evening") K.opened("briefing", "evening");
    } catch (e) {
      S.state = "error";
      S.error = e.message;
    }
    render();
  }

  /** "Make today's briefing": GET …?generate=1 (the morning's; the evening's is made at its time). */
  async function make(again) {
    S.making = true;
    render();
    try {
      const b = again ? (await K.api("/api/briefing/generate", { body: {} })).briefing
        : (await K.api("/api/briefing/today?generate=1")).briefing;
      if (b) { S.b = b; S.edition = "morning"; }
      else K.toast($.toast, "Dana couldn't make a briefing right now.", null, { sticky: true });
    } catch (e) {
      K.toast($.toast, `Couldn't make the briefing: ${e.message}`, null, { sticky: true });
    }
    S.making = false;
    render();
  }

  // ── Drawing ──────────────────────────────────────────────────────────

  const icon = (name) => `<i data-lucide="${esc(name)}" aria-hidden="true"></i>`;
  const auto = () => 'dir="auto"';

  function leadHtml(v) {
    const weather = v.weather ? `<p class="mb-weather">${icon(v.weather.icon)}<span>${esc(v.weather.text)}</span></p>` : "";
    if (!v.made) {
      const missing = v.evening
        ? `<p class="mb-headline mb-missing">Tonight's briefing isn't ready yet.</p>
           <div class="mb-acts">${S.other ? `<button type="button" class="btn-tonal" data-edition="morning">Open this morning's</button>` : ""}</div>`
        : `<p class="mb-headline mb-missing">Your briefing for today isn't made yet.</p>
           <p class="mb-sub">Dana reads your calendar, reminders, Inbox and people, and writes it in a few seconds.</p>
           <div class="mb-acts"><button type="button" class="btn-primary" data-make ${S.making ? "disabled" : ""}>${S.making ? "Making it…" : "Make today's briefing"}</button></div>`;
      return `<div class="mb-lead"><p class="mb-date">${esc(v.dateLine)}</p><h1 class="mb-greet" tabindex="-1">${esc(v.greeting)}</h1>${weather}${missing}</div>`;
    }
    return `<div class="mb-lead">
        <p class="mb-date">${esc(v.dateLine)}</p>
        <h1 class="mb-greet" tabindex="-1">${esc(v.greeting)}</h1>
        ${weather}
        ${v.headline ? `<p class="mb-headline" ${auto(v.headline)}>${esc(v.headline)}</p>` : ""}
        ${v.points.length ? `<ul class="mb-points">${v.points.map((p) => `<li ${auto(p)}>${esc(p)}</li>`).join("")}</ul>` : ""}
        <div class="mb-acts">
          <button type="button" class="btn-primary" data-ask>${icon("message-circle")}<span>Ask Dana about ${v.evening ? "tomorrow" : "today"}</span></button>
        </div>
        ${v.madeAt ? `<p class="mb-made">${esc(v.madeAt)}</p>` : ""}
      </div>`;
  }

  function section(id, title, meta, body, warm) {
    return `<section class="dn-section mb-section" aria-labelledby="mb-h-${id}">
        <div class="dn-section-head"><h2 class="dn-section-title" id="mb-h-${id}">${esc(title)}</h2>${meta ? `<span class="dn-section-meta${warm ? " warm" : ""}">${esc(meta)}</span>` : ""}</div>
        ${body}</section>`;
  }

  function timelineHtml(v) {
    if (!v.timeline.length) {
      const line = v.calendar ? `Nothing on the calendar${v.evening ? " tomorrow" : " today"}.` : "The calendar couldn't be read for this briefing.";
      return section("day", v.dayTitle, "", `<div class="dn-group"><div class="dn-item mb-quiet"><span class="dn-item-lead">${icon("calendar")}</span><span class="dn-item-text"><span class="dn-item-sub">${esc(line)}</span></span></div></div>`);
    }
    const events = v.timeline.filter((r) => r.kind === "event").length;
    const next = v.timeline.find((r) => r.next);
    const meta = next ? `Next at ${next.time}` : events ? `${events} ${events === 1 ? "event" : "events"}` : "";
    const rows = v.timeline.map((r) => {
      const cls = ["mb-tl", r.kind, r.allDay ? "allday" : "", r.past ? "past" : "", r.next ? "next" : ""].filter(Boolean).join(" ");
      const inner = `<span class="mb-tl-time">${esc(r.time)}</span><span class="mb-tl-node" aria-hidden="true"></span>
          <span class="mb-tl-text"><span class="mb-tl-title" ${auto(r.title)}>${esc(r.title)}</span>${r.sub ? `<span class="mb-tl-sub" ${auto(r.sub)}>${esc(r.sub)}</span>` : ""}</span>`;
      return r.ref ? `<li><button type="button" class="${cls}" data-open-task="${esc(r.ref.id)}">${inner}</button></li>` : `<li><div class="${cls}">${inner}</div></li>`;
    }).join("");
    return section("day", v.dayTitle, meta, `<ul class="dn-group mb-timeline">${rows}</ul>`);
  }

  function needsHtml(v) {
    if (!v.needs.length) return "";
    const warm = v.needs.filter((n) => n.tone === "warm").length;
    const rows = v.needs.map((n, i) => `<li class="dn-item mb-need" data-i="${i}">
        <span class="dn-item-lead mb-lead-${esc(n.tone)}">${icon(n.icon)}</span>
        <span class="dn-item-text"><span class="dn-item-title mb-one" ${auto(n.title)}>${esc(n.title)}</span><span class="dn-item-sub" ${auto(n.sub)}>${esc(n.sub)}</span></span>
        ${n.act ? `<span class="dn-item-trail"><button type="button" class="dn-pill" data-need="${i}" aria-label="${esc(n.act.label)}">${n.act.short ? `<span class="mb-long">${esc(n.act.label)}</span><span class="mb-short">${esc(n.act.short)}</span>` : esc(n.act.label)}</button></span>` : ""}
      </li>`).join("");
    return section("needs", v.evening ? "Waiting for tomorrow" : "Needs you", warm ? String(warm) : String(v.needs.length), `<ul class="dn-group">${rows}</ul>`, warm > 0);
  }

  function suggestionsHtml(v) {
    const rows = v.suggestions.rows.filter((r) => !S.gone.has(r.key));
    if (!rows.length) return "";
    const body = rows.map((r) => `<li class="dn-item" data-sid="${esc(r.id || "")}">
        <span class="dn-item-lead mb-lead-plum">${icon("lightbulb")}</span>
        <span class="dn-item-text"><span class="dn-item-title mb-one" ${auto(r.title)}>${esc(r.title)}</span>${r.sub ? `<span class="dn-item-sub" ${auto(r.sub)}>${esc(r.sub)}</span>` : ""}</span>
        ${r.id ? `<span class="dn-item-trail"><button type="button" class="dn-pill" data-accept="${esc(r.id)}">Add</button>
          <button type="button" class="dn-overflow" data-sugg-more="${esc(r.id)}" aria-haspopup="menu" aria-expanded="false" aria-label="More for this suggestion" title="More">${icon("more-horizontal")}</button></span>` : ""}
      </li>`).join("");
    const left = Math.max(0, v.suggestions.count - S.gone.size);
    return section("sugg", "Suggestions", left ? String(left) : "", `<ul class="dn-group">${body}</ul>`);
  }

  function peopleHtml(v) {
    if (!v.people.length) return "";
    const body = v.people.map((p) => {
      const hue = M.personHue(p.name);
      return `<li class="dn-item${p.id ? " clickable" : ""}" ${p.id ? `data-person="${esc(p.id)}" role="button" tabindex="0"` : ""}>
        <span class="dn-item-lead round mb-avatar" style="background:var(--${hue}-tint);color:var(--${hue}-text)" aria-hidden="true">${esc(M.initials(p.name))}</span>
        <span class="dn-item-text"><span class="dn-item-title mb-one" ${auto(p.name)}>${esc(p.name)}</span><span class="dn-item-sub${p.warm ? " dn-warm" : ""}">${esc(p.sub)}</span></span>
      </li>`;
    }).join("");
    return section("people", "People", "", `<ul class="dn-group">${body}</ul>`);
  }

  function extraHtml(v) {
    return v.extra.map((x) => section(`x-${x.key}`, x.title, "", `<ul class="dn-group">${x.lines.map((l) => `<li class="dn-item mb-line">
        <span class="dn-item-lead">${icon(x.icon)}</span><span class="dn-item-text"><span class="dn-item-title mb-wrap" ${auto(l)}>${esc(l)}</span></span></li>`).join("")}</ul>`)).join("");
  }

  function render() {
    if (!$.root) return;
    $.title.textContent = S.edition === "evening" ? "Evening briefing" : "Morning briefing";
    $.more.hidden = S.state !== "ready" || !(S.other || (S.edition === "morning" && S.b));
    if (S.state === "loading" || S.state === "idle") {
      $.root.innerHTML = `<div class="mb-grid"><div class="mb-lead mb-skel" aria-hidden="true">
          <div class="mb-skel-line short dn-shimmer"></div><div class="mb-skel-line big dn-shimmer"></div>
          <div class="mb-skel-line dn-shimmer"></div><div class="mb-skel-line dn-shimmer"></div></div>
          <div class="mb-day mb-skel" aria-hidden="true"><div class="mb-skel-card dn-shimmer"></div><div class="mb-skel-card dn-shimmer"></div></div></div>
          <p class="nav-sr-only" role="status">Loading the briefing</p>`;
      return;
    }
    if (S.state === "error") {
      $.root.innerHTML = `<div class="mb-grid single"><div class="mb-lead"><p class="mb-headline mb-missing">The briefing couldn't be loaded.</p>
          <p class="mb-sub" dir="auto">${esc(S.error)}</p><div class="mb-acts"><button type="button" class="btn-tonal" data-retry>Try again</button></div></div></div>`;
      return;
    }
    const now = new Date();
    const v = M.briefingView(S.b, { edition: S.edition, today: M.isoDay(now), hour: now.getHours(),
                                    nowMinutes: now.getHours() * 60 + now.getMinutes(), live: S.live });
    const day = v.made ? [timelineHtml(v), needsHtml(v), suggestionsHtml(v), peopleHtml(v), extraHtml(v)].join("") : "";
    $.root.innerHTML = `<div class="mb-grid${day ? "" : " single"}">${leadHtml(v)}${day ? `<div class="mb-day">${day}</div>` : ""}</div>`;
    S.view = v;
    K.icons();
  }

  // ── Acting ───────────────────────────────────────────────────────────

  function askDana() {
    const text = S.edition === "evening" ? "Walk me through tomorrow." : "Walk me through my day.";
    K.close();
    if (typeof openConversation === "function") openConversation(); else window.danaSwitchTab?.("chat");
    const input = document.getElementById("chat-text-input");
    if (input && typeof sendChatMessage === "function") { input.value = text; sendChatMessage(); }
  }

  async function accept(id) {
    const row = S.view.suggestions.rows.find((r) => r.id === id);
    S.gone.add(id);
    render();
    try {
      const res = await K.api(`/api/suggestions/${encodeURIComponent(id)}/accept`, { body: {} });
      const undo = res && res.undo_id;
      K.toast($.toast, res && res.message ? res.message : `Added ‘${row ? row.title : "it"}’`, undo ? { label: "Undo", run: async () => {
        try { await K.api(`/api/undo/${encodeURIComponent(undo)}`, { body: {} }); S.gone.delete(id); await refreshLive(); K.toast($.toast, "Undone"); }
        catch (e) { K.toast($.toast, e.message); }
      } } : null);
    } catch (e) {
      S.gone.delete(id);
      render();
      K.toast($.toast, `Couldn't add it: ${e.message}`, null, { sticky: true });
    }
  }

  async function dismiss(id) {
    S.gone.add(id);
    render();
    try {
      await K.api(`/api/suggestions/${encodeURIComponent(id)}/dismiss`, { body: {} });
      K.toast($.toast, "Dismissed", { label: "Undo", run: async () => {
        try { await K.api(`/api/suggestions/${encodeURIComponent(id)}/restore`, { body: {} }); S.gone.delete(id); await refreshLive(); }
        catch (e) { K.toast($.toast, e.message); }
      } });
    } catch (e) {
      S.gone.delete(id);
      render();
      K.toast($.toast, `Couldn't dismiss it: ${e.message}`, null, { sticky: true });
    }
  }

  async function refreshLive() {
    S.live = await K.api("/api/suggestions?status=pending&source=all&limit=20").catch(() => S.live);
    render();
  }

  function moreMenu(btn) {
    const items = [];
    if (S.other) items.push({ label: S.edition === "evening" ? "This morning's briefing" : "Tonight's briefing, for tomorrow",
                              icon: S.edition === "evening" ? "sunrise" : "moon", onSelect: () => switchEdition(S.edition === "evening" ? "morning" : "evening") });
    if (S.edition === "morning" && S.b) items.push({ label: "Make it again", icon: "refresh-cw", onSelect: () => make(true) });
    window.Dana?.menu(btn, items, { label: "More for the briefing" });
  }

  function switchEdition(ed) {
    load(ed);
    K.opened("briefing", ed === "evening" ? "evening" : null);
  }

  function init() {
    $ = { root: document.getElementById("mb-root"), title: document.getElementById("mb-bar-title"),
          more: document.getElementById("mb-more"), toast: document.getElementById("mb-toast") };
    if (!$.root) return;
    document.getElementById("mb-close")?.addEventListener("click", K.close);
    $.more.addEventListener("click", (ev) => moreMenu(ev.currentTarget));
    $.root.addEventListener("click", (ev) => {
      const t = ev.target;
      if (t.closest("[data-ask]")) return askDana();
      if (t.closest("[data-make]")) return make(false);
      if (t.closest("[data-retry]")) return load(S.asked);
      const ed = t.closest("[data-edition]");
      if (ed) return switchEdition(ed.dataset.edition);
      const need = t.closest("[data-need]");
      if (need) {
        const n = S.view.needs[Number(need.dataset.need)];
        if (!K.openThing(n && n.act)) K.toast($.toast, "That page isn't on this Dana.");
        return;
      }
      const task = t.closest("[data-open-task]");
      if (task) { K.openThing({ opens: "task", id: task.dataset.openTask }); return; }
      const acc = t.closest("[data-accept]");
      if (acc) return accept(acc.dataset.accept);
      const sm = t.closest("[data-sugg-more]");
      if (sm) {
        const id = sm.dataset.suggMore;
        window.Dana?.menu(sm, [{ label: "Dismiss", icon: "x", onSelect: () => dismiss(id) },
                               { label: "Open in Inbox", icon: "inbox", onSelect: () => K.openThing({ page: "inbox", opens: "notification" }) }],
                          { label: "More for this suggestion" });
        return;
      }
      const person = t.closest("[data-person]");
      if (person) K.openThing({ opens: "person", id: person.dataset.person }) || K.openThing({ page: "people" });
    });
    $.root.addEventListener("keydown", (ev) => {
      if ((ev.key === "Enter" || ev.key === " ") && ev.target.matches("[data-person]")) { ev.preventDefault(); ev.target.click(); }
    });
    const r = M.route(location.hash);
    if (r && r.screen === "briefing") setTimeout(() => window.danaSwitchTab?.("briefing", r.arg), 0);
  }

  window.DanaBriefing = {
    show(edition) {
      const ed = edition === "evening" || edition === "morning" ? edition : null;
      S.visible = true;
      load(ed);
      K.opened("briefing", ed === "evening" ? "evening" : null);
    },
    hide() { if (S.visible) K.closed("briefing"); S.visible = false; },
  };

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
