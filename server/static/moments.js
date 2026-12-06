/* The frame the full-screen moments share (the morning briefing: static/briefing.js; the weekly review:
 * static/review.js): each is a core screen (`briefing`, `review`) drawn over the whole window, the rail, the
 * bottom bar and the conversation pane included (moments.css). A moment has its own hash while it is open
 * (`#briefing`, `#briefing/evening`, `#review`: what the pushes open, core/webpush.py), closes with its ✕ or
 * Esc back to the screen before it (window.danaBack), and shows its snackbars in its own layer.
 * Exposes window.DanaMomentKit = {esc, api, icons, toast, opened, closed, close, openThing}.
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
   *  of a type ({opens, id}: "task", "loops"); false when there is none. */
  function openThing(act) {
    if (!act) return false;
    try {
      if (act.page && typeof pageEntry === "function" && pageEntry(act.page)) { window.danaSwitchTab(act.page); return true; }
      const page = act.opens && typeof panelOpening === "function" ? panelOpening(act.opens) : null;
      if (page) { window.danaSwitchTab(page, act.id || null); return true; }
    } catch (_) { /* the shell is not ready */ }
    return false;
  }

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

  window.DanaMomentKit = { esc, api, icons, toast, opened, closed, close, openThing, MOMENTS };
})();
