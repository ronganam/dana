/* The frame the full-screen moments share (the morning briefing: static/briefing.js; the weekly review:
 * static/review.js): each is a core screen (`briefing`, `review`) drawn over the whole window, the rail, the
 * bottom bar and the conversation pane included (moments.css). A moment has its own hash while it is open
 * (`#briefing`, `#briefing/evening`, `#review`: what the pushes open, core/webpush.py), closes with its ✕ or
 * Esc back to the screen before it (window.danaBack), and shows its snackbars in its own layer.
 * Exposes window.DanaMomentKit = {esc, api, icons, toast, opened, closed, close, openThing,
 * icon, row, fold, section, paint, wide}.
 */
(() => {
  "use strict";

  const MOMENTS = ["briefing", "review"];
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const icons = () => { try { window.lucide?.createIcons(); } catch (_) { /* ignore */ } };

  async function api(path, opts = {}) {
    const init = { method: opts.method || "GET", headers: {}, credentials: "same-origin", cache: "no-store" };
    if (opts.body !== undefined) { init.method = opts.method || "POST"; init.headers["Content-Type"] = "application/json"; init.body = JSON.stringify(opts.body); }
    const r = await fetch(path, init);
    let data = null;
    try { data = await r.json(); } catch (_) { /* empty */ }
    if (!r.ok) throw new Error((data && (data.message || data.error)) || `HTTP ${r.status}`);
    return data;
  }

  /** A snackbar in the moment's layer (`el`): one line, an optional action ({label, run}); it fades after a
   *  while, an error stays until the next one. */
  const timers = new WeakMap();
  function toast(el, text, action, opts = {}) {
    if (!el) return;
    el.textContent = "";
    const span = document.createElement("span");
    span.dir = "auto";
    span.textContent = text;
    el.appendChild(span);
    if (action) {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = action.label;
      b.addEventListener("click", () => { el.classList.add("hidden"); action.run(); });
      el.appendChild(b);
    }
    el.classList.remove("hidden");
    clearTimeout(timers.get(el));
    if (!opts.sticky) timers.set(el, setTimeout(() => el.classList.add("hidden"), action ? 8000 : 4000));
  }

  /** The moment `screen` opened: its hash in the address bar (no new history entry), the focus in its scroll so
   *  the keys scroll it and the keyboard starts there. */
  function opened(screen, arg) {
    const hash = window.DanaMoments.hashOf(screen, arg);
    if (location.hash !== hash) history.replaceState(null, "", location.pathname + location.search + hash);
    const panel = document.getElementById(`panel-${screen}`);
    requestAnimationFrame(() => panel?.querySelector(".moment-scroll")?.focus({ preventScroll: true }));
  }

  /** The moment `screen` closed: its hash leaves the address bar. */
  function closed(screen) {
    const r = window.DanaMoments.route(location.hash);
    if (r && r.screen === screen) history.replaceState(null, "", location.pathname + location.search);
  }

  /** Back to where the user was. */
  const close = () => window.danaBack?.();

  /** Opens what a row points at: a page by id ({page}) when the user has it, else the page that opens things
   *  of a type ({opens, id}: "task", "loops"), else `fallback`, a page id; false when there is none. */
  function openThing(act) {
    if (!act) return false;
    try {
      if (act.page && typeof pageEntry === "function" && pageEntry(act.page)) { window.danaSwitchTab(act.page); return true; }
      const page = act.opens && typeof panelOpening === "function" ? panelOpening(act.opens) : null;
      if (page) { window.danaSwitchTab(page, act.id || null); return true; }
      if (act.fallback) return openThing({ page: act.fallback });
    } catch (_) { /* the shell is not ready */ }
    return false;
  }

  const icon = (name) => `<i data-lucide="${esc(name)}" aria-hidden="true"></i>`;

  /** One row of a moment: {icon, warm, accent, title, lines: [...], open (attributes of the whole-row button),
   *  trail (html), off, value}. The button covers the row; what is in `trail` stays its own target. */
  function row(r) {
    const title = `<span class="dn-item-title" dir="auto">${esc(r.title)}</span>`;
    const lines = (r.lines || []).filter(Boolean).map((l) => `<span class="dn-item-sub${r.warm ? " dn-warm" : ""}" dir="auto">${esc(l)}</span>`).join("");
    return `<li class="dn-item mo-row${r.open ? " clickable" : ""}${r.off ? " off" : ""}">
        <span class="mo-icon${r.warm ? " warm" : r.accent ? " accent" : r.bad ? " bad" : ""}">${icon(r.icon)}</span>
        <span class="dn-item-text">${r.open ? `<button type="button" class="mo-hit" ${r.open}>${title}</button>` : title}${lines}</span>
        ${r.value ? `<span class="mo-value">${esc(r.value)}</span>` : ""}
        ${r.trail ? `<span class="dn-item-trail">${r.trail}</span>` : r.open ? `<span class="dn-item-trail">${icon("chevron-right")}</span>` : ""}
      </li>`;
  }

  /** A row that unfolds into others: its title, what is inside on one line, a chevron. */
  function fold(key, r, open) {
    return `<li class="dn-item mo-row clickable"><span class="mo-icon">${icon(r.icon)}</span>
        <span class="dn-item-text"><button type="button" class="mo-hit" data-fold="${esc(key)}" aria-expanded="${open}"><span class="dn-item-title" dir="auto">${esc(r.title)}</span></button>
          ${r.sub ? `<span class="dn-item-sub mo-line">${String(r.sub).split(" · ").map((t) => `<bdi>${esc(t)}</bdi>`).join(" · ")}</span>` : ""}</span>
        <span class="dn-item-trail">${icon(open ? "chevron-up" : "chevron-down")}</span></li>`;
  }

  /** A titled section of joined rows. */
  function section(id, title, body, meta, warm) {
    return `<section class="dn-section" aria-labelledby="mo-h-${id}">
        <div class="dn-section-head"><h2 class="dn-section-title" id="mo-h-${id}">${esc(title)}</h2>${meta ? `<span class="dn-section-meta${warm ? " warm" : ""}">${esc(meta)}</span>` : ""}</div>
        ${body}</section>`;
  }

  /** Draws `html` into `root`, the keyboard's focus kept on the same control (its data attributes). */
  function paint(root, html) {
    const f = document.activeElement;
    const was = f && root.contains(f) ? [...f.attributes].filter((a) => a.name.startsWith("data-")).map((a) => `[${a.name}="${CSS.escape(a.value)}"]`).join("") : "";
    root.innerHTML = html;
    icons();
    if (was) root.querySelector(was)?.focus({ preventScroll: true });
  }

  const wide = () => window.matchMedia("(min-width: 1000px)").matches;

  // Esc closes the moment on screen, unless a menu or a dialog is open over it (they close first).
  document.addEventListener("keydown", (ev) => {
    if (ev.key !== "Escape" || ev.defaultPrevented) return;
    const panel = document.querySelector(".screen-panel.moment.active");
    if (!panel) return;
    if (document.querySelector(".dn-menu, .modal-overlay:not(.hidden), .ibx-modal:not(.hidden)")) return;
    ev.preventDefault();
    close();
  });

  // A link to a moment while the app is open (#briefing, #review) opens it.
  window.addEventListener("hashchange", () => {
    const r = window.DanaMoments.route(location.hash);
    if (r && MOMENTS.includes(r.screen)) window.danaSwitchTab?.(r.screen, r.arg);
  });

  // The bar under a scrolled moment gets its hairline.
  document.addEventListener("scroll", (ev) => {
    const t = ev.target;
    if (t && t.classList && t.classList.contains("moment-scroll")) {
      t.querySelector(".moment-bar")?.classList.toggle("scrolled", t.scrollTop > 4);
    }
  }, true);

  window.DanaMomentKit = { esc, api, icons, toast, opened, closed, close, openThing, icon, row, fold, section, paint, wide, MOMENTS };
})();
