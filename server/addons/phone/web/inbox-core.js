/* Messages', its Board's and the Loops page's pure part (globalThis.DanaInboxCore): what the rows say and how
 * they are grouped, from GET /api/notifications, /api/suggestions and /api/loops. No DOM; tested by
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
   *  Worth knowing (what else needs them, and what Dana suggests: `suggestions`), Everything else (the rest, without what Dana
   *  suggests clearing), each only when it holds something; plus `clear`: how many Dana suggests clearing (a row that
   *  opens that view). */
  function sections(items, suggestions, nowMs = Date.now()) {
    const list = Array.isArray(items) ? items : [];
    const needs = list.filter((n) => n.bucket === "needs_you");
    const people = needs.filter((n) => waits(n, nowMs));
    const notices = needs.filter((n) => !waits(n, nowMs));
    const rest = list.filter((n) => n.bucket !== "needs_you" && n.bucket !== "dismiss");
    const sugg = Array.isArray(suggestions) ? suggestions : [];
    const out = [];
    if (people.length) out.push({ key: "needs", title: "Waiting for you", items: people });
    if (notices.length || sugg.length) out.push({ key: "know", title: "Worth knowing", items: notices, suggestions: sugg });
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

  /** The header's supporting line: "2 waiting for you · 2 suggestions · 6 in all" (zero parts left out). `waiting`:
   *  how many the "Waiting for you" group holds, so the line and the group never disagree. */
  function kicker(counts, suggestions, waiting) {
    const c = counts || {};
    const bits = [];
    if (waiting) bits.push(`${waiting} waiting for you`);
    const s = Number(suggestions != null ? suggestions : c.pending_suggestions) || 0;
    if (s) bits.push(`${s} suggestion${s === 1 ? "" : "s"}`);
    if (c.active) bits.push(`${c.active} in all`);
    return bits.join(" · ") || "Nothing waiting";
  }

  /** A suggestion's row: {title, line, action}: what it would add, from where and when. */
  function suggText(s, nowMs) {
    const p = (s && s.payload) || {};
    const t = p.triggers || {};
    const kind = s && s.kind;
    // task_update: a new detail for a reminder already on the list (addons/phone/known.py); other add-ons'
    // kinds carry their button's words in payload.action_label.
    const own = ["task", "event", "alert", "task_update"].includes(kind);
    const bits = [kind === "event" ? "Event" : kind === "task_update" ? `Already on your list: ${p.task_title || "a reminder"}`
      : own ? "Reminder" : "Suggestion"];
    if (s && s.notification) {
      const who = s.notification.sender || s.notification.title;
      bits.push(`from ${[s.notification.app_name, who].filter(Boolean).join(" · ")}`);
    } else if (s && s.call) bits.push(`from a call with ${s.call.contact || "someone"}`);
    if (p.start) bits.push(whenLabel(p.start, nowMs));
    if (t.time) bits.push(whenLabel(t.time, nowMs));
    else if (p.due_date) bits.push(`due ${dateLabel(p.due_date, nowMs)}`);
    if (t.wake) bits.push("on waking");
    if (t.location) bits.push(`${t.location.event === "leave" ? "leaving" : "arriving"} ${t.location.location}`);
    if (t.car) bits.push(t.car === "leave" ? "leaving the car" : "in the car");
    if (t.train) bits.push(t.train === "leave" ? "getting off the train" : "on the train");
    return { title: p.title || "Untitled", line: bits.filter(Boolean).join(" · "),
             action: kind === "event" ? "Add to calendar" : kind === "task_update" ? "Add to the reminder"
               : own ? "Add reminder" : (p.action_label || "Apply") };
  }

  // ---------- Loops ----------

  const LOOP_VIEWS = [
    { id: "open", label: "Open", state: "open" },
    { id: "snoozed", label: "Snoozed", state: "snoozed", count: "snoozed" },
    { id: "done", label: "Done", state: "done", count: "done" },
    { id: "dismissed", label: "Dismissed", state: "dismissed", count: "dismissed" },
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

  /** The open view's sections: Waiting on you, then Waiting on them (each only when it holds something);
   *  the closed views one section. */
  function loopSections(loops, view) {
    const list = Array.isArray(loops) ? loops : [];
    if (view && view !== "open") {
      const v = LOOP_VIEWS.find((x) => x.id === view);
      return list.length ? [{ key: view, title: v ? v.label : view, loops: list }] : [];
    }
    const me = list.filter((l) => l.direction === "waiting_on_me");
    const them = list.filter((l) => l.direction !== "waiting_on_me");
    const out = [];
    if (me.length) out.push({ key: "me", title: "Waiting on you", loops: me });
    if (them.length) out.push({ key: "them", title: "Waiting on them", loops: them });
    return out;
  }

  /** A loop's supporting line: who · app · calls · age · due · back when · how it closed · "<why> — done?". */
  function loopLine(l, nowMs) {
    const bits = [];
    if (l.who && !String(l.title || "").includes(l.who)) bits.push(l.who);
    if (l.app) bits.push(l.app);
    if (l.count > 1) bits.push(`${l.count} calls`);
    bits.push(ago(l.opened_at, nowMs));
    if (l.deadline) bits.push(`due ${dateLabel(l.deadline, nowMs)}`);
    if (l.state === "snoozed" && l.snoozed_until) bits.push(`back ${whenLabel(l.snoozed_until, nowMs)}`);
    if ((l.state === "done" || l.state === "dismissed") && l.closed_by) bits.push(CLOSED_BY[l.closed_by] || l.closed_by);
    if (l.proposal) bits.push(`${l.proposal} — done?`);
    return bits.filter(Boolean).join(" · ");
  }

  /** The Loops page's supporting line: "2 waiting on you · 1 on others", or "Nothing open". */
  function loopKicker(counts) {
    const c = counts || {};
    const bits = [];
    if (c.waiting_on_me) bits.push(`${c.waiting_on_me} waiting on you`);
    if (c.waiting_on_them) bits.push(`${c.waiting_on_them} on others`);
    return bits.join(" · ") || "Nothing open";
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
    sections, byApp, order, kicker, suggText, LOOP_VIEWS, ago, loopSections, loopLine, loopKicker,
    earlier, replyView,
  };
})();
