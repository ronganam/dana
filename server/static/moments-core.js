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
  const WORDS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"];
  const HEBREW = /[֐-׿]/;

  /** 0–10 in words, larger numbers as digits ("four", "12"). */
  const inWords = (n) => (Number.isInteger(n) && n >= 0 && n <= 10 ? WORDS[n] : String(n));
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
    rainy: ["Rain", "cloud-rain"], pouring: ["Heavy rain", "cloud-rain-wind"], snowy: ["Snow", "cloud-snow"],
    "snowy-rainy": ["Sleet", "cloud-snow"], "lightning-rainy": ["Thunderstorms", "cloud-lightning"],
    lightning: ["Thunderstorms", "cloud-lightning"], hail: ["Hail", "cloud-hail"], windy: ["Windy", "wind"],
    "windy-variant": ["Windy", "wind"], exceptional: ["Unusual weather", "triangle-alert"],
  };

  /** The weather as one quiet line: {icon, text} ("Sunny, 18° · high 22°, low 12° · 40% chance of rain"), or
   *  null without weather. Rain is named from 20%. */
  function weatherLine(w) {
    if (!w || typeof w !== "object" || w.temperature === undefined || w.temperature === null) return null;
    const key = String(w.condition || "").trim().toLowerCase().replace(/[\s_]+/g, "-");
    const [word, icon] = CONDITIONS[key] || [cap(String(w.condition || "").replace(/[-_]/g, " ")) || "", "thermometer"];
    const deg = (v) => `${Math.round(Number(v))}°`;
    const parts = [[word, deg(w.temperature)].filter(Boolean).join(", ")];
    const hl = [w.high !== undefined && w.high !== null ? `high ${deg(w.high)}` : "",
                w.low !== undefined && w.low !== null ? `low ${deg(w.low)}` : ""].filter(Boolean);
    if (hl.length) parts.push(hl.join(", "));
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

  /** The day as timeline rows, by time: the events (all-day ones first, as "All day") and today's timed
   *  reminders. Each {key, time, title, sub, kind: "event"|"reminder", allDay, past, next, ref}: `past` and
   *  `next` only for the morning edition read on its own day (`nowMinutes`). */
  function timeline(data, opts) {
    const d = data || {};
    const o = opts || {};
    const rows = [];
    (Array.isArray(d.events) ? d.events : []).forEach((e, i) => {
      if (!e || !e.title) return;
      const allDay = String(e.time || "") === "all day" || !toMin(e.time);
      const until = e.end && !allDay ? `until ${e.end}` : "";
      rows.push({ key: `e${i}`, time: allDay ? "All day" : String(e.time), title: String(e.title),
                  sub: [e.location ? String(e.location) : "", until].filter(Boolean).join(" · "),
                  kind: "event", allDay, at: allDay ? -1 : toMin(e.time), ref: null });
    });
    const tasks = d.tasks || {};
    (Array.isArray(tasks.reminders_today) ? tasks.reminders_today : []).forEach((r, i) => {
      if (!r || !r.title || toMin(r.time) === null) return;
      rows.push({ key: `r${i}`, time: String(r.time), title: String(r.title), sub: "Reminder", kind: "reminder",
                  allDay: false, at: toMin(r.time), ref: r.id ? { type: "task", id: String(r.id) } : null });
    });
    rows.sort((a, b) => a.at - b.at);
    const now = Number.isFinite(o.nowMinutes) ? o.nowMinutes : null;
    let nextSet = false;
    for (const r of rows) {
      r.past = now !== null && !r.allDay && r.at < now;
      r.next = false;
      if (now !== null && !r.allDay && !r.past && !nextSet) { r.next = true; nextSet = true; }
      delete r.at;
    }
    return rows;
  }

  /** "Overdue since 2 Nov" / "Due today" for a task of the briefing. */
  function dueWords(t, today) {
    if (t.overdue && isDay(t.due_date)) return `Overdue since ${shortDate(t.due_date).slice(4)}`;
    if (t.overdue) return "Overdue";
    if (t.due_date && t.due_date === today) return "Due today";
    return t.due_date ? `Due ${shortDate(t.due_date)}` : "High priority";
  }

  /** What needs the user today, as rows: the Inbox's needs-you count, open loops, tasks due or overdue (and
   *  undated high-priority ones), dates heard in calls, watches waiting for an OK. Each {key, icon, tone
   *  ("warm" | "amber" | "accent" | "sage"), title, sub, act: {label, opens, id?, page?} | null}. `act.page`
   *  names a page by id ("inbox"), `act.opens` the type of thing whose page opens it ("loops", "task"). */
  function needs(data) {
    const d = data || {};
    const today = d.for_date || d.date || "";
    const out = [];
    const inbox = d.inbox || {};
    if (Number(inbox.needs_you) > 0) {
      const pts = Array.isArray(inbox.points) ? inbox.points.filter(Boolean) : [];
      out.push({ key: "inbox", icon: "inbox", tone: "warm",
                 title: `${cap(inWords(Number(inbox.needs_you)))} ${Number(inbox.needs_you) === 1 ? "notification needs" : "notifications need"} you`,
                 sub: pts[0] ? String(pts[0]) : (Number(inbox.active) > 0 ? `${plural(Number(inbox.active), "conversation")} going on in your Inbox` : "In your Inbox"),
                 act: { label: "Open Inbox", short: "Open", page: "inbox", opens: "notification" } });
    }
    const loops = d.loops || {};
    const mine = Number(loops.waiting_on_me) || 0, theirs = Number(loops.waiting_on_them) || 0;
    if (mine || theirs) {
      const top = (Array.isArray(loops.top) ? loops.top : []).find((l) => l && l.title);
      const title = mine ? `${cap(inWords(mine))} ${mine === 1 ? "loop is" : "loops are"} waiting on you`
        : `You're waiting on ${plural(theirs, "reply", "replies")}`;
      const sub = top ? (top.who ? `${top.title} · ${top.who}` : String(top.title))
        : (mine && theirs ? `You're waiting on ${plural(theirs, "reply", "replies")}` : "Open loops");
      out.push({ key: "loops", icon: "messages-square", tone: mine ? "warm" : "accent", title, sub,
                 act: { label: "Open loops", short: "Open", opens: "loops", id: null } });
    }
    const tasks = d.tasks || {};
    const due = Array.isArray(tasks.due) ? tasks.due.filter((t) => t && t.title) : [];
    due.forEach((t, i) => out.push({ key: `t${i}`, icon: "check-square", tone: t.overdue ? "warm" : "amber",
                                     title: String(t.title), sub: dueWords(t, today), task: true,
                                     act: t.id ? { label: "Open", opens: "task", id: String(t.id) } : null }));
    const high = Array.isArray(tasks.high_priority) ? tasks.high_priority.filter((t) => t && t.title) : [];
    high.forEach((t, i) => out.push({ key: `h${i}`, icon: "flag", tone: "amber", title: String(t.title),
                                      sub: "High priority, no date", task: true,
                                      act: t.id ? { label: "Open", opens: "task", id: String(t.id) } : null }));
    const calls = (d.calls || {}).today;
    (Array.isArray(calls) ? calls : []).forEach((c, i) => {
      if (!c || !c.title) return;
      out.push({ key: `c${i}`, icon: "phone", tone: "sage", title: String(c.title),
                 sub: `From a call · ${c.kind === "event" ? "an event" : "a task"} for today${c.pending ? ", not added yet" : ""}`,
                 act: { label: "Open", opens: "call", id: null } });
    });
    const watches = d.watches || {};
    (Array.isArray(watches.waiting) ? watches.waiting : []).forEach((w, i) => {
      if (!w) return;
      out.push({ key: `w${i}`, icon: "radar", tone: "warm", title: String(w), sub: "A watch is waiting for your OK",
                 act: { label: "Review", opens: "watch", id: null } });
    });
    return out;
  }

  /** People today: birthdays within three days, then who to reach out to. Each {key, name, sub, warm}. */
  function people(data) {
    const p = (data || {}).people || {};
    const out = [];
    (Array.isArray(p.birthdays) ? p.birthdays : []).forEach((b, i) => {
      if (!b || !b.name) return;
      const n = Number(b.in_days);
      out.push({ key: `b${i}`, name: String(b.name), id: b.id || null, warm: n === 0,
                 sub: n === 0 ? "Birthday today" : n === 1 ? "Birthday tomorrow" : `Birthday in ${n} days` });
    });
    (Array.isArray(p.reach_out) ? p.reach_out : []).forEach((r, i) => {
      if (!r || !r.name) return;
      const gap = Number(r.typical_gap_days);
      out.push({ key: `o${i}`, name: String(r.name), id: r.id || null, warm: false,
                 sub: `Last in touch ${plural(Number(r.days_since) || 0, "day")} ago` + (gap > 0 ? `, usually every ${plural(gap, "day")}` : "") });
    });
    return out;
  }

  /** Suggestions: the live pending ones when the page could read them (`live`: GET /api/suggestions, each with
   *  an id, so they can be accepted or dismissed), else the briefing's titles (no actions). Each {key, id,
   *  title, sub}; `count` is how many are waiting. */
  function suggestions(data, live) {
    const s = (data || {}).suggestions || {};
    if (Array.isArray(live)) {
      const rows = live.filter((x) => x && x.id && x.status === "pending" && x.payload && x.payload.title).slice(0, 4)
        .map((x) => ({ key: x.id, id: x.id, title: String(x.payload.title),
                       sub: [x.kind === "event" ? "Event" : x.kind === "task" ? "Reminder" : cap(String(x.kind || "")),
                             x.call && x.call.contact ? `from a call with ${x.call.contact}` : x.source_type === "notification" ? "from a notification" : ""]
                         .filter(Boolean).join(", ") }));
      return { count: live.filter((x) => x && x.status === "pending").length, rows };
    }
    const top = Array.isArray(s.top) ? s.top.filter(Boolean) : [];
    return { count: Number(s.count) || top.length, rows: top.map((t, i) => ({ key: `s${i}`, id: null, title: String(t), sub: "Suggested" })) };
  }

  // The sections this page draws in their own way; any other section of the briefing (an add-on's) is drawn
  // from its plain lines (section_points).
  const KNOWN = new Set(["weather", "events", "inbox", "loops", "suggestions", "tasks", "people", "calls", "watches"]);
  const SECTION_ICONS = { money: "wallet", watches: "radar" };
  const SECTION_TITLES = { money: "Money" };

  /** The other sections (money, an add-on's own), each {key, title, icon, lines}, in the order the briefing
   *  stored them; empty ones left out. Watches' fires come here too (what is waiting is under Needs you). */
  function extraSections(data) {
    const d = data || {};
    const sp = d.section_points && typeof d.section_points === "object" ? d.section_points : {};
    const out = [];
    for (const [key, lines] of Object.entries(sp)) {
      if (KNOWN.has(key) && key !== "watches") continue;
      let rows = (Array.isArray(lines) ? lines : []).filter((x) => typeof x === "string" && x.trim());
      if (key === "watches") rows = rows.filter((x) => !/^Waiting for your OK:/.test(x));
      if (!rows.length) continue;
      out.push({ key, title: SECTION_TITLES[key] || (key === "watches" ? "Watching" : cap(key.replace(/[_-]+/g, " "))),
                 icon: SECTION_ICONS[key] || "list", lines: rows });
    }
    return out;
  }

  /** "Made at 07:12" from the briefing's created_at; "" when it does not read. */
  function madeAt(iso) {
    const m = /T(\d{2}:\d{2})/.exec(String(iso || ""));
    return m ? `Made at ${m[1]}` : "";
  }

  /** The whole page from a briefing (`b`: the row of GET /api/briefing/today, or null) and the moment it is read:
   *  ctx {edition, today (YYYY-MM-DD), hour, nowMinutes, live (pending suggestions or null)}. */
  function briefingView(b, ctx) {
    const c = ctx || {};
    const edition = (b && b.edition) || c.edition || "morning";
    const evening = edition === "evening";
    const d = (b && b.data) || {};
    const forDay = d.for_date || (b && b.date) || (evening ? addDays(c.today, 1) : c.today) || "";
    const readToday = !evening && forDay && forDay === c.today;
    const dateLine = evening && forDay ? `For ${longDate(forDay)}` : longDate(forDay);
    const view = {
      edition, evening, made: Boolean(b),
      greeting: greeting(edition, c.hour), dateLine,
      dayTitle: evening ? "Tomorrow" : (readToday || !forDay ? "Today" : longDate(forDay).split(",")[0]),
      weather: weatherLine(d.weather),
      headline: b ? String(b.headline || "").trim() : "",
      points: b && Array.isArray(b.points) ? b.points.filter((p) => typeof p === "string" && p.trim()) : [],
      madeAt: b ? madeAt(b.created_at) : "",
      timeline: b ? timeline(d, { nowMinutes: readToday ? c.nowMinutes : null }) : [],
      calendar: d.calendar_ok !== false,
      needs: b ? needs(d) : [],
      suggestions: b ? suggestions(d, c.live) : { count: 0, rows: [] },
      people: b ? people(d) : [],
      extra: b ? extraSections(d) : [],
    };
    view.hasDay = Boolean(view.timeline.length || view.needs.length || view.suggestions.rows.length
                          || view.people.length || view.extra.length);
    return view;
  }

  // ======================= Weekly review =======================

  const LABELS = {
    complete: "Mark done", reschedule: "Reschedule", delete: "Delete", move_group: "Move to a group", keep: "Keep as is",
    remind_at_moment: "Remind at a natural moment", to_project: "Make it a project note",
    someday: "Someday (no date)", break_down: "Break it down",
    accept: "Accept", dismiss: "Dismiss", reach_out: "Remind me to reach out", snooze: "Snooze",
  };
  const ICONS = {
    complete: "check", reschedule: "calendar", delete: "trash-2", move_group: "folder-input", keep: "minus",
    remind_at_moment: "bell", to_project: "folder", someday: "cloud", break_down: "list-tree", accept: "check", dismiss: "x", reach_out: "phone",
    snooze: "alarm-clock",
  };
  // The actions that take a date (snooze: until when; the rest: the new due date).
  const DATED = ["reschedule", "reach_out", "snooze"];

  const actionLabel = (a) => LABELS[a] || cap(String(a || "").replace(/_/g, " "));
  const actionIcon = (a) => ICONS[a] || "circle";

  /** The change a proposal makes, in words, for its one control: "Reschedule to Mon 14 Dec", "Move to Work",
   *  "Snooze until Mon 21 Dec", "Reach out Mon 14 Dec", "Mark done", "Keep as is". */
  function changeLabel(it) {
    const a = it && it.action;
    const when = shortDate(it && it.due_date);
    if (a === "reschedule") return when ? `Reschedule to ${when}` : "Reschedule";
    if (a === "snooze") return when ? `Snooze until ${when}` : "Snooze for two weeks";
    if (a === "reach_out") return when ? `Reach out ${when}` : "Remind me to reach out";
    if (a === "move_group") return it.group ? `Move to ${it.group}` : "Move to a group";
    return actionLabel(a || "keep");
  }

  /** The proposal's one line under its title: Dana's reason, else its facts. */
  function whyLine(it) {
    const reason = String((it && it.reason) || "").trim();
    if (reason) return reason;
    return ((it && it.facts) || []).filter(Boolean).join(" · ");
  }

  /** The review's sections in order, each with its items: the server's `sections`, else by each item's
   *  `section` ("Other" for the rest); empty ones left out. */
  function sectionsOf(rv) {
    const items = (rv && rv.items) || [];
    const listed = ((rv && rv.sections) || []).map((s) => ({ ...s, items: items.filter((i) => i.section === s.key) }));
    const known = new Set(listed.map((s) => s.key));
    const rest = items.filter((i) => !known.has(i.section));
    if (rest.length) listed.push({ key: "", title: "Other", more: 0, items: rest });
    return listed.filter((s) => s.items.length);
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

  /** The week in one sentence, counts as words: "This week you finished four things and added six. Two are
   *  overdue." */
  function weekSentence(stats) {
    const s = stats || {};
    const done = Number(s.done) || 0, made = Number(s.created) || 0, late = Number(s.overdue) || 0;
    let first = done ? `This week you finished ${inWords(done)} ${done === 1 ? "thing" : "things"}`
      : "This week nothing got finished";
    if (made) first += done ? ` and added ${inWords(made)}` : `, and you added ${inWords(made)}`;
    first += ".";
    const second = late ? ` ${cap(inWords(late))} ${late === 1 ? "is" : "are"} overdue.` : "";
    return first + second;
  }

  /** Next week from the calendar, one line: "Next week: 12 events, the busiest day Tuesday (4)." "" without. */
  function nextWeekLine(nw) {
    if (!nw || !Number(nw.events)) return "";
    const busy = nw.busiest && nw.busiest.count > 1 ? `, the busiest day ${nw.busiest.weekday} (${nw.busiest.count})` : "";
    return `Next week: ${plural(Number(nw.events), "event")}${busy}.`;
  }

  /** "Week 50" from "2026-W50"; the raw week otherwise. */
  function weekTitle(week) {
    const m = /^(\d{4})-W(\d{1,2})$/.exec(String(week || ""));
    return m ? `Week ${Number(m[2])}` : String(week || "");
  }

  /** A section's state on the list: {decided: how many items are ticked, total, done: looked at}. */
  function sectionState(section, edits, seen) {
    const items = section.items.map((i) => withEdits(i, edits));
    return { on: items.filter(isOn).length, total: items.length, done: Boolean(seen && seen.has(section.key)) };
  }

  /** What an applied change did, in the past tense: "Rescheduled to Mon 14 Dec", "Moved to Home", "Marked done",
   *  from the action, the server's result line (its date or group) and the item's proposal. */
  function doneLabel(action, it, result) {
    const r = String(result || "");
    const dm = /(\d{4}-\d{2}-\d{2})/.exec(r);
    const when = shortDate(dm ? dm[1] : (it && it.due_date));
    switch (action) {
      case "complete": return "Marked done";
      case "delete": return "Deleted";
      case "reschedule": return when ? `Rescheduled to ${when}` : "Rescheduled";
      case "snooze": return when ? `Snoozed until ${when}` : "Snoozed";
      case "reach_out": return when ? `Reminder to reach out ${when}` : "Reminder to reach out added";
      case "move_group": {
        const g = /moved to (.+)$/i.exec(r);
        return `Moved to ${g ? g[1] : (it && it.group) || "another group"}`;
      }
      case "accept": return "Accepted";
      case "dismiss": return "Dismissed";
      case "to_project": return "Made a project note";
      case "someday": return "Moved to Someday";
      case "break_down": {
        const s = /^first step: (.+?)(?: \(due [^)]*\))?$/i.exec(r);
        return s ? `First step added: ${s[1]}` : "First step added";
      }
      case "remind_at_moment": return /^reminder/i.test(r) ? cap(r) : "Reminder at a natural moment";
      default: return r && !/^[0-9a-f-]{20,}$/i.test(r) ? cap(r) : actionLabel(action);
    }
  }

  /** After Apply (or Skip): the finished view. {title, line, made: [{title, text}], failed: [{title, text}]}. */
  function resultView(rv) {
    const r = rv || {};
    const byRef = new Map(((r.items) || []).map((i) => [String(i.ref), i]));
    if (r.status === "dismissed") {
      return { title: "Skipped this week", line: "Nothing was changed. Dana makes a new review next week.", made: [], failed: [] };
    }
    const res = r.result || { applied: 0, failed: 0, items: [] };
    const rows = (res.items || []).map((x) => {
      const it = byRef.get(String(x.ref)) || {};
      return { title: String(it.title || x.title || x.ref || ""), ok: Boolean(x.ok),
               text: x.ok ? doneLabel(x.action, it, x.result) : `Couldn't: ${x.error || "it failed"}` };
    });
    const n = Number(res.applied) || 0, f = Number(res.failed) || 0;
    return {
      title: n ? `Done: ${plural(n, "change")} made` : (f ? "Nothing could be changed" : "Done: nothing to change"),
      line: f ? `${plural(f, "change")} couldn't be made.` : (n ? "Your list is up to date." : ""),
      made: rows.filter((x) => x.ok), failed: rows.filter((x) => !x.ok),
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
    longDate, shortDate, isoDay, addDays, inWords, route, hashOf,
    weatherLine, greeting, timeline, needs, people, suggestions, extraSections, madeAt, briefingView,
    LABELS, DATED, actionLabel, actionIcon, changeLabel, whyLine, sectionsOf, withEdits, isOn, changeCount, applyBody,
    pickAction, weekSentence, nextWeekLine, weekTitle, sectionState, resultView, doneLabel, rtl, personHue, initials,
  };
})(typeof globalThis !== "undefined" ? globalThis : this);
