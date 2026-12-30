/* The Calls page's pure part (globalThis.DanaCallsCore): what the page shows from GET /api/calls and
 * GET /api/calls/{id}. No DOM; tested by addons/phone/tests/test_web_calls.mjs.
 */
(() => {
  "use strict";
  // The named hues for people's initials (docs/design.md: hashed, a kind the user can learn).
  const HUES = ["amber", "sage", "teal", "sky", "plum", "rose"];   // the order People and Household hash into
  const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

  /** The other side of a call: the receiver when the caller is "Me", else the caller ("Unknown" for none). */
  function contactOf(call) {
    return call.caller === "Me" ? (call.receiver || "Unknown") : (call.caller || "Unknown");
  }

  /** A steady hue name for a name (the same name, the same hue): the avatar is var(--<hue>-tint) / -text. */
  function avatarColor(name) {
    let h = 2166136261;   // FNV-1a, as People and Household
    for (const c of String(name || "")) { h ^= c.codePointAt(0); h = Math.imul(h, 16777619) >>> 0; }
    return HUES[h % HUES.length];
  }

  /** Up to two initials of a name ("Dr. Morgan Hale" → "MH", "Gal" → "G", a number → "#"). */
  function initials(name) {
    const words = String(name || "").replace(/^(dr|mr|mrs|ms)\.?\s+/i, "").split(/\s+/).filter((w) => /\p{L}/u.test(w));
    if (!words.length) return "#";
    const first = (w) => Array.from(w)[0].toUpperCase();
    return words.length === 1 ? first(words[0]) : first(words[0]) + first(words[words.length - 1]);
  }

  /** The calls whose caller, receiver, title or summary contain `q` (any case); all of them for none. */
  function filterCalls(calls, q) {
    const query = String(q || "").toLowerCase().trim();
    if (!query) return [...(calls || [])];
    return (calls || []).filter((c) => [c.caller, c.receiver, c.title, c.summary].some((v) => (v || "").toLowerCase().includes(query)));
  }

  /** Seconds as m:ss ("0:00" for none). */
  function duration(sec) {
    if (!sec || isNaN(sec)) return "0:00";
    const m = Math.floor(sec / 60);
    const s = Math.floor(sec % 60);
    return `${m}:${s < 10 ? "0" : ""}${s}`;
  }

  /** Seconds in words for a meta line ("45 s", "1 min", "12 min"; "" for none). */
  function lengthWords(sec) {
    if (!sec || isNaN(sec)) return "";
    return sec < 60 ? `${Math.round(sec)} s` : `${Math.round(sec / 60)} min`;
  }

  /** Whether text is mostly right-to-left (Hebrew / Arabic letters in it). */
  const isRtl = (text) => /[֐-׿؀-ۿיִ-﷿ﹰ-﻿]/.test(String(text || ""));

  const parse = (iso) => { const d = new Date(iso || ""); return isNaN(d.getTime()) ? null : d; };
  const dayStart = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const pad = (n) => (n < 10 ? "0" : "") + n;

  /** A day's section title: "Today", "Yesterday", "Thu 3 Dec" (with the year when it is not this year's). */
  function dayLabel(iso, now = new Date()) {
    const d = parse(iso);
    if (!d) return "Earlier";
    const diff = Math.round((dayStart(now) - dayStart(d)) / 86400000);
    if (diff === 0) return "Today";
    if (diff === 1) return "Yesterday";
    const base = `${DAYS[d.getDay()]} ${d.getDate()} ${MONTHS[d.getMonth()]}`;
    return d.getFullYear() === now.getFullYear() ? base : `${base} ${d.getFullYear()}`;
  }

  /** The time of day, 24 h ("13:25"; "" for none). */
  function timeOf(iso) {
    const d = parse(iso);
    return d ? `${pad(d.getHours())}:${pad(d.getMinutes())}` : "";
  }

  /** Calls (newest first as the server sends them) in day sections: [{label, calls}], in order. */
  function groupByDay(calls, now = new Date()) {
    const out = [];
    for (const c of calls || []) {
      const label = dayLabel(c.call_timestamp, now);
      const last = out[out.length - 1];
      if (last && last.label === label) last.calls.push(c);
      else out.push({ label, calls: [c] });
    }
    return out;
  }

  /** A row's one supporting line: {text, tone} — still working, failed (tone "error"), else the gist. */
  function gist(call) {
    if (call.status === "processing") return { text: "Transcribing…", tone: "" };
    if (call.status === "failed") return { text: `Couldn't analyse: ${call.error || "unknown error"}`, tone: "error" };
    return { text: call.title || call.summary || "Phone call", tone: "" };
  }

  /** The meta line under the call's title: "Incoming · Thu 3 Dec, 13:25 · 2 min". */
  function metaLine(call, now = new Date()) {
    const dir = { incoming: "Incoming", outgoing: "Outgoing", missed: "Missed" }[call.direction] || "";
    const day = dayLabel(call.call_timestamp, now);
    const when = [day === "Earlier" ? "" : day, timeOf(call.call_timestamp)].filter(Boolean).join(", ");
    return [dir, when, lengthWords(call.duration_seconds)].filter(Boolean).join(" · ");
  }

  /** The call's turns (GET /api/calls/{id} `turns`) as a chat: [{side, name, hue, text}]. `side`: "me" at the end,
   * "them" at the start, "note" for words nobody is named for. `hue`: a voice beside the two of the call. `name` is shown
   * when the header does not already say who is on the other side: with a third voice, or none that is the contact. */
  function chatOf(turns) {
    const list = (turns || []).filter((t) => t && t.text);
    const plain = list.some((t) => t.who === "contact") && !list.some((t) => t.who === "other");
    return list.map((t) => ({
      side: t.who === "me" ? "me" : t.who ? "them" : "note",
      name: t.who && t.who !== "me" && !plain ? t.name : "",
      speaker: t.who === "me" ? "You" : t.name || "",
      hue: t.who === "other" ? avatarColor(t.name) : "",
      text: t.text,
    }));
  }

  /** Whether the transcript is a conversation (a voice has a name) or only words. */
  const isChat = (turns) => (turns || []).some((t) => t && t.who);

  /** The call's facts as sentences: `{kind, text}` (or plain text from older calls), without one that repeats the summary. */
  function factTexts(facts, summary) {
    return (Array.isArray(facts) ? facts : []).map((f) => String((f && typeof f === "object" ? f.text : f) || "").trim())
      .filter((t) => t && t !== summary);
  }

  /** A suggestion as a row: {title, sub, icon, state} (state pending / accepted / dismissed). */
  function suggestionRow(s) {
    const p = s.payload || {};
    const kind = { task: "Reminder", event: "Event", alert: "Alert" }[s.kind] || "Suggestion";
    const bits = [kind];
    if (p.due_date) bits.push(`due ${p.due_date}`);
    if (p.start) bits.push(String(p.start).replace("T", " ").slice(0, 16));
    if (s.status === "accepted") bits.push("added");
    if (s.status === "dismissed") bits.push(s.result_ref === "expired" ? "expired" : "dismissed");
    return {
      title: p.title || p.summary || p.text || "Suggestion",
      sub: bits.join(" · "),
      icon: s.kind === "event" ? "calendar" : s.kind === "alert" ? "shield-alert" : "list-checks",
      state: s.status || "pending",
      action: p.action_label || (s.kind === "event" ? "Add to calendar" : s.kind === "task" ? "Add reminder" : "Apply"),
    };
  }

  globalThis.DanaCallsCore = {
    contactOf, avatarColor, initials, filterCalls, duration, lengthWords, isRtl,
    dayLabel, timeOf, groupByDay, gist, metaLine, chatOf, isChat, factTexts, suggestionRow,
  };
})();
