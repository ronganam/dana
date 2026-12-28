/* The Today strip: the morning briefing in a few lines, above a page's own content (GET /api/briefing/today).
 * A core piece: an addon page hosts it with api.piece("today", el) (static/dana.js; the tasks page does).
 * Exposes window.DanaToday = {show(el)}.
 */
(() => {
  "use strict";

  const M = window.DanaMoments;
  const K = window.DanaMomentKit;
  const { esc } = K;
  const rtlAttr = (s) => (M.rtl(s) ? ' dir="auto"' : "");
  let host = null;
  const store = (k, v) => { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (_) { return null; } };

  /** Draws the strip into `el` (and keeps drawing there); no `el`: draws again where it was. */
  async function show(el) {
    if (el && el !== host) {
      host = el;
      el.classList.add("today-strip");
      el.addEventListener("click", (ev) => {
        const h = ev.target.closest("[data-hide-brief]");
        if (h) { store("today.hidden", h.dataset.hideBrief); show(); return; }
        if (ev.target.closest("[data-open-brief]")) window.danaSwitchTab?.("briefing");
      });
    }
    const into = host;
    if (!into) return;
    const got = await K.api("/api/briefing/today").catch(() => null);
    const brief = got && got.briefing;
    const shown = brief && new Date().getHours() < 14 && store("today.hidden") !== brief.date;
    into.innerHTML = !shown ? "" : `<div class="today-card"><div class="main"><div class="dn-eyebrow">This morning</div><div class="head"${rtlAttr(brief.headline)}>${esc(brief.headline)}</div>
        <div class="pts">${brief.points.map((p) => `<span${rtlAttr(p)}>${esc(p)}</span>`).join("")}</div></div>
        <div class="acts"><button type="button" class="dn-pill" data-open-brief>Open</button><button class="dn-overflow" data-hide-brief="${esc(brief.date)}" title="Hide for today" aria-label="Hide the briefing for today"><i data-lucide="x"></i></button></div></div>`;
    into.classList.toggle("hidden", !shown);
    K.icons();
  }

  window.DanaToday = { show };
})();
