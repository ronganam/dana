/* The essentials addon's dashboard widgets (server/docs/dashboard.md): the clock with the weather, Today and Live.
 * Registered with Dana.widget (static/dana.js); the data comes from addons/essentials/hooks.py.
 *
 * Today shows the day (server/docs/day.md): what asks now, what is ahead and tomorrow, by title only. Today and Live are acted on from the room: each row is a button (touch, or a TV remote's D-pad: arrows move the
 * focus, OK opens it); an open card's row shows its actions (POST /api/now/act: Done, Snooze, Approve / Deny…), a
 * Live row its buttons (POST /api/live/{id}/act, DELETE /api/live/{id}). After an action the widget reads again. */
(() => {
  "use strict";
  const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
  const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  const pad = (n) => String(n).padStart(2, "0");
  const rtl = (text) => /[֐-׿؀-ۿ]/.test(text || "");

  function weatherLine(w) {
    if (!w || w.temperature == null) return "";
    const parts = [`${Math.round(w.temperature)}°`, w.condition ? w.condition.charAt(0).toUpperCase() + w.condition.slice(1) : ""];
    if (w.high != null && w.low != null) parts.push(`${Math.round(w.high)}° / ${Math.round(w.low)}°`);
    if (w.rain_chance) parts.push(`${w.rain_chance}% rain`);
    return parts.filter(Boolean).join(" · ");
  }

  // The time is the device's own clock; seconds only by day (dropped in night mode).
  Dana.widget("clock", {
    style: "widgets.css",
    bare: true,
    mount(el, w, api) {
      el.innerHTML = `<div class="ew-clock"><span class="ew-date"></span><span class="ew-time"><span class="ew-hm"></span><span class="ew-sec"></span></span>`
        + `<span class="ew-weather dw-sub"></span></div>`;
      const date = el.querySelector(".ew-date"), hmEl = el.querySelector(".ew-hm"), secEl = el.querySelector(".ew-sec");
      const tick = () => {
        const now = new Date();
        date.textContent = w.size === "small" ? `${DAYS[now.getDay()].slice(0, 3)} ${now.getDate()} ${MONTHS[now.getMonth()].slice(0, 3)}`
          : `${DAYS[now.getDay()]} ${now.getDate()} ${MONTHS[now.getMonth()]}`;
        const hm = `${pad(now.getHours())}:${pad(now.getMinutes())}`;
        // The seconds are a small suffix, so the hours and minutes get the width (read from the bed).
        if (hmEl.textContent !== hm) hmEl.textContent = hm;
        secEl.textContent = api.night() || w.size === "small" ? "" : `:${pad(now.getSeconds())}`;
      };
      tick();
      el._tick = setInterval(tick, 1000);
      this.update(el, w, api);
    },
    update(el, w, api) {
      api.setValue(el.querySelector(".ew-weather"), weatherLine(w.data && w.data.weather));
    },
    unmount(el) { clearInterval(el._tick); },
  });

  // ── Today: what asks now (rows that open into their actions), then what is ahead and tomorrow ──
  function nowRow(i, api, open) {
    const acts = (i.actions || []);
    const strip = open && acts.length
      ? `<div class="ew-acts">${acts.map((a, n) => `<button type="button" class="dw-pill ew-act" data-act="${n}">${api.esc(a.label)}</button>`).join("")}</div>`
      : "";
    return `<li class="ew-row${open ? " open" : ""}"><button type="button" class="dw-item ew-press"`
      + ` data-id="${api.esc(i.id)}" aria-expanded="${open}"${acts.length ? "" : " aria-disabled=\"true\""}>`
      + `<span class="dw-dot ew-kind-${api.esc(i.kind)}"></span><span class="ew-text"><span class="ew-title" dir="auto">${api.esc(i.title)}</span>`
      + (i.source ? `<span class="ew-source" dir="auto">${api.esc(i.source)}</span>` : "") + `</span></button>${strip}</li>`;
  }

  const later = (n) => `+${n} later today`;

  /** What comes, as plain rows: a time or a moment ("When you get home"), and the titles. */
  function aheadHtml(day, api, max) {
    const d = day || {};
    const line = (t) => `<span class="ew-ahead-title" dir="auto">${api.esc(t)}</span>`;
    const rows = [...(d.anytime || []).length ? [{ when: "Today", titles: d.anytime }] : [], ...(d.ahead || [])].filter((p) => (p.titles || []).length);
    const shown = rows.slice(0, max);
    const row = (p) => `<li class="ew-ahead${/^\d/.test(p.when) ? "" : " moment"}"><span class="ew-ahead-when">${api.esc(p.when)}</span>`
      + `<span class="ew-ahead-titles">${p.titles.map(line).join("")}</span></li>`;
    const t = d.tomorrow;
    return (shown.length ? `<ul class="ew-line">${shown.map(row).join("")}</ul>` : "")
      + (rows.length > shown.length ? `<div class="dw-sub dw-mute ew-later">${later(rows.length - shown.length)}</div>` : "")
      + (t ? `<div class="ew-ahead moment ew-tomorrow"><span class="ew-ahead-when">Tomorrow</span><span class="ew-ahead-titles">${line(t.first || `${t.count} planned`)}</span></div>` : "");
  }

  /** Leaves out the last rows ahead until the widget fits its place (a small cell shows what asks and the next thing);
   *  what was left out is counted, never cut in half. */
  function fitAhead(el, day) {
    const d = day || {}, all = ((d.anytime || []).length ? 1 : 0) + (d.ahead || []).filter((p) => (p.titles || []).length).length;
    const list = el.querySelector(".ew-line"), asks = el.querySelector(".dw-list");
    if (asks) asks.style.flexShrink = "0";   // what asks keeps its place; the rows ahead give way
    while (list && list.lastElementChild && el.scrollHeight > el.clientHeight + 1) {
      list.lastElementChild.remove();
      let more = el.querySelector(".ew-later");
      if (!more) { list.insertAdjacentHTML("afterend", `<div class="dw-sub dw-mute ew-later"></div>`); more = list.nextElementSibling; }
      more.textContent = later(all - list.children.length);
    }
    for (const last of [".ew-tomorrow", ".ew-later", ".ew-lede", ".ew-going"]) {
      if (el.scrollHeight > el.clientHeight + 1) el.querySelectorAll(last).forEach((n) => n.remove());
    }
    if (asks) asks.style.flexShrink = "";
  }

  /** Arrow keys move the focus between a widget's buttons (a TV remote's D-pad). */
  function dpad(el) {
    el.addEventListener("keydown", (e) => {
      if (!["ArrowDown", "ArrowUp", "ArrowLeft", "ArrowRight"].includes(e.key)) return;
      const all = [...el.querySelectorAll("button:not([disabled])")];
      const i = all.indexOf(document.activeElement);
      if (i < 0) return;
      const next = all[i + (e.key === "ArrowDown" || e.key === "ArrowRight" ? 1 : -1)];
      if (next) { next.focus(); e.preventDefault(); }
    });
  }

  Dana.widget("now", {
    style: "widgets.css",
    mount(el, w, api) {
      el._open = el._open || "";
      dpad(el);
      el.addEventListener("click", async (e) => {
        const actBtn = e.target.closest("[data-act]");
        const row = e.target.closest("[data-id]");
        const items = (el._w.data && el._w.data.items) || [];
        if (actBtn) {
          const item = items.find((i) => i.id === el._open);
          const a = item && (item.actions || [])[+actBtn.dataset.act];
          if (!a) return;
          actBtn.disabled = true;
          const r = await api.json("POST", "/api/now/act", { id: item.id, action: a.action, args: a.args });
          el._open = "";
          el._note = r.body && (r.body.message || r.body.error) || (r.status ? "" : "No connection");
          api.refresh();
          return;
        }
        if (row) {
          el._open = el._open === row.dataset.id ? "" : row.dataset.id;
          this.update(el, el._w, api);
          const again = el.querySelector(`[data-id="${CSS.escape(row.dataset.id)}"]`);
          if (again) again.focus();
        }
      });
      this.update(el, w, api);
    },
    update(el, w, api) {
      el._w = w;
      const d = w.data || {};
      const items = d.items || [];
      if (el._open && !items.some((i) => i.id === el._open)) el._open = "";
      const note = el._note ? `<div class="dw-sub ew-note" role="status">${api.esc(el._note)}</div>` : "";
      el._note = "";
      const going = ((d.day || {}).happening || []).map((t) => `<div class="ew-going" dir="auto">${api.esc(t)}</div>`).join("");
      const ahead = aheadHtml(d.day, api, { small: 2, medium: 4 }[w.size] || 8);
      if (!items.length) {
        const calm = "Nothing needs you right now.";
        el.innerHTML = note + going + (ahead ? `<div class="dw-sub ew-lede" dir="auto">${api.esc(d.lede || calm)}</div>${ahead}`
          : `<div class="dw-empty">${api.esc(d.lede || calm)}</div>`);
        fitAhead(el, d.day);
        return;
      }
      const more = d.total > items.length ? `<div class="dw-sub dw-mute">+${d.total - items.length} more</div>` : "";
      el.innerHTML = note + (d.lede ? `<div class="dw-sub ew-lede" dir="auto">${api.esc(d.lede)}</div>` : "") + going
        + `<ul class="dw-list">${items.map((i) => nowRow(i, api, i.id === el._open)).join("")}</ul>${more}${ahead}`;
      fitAhead(el, d.day);
    },
  });

  // ── Live: the user's live activities with their buttons ──
  const pad2 = (n) => String(n).padStart(2, "0");
  function liveTimer(a, now) {
    const t = a.countdown && Date.parse(a.countdown.to), s = a.since && Date.parse(a.since);
    const fmt = (sec) => (sec >= 3600 ? `${Math.floor(sec / 3600)} h ${pad2(Math.floor(sec % 3600 / 60))}` : `${Math.floor(sec / 60)}:${pad2(sec % 60)}`);
    if (t) { const left = Math.ceil((t - now) / 1000); return left > 0 ? `${a.countdown.label ? a.countdown.label + " in " : "In "}${fmt(left)}` : (a.countdown.label || "Now"); }
    if (s) return fmt(Math.max(0, Math.floor((now - s) / 1000)));
    return "";
  }
  function shown(a) {   // the selected choice's display fields over the activity's (docs/live.md)
    const c = (a.choices || []).find((x) => x.key === a.selected) || null;
    return c ? { ...a, ...Object.fromEntries(Object.entries(c).filter(([k]) => k !== "key")) } : a;
  }
  function liveRow(a, api) {
    const v = a.ended ? { ...a, title: (a.final && a.final.title) || a.title, text: (a.final && a.final.text) || "" } : shown(a);
    const acts = a.ended ? [] : (a.actions || []).filter((x) => x.kind === "server" || x.kind === "stop");
    return `<li class="ew-live ew-tone-${api.esc(v.tone || "neutral")}${a.ended ? " ended" : ""}" data-live="${api.esc(a.id)}">`
      + `<div class="ew-live-main"><span class="ew-live-title${rtl(v.title) ? " dw-rtl" : ""}">${api.esc(v.title)}</span>`
      + `<span class="dw-end ew-live-timer"></span></div>`
      + (v.text ? `<div class="dw-sub${rtl(v.text) ? " dw-rtl" : ""}">${api.esc(v.text)}</div>` : "")
      + (acts.length ? `<div class="ew-acts">${acts.map((x) => `<button type="button" class="dw-pill ew-act" data-live-act="${api.esc(x.kind === "stop" ? "stop" : x.id)}">${api.esc(x.label)}</button>`).join("")}</div>` : "")
      + `</li>`;
  }

  Dana.widget("live", {
    style: "widgets.css",
    mount(el, w, api) {
      dpad(el);
      el.addEventListener("click", async (e) => {
        const b = e.target.closest("[data-live-act]");
        const row = e.target.closest("[data-live]");
        if (!b || !row) return;
        b.disabled = true;
        const id = encodeURIComponent(row.dataset.live), act = b.dataset.liveAct;
        if (act === "stop") await api.json("DELETE", `/api/live/${id}`);
        else await api.json("POST", `/api/live/${id}/act`, { action: act });
        api.refresh();
      });
      el._tick = setInterval(() => this.tick(el), 1000);
      this.update(el, w, api);
    },
    tick(el) {
      const acts = (el._w && el._w.data && el._w.data.activities) || [];
      const now = Date.now();
      el.querySelectorAll("[data-live]").forEach((row) => {
        const a = acts.find((x) => x.id === row.dataset.live);
        const t = row.querySelector(".ew-live-timer");
        if (a && t && !a.ended) t.textContent = liveTimer(shown(a), now);
      });
    },
    update(el, w, api) {
      el._w = w;
      const acts = (w.data && w.data.activities) || [];
      el.innerHTML = acts.length ? `<ul class="dw-list">${acts.map((a) => liveRow(a, api)).join("")}</ul>`
        : `<div class="dw-empty">Nothing going on right now.</div>`;
      this.tick(el);
    },
    unmount(el) { clearInterval(el._tick); },
  });
})();
