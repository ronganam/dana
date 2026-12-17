/* The Home Assistant addon's dashboard widgets (server/docs/dashboard.md): Climate, Room (a room's AC with its
 * lights and fans), Lights, Home Assistant (chosen entities) and Batteries, from addons/homeassistant/widgets.py. Controls call POST /api/ha/service
 * (the dashboard owner's Home Assistant), then read the widget again. Registered with Dana.widget (static/dana.js). */
(() => {
  "use strict";
  const MODE_ICONS = { off: "power", cool: "snowflake", heat: "flame", fan_only: "fan", dry: "droplet", auto: "refresh-cw", heat_cool: "thermometer" };
  const MODE_NAMES = { off: "Off", cool: "Cool", heat: "Heat", fan_only: "Fan", dry: "Dry", auto: "Auto", heat_cool: "Auto" };
  const SHOWN_MODES = ["off", "cool", "heat", "fan_only", "dry", "auto", "heat_cool"];
  const FAN_NAMES = { auto: "Auto", low: "Low", mid: "Mid", medium: "Mid", middle: "Mid", high: "High", quiet: "Quiet", turbo: "Turbo" };
  const fmt = (n) => (n == null ? "--" : (Math.round(n * 10) / 10).toString());
  const cap = (s) => String(s ?? "").charAt(0).toUpperCase() + String(s ?? "").slice(1).replace(/_/g, " ");
  const HOLD_MS = 6000;   // a value just set is shown over what Home Assistant answers for this long

  // ── Presses: what was just pressed is shown at once and wins over reads for HOLD_MS (no flicker back) ──
  function hold(el, key, value) { (el._hold = el._hold || {})[key] = { value, until: Date.now() + HOLD_MS }; }
  function held(el, key, fallback) {
    const h = el._hold && el._hold[key];
    return h && h.until > Date.now() ? h.value : fallback;
  }
  function forget(el, keys) { keys.forEach((k) => { if (el._hold) delete el._hold[k]; }); }
  /** One call `ms` after the last of several presses in a row (− / + pressed again and again). */
  function later(el, key, ms, fn) {
    el._later = el._later || {};
    clearTimeout(el._later[key]);
    el._later[key] = setTimeout(fn, ms);
  }
  function cancel(el, key) { if (el._later) { clearTimeout(el._later[key]); delete el._later[key]; } }
  function cancelAll(el) { Object.values(el._later || {}).forEach(clearTimeout); }

  /** Calls Home Assistant, then reads the widget again; a call that fails lets go of what it held (`keys`) at
   *  once, so the screen shows the real state, and when the holds run out the widget reads again. */
  async function service(el, api, keys, domain, name, entity, data) {
    try {
      await api.call("/api/ha/service", { body: { domain, service: name, entity_id: entity, service_data: data || {} } });
    } catch (e) {
      console.warn("[dashboard] Home Assistant:", e.message);
      if (el) { forget(el, keys); api.refresh(); return; }
    }
    setTimeout(() => api.refresh(), 900);
    if (el) later(el, "expire", HOLD_MS + 300, () => api.refresh());
  }

  /** Draws `html` into the widget, keeping the focus on the same control (a TV remote, a keyboard). A read that
   *  lands while a finger is down waits for it to lift, so the press it started is not lost. */
  function paint(el, api, html) {
    if (el._down) { el._paint = html; return; }
    el._paint = null;
    const k = el.contains(document.activeElement) && document.activeElement.dataset ? document.activeElement.dataset.k : "";
    el.innerHTML = html;
    api.icons();
    if (k) {
      const again = el.querySelector(`[data-k="${CSS.escape(k)}"]`);
      if (again && !again.disabled) again.focus({ preventScroll: true });
    }
  }
  function trackPointer(el, api) {
    el.addEventListener("pointerdown", () => { el._down = true; });
    const up = () => {
      if (!el._down) return;
      el._down = false;
      if (el._paint != null) setTimeout(() => { if (el._paint != null && !el._down) paint(el, api, el._paint); }, 0);
    };
    el._up = up;
    window.addEventListener("pointerup", up, true);
    window.addEventListener("pointercancel", up, true);
  }
  function untrack(el) {
    if (!el._up) return;
    window.removeEventListener("pointerup", el._up, true);
    window.removeEventListener("pointercancel", el._up, true);
  }

  // ── The climate block: name and room reading, the target with − / +, the modes, the AC's fan ──
  const degrees = (n) => `<span class="hr-num">${fmt(n)}<sup>°</sup></span>`;
  function climateHtml(el, d, api) {
    if (!d || !d.entity_id) {
      return `<div class="hr-ac hr-missing"><div class="dw-empty">${api.esc(d && d.wanted ? `${d.wanted} was not found` : "No climate device in Home Assistant")}</div></div>`;
    }
    const id = d.entity_id;
    const mode = held(el, `mode:${id}`, d.mode);
    const fan = held(el, `fan:${id}`, d.fan_mode);
    const target = held(el, `target:${id}`, d.target);
    const off = mode === "off";
    const noTarget = target == null || off ? " disabled" : "";   // off: a new target would turn some ACs on
    const reading = [d.current != null ? `${fmt(d.current)}°` : "", d.humidity != null ? `${fmt(d.humidity)}%` : ""].filter(Boolean).join(" · ");
    const modes = SHOWN_MODES.filter((m) => (d.modes || []).includes(m));
    const fans = (d.fan_modes || []).slice(0, 5);
    const k = (what) => api.esc(`${what}:${id}`);
    return `<div class="hr-ac${off ? " hr-off" : ""}" data-climate="${api.esc(id)}">`
      + `<div class="hr-ac-head"><span class="hr-ac-name" dir="auto">${api.esc(d.name)}</span>`
      + (reading ? `<span class="hr-ac-now" title="In the room">${api.esc(reading)}</span>` : "") + `</div>`
      + `<div class="hr-target"><button type="button" class="hr-step" data-temp="-1" data-k="${k("t-")}" aria-label="Lower"${noTarget}>&minus;</button>`
      + `<span class="hr-set" aria-live="polite">${degrees(target)}</span>`
      + `<button type="button" class="hr-step" data-temp="1" data-k="${k("t+")}" aria-label="Raise"${noTarget}>+</button></div>`
      + (modes.length ? `<div class="hr-seg hr-modes" role="group" aria-label="Mode">${modes.map((m) =>
        `<button type="button" class="hr-mode hr-m-${m}${mode === m ? " active" : ""}" data-mode="${api.esc(m)}" data-k="${k(`m-${m}`)}" aria-pressed="${mode === m}" aria-label="${MODE_NAMES[m] || cap(m)}" title="${MODE_NAMES[m] || cap(m)}">`
        + `<i data-lucide="${MODE_ICONS[m] || "circle"}"></i><span>${MODE_NAMES[m] || cap(m)}</span></button>`).join("")}</div>` : "")
      + (fans.length ? `<div class="hr-seg hr-fans" role="group" aria-label="AC fan">${fans.map((f) =>
        `<button type="button" class="hr-fan${fan === f ? " active" : ""}" data-fan="${api.esc(f)}" data-k="${k(`f-${f}`)}" aria-pressed="${fan === f}"${off ? " disabled" : ""}>`
        + `${api.esc(FAN_NAMES[String(f).toLowerCase()] || cap(f))}</button>`).join("")}</div>` : "")
      + `</div>`;
  }

  /** Presses inside a climate block (delegated once on the widget's element). */
  function climatePress(el, api, e) {
    const box = e.target.closest("[data-climate]");
    if (!box) return false;
    const id = box.dataset.climate;
    const d = el._climate;
    if (!d || d.entity_id !== id) return false;
    const t = e.target.closest("[data-temp]");
    if (t) {
      const cur = held(el, `target:${id}`, d.target);
      if (cur == null || t.disabled || held(el, `mode:${id}`, d.mode) === "off") return true;
      const next = Math.min(d.max ?? 32, Math.max(d.min ?? 16, Math.round((cur + Number(t.dataset.temp) * (d.step || 0.5)) * 10) / 10));
      hold(el, `target:${id}`, next);
      box.querySelector(".hr-set").innerHTML = degrees(next);
      later(el, `target:${id}`, 700, () => service(el, api, [`target:${id}`], "climate", "set_temperature", id, { temperature: next }));
      return true;
    }
    const m = e.target.closest("[data-mode]");
    if (m) {
      const mode = m.dataset.mode;
      if (mode === "off") cancel(el, `target:${id}`);   // a temperature still waiting to go would turn it back on
      hold(el, `mode:${id}`, mode);
      box.querySelectorAll("[data-mode]").forEach((b) => {
        const on = b === m;
        b.classList.toggle("active", on);
        b.setAttribute("aria-pressed", String(on));
      });
      box.classList.toggle("hr-off", mode === "off");
      box.querySelectorAll("[data-fan], [data-temp]").forEach((b) => { b.disabled = mode === "off" || (b.dataset.temp && d.target == null); });
      service(el, api, [`mode:${id}`], "climate", mode === "off" ? "turn_off" : "set_hvac_mode", id, mode === "off" ? {} : { hvac_mode: mode });
      return true;
    }
    const f = e.target.closest("[data-fan]");
    if (f && !f.disabled) {
      hold(el, `fan:${id}`, f.dataset.fan);
      box.querySelectorAll("[data-fan]").forEach((b) => {
        b.classList.toggle("active", b === f);
        b.setAttribute("aria-pressed", String(b === f));
      });
      service(el, api, [`fan:${id}`], "climate", "set_fan_mode", id, { fan_mode: f.dataset.fan });
      return true;
    }
    return true;
  }

  Dana.widget("ha_climate", {
    style: "widget.css",
    bare: true,
    mount(el, w, api) {
      el.classList.add("hr-body");
      trackPointer(el, api);
      el.addEventListener("click", (e) => climatePress(el, api, e));
      this.update(el, w, api);
    },
    update(el, w, api) {
      el._climate = w.data || {};
      paint(el, api, `<div class="hr-wrap">${climateHtml(el, el._climate, api)}</div>`);
    },
    unmount(el) { cancelAll(el); untrack(el); },
  });

  // ── Room: one room's AC with its lights and fans (a fan with speeds gets − / +) ──
  /** The leading words every name shares ("Bedroom" of "Bedroom AC" and "Bedroom ceiling fan", "Living room" of
   *  "Living room AC" and "Living room lamp"), so rows drop them; each name keeps at least one word of its own. */
  function sharedWord(names) {
    const words = names.map((n) => String(n || "").trim().split(/\s+/));
    if (words.length < 2) return "";
    let n = 0;
    while (words.every((w) => w.length > n + 1 && w[n].toLowerCase() === words[0][n].toLowerCase())) n++;
    return words[0].slice(0, n).join(" ");
  }
  const strip = (name, word) => {
    if (!word || !String(name).trim().toLowerCase().startsWith(word.toLowerCase())) return name;
    const rest = String(name).trim().slice(word.length).trim();
    return rest ? rest.charAt(0).toUpperCase() + rest.slice(1) : name;
  };

  // A fan just switched on resumes at a speed only Home Assistant knows: "On" until a read says which.
  function controlState(c, speed, on) {
    if (c.available === false) return "Unavailable";
    if (!on) return "Off";
    if (c.speeds && speed) return `Speed ${speed} of ${c.speeds}`;
    if (c.brightness != null) return `On · ${c.brightness}%`;
    return "On";
  }
  const speedOf = (el, c, on) => (on ? held(el, `speed:${c.entity_id}`, c.on ? (c.speed || 0) : 0) : 0);

  function controlHtml(el, c, word, api) {
    const id = c.entity_id;
    const on = held(el, `on:${id}`, c.on);
    const speed = speedOf(el, c, on);
    const k = (what) => api.esc(`${what}:${id}`);
    const steps = c.speeds ? `<div class="hr-speed" role="group" aria-label="Speed">`
      + `<button type="button" class="hr-step" data-speed="-1" data-k="${k("s-")}" aria-label="Slower"${on ? "" : " disabled"}>&minus;</button>`
      + `<span class="hr-dots" aria-hidden="true">${Array.from({ length: c.speeds }, (_, i) => `<i class="${on && i < speed ? "lit" : ""}"></i>`).join("")}</span>`
      + `<button type="button" class="hr-step" data-speed="1" data-k="${k("s+")}" aria-label="Faster"${on && speed >= c.speeds ? " disabled" : ""}>+</button></div>` : "";
    return `<div class="hr-row hw-${hueOf(id)}${on ? " hw-on" : ""}${c.available === false ? " hr-gone" : ""}" data-control="${api.esc(id)}">`
      + `<button type="button" class="hr-toggle" data-toggle data-k="${k("on")}" aria-pressed="${on}">`
      + `<i data-lucide="${iconOf(id)}"></i>`
      + `<span class="hw-tile-text"><span class="hw-tile-name" dir="auto">${api.esc(strip(c.name, word))}</span>`
      + `<span class="hw-tile-state">${api.esc(controlState(c, speed, on))}</span></span></button>${steps}</div>`;
  }

  function controlPress(el, api, e) {
    const row = e.target.closest("[data-control]");
    if (!row) return;
    const id = row.dataset.control;
    const c = (el._controls || []).find((x) => x.entity_id === id);
    if (!c || c.available === false) return;
    const domain = id.split(".")[0];
    const on = held(el, `on:${id}`, c.on);
    const speed = speedOf(el, c, on);
    if (e.target.closest("[data-toggle]")) {
      cancel(el, `speed:${id}`);   // a speed still waiting to go would turn it back on
      hold(el, `on:${id}`, !on);
      forget(el, [`speed:${id}`]);
      if (on && c.speeds) hold(el, `speed:${id}`, 0);
      drawRows(el, api);
      service(el, api, [`on:${id}`, `speed:${id}`], domain, on ? "turn_off" : "turn_on", id);
      return;
    }
    const s = e.target.closest("[data-speed]");
    if (s && !s.disabled && c.speeds) {
      const next = Math.max(0, Math.min(c.speeds, speed + Number(s.dataset.speed)));
      hold(el, `speed:${id}`, next);
      hold(el, `on:${id}`, next > 0);
      drawRows(el, api);
      later(el, `speed:${id}`, 600, () => (next > 0
        ? service(el, api, [`on:${id}`, `speed:${id}`], "fan", "set_percentage", id, { percentage: Math.min(100, Math.round(next * 100 / c.speeds)) })
        : service(el, api, [`on:${id}`, `speed:${id}`], "fan", "turn_off", id)));
    }
  }

  function roomHtml(el, api) {
    const climate = el._climate, controls = el._controls;
    const showClimate = !!climate.entity_id || !!climate.wanted || (!controls.length && !climate.none);
    return `<div class="hr-wrap">` + (showClimate ? climateHtml(el, climate, api) : "")
      + (controls.length ? `<div class="hr-controls">${controls.map((c) => controlHtml(el, c, el._word, api)).join("")}</div>`
        : (showClimate && climate.entity_id ? "" : `<div class="dw-empty">Choose the room's lights and fans in the dashboard editor</div>`))
      + `</div>`;
  }
  function drawRows(el, api) { paint(el, api, roomHtml(el, api)); }

  Dana.widget("ha_room", {
    style: "widget.css",
    bare: true,
    mount(el, w, api) {
      el.classList.add("hr-body", "hr-room");
      trackPointer(el, api);
      el.addEventListener("click", (e) => { if (!climatePress(el, api, e)) controlPress(el, api, e); });
      this.update(el, w, api);
    },
    update(el, w, api) {
      const d = w.data || {};
      el._climate = d.climate || {};
      el._controls = d.controls || [];
      el._word = sharedWord([el._climate.entity_id ? el._climate.name : "", ...el._controls.map((c) => c.name)].filter(Boolean));
      el.dataset.controls = String(el._controls.length);
      paint(el, api, roomHtml(el, api));
    },
    unmount(el) { cancelAll(el); untrack(el); },
  });

  // A control's hue by its domain, as on the TV (docs/design.md: a kind the user can learn): lights amber,
  // switches and fans teal, covers sage, locks and alarms rose, media plum, the rest (climate, sensors) sky.
  const DOMAIN_HUES = { light: "amber", switch: "teal", fan: "teal", input_boolean: "teal", script: "teal", scene: "teal",
    automation: "teal", cover: "sage", valve: "sage", vacuum: "sage", lock: "rose", alarm_control_panel: "rose", siren: "rose",
    media_player: "plum", remote: "plum" };
  const hueOf = (entityId) => DOMAIN_HUES[String(entityId || "").split(".")[0]] || "sky";
  const DOMAIN_ICONS = { light: "lightbulb", switch: "toggle-right", fan: "fan", cover: "blinds", lock: "lock", media_player: "tv",
    climate: "thermometer", sensor: "gauge", binary_sensor: "radio", input_boolean: "toggle-right", vacuum: "bot" };
  const iconOf = (entityId) => DOMAIN_ICONS[String(entityId || "").split(".")[0]] || "circle-dot";

  /** One tile: a 3 px start bar in the domain's hue (full when on, half when off), the name, the state under it. */
  function tile(api, { entity_id, name, state, on, press }) {
    const tag = press ? "button" : "div";
    return `<${tag} class="hw-tile hw-${hueOf(entity_id)}${on ? " hw-on" : ""}${press ? " dw-press" : ""}"${press ? ` data-entity="${api.esc(entity_id)}" aria-pressed="${on}"` : ""}>`
      + `<i data-lucide="${iconOf(entity_id)}"></i><span class="hw-tile-text"><span class="hw-tile-name">${api.esc(name)}</span>`
      + `<span class="hw-tile-state">${api.esc(state)}</span></span></${tag}>`;
  }

  /** A tap toggles at once (optimistic) and asks Home Assistant; the widget reads again after. */
  function wireToggles(el, api) {
    el.querySelectorAll("[data-entity]").forEach((b) => b.addEventListener("click", () => {
      const now = !b.classList.contains("hw-on");
      b.classList.toggle("hw-on", now);
      b.setAttribute("aria-pressed", String(now));
      b.querySelector(".hw-tile-state").textContent = now ? "On" : "Off";
      service(null, api, [], b.dataset.entity.split(".")[0], "toggle", b.dataset.entity);
    }));
  }

  Dana.widget("ha_lights", {
    style: "widget.css",
    mount(el, w, api) {
      const lights = (w.data && w.data.lights) || [];
      if (!lights.length) { el.innerHTML = `<div class="dw-empty">No lights in Home Assistant</div>`; return; }
      const on = lights.filter((l) => l.on).length;
      el.innerHTML = `<div class="dw-sub hw-count">${on ? `${on} of ${lights.length} on` : "All off"}</div><div class="hw-grid">`
        + lights.map((l) => tile(api, { entity_id: l.entity_id, name: l.name, on: l.on, press: true,
          state: l.on ? (l.brightness != null ? `On · ${l.brightness}%` : "On") : "Off" })).join("") + `</div>`;
      api.icons();
      wireToggles(el, api);
    },
  });

  Dana.widget("ha_entities", {
    style: "widget.css",
    mount(el, w, api) {
      const list = (w.data && w.data.entities) || [];
      if (!list.length) { el.innerHTML = `<div class="dw-empty">Choose what to show in the dashboard editor</div>`; return; }
      const cap = (s) => String(s ?? "").charAt(0).toUpperCase() + String(s ?? "").slice(1).replace(/_/g, " ");
      const word = (e) => (e.toggles ? (e.state === "on" ? "On" : "Off") : `${cap(e.state)}${e.unit ? " " + e.unit : ""}`);
      const lit = (e) => (e.toggles ? e.state === "on" : !["off", "unavailable", "unknown", "closed", "locked", "idle"].includes(String(e.state)));
      el.innerHTML = `<div class="hw-grid">${list.map((e) => tile(api, { entity_id: e.entity_id, name: e.name, state: word(e),
        on: lit(e), press: Boolean(e.toggles) })).join("")}</div>`;
      api.icons();
      wireToggles(el, api);
    },
  });

  const battColor = (pct) => (pct > 50 ? "var(--sage)" : pct > 20 ? "var(--amber)" : "var(--rose)");
  Dana.widget("ha_batteries", {
    style: "widget.css",
    mount(el, w, api) {
      const list = (w.data && w.data.batteries) || [];
      if (!list.length) { el.innerHTML = `<div class="dw-empty">Choose battery sensors in the dashboard editor</div>`; return; }
      list.sort((a, b) => (a.level ?? 101) - (b.level ?? 101));   // the emptiest first
      el.innerHTML = list.map((b) => {
        const pct = b.level;
        const color = pct == null ? "var(--mute)" : battColor(pct);
        return `<div class="hw-batt"><div class="hw-batt-top"><span>${api.esc(b.name)}</span>`
          + `<b style="color:${pct != null && pct <= 50 ? color : "var(--ink)"}">${pct == null ? "--" : pct}%</b></div>`
          + `<div class="dw-bar"><span style="width:${pct || 0}%;background:${color}"></span></div></div>`;
      }).join("");
    },
  });
})();
