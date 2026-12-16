/* The full-screen moments' pure part: the morning briefing (static/briefing.js) and the weekly review
 * (static/review.js). No DOM here: what each page shows, worked out from the server's payloads
 * (GET /api/briefing/today, GET /api/review/latest; server/docs/web-design.md, "Moments"), and the routes that
 * open them (`#briefing`, `#briefing/evening`, `#review`: the pushes' click URLs, core/webpush.py).
 * Exposes globalThis.DanaMoments; tested by tests/test_web_moments.mjs.
 */
(function (root) {
  "use strict";

  const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
  const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
                  "November", "December"];
  const HEBREW = /[֐-׿]/;

  const cap = (s) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : s);
  const plural = (n, one, many) => `${n} ${n === 1 ? one : (many || one + "s")}`;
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

  /** "Mon 14 Dec" for a YYYY-MM-DD; "" when it does not read. */
  function shortDate(day) {
    const d = dayOf(day);
    return d ? `${DAYS[d.getUTCDay()].slice(0, 3)} ${d.getUTCDate()} ${MONTHS[d.getUTCMonth()].slice(0, 3)}` : "";
  }

  /** YYYY-MM-DD of a local Date. */
  function isoDay(date) {
    const d = date instanceof Date ? date : new Date(date);
    const p = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
  }

  /** YYYY-MM-DD `n` days after `day`. */
  function addDays(day, n) {
    const d = dayOf(day);
    if (!d) return "";
    d.setUTCDate(d.getUTCDate() + n);
    return d.toISOString().slice(0, 10);
  }

  // ======================= Routes =======================

  /** The screen a URL or a hash opens: "#briefing" → {screen: "briefing", arg: null}, "#briefing/evening" →
   *  {screen: "briefing", arg: "evening"}, "/#review" → {screen: "review", arg: null}, "/#chat" → {screen:
   *  "chat"}; null for none ("/", ""). */
  function route(url) {
    const s = String(url || "");
    const hash = s.includes("#") ? s.slice(s.indexOf("#")) : "";
    const m = /^#([a-z][a-z0-9_-]*)(?:\/([a-z0-9_-]+))?/.exec(hash);
    if (!m) return null;
    const arg = m[1] === "briefing" ? (m[2] === "evening" || m[2] === "morning" ? m[2] : null) : (m[2] || null);
    return { screen: m[1], arg };
  }

  /** The hash a moment shows while open ("#briefing", "#briefing/evening", "#review"). */
  function hashOf(screen, arg) {
    if (screen === "briefing") return arg === "evening" ? "#briefing/evening" : "#briefing";
    return `#${screen}`;
  }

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

  /** The greeting: the evening edition's "Good evening"; the morning's by the hour it is read. */
  function greeting(edition, hour) {
    if (edition === "evening") return "Good evening";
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

  /** "Was due Wed 2 Dec" / "Due today" for a task of the briefing. */
  function dueWords(t, today) {
    const day = String(t.due_date || "").slice(0, 10);
    if (!isDay(day)) return t.overdue ? "Late" : "Due today";
    if (day === today) return "Due today";
    if (day === addDays(today, -1)) return "Was due yesterday";
    if (day === addDays(today, 1)) return "Due tomorrow";
    return `${day < today ? "Was due" : "Due"} ${shortDate(day)}`;
  }

  // Rows of "Needs you" shown before "Show more".
  const NEEDS_SHOWN = 5;
  // Points shown on one column before "Show more", so the day starts on the first screen.
  const POINTS_SHOWN = 4;
  const KIND_ICONS = {
    event: "calendar", reminder: "bell", late: "bell-ring", reply: "reply", waiting: "hourglass", inbox: "inbox", suggestion: "lightbulb",
    birthday: "cake", person: "user-round", bill: "receipt", money: "wallet", unusual: "triangle-alert", watch: "eye", ok: "eye", job: "briefcase",
    call: "phone", train: "train-front", addon: "puzzle", dana: "sparkles", weather: "thermometer",
  };
  const WARM = new Set(["late", "unusual", "ok", "job"]);

  const loopWords = (l) => {
    const by = isDay(String(l.deadline || "").slice(0, 10)) ? `by ${shortDate(String(l.deadline).slice(0, 10))}` : "";
    const head = l.direction === "waiting_on_them" ? `You're waiting on ${l.who || "a reply"}` : ["Waiting on you", l.who].filter(Boolean).join(" · ");
    return [head, by].filter(Boolean).join(" · ");
  };
  const taskRow = (t, today) => ({ key: `t_${t.id || t.title}`, kind: t.overdue ? "late" : "reminder", title: String(t.title), sub: dueWords(t, today),
                                   ref: `tasks/${t.id || t.title}`, act: t.id ? { opens: "task", id: String(t.id) } : null,
                                   done: t.id ? { kind: "task", id: String(t.id), title: String(t.title) } : null });
  const loopRow = (l, i) => ({ key: `l_${l.id || i}`, kind: l.direction === "waiting_on_them" ? "waiting" : "reply", title: String(l.title), sub: loopWords(l),
                               ref: `loops/${l.id || l.title}`, act: { opens: "loops" }, done: l.id ? { kind: "loop", id: String(l.id), title: String(l.title) } : null });
  const addonKind = (key) => (/train|rail|commute/.test(key) ? "train" : "addon");

  /** A point of the briefing with its section's icon; what it opens or finishes is the item it names. */
  function pointRow(i, text, about, d, today) {
    const a = about || {}, id = String(a.id || "");
    const row = { key: `p${i}`, kind: "dana", title: text, sub: "", ref: id ? `${a.section}/${id}` : "", act: null, done: null, gone: Boolean(a.gone) };
    const tasks = d.tasks || {}, money = d.money || {}, people = d.people || {};
    const unlessSaid = (t) => (t && !text.includes(t) ? String(t) : "");
    switch (a.section) {
      case "": case undefined: return row;
      case "events": return { ...row, kind: "event" };
      case "weather": return { ...row, kind: "weather", icon: (weatherLine(d.weather) || {}).icon };
      case "tasks": {
        const t = [...list(tasks.due), ...list(tasks.high_priority), ...list(tasks.reminders_today)].find((x) => id && String(x.id) === id);
        return { ...row, kind: t && t.overdue ? "late" : "reminder", sub: unlessSaid(t && t.title), act: id ? { opens: "task", id } : { page: "tasks", opens: "task" },
                 done: t ? { kind: "task", id, title: String(t.title) } : null };
      }
      case "loops": {
        const l = list((d.loops || {}).top).find((x) => id && String(x.id) === id);
        return { ...row, kind: l && l.direction === "waiting_on_them" ? "waiting" : "reply", sub: unlessSaid(l && l.title), act: { opens: "loops" },
                 done: l ? { kind: "loop", id, title: String(l.title) } : null };
      }
      case "inbox": return { ...row, kind: "inbox", act: { page: "inbox", opens: "notification" } };
      case "suggestions": return { ...row, kind: "suggestion" };
      case "calls": return { ...row, kind: "call", act: { opens: "call" } };
      case "people": {
        const birthday = list(people.birthdays).some((p) => id && (String(p.id) === id || p.name === id));
        return { ...row, kind: birthday ? "birthday" : "person", act: id ? { opens: "person", id, page: null, fallback: "people" } : { page: "people" } };
      }
      case "money": return { ...row, kind: list(money.unusual).some((u) => id && String(u.transaction_id) === id) ? "unusual"
        : list(money.due).some((b) => id && b.label === id) ? "bill" : "money", act: { page: "money" } };
      case "watches": return { ...row, kind: "watch", act: { opens: "watch" } };
      case "jobs": return { ...row, kind: "job", act: { opens: "job", id: id || null } };
      default: return { ...row, kind: addonKind(a.section) };
    }
  }

  /** "Can wait": rows that are for later, one group per kind: {key, kind, title, sub, rows}. */
  function alsoGroups(d, about, live, gone, rest) {
    const out = [];
    const group = (key, kind, rows, title) => {
      const left = rest(rows);
      if (left.length) out.push({ key, kind, title: title(left.length), sub: left.map((r) => r.title).join(" · "), rows: left });
    };
    const spoken = new Set(about.map((a) => a && a.section));
    const sp = d.section_points && typeof d.section_points === "object" ? d.section_points : {};
    for (const [key, lines] of Object.entries(sp)) {
      if (KNOWN.has(key) || spoken.has(key)) continue;
      const kind = addonKind(key);
      group(`x_${key}`, kind, list(lines).filter((x) => typeof x === "string" && x.trim()).map((l, i) => ({ key: `${key}${i}`, kind, title: l, sub: "" })),
            () => cap(key.replace(/[_-]+/g, " ")));
    }
    const m = d.money || {}, p = d.people || {}, w = d.watches || {};
    group("bills", "bill", list(m.due).filter((b) => b.label).map((b, i) => ({
      key: `m${i}`, kind: "bill", title: String(b.label), sub: b.estimated ? "Due today · estimated" : "Due today", ref: `money/${b.label}`, act: { page: "money" },
      value: money(b.amount, m.currency) && (b.estimated ? "≈ " : "") + money(b.amount, m.currency) })), (n) => `${n} bills due today`);
    const personAct = (x) => (x.id ? { opens: "person", id: String(x.id), fallback: "people" } : null);
    group("people", "person", [...list(p.birthdays).filter((x) => x.name).map((b) => {
      const n = Number(b.in_days);
      return { key: `b_${b.id || b.name}`, kind: "birthday", title: String(b.name), sub: n === 0 ? "Birthday today" : n === 1 ? "Birthday tomorrow" : `Birthday in ${n} days`,
               ref: `people/${b.id || b.name}`, act: personAct(b) };
    }), ...list(p.reach_out).filter((x) => x.name).map((r) => {
      const days = Number(r.days_since), gap = Number(r.typical_gap_days);
      return { key: `r_${r.id || r.name}`, kind: "person", name: String(r.name), title: String(r.name), ref: `people/${r.id || r.name}`, act: personAct(r),
               sub: days > 0 ? `Last talked ${plural(days, "day")} ago${gap > 0 && gap < days ? `, usually every ${gap}` : ""}` : "It's been a while" };
    })], () => "People to think of");
    group("suggestions", "suggestion", list(live).filter((x) => x.id && x.status === "pending" && x.payload && x.payload.title && !gone.has(x.id)).map((x) => ({
      key: `s_${x.id}`, kind: "suggestion", title: String(x.payload.title), suggestion: String(x.id),
      sub: [x.kind === "event" ? "For your calendar" : "As a reminder", x.call && x.call.contact ? `from ${x.call.contact}` : ""].filter(Boolean).join(" · ") })),
          (n) => `${n} suggestions to add`);
    group("theirs", "waiting", list((d.loops || {}).top).filter((l) => l.title && l.direction === "waiting_on_them").map((l, i) => loopRow(l, `x${i}`)), (n) => `Waiting on ${n} people`);
    group("calls", "call", list((d.calls || {}).today).filter((c) => c.title).map((c, i) => ({ key: `c${i}`, kind: "call", title: String(c.title), sub: "Said in a call, for today", act: { opens: "call" } })),
          (n) => `${n} things from calls`);
    group("watches", "watch", [...list(w.fired).filter((x) => x.title).map((x, i) => ({ key: `w${i}`, kind: "watch", title: String(x.title), sub: "A watch fired since yesterday", act: { opens: "watch" } })),
      ...list(w.ending_today).map((t, i) => ({ key: `e${i}`, kind: "watch", title: String(t), sub: "This watch ends today", act: { opens: "watch" } }))], (n) => `${n} watches`);
    group("important", "reminder", list((d.tasks || {}).high_priority).filter((t) => t.title).map((t) => ({ ...taskRow(t, ""), sub: "Important, no date" })), (n) => `${n} important, no date`);
    return out;
  }

  // The sections this page draws in their own way; any other (an add-on's) is drawn from its plain lines.
  const KNOWN = new Set(["weather", "events", "inbox", "loops", "suggestions", "tasks", "people", "calls", "watches", "money", "jobs"]);

  /** The page's rows: {matters, needs, moreLoops, inbox, also}. Dana's points come first, each with what
   *  it is about, and an item a point is about is not listed again. `handled`: refs ("tasks/<id>") finished on
   *  this page (`here`; `gone`: dealt with somewhere else since); `live`: the pending suggestions; `gone`: ids of suggestions answered here. */
  function plan(b, ctx) {
    const c = ctx || {}, d = (b && b.data) || {}, handled = c.handled || new Set();
    const today = c.today || d.date || "";
    const headline = String((b && b.headline) || "").trim();
    const about = list(b && b.about).length ? b.about : [];
    const said = list(b && b.points).length ? b.points.map((p, i) => [i, String(p || ""), about[i]]).filter(([, p]) => p.trim() && p.trim() !== headline) : [];
    const finish = (r) => ({ ref: "", act: null, done: null, ...r, handled: Boolean(r.gone || (r.ref && handled.has(r.ref))),
                             here: Boolean(r.ref && handled.has(r.ref)), icon: r.icon || KIND_ICONS[r.kind], warm: WARM.has(r.kind) && !(r.gone || (r.ref && handled.has(r.ref))) });
    // What the page draws anyway (the day, the sky) comes after what only a point says.
    const drawn = (r) => Number(r.kind === "event" || r.kind === "weather");
    const matters = said.map(([i, p, a]) => finish(pointRow(i, p, a, d, today))).sort((x, y) => drawn(x) - drawn(y));
    const covered = new Set(said.filter(([, , a]) => a && a.id).map(([, , a]) => `${a.section}/${a.id}`));
    const rest = (rows) => rows.filter((r) => !r.ref || !covered.has(r.ref)).map(finish);
    const loops = d.loops || {}, inbox = d.inbox || {};
    const mine = list(loops.top).filter((l) => l.title && l.direction !== "waiting_on_them");
    const needs = rest([
      ...list((d.jobs || {}).need_you).filter((j) => j.title).map((j) => ({ key: `job_${j.id}`, kind: "job", title: String(j.title), sub: j.ask || "Dana needs an answer", ref: `jobs/${j.id}`, act: { opens: "job", id: String(j.id) } })),
      ...list((d.watches || {}).waiting).map((t, i) => ({ key: `held${i}`, kind: "ok", title: String(t), sub: "Waiting for your OK", act: { opens: "watch" } })),
      ...list((d.tasks || {}).due).filter((t) => t.title).map((t) => taskRow(t, today)),
      ...mine.map(loopRow),
      ...list((d.money || {}).unusual).filter((u) => u.title).map((u) => ({ key: `u_${u.transaction_id || u.title}`, kind: "unusual", title: String(u.title), sub: ["Unusual charge", u.why].filter(Boolean).join(" · "), ref: `money/${u.transaction_id || u.title}`, act: { page: "money" } })),
    ]);
    const n = Number(inbox.needs_you) || 0, more = (Number(inbox.active) || 0) - n;
    const points = list(inbox.points).slice(0, 2).map(String);
    return {
      matters, needs,
      moreLoops: Math.max(0, (Number(loops.waiting_on_me) || 0) - mine.length),
      inbox: n > 0 ? finish({ key: "inbox", kind: "inbox", title: plural(n, "notification needs you", "notifications need you"),
                              lines: points.length ? points : [more > 0 ? `And ${more} more waiting in your Inbox` : "In your Inbox"], act: { page: "inbox", opens: "notification" } }) : null,
      also: alsoGroups(d, said.map(([, , a]) => a), c.live, c.gone || new Set(), rest),
    };
  }

  /** "Made at 07:12" from the briefing's created_at; "" when it does not read. */
  function madeAt(iso) {
    const m = /T(\d{2}:\d{2})/.exec(String(iso || ""));
    return m ? `Made at ${m[1]}` : "";
  }

  /** The whole page from a briefing (`b`: the row of GET /api/briefing/today, or null) and the moment it is read:
   *  ctx {edition, today (YYYY-MM-DD), hour, nowMinutes, live, handled, gone (see plan)}. */
  function briefingView(b, ctx) {
    const c = ctx || {};
    const edition = (b && b.edition) || c.edition || "morning";
    const evening = edition === "evening";
    const d = (b && b.data) || {};
    const forDay = d.for_date || (b && b.date) || (evening ? addDays(c.today, 1) : c.today) || "";
    const readToday = !evening && forDay && forDay === c.today;
    const hello = evening ? "Tomorrow" : greeting(edition, c.hour);
    return {
      edition, evening, made: Boolean(b),
      kicker: [hello, longDate(forDay)].filter(Boolean).join(" · "),
      headline: (b && String(b.headline || "").trim()) || hello,
      dayTitle: evening ? "Tomorrow" : (readToday || !forDay ? "Today" : longDate(forDay).split(",")[0]),
      weather: weatherLine(d.weather),
      madeAt: b ? madeAt(b.created_at) : "",
      calendar: d.calendar_ok !== false,
      day: dayPlan(d, readToday ? c.nowMinutes : null),
      ...plan(b, c),
    };
  }

  // ======================= Weekly review =======================

  const LABELS = {
    complete: "Mark done", reschedule: "Give it a new date", delete: "Delete", move_group: "Move to another list", keep: "Keep as is",
    remind_at_moment: "Remind me at a good moment", to_project: "Make it a project note",
    someday: "Someday (no date)", break_down: "Break it down",
    target: "Set a monthly target", done: "Mark done",
    accept: "Accept", dismiss: "Dismiss", reach_out: "Remind me to reach out", snooze: "Snooze until…",
  };
  const ICONS = {
    complete: "circle-check", done: "circle-check", reschedule: "calendar-clock", delete: "trash-2", move_group: "folder-input", keep: "minus",
    remind_at_moment: "clock", to_project: "folder", someday: "moon", break_down: "list-checks", accept: "plus", dismiss: "x", reach_out: "message-square",
    snooze: "alarm-clock", target: "target",
  };
  // The actions that take a date (snooze: until when; the rest: the new due date).
  const DATED = ["reschedule", "reach_out", "snooze"];

  const actionLabel = (a) => LABELS[a] || cap(String(a || "").replace(/_/g, " "));
  const actionIcon = (a) => ICONS[a] || "circle";

  /** The change a proposal makes, in words, for its one control: "Move to Mon 14 Dec", "Move to Work",
   *  "Snooze until Mon 21 Dec", "Remind me Mon 14 Dec", "Mark done", "Keep as is". */
  function changeLabel(it) {
    const a = it && it.action;
    const when = shortDate(it && it.due_date);
    if (a === "reschedule") return when ? `Move to ${when}` : "New date";
    if (a === "snooze") return when ? `Snooze until ${when}` : "Snooze for two weeks";
    if (a === "reach_out") return when ? `Remind me ${when}` : "Remind me";
    if (a === "move_group") return it.group ? `Move to ${it.group}` : "Move";
    if (a === "accept") return it.type === "person_proposal" ? "Save it" : it.type === "suggestion" ? "Add it" : "Accept";
    return { keep: "Keep", remind_at_moment: "Good moment", to_project: "Project note", someday: "Someday" }[a || "keep"] || actionLabel(a);
  }

  /** What Dana does with one item, as a line under its name: "Moves to Mon 14 Dec", "Gets a first step". */
  function willDo(it) {
    if (!isOn(it)) return "Stays as it is";
    const when = shortDate(it.due_date);
    switch (it.action) {
      case "reschedule": return when ? `Moves to ${when}` : "Gets a new date";
      case "reach_out": return `Dana reminds you to reach out${when ? ` on ${when}` : ""}`;
      case "snooze": return when ? `Snoozed until ${when}` : "Snoozed";
      case "move_group": return `Moves to ${it.group || "another list"}`;
      case "remind_at_moment": return "Comes back at a good moment";
      case "to_project": return "Becomes a project note";
      case "someday": return "Moves to Someday";
      case "break_down": return "Gets a first step";
      case "complete": return "Gets marked done";
      case "done": return "Gets closed";
      case "delete": return "Will be deleted";
      case "dismiss": return "Gets dismissed";
      case "target": return "Gets a monthly target";
      case "accept": return it.type === "person_proposal" ? "Gets saved" : it.type === "suggestion" ? "Gets added" : "You're going for it";
      default: return changeLabel(it);
    }
  }

  /** A fact in words: "due 2026-12-02 (10 days ago)" → "Due Wed 2 Dec (10 days ago)". */
  const factWords = (f) => cap(String(f || "").trim().replace(/\d{4}-\d{2}-\d{2}/g, (d) => shortDate(d) || d));

  /** An item's facts in one line. */
  const factsLine = (it) => list(it && it.facts).map(factWords).join(" · ");

  const ORDER = ["reschedule", "remind_at_moment", "reach_out", "break_down", "complete", "done", "move_group", "to_project", "someday", "accept", "dismiss", "snooze"];

  /** What Dana does the same way to `n` things: "Give 3 reminders new dates". */
  function verbTitle(action, type, n) {
    const many = n !== 1;
    const them = type === "task" ? (many ? `${n} reminders` : "a reminder") : many ? `${n} things` : "one thing";
    switch (action) {
      case "reschedule": return many ? `Give ${them} new dates` : `Give ${them} a new date`;
      case "complete": return `Mark ${them} done`;
      case "move_group": return many ? `Move ${them} to other lists` : `Move ${them} to another list`;
      case "remind_at_moment": return `Bring back ${them} at a good moment`;
      case "to_project": return many ? `Turn ${them} into project notes` : `Turn ${them} into a project note`;
      case "someday": return `Move ${them} to Someday`;
      case "break_down": return `Find a first step for ${them}`;
      case "reach_out": return `Remind you to reach out to ${many ? `${n} people` : "someone"}`;
      case "snooze": return `Snooze ${them}`;
      case "accept": return type === "person_proposal" ? (many ? `Save ${n} details about people` : "Save a detail about someone")
        : type === "suggestion" ? (many ? `Add ${n} suggestions` : "Add a suggestion") : `Accept ${them}`;
      case "dismiss": return type === "suggestion" ? (many ? `Dismiss ${n} old suggestions` : "Dismiss an old suggestion") : `Dismiss ${them}`;
      case "done": return many ? `Close ${n} open loops` : "Close an open loop";
      default: return `${actionLabel(action)}: ${plural(n, "thing")}`;
    }
  }

  /** The review sorted: {ask, groups, kept, leftOut}. `ask` waits for the user's own yes (each with its edits and
   *  `answer`: null, true, false); `groups` is one per verb (one thing: titled with the thing itself), {key, one, action, type, icon, title, sub, items, on};
   *  `kept` stays as it is. Where an item sits follows what Dana proposed, so a changed choice never moves it. */
  function reviewPlan(rv, edits) {
    const all = list(rv && rv.items);
    const now = (it) => withEdits(it, edits);
    const ask = all.filter((i) => i.ask || i.action === "delete");
    const kept = all.filter((i) => !ask.includes(i) && i.action === "keep");
    const by = new Map();
    for (const i of all) {
      if (ask.includes(i) || kept.includes(i)) continue;
      const key = `${i.action}:${i.type}`;
      if (!by.has(key)) by.set(key, { key, action: i.action, type: i.type, items: [] });
      by.get(key).items.push(now(i));
    }
    const rank = (g) => { const r = ORDER.indexOf(g.action); return r < 0 ? ORDER.length : r; };
    const groups = [...by.values()].map((g) => {
      const on = g.items.filter(isOn).length, one = g.items.length === 1 ? g.items[0] : null;
      // The group's title already says "Save": "Robin's birthday".
      const names = g.items.map((i) => (g.type === "person_proposal" ? cap(String(i.title).replace(/^Save /, "")) : i.title)).join(" · ");
      return { ...g, on, icon: g.action === "accept" && g.type === "person_proposal" ? "user-round" : actionIcon(g.action),
               one: Boolean(one), title: one ? String(one.title) : verbTitle(g.action, g.type, g.items.length),
               sub: one ? [willDo(one), isOn(one) ? one.reason : ""].filter(Boolean).join(" · ") : on < g.items.length ? `${on} of ${g.items.length} · ${names}` : names };
    }).sort((a, b) => rank(a) - rank(b));
    return { ask: ask.map((i) => { const x = now(i); return { ...x, answer: x.action === "keep" ? false : x.enabled ? true : null }; }),
             groups, kept: kept.map(now), leftOut: list(rv && rv.left_out).map((x) => x.title).filter(Boolean) };
  }

  /** The question a proposal asks and its two answers: {text, yes, no, danger}. */
  function question(it) {
    const what = `‘${it.title}’`;
    if (it.action === "delete") return { text: `Delete ${what}?`, yes: "Delete", no: "Keep it", danger: true };
    if (it.action === "target") return { text: `Set a monthly target for ${what}?`, yes: "Set target", no: "Not now", danger: false };
    if (it.action === "accept" && it.type === "saving") return { text: `Go for ${what}?`, yes: "Go for it", no: "Not now", danger: false };
    return { text: `${actionLabel(it.action)}: ${what}?`, yes: actionLabel(it.action), no: "Not now", danger: false };
  }

  /** What Apply will do, deletions said apart: "Apply 11 changes and 1 deletion". */
  function applyLabel(rv, edits) {
    const on = list(rv && rv.items).map((i) => withEdits(i, edits)).filter(isOn);
    const del = on.filter((i) => i.action === "delete").length, n = on.length - del;
    if (!on.length) return "Nothing to apply";
    if (!n) return `Delete ${plural(del, "thing")}`;
    return `Apply ${plural(n, "change")}${del ? ` and ${plural(del, "deletion")}` : ""}`;
  }

  /** The week itself: {done: {title, sub, titles, more} | null, money: {title, sub, top, fill, mark} | null,
   *  days: [{date, weekday, label, count, height (0–1), titles, more}], busiest (a date, when one day stands out), events}. */
  function weekView(rv) {
    const r = rv || {}, s = r.stats || {}, m = r.money || {}, nw = r.next_week || {};
    const nDone = Number(s.done) || 0, made = Number(s.created) || 0, open = Number(s.open) || 0, late = Number(s.overdue) || 0;
    const titles = list(s.done_titles).map(String);
    const done = nDone || made || open ? {
      title: nDone ? `${plural(nDone, "thing")} finished` : "Nothing finished", titles, more: titles.length ? Math.max(0, nDone - titles.length) : 0,
      sub: [made ? `${made} added` : "", open ? `${open} still open` : "", late ? `${late} late` : ""].filter(Boolean).join(" · ") } : null;
    const spent = Number(m.spent) || 0, usual = Number(m.usual) || 0, gap = spent - usual, top = Math.max(spent, usual, 1);
    const amount = (v) => money(v, m.currency);
    const spending = spent > 0 && m.currency ? {
      title: `${amount(spent)} spent`,
      sub: !usual ? "" : Math.abs(gap) * 20 < usual ? "About a usual week" : `${amount(Math.abs(gap))} ${gap < 0 ? "less" : "more"} than a usual week`,
      fill: spent / top, mark: usual ? usual / top : null, top: list(m.top).slice(0, 3).map((t) => `${t.label} ${amount(t.total)}`).join(" · ") } : null;
    const raw = list(nw.days), most = Math.max(1, ...raw.map((d) => Number(d.count) || 0));
    const days = raw.map((d) => {
      const count = Number(d.count) || 0, t = list(d.titles).map(String);
      return { date: String(d.date || ""), weekday: String(d.weekday || "").slice(0, 3), label: longDate(d.date) || String(d.weekday || ""), count, height: count / most,
               titles: t, more: t.length ? Math.max(0, count - t.length) : 0 };
    });
    const top1 = days.length ? days.reduce((a, b) => (b.count > a.count ? b : a)) : null;
    return { done, money: spending, days, events: Number(nw.events) || 0,
             busiest: top1 && top1.count && days.filter((d) => d.count === top1.count).length === 1 ? top1.date : null };
  }

  /** An item with the user's edits over the proposal. */
  const withEdits = (it, edits) => ({ ...it, ...((edits || {})[it.ref] || {}) });

  /** Whether an item (with edits) changes something when applied. */
  const isOn = (it) => Boolean(it.enabled) && it.action !== "keep";

  /** How many changes Apply would make. */
  function changeCount(rv, edits) {
    return ((rv && rv.items) || []).map((i) => withEdits(i, edits)).filter(isOn).length;
  }

  /** The body of POST /api/review/{id}/apply. */
  function applyBody(rv, edits) {
    return { items: ((rv && rv.items) || []).map((i) => {
      const x = withEdits(i, edits);
      return { ref: x.ref, action: x.action, due_date: x.due_date, group: x.group, enabled: Boolean(x.enabled) };
    }) };
  }

  /** The edit after the user picks `action` for item `base` (its current edit `edit`), on `today` (YYYY-MM-DD,
   *  `weekday` 0–6) with the review's `groups`: ticked unless "keep"; a dated action gets a date (snooze: two
   *  weeks out, whatever the proposal had; the others keep a date they have, else the next week's first day);
   *  a group move gets the first group that is not the item's own. */
  function pickAction(base, edit, action, today, weekday, groups) {
    const e = { ...(edit || {}), action, enabled: action !== "keep" };
    const had = e.due_date || base.due_date;
    if (action === "snooze") {
      if (!e.due_date || e.due_date === base.due_date) e.due_date = addDays(today, 14);
    } else if (DATED.includes(action) && !had) {
      const wd = Number.isInteger(weekday) ? weekday : 0;
      e.due_date = addDays(today, ((7 - wd) % 7) || 7);
    }
    if (action === "move_group" && !e.group) {
      e.group = base.action === "move_group" && base.group ? base.group
        : (groups || []).find((g) => g !== base.group) || (groups || [])[0];
    }
    return e;
  }

  /** "Week 50" from "2026-W50"; the raw week otherwise. */
  function weekTitle(week) {
    const m = /^(\d{4})-W(\d{1,2})$/.exec(String(week || ""));
    return m ? `Week ${Number(m[2])}` : String(week || "");
  }

  /** What an applied change did, in the past tense: "Moved to Mon 14 Dec", "Moved to Home", "Marked done",
   *  from the action, the server's result line (its date or group) and the item's proposal. */
  function doneLabel(action, it, result) {
    const r = String(result || "");
    const dm = /(\d{4}-\d{2}-\d{2})/.exec(r);
    const when = shortDate(dm ? dm[1] : (it && it.due_date));
    switch (action) {
      case "complete": return "Marked done";
      case "delete": return "Deleted";
      case "reschedule": return when ? `Moved to ${when}` : "Given a new date";
      case "snooze": return when ? `Snoozed until ${when}` : "Snoozed";
      case "reach_out": return when ? `Reminder to reach out ${when}` : "Reminder to reach out added";
      case "move_group": {
        const g = /moved to (.+)$/i.exec(r);
        return `Moved to ${g ? g[1] : (it && it.group) || "another group"}`;
      }
      case "accept": return it && it.type === "person_proposal" ? "Saved" : it && it.type === "suggestion" ? "Added" : "Accepted";
      case "target": return "Target set";
      case "done": return "Closed";
      case "dismiss": return "Dismissed";
      case "to_project": return "Made a project note";
      case "someday": return "Moved to Someday";
      case "break_down": {
        const s = /^first step: (.+?)(?: \(due [^)]*\))?$/i.exec(r);
        return s ? `First step added: ${s[1]}` : "First step added";
      }
      case "remind_at_moment": return /^reminder/i.test(r) ? cap(r) : "Dana reminds you at a good moment";
      default: return r && !/^[0-9a-f-]{20,}$/i.test(r) ? cap(r) : actionLabel(action);
    }
  }

  /** After Apply (or Skip): the finished view. {title, line, rows: [{ref, undo, title, text, state: "ok" | "settled" | "failed"}]}. */
  function resultView(rv) {
    const r = rv || {};
    const byRef = new Map(((r.items) || []).map((i) => [String(i.ref), i]));
    if (r.status === "dismissed") {
      return { title: "Skipped this week", line: "Nothing was changed. Dana makes a new review next week.", rows: [] };
    }
    const res = r.result || { applied: 0, failed: 0, items: [] };
    // It no longer waits: nothing went wrong, there was nothing to change.
    const settled = (x) => !x.ok && /no longer|already|is gone/i.test(String(x.error || ""));
    const rows = (res.items || []).map((x) => {
      const it = byRef.get(String(x.ref)) || {};
      return { ref: String(x.ref), undo: x.undo_id || null, title: String(it.title || x.title || x.ref || ""), state: x.ok ? "ok" : settled(x) ? "settled" : "failed", icon: actionIcon(x.action),
               text: settled(x) ? "Already dealt with, nothing to change" : x.ok ? doneLabel(x.action, it, x.result) : `Couldn't: ${x.error || "it failed"}` };
    });
    const n = Number(res.applied) || 0, already = rows.filter((x) => x.state === "settled").length, f = Math.max(0, (Number(res.failed) || 0) - already);
    return {
      title: n ? `${plural(n, "change")} made` : (f ? "Nothing could be changed" : "Nothing to change"),
      line: [f ? `${plural(f, "change")} couldn't be made.` : "", already ? `${already} ${already === 1 ? "was" : "were"} already dealt with.` : ""].filter(Boolean).join(" "),
      rows: [...rows.filter((x) => x.state !== "ok"), ...rows.filter((x) => x.state === "ok")],
    };
  }

  // Initials on the name's hue (the same FNV-1a hash as People and Household), so a person looks the same everywhere.
  const HUES = ["amber", "sage", "teal", "sky", "plum", "rose"];
  function personHue(name) {
    let h = 2166136261;
    for (const c of String(name || "")) { h ^= c.codePointAt(0); h = Math.imul(h, 16777619) >>> 0; }
    return HUES[h % HUES.length];
  }
  const initials = (name) => String(name || "?").trim().split(/\s+/).slice(0, 2).map((w) => w[0] || "").join("").toUpperCase() || "?";

  /** Whether a string reads right to left (a Hebrew title). */
  const rtl = (s) => HEBREW.test(String(s || ""));

  root.DanaMoments = {
    longDate, shortDate, isoDay, addDays, route, hashOf, money,
    weatherLine, greeting, dayPlan, plan, NEEDS_SHOWN, POINTS_SHOWN, madeAt, briefingView,
    DATED, actionLabel, actionIcon, changeLabel, willDo, factsLine, withEdits, isOn, changeCount, applyBody,
    pickAction, reviewPlan, verbTitle, question, applyLabel, weekView, weekTitle, resultView, doneLabel, rtl, personHue, initials,
  };
})(typeof globalThis !== "undefined" ? globalThis : this);
