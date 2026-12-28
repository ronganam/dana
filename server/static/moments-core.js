/* The morning briefing's pure part (static/briefing.js). No DOM here: what the page shows, worked out from the server's
 * payload (GET /api/briefing/today; server/docs/web-design.md, "Moments"), and the route that opens it (`#briefing`:
 * the push's click URL, core/webpush.py). Exposes globalThis.DanaMoments.
 */
(function (root) {
  "use strict";

  const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
  const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
                  "November", "December"];
  const HEBREW = /[֐-׿]/;

  const cap = (s) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : s);
  const isDay = (s) => /^\d{4}-\d{2}-\d{2}$/.test(String(s || ""));
  const dayOf = (s) => {
    if (!isDay(s)) return null;
    const [y, m, d] = String(s).split("-").map(Number);
    return new Date(Date.UTC(y, m - 1, d));
  };

  /** "Monday, 7 December" for a YYYY-MM-DD; "" when it does not read. */
  function longDate(day) {
    const d = dayOf(day);
    return d ? `${DAYS[d.getUTCDay()]}, ${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}` : "";
  }

  /** YYYY-MM-DD of a local Date. */
  function isoDay(date) {
    const d = date instanceof Date ? date : new Date(date);
    const p = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
  }

  // ======================= Routes =======================

  /** The screen a URL or a hash opens: "#briefing" → {screen: "briefing", arg: null},
   *  "/#chat" → {screen: "chat"}; null for none ("/", ""). */
  function route(url) {
    const s = String(url || "");
    const hash = s.includes("#") ? s.slice(s.indexOf("#")) : "";
    const m = /^#([a-z][a-z0-9_-]*)(?:\/([a-z0-9_-]+))?/.exec(hash);
    if (!m) return null;
    return { screen: m[1], arg: m[1] === "briefing" ? null : m[2] || null };
  }

  /** The hash a moment shows while open ("#briefing"). */
  const hashOf = (screen) => `#${screen}`;

  // ======================= Morning briefing =======================

  const CONDITIONS = {
    sunny: ["Sunny", "sun"], "clear-night": ["Clear", "moon"], clear: ["Clear", "sun"],
    partlycloudy: ["Partly cloudy", "cloud-sun"], cloudy: ["Cloudy", "cloud"], fog: ["Fog", "cloud-fog"],
    rainy: ["Rain", "cloud-rain"], rain: ["Rain", "cloud-rain"], pouring: ["Heavy rain", "cloud-rain-wind"], snowy: ["Snow", "cloud-snow"],
    "snowy-rainy": ["Sleet", "cloud-snow"], "lightning-rainy": ["Thunderstorms", "cloud-lightning"],
    lightning: ["Thunderstorms", "cloud-lightning"], hail: ["Hail", "cloud-hail"], windy: ["Windy", "wind"],
    "windy-variant": ["Windy", "wind"], exceptional: ["Unusual weather", "triangle-alert"],
  };

  /** The weather as one quiet line: {icon, text} ("Sunny, 18°, up to 22° · 40% chance of rain"), or
   *  null without weather. Rain is named from 20%. */
  function weatherLine(w) {
    if (!w || typeof w !== "object" || w.temperature === undefined || w.temperature === null) return null;
    const key = String(w.condition || "").trim().toLowerCase().replace(/[\s_]+/g, "-");
    const [word, icon] = CONDITIONS[key] || [cap(String(w.condition || "").replace(/[-_]/g, " ")) || "", "thermometer"];
    const deg = (v) => `${Math.round(Number(v))}°`;
    const rises = w.high !== undefined && w.high !== null && Math.round(Number(w.high)) > Math.round(Number(w.temperature));
    const parts = [[word, deg(w.temperature), rises ? `up to ${deg(w.high)}` : ""].filter(Boolean).join(", ")];
    const rain = Number(w.rain_chance);
    if (Number.isFinite(rain) && rain >= 20) parts.push(`${Math.round(rain)}% chance of rain`);
    return { icon, text: parts.join(" · ") };
  }

  /** The greeting, by the hour the briefing is read. */
  function greeting(hour) {
    const h = Number.isFinite(hour) ? hour : 9;
    if (h < 12) return "Good morning";
    if (h < 18) return "Good afternoon";
    return "Good evening";
  }

  const toMin = (t) => {
    const m = /^(\d{1,2}):(\d{2})/.exec(String(t || ""));
    return m ? Number(m[1]) * 60 + Number(m[2]) : null;
  };

  const clockOf = (m) => `${String(Math.floor(m / 60) % 24).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
  const list = (v) => (Array.isArray(v) ? v.filter(Boolean) : []);

  /** An amount in minor units in its currency, whole units ("₪1,240"); "" without a currency. */
  function money(minor, currency) {
    const n = Number(minor);
    if (!Number.isFinite(n) || !currency) return "";
    try {
      return new Intl.NumberFormat("en", { style: "currency", currency, currencyDisplay: "narrowSymbol", maximumFractionDigits: 0 }).format(n / 100);
    } catch (_) { return `${Math.round(n / 100)} ${currency}`; }
  }

  // A free stretch worth saying (minutes); more lines over than this fold into "N earlier".
  const FREE = 60, EARLIER_SHOWN = 1;

  /** The day: {allDay: [titles], earlier: [lines], entries: [...]}. An entry is a line ({type: "line", key,
   *  time, title, sub, reminder, id, past, next}), a free stretch ({type: "free", text}) or the time now
   *  ({type: "now", time, text}). `nowMinutes` null: another day, so nothing is over and there is no now. */
  function dayPlan(data, nowMinutes) {
    const d = data || {};
    const now = Number.isFinite(nowMinutes) ? nowMinutes : null;
    const allDay = [], timed = [];
    list(d.events).forEach((e, i) => {
      if (!e.title) return;
      const at = toMin(e.time);
      if (at === null) { allDay.push(String(e.title)); return; }
      const end = toMin(e.end);
      timed.push({ type: "line", key: `e${i}`, at, end: end !== null && end > at ? end : at, time: String(e.time).slice(0, 5), title: String(e.title),
                   sub: cap([e.location ? String(e.location) : "", e.end ? `until ${String(e.end).slice(0, 5)}` : ""].filter(Boolean).join(" · ")),
                   reminder: false, id: null });
    });
    list((d.tasks || {}).reminders_today).forEach((r, i) => {
      const at = toMin(r.time);
      if (!r.title || at === null) return;
      timed.push({ type: "line", key: `r${i}`, at, end: at, time: String(r.time).slice(0, 5), title: String(r.title), sub: "Reminder", reminder: true, id: r.id ? String(r.id) : null });
    });
    timed.sort((a, b) => a.at - b.at);
    const over = timed.filter((l) => now !== null && l.end <= now && l.at < now);
    const ahead = timed.filter((l) => !over.includes(l));
    const started = ahead.filter((l) => now !== null && l.at < now);
    const coming = ahead.filter((l) => !started.includes(l));
    const next = now === null ? null : coming[0] || null;
    const line = (l, past) => { const { at, end, ...rest } = l; return { ...rest, past, next: l === next }; };
    const folded = over.length > EARLIER_SHOWN;
    const entries = folded ? [] : over.map((l) => line(l, true));
    entries.push(...started.map((l) => line(l, false)));
    if (now !== null && timed.length) {
      const free = !started.length && next && next.at - now >= FREE / 2;
      entries.push({ type: "now", time: clockOf(now),
                     text: !ahead.length ? "Nothing else on the calendar today" : free ? `Free until ${clockOf(next.at)}` : "Now" });
    }
    let busy = started.length ? Math.max(...started.map((l) => l.end)) : null;
    for (const l of coming) {
      if (busy !== null && l.at - busy >= FREE) entries.push({ type: "free", text: `Free ${clockOf(busy)}–${clockOf(l.at)}` });
      entries.push(line(l, false));
      busy = Math.max(busy === null ? 0 : busy, l.end);
    }
    return { allDay, earlier: folded ? over.map((l) => line(l, true)) : [], entries };
  }

  const KIND_ICONS = {
    event: "calendar", leave: "navigation", reminder: "bell", late: "bell-ring", reply: "reply", birthday: "cake", person: "user-round",
    bill: "receipt", money: "wallet", unusual: "triangle-alert", watch: "eye", job: "briefcase", call: "phone", train: "train-front",
    addon: "puzzle", dana: "sparkles", weather: "thermometer",
  };
  const WARM = new Set(["late", "unusual", "job"]);

  /** A point of the briefing with its section's icon; what it opens or finishes is the item it names. */
  function pointRow(i, text, about, d) {
    const a = about || {}, id = String(a.id || "");
    const row = { key: `p${i}`, kind: "dana", title: text, sub: "", ref: id ? `${a.section}/${id}` : "", act: null, done: null, gone: Boolean(a.gone) };
    const tasks = d.tasks || {}, money = d.money || {}, people = d.people || {};
    const unlessSaid = (t) => (t && !text.includes(t) ? String(t) : "");
    switch (a.section) {
      case "": case undefined: return row;
      case "events": return { ...row, kind: "event" };
      case "travel": return { ...row, kind: "leave" };
      case "weather": return { ...row, kind: "weather", icon: (weatherLine(d.weather) || {}).icon };
      case "tasks": {
        const t = [...list(tasks.due), ...list(tasks.soon), ...list(tasks.high_priority), ...list(tasks.reminders_today)].find((x) => id && String(x.id) === id);
        return { ...row, kind: t && t.overdue ? "late" : "reminder", sub: unlessSaid(t && t.title), act: id ? { opens: "task", id } : { page: "tasks", opens: "task" },
                 done: t ? { kind: "task", id, title: String(t.title) } : null };
      }
      case "loops": {
        const l = list((d.loops || {}).top).find((x) => id && String(x.id) === id);
        return { ...row, kind: "reply", sub: unlessSaid(l && l.title), act: { opens: "loops" }, done: l ? { kind: "loop", id, title: String(l.title) } : null };
      }
      case "calls": return { ...row, kind: "call", act: { opens: "call" } };
      case "people": {
        const birthday = list(people.birthdays).some((p) => id && (String(p.id) === id || p.name === id));
        return { ...row, kind: birthday ? "birthday" : "person", act: id ? { opens: "person", id, page: null, fallback: "people" } : { page: "people" } };
      }
      case "money": return { ...row, kind: list(money.unusual).some((u) => id && String(u.transaction_id) === id) ? "unusual"
        : list(money.due).some((b) => id && b.label === id) ? "bill" : "money", act: { page: "money" } };
      case "watches": return { ...row, kind: "watch", act: { opens: "watch" } };
      case "jobs": return { ...row, kind: "job", act: { opens: "job", id: id || null } };
      default: return { ...row, kind: /train|rail|commute/.test(a.section) ? "train" : "addon" };
    }
  }

  /** The briefing's facts as rows, each with what it is about. `handled`: refs ("tasks/<id>") finished on this
   *  page (`here`); a fact dealt with somewhere else since is `handled` too. */
  function facts(b, handled) {
    const d = (b && b.data) || {}, done = handled || new Set(), headline = String((b && b.headline) || "").trim();
    return list(b && b.points).map((p, i) => pointRow(i, String(p), ((b && b.about) || [])[i], d))
      .filter((r) => r.title.trim() && r.title.trim() !== headline)
      .map((r) => {
        const here = Boolean(r.ref && done.has(r.ref)), off = here || r.gone;
        return { ...r, here, handled: off, icon: r.icon || KIND_ICONS[r.kind], warm: WARM.has(r.kind) && !off };
      });
  }

  /** "Made at 07:12" from the briefing's created_at; "" when it does not read. */
  function madeAt(iso) {
    const m = /T(\d{2}:\d{2})/.exec(String(iso || ""));
    return m ? `Made at ${m[1]}` : "";
  }

  /** The whole page from a briefing (`b`: the row of GET /api/briefing/today, or null) and the moment it is read:
   *  ctx {today (YYYY-MM-DD), hour, nowMinutes, handled (see facts)}. */
  function briefingView(b, ctx) {
    const c = ctx || {}, d = (b && b.data) || {};
    const day = (b && b.date) || c.today || "", readToday = !day || day === c.today;
    const hello = greeting(c.hour);
    return {
      made: Boolean(b),
      kicker: [hello, longDate(day)].filter(Boolean).join(" · "),
      headline: (b && String(b.headline || "").trim()) || hello,
      dayTitle: readToday ? "Today" : longDate(day).split(",")[0],
      weather: weatherLine(d.weather),
      madeAt: b ? madeAt(b.created_at) : "",
      calendar: d.calendar_ok !== false,
      day: dayPlan(d, readToday ? c.nowMinutes : null),
      facts: facts(b, c.handled),
      ideas: list(b && b.ideas).filter((i) => i.id && i.title),
    };
  }

  /** Whether a string reads right to left (a Hebrew title). */
  const rtl = (s) => HEBREW.test(String(s || ""));

  root.DanaMoments = {
    longDate, isoDay, route, hashOf, money,
    weatherLine, greeting, dayPlan, facts, madeAt, briefingView,
    rtl,
  };
})(typeof globalThis !== "undefined" ? globalThis : this);
