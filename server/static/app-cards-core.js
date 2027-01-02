/* The web app — the cards Now and the conversation share (static/app.js says how the app's scripts fit
 * together): the approval card, the step line's words, the receipt under a reply and the conversation's
 * suggestions. Sets globalThis.DanaCards; no DOM here but one click handler, tested by tests/test_web_cards.mjs.
 *
 * docs/design.md, "Components": an approval is one object on every surface (the question naming the target,
 * one line why it asks, the exact words on a raised warm surface, label · value facts, the filled outcome verb
 * and the text no); a step reads in the present while it runs ("Checking the calendar…"), in the past when done
 * ("Checked the calendar"), and "Couldn't …: <the server's sentence>" when it failed — never a success verb on a
 * failure.
 * A long card (approvalLong) shows its words collapsed, with "Read it all" in the place of its yes button until they
 * were opened (never a yes that does nothing): the one document click handler at the end opens it, and remembers the card's id so a redraw keeps
 * it open.
 */
(() => {
  "use strict";

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  // ── The approval card ────────────────────────────────────────────────

  /** What kind of thing a waiting call does, from its tool name: "send" | "delete" | "other". */
  function approvalKind(toolName) {
    const name = String(toolName || "").toLowerCase();
    const first = name.split("_")[0];
    if (first === "send" || first === "reply" || first === "forward" || name.includes("message")) return "send";
    if (first === "delete" || first === "remove" || first === "forget" || first === "trash") return "delete";
    return "other";
  }

  /** The one line under the question: why it asks (the server's reason first, else what waits on the answer). */
  function approvalWhy(kind, reason) {
    if (reason === "device_screen") return "Asking because the screen was shared.";
    if (reason === "untrusted_result" || reason === "untrusted_context") return "Asking because this chat holds text others wrote.";
    if (kind === "send") return "Nothing goes out until you say so.";
    if (kind === "delete") return "Nothing is deleted until you say so.";
    return "Nothing happens until you say so.";
  }

  /** "Label: value" lines or [label, value] pairs → [[label, value]]. */
  function factPairs(facts) {
    const out = [];
    for (const f of Array.isArray(facts) ? facts : []) {
      if (Array.isArray(f) && f.length >= 2) out.push([String(f[0] ?? ""), String(f[1] ?? "")]);
      else if (f && typeof f === "object" && "label" in f) out.push([String(f.label ?? ""), String(f.value ?? "")]);
      else if (typeof f === "string") {
        const i = f.indexOf(": ");
        out.push(i > 0 ? [f.slice(0, i), f.slice(i + 2)] : ["", f]);
      }
    }
    return out.filter(([k, v]) => k || v);
  }

  /** A sentence ends with its mark ("Send a WhatsApp message to Gal" → "…to Gal?"). */
  const asQuestion = (s) => {
    const t = String(s || "").trim();
    if (!t) return "";
    if (/[?!]$/.test(t)) return t;
    return t.endsWith(".") ? `${t.slice(0, -1)}?` : `${t}?`;
  };

  /** The card's view: {kind, question, why, bodyLabel, body, facts, yes, no, asked} from the server's `card`
   *  (docs/agent-actions.md, "The approval card"), the tool's name and arguments (older servers sent no card),
   *  the reason it asks and the user's own request (`asked`). */
  function approvalView(o) {
    const opt = o || {};
    const card = opt.card && typeof opt.card === "object" ? opt.card : null;
    // The kind from the tool's name, else from the card's yes word (Now's card carries no tool name).
    const yesWord = String((card && card.yes) || "").toLowerCase();
    const kind = opt.toolName ? approvalKind(opt.toolName)
      : /^(send|forward|reply)/.test(yesWord) ? "send" : /^(delete|remove|trash)/.test(yesWord) ? "delete" : "other";
    const question = card && (card.question || card.title)
      ? asQuestion(card.question || card.title)
      : asQuestion(String(opt.toolName || "Do this").replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase()));
    let body = card && card.body ? String(card.body) : "";
    if (!card && opt.args && typeof opt.args === "object") {
      for (const k of ["text", "message", "body", "content", "reply", "caption"]) {
        if (typeof opt.args[k] === "string" && opt.args[k].trim()) { body = opt.args[k]; break; }
      }
    }
    const defaults = kind === "send" ? ["Send", "Don't send"] : kind === "delete" ? ["Delete", "Keep it"] : ["Approve", "Deny"];
    return {
      kind,
      question,
      why: approvalWhy(kind, opt.reason),
      bodyLabel: card && card.body_label ? String(card.body_label) : "",
      body,
      facts: factPairs(card ? card.facts : opt.facts),
      yes: (card && card.yes) || opt.yes || defaults[0],
      no: (card && card.no) || opt.no || defaults[1],
      asked: String(opt.asked || "").trim(),
    };
  }

  const KIND_ICONS = { send: "send", delete: "trash-2", other: "shield-check" };

  // A card whose words and facts run past this many characters or lines shows them collapsed.
  const LONG_CHARS = 700;
  const LONG_LINES = 12;
  const readCards = new Set();

  /** Whether a card's words and facts are too long to show whole before the buttons. */
  function approvalLong(view) {
    const v = view || {};
    const text = [String(v.body || ""), ...(v.facts || []).map(([k, val]) => `${k} ${val}`)].join("\n");
    return text.length > LONG_CHARS || text.split("\n").length > LONG_LINES;
  }

  /** The card's HTML (classes `.dn-approval*`, styles.css §3d). `opts`: {id (the element's id), busy (the
   *  buttons wait), error (a failed answer, shown in the error colour), extra (HTML after the buttons: a quiet
   *  link), noYes (it cannot be approved now: no yes button at all, never a dead one)}. The yes button carries
   *  data-approve="yes", the no data-approve="no". A long card (approvalLong)
   *  shows its words collapsed with "Read it all" as its filled button; the yes takes its place once they are open. */
  function approvalHtml(view, opts) {
    const v = view || approvalView({});
    const o = opts || {};
    const id = o.id ? esc(o.id) : "";
    const facts = v.facts.length
      ? `<dl class="dn-approval-facts">${v.facts.map(([k, val]) => `<dt>${esc(k)}</dt><dd>${String(val).split(" · ").map((part) => `<bdi>${esc(part)}</bdi>`).join(" · ")}</dd>`).join("")}</dl>` : "";
    const words = (v.body ? `<div class="dn-approval-quote-wrap">${v.bodyLabel ? `<span class="dn-approval-label">${esc(v.bodyLabel)}</span>` : ""}`
        + `<blockquote class="dn-approval-quote" dir="auto">${esc(v.body)}</blockquote></div>` : "")
      + facts;
    const unread = approvalLong(v) && !(o.id && readCards.has(String(o.id)));
    const shown = !approvalLong(v) ? words
      : `<div class="dn-approval-long" tabindex="-1"${unread ? " data-collapsed" : ""}${id ? ` id="${id}-words"` : ""}>${words}</div>`;
    // A card that cannot be approved now can still be read whole.
    const more = unread ? `<button type="button" class="${o.noYes ? "btn-text" : "btn-primary"}" data-approval-more${id ? ` aria-controls="${id}-words"` : ""} aria-expanded="false">Read it all</button>` : "";
    return `<article class="dn-approval" role="group"${id ? ` id="${id}" aria-labelledby="${id}-q"` : ""}>`
      + `<span class="dn-approval-icon" aria-hidden="true"><i data-lucide="${KIND_ICONS[v.kind] || "shield-check"}"></i></span>`
      + `<div class="dn-approval-body"><h3 class="dn-approval-q"${id ? ` id="${id}-q"` : ""} dir="auto">${esc(v.question)}</h3>`
      + `<p class="dn-approval-why">${esc(v.why)}</p></div>`
      + shown
      + (v.asked ? `<p class="dn-approval-asked">You asked: <bdi>${esc(v.asked)}</bdi></p>` : "")
      + (o.error ? `<p class="dn-approval-err" role="alert">${esc(o.error)}</p>` : "")
      + `<div class="dn-approval-acts">`
      + more
      + (o.noYes ? "" : `<button type="button" class="btn-primary" data-approve="yes"${o.busy || unread ? " disabled" : ""}${unread ? " data-unread hidden" : ""}>${esc(v.yes)}</button>`)
      + `<button type="button" class="btn-text" data-approve="no"${o.busy ? " disabled" : ""}>${esc(v.no)}</button>`
      + (o.extra || "")
      + `</div></article>`;
  }

  /** "Read it all" on a long card: opens its words, puts the yes in its place and remembers the card. */
  function openLongCard(button) {
    const card = button.closest(".dn-approval");
    if (!card) return;
    if (card.id) readCards.add(card.id);
    card.querySelector(".dn-approval-long")?.removeAttribute("data-collapsed");
    const yes = card.querySelector("[data-approve=\"yes\"][data-unread]");
    if (yes) {
      yes.removeAttribute("data-unread");
      yes.hidden = false;
      setTimeout(() => { yes.disabled = false; }, 500);  // the second click of a double click is not a yes
    }
    button.remove();
    card.querySelector(".dn-approval-long")?.focus?.();
  }

  if (typeof document !== "undefined" && document.addEventListener) {
    document.addEventListener("click", (e) => {
      const more = e.target && e.target.closest ? e.target.closest("[data-approval-more]") : null;
      if (more) openLongCard(more);
    });
  }

  // ── The step line ─────────────────────────────────────────────────────

  // A tool name's first word → [present participle, past, base].
  const VERBS = {
    get: ["Reading", "Read", "read"], list: ["Reading", "Read", "read"], read: ["Reading", "Read", "read"],
    search: ["Searching", "Searched", "search"], find: ["Finding", "Found", "find"], lookup: ["Looking up", "Looked up", "look up"],
    check: ["Checking", "Checked", "check"], recall: ["Recalling", "Recalled", "recall"],
    add: ["Adding", "Added", "add"], create: ["Creating", "Created", "create"], save: ["Saving", "Saved", "save"],
    update: ["Changing", "Changed", "change"], edit: ["Changing", "Changed", "change"], change: ["Changing", "Changed", "change"],
    set: ["Setting", "Set", "set"], delete: ["Deleting", "Deleted", "delete"], remove: ["Removing", "Removed", "remove"],
    forget: ["Forgetting", "Forgot", "forget"], trash: ["Moving to the trash", "Moved to the trash", "move to the trash"],
    send: ["Sending", "Sent", "send"], reply: ["Replying to", "Replied to", "reply to"], forward: ["Forwarding", "Forwarded", "forward"],
    remember: ["Remembering", "Remembered", "remember"], dismiss: ["Dismissing", "Dismissed", "dismiss"],
    snooze: ["Snoozing", "Snoozed", "snooze"], pause: ["Pausing", "Paused", "pause"], resume: ["Resuming", "Resumed", "resume"],
    accept: ["Accepting", "Accepted", "accept"], link: ["Linking", "Linked", "link"], share: ["Sharing", "Shared", "share"],
    summarize: ["Summarizing", "Summarized", "summarize"], run: ["Running", "Ran", "run"], sync: ["Syncing", "Synced", "sync"],
    call: ["Calling", "Called", "call"], turn: ["Turning", "Turned", "turn"], play: ["Playing", "Played", "play"],
    open: ["Opening", "Opened", "open"], invite: ["Inviting", "Invited", "invite"], move: ["Moving", "Moved", "move"],
    mark: ["Marking", "Marked", "mark"], schedule: ["Scheduling", "Scheduled", "schedule"], start: ["Starting", "Started", "start"],
    stop: ["Stopping", "Stopped", "stop"], draft: ["Drafting", "Drafted", "draft"], archive: ["Archiving", "Archived", "archive"],
    compare: ["Comparing", "Compared", "compare"], transcribe: ["Transcribing", "Transcribed", "transcribe"],
    whats: ["Looking at", "Looked at", "look at"],
  };

  // The tools Dana uses most, where the name alone reads badly: [present, past, base phrase].
  const NAMED = {
    get_current_time: ["Checking the time", "Checked the time", "check the time"],
    get_weather: ["Checking the weather", "Checked the weather", "check the weather"],
    web_search: ["Searching the web", "Searched the web", "search the web"],
    get_zones: ["Reading your places", "Read your places", "read your places"],
    add_task: ["Adding a reminder", "Added a reminder", "add a reminder"],
    update_task: ["Changing a reminder", "Changed a reminder", "change a reminder"],
    delete_task: ["Deleting a reminder", "Deleted a reminder", "delete a reminder"],
    complete_task: ["Completing a reminder", "Completed a reminder", "complete a reminder"],
    list_tasks: ["Reading your reminders", "Read your reminders", "read your reminders"],
    get_tasks: ["Reading your reminders", "Read your reminders", "read your reminders"],
    run_code: ["Running a calculation", "Ran a calculation", "run a calculation"],
    remember_info: ["Remembering it", "Remembered it", "remember it"],
    recall: ["Looking in what Dana remembers", "Looked in what Dana remembers", "look in what Dana remembers"],
    call_ha_service: ["Changing something at home", "Changed something at home", "change something at home"],
    get_ha_state: ["Checking the home", "Checked the home", "check the home"],
    get_home_map: ["Reading the home", "Read the home", "read the home"],
    whats_up: ["Looking at what's going on", "Looked at what's going on", "look at what's going on"],
    get_calendar_events: ["Checking the calendar", "Checked the calendar", "check the calendar"],
    list_calendar_events: ["Checking the calendar", "Checked the calendar", "check the calendar"],
    money_summary: ["Reading your money", "Read your money", "read your money"],
    money_forecast: ["Reading the forecast", "Read the forecast", "read the forecast"],
    can_i_afford: ["Checking what you can afford", "Checked what you can afford", "check what you can afford"],
    browse: ["Browsing the web", "Browsed the web", "browse the web"],
    browser_continue: ["Working in the browser", "Worked in the browser", "work in the browser"],
    browser_tasks: ["Checking the browser", "Checked the browser", "check the browser"],
    browser_stop: ["Stopping the browser", "Stopped the browser", "stop the browser"],
  };

  // A running step that can be watched live: the tool → the add-on page that shows it ("Watch" on the step line;
  // the page gets {tool, args} as its arg). Pages declare their tools (`Page(watch=…)`, GET /api/addons).
  let WATCH_SCREENS = Object.create(null);
  /** Learn which page watches which tool from the pages' entries ([{id, watch: [tool…]}], app-panels.js). */
  const setWatchScreens = (entries) => {
    const map = Object.create(null);
    for (const e of entries || []) for (const tool of (e && e.watch) || []) map[tool] = e.id;
    WATCH_SCREENS = map;
  };
  /** The screen a running step of `toolName` can be watched on, or null. */
  const watchScreen = (toolName) => WATCH_SCREENS[toolName] || null;

  // Brand and short names written as people write them.
  const WORDS = {
    whatsapp: "WhatsApp", telegram: "Telegram", gmail: "Gmail", email: "email", ha: "Home Assistant", tv: "TV",
    mcp: "MCP", sms: "SMS", url: "URL", api: "API", id: "ID", ai: "AI", google: "Google", spotify: "Spotify",
    youtube: "YouTube", frigate: "Frigate", waha: "WhatsApp",
  };

  /** A tool name in words ("send_whatsapp_message" → "WhatsApp message"), the verb left out. */
  const restWords = (parts) => parts.map((p) => WORDS[p.toLowerCase()] || p.toLowerCase()).join(" ");

  /** [present, past, base] for a tool name. */
  function stepPhrases(toolName) {
    const name = String(toolName || "").trim();
    if (NAMED[name]) return NAMED[name];
    const parts = name.split(/[_\s.-]+/).filter(Boolean);
    if (!parts.length) return ["Working", "Done", "do that"];
    const verb = VERBS[parts[0].toLowerCase()];
    if (verb && parts.length > 1) {
      let rest = restWords(parts.slice(1));
      // "send whatsapp message" → "a WhatsApp message"; plurals and "the …" read on their own.
      if (/^(message|email|reminder|note|event|task|file|photo|link|project|section|entry|list|thread|chat|contact|person|draft|item)\b/i.test(rest.replace(/^(WhatsApp|Telegram|Gmail|email|SMS) /, ""))
          && !/s$/.test(rest.split(" ")[0])) rest = `${/^[aeiou]/i.test(rest) ? "an" : "a"} ${rest}`;
      return [`${verb[0]} ${rest}`, `${verb[1]} ${rest}`, `${verb[2]} ${rest}`];
    }
    const words = restWords(parts);
    return [`Using ${words}`, `Used ${words}`, `use ${words}`];
  }

  const sentence = (s) => {
    const t = String(s || "").trim();
    if (!t) return "";
    return /[.!?]$/.test(t) ? t : `${t}.`;
  };

  /** A step's line: {state: "running" | "done" | "failed" | "denied" | "waiting", text, error}.
   *  `step`: {toolName, isRunning, isPreparing, ok (false = failed), error (the server's sentence),
   *  approved (false = the user said no), requiresApproval}. */
  function stepLine(step) {
    const s = step || {};
    const [present, past, base] = stepPhrases(s.toolName);
    if (s.requiresApproval) return { state: "waiting", text: `Waiting for your answer to ${base}`, error: "" };
    if (s.isRunning || s.isPreparing) return { state: "running", text: `${present}…`, error: "" };
    const err = String(s.error || "").trim();
    if (s.approved === false || /^you said no\.?$/i.test(err)) return { state: "denied", text: `Didn't ${base}: you said no`, error: "" };
    if (s.ok === false) {
      const why = err || "Something went wrong.";
      return { state: "failed", text: `Couldn't ${base}`, error: sentence(why) };
    }
    return { state: "done", text: past, error: "" };
  }

  /** A run of steps folded to one line: "Checked the calendar · Sent a WhatsApp message" (failed first, in
   *  full; at most `max` parts, then "+N"). */
  function stepsSummary(steps, max) {
    const lines = (steps || []).map(stepLine);
    const limit = max || 3;
    const failed = lines.filter((l) => l.state === "failed");
    if (failed.length) return `${failed[0].text}: ${failed[0].error}`;
    const running = lines.find((l) => l.state === "running");
    if (running) return running.text;
    const texts = [];
    for (const l of lines) if (!texts.includes(l.text)) texts.push(l.text);
    const shown = texts.slice(0, limit);
    return shown.join(" · ") + (texts.length > limit ? ` · +${texts.length - limit}` : "");
  }

  /** "Done: Turned off the light" style receipt line for an undo entry {id, label}: the label as it is,
   *  sentence-cased. */
  function receiptLabel(u) {
    const t = String((u && u.label) || "").trim();
    return t ? t.charAt(0).toUpperCase() + t.slice(1) : "Done";
  }

  // ── Suggestions under an empty conversation (guideline P6) ─────────────

  /** The line over the starters: what the chat is about (`context`: the session's attached call, task…), or an offer. */
  const emptyLine = (context) => (context && context.title ? { about: context.title, sub: context.subtitle || "" } : null);

  /** Up to three narrow starters for an empty conversation, by what the user has: "What's next today?"
   *  always, "Turn off the lights" only with Home Assistant, "Remind me…" with reminders (the text is put in
   *  the composer, not sent: `fill` true). `addons`: the ids the user has connected.
   *  A chat about one thing (`context`) starts with that thing's own questions. */
  // The starters an add-on brings, by its id (an add-on the user has not connected brings none).
  const STARTERS_BY_ADDON = {
    homeassistant: { label: "Turn off the lights", text: "Turn off the lights", fill: false },
    tasks: { label: "Remind me…", text: "Remind me to ", fill: true },
    shopping: { label: "Add to the shopping list…", text: "Add to the shopping list: ", fill: true },
  };

  function suggestions(addons, hour, context) {
    const own = context && !["accepted", "dismissed"].includes(context.status) ? context.quick_prompts || [] : [];
    if (own.length) return own.slice(0, 3).map((q) => ({ label: q, text: q, fill: false }));   // a chat about one thing
    const have = new Set(addons || []);
    const h = Number.isFinite(hour) ? hour : 12;
    const day = h >= 18 || h < 4 ? "What's on tomorrow?" : "What's next today?";
    const out = [{ label: day, text: day, fill: false }];
    for (const [addon, s] of Object.entries(STARTERS_BY_ADDON)) if (have.has(addon)) out.push(s);
    if (out.length < 3) out.push({ label: "What did I miss?", text: "What did I miss?", fill: false });
    return out.slice(0, 3);
  }

  globalThis.DanaCards = {
    approvalKind, approvalWhy, approvalView, approvalHtml, approvalLong, factPairs, stepPhrases, stepLine, stepsSummary,
    receiptLabel, suggestions, emptyLine, watchScreen, setWatchScreens, esc,
  };
})();
