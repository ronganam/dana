/* The People page's pure part (globalThis.DanaPeopleCore): what the page says from GET /api/people and
 * GET /api/people/{id}. No DOM; tested by addons/people/tests/test_web_people.mjs.
 */
(() => {
  "use strict";
  // People's initials on a hashed named hue (docs/design.md: a kind the user can learn). Household and Calls hash
  // the same way, so one person has one colour everywhere.
  const HUES = ["amber", "sage", "teal", "sky", "plum", "rose"];
  const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  /** The sorts the list offers (one select). A choice saved before ("pinned") reads as "recent": Pinned is a section. */
  const SORTS = [
    { id: "recent", label: "Recent" },
    { id: "drifting", label: "Drifting" },
    { id: "name", label: "A–Z" },
  ];

  /** A steady hue for a name (FNV-1a over its code points: an even spread over the six). */
  function hue(name) {
    let h = 2166136261;
    for (const c of String(name || "")) { h ^= c.codePointAt(0); h = Math.imul(h, 16777619) >>> 0; }
    return HUES[h % HUES.length];
  }

  function sortOf(saved) {
    return SORTS.some((s) => s.id === saved) ? saved : "recent";
  }

  /** How often they usually talk, in words ("usually daily", "usually weekly", "usually every 10 days"); "" unknown. */
  function cadence(days) {
    const d = Number(days);
    if (!d || !isFinite(d) || d <= 0) return "";
    if (d <= 1.5) return "usually daily";
    if (d >= 5 && d <= 9) return "usually weekly";
    if (d >= 12 && d <= 17) return "usually every two weeks";
    if (d >= 25 && d <= 35) return "usually monthly";
    return `usually every ${Math.round(d)} days`;
  }

  /** A birthday soon, in words ("Birthday today", "Birthday tomorrow", "Birthday in 5 days"); "" none or far. */
  function birthdayWords(inDays, within = 14) {
    if (inDays === null || inDays === undefined || inDays > within) return "";
    if (inDays === 0) return "Birthday today";
    if (inDays === 1) return "Birthday tomorrow";
    return `Birthday in ${inDays} days`;
  }

  /** Whether a person needs the user: drifting, or a birthday within three days (the only warm rows). */
  function needsYou(p) {
    const st = (p && p.stats) || {};
    return Boolean(st.drifting) || (p && p.birthday_in_days !== null && p.birthday_in_days !== undefined && p.birthday_in_days <= 3);
  }

  /** A list row's one supporting line: relation · last in touch (· why it needs you). */
  function rowLine(p) {
    const st = p.stats || {};
    const parts = [];
    if (p.relation) parts.push(p.relation);
    parts.push(st.last_contact_ago ? `${st.last_contact_kind === "call" ? "spoke" : "messaged"} ${st.last_contact_ago}` : "no contact yet");
    if (st.drifting && st.days_since) parts.push(`${st.days_since} days, ${cadence(st.typical_gap_days) || "drifting"}`);
    else {
      const b = birthdayWords(p.birthday_in_days, 3);
      if (b) parts.push(b.toLowerCase());
    }
    return parts;
  }

  /** The person page's one sentence instead of a stat wall ("Last in touch 3 days ago · usually weekly · 4 calls"). */
  function contactSentence(p) {
    const st = p.stats || {};
    const parts = [st.last_contact_ago ? `Last in touch ${st.last_contact_ago}` : "No calls or messages yet"];
    const c = cadence(st.typical_gap_days);
    if (c) parts.push(c);
    const counts = [];
    if (st.calls) counts.push(`${st.calls} call${st.calls === 1 ? "" : "s"}`);
    if (st.messages) counts.push(`${st.messages} message${st.messages === 1 ? "" : "s"} this month`);
    if (counts.length) parts.push(counts.join(", "));
    return parts.join(" · ");
  }

  /** The warm line under it, when they need the user ("It's been 40 days; you usually talk every 14"); "" none. */
  function nudge(p) {
    const st = p.stats || {};
    if (st.drifting && st.days_since) {
      return st.typical_gap_days ? `It's been ${st.days_since} days; you usually talk every ${Math.round(st.typical_gap_days)}.`
        : `It's been ${st.days_since} days.`;
    }
    return birthdayWords(p.birthday_in_days, 3);
  }

  /** The list's sections: Pinned first (not when sorted by drifting), then the rest under the sort's name. */
  function sections(people, sort) {
    const list = people || [];
    if (sort === "drifting") return list.length ? [{ id: "drifting", title: "Drifting", people: list }] : [];
    const pinned = list.filter((p) => p.pinned);
    const rest = list.filter((p) => !p.pinned);
    const out = [];
    if (pinned.length) out.push({ id: "pinned", title: "Pinned", people: pinned });
    if (rest.length) out.push({ id: "rest", title: pinned.length ? (sort === "name" ? "Everyone else, A–Z" : "Everyone else") : (sort === "name" ? "A–Z" : "Recent"), people: rest });
    return out;
  }

  function dayKey(d) { return `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`; }

  /** A day's title: "Today", "Yesterday", "Thu 3 Dec" (and the year when not this one). */
  function dayLabel(iso, now = new Date()) {
    const d = new Date(iso);
    if (isNaN(d)) return "";
    if (dayKey(d) === dayKey(now)) return "Today";
    const y = new Date(now); y.setDate(now.getDate() - 1);
    if (dayKey(d) === dayKey(y)) return "Yesterday";
    return `${DAYS[d.getDay()]} ${d.getDate()} ${MONTHS[d.getMonth()]}${d.getFullYear() === now.getFullYear() ? "" : " " + d.getFullYear()}`;
  }

  /** The timeline by day, newest first as the server sends it: [{day, items}]. */
  function timelineDays(items, now = new Date()) {
    const out = [];
    for (const e of items || []) {
      const day = dayLabel(e.at, now);
      if (!out.length || out[out.length - 1].day !== day) out.push({ day, items: [] });
      out[out.length - 1].items.push(e);
    }
    return out;
  }

  /** A phone number for links: digits only ("" none). tel: takes "+<digits>", WhatsApp's wa.me the digits. */
  function phoneDigits(p) {
    const first = ((p && p.phones) || [])[0];
    return first ? String(first).replace(/\D/g, "") : "";
  }

  /** The leading icon of a timeline entry (a lucide name). */
  function eventIcon(e) {
    if (e.type !== "call") return "message-circle";
    return e.direction === "outgoing" ? "phone-outgoing" : e.direction === "missed" ? "phone-missed" : "phone-incoming";
  }

  globalThis.DanaPeopleCore = { SORTS, hue, sortOf, cadence, birthdayWords, needsYou, rowLine, contactSentence, nudge, sections,
    dayLabel, timelineDays, phoneDigits, eventIcon };
})();
