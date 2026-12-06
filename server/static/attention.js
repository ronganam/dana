/* Needs attention — Settings → Needs attention: everything that needs the user, each with the button that fixes it.
 *
 *   GET  /api/checks                       every check the user sees; the failing ones are listed here, the
 *                                          connections to reconnect first (core/checks.py, server/docs/now.md)
 *   POST /api/checks/{key}/fix {fix}       a check's server fix: its addon carries it out for the user
 *   POST /api/checks/{key}/ignore {days}   hide its Now card (a reconnect: a day at most); 0 = watch it again
 *
 * A fix (`fix` of a check) is a server action (the request above) or a client one: `connect` opens the addon's
 * connect flow on the Addons page, `screen` opens that screen, `url` opens an https link in a new tab. Each row
 * shows the check's title, why, what it concerns, since when, and whether its card is ignored; the fix is the row's
 * one pill, and "Not today" / "Ignore for a week" / "Show on Now again" sit in its "⋯". Nothing failing: one sentence. Opened with a check's key (from its Now card), that row is brought into view and marked.
 * The navigation place `attention` carries the count of failing checks not ignored, read at start, when the
 * window gets focus, after every fix and every five minutes while the tab is visible.
 *
 * Two parts: DanaAttentionCore (pure: view model, HTML; tested by tests/test_web_attention.mjs against
 * tests/fixtures/attention_web.json) and the controller (window.DanaAttention = {show, hide, refresh};
 * app-nav.js calls show(arg) / hide on tab switches).
 */
(() => {
  "use strict";

  const RECONNECT = "reconnect:";
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  /** "since 5 min ago" / "since 3 h ago" / "since 2 Nov" from an ISO time and now (ms); "" without a time. */
  function sinceText(iso, nowMs) {
    const t = Date.parse(iso || "");
    if (!Number.isFinite(t)) return "";
    const minutes = Math.max(0, Math.round((nowMs - t) / 60000));
    if (minutes < 1) return "since just now";
    if (minutes < 60) return `since ${minutes} min ago`;
    if (minutes < 48 * 60) return `since ${Math.round(minutes / 60)} h ago`;
    const d = new Date(t);
    return `since ${d.getDate()} ${MONTHS[d.getMonth()]}`;
  }

  /** What a fix does on the web: {type: server, action} | {type: connect, addon} | {type: screen, id} |
   *  {type: url, url} (https only), or null for a fix the web cannot carry out. */
  function fixTarget(fix) {
    if (!fix || !fix.kind) return null;
    if (fix.kind === "server" && fix.action) return { type: "server", action: String(fix.action) };
    if (fix.kind === "connect" && fix.addon) return { type: "connect", addon: String(fix.addon) };
    if (fix.kind === "screen" && fix.screen) return { type: "screen", id: String(fix.screen) };
    if (fix.kind === "url" && /^https:\/\//.test(String(fix.url || ""))) return { type: "url", url: String(fix.url) };
    return null;
  }

  /** The rows: the failing checks in server order (reconnects come first from the server), each
   *  {key, title, why, label, since, ignoredUntil, reconnect, server, fix, target}. */
  function itemsOf(payload, nowMs) {
    return ((payload && payload.checks) || []).filter((c) => c && c.key && c.ok === false).map((c) => ({
      key: String(c.key),
      title: c.title || `${c.label || c.key}: ${c.detail || "failing"}`,
      why: c.why || c.detail || "",
      label: c.label || c.key,
      since: sinceText(c.since, nowMs),
      ignoredUntil: c.ignored_until || null,
      reconnect: String(c.key).startsWith(RECONNECT),
      server: Boolean(c.server),
      fix: c.fix || null,
      target: fixTarget(c.fix),
    }));
  }

  /** The navigation badge: failing checks whose card is not ignored. */
  const countOf = (payload, nowMs) => itemsOf(payload, nowMs).filter((i) => !i.ignoredUntil).length;

  /** "until Tue 14:00"-style words for an ignored card's end (local time). */
  function untilText(iso) {
    const t = Date.parse(iso || "");
    if (!Number.isFinite(t)) return "";
    const d = new Date(t);
    return `${d.getDate()} ${MONTHS[d.getMonth()]} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  }

  /** What the row's "⋯" offers besides the fix: {days, label} (a reconnect: a day; an ignored card: watch it again). */
  function ignoreChoice(item) {
    if (item.ignoredUntil) return { days: 0, label: "Show on Now again" };
    return item.reconnect ? { days: 1, label: "Not today" } : { days: 7, label: "Ignore for a week" };
  }

  /** One row of the group: a warm icon tile (neutral when its card is ignored), the title, why, one supporting
   *  line (what it concerns · since · hidden until), then the fix as the row's one pill and the "⋯" with the rest. */
  function renderItem(item, ui) {
    const u = ui || {};
    const busy = u.busy === item.key;
    const meta = [item.reconnect ? "Reconnect" : item.server ? "This server" : item.label, item.since,
                  item.ignoredUntil ? `card hidden until ${untilText(item.ignoredUntil)}` : ""].filter(Boolean);
    const fix = item.target
      ? `<button type="button" class="dn-pill" data-fix="${esc(item.key)}"${busy ? " disabled" : ""}>${busy ? "Working…" : esc(item.fix.label)}</button>` : "";
    const ign = ignoreChoice(item);
    const more = `<button type="button" class="dn-overflow" data-more="${esc(item.key)}" data-days="${ign.days}" data-label="${esc(ign.label)}" aria-haspopup="menu" aria-expanded="false" aria-label="More for ${esc(item.title)}" title="More"><i data-lucide="more-horizontal"></i></button>`;
    const status = u.status && u.status.key === item.key
      ? `<p class="att-status ${esc(u.status.tone)}" role="status" dir="auto">${esc(u.status.text)}</p>` : "";
    return `<li class="dn-item att-row${item.reconnect ? " reconnect" : ""}${u.focus === item.key ? " selected" : ""}${item.ignoredUntil ? " ignored" : ""}" data-key="${esc(item.key)}">
        <span class="dn-item-lead att-lead" aria-hidden="true"><i data-lucide="${item.reconnect ? "plug-zap" : "triangle-alert"}"></i></span>
        <div class="dn-item-text att-text">
          <h3 class="dn-item-title att-title" dir="auto">${esc(item.title)}</h3>
          ${item.why ? `<p class="att-why" dir="auto">${esc(item.why)}</p>` : ""}
          <p class="att-meta">${meta.map((m) => `<bdi>${esc(m)}</bdi>`).join(" · ")}</p>
          ${status}
        </div>
        <div class="dn-item-trail att-trail">${fix}${more}</div>
      </li>`;
  }

  /** The screen's body: one section of rows, or one sentence when nothing fails. */
  function renderList(items, ui) {
    if (!items.length) {
      return `<p class="dn-empty">All clear: every connection and signal Dana depends on works. Anything that stops working shows up here, with the button that fixes it.</p>`;
    }
    const open = items.filter((i) => !i.ignoredUntil).length;
    const meta = open ? `${open} to fix` : "All ignored for now";
    return `<section class="dn-section" aria-labelledby="att-h">
        <div class="dn-section-head"><h2 class="dn-section-title" id="att-h">To fix</h2><span class="dn-section-meta${open ? " warm" : ""}">${meta}</span></div>
        <ul class="dn-group att-list">${items.map((i) => renderItem(i, ui)).join("")}</ul>
      </section>`;
  }

  const core = { sinceText, fixTarget, itemsOf, countOf, untilText, ignoreChoice, renderItem, renderList };
  (typeof window !== "undefined" ? window : globalThis).DanaAttentionCore = core;
  if (typeof document === "undefined") return;

  // ---------- controller ----------
  const S = { visible: false, payload: null, loading: false, error: "", busy: null, status: null, focus: null };
  const $ = (id) => document.getElementById(id);
  const icons = () => { try { window.lucide?.createIcons(); } catch (_) { /* ignore */ } };

  async function request(method, url, body) {
    try {
      const r = await fetch(url, { method, headers: body !== undefined ? { "Content-Type": "application/json" } : {},
                                   body: body !== undefined ? JSON.stringify(body) : undefined, cache: "no-store" });
      let data = null;
      try { data = await r.json(); } catch (_) { /* empty */ }
      return { status: r.status, body: data };
    } catch (_) {
      return { status: 0, body: null };
    }
  }

  function badge() {
    if (S.payload && typeof setPanelBadge === "function") setPanelBadge("attention", countOf(S.payload, Date.now()) || "", "");
  }

  function render() {
    const el = $("att-list");
    if (!el) return;
    if (!S.payload) {
      el.innerHTML = S.error ? `<p class="dn-empty">${esc(S.error)}</p>` : `<div class="att-skel dn-shimmer"></div>`;
      return;
    }
    el.innerHTML = renderList(itemsOf(S.payload, Date.now()), { busy: S.busy, status: S.status, focus: S.focus });
    icons();
    if (S.focus) el.querySelector(`[data-key="${CSS.escape(S.focus)}"]`)?.scrollIntoView({ block: "center" });
  }

  async function load() {
    if (S.loading) return;
    S.loading = true;
    const r = await request("GET", "/api/checks");
    S.loading = false;
    if (r.status === 200 && r.body) { S.payload = r.body; S.error = ""; }
    else if (!S.payload) S.error = "Couldn't load what needs attention. Try again in a moment.";
    badge();
    if (S.visible) render();
  }

  async function runFix(key) {
    const item = itemsOf(S.payload, Date.now()).find((i) => i.key === key);
    const t = item && item.target;
    if (!t) return;
    if (t.type === "connect") { window.DanaAddons?.openAddon(t.addon); return; }
    if (t.type === "screen") { window.openScreen?.(t.id); return; }
    if (t.type === "url") { window.open(t.url, "_blank", "noopener"); return; }
    S.busy = key;
    render();
    const r = await request("POST", `/api/checks/${encodeURIComponent(key)}/fix`, { fix: t.action });
    S.busy = null;
    S.status = r.status === 200
      ? { key, tone: "ok", text: (r.body && r.body.message) || "Done" }
      : { key, tone: "bad", text: (r.body && (r.body.error || r.body.message)) || "Couldn't fix it. Try again in a moment." };
    await load();
  }

  async function ignore(key, days) {
    const r = await request("POST", `/api/checks/${encodeURIComponent(key)}/ignore`, { days });
    S.status = { key, tone: r.status === 200 ? "ok" : "bad",
                 text: (r.body && (r.body.message || r.body.error)) || (r.status === 200 ? "Done" : "Couldn't change it") };
    await load();
  }

  function wire() {
    $("att-list")?.addEventListener("click", (ev) => {
      const fix = ev.target.closest("[data-fix]");
      if (fix && !S.busy) { runFix(fix.dataset.fix); return; }
      const more = ev.target.closest("[data-more]");
      if (more) {
        const key = more.dataset.more, days = Number(more.dataset.days);
        const item = itemsOf(S.payload, Date.now()).find((i) => i.key === key);
        window.Dana?.menu(more, [
          { label: more.dataset.label, icon: days ? "eye-off" : "eye", onSelect: () => ignore(key, days) },
        ], { label: `More for ${item ? item.title : key}` });
      }
    });
    $("att-refresh")?.addEventListener("click", () => load());
  }

  let wired = false;
  window.DanaAttention = {
    show(arg) {
      if (!wired && $("panel-attention")) { wire(); wired = true; }
      S.visible = true;
      S.focus = arg || null;
      S.status = null;
      render();
      load();
    },
    hide() {
      S.visible = false;
      S.focus = null;
    },
    refresh: load,
  };
  window.addEventListener("focus", () => load());
  setInterval(() => { if (document.visibilityState === "visible") load(); }, 5 * 60 * 1000);
  setTimeout(load, 0);
})();
