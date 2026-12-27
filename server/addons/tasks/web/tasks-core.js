/* The Reminders page's pure part (globalThis.DanaTasksCore): what the page shows from GET /api/tasks,
 * /api/task-groups and /api/zones, and the triggers it sends. No DOM; tested by
 * addons/tasks/tests/test_web_tasks.mjs.
 *
 * Times are read as the wall clock the server wrote them in ("2026-12-06T20:00", "…+02:00": the user's own
 * zone), never through the browser's Date parsing: a date-only due date ("2026-12-06") parsed by Date is
 * midnight UTC, which a browser east of Greenwich showed as 02:00. "now" is a Date of the browser's clock.
 */
(() => {
  "use strict";
  const MOMENTS = [
    ["late", "Late"], ["on_waking", "On waking"], ["today", "Today"],
    ["places", "Places & car"], ["later", "Later"], ["none", "No moment"],
  ];
  const MOMENT_TITLES = Object.fromEntries(MOMENTS);
  const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const pad = (n) => String(n).padStart(2, "0");

  /** A task's triggers as an object (the API gives a JSON string; {} when there are none or it is broken). */
  function triggersOf(task) {
    const raw = task && task.triggers;
    if (raw && typeof raw === "object") return raw;
    try { const t = JSON.parse(raw || "{}"); return t && typeof t === "object" && !Array.isArray(t) ? t : {}; } catch (_) { return {}; }
  }

  /** The id of the user's own General list: the group /api/task-groups marks `is_default` ("general" when
   *  none is marked, as before that field). Every user's General has its own id. */
  const defaultGroupId = (groups) => ((groups || []).find((g) => g && g.is_default) || {}).id || "general";
  /** The id of a task's group (`fallback`, the user's General, when it has none). */
  const groupOf = (task, fallback = "general") => (task && (task.groupId || task.group_id)) || fallback;
  const isDone = (task) => Boolean(task) && task.status === "completed";

  /** {y, mo, d, h, mi, time} of a stored time as written ("2026-12-06T20:00[:00][+02:00]", "2026-12-06 20:00",
   *  "2026-12-06"); `time` false for a date alone. Null when it does not read. */
  function wall(s) {
    const m = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2}))?/.exec(String(s || "").trim());
    if (!m) return null;
    return { y: +m[1], mo: +m[2], d: +m[3], h: m[4] ? +m[4] : 0, mi: m[5] ? +m[5] : 0, time: Boolean(m[4]) };
  }
  const dayNumber = (p) => Math.round(Date.UTC(p.y, p.mo - 1, p.d) / 86400000);
  const today = (now) => ({ y: now.getFullYear(), mo: now.getMonth() + 1, d: now.getDate() });
  const minutesOf = (p) => p.h * 60 + p.mi;
  const nowMinutes = (now) => now.getHours() * 60 + now.getMinutes();
  /** Days from today (the browser's) to `p`: 0 today, 1 tomorrow, −1 yesterday. */
  const daysFrom = (p, now) => dayNumber(p) - dayNumber(today(now));
  const weekday = (p) => DAYS[new Date(Date.UTC(p.y, p.mo - 1, p.d)).getUTCDay()];
  /** "Sat 12 Dec" (with the year when it is not this one). */
  const dateWords = (p, now) => `${weekday(p)} ${p.d} ${MONTHS[p.mo - 1]}${p.y !== now.getFullYear() ? ` ${p.y}` : ""}`;
  /** Whether the stored time `p` has passed. */
  const passed = (p, now) => { const n = daysFrom(p, now); return n < 0 || (n === 0 && p.time && minutesOf(p) < nowMinutes(now)); };

  /** A day in words: "Today", "Tomorrow", "Yesterday", "Sat" (this week), else "Sat 12 Dec". */
  function dayWords(p, now) {
    const n = daysFrom(p, now);
    if (n === 0) return "Today";
    if (n === 1) return "Tomorrow";
    if (n === -1) return "Yesterday";
    if (n > 1 && n < 7) return weekday(p);
    return dateWords(p, now);
  }

  /** A time in words: "Today 20:00", "Tomorrow 09:00", "Sat 20:00", "Sat 12 Dec 20:00"; a date alone without
   *  the time ("Tomorrow", "Sat 12 Dec"). "" when it does not read. */
  function timeWords(s, now) {
    const p = wall(s);
    if (!p) return "";
    const d = dayWords(p, now);
    return p.time ? `${d} ${pad(p.h)}:${pad(p.mi)}` : d;
  }

  /** The user's Home zone name (GET /api/zones: the one with `is_home` or `entity_id` "zone.home"; else one
   *  named "home"), or null without one. */
  function homeZone(zones) {
    const list = (zones || []).filter((z) => z && z.name != null);
    const z = list.find((x) => x.is_home || x.entity_id === "zone.home") || list.find((x) => String(x.name).toLowerCase() === "home");
    return z ? String(z.name) : null;
  }

  const cap = (s) => String(s || "").charAt(0).toUpperCase() + String(s || "").slice(1);

  /** A task's moments in words, in the order they reach you: [{kind, text}] — a time ("Today 20:00"),
   *  waking ("On waking"), a place ("Arriving at Home", "Leaving Office"), the car ("Getting into the car"). */
  function moments(task, now) {
    const trig = triggersOf(task);
    const out = [];
    if (trig.time && wall(trig.time)) out.push({ kind: "time", text: timeWords(trig.time, now), at: wall(trig.time) });
    if (trig.wake) out.push({ kind: "wake", text: "On waking" });
    const loc = trig.location && typeof trig.location === "object" ? trig.location : null;
    if (loc && loc.location) out.push({ kind: "place", text: `${loc.event === "leave" ? "Leaving" : "Arriving at"} ${cap(loc.location)}` });
    for (const key of ["location_arrive", "location_leave"]) {   // the older form ("zone.home")
      if (!loc && typeof trig[key] === "string" && trig[key]) {
        out.push({ kind: "place", text: `${key.endsWith("leave") ? "Leaving" : "Arriving at"} ${cap(trig[key].replace(/^zone\./, ""))}` });
      }
    }
    if (trig.car) out.push({ kind: "car", text: trig.car === "leave" ? "Getting out of the car" : "Getting into the car" });
    if (trig.train) out.push({ kind: "train", text: trig.train === "leave" ? "Getting off the train" : "On the train" });
    return out;
  }

  /** Which group an open task is listed under: the server's `moment` (docs/tasks-and-triggers.md, "Moment
   *  groups"); computed the same way when an older server sent none. Null for a finished one. */
  function momentOf(task, now) {
    if (isDone(task)) return null;
    if (task && MOMENT_TITLES[task.moment]) return task.moment;
    const ms = moments(task, now);
    const at = ms.find((m) => m.kind === "time");
    const wake = ms.some((m) => m.kind === "wake");
    const place = ms.some((m) => ["place", "car", "train"].includes(m.kind));
    if (!at && !wake && !place) {
      const due = wall(task && (task.due_date || task.dueDate));
      if (!due) return "none";
      const n = daysFrom(due, now);
      return n < 0 ? "late" : n === 0 ? "today" : "later";
    }
    const atPassed = at && passed(at.at, now);
    if (at && atPassed && !wake && !place) return "late";
    if (at && !atPassed && daysFrom(at.at, now) === 0) return "today";
    if (wake) return "on_waking";
    if (place) return "places";
    return atPassed ? "late" : "later";
  }

  /** The due date in words: "Due today", "Due tomorrow", "Due yesterday", "Due Sat", "Due Sat 12 Dec". */
  function dueWords(s, now) {
    const p = wall(s);
    if (!p) return "";
    const d = dayWords(p, now);
    return `Due ${d === "Today" || d === "Tomorrow" || d === "Yesterday" ? d.toLowerCase() : d}`;
  }

  /** A row's one supporting line: "when · list · snoozed 3×". The when: its moments joined with "or" (the one
   *  its section already says left out: On waking), "Was today 08:00" for a time that passed, else its due
   *  date; the list's name after it. */
  function rowLine(task, now, listName, moment) {
    let ms = moments(task, now);
    if (moment === "on_waking") ms = ms.filter((m) => m.kind !== "wake");
    let when = "";
    if (ms.length === 1 && ms[0].kind === "time" && passed(ms[0].at, now)) when = `Was ${ms[0].text.charAt(0).toLowerCase()}${ms[0].text.slice(1)}`;
    else if (ms.length) when = ms.map((m, i) => (i === 0 || m.kind === "time" ? m.text : m.text.charAt(0).toLowerCase() + m.text.slice(1))).join(" or ");
    else if (wall(task && (task.due_date || task.dueDate))) when = dueWords(task.due_date || task.dueDate, now);
    const snoozes = Number(task && task.snooze_count) > 0 ? `snoozed ${task.snooze_count}×` : "";
    // A task a connected app wrote says so, quietly (`added_by_app`: the app's name).
    const by = task && task.added_by_app ? `added by ${task.added_by_app}` : "";
    return [when, listName || "", snoozes, by].filter(Boolean).join(" · ");
  }

  /** When a task reaches you first, for sorting (a time, else its due date at the end of that day). */
  function sortKey(task, now) {
    const t = moments(task, now).find((m) => m.kind === "time");
    const p = t ? t.at : wall(task && (task.due_date || task.dueDate));
    return p ? dayNumber(p) * 1440 + (p.time ? minutesOf(p) : 1439) : Number.MAX_SAFE_INTEGER;
  }

  /** The line at a section's end, only what the data says ("Next at 20:00", "From Sat 12 Dec"). */
  function sectionMeta(key, tasks, now) {
    const times = tasks.map((t) => moments(t, now).find((m) => m.kind === "time")).filter(Boolean).map((m) => m.at);
    if (key === "late") return `${tasks.length} late`;
    if (key === "on_waking") return "Next time you wake up";
    if (key === "today") {
      const next = times.filter((p) => !passed(p, now)).sort((a, b) => minutesOf(a) - minutesOf(b))[0];
      return next ? `Next at ${pad(next.h)}:${pad(next.mi)}` : "";
    }
    if (key === "later") {
      const first = times.sort((a, b) => dayNumber(a) - dayNumber(b) || minutesOf(a) - minutesOf(b))[0];
      return first ? `From ${dayWords(first, now).replace(/^Tomorrow$/, "tomorrow")}` : "";
    }
    if (key === "none") return "These won't reach you on their own";
    return "";
  }

  /** The open tasks of the list `group` (null: every list) in their moment sections, in the server's order,
   *  empty ones left out: [{key, title, meta, tasks}], each sorted by when it reaches you, then by title. */
  function momentSections(tasks, now, { group = null, fallback = "general" } = {}) {
    const open = (tasks || []).filter((t) => !isDone(t) && (group === null || groupOf(t, fallback) === group));
    const by = new Map(MOMENTS.map(([k]) => [k, []]));
    for (const t of open) by.get(momentOf(t, now) || "none").push(t);
    return MOMENTS.map(([key, title]) => {
      const list = by.get(key).slice().sort((a, b) => sortKey(a, now) - sortKey(b, now)
        || String(a.title || "").toLowerCase().localeCompare(String(b.title || "").toLowerCase()));
      return { key, title, meta: list.length ? sectionMeta(key, list, now) : "", tasks: list };
    }).filter((s) => s.tasks.length);
  }

  /** The finished tasks of the list `group`, newest first (as the server sends them). */
  const doneTasks = (tasks, { group = null, fallback = "general" } = {}) =>
    (tasks || []).filter((t) => isDone(t) && (group === null || groupOf(t, fallback) === group));

  /** A finished row's line: "Dana marked it done · <why>" when Dana closed it (`done_by` "dana"), else its list. */
  const doneLine = (task, listName = "") => task && task.done_by === "dana"
    ? ["Dana marked it done", String(task.done_why || "").trim()].filter(Boolean).join(" · ")
    : listName;

  /** The line under the title: "1 late · 3 today · 12 open"; "Nothing open" with none. */
  function summary(sections) {
    const total = sections.reduce((n, s) => n + s.tasks.length, 0);
    if (!total) return "Nothing open";
    const n = (k) => (sections.find((s) => s.key === k) || { tasks: [] }).tasks.length;
    return [n("late") ? `${n("late")} late` : "", n("today") ? `${n("today")} today` : "", `${total} open`].filter(Boolean).join(" · ");
  }

  /* A list's colour as one of the named hues (docs/design.md, "Named hues"): a stored "#rrggbb" (the older
   * web palette, the phone's stored values) maps to the nearest hue by its angle; none → amber. */
  const HUE_ANGLES = [["rose", 340], ["amber", 40], ["sage", 150], ["teal", 178], ["sky", 215], ["plum", 285]];
  function hueOf(hex) {
    const m = /^#?([0-9a-f]{6})$/i.exec(String(hex || "").trim());
    if (!m) return "amber";
    const n = parseInt(m[1], 16);
    const r = (n >> 16) / 255, g = ((n >> 8) & 255) / 255, b = (n & 255) / 255;
    const max = Math.max(r, g, b), min = Math.min(r, g, b), d = max - min;
    if (d < 0.08) return "amber";   // grey: no hue to keep
    let h = max === r ? ((g - b) / d) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
    h = (h * 60 + 360) % 360;
    let best = "amber", dist = 999;
    for (const [name, a] of HUE_ANGLES) {
      const x = Math.min(Math.abs(h - a), 360 - Math.abs(h - a));
      if (x < dist) { dist = x; best = name; }
    }
    return best;
  }

  /** "YYYY-MM-DDTHH:MM" of a Date (a trigger time as the server stores it: the user's wall clock). */
  const stamp = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;

  /** The editor's quick times: Tonight 20:00 (until 19:30), Tomorrow 09:00: [{key, label, value}]. */
  function quickTimes(now) {
    const out = [];
    if (nowMinutes(now) < 19 * 60 + 30) {
      const t = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 20, 0);
      out.push({ key: "tonight", label: "Tonight 20:00", value: stamp(t) });
    }
    const m = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1, 9, 0);
    out.push({ key: "tomorrow", label: "Tomorrow 09:00", value: stamp(m) });
    return out;
  }

  /** A stored time as an <input type="datetime-local"> value, as written ("" for none): no time zone shift. */
  function localDatetime(s) {
    const p = wall(s);
    return p ? `${p.y}-${pad(p.mo)}-${pad(p.d)}T${pad(p.h)}:${pad(p.mi)}` : "";
  }
  /** A stored due date as an <input type="date"> value ("" for none: an unset due date stays unset). */
  function localDate(s) {
    const p = wall(s);
    return p ? `${p.y}-${pad(p.mo)}-${pad(p.d)}` : "";
  }

  /** What the editor starts from for `task`: {title, notes, priority, group, time, due, wake, home, car, train, place}.
   *  `time` / `due` are "" when unset; `place` is a place trigger that is not arriving home (kept as its own
   *  toggle), `home` whether it arrives at the Home zone. */
  function editorState(task, zones, fallback = "general") {
    const trig = triggersOf(task);
    const home = homeZone(zones);
    const loc = trig.location && typeof trig.location === "object" && trig.location.location ? trig.location : null;
    const isHome = Boolean(loc) && loc.event !== "leave"
      && (String(loc.location).toLowerCase() === "home" || (home !== null && String(loc.location).toLowerCase() === home.toLowerCase()));
    return {
      title: String((task && task.title) || ""),
      notes: String((task && task.description) || ""),
      priority: String((task && task.priority) || "medium").toLowerCase(),
      group: groupOf(task, fallback),
      time: localDatetime(trig.time),
      due: localDate(task && (task.due_date || task.dueDate)),
      wake: Boolean(trig.wake),
      home: isHome,
      car: trig.car === "enter" || trig.car === true ? "enter" : trig.car === "leave" ? "leave" : null,
      train: trig.train ? (trig.train === "leave" ? "leave" : "enter") : null,
      place: loc && !isHome ? { location: String(loc.location), event: loc.event === "leave" ? "leave" : "arrive" } : null,
    };
  }

  const MANAGED = ["time", "location", "car", "train", "wake"];

  /** The `triggers` a save sends: the task's other keys kept as they were, then the editor's moments — a time,
   *  waking, one place (arriving home wins over another place), the car, the train. */
  function triggersFrom(old, s) {
    const out = {};
    for (const [k, v] of Object.entries(old || {})) if (!MANAGED.includes(k)) out[k] = v;
    if (s.time) out.time = s.time;
    if (s.wake) out.wake = true;
    if (s.home) out.location = { location: s.homeName || "home", event: "arrive" };
    else if (s.place) out.location = { location: s.place.location, event: s.place.event || "arrive" };
    if (s.car) out.car = s.car;
    if (s.train) out.train = s.train;
    return out;
  }

  /** The PUT body of a save from the editor's state (`due` "" sends null: no due date). */
  function saveBody(task, s) {
    return {
      title: String(s.title || "").trim(),
      description: String(s.notes || "").trim() || null,
      priority: s.priority || "medium",
      group_id: s.group || null,
      due_date: s.due || null,
      triggers: triggersFrom(triggersOf(task), s),
    };
  }

  globalThis.DanaTasksCore = {
    MOMENTS, triggersOf, defaultGroupId, groupOf, isDone, wall, timeWords, dayWords, dueWords, homeZone, moments,
    momentOf, rowLine, momentSections, doneTasks, doneLine, summary, hueOf, quickTimes, localDatetime, localDate, editorState,
    triggersFrom, saveBody,
  };
})();
