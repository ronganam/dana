/* The web app — the Now screen's pure part (static/app.js says how the app's scripts fit together;
 * the DOM is static/app-now.js). Sets globalThis.DanaNow; no DOM here, tested by tests/test_web_now.mjs.
 *
 * Everything comes from one GET /api/now payload (server/docs/now.md): the header (the date, the lede or a
 * calm line), the day track and the day's items, the hue of a card by its kind, what an action sends, what a client
 * action opens, an action applied optimistically (and undone on an error), a refresh reconciled with what
 * is on screen (only new cards rise in), the notifications line and the "Updated … ago" note.
 * A card is rendered from its fields and blocks only: no addon is named, a kind only picks a hue; the one
 * exception is a notification's app icon, served by the phone's /api/phone/app-icons (docs/notifications.md).
 */
(() => {
  "use strict";

  const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
  const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
                  "October", "November", "December"];

  // A card's hue by its kind (web-design.md, the hues); a kind Dana does not know (an addon's own) is sky.
  const KIND_HUES = { approval: "ember", notification: "teal", suggestion: "plum", reminder: "amber",
                      money: "sage", check: "rose", reconnect: "rose", review: "sky", job: "ember" };

  /** The hue of a Now card: by kind; a call's suggestion is sage, a charge that stands out rose. */
  function hueOf(item) {
    const kind = item && item.kind;
    const ref = (item && item.ref) || {};
    if (kind === "suggestion" && ref.type === "call") return "sage";
    if (ref.type === "transaction") return "rose";   // money out
    return Object.prototype.hasOwnProperty.call(KIND_HUES, kind) ? KIND_HUES[kind] : "sky";
  }

  /** The hue of an item of the day strip: events sky, reminders amber, anything else sky. */
  function dayHue(it) {
    return it && it.kind === "reminder" ? "amber" : "sky";
  }

  /** {y, mo, d, h, mi} of a local ISO time as the server wrote it ("2026-11-22T14:58:55+02:00"): the
   *  user's own clock, whatever zone the browser is in. Null when it does not read. */
  function parts(iso) {
    const m = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})/.exec(String(iso || ""));
    return m ? { y: +m[1], mo: +m[2], d: +m[3], h: +m[4], mi: +m[5] } : null;
  }

  /** "Sunday, 22 November" for the payload's `now`; "" when it does not read. */
  function dateLine(iso) {
    const p = parts(iso);
    if (!p) return "";
    const wd = new Date(Date.UTC(p.y, p.mo - 1, p.d)).getUTCDay();
    return `${DAYS[wd]}, ${p.d} ${MONTHS[p.mo - 1]}`;
  }

  /** Minutes since midnight on the user's clock: the payload's `now` plus the time since it was fetched. */
  function minutesNow(iso, fetchedAt, at) {
    const p = parts(iso);
    if (!p) return null;
    const passed = Math.max(0, Math.floor(((at || 0) - (fetchedAt || 0)) / 60000));
    return Math.min(24 * 60 - 1, p.h * 60 + p.mi + passed);
  }

  /** "HH:MM" of minutes since midnight. */
  function clock(minutes) {
    const m = Math.max(0, Math.floor(minutes || 0));
    return `${String(Math.floor(m / 60) % 24).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
  }

  /** The header's line: the server's lede; without one a calm line ("Nothing needs you right now." only
   *  when nothing waits, else one from the time of day). */
  function ledeLine(payload) {
    const lede = payload && typeof payload.lede === "string" ? payload.lede.trim() : "";
    if (lede) return lede;
    const items = needsItems(payload);
    if (!items.length) return "Nothing needs you right now.";
    const p = parts(payload && payload.now);
    const h = p ? p.h : 12;
    if (h < 5) return "Still up.";
    if (h < 12) return "Good morning.";
    if (h < 18) return "Good afternoon.";
    return "Good evening.";
  }

  const toMinutes = (t) => {
    const m = /^(\d{1,2}):(\d{2})$/.exec(String(t || ""));
    return m ? +m[1] * 60 + +m[2] : null;
  };

  /** What a day item refers to: its first `<type>_id` field ({type: "task", id} for `task_id`), or null. */
  function dayRef(it) {
    for (const [k, v] of Object.entries(it || {})) {
      const m = /^([a-z][a-z0-9]*)_id$/.exec(k);
      if (m && v !== null && v !== undefined && v !== "") return { type: m[1], id: String(v) };
    }
    return null;
  }

  const isHour = (slot) => /^\d{1,2}$/.test(String(slot && slot.key));
  const hourLabel = (key) => `${String(key).padStart(2, "0")}:00`;

  /** The day's items: {show, calendarNote, cells}. Cells, in order: the hour slots with items, then "At home" /
   *  "On waking" when they hold something (empty slots are left out: the track shows the free hours). Each item
   *  gets its hue, its `ref`, `past` (its time has gone by on the user's clock) and `next` (the first one still
   *  to come). Nothing in any slot: hidden (`show` false); the calendar note still shows when the calendar
   *  couldn't be read. */
  function dayCells(day, minutes) {
    const slots = (day && Array.isArray(day.slots)) ? day.slots : [];
    const calendarNote = Boolean(day && day.calendar === false);
    const cells = [];
    for (const s of slots) {
      const items = s && Array.isArray(s.items) ? s.items : [];
      if (!items.length) continue;
      cells.push({
        key: String(s.key), type: isHour(s) ? "hour" : String(s.key), label: s.label || hourLabel(s.key),
        items: items.map(it => {
          const t = toMinutes(it && it.time);
          return { ...it, hue: dayHue(it), ref: dayRef(it), past: t !== null && minutes !== null && t < minutes, next: false };
        }),
      });
    }
    if (!cells.length) return { show: false, calendarNote, cells: [] };
    // The next item: the first timed one still to come, else the first one of all.
    const all = cells.flatMap(c => c.items);
    const next = all.find(it => it.time && !it.past) || all.find(it => !it.past);
    if (next) next.next = true;
    return { show: true, calendarNote, cells };
  }

  /** The place title: a greeting from the user's clock ("Good evening"; "Still up" in the small hours). */
  function greeting(iso) {
    const p = parts(iso);
    const h = p ? p.h : 12;
    if (h < 5) return "Still up";
    if (h < 12) return "Good morning";
    if (h < 18) return "Good afternoon";
    return "Good evening";
  }

  /** The header: {title, date, lede}. The lede is the server's line ("Noa at 19:30, rain after nine."), shown
   *  as one plain sentence under the date; "" when it wrote none. */
  function header(payload) {
    const d = payload || {};
    return { title: greeting(d.now), date: dateLine(d.now), lede: typeof d.lede === "string" ? d.lede.trim() : "" };
  }

  /** The calm sentence when nothing needs the user (no needs-you card on screen): one plain line, else "". */
  function calmLine(payload, shownItems) {
    const items = shownItems || (payload && payload.items) || [];
    return items.length ? "" : "Nothing needs you right now.";
  }

  /** The cards of Now's queue: a connected app's calls waiting for the user (`held`: approval cards of their
   *  own key, server/docs/now.md "Held calls") first, then `items`. */
  function needsItems(payload) {
    const held = payload && Array.isArray(payload.held) ? payload.held : [];
    const items = payload && Array.isArray(payload.items) ? payload.items : [];
    return [...held, ...items];
  }

  /** Approve / Deny of a held call: {path, body} of `POST /api/connector/held/{id}` (its `answer`), or null for
   *  any other card or action (those go to /api/now/act). `read`: the approve comes from the approval card's yes,
   *  which acts only once the whole text shows (opened, when long): only then does the body say `read: true`, without
   *  which the server refuses an approve (409 read_first; server/docs/connector.md, "Approve only on the card"). */
  function heldRequest(item, action, read) {
    if (!item || !item.ref || item.ref.type !== "held" || !action || !["approve", "deny"].includes(action.action)) return null;
    const body = { action: action.action };
    if (read && action.action === "approve") body.read = true;
    return { path: item.answer || `/api/connector/held/${encodeURIComponent(item.ref.id)}`, body };
  }

  /** What answering a held call came to: {ok, message} (ok: the card stays gone). */
  function heldOutcome(status, body) {
    const held = body && body.held;
    if (status === 200 && held) {
      return { ok: true, message: { approved: "Done", failed: "That didn't work", denied: "Denied" }[held.status] || "Done" };
    }
    if (status === 409 && body && (body.error === "read_first" || body.error === "paused") && body.detail) return { ok: false, message: body.detail };
    if (status === 409) return { ok: false, message: "Already answered, or it expired" };
    if (status === 404) return { ok: false, message: "That isn't waiting any more" };
    return { ok: false, message: status ? `Couldn't do that (${status})` : "No connection: nothing changed" };
  }

  /** An approval answered in place: {view, yes, no} (the indexes of its approve / deny actions in `secondary`),
   *  or null (a pick, or a card without its words: the row's pill opens the thread). */
  function approvalOf(item) {
    if (item && item.kind === "job") return jobApprovalOf(item);
    if (!item || item.kind !== "approval" || !item.card || typeof item.card !== "object") return null;
    const sec = Array.isArray(item.secondary) ? item.secondary : [];
    const yes = sec.findIndex(a => a && a.action === "approve");
    const no = sec.findIndex(a => a && a.action === "deny");
    if (yes < 0 || no < 0) return null;
    const C = globalThis.DanaCards;
    const view = C ? C.approvalView({ card: item.card, asked: item.asked })
      : { kind: "other", question: item.card.question || item.title, why: "", body: item.card.body || "", bodyLabel: "", facts: [], asked: item.asked || "" };
    // The buttons say what the server labelled them (its card's yes / no words).
    view.yes = sec[yes].label || view.yes;
    view.no = sec[no].label || view.no;
    return { view, yes, no };
  }

  /** A job's decision card (`kind` "job", server/docs/jobs.md "Now") whose primary approves and which can be
   *  denied: the approval card it is, answered in place. The question is its title, the exact words its `text`
   *  block; yes is the primary ("p"), no the deny action; "Open job" a text button. Null for a job's other cards
   *  (a choice, a question: rows with "Open job" / "Answer"). */
  function jobApprovalOf(item) {
    const sec = Array.isArray(item.secondary) ? item.secondary : [];
    const no = sec.findIndex(a => a && a.action === "deny");
    if (!item.primary || item.primary.action !== "approve" || no < 0) return null;
    const text = (Array.isArray(item.blocks) ? item.blocks : []).find(b => b && b.type === "text" && b.text);
    const C = globalThis.DanaCards;
    const yesWord = String(item.primary.label || "");
    const view = C ? C.approvalView({ card: { question: item.title, body: text ? text.text : "", yes: yesWord, no: sec[no].label } })
      : { kind: "other", question: item.title || "", why: "", body: text ? text.text : "", bodyLabel: "", facts: [], asked: "" };
    view.yes = yesWord || view.yes;
    view.no = sec[no].label || view.no;
    const open = sec.findIndex(a => a && a.client && a.action === "open");
    return { view, yes: "p", no, open: open < 0 ? null : open, openLabel: open < 0 ? "" : String(sec[open].label || "") };
  }

  /** "Dana is on it" (server/docs/jobs.md, "Now"), from GET /api/jobs: {show, count, rows: [{id, title, state,
   *  chip: {label, tone} | null, open}], more: "All jobs · N" | ""}; at most `max` rows (5), in the server's order.
   *  Shown only with an active job. */
  function jobsView(payload, max = 5) {
    const jobs = (payload && Array.isArray(payload.jobs) ? payload.jobs : []).filter(j => j && j.id !== undefined && j.id !== null);
    const counts = (payload && payload.counts) || {};
    const count = Number.isFinite(counts.active) ? counts.active : jobs.length;
    const rows = jobs.slice(0, max).map(j => ({
      id: String(j.id),
      title: String(j.title || ""),
      state: String(j.state || ""),
      chip: j.chip && j.chip.label ? { label: String(j.chip.label), tone: String(j.chip.tone || "") } : null,
      open: String(j.open || ""),
    }));
    return { show: rows.length > 0, count, rows, more: count > rows.length && rows.length ? `All jobs · ${count}` : "" };
  }

  const MOMENT_LABELS = { home: "At home", wake: "On waking" };

  /** Today: what is left today as timeline rows, {rows, calendarNote, show}. `day.today` first ("Today": all-day
   *  events, reminders due today without a time), then the hour slots' items by time, then "At home" and "On
   *  waking". Each row: {key, when, title, hue, kind, ref, past, next, moment, allDay}; `past` when its time has
   *  gone by on the user's clock, `next` on the first timed one still to come. */
  function nextRows(day, minutes) {
    const d = day || {};
    const calendarNote = Boolean(d.calendar === false);
    const known = minutes !== null && minutes !== undefined;
    const rows = [];
    (Array.isArray(d.today) ? d.today : []).forEach((it, i) => {
      if (!it || !it.title) return;
      rows.push({ key: `today:${i}`, when: "Today", title: String(it.title), hue: dayHue(it), kind: it.kind || "",
                  ref: dayRef(it), past: false, next: false, moment: "today", allDay: true });
    });
    for (const s of Array.isArray(d.slots) ? d.slots : []) {
      const items = s && Array.isArray(s.items) ? s.items : [];
      items.forEach((it, i) => {
        if (!it || !it.title) return;
        const hour = isHour(s);
        const t = toMinutes(it.time);
        const when = it.time || (hour ? hourLabel(s.key) : (MOMENT_LABELS[s.key] || s.label || String(s.key)));
        const end = t !== null ? t : hour ? Number(s.key) * 60 + 59 : null;
        rows.push({ key: `${s.key}:${i}`, when, title: String(it.title), hue: dayHue(it), kind: it.kind || "", ref: dayRef(it),
                    past: end !== null && known && end < minutes, next: false, moment: hour ? "time" : String(s.key), allDay: false });
      });
    }
    const next = rows.find(r => r.moment === "time" && !r.past);
    if (next) next.next = true;
    return { show: rows.length > 0, calendarNote, rows };
  }

  // ── Home: the user's pinned Home Assistant controls (docs/access.md, "Pinned home controls") ──

  const DOMAIN_ICONS = { light: "lightbulb", switch: "power", fan: "fan", cover: "blinds", climate: "thermometer",
                         media_player: "tv", input_boolean: "toggle-left", automation: "workflow", lock: "lock",
                         sensor: "gauge", binary_sensor: "radio", vacuum: "bot", scene: "sparkles", script: "play" };
  const ON_OFF = { cover: ["Open", "Closed"], lock: ["Locked", "Unlocked"] };
  const capWords = (s) => { const t = String(s || "").replace(/_/g, " "); return t ? t.charAt(0).toUpperCase() + t.slice(1) : ""; };

  /** A tile's state in words: "On" / "Off", "Open" / "Closed", "Playing", "Cool · 25.5°", "21.4 °C", "Unavailable". */
  function tileState(t) {
    const tile = t || {};
    const st = String(tile.state ?? "");
    if (!st || st === "unavailable" || st === "unknown") return "Unavailable";
    if (tile.domain === "climate") {
      const temp = tile.current_temperature;
      return [capWords(st), temp !== undefined && temp !== null && temp !== "" ? `${temp}°` : ""].filter(Boolean).join(" · ");
    }
    if (tile.domain === "media_player" && !["on", "off"].includes(st)) return capWords(st);
    if (tile.domain === "cover" && ["opening", "closing"].includes(st)) return capWords(st);
    if (tile.is_on === true || tile.is_on === false) {
      const words = ON_OFF[tile.domain] || ["On", "Off"];
      return tile.is_on ? words[0] : words[1];
    }
    return tile.unit ? `${st} ${tile.unit}` : capWords(st);
  }

  /** The tiles to draw: {show, reachable, custom, tiles: [{id, name, domain, icon, on, state, canToggle,
   *  disabled}]}. No `home` (no Home Assistant add-on): not shown. Not reachable: every tile disabled (the last
   *  states read). */
  function homeView(home) {
    if (!home || typeof home !== "object" || !Array.isArray(home.pinned)) return { show: false, reachable: true, custom: false, tiles: [] };
    const reachable = home.reachable !== false;
    const tiles = home.pinned.filter(t => t && t.entity_id).map(t => {
      const unavailable = String(t.state ?? "") === "unavailable";
      const domain = String(t.domain || String(t.entity_id).split(".")[0]);
      return {
        id: String(t.entity_id), name: String(t.name || t.entity_id), domain,
        icon: DOMAIN_ICONS[domain] || "circle-dot", on: t.is_on === true, state: tileState(t),
        canToggle: Boolean(t.can_toggle) && !unavailable, disabled: !reachable || unavailable,
      };
    });
    return { show: true, reachable, custom: Boolean(home.custom), tiles };
  }

  /** A tile after a tap, before Home Assistant answers (optimistic): on ↔ off. */
  function toggled(t) {
    const tile = { ...(t || {}) };
    const on = !(tile.is_on === true);
    tile.is_on = on;
    const states = { cover: ["open", "closed"], lock: ["locked", "unlocked"] }[tile.domain] || ["on", "off"];
    tile.state = on ? states[0] : states[1];
    return tile;
  }

  /** The receipt of a toggle: "Living room light off", "Gate closed", "Living room TV playing". */
  function toggleReceipt(t) {
    const tile = t || {};
    return `${tile.name || tile.entity_id || "It"} ${tileState(tile).toLowerCase()}`;
  }

  /** The Edit sheet's checklist: the pinned ones first in their order (checked), then every other entity by
   *  domain and name. `entities`: GET /api/ha/states?domains=… rows; `pinned`: the tiles now. */
  function pinChoices(entities, pinned) {
    const seen = new Set();
    const out = [];
    for (const t of pinned || []) {
      if (!t || !t.entity_id || seen.has(t.entity_id)) continue;
      seen.add(t.entity_id);
      out.push({ entity_id: t.entity_id, name: t.name || t.entity_id, domain: t.domain || String(t.entity_id).split(".")[0], checked: true });
    }
    const rest = (entities || []).filter(e => e && e.entity_id && !seen.has(e.entity_id))
      .map(e => ({ entity_id: e.entity_id, name: e.name || e.entity_id, domain: e.domain || String(e.entity_id).split(".")[0], checked: false }))
      .sort((a, b) => a.domain.localeCompare(b.domain) || String(a.name).toLowerCase().localeCompare(String(b.name).toLowerCase()));
    return out.concat(rest);
  }

  /** The selected option of a card's `choices` block (its index in `form.choices[key]`, else the one the
   *  server marked selected, else the first). */
  function chosen(block, form) {
    const opts = (block && block.options) || [];
    const picked = form && form.choices && form.choices[block.key];
    if (Number.isInteger(picked) && picked >= 0 && picked < opts.length) return picked;
    const i = opts.findIndex(o => o && o.selected);
    return i >= 0 ? i : 0;
  }

  /** Whether option `i` of a `checks` block is checked (`form.checks[key]`: a list of indexes, else the
   *  server's `checked`). */
  function isChecked(block, i, form) {
    const picked = form && form.checks && form.checks[block.key];
    if (Array.isArray(picked)) return picked.includes(i);
    return Boolean(block.options && block.options[i] && block.options[i].checked);
  }

  const blocksOf = (item) => (item && Array.isArray(item.blocks) ? item.blocks : []);

  /** The primary button's label: the chosen option's `action_label` when a `choices` block offers one. */
  function primaryLabel(item, form) {
    const primary = (item && item.primary) || {};
    for (const b of blocksOf(item)) {
      if (b.type !== "choices" || !Array.isArray(b.options) || !b.options.length) continue;
      const o = b.options[chosen(b, form)];
      if (o && o.action_label) return o.action_label;
    }
    return primary.label || primary.action || "";
  }

  /** The confirmation the chosen option promises (its `message`), or "". */
  function chosenMessage(item, form) {
    for (const b of blocksOf(item)) {
      if (b.type !== "choices" || !Array.isArray(b.options) || !b.options.length) continue;
      const o = b.options[chosen(b, form)];
      if (o && o.message) return o.message;
    }
    return "";
  }

  /** The body of POST /api/now/act for `action` of `item`: {id, action, args?}. The primary action carries
   *  what the blocks contribute (the chosen `choices` value, the checked `checks` values) over its own args. */
  function actBody(item, action, form, isPrimary, read) {
    const args = { ...((action && action.args) || {}) };
    if (isPrimary) {
      for (const b of blocksOf(item)) {
        if (!b.key || !Array.isArray(b.options)) continue;
        if (b.type === "choices" && b.options.length) args[b.key] = b.options[chosen(b, form)].value;
        if (b.type === "checks") args[b.key] = b.options.filter((_, i) => isChecked(b, i, form)).map(o => o.value);
      }
    }
    // The approval card's yes, once its whole text showed: a connected app's request needs it (heldRequest).
    if (read && action.action === "approve") args.read = true;
    const body = { id: item.id, action: action.action };
    if (Object.keys(args).length) body.args = args;
    return body;
  }

  // Context chats that stand for a ref the web has no page for (POST /api/chat/context kinds).
  const CONTEXT_REFS = ["transaction", "saving"];

  /** What a client action (`client: true`) does on the web: {type, …}.
   *  - `reply`: {type: "reply"} — the web cannot reply through the phone's shade (drawn disabled).
   *  - `open`: the thread of an approval → {type: "session", id}; a job's card (ref `job`: "Open job", "Answer")
   *    → the page that opens jobs, {type: "page", id, arg: the job's id}; a review → {type: "screen", id: "review"};
   *    a charge or a saving ("Ask Dana") → {type: "context", kind, id}; a card with blocks still folded →
   *    {type: "expand"}; a page that opens the ref's type (`opens(type)` → page id) → {type: "page", id, arg};
   *    else blocks to fold back → {type: "expand"}; else {type: "none"}. A self-check's card (ref
   *    `check`) opens Settings → Needs attention once its blocks are unfolded: {type: "screen", id: "attention", arg}.
   *  - a check's fix (server/docs/now.md, "Fixes"): `connect` → {type: "connect", addon} (the addon's connect
   *    flow on the Addons page); `screen` → {type: "screen", id}; `url` → {type: "url", url} (https only, else
   *    {type: "none"}). */
  function clientTarget(item, action, ctx) {
    const c = ctx || {};
    const name = action && action.action;
    const args = (action && action.args) || {};
    if (name === "reply") return { type: "reply" };
    if (name === "connect") return args.addon ? { type: "connect", addon: String(args.addon) } : { type: "none" };
    if (name === "screen") return args.screen ? { type: "screen", id: String(args.screen) } : { type: "none" };
    if (name === "url") return /^https:\/\//.test(String(args.url || "")) ? { type: "url", url: String(args.url) } : { type: "none" };
    const ref = (item && item.ref) || {};
    if (ref.type === "thread" && ref.id) return { type: "session", id: String(ref.id) };
    // A job's card ("Open job", "Answer") opens the job, whatever its blocks.
    if (ref.type === "job" && ref.id !== undefined && ref.id !== null) {
      const page = typeof c.opens === "function" ? c.opens("job") : null;
      return page ? { type: "page", id: page, arg: String(ref.id) } : { type: "none" };
    }
    if (ref.type === "review") return { type: "screen", id: "review" };
    if (CONTEXT_REFS.includes(ref.type) && ref.id) return { type: "context", kind: ref.type, id: String(ref.id) };
    const hasBlocks = blocksOf(item).length > 0;
    if (hasBlocks && !c.expanded) return { type: "expand" };
    if (ref.type === "check" && ref.id) return { type: "screen", id: "attention", arg: String(ref.id) };
    const page = ref.type && typeof c.opens === "function" ? c.opens(ref.type) : null;
    if (page) return { type: "page", id: page, arg: ref.id === undefined ? null : String(ref.id) };
    return hasBlocks ? { type: "expand" } : { type: "none" };
  }

  /** Whether the web can do `action` at all (a reply through the phone's shade it cannot). */
  const canDo = (action) => Boolean(action) && !(action.client && action.action === "reply");

  /** Acting optimistically: the list without the card `id`, and what restores it on an error. */
  function removeItem(items, id) {
    const list = items || [];
    const index = list.findIndex(i => i && i.id === id);
    if (index < 0) return { items: list.slice(), removed: null, index: -1 };
    return { items: [...list.slice(0, index), ...list.slice(index + 1)], removed: list[index], index };
  }

  /** The list with `item` back at `index` (or the end), unless a refresh brought it back already. */
  function restoreItem(items, item, index) {
    const list = (items || []).slice();
    if (!item || list.some(i => i && i.id === item.id)) return list;
    list.splice(Math.max(0, Math.min(index, list.length)), 0, item);
    return list;
  }

  const signature = (item) => JSON.stringify(item);

  /** A refresh against what is on screen: {items, added, changed, removed} (ids). Cards being acted on
   *  (`pending`) stay out until the server answers; cards already shown keep their element (no arrival
   *  again), changed ones are drawn again in place, only `added` ones rise in. */
  function reconcile(prev, next, pending) {
    const wait = pending instanceof Set ? pending : new Set(pending || []);
    const before = new Map((prev || []).map(i => [i.id, signature(i)]));
    const items = (next || []).filter(i => i && i.id && !wait.has(i.id));
    const now = new Set(items.map(i => i.id));
    return {
      items,
      added: items.filter(i => !before.has(i.id)).map(i => i.id),
      changed: items.filter(i => before.has(i.id) && before.get(i.id) !== signature(i)).map(i => i.id),
      removed: [...before.keys()].filter(id => !now.has(id) && !wait.has(id)),
    };
  }

  /** "17 notifications · 1 needs you · 11 noise" (zero parts left out), or "" when there are none. */
  function notificationsLine(n) {
    const total = n && Number(n.total) > 0 ? Number(n.total) : 0;
    if (!total) return "";
    const out = [`${total} notification${total === 1 ? "" : "s"}`];
    if (Number(n.needs_you) > 0) out.push(`${n.needs_you} need${Number(n.needs_you) === 1 ? "s" : ""} you`);
    if (Number(n.noise) > 0) out.push(`${n.noise} noise`);
    return out.join(" · ");
  }

  /** "Updated just now" / "Updated 2 min ago" / "Updated 3 h ago" since `lastOk` (ms). */
  function updatedAgo(lastOk, at) {
    const s = Math.max(0, Math.floor(((at || 0) - (lastOk || 0)) / 1000));
    if (s < 60) return "Updated just now";
    if (s < 3600) return `Updated ${Math.floor(s / 60)} min ago`;
    return `Updated ${Math.floor(s / 3600)} h ago`;
  }

  /** The card the keyboard moves to: `delta` from `index` among `count`, kept inside (−1 = none yet). */
  function step(index, delta, count) {
    if (!count) return -1;
    if (index < 0) return delta < 0 ? count - 1 : 0;
    return Math.max(0, Math.min(count - 1, index + delta));
  }

  // An Android package name, as the server accepts it for an app icon.
  const PACKAGE_RE = /^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)+$/;

  /** A notification card's app icon: {package, src, letter} (src "" when the package cannot have one; the
   *  letter tile is the fallback), or null for any other card (it keeps its dot). */
  function appIcon(item) {
    const n = item && item.kind === "notification" ? item.notification : null;
    const pkg = n ? String(n.package || "") : "";
    if (!pkg) return null;
    const name = String(n.app || "").trim() || pkg.split(".").pop();
    const ok = pkg.length <= 200 && PACKAGE_RE.test(pkg);
    return { package: pkg, src: ok ? `/api/phone/app-icons/${pkg}.png` : "", letter: (Array.from(name)[0] || "?").toUpperCase() };
  }

  /** The briefing row under the header (the payload's `briefing`, docs/now.md): {edition, made, title, sub,
   *  action}, or null without one. Not made yet: the row offers to make it (the full-screen briefing opens on
   *  "Make today's briefing"). */
  function briefingRow(payload) {
    const b = payload && payload.briefing;
    if (!b || typeof b !== "object") return null;
    const evening = b.edition === "evening";
    const head = typeof b.headline === "string" ? b.headline.trim() : "";
    return { edition: evening ? "evening" : "morning", made: Boolean(head),
             title: evening ? "Tomorrow's briefing" : "Your morning briefing",
             sub: head || "Not made yet: Dana writes it in a few seconds", action: head ? "Open" : "Make it" };
  }

  /** The header's lede, unless it only repeats the briefing row's headline (the row shows it). */
  function ledeBesides(lede, row) {
    const plain = (s) => String(s || "").trim().replace(/[.\s]+$/, "");
    return row && row.made && plain(lede) === plain(row.sub) ? "" : String(lede || "");
  }

  /** A text has right-to-left letters (Hebrew, Arabic). */
  const isRtl = (s) => /[֐-׿؀-ۿיִ-﷿ﹰ-﻿]/.test(String(s || ""));

  globalThis.DanaNow = {
    KIND_HUES, hueOf, dayHue, parts, dateLine, minutesNow, clock, ledeLine, dayRef, dayCells, greeting, header, calmLine,
    needsItems, heldRequest, heldOutcome, approvalOf, jobApprovalOf, jobsView, nextRows, tileState, homeView, toggled, toggleReceipt, pinChoices, DOMAIN_ICONS,
    chosen, isChecked, primaryLabel, chosenMessage, actBody, clientTarget, canDo,
    removeItem, restoreItem, reconcile, notificationsLine, updatedAgo, step, isRtl, appIcon, briefingRow, ledeBesides,
  };
})();
