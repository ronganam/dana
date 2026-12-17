/* The calendar addon's dashboard widget (server/docs/dashboard.md), from calendar_widget (addons/calendar/hooks.py).
 * Registered with Dana.widget (static/dana.js).
 *
 * With room (a wide or large widget, or any box ≥ GRID_MIN px wide) it is a week grid: one column per day, today's
 * column the widest and tomorrow's next, the days already gone narrower and dimmed, a now line in today's column.
 * The 1W / 2W switch shows this week or this week and the next on the spot: both are always in the data
 * (`weeks`, 14 days), so nothing waits. A busy day shrinks its last events to one line, then hides the rest behind
 * "+N more" (fit(), again whenever the box changes size).
 * Narrower, it lists today and tomorrow. A tap anywhere on the widget (but the switch) opens the full-screen
 * calendar over the dashboard, two weeks at first, with the same switch; a tap anywhere on it (but the switch),
 * Escape, Back or a few idle minutes close it. It is drawn ahead and kept, so it
 * opens and closes on the next frame. The switch is remembered per widget (localStorage) until its Weeks setting changes.
 */
(() => {
  "use strict";
  const GRID_MIN = 480;                    // px of width the week grid needs
  const OVERLAY_IDLE_MS = 3 * 60 * 1000;   // the full-screen view closes by itself after this long untouched
  const DAY_NAMES = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const HUES = ["sky", "plum", "teal", "sage", "amber", "rose"];
  const hue = (id) => {
    let h = 0;
    for (const c of String(id || "")) h = (h * 31 + c.charCodeAt(0)) >>> 0;
    return HUES[h % HUES.length];
  };
  const rtl = (text) => /[֐-׿؀-ۿ]/.test(text || "");
  const pad = (n) => String(n).padStart(2, "0");
  const keyOf = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  const dateOf = (key) => { const [y, m, d] = key.split("-").map(Number); return new Date(y, m - 1, d); };
  const hhmm = (d) => `${pad(d.getHours())}:${pad(d.getMinutes())}`;
  const instant = (ev) => (ev.all_day ? -Infinity : (new Date(ev.start).getTime() || Infinity));
  const ended = (ev) => {
    if (ev.all_day) return false;
    const end = new Date(ev.end || ev.start);
    return !isNaN(end) && end.getTime() < Date.now();
  };
  // The time shown on a day: the start on its own day, nothing on the days a long event carries on into.
  const timeOn = (ev, key) => {
    if (ev.all_day) return "";
    const s = new Date(ev.start);
    return isNaN(s) || keyOf(s) !== key ? "" : hhmm(s);
  };
  const today = () => keyOf(new Date());   // the tablet's own clock: the day flips at midnight, not at a refresh

  // ── The 1W / 2W choice: the Weeks setting, unless the switch was used since that setting was set ──
  const storeKey = (w) => `dana.calendar.weeks.${w.id || "calendar"}`;
  const setting = (w) => (String((w.settings || {}).weeks || "1").trim() === "2" ? 2 : 1);
  function savedWeeks(w) {
    try {
      const s = JSON.parse(localStorage.getItem(storeKey(w)) || "null");
      if (s && s.setting === setting(w) && (s.weeks === 1 || s.weeks === 2)) return s.weeks;
    } catch (_) { /* none */ }
    return setting(w);
  }
  function saveWeeks(w, weeks) {
    try { localStorage.setItem(storeKey(w), JSON.stringify({ weeks, setting: setting(w) })); } catch (_) { /* private */ }
  }

  // ── Drawing ──
  function chip(ev, key, live, api) {
    const t = timeOn(ev, key);
    const cls = ["cal-ev", `cal-${hue(ev.calendar_id)}`];
    if (ev.all_day) cls.push("cal-allday");
    if (live && ended(ev)) cls.push("cal-done");
    return `<div class="${cls.join(" ")}"><span class="cal-en" dir="auto">${api.esc(ev.title)}</span>`
      + (t ? `<span class="cal-et">${t}</span>` : "") + `</div>`;
  }

  function column(day, todayKey, tomorrowKey, api) {
    const key = day.date;
    const d = dateOf(key);
    const past = key < todayKey, isToday = key === todayKey;
    const evs = (day.events || []).slice().sort((a, b) => instant(a) - instant(b));
    let html = "", nowShown = !isToday;
    for (const ev of evs) {
      if (!nowShown && !ev.all_day && instant(ev) > Date.now()) { html += `<div class="cal-now"></div>`; nowShown = true; }
      html += chip(ev, key, isToday, api);
    }
    if (!nowShown && evs.length) html += `<div class="cal-now"></div>`;
    if (!evs.length) html = past ? "" : `<div class="cal-free">Free</div>`;
    const cls = ["cal-col"];
    if (past) cls.push("cal-gone");
    if (isToday) cls.push("cal-is-today");
    if (key === tomorrowKey) cls.push("cal-is-tomorrow");
    return `<div class="${cls.join(" ")}" data-date="${key}" tabindex="0">`
      + `<div class="cal-dh"><span class="cal-dn">${DAY_NAMES[d.getDay()]}</span><span class="cal-dd">${d.getDate()}</span>`
      + (d.getDate() === 1 ? `<span class="cal-mo">${MONTHS[d.getMonth()]}</span>` : "") + `</div>`
      + `<div class="cal-evs">${html}<div class="cal-more" hidden></div></div></div>`;
  }

  // The columns of a week: today the widest, tomorrow next, the days gone narrower.
  function template(days, todayKey, tomorrowKey) {
    return days.map((d) => (d.date === todayKey ? "1.5fr" : d.date === tomorrowKey ? "1.2fr"
      : d.date < todayKey ? "0.62fr" : "1fr")).map((f) => `minmax(0, ${f})`).join(" ");
  }

  function range(days, weeks) {
    const a = dateOf(days[0].date), b = dateOf(days[weeks * 7 - 1].date);
    return a.getMonth() === b.getMonth()
      ? `${MONTHS[a.getMonth()]} ${a.getDate()} – ${b.getDate()}`
      : `${MONTHS[a.getMonth()]} ${a.getDate()} – ${MONTHS[b.getMonth()]} ${b.getDate()}`;
  }

  function header(title, extra) {
    return `<div class="cal-top"><span class="cal-title">${title}</span>${extra}</div>`;
  }

  function switcher(weeks) {
    return `<div class="cal-switch" role="group" aria-label="Weeks shown">`
      + [1, 2].map((n) => `<button type="button" class="cal-sw${n === weeks ? " active" : ""}" data-weeks="${n}"`
        + ` aria-pressed="${n === weeks}">${n}W</button>`).join("") + `</div>`;
  }

  // The week grid (inline or full screen) into `host`.
  function drawGrid(host, data, weeks, api, opts) {
    const days = data.weeks.days;
    const todayKey = today();
    const tomorrow = new Date(); tomorrow.setDate(tomorrow.getDate() + 1);
    const tomorrowKey = keyOf(tomorrow);
    const rows = [days.slice(0, 7), days.slice(7, 14)];
    host.innerHTML = `<div class="cal-cal" data-weeks="${weeks}">`
      + header(opts.title, `<span class="cal-range" data-range>${range(days, weeks)}</span>${switcher(weeks)}${opts.tail || ""}`)
      + `<div class="cal-weeks">` + rows.map((row, i) => `<div class="cal-week${i ? " cal-next" : ""}"`
        + ` style="grid-template-columns:${template(row, todayKey, tomorrowKey)}">`
        + row.map((d) => column(d, todayKey, tomorrowKey, api)).join("") + `</div>`).join("")
      + `</div></div>`;
  }

  // Busy days: events shrink to one line until the day fits, then hide behind "+N more". What gives way first:
  // the ones already over (earliest first), then all-day ones (shrink only), then the latest. So today's column
  // keeps what is still coming. Measuring is what costs on a slow tablet, so every day is reset first (writes
  // only), then every day is measured at once (one layout), and only the days that overflow are worked on.
  function resetDay(list) {
    const gone = !!list.closest(".cal-gone");
    list.querySelectorAll(".cal-ev").forEach((c) => {
      c.classList.toggle("cal-compact", gone);
      c.hidden = false;
    });
    list.querySelector(".cal-more").hidden = true;
  }
  function fitDay(list) {
    const cards = [...list.querySelectorAll(".cal-ev")];
    const more = list.querySelector(".cal-more");
    const over = () => list.scrollHeight > list.clientHeight + 1;
    const done = cards.filter((c) => c.classList.contains("cal-done"));
    const allDay = cards.filter((c) => c.classList.contains("cal-allday") && !done.includes(c));
    const rest = cards.filter((c) => !done.includes(c) && !allDay.includes(c)).reverse();
    for (const c of [...done, ...allDay, ...rest]) { if (!over()) break; c.classList.add("cal-compact"); }
    let hidden = 0;
    for (const c of [...done, ...rest, ...allDay.reverse()]) {
      if (!over()) break;
      c.hidden = true;
      hidden++;
      more.hidden = false;
      more.textContent = `+${hidden} more`;
    }
  }
  function fit(host) {
    const lists = [];
    host.querySelectorAll(".cal-cal .cal-week").forEach((row) => {
      if (row.offsetParent !== null) row.querySelectorAll(".cal-evs").forEach((l) => { if (l.querySelector(".cal-ev")) lists.push(l); });
    });
    lists.forEach(resetDay);
    lists.filter((l) => l.scrollHeight > l.clientHeight + 1).forEach(fitDay);
  }

  // Switch weeks in place: the second week shows or hides, the range follows, the days fit again. No redraw.
  function setWeeks(host, data, weeks) {
    const cal = host.querySelector(".cal-cal");
    if (!cal) return;
    cal.dataset.weeks = String(weeks);
    cal.querySelectorAll(".cal-sw").forEach((b) => {
      const on = Number(b.dataset.weeks) === weeks;
      b.classList.toggle("active", on);
      b.setAttribute("aria-pressed", String(on));
    });
    const r = cal.querySelector("[data-range]");
    if (r) r.textContent = range(data.weeks.days, weeks);
    fit(host);
  }

  function drawList(host, data, api) {
    const days = data.days || [];
    const small = api.size === "small";
    const limit = small ? 3 : (api.size === "large" ? 10 : 5);
    host.innerHTML = `<div class="cal-list">` + header("Calendar", `<i data-lucide="maximize-2" class="cal-open"></i>`)
      + days.map((day, i) => {
        if (small && i > 0) return "";
        const evs = (day.events || []).slice().sort((a, b) => instant(a) - instant(b));
        const shown = evs.slice(0, limit);
        return `<div class="cal-day"><div class="cal-label${i === 0 ? " cal-today" : ""}">${api.esc(day.label)}</div>`
          + (shown.length ? `<ul class="dw-list">${shown.map((ev) => `<li class="dw-item${i === 0 && ended(ev) ? " cal-past" : ""}${rtl(ev.title) ? " dw-rtl" : ""}">`
              + `<span class="dw-dot cal-${hue(ev.calendar_id)}"></span><span class="dw-grow">${api.esc(ev.title)}</span>`
              + `<span class="dw-end">${ev.all_day ? "All day" : (timeOn(ev, day.date) || "")}</span></li>`).join("")}</ul>`
              + (evs.length > shown.length ? `<div class="dw-sub dw-mute">+${evs.length - shown.length} more</div>` : "")
            : `<div class="dw-empty">Nothing planned</div>`)
          + `</div>`;
      }).join("") + `</div>`;
  }

  // ── The full-screen calendar ──
  // Built once and kept, drawn ahead (when the data or the minute changes, in idle time) and shown by a class, so
  // a tap opens it on the next frame. A tap anywhere on it closes it, except on the 1W / 2W switch.
  const CLOSE_SVG = `<svg viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" stroke-width="2"`
    + ` stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"/></svg>`;
  let overlay = null;   // {el, body, data, weeks, api, timer, open, drawn, onKey, ro}
  const idle = (fn) => (window.requestIdleCallback ? window.requestIdleCallback(fn, { timeout: 2000 }) : setTimeout(fn, 200));

  function ensureOverlay(api) {
    if (overlay) return overlay;
    const el = document.createElement("div");
    el.className = "cal-overlay";
    el.setAttribute("role", "dialog");
    el.setAttribute("aria-modal", "true");
    el.setAttribute("aria-label", "Calendar");
    el.setAttribute("aria-hidden", "true");
    el.innerHTML = `<div class="cal-sheet"></div>`;
    document.body.appendChild(el);
    overlay = { el, body: el.firstChild, data: null, weeks: 2, api, timer: null, open: false, drawn: "", ro: null };
    overlay.onKey = (e) => {
      if (!overlay || !overlay.open) return;
      touchOverlay();
      if (e.key === "Escape" || e.key === "Backspace" || e.key === "GoBack" || e.key === "BrowserBack") {
        e.preventDefault(); e.stopPropagation(); closeOverlay();
      } else if (e.key === "1" || e.key === "2") {
        overlay.weeks = Number(e.key); setWeeks(overlay.body, overlay.data, overlay.weeks);
      }
    };
    document.addEventListener("keydown", overlay.onKey, true);
    el.addEventListener("pointerdown", touchOverlay);
    el.addEventListener("click", (e) => {
      if (!overlay.open) return;
      const sw = e.target.closest(".cal-sw");
      if (sw) { overlay.weeks = Number(sw.dataset.weeks); setWeeks(overlay.body, overlay.data, overlay.weeks); return; }
      if (e.target.closest(".cal-switch")) return;
      closeOverlay();
    });
    if (window.ResizeObserver) { overlay.ro = new ResizeObserver(() => overlay && fit(overlay.body)); overlay.ro.observe(el); }
    return overlay;
  }
  function removeOverlay() {
    if (!overlay) return;
    clearTimeout(overlay.timer);
    document.removeEventListener("keydown", overlay.onKey, true);
    if (overlay.ro) overlay.ro.disconnect();
    overlay.el.remove();
    overlay = null;
  }
  function touchOverlay() {
    if (!overlay || !overlay.open) return;
    clearTimeout(overlay.timer);
    overlay.timer = setTimeout(closeOverlay, OVERLAY_IDLE_MS);
  }
  // What the drawn overlay shows: its data, the widget's last redraw (the minute tick, so the now line and what
  // has ended match) and the weeks. The same stamp: nothing to draw.
  let drawSeq = 0;
  const stampOf = (o) => `${o.weeks}|${drawSeq}|${o.data && o.data._stamp}`;
  function drawOverlay(force) {
    const o = overlay;
    if (!o || !o.data || !o.data.weeks) return;
    const stamp = stampOf(o);
    if (!force && o.drawn === stamp) return;
    drawGrid(o.body, o.data, o.weeks, o.api, {
      title: "Calendar",
      tail: `<button type="button" class="cal-close" data-close aria-label="Close">${CLOSE_SVG}</button>`,
    });
    fit(o.body);
    o.drawn = stamp;
  }
  /** Draw the overlay ahead, while nobody is looking (it is laid out but invisible). */
  function prepareOverlay(data, api) {
    if (!data || !data.weeks) return;
    const o = ensureOverlay(api);
    o.data = data;
    o.api = api;
    if (o.open) drawOverlay();
    else idle(() => { if (overlay && !overlay.open) drawOverlay(); });
  }
  function openOverlay(data, api, byKey) {
    if (!data || !data.weeks) return;
    const o = ensureOverlay(api);
    o.data = data;
    o.api = api;
    drawOverlay();   // drawn ahead already, unless the data or the minute changed since
    o.open = true;
    o.el.classList.add("cal-open-now");
    o.el.setAttribute("aria-hidden", "false");
    touchOverlay();
    o.opener = byKey ? document.activeElement : null;
    const first = byKey && o.el.querySelector(".cal-sw.active");   // a remote's or keyboard's focus; no ring after a tap
    if (first) first.focus({ preventScroll: true });
  }
  function closeOverlay() {
    if (!overlay || !overlay.open) return;
    clearTimeout(overlay.timer);
    overlay.open = false;
    if (overlay.weeks !== 2) { overlay.weeks = 2; idle(() => { if (overlay && !overlay.open) drawOverlay(); }); }   // two at first, next time too
    overlay.el.classList.remove("cal-open-now");
    overlay.el.setAttribute("aria-hidden", "true");
    if (document.activeElement && overlay.el.contains(document.activeElement)) document.activeElement.blur();
    if (overlay.opener && overlay.opener.isConnected) overlay.opener.focus({ preventScroll: true });
    overlay.opener = null;
  }

  // ── The widget ──
  let mountedCount = 0;          // calendar widgets on the page (they share the one full-screen overlay)
  let stampSeq = 0;               // each new read of the data, so the overlay knows to draw again
  const states = new WeakMap();   // el → {w, api, weeks, mode, ro, tick}

  function render(el) {
    const s = states.get(el);
    const data = s.w.data || {};
    const grid = !!(data.weeks && data.weeks.days && data.weeks.days.length === 14) && el.clientWidth >= GRID_MIN;
    s.mode = grid ? "grid" : "list";
    drawSeq += 1;
    if (grid) {
      drawGrid(el, data, s.weeks, s.api, { title: "Calendar" });
      fit(el);
    } else {
      drawList(el, data, s.api);
    }
    if (window.lucide) window.lucide.createIcons();
    prepareOverlay(data, s.api);
  }

  Dana.widget("calendar", {
    style: "widget.css",
    bare: true,
    mount(el, w, api) {
      mountedCount += 1;
      if (w.data) w.data._stamp = (stampSeq += 1);
      const s = { w, api, weeks: savedWeeks(w), mode: "", ro: null, tick: null, width: 0 };
      states.set(el, s);
      el.classList.add("cal-body");
      el.addEventListener("click", (e) => {
        const sw = e.target.closest(".cal-sw");
        if (sw) {
          s.weeks = Number(sw.dataset.weeks);
          saveWeeks(s.w, s.weeks);
          setWeeks(el, s.w.data, s.weeks);
          return;
        }
        if (e.target.closest(".cal-switch")) return;
        openOverlay(s.w.data, api);   // a tap anywhere else on the calendar: full screen
      });
      el.addEventListener("keydown", (e) => {
        if ((e.key === "Enter" || e.key === " ") && !e.target.closest(".cal-switch")) { e.preventDefault(); openOverlay(s.w.data, api, true); }
      });
      if (window.ResizeObserver) {
        s.ro = new ResizeObserver(() => {
          const wide = el.clientWidth >= GRID_MIN;
          if ((s.mode === "grid") !== wide && s.w.data && s.w.data.weeks) render(el);
          else if (s.mode === "grid") fit(el);
        });
        s.ro.observe(el);
      }
      // Every minute: what has ended dims, the now line moves, at midnight today moves on.
      s.tick = setInterval(() => { if (!document.hidden) render(el); }, 60 * 1000);
      render(el);
    },
    update(el, w) {
      if (w.data) w.data._stamp = (stampSeq += 1);
      const s = states.get(el);
      if (setting(s.w) !== setting(w)) { s.w = w; s.weeks = savedWeeks(w); } else s.w = w;
      render(el);
    },
    unmount(el) {
      const s = states.get(el);
      if (!s) return;
      clearInterval(s.tick);
      if (s.ro) s.ro.disconnect();
      states.delete(el);
      mountedCount -= 1;
      if (mountedCount <= 0) removeOverlay();   // the last calendar on the page; the others share the overlay
    },
  });
})();
