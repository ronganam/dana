/* The About you page's pure part (globalThis.DanaAboutCore): the words the page shows from GET /api/about,
 * GET /api/shortcuts and GET /api/about/conversations. No DOM; tested by addons/about/tests/test_web_about.mjs.
 */
(() => {
  "use strict";
  const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const KEEP_LABELS = { forever: "Forever", 365: "1 year", 90: "90 days", 30: "30 days" };
  // What the user wrote or changed themselves carries no line: only what Dana learned says where from.
  const OWN = new Set(["owner", "edited", "imported"]);

  function toDate(v) {
    if (v === null || v === undefined || v === "") return null;
    const d = typeof v === "number" ? new Date(v * 1000) : new Date(v);
    return isNaN(d) ? null : d;
  }

  /** "3 Dec" (with the year when not this one); "" for none. */
  function shortDay(v, now = new Date()) {
    const d = toDate(v);
    if (!d) return "";
    return `${d.getDate()} ${MONTHS[d.getMonth()]}${d.getFullYear() === now.getFullYear() ? "" : " " + d.getFullYear()}`;
  }

  /** A fact's supporting line: where Dana learned it and when; "" for one the user added or edited. */
  function factLine(f, now = new Date()) {
    if (!f || OWN.has(f.source_kind)) return "";
    const when = shortDay(f.learned_at, now);
    const from = f.source_kind === "told" ? "Saved when you asked" : f.source ? (/^learned /i.test(f.source) ? f.source : `Learned from ${f.source}`) : "Learned";
    return [from.charAt(0).toUpperCase() + from.slice(1), when].filter(Boolean).join(" · ");
  }

  /** Whether an edited text should be saved: trimmed, not empty, changed. */
  function changedText(before, after) {
    const t = String(after || "").replace(/\s+/g, " ").trim();
    return t && t !== String(before || "").trim() ? t : "";
  }

  /** A learned phrase's line: what it does · how often it ran, or how far it is from being learned. */
  function phraseLine(sc) {
    const parts = [];
    if (sc.does) parts.push(sc.does);
    if (sc.active) parts.push(sc.times_used ? `ran ${sc.times_used} time${sc.times_used === 1 ? "" : "s"}` : "learned, not used yet");
    else parts.push(`learning: seen ${sc.seen || 0} of ${sc.learn_after || 3}`);
    return parts.join(" · ");
  }

  /** The space line ("Using 1,240 of 4,000 characters") and the share used, 0–1. */
  function usage(used, max) {
    const u = Number(used) || 0, m = Number(max) || 0;
    return { text: `Using ${u.toLocaleString("en-US")} of ${m.toLocaleString("en-US")} characters`, share: m ? Math.min(1, u / m) : 0 };
  }

  const pad = (n) => String(n).padStart(2, "0");
  const clock = (d) => `${pad(d.getHours())}:${pad(d.getMinutes())}`;

  /** A past conversation's title: "Thu 3 Dec, 09:10–09:42" (the year when not this one). */
  function convTitle(c, now = new Date()) {
    const a = toDate(c.started_at), b = toDate(c.ended_at);
    if (!a) return "Conversation";
    const day = `${DAYS[a.getDay()]} ${a.getDate()} ${MONTHS[a.getMonth()]}${a.getFullYear() === now.getFullYear() ? "" : " " + a.getFullYear()}`;
    return `${day}, ${clock(a)}${b ? "–" + clock(b) : ""}`;
  }

  /** A past conversation's line: the matching words for a search hit, else the summary, else a count. */
  function convLine(c) {
    const text = c.match === "message" ? c.snippet : c.summary || (c.match ? c.snippet : "");
    return text || `${c.messages} message${c.messages === 1 ? "" : "s"} · summary coming`;
  }

  /** The keep choices to offer (the current one too, if the server's list lacks it) with their labels. */
  function keepOptions(choices, keepDays) {
    const keep = keepDays ? String(keepDays) : "forever";
    const list = (choices && choices.length ? choices : ["forever"]).map(String);
    const all = list.includes(keep) ? list : [...list, keep];
    return { keep, options: all.map((k) => ({ value: k, label: KEEP_LABELS[k] || `${k} days` })) };
  }

  globalThis.DanaAboutCore = { factLine, changedText, phraseLine, usage, convTitle, convLine, keepOptions, shortDay };
})();
