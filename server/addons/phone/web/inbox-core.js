/* Messages', its Board's and the Loops page's pure part (globalThis.DanaInboxCore): what the rows say and how
 * they are grouped, from GET /api/notifications and /api/loops. No DOM; tested by
 * addons/phone/tests/test_web_inbox.mjs. docs/notifications.md, "Web Inbox"; docs/day.md, "The places".
 */
(() => {
  "use strict";

  /** The views. "inbox" is the default: Waiting for you · Worth knowing · Everything else. */
  const VIEWS = [
    { id: "inbox", label: "Messages", q: { status: "active" }, count: "active" },
    { id: "dismiss", label: "To clear", q: { status: "active", bucket: "dismiss" }, count: "dismiss" },
    { id: "snoozed", label: "Snoozed", q: { status: "snoozed" }, count: "snoozed" },
    { id: "history", label: "Dismissed", q: { status: "dismissed" } },
    { id: "choices", label: "Your choices" },
  ];
  // Views kept by older versions of the page (`ibx.view` in the browser) and where they went.
  const OLD_VIEWS = { needs: "inbox", all: "inbox" };

  /** A view id the page knows (an old or unknown stored one → "inbox"). */
  function viewId(stored) {
    const id = OLD_VIEWS[stored] || stored;
    return VIEWS.some((v) => v.id === id) ? id : "inbox";
  }

  // An app's tile takes a named hue: messaging teal, calendar and mail sky, calls sage, contacts plum; any other
  // app (or a person's initials) a steady hue from its name.
  const KIND_HUES = [[/whatsapp|telegram|messag|sms|signal|chat/i, "teal"], [/calendar|mail/i, "sky"],
    [/dialer|phone|call/i, "sage"], [/contact/i, "plum"]];
  const HUES = ["amber", "sage", "teal", "sky", "plum", "rose"];
  function hue(s) {
    const kind = KIND_HUES.find(([re]) => re.test(String(s || "")));
    if (kind) return kind[1];
    return nameHue(s);
  }
  function nameHue(s) {
    let h = 0;
    for (const c of String(s || "")) h = (h * 31 + c.codePointAt(0)) % 997;
    return HUES[h % HUES.length];
  }

  /** One or two letters for a name's tile ("Riley Brooks" → "RB", "גל" → "ג"). */
  function initials(name) {
    const words = String(name || "").trim().split(/\s+/).filter((w) => /[\p{L}\p{N}]/u.test(w));
    if (!words.length) return "?";
    const first = (w) => Array.from(w.replace(/^[^\p{L}\p{N}]+/u, ""))[0] || "";
    const out = words.length > 1 ? first(words[0]) + first(words[words.length - 1]) : first(words[0]);
    return out.toUpperCase() || "?";
  }

  const appName = (n) => (n && (n.app_name || String(n.package || "").split(".").pop())) || "App";

  /** A row's two lines: {title, line}. The title is who it is from (the conversation for a group, else the
   *  sender), else the notification's own title, else the app; the line is what it says (in a group
   *  "Sender: text"; the notification's title before its text when the title is not the sender). */
  function rowText(n) {
    const sender = String((n && n.sender) || "").trim();
    const convo = String((n && n.conversation) || "").trim();
    const own = String((n && n.title) || "").trim();
    const text = String((n && n.text) || "").replace(/\s+/g, " ").trim();
    const group = Boolean(n && n.is_group) || (convo && sender && convo !== sender);
    const title = (group && convo) || sender || convo || own || appName(n);
    const parts = [];
    if (own && own !== title && own !== sender) parts.push(own);
    if (text && text !== title) parts.push(group && sender && sender !== title ? `${sender}: ${text}` : text);
    return { title, line: parts.join(" · ") || appName(n) };
  }

  /** {y, mo, d, h, mi, s, off} of an ISO time as the server wrote it ("2026-12-06T14:53:01+02:00"); `off` the
   *  zone's offset in minutes (0 for "Z" or none). Null when it does not read. */
  function parts(iso) {
    const m = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?$/.exec(String(iso || "").trim());
    if (!m) return null;
    let off = 0;
    if (m[7] && m[7] !== "Z") {
      const z = /([+-])(\d{2}):?(\d{2})/.exec(m[7]);
      off = (z[1] === "-" ? -1 : 1) * (+z[2] * 60 + +z[3]);
    }
    return { y: +m[1], mo: +m[2], d: +m[3], h: +m[4], mi: +m[5], s: +(m[6] || 0), off };
  }

  const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const dayNumber = (y, mo, d) => Math.floor(Date.UTC(y, mo - 1, d) / 86400000);
  const pad = (x) => String(x).padStart(2, "0");

  /** A row's time on the clock of the zone it was written in: "Now", "15 min", "14:53" (today), "Yesterday",
   *  "Sat" (this week), "12 Dec"; "" when it does not read. */
  function timeLabel(iso, nowMs) {
    const p = parts(iso);
    if (!p) return "";
    const at = Date.UTC(p.y, p.mo - 1, p.d, p.h, p.mi, p.s) - p.off * 60000;
    const mins = Math.floor((nowMs - at) / 60000);
    if (mins < 1) return "Now";
    if (mins < 60) return `${mins} min`;
    const here = new Date(nowMs + p.off * 60000);
    const days = dayNumber(here.getUTCFullYear(), here.getUTCMonth() + 1, here.getUTCDate()) - dayNumber(p.y, p.mo, p.d);
    if (days <= 0) return `${pad(p.h)}:${pad(p.mi)}`;
    if (days === 1) return "Yesterday";
    if (days < 7) return WEEKDAYS[new Date(Date.UTC(p.y, p.mo - 1, p.d)).getUTCDay()];
    return `${p.d} ${MONTHS[p.mo - 1]}`;
  }

  /** A moment to come, in words: "Today 20:00", "Tomorrow 08:00", "Sat 08:00", "12 Dec 08:00". */
  function whenLabel(iso, nowMs) {
    const p = parts(iso);
    if (!p) return "";
    const here = new Date(nowMs + p.off * 60000);
    const days = dayNumber(p.y, p.mo, p.d) - dayNumber(here.getUTCFullYear(), here.getUTCMonth() + 1, here.getUTCDate());
    const time = `${pad(p.h)}:${pad(p.mi)}`;
    if (days === 0) return `Today ${time}`;
    if (days === 1) return `Tomorrow ${time}`;
    if (days > 1 && days < 7) return `${WEEKDAYS[new Date(Date.UTC(p.y, p.mo - 1, p.d)).getUTCDay()]} ${time}`;
    return `${p.d} ${MONTHS[p.mo - 1]} ${time}`;
  }

  /** A date ("2026-12-12") in words: "Today", "Tomorrow", "Sat 12 Dec". */
  function dateLabel(date, nowMs) {
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(date || ""));
    if (!m) return String(date || "");
    const now = new Date(nowMs);
    const days = dayNumber(+m[1], +m[2], +m[3]) - dayNumber(now.getFullYear(), now.getMonth() + 1, now.getDate());
    if (days === 0) return "Today";
    if (days === 1) return "Tomorrow";
    return `${WEEKDAYS[new Date(Date.UTC(+m[1], +m[2] - 1, +m[3])).getUTCDay()]} ${+m[3]} ${MONTHS[+m[2] - 1]}`;
  }

  /** Someone's own message (not an app's notice): it names a conversation or a sender. */
  const fromPerson = (n) => Boolean(n && (n.conversation || n.sender));

  /** How long a person's message waits for an answer: the badge's day (`notifications.people` of GET /api/now). */
  const WAITING_MS = 24 * 3600000;
  const waits = (n, nowMs) => {
    if (n.bucket !== "needs_you" || !fromPerson(n)) return false;
    const p = parts(n.posted_at);
    return !p || nowMs - (Date.UTC(p.y, p.mo - 1, p.d, p.h, p.mi, p.s) - p.off * 60000) < WAITING_MS;
  };

  /** The default view's sections, in order: Waiting for you (a person's message of the last day that needs the user),
   *  Worth knowing (what else needs them), Everything else (the rest, without what Dana
   *  suggests clearing), each only when it holds something; plus `clear`: how many Dana suggests clearing (a row that
   *  opens that view). */
  function sections(items, nowMs = Date.now()) {
    const list = Array.isArray(items) ? items : [];
    const needs = list.filter((n) => n.bucket === "needs_you");
    const people = needs.filter((n) => waits(n, nowMs));
    const notices = needs.filter((n) => !waits(n, nowMs));
    const rest = list.filter((n) => n.bucket !== "needs_you" && n.bucket !== "dismiss");
    const out = [];
    if (people.length) out.push({ key: "needs", title: "Waiting for you", items: people });
    if (notices.length) out.push({ key: "know", title: "Worth knowing", items: notices });
    if (rest.length) out.push({ key: "rest", title: "Everything else", items: rest });
    return { sections: out, clear: list.filter((n) => n.bucket === "dismiss").length };
  }

  /** Notifications grouped by app, the biggest group first: [{pkg, name, items}]. */
  function byApp(items) {
    const m = new Map();
    for (const n of items || []) {
      if (!m.has(n.package)) m.set(n.package, { pkg: n.package, name: appName(n), items: [] });
      m.get(n.package).items.push(n);
    }
    return [...m.values()].sort((a, b) => b.items.length - a.items.length);
  }

  /** The order rows are on screen (for j / k): the sections' notifications in order. */
  function order(secs) {
    return (secs || []).flatMap((s) => s.items || []);
  }

  /** The header's supporting line: "2 waiting for you · 6 in all" (zero parts left out). `waiting`:
   *  how many the "Waiting for you" group holds, so the line and the group never disagree. */
  function kicker(counts, waiting) {
    const c = counts || {};
    const bits = [];
    if (waiting) bits.push(`${waiting} waiting for you`);
    if (c.active) bits.push(`${c.active} in all`);
    return bits.join(" · ") || "Nothing waiting";
  }

  // ---------- Loops ----------

  // The two open views, then what was put off or is over (the phone app's words: LoopView in LoopsController.kt).
  const LOOP_VIEWS = [
    { id: "me", label: "On you", state: "open", count: "waiting_on_me", empty: "Nobody is waiting for you." },
    { id: "them", label: "On others", state: "open", count: "waiting_on_them", empty: "You're not waiting for anyone." },
    { id: "snoozed", label: "Put off", state: "snoozed", count: "snoozed", empty: "Nothing put off." },
    { id: "done", label: "Done", state: "done", count: "done", empty: "Nothing done yet." },
    { id: "dismissed", label: "Not followed", state: "dismissed", count: "dismissed", empty: "Nothing here." },
  ];
  const CLOSED_BY = { you: "Closed by you", reply: "You replied", call: "You spoke", expired: "Expired" };

  /** "15 min ago", "3 h ago", "2 days ago". */
  function ago(iso, nowMs) {
    const p = parts(iso);
    if (!p) return "";
    const at = Date.UTC(p.y, p.mo - 1, p.d, p.h, p.mi) - p.off * 60000;
    const m = Math.max(0, Math.round((nowMs - at) / 60000));
    if (m < 60) return `${m} min ago`;
    const h = Math.round(m / 60);
    return h < 48 ? `${h} h ago` : `${Math.round(h / 24)} days ago`;
  }

  /** What an open thing is: a "message" to answer, a "missed" call, or a "promise" one of the two made. */
  function loopKind(l) {
    if (l.source === "missed_call") return "missed";
    return l.direction === "waiting_on_me" && l.source !== "call" && l.detail ? "message" : "promise";
  }

  /** `loops` of one open view by person, in the order they came; the person of `focus` first, and that thing first of
   *  theirs: [{key, name, person_id, phone, chat (their WhatsApp link), loops}]. */
  function loopPeople(loops, view, focus) {
    const mine = (loops || []).filter((l) => (l.direction === "waiting_on_me") === (view === "me"));
    const people = new Map();
    for (const l of [...mine.filter((x) => x.id === focus), ...mine.filter((x) => x.id !== focus)]) {
      const key = l.person_id || String(l.who || "").trim().toLowerCase() || l.id;
      const p = people.get(key) || { key, name: l.who || l.app || l.title, person_id: null, phone: "", chat: "", loops: [] };
      p.loops.push(l);
      p.person_id = p.person_id || l.person_id || null;
      p.phone = p.phone || l.phone || "";
      if (!p.chat && l.app === "WhatsApp" && l.phone) p.chat = `https://wa.me/${l.phone.replace(/\D/g, "")}`;
      people.set(key, p);
    }
    return [...people.values()];
  }

  /** Where one thing came from and when: "WhatsApp · 3 h ago", "2 missed calls · 3 h ago", "From your call · 2 days ago · due today". */
  function loopFrom(l, nowMs) {
    const from = l.source === "missed_call" ? (l.count > 1 ? `${l.count} missed calls` : "Missed call") : l.source === "call" ? "From your call" : l.app;
    return [from, ago(l.opened_at, nowMs), l.deadline ? `due ${dateLabel(l.deadline, nowMs)}` : ""].filter(Boolean).join(" · ");
  }

  /** A closed loop's supporting line: who · app · calls · age · due · back when · how it closed. */
  function loopLine(l, nowMs) {
    const bits = [];
    if (l.who && !String(l.title || "").includes(l.who)) bits.push(l.who);
    if (l.app) bits.push(l.app);
    if (l.count > 1) bits.push(`${l.count} calls`);
    bits.push(ago(l.opened_at, nowMs));
    if (l.deadline) bits.push(`due ${dateLabel(l.deadline, nowMs)}`);
    if (l.state === "snoozed" && l.snoozed_until) bits.push(`back ${whenLabel(l.snoozed_until, nowMs)}`);
    if ((l.state === "done" || l.state === "dismissed") && l.closed_by) bits.push(CLOSED_BY[l.closed_by] || l.closed_by);
    return bits.filter(Boolean).join(" · ");
  }

  /** Messages' line about who waits: "2 on you · 1 on others", or "Nobody is waiting". */
  function loopKicker(counts) {
    const c = counts || {};
    const bits = [];
    if (c.waiting_on_me) bits.push(`${c.waiting_on_me} on you`);
    if (c.waiting_on_them) bits.push(`${c.waiting_on_them} on others`);
    return bits.join(" · ") || "Nobody is waiting";
  }

  /** The conversation's earlier messages: those the notification itself doesn't say (the server cuts long ones with "…"). */
  function earlier(n, chat) {
    const own = String(n.text || "");
    const out = [...(chat || [])];
    while (out.length && own.includes(out[out.length - 1].text.replace(/[…\s]+$/, ""))) out.pop();
    return out;
  }

  /** What the reply field shows. `r`: {draft (the server's block), typed (undefined: untouched), picked, writing, failed}. */
  function replyView(r) {
    const options = ((r.draft && r.draft.options) || []).filter((o) => o && o.text);
    const own = options[r.picked || 0] ? options[r.picked || 0].text : "";
    const text = r.typed === undefined ? own : r.typed;
    return { text, options: options.length > 1 ? options : [], more: r.writing ? "Dana is writing a reply…" : options.length ? "Write another" : "Suggest a reply" };
  }

  globalThis.DanaInboxCore = {
    VIEWS, viewId, hue, nameHue, initials, appName, rowText, parts, timeLabel, whenLabel, dateLabel,
    sections, byApp, order, kicker, LOOP_VIEWS, ago, loopKind, loopPeople, loopFrom, loopLine, loopKicker,
    earlier, replyView,
  };
})();
