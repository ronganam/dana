/* The morning briefing's pure part (static/briefing.js). No DOM here: what the page shows, worked out from the server's
 * payload (GET /api/briefing/today; server/docs/web-design.md, "Moments"), and the routes that open it (`#briefing`,
 * `#briefing/evening`: the pushes' click URLs, core/webpush.py). Exposes globalThis.DanaMoments.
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
   *  {screen: "briefing", arg: "evening"}, "/#chat" → {screen: "chat"}; null for none ("/", ""). */
  function route(url) {
    const s = String(url || "");
    const hash = s.includes("#") ? s.slice(s.indexOf("#")) : "";
    const m = /^#([a-z][a-z0-9_-]*)(?:\/([a-z0-9_-]+))?/.exec(hash);
    if (!m) return null;
    const arg = m[1] === "briefing" ? (m[2] === "evening" || m[2] === "morning" ? m[2] : null) : (m[2] || null);
    return { screen: m[1], arg };
  }

  /** The hash a moment shows while open ("#briefing", "#briefing/evening"). */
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
                              lines: points.length ? points : [more > 0 ? `And ${more} more waiting in Messages` : "In Messages"], act: { page: "inbox", opens: "notification" } }) : null,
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

  /** Whether a string reads right to left (a Hebrew title). */
  const rtl = (s) => HEBREW.test(String(s || ""));

  root.DanaMoments = {
    longDate, shortDate, isoDay, addDays, route, hashOf, money,
    weatherLine, greeting, dayPlan, plan, NEEDS_SHOWN, POINTS_SHOWN, madeAt, briefingView,
    rtl,
  };
})(typeof globalThis !== "undefined" ? globalThis : this);
