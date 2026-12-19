/* Connected apps — other assistants (Claude, Claude Code) that use this user's Dana, what each may do and has done.
 *
 *   GET    /api/connector/apps                  {apps, choices, levels, path, kinds, cloud, paused}: mine, the add-ons
 *                                               I may give one, whether apps used over the internet can be made
 *   POST   /api/connector/apps                  {name, addons, kind, level, expires_at?} → 201 {app, token, path, url}
 *                                               (the key once; url: the internet address of one used over the internet)
 *   PATCH  /api/connector/apps/{id}             {name?, addons?, level?, allowed?, state?, expires_at?} → {app}
 *   DELETE /api/connector/apps/{id}             its key stops working at once
 *   GET    /api/connector/apps/{id}/calls       {calls, next}: its record, newest first (?before=next)
 *   GET    /api/connector/held                  {held, paused}: the calls waiting for my OK, each with its card
 *   POST   /api/connector/held/{id}             {action: approve | deny, read?} → {held}; 409 {error: "decided" |
 *                                               "paused" | "read_first", detail?, held}
 *   GET    /api/connector/state                 (admins; 403 for others) {paused, changed_at, changed_by_name, cloud,
 *   PUT    /api/connector/state {paused}        refused: {week, today, by_reason}}: the switch that pauses every app
 *
 * The page is the Devices page's sibling (both say what can reach my Dana) and follows the Add-ons page for one
 * item: the list (for admins the switch that pauses every app on top, then Waiting for you when a call waits, then
 * the apps), and opening an app shows its view in place (the header names it, the back arrow returns to the list):
 * its notes (paused, ending, at a limit), its record, what it may do (core's own tools, then by add-on, each with
 * the server's line on what it touches; the "without asking" switch on the tools whose payload says `allowable`,
 * on an app whose payload says `may_allow`: one used over the internet only while the server lets such apps act),
 * its settings, Pause / Resume, Renew, Remove. An app is one of two kinds,
 * named by where the other assistant runs: "On your network" (Claude Code, a script: payload kind `local`) or "Over
 * the internet" (Claude's own apps, which call from Anthropic's servers: kind `cloud`). Add is a dialog that asks
 * that first, then shows the new key once with the steps for that kind; closing it drops the key. The waiting
 * calls are the shared approval card, the view Now draws for the same call (DanaCards.approvalView of the card,
 * approvalHtml; app-cards-core.js): the card's question names the app that asks; its yes says `read` (it acts only
 * once the whole text shows), and while every app is paused it has no yes at all.
 * Server side: core/connector/api.py, server/docs/connector.md ("The page").
 *
 * Two parts: DanaConnectorCore (pure: words, view models, request bodies, error and answer text, the HTML of the
 * parts tested by test_web_connector.mjs against tests/fixtures/connector_web.json and connector_cloud_web.json)
 * and the controller below it (window.DanaConnector = {show, hide}; app-nav.js calls them on tab switches).
 */
(() => {
  "use strict";

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const G = typeof window !== "undefined" ? window : globalThis;

  const LEVELS = [
    { id: "read", label: "Reads only", help: "It can look things up. It cannot change anything." },
    { id: "act", label: "Reads and acts", help: "It can also make changes, each with Undo; anything that reaches outside Dana waits for your OK." },
    { id: "full", label: "Acts like Dana", help: "Does what you could ask Dana yourself: only what Dana would ask you about asks first (sending to people, deleting, paying).",
      risk: "Whatever Claude read elsewhere could make it act, as if you typed it." },
  ];
  const levelLabel = (id) => (LEVELS.find((l) => l.id === id) || { label: id }).label;
  /** The level may change things (`act`, or `full`: acts like Dana). */
  const acting = (level) => level === "act" || level === "full";

  // The two kinds of app, named by where the other assistant runs (payload `kind`: local, cloud). A person knows
  // that, not how it reaches Dana.
  const KINDS = [
    { id: "cloud", label: "Over the internet", icon: "globe", examples: "Claude's own apps: claude.ai and the Claude app",
      help: "Claude's own apps, which call Dana from Anthropic's servers." },
    { id: "local", label: "On your network", icon: "laptop", examples: "Claude Code, or a script on your own computer",
      help: "an assistant on a computer that reaches this Dana directly, such as Claude Code on your laptop." },
  ];
  const kindOf = (id) => KINDS.find((k) => k.id === id) || KINDS[1];
  const isCloud = (app) => Boolean(app) && app.kind === "cloud";
  /** Tools may be allowed to run without asking for it now (the server's `may_allow`: one used over the internet
   *  only while the server lets such apps act). */
  const mayAllow = (app) => Boolean(app) && Boolean(app.may_allow);
  /** The sentence shown instead of the level's choice for an app over the internet when the server lets such apps
   *  only read (`cloud.levels` without "act": `cloud.levels_why`), else "" (the choice is offered). */
  const readsOnlyWords = (cloud) => (cloud && Array.isArray(cloud.levels) && !cloud.levels.includes("act")
    ? String(cloud.levels_why || "Apps over the internet only read.") : "");

  const OUTCOMES = {
    ran: "Ran", held: "Waiting for you", approved: "You approved", denied: "You denied",
    expired: "Expired", refused: "Refused", failed: "Failed",
  };
  const outcomeWords = (o) => OUTCOMES[o] || String(o || "");

  // The payload's choices: core's own tools first (`core: true`, every app has them), then the add-ons'.
  const coreChoices = (choices) => (choices || []).filter((c) => c.core);
  const addonChoices = (choices) => (choices || []).filter((c) => !c.core);

  /** "4 min ago" from an ISO time and now (ms); "never" without one (the Devices page's words). */
  function ago(iso, now) {
    const core = G.DanaDevicesCore;
    if (core) return core.ago(iso, now);
    const t = Date.parse(iso || "");
    return Number.isFinite(t) ? new Date(t).toLocaleString() : "never";
  }

  /** "17 Dec 2026" from an ISO time or date. */
  function dateWords(iso) {
    const t = Date.parse(iso || "");
    if (!Number.isFinite(t)) return "";
    return new Date(t).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
  }

  /** "09:30" or "17 Dec, 09:30" (another day). */
  function timeWords(iso, now) {
    const t = Date.parse(iso || "");
    if (!Number.isFinite(t)) return "";
    const d = new Date(t);
    const hm = d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
    return new Date(now).toDateString() === d.toDateString() ? hm
      : `${d.toLocaleDateString(undefined, { day: "numeric", month: "short" })}, ${hm}`;
  }

  /** An app's state as a word and its tone: on, paused, ended (its end date passed); `allPaused`: every app is
   *  paused by the switch, which is the word then for one that is on. */
  function stateOf(app, allPaused) {
    if (app.expired) return { key: "expired", label: "Ended" };
    if (app.state === "paused" || allPaused) return { key: "paused", label: "Paused" };
    return { key: "on", label: "On" };
  }

  /** The calendar date ("2026-12-17") of an ISO time as written (the server's zone), or of `now` (ms) here. */
  const dayOf = (iso) => String(iso || "").slice(0, 10);
  function today(now) {
    const d = new Date(now);
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  }
  /** Whole days from `now`'s date to the date `iso` names (negative: past). */
  function daysUntil(iso, now) {
    const a = Date.parse(`${dayOf(iso)}T00:00:00Z`);
    const b = Date.parse(`${today(now)}T00:00:00Z`);
    return Number.isFinite(a) && Number.isFinite(b) ? Math.round((a - b) / 86400000) : NaN;
  }
  /** A date as "YYYY-MM-DD" `days` after the date `iso` names. */
  function addDays(iso, days) {
    const t = Date.parse(`${dayOf(iso)}T00:00:00Z`);
    return Number.isFinite(t) ? new Date(t + days * 86400000).toISOString().slice(0, 10) : "";
  }

  /** When an app ends, in words: "Ends today", "Ends tomorrow", "Ends in 83 days", "Ended 3 Dec 2026"; "" with no end. */
  function endWords(app, now) {
    if (!app.expires_at) return "";
    if (app.expired) return `Ended ${dateWords(app.expires_at)}`;
    const n = daysUntil(app.expires_at, now);
    if (!Number.isFinite(n)) return `Ends ${dateWords(app.expires_at)}`;
    return n <= 0 ? "Ends today" : n === 1 ? "Ends tomorrow" : `Ends in ${n} days`;
  }

  /** Renewing an app: a new end date, `cloud.default_days` from today (the server's `default_expires_at`), the
   *  same key. {body (the PATCH), until (in words)}, or null when that would not move its end later. */
  function renewal(app, cloud) {
    const to = cloud && cloud.default_expires_at;
    if (!to || (app.expires_at && !app.expired && dayOf(app.expires_at) >= dayOf(to))) return null;
    return { body: { expires_at: dayOf(to) }, until: dateWords(to) };
  }

  /** Today's use against an app's limits, only where it tells a person something: a limit reached, or one of the
   *  day's limits nearly reached (80%); never the minute's count unless it is at its limit. Each {key, reached,
   *  text}. The limits reset at midnight (the server's zone). */
  function limitNotes(app) {
    const most = app.limits || {};
    const used = app.used || {};
    const out = [];
    const at = (k) => Number(most[k]) > 0 && Number(used[k] || 0) >= Number(most[k]);
    const near = (k) => Number(most[k]) > 0 && Number(used[k] || 0) >= 0.8 * Number(most[k]);
    const n = (k) => Number(used[k] || 0);
    if (at("calls_per_minute")) out.push({ key: "calls_per_minute", reached: true,
      text: `It reached its limit of ${most.calls_per_minute} calls a minute: more are refused until the minute passes.` });
    if (at("sends_per_day")) out.push({ key: "sends_per_day", reached: true,
      text: `It reached its limit of ${most.sends_per_day} sends today: anything more it sends is refused until midnight.` });
    else if (near("sends_per_day")) out.push({ key: "sends_per_day", reached: false,
      text: `It has sent ${n("sends_per_day")} of the ${most.sends_per_day} messages it may send today.` });
    if (at("held_per_day")) out.push({ key: "held_per_day", reached: true,
      text: `It reached its limit of ${most.held_per_day} requests to you today: it can't ask you for more until midnight.` });
    else if (near("held_per_day")) out.push({ key: "held_per_day", reached: false,
      text: `It has asked you ${n("held_per_day")} times today, of the ${most.held_per_day} it may.` });
    if (at("asks_per_day")) out.push({ key: "asks_per_day", reached: true,
      text: `It reached its limit of ${most.asks_per_day} questions to Dana today: it can ask Dana again after midnight.` });
    if (at("model_calls_per_day")) out.push({ key: "model_calls_per_day", reached: true,
      text: `It reached its limit of ${most.model_calls_per_day} requests that need Dana to think today: those work again after midnight.` });
    if (at("model_steps_per_day")) out.push({ key: "model_steps_per_day", reached: true,
      text: `It reached its limit of ${most.model_steps_per_day} steps of Dana's thinking today: what it asks Dana to do stops until midnight.` });
    if (at("result_chars_per_day")) out.push({ key: "result_chars_per_day", reached: true,
      text: "It reached the most it may read in a day: it can read again after midnight." });
    else if (near("result_chars_per_day")) out.push({ key: "result_chars_per_day", reached: false,
      text: `It has read ${Math.floor((100 * n("result_chars_per_day")) / Number(most.result_chars_per_day))}% of what it may read today.` });
    return out;
  }

  /** The short line for the list when a limit is reached ("Reached its limit of sends today"), else "". */
  function limitShort(app) {
    const r = limitNotes(app).find((l) => l.reached);
    if (!r) return "";
    return { calls_per_minute: "Calling too fast: slowed down", sends_per_day: "Reached its limit of sends today",
             held_per_day: "Reached its limit of requests to you today", result_chars_per_day: "Reached its reading limit today",
             asks_per_day: "Reached its limit of questions to Dana today", model_calls_per_day: "Reached its limit of work for Dana today",
             model_steps_per_day: "Reached its limit of Dana's thinking today" }[r.key] || "";
  }

  /** Why apps used over the internet cannot be added now, in a person's words: not set up at all, or set up with a
   *  setting that does not hold (the server's own sentence, `cloud.why`, names settings: it stays in the log).
   *  `admin`: the reader runs this server. "" when they can be added. */
  function unavailableWords(cloud, admin) {
    if (!cloud || cloud.available) return "";
    if (!cloud.set_up) {
      return "Claude's own apps can't connect yet: this Dana has no address on the internet for them. "
        + (admin ? "You can give it one in the server's settings (Dana's operations guide, “Putting the connector on the internet”)."
                 : "The server's admin can give it one.");
    }
    return "Claude's own apps can't connect now: this Dana's internet address for them is set up, but one of its settings is wrong. "
      + (admin ? "Dana's log says which." : "The server's admin can see which in Dana's log.");
  }

  // Why the door refused a request before it reached an app (GET /api/connector/state `refused.by_reason`).
  const REFUSED = {
    address: "came from an address that isn't Claude's", token: "had a wrong or old key", paused: "came while every app was paused",
    path: "asked for something other than Dana's connector", shape: "weren't a request Claude would send", limit: "were past an app's limits",
    inactive: "used the key of an app of yours that is paused or has ended", busy: "came faster than Dana answers",
  };
  /** The requests refused this week: {count, line ("412 requests refused this week"), reasons: [[n, words]]}, the
   *  biggest first; null with none. */
  function refusedView(refused) {
    const week = Number((refused && refused.week) || 0);
    if (!week) return null;
    const by = (refused && refused.by_reason) || {};
    const reasons = Object.keys(REFUSED).map((k) => [Number(by[k] || 0), REFUSED[k]]).filter(([n]) => n > 0).sort((a, b) => b[0] - a[0]);
    return { count: week, line: `${week} request${week === 1 ? "" : "s"} refused this week`, reasons };
  }

  /** The switch, in words: {on, title, help, banner ("Every connected app is paused, by Robin at 09:30.")}. */
  function switchView(paused, st, now) {
    const on = Boolean(paused);
    const who = st && st.changed_by_name ? ` by ${st.changed_by_name}` : "";
    const at = st && st.changed_at ? timeWords(st.changed_at, now) : "";
    const when = at ? ` ${at.includes(",") ? "on" : "at"} ${at}` : "";
    return {
      on, title: "Pause every connected app",
      help: "No connected app can use Dana until you turn this back on. Nothing is removed.",
      banner: on ? `Every connected app was paused${who}${when}. None of them can use Dana until this is turned back on. Nothing was removed.` : "",
    };
  }


  /** The titles of the add-ons an app may see, in its order ("Tasks, Lab"). */
  function addonTitles(app, choices) {
    return (app.addons || []).map((a) => (addonChoices(choices).find((c) => c.addon === a) || { title: a }).title);
  }

  /** "Last used 4 min ago from 127.0.0.1" / "Not used yet"; `short`: "Used 4 min ago" (the list's row). */
  function usedLine(app, now, short) {
    if (!app.last_used_at) return "Not used yet";
    if (short) return `Used ${ago(app.last_used_at, now)}`;
    return `Last used ${ago(app.last_used_at, now)}${app.last_client ? ` from ${app.last_client}` : ""}`;
  }

  /** "25 calls today · 31 in 7 days". */
  function countsLine(app) {
    const n = (k) => Number(app[k] || 0);
    return `${n("calls_today")} call${n("calls_today") === 1 ? "" : "s"} today · ${n("calls_7d")} in 7 days`;
  }

  /** A row of the list: {id, name, kind (its words and icon), state, sees ("Tasks, Lab" or "No add-ons"), level,
   *  used ("Used 4 min ago"), counts ("25 calls today", or "" with none), ends ("Ends in 83 days", or ""), alert (what
   *  needs the person: ending within a week, a limit reached; "" otherwise)}. Where from and the week's count are on
   *  the app's own view. `allPaused`: the switch is on. */
  function appRow(app, choices, now, allPaused) {
    const titles = addonTitles(app, choices);
    const n = Number(app.calls_today || 0);
    const ends = endWords(app, now);
    return { id: app.id, name: app.name, kind: kindOf(app.kind), state: stateOf(app, allPaused),
             sees: titles.length ? titles.join(", ") : "No add-ons",
             level: levelLabel(app.level), used: usedLine(app, now, true),
             counts: n ? `${n} call${n === 1 ? "" : "s"} today` : "",
             ends: app.ends_soon ? "" : ends,
             alert: app.ends_soon ? `${ends}: renew it to keep it` : limitShort(app) };
  }

  /** What a tool does, in words: reads; changes, with Undo; asks you first (it may be allowed without asking);
   *  always asks you first (it sends, deletes, or must ask every time: never allowed). Core's one tool that acts
   *  (asking Dana) runs Dana with the app's own tools only, and what it would do outside Dana asks you first.
   *  `fixed`: nothing may be allowed for the app (`may_allow` false), so an allowable tool asks every time.
   *  `full`: the app acts like Dana: only what Dana would ask you about asks. */
  function classWords(tool, core, fixed, full) {
    if (tool.class === "read") return "Reads";
    if (tool.class === "change") return "Changes, with Undo";
    if (full && core) return "Dana answers with this app's tools only, as if you asked her";
    if (full) return tool.class === "outside" ? "Runs at once, as if you asked Dana" : "Asks you first, as Dana would";
    if (tool.class === "outside" && core) return "Dana answers with this app's tools only; anything outside Dana asks you first";
    if (tool.class === "outside" && tool.allowable) return fixed ? "Asks you first, every time" : "Asks you first";
    return "Always asks you first";
  }

  /** What the app may do: core's own tools, then its add-ons', each [{addon, core, title, about, tools: [{name,
   *  title, words, switch, allowed}]}]. At level `read` only the reading tools exist for it. The switch only on an
   *  allowable tool at level `act` of an app that may have tools allowed (`may_allow`); never at `full`, where
   *  only what Dana would ask you about asks. */
  function toolsView(app, choices) {
    const allowed = new Set(app.allowed || []);
    const groups = [...coreChoices(choices),
                    ...(app.addons || []).map((a) => addonChoices(choices).find((c) => c.addon === a)).filter(Boolean)];
    return groups.map((c) => ({
      addon: c.addon, core: Boolean(c.core), title: c.title, about: c.about || "",
      tools: (c.tools || []).filter((t) => acting(app.level) || t.class === "read").map((t) => ({
        name: t.name, title: t.title, words: classWords(t, c.core, !mayAllow(app), app.level === "full"),
        switch: !c.core && mayAllow(app) && app.level === "act" && t.class === "outside" && Boolean(t.allowable),
        allowed: allowed.has(t.name),
      })),
    }));
  }

  /** The PATCH body that lets a tool run without asking (or asks again): the app's whole `allowed` list. */
  function allowBody(app, name, on) {
    const list = (app.allowed || []).filter((n) => n !== name);
    if (on) list.push(name);
    return { allowed: list };
  }

  /** The POST body for a new app from the form: {name, addons, kind, level, expires_at?}; on your network unless
   *  chosen, reads only unless chosen; one used over the internet always ends (its date, or the server's default). */
  function createBody(form, cloud) {
    const f = form || {};
    const kind = f.kind === "cloud" ? "cloud" : "local";
    const body = { name: String(f.name || "").trim(), addons: [...(f.addons || [])], kind,
                   level: acting(f.level) && !(kind === "cloud" && readsOnlyWords(cloud)) ? f.level : "read" };
    if (f.expires) body.expires_at = String(f.expires);
    return body;
  }

  /** The end date's input for an app of `kind`: {value, min, max, required, help}. One used over the internet ends
   *  on a date between tomorrow and `cloud.max_days` away (the server's `default_expires_at` moved on by the days
   *  between the default and the most), never "no end". */
  function endField(kind, cloud, value, now) {
    const c = cloud || {};
    const min = addDays(today(now), 1);
    if (kind !== "cloud") {
      return { value: value || "", min, max: "", required: false,
               help: "After this day it stops working, as if paused. Leave it empty to keep it until you remove it." };
    }
    const max = c.default_expires_at ? addDays(c.default_expires_at, Number(c.max_days || 0) - Number(c.default_days || 0)) : "";
    return { value: value || dayOf(c.default_expires_at), min, max, required: true,
             help: `It stops working after this day: at most ${c.max_days || 180} days from today. Renew it before then to keep it, with the same key.` };
  }

  /** The PATCH body from the settings form: only what changed (allowed stays: the server prunes it). */
  function changesBody(app, form) {
    const out = {};
    const name = String(form.name || "").trim();
    if (name !== app.name) out.name = name;
    const addons = [...(form.addons || [])];
    if (JSON.stringify([...addons].sort()) !== JSON.stringify([...(app.addons || [])].sort())) out.addons = addons;
    if (form.level && form.level !== app.level) out.level = form.level;
    const was = app.expires_at ? String(app.expires_at).slice(0, 10) : "";
    if ((form.expires || "") !== was && (form.expires || !isCloud(app))) out.expires_at = form.expires || null;
    return out;
  }

  /** What to do with a new app's key, by its kind: {kind, address, claude (Claude's steps: one used over the
   *  internet, at the server's `url`), claudeCode (the command: one on your network, at this page's own address),
   *  note}. */
  function clientSteps(origin, created) {
    const c = created || {};
    if (isCloud(c.app)) {
      const address = c.url || "";
      return {
        kind: "cloud", address,
        claude: ["Open Claude's Settings, then Connectors.", "Choose Add custom connector.",
                 "Give it a name, and this address:", 'For sign-in choose "API key", and paste the key.'],
        note: "Once it is added, Claude can use Dana in claude.ai and in the Claude app on your phone and computer.",
      };
    }
    const address = `${String(origin || "").replace(/\/$/, "")}${c.path || "/mcp"}`;
    return {
      kind: "local", address,
      claudeCode: `claude mcp add --transport http dana ${address} --header "Authorization: Bearer ${c.token || ""}"`,
      note: "Claude's own apps (claude.ai, the Claude app) can't use this one: they reach Dana over the internet. For them, add a connected app used over the internet.",
    };
  }

  const FIELD_WORDS = { name: "The name", addons: "The add-ons", level: "The level", allowed: "Without asking",
                        expires_at: "The end date", state: "The state", action: "The answer", kind: "Where it runs" };

  /** A failed request in words, and the field it belongs to: {field, text}. 400 invalid: the server's sentence at
   *  its field; 404: the app is gone; anything else: one sentence. */
  function errorOf(status, body) {
    const b = body || {};
    if (status === 400 && b.error === "invalid" && b.field === "kind") {
      // Its sentence names the server's settings: in a person's words here (the log has it).
      return { field: "kind", text: "Claude's own apps can't connect to this Dana now. Choose On your network, or ask the server's admin." };
    }
    if (status === 400 && b.error === "invalid") {
      const field = b.field || "";
      let text = String(b.detail || "That can't be saved.");
      if (field && text.startsWith(`${field} `)) text = `${FIELD_WORDS[field] || field}${text.slice(field.length)}`;
      text = text.charAt(0).toUpperCase() + text.slice(1);
      if (!/[.?!)]$/.test(text)) text += ".";
      return { field, text };
    }
    if (status === 404) return { field: "", text: "This connected app is gone: it was removed." };
    if (status === 0) return { field: "", text: "Dana could not be reached. Check the connection and try again." };
    return { field: "", text: String(b.detail || b.error || `Something went wrong (${status}).`) };
  }

  /** The approval card's view for a held call: the card as the server made it (its title and question already
   *  say which app asks: `card.asker`), drawn as Now draws the same call (DanaCards.approvalView of the card). */
  function heldView(h) {
    return G.DanaCards.approvalView({ card: h.card });
  }

  /** What an answer to a held call did, as one line: 200 → approved / denied (with the start of the result);
   *  409 decided → what had already happened; 404 → gone. {done, text, tone}. */
  function answerText(status, body) {
    const h = (body && body.held) || {};
    const settled = {
      approved: h.result ? `Approved. ${h.result}` : "Approved.",
      denied: "Denied. Nothing was done.",
      expired: "It expired before an answer. Nothing was done.",
      failed: h.result ? `Approved, but it failed: ${h.result}` : "Approved, but it failed.",
    };
    if (status === 200) return { done: true, text: settled[h.status] || "Answered.", tone: h.status === "failed" ? "bad" : "ok" };
    if (status === 409 && body && body.error === "decided") {
      const already = {
        approved: h.result ? `Already approved elsewhere. ${h.result}` : "Already approved elsewhere.",
        denied: "Already denied elsewhere.",
        expired: "It expired before an answer. Nothing was done.",
        failed: "Already answered: it failed.",
      };
      return { done: true, text: already[h.status] || "Already answered.", tone: h.status === "failed" ? "bad" : "" };
    }
    if (status === 404) return { done: true, text: "This request is gone.", tone: "" };
    // Paused, or not read whole: the card stays, with the server's sentence.
    if (status === 409 && body && body.detail) return { done: false, text: String(body.detail), tone: "bad" };
    return { done: false, text: errorOf(status, body).text, tone: "bad" };
  }

  const sentenceCase = (name) => String(name || "").replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());

  /** The arguments as recorded, as [label, value] pairs: the name in words ("chat_id" → "Chat id"), a text as it
   *  is, a list of texts joined, anything else as compact JSON. */
  function argFacts(args) {
    return Object.entries(args || {}).map(([k, v]) => [sentenceCase(k),
      typeof v === "string" ? v : Array.isArray(v) && v.every((x) => typeof x === "string") ? v.join(", ")
        : typeof v === "number" || typeof v === "boolean" ? String(v) : JSON.stringify(v)]);
  }

  const HINT_KEYS = ["text", "title", "item", "request", "query", "message", "name"];

  const looksLikeId = (s) => /^[0-9a-f-]{12,}$/i.test(s) || /^\S+@\S+\.\S+$/.test(s);

  /** What a call was about, in a few words from its arguments (so rows of the same tool tell apart): the first of
   *  the usual texts (the message, the title, the item, the request…) that is words, not an id; its first line, at
   *  most 80 characters; "" without one. */
  function argHint(args) {
    const a = args || {};
    const text = (k) => (typeof a[k] === "string" ? a[k].split("\n").map((l) => l.trim()).find(Boolean) || "" : "");
    const key = HINT_KEYS.find((k) => text(k) && !looksLikeId(text(k)));
    if (!key) return "";
    const line = text(key).replace(/\s+/g, " ");
    return line.length > 80 ? `${line.slice(0, 79).trimEnd()}…` : line;
  }

  /** A row of the record (`withClient`: an app used over the internet, whose calls' addresses tell something): {id,
   *  when (and where from), title (the server's; a tool no longer offered by its name), hint (what it was
   *  about: argHint), outcome, tone, args ([label, value] pairs, maybe none)}. */
  function callRow(call, now, withClient) {
    const title = call.title || sentenceCase(call.tool);
    const args = argFacts(call.arguments);
    const hint = argHint(call.arguments);
    const tone = call.outcome === "held" ? "needs" : ["failed", "refused"].includes(call.outcome) ? "bad"
      : ["ran", "approved"].includes(call.outcome) ? "ok" : "";
    const when = timeWords(call.at, now);
    return { id: call.id, when: withClient && call.client ? `${when} · from ${call.client}` : when, title, hint,
             outcome: outcomeWords(call.outcome), tone, args };
  }

  // ---------------------------------------------------------------- HTML (pure)

  const section = (title, body, { meta = "", warm = false, support = "", attrs = "" } = {}) =>
    `<section class="dn-section cn-sec"${attrs}><div class="dn-section-head"><h2 class="dn-section-title">${esc(title)}</h2>${meta ? `<span class="dn-section-meta${warm ? " warm" : ""}">${esc(meta)}</span>` : ""}</div>
      ${support ? `<p class="dn-support cn-support">${support}</p>` : ""}${body}</section>`;

  /** The list: one row per app (where it runs as its icon; name; where it runs · level · what it sees; last used
   *  · counts · when it ends; a warm line when it needs the person; its state at the end). `allPaused`: the switch. */
  function listHtml(apps, choices, now, allPaused) {
    if (!apps.length) {
      return `<div class="dn-empty"><span>Add Claude or Claude Code here to let it use your Dana.</span>
        <button class="btn-tonal" data-add-empty><i data-lucide="plus"></i>Add a connected app</button></div>`;
    }
    return section("Your connected apps", `<div class="dn-group">${apps.map((a) => {
      const r = appRow(a, choices, now, allPaused);
      return `<button class="dn-item cn-row${r.state.key === "on" ? "" : " off"}" data-open="${esc(r.id)}">
        <span class="dn-item-lead" title="${esc(r.kind.label)}"><i data-lucide="${r.kind.icon}"></i></span>
        <span class="dn-item-text"><span class="dn-item-title" dir="auto">${esc(r.name)}</span>
          <span class="dn-item-sub">${esc(r.kind.label)} · ${esc(r.level)} · ${esc(r.sees)}</span>
          <span class="dn-item-sub cn-meta">${esc([r.used, r.counts, r.ends].filter(Boolean).join(" · "))}</span>
          ${r.alert ? `<span class="dn-item-sub cn-alert">${esc(r.alert)}</span>` : ""}</span>
        <span class="dn-item-trail"><span class="cn-state ${r.state.key}">${esc(r.state.label)}</span><i data-lucide="chevron-right" class="cn-chev"></i></span></button>`;
    }).join("")}</div>`, { meta: String(apps.length) });
  }

  /** A note (addons.css `.itg-note`: plain, warm when it needs the person, bad when something stopped): its icon,
   *  its words (HTML) and maybe its one action. */
  const note = (tone, icon, html, action) => `<div class="itg-note${tone ? ` ${tone}` : ""}" role="status"><i data-lucide="${icon}"></i><span>${html}</span>${action ? `<div class="itg-actions">${action}</div>` : ""}</div>`;

  /** The notes on an app's own view, most pressing first: ended or ending within a week (with Renew: a new end
   *  date, the same key), paused, its limits where they tell something. `busy`: a request is going. */
  function appNotes(app, cloud, now, busy) {
    const out = [];
    const r = renewal(app, cloud);
    const renew = r ? `<button class="btn-tonal" data-act="renew"${busy ? " disabled" : ""}><i data-lucide="calendar-plus"></i>Renew until ${esc(r.until)}</button>` : "";
    const same = isCloud(app) ? "The same key keeps working: nothing changes in Claude." : "The same key keeps working.";
    if (app.expired) {
      out.push(note("bad", "calendar-x", `It ended on ${esc(dateWords(app.expires_at))}, so it can no longer use Dana. ${r ? `Renew it to bring it back. ${esc(same)}` : "Set a later end date below to bring it back."}`, renew));
    } else if (app.ends_soon) {
      out.push(note("warm", "calendar-clock", `${esc(endWords(app, now))} (${esc(dateWords(app.expires_at))}): after that it can no longer use Dana. ${r ? `Renew it to keep it. ${esc(same)}` : ""}`, renew));
    }
    if (!app.expired && app.state === "paused") out.push(note("", "pause", "Paused: it can't use Dana until you resume it."));
    if (app.level_note) out.push(note("", "book-open", esc(app.level_note)));
    for (const l of limitNotes(app)) out.push(note(l.reached ? "warm" : "", "gauge", esc(l.text)));
    return out.join("");
  }

  /** The switch that pauses every app (admins): one row with its sentence and a switch, the banner while it is on,
   *  and, quietly, the requests refused this week (opened: the reasons in words). `st`: GET /api/connector/state. */
  function switchHtml(st, now, open) {
    const v = switchView(st.paused, st, now);
    const ref = refusedView(st.refused);
    return `<div class="cn-switch">${v.on ? note("warm", "pause-circle", esc(v.banner)) : ""}
      <div class="dn-group"><label class="dn-item cn-switch-row"><span class="dn-item-lead"><i data-lucide="${v.on ? "pause-circle" : "power"}"></i></span>
        <span class="dn-item-text"><span class="dn-item-title">${esc(v.title)}</span><span class="dn-item-sub">${esc(v.help)}</span></span>
        <span class="dn-item-trail"><input type="checkbox" class="nt-switch" role="switch" data-pause-all${v.on ? " checked" : ""} aria-label="${esc(v.title)}"></span></label></div>
      ${ref ? `<div class="cn-refused"><button type="button" class="btn-text cn-refused-btn" data-refused aria-expanded="${Boolean(open)}">${esc(ref.line)}<i data-lucide="chevron-down" class="cn-chev"></i></button>
        ${open ? `<ul class="cn-refused-list">${ref.reasons.map(([n, w]) => `<li><span class="tabular">${n}</span> ${esc(w)}</li>`).join("")}</ul>
          <p class="dn-support cn-support">Requests from the internet that never reached an app. A few are normal; many with a wrong key mean someone is trying keys: pause every app, then remove the app whose key may have leaked.</p>` : ""}</div>` : ""}</div>`;
  }

  /** The banner for everyone but admins (who have the switch): every app is paused. */
  function pausedHtml() {
    return note("warm", "pause-circle", "Every connected app is paused by this server's admin. None of them can use Dana until it is turned back on.");
  }

  /** What it may do: core's own tools, then by add-on, each with the line on what it touches; a switch on the
   *  tools it may run without asking. */
  function toolsHtml(app, choices) {
    const groups = toolsView(app, choices);
    const any = groups.some((g) => g.tools.some((t) => t.switch));
    const none = !groups.some((g) => !g.core);
    const asks = !mayAllow(app) && app.level === "act" && groups.some((g) => !g.core && g.tools.some((t) => t.words.endsWith("every time")));
    const body = groups.map((g) => `<div class="cn-tools"><h3 class="cn-tools-title">${esc(g.title)}</h3>${g.about ? `<p class="dn-support cn-support">${esc(g.about)}</p>` : ""}<div class="dn-group">${g.tools.map((t) => `
      <div class="dn-item cn-tool"><span class="dn-item-text"><span class="dn-item-title">${esc(t.title)}</span>
        <span class="dn-item-sub">${esc(t.words)}${t.switch && t.allowed ? " · runs without asking" : ""}</span></span>
        ${t.switch ? `<span class="dn-item-trail"><label class="cn-allow"><span>Without asking</span><input type="checkbox" class="nt-switch" role="switch" data-allow="${esc(t.name)}"${t.allowed ? " checked" : ""} aria-label="${esc(t.title)} without asking"></label></span>` : ""}
      </div>`).join("")}</div></div>`).join("");
    const support = none ? "It sees none of your add-ons."
      : app.level === "full" ? `It acts like Dana: anything you could ask Dana yourself runs at once, and only what Dana would ask you about asks first. ${LEVELS.find((l) => l.id === "full").risk}`
      : asks ? "It reaches Dana over the internet, so anything that acts outside Dana asks you first, every time."
      : any ? "Without asking: the app may do that whenever it wants, without your OK each time. Leave it off and each call waits for you here and on your phone."
        + (isCloud(app) ? " Over the internet that call runs from Claude's side with no card for you: its key is all that stands between whoever holds it and that call." : "")
      : "";
    return section("What it may do", body, { support });
  }

  /** The record: one row per call, newest first; a row opens to the arguments as recorded. */
  function callsHtml(rows, open) {
    if (!rows.length) return `<p class="dn-empty">It has not used Dana yet.</p>`;
    return `<div class="dn-group">${rows.map((r) => `
      <div class="cn-call${open.has(r.id) ? " open" : ""}" data-call="${esc(r.id)}">
        <button class="dn-item cn-call-row" data-call-toggle="${esc(r.id)}" aria-expanded="${open.has(r.id)}"${r.args.length ? "" : " disabled"}>
          <span class="dn-item-text"><span class="dn-item-title">${esc(r.title)}</span>
            <span class="dn-item-sub tabular">${esc(r.when)}</span>${r.hint ? `<span class="dn-item-sub" dir="auto">${esc(r.hint)}</span>` : ""}</span>
          <span class="dn-item-trail"><span class="cn-outcome ${r.tone}">${esc(r.outcome)}</span>${r.args.length ? `<i data-lucide="chevron-down" class="cn-chev"></i>` : `<span class="cn-chev" aria-hidden="true"></span>`}</span></button>
        ${r.args.length && open.has(r.id) ? `<dl class="cn-args">${r.args.map(([k, v]) => `<dt>${esc(k)}</dt><dd dir="auto">${esc(v)}</dd>`).join("")}</dl>` : ""}</div>`).join("")}</div>`;
  }

  /** The waiting calls: the shared approval card each, or the line saying what happened to it. `paused`: every app
   *  is paused, so none can be approved: one line says so and the cards have no yes (deny still works). */
  function heldHtml(held, answers, paused) {
    if (!held.length) return "";
    const cards = G.DanaCards;
    const waiting = held.filter((h) => !answers[h.id] || !answers[h.id].done).length;
    return section("Waiting for you", `<div class="cn-held">${held.map((h) => {
      const a = answers[h.id];
      if (a && a.done) return `<p class="itg-status ${esc(a.tone)}" role="status" tabindex="-1" data-held-done="${esc(h.id)}">${esc(a.text)}</p>`;
      // `blocked`: this one can't be approved now (its app only reads now): no yes, and the server's sentence.
      return `<div data-held="${esc(h.id)}">${cards.approvalHtml(heldView(h), { id: `cn-held-${String(h.id).replace(/[^\w-]/g, "")}`,
        busy: Boolean(a && a.busy), error: a && !a.busy ? a.text : (h.blocked || ""), noYes: Boolean(paused || h.blocked) })}</div>`;
    }).join("")}</div>`, { meta: waiting ? String(waiting) : "", warm: true,
      support: paused && waiting ? "Every connected app is paused, so these can't be approved until that is turned back on. You can still deny them; unanswered, they expire." : "" });
  }

  /** The add-ons to pick (the payload's choices but core's own), as switch rows with what an app would get of each; `picked`:
   *  a Set of add-on names. */
  function addonPicks(choices, picked, errorField) {
    const offered = addonChoices(choices);
    const own = coreChoices(choices).flatMap((c) => c.tools || []).map((t) => t.title);
    if (!offered.length) return `<p class="dev-note">None of your add-ons has tools for other apps yet.${own.length ? ` It still has Dana's own: ${esc(own.join(", "))}.` : ""}</p>`;
    return `<div class="dn-group cn-picks" role="group" aria-label="Add-ons it may see">${offered.map((c) => `
      <label class="dn-item cn-pick"><span class="dn-item-text"><span class="dn-item-title">${esc(c.title)}</span>
        <span class="dn-item-sub">${esc(c.about || "")}</span></span>
        <input type="checkbox" class="nt-switch" name="addons" value="${esc(c.addon)}"${picked.has(c.addon) ? " checked" : ""}></label>`).join("")}</div>
      <div class="dev-error" role="alert" data-error-for="addons">${errorField ? esc(errorField) : ""}</div>`;
  }

  /** The chosen level's sentence, and its risk when it has one (acts like Dana). */
  function levelHelp(level) {
    const l = LEVELS.find((x) => x.id === level) || LEVELS[0];
    return `<p class="dev-note cn-level-help">${esc(l.help)}</p>${l.risk ? `<p class="dev-note cn-level-help cn-level-risk">${esc(l.risk)}</p>` : ""}`;
  }

  /** The level as a segmented control with the chosen one's sentence under it; `only`: the sentence shown instead
   *  when there is no choice (an app over the internet that may only read: readsOnlyWords). */
  function levelPick(level, only) {
    if (only) return `<p class="dev-note cn-level-help" data-reads-only>${esc(only)}</p>`;
    return `<div class="dn-seg cn-level" role="radiogroup" aria-label="Level">${LEVELS.map((l) =>
      `<button type="button" class="dn-seg-btn${l.id === level ? " active" : ""}" role="radio" data-level="${l.id}" aria-checked="${l.id === level}">${esc(l.label)}</button>`).join("")}</div>
      ${levelHelp(level)}`;
  }

  /** Where the other assistant runs, the Add dialog's first choice (the Devices page's kind tiles): each tile its
   *  icon, words and examples. One used over the internet is still shown when it cannot be added, off, with the
   *  sentence why (`unavailableWords`). */
  function kindPick(kind, cloud, admin) {
    const off = !(cloud && cloud.available);
    return `<div class="dev-kinds cn-kinds" role="radiogroup" aria-label="Where it runs">${KINDS.map((k) => {
      const disabled = k.id === "cloud" && off;
      return `<button type="button" class="dev-kind cn-kind${k.id === kind ? " active" : ""}" role="radio" aria-checked="${k.id === kind}" data-kind="${k.id}"${disabled ? ' aria-disabled="true" disabled' : ""}>
        <i data-lucide="${k.icon}"></i><span class="cn-kind-label">${esc(k.label)}</span><span class="cn-kind-sub">${esc(k.examples)}</span></button>`;
    }).join("")}</div>
      ${off ? `<p class="dev-note cn-off">${esc(unavailableWords(cloud, admin))}</p>` : ""}`;
  }

  /** The once-said line, for an app used over the internet, of what adding it means. */
  const CLOUD_MEANS = "Claude's servers will be able to read the add-ons you pick, and what they read travels through Anthropic. "
    + "Anything that sends or deletes asks you first, every time; anything else that acts outside Dana asks you first unless you let it run without asking.";

  /** The rest of the Add dialog once where it runs is chosen: the name, the add-ons, the level, and for one used
   *  over the internet its end date and what it means (said once). */
  function addFieldsHtml(kind, choices, cloud, form, now) {
    const f = form || {};
    const end = endField(kind, cloud, f.expires, now);
    const cloudKind = kind === "cloud";
    return `${cloudKind ? `<p class="dev-note cn-means">${esc(CLOUD_MEANS)}</p>` : ""}
        <label class="settings-label" for="cn-new-name">Name</label>
        <input class="settings-input" id="cn-new-name" name="name" maxlength="60" value="${esc(f.name || "")}" placeholder="${cloudKind ? "Claude" : "Claude Code on the laptop"}" dir="auto" autocomplete="off">
        <div class="dev-error" role="alert" data-error-for="name"></div>
        <span class="settings-label">Add-ons it may see</span>
        ${addonPicks(choices, f.addons || new Set(), "")}
        <span class="settings-label">Level</span>
        <div data-level-box>${levelPick(f.level || "read", cloudKind ? readsOnlyWords(cloud) : "")}</div>
        <div class="dev-error" role="alert" data-error-for="level"></div>
        ${cloudKind ? `<label class="settings-label" for="cn-new-expires">Ends on</label>
        <input class="settings-input cn-date" id="cn-new-expires" name="expires" type="date" value="${esc(end.value)}" min="${esc(end.min)}"${end.max ? ` max="${esc(end.max)}"` : ""} required>
        <p class="dev-note cn-level-help">${esc(end.help)}</p>
        <div class="dev-error" role="alert" data-error-for="expires_at"></div>` : ""}`;
  }

  /** The new app's key, once, with what to do with it: for one used over the internet, the address and Claude's
   *  steps; for one on your network, the Claude Code command, the address, and that Claude's own apps need the other
   *  kind. */
  function tokenHtml(created, origin) {
    const s = clientSteps(origin, created);
    const code = (what, text) => `<div class="cn-code"><code dir="ltr" data-${what}>${esc(text)}</code><button type="button" class="btn-tonal" data-copy="${what}">Copy</button></div>`;
    const key = `<p class="dev-note"><strong dir="auto">${esc(created.app.name)}</strong> is ready. Copy its key now: Dana shows it only this once, and a lost key means removing the app and adding it again.</p>
      ${code("token", created.token)}`;
    const done = `<div class="ibx-btns dev-end"><button type="button" class="btn-primary" data-close>Done</button></div>`;
    if (s.kind === "cloud") {
      return `${key}
      <h4 class="cn-step-title">In Claude</h4>
      <ol class="cn-steps"><li>${esc(s.claude[0])}</li><li>${esc(s.claude[1])}</li><li>${esc(s.claude[2])}${code("address", s.address)}</li><li>${esc(s.claude[3])}</li></ol>
      <p class="dev-note">${esc(s.note)}</p>${done}`;
    }
    return `${key}
      <h4 class="cn-step-title">In Claude Code</h4>
      <p class="dev-note">Run this in a terminal on a computer that reaches this Dana:</p>
      ${code("command", s.claudeCode)}
      <h4 class="cn-step-title">Another assistant</h4>
      <p class="dev-note">Give it this address, and the key as a Bearer key:</p>
      ${code("address", s.address)}
      <p class="dev-note">${esc(s.note)}</p>${done}`;
  }

  const core = {
    LEVELS, KINDS, OUTCOMES, levelLabel, acting, readsOnlyWords, kindOf, outcomeWords, stateOf, addonTitles, usedLine, countsLine, appRow,
    classWords, toolsView, allowBody, argFacts, argHint, createBody, changesBody, clientSteps, errorOf, heldView,
    answerText, callRow, listHtml, toolsHtml, callsHtml, heldHtml, addonPicks, levelPick, tokenHtml, dateWords,
    endWords, daysUntil, renewal, limitNotes, limitShort, unavailableWords, refusedView, switchView, switchHtml,
    pausedHtml, kindPick, addFieldsHtml, endField, appNotes, CLOUD_MEANS,
  };
  G.DanaConnectorCore = core;
  if (typeof document === "undefined" || !document.getElementById("panel-connector")) return;

  // ---------------------------------------------------------------- controller

  const $ = (id) => document.getElementById(id);
  const icons = () => { try { window.lucide?.createIcons(); } catch (_) { /* ignore */ } };
  const toast = (t) => { if (typeof showAppToast === "function") showAppToast(t); };

  const S = {
    apps: null, choices: [], path: "/mcp", held: [], answers: {}, error: "", visible: false, open: null,
    calls: [], next: null, callsError: "", openCalls: new Set(), form: null, errors: {}, busy: "",
    cloud: null, paused: false, heldPaused: false, admin: false, state: null, refusedOpen: false, switching: false,
  };
  let seq = 0;

  async function request(method, path, body) {
    try {
      const r = await fetch(path, { method, cache: "no-store", credentials: "same-origin",
                                    headers: body !== undefined ? { "Content-Type": "application/json" } : {},
                                    body: body !== undefined ? JSON.stringify(body) : undefined });
      let data = null;
      try { data = await r.json(); } catch (_) { /* empty */ }
      return { status: r.status, body: data };
    } catch (_) {
      return { status: 0, body: null };
    }
  }

  const appOf = (id) => (S.apps || []).find((a) => a.id === id);

  async function load() {
    const mine = ++seq;
    // The switch's state is an admin's (403 for anyone else: they see the banner from `paused`).
    const [apps, held, st] = await Promise.all([request("GET", "/api/connector/apps"), request("GET", "/api/connector/held"),
                                                request("GET", "/api/connector/state")]);
    if (mine !== seq) return;
    if (apps.status !== 200) { S.error = errorOf(apps.status, apps.body).text; render(); return; }
    S.error = "";
    S.apps = apps.body.apps || [];
    S.choices = apps.body.choices || [];
    S.path = apps.body.path || "/mcp";
    S.cloud = apps.body.cloud || null;
    S.paused = Boolean(apps.body.paused);
    S.admin = st.status === 200;
    S.state = st.status === 200 ? st.body : null;
    if (S.state) S.paused = Boolean(S.state.paused);
    if (held.status === 200) {
      // The server's waiting calls; one answered here stays as the line saying what happened while the page shows.
      const fresh = held.body.held || [];
      const answered = S.held.filter((h) => S.answers[h.id] && S.answers[h.id].done && !fresh.some((f) => f.id === h.id));
      S.held = [...fresh, ...answered];
      S.heldPaused = Boolean(held.body.paused);
    }
    if (S.open && !appOf(S.open)) S.open = null;
    render();
  }

  async function loadCalls(more) {
    const id = S.open;
    if (!id) return;
    // A page of ten: the record opens the app's view, so it stays short; Show older brings the rest.
    const q = `?limit=10${more && S.next ? `&before=${encodeURIComponent(S.next)}` : ""}`;
    const r = await request("GET", `/api/connector/apps/${encodeURIComponent(id)}/calls${q}`);
    if (S.open !== id) return;
    if (r.status !== 200) { S.callsError = errorOf(r.status, r.body).text; renderCalls(); return; }
    S.callsError = "";
    S.calls = more ? [...S.calls, ...(r.body.calls || [])] : (r.body.calls || []);
    S.next = r.body.next || null;
    renderCalls();
  }

  // ---------------------------------------------------------------- drawing

  function render() {
    const app = S.open && appOf(S.open);
    const title = $("cn-title");
    if (title) title.textContent = app ? app.name : "Connected apps";
    const back = $("cn-back");
    if (back) { const to = app ? "Back to connected apps" : "Back to Settings"; back.title = to; back.setAttribute("aria-label", to); }
    $("cn-add")?.classList.toggle("hidden", Boolean(app));
    $("cn-intro")?.classList.toggle("hidden", Boolean(app));
    const el = $("cn-list");
    if (!el) return;
    if (S.error && !S.apps) {
      el.innerHTML = `<div class="dn-empty"><span>Connected apps could not be loaded: ${esc(S.error)}</span>
        <button class="btn-tonal" data-retry><i data-lucide="refresh-cw"></i>Try again</button></div>`;
    } else if (!S.apps) {
      el.innerHTML = `<div class="dev-skel dn-shimmer"></div>`;
    } else if (app) {
      el.innerHTML = detailHtml(app);
      renderCalls();
    } else {
      const now = Date.now();
      const top = S.admin && S.state ? switchHtml(S.state, now, S.refusedOpen) : S.paused ? pausedHtml() : "";
      el.innerHTML = top + heldHtml(S.held, S.answers, S.paused || S.heldPaused) + listHtml(S.apps, S.choices, now, S.paused);
    }
    icons();
  }

  function detailHtml(app) {
    const now = Date.now();
    const st = stateOf(app, S.paused);
    const kind = kindOf(app.kind);
    const cloudApp = isCloud(app);
    const form = S.form || { name: app.name, addons: new Set(app.addons), level: app.level,
                             expires: app.expires_at ? String(app.expires_at).slice(0, 10) : "" };
    S.form = form;
    const end = endField(app.kind, S.cloud, form.expires, now);
    const err = (f) => `<div class="dev-error" role="alert" data-error-for="${f}">${esc(S.errors[f] || "")}</div>`;
    const top = S.paused ? (S.admin && S.state ? note("warm", "pause-circle", esc(switchView(true, S.state, now).banner)) : pausedHtml()) : "";
    const settings = section("Settings", `<div class="dn-group"><form class="itg-form" id="cn-edit" novalidate>
        <div class="itg-field"><span class="itg-flabel">Where it runs</span><span class="itg-help">${esc(kind.label)}: ${esc(kind.help)} This never changes: for the other kind, add another connected app.</span></div>
        <div class="itg-field"><label class="itg-flabel" for="cn-name">Name</label>
          <input class="settings-input" id="cn-name" name="name" maxlength="60" value="${esc(form.name)}" dir="auto" autocomplete="off">${err("name")}</div>
        <div class="itg-field"><span class="itg-flabel">Add-ons it may see</span>${addonPicks(S.choices, form.addons, S.errors.addons)}</div>
        <div class="itg-field"><span class="itg-flabel">Level</span>${levelPick(form.level, cloudApp ? readsOnlyWords(S.cloud) : "")}${err("level")}</div>
        <div class="itg-field"><label class="itg-flabel" for="cn-expires">Ends on${end.required ? "" : ` <span class="itg-set">optional</span>`}</label>
          <input class="settings-input cn-date" id="cn-expires" name="expires" type="date" value="${esc(end.value)}" min="${esc(end.min)}"${end.max ? ` max="${esc(end.max)}"` : ""}${end.required ? " required" : ""}>
          <span class="itg-help">${esc(end.help)}</span>${err("expires_at")}</div>
        ${err("")}
        <div class="itg-actions"><button type="submit" class="btn-primary"${S.busy ? " disabled" : ""}>${S.busy === "save" ? "Saving…" : "Save"}</button></div>
      </form></div>`);
    // An ended app has nothing to pause: its note says how to bring it back.
    const actions = `<div class="itg-actions cn-actions">
        ${app.expired ? "" : app.state === "paused" ? `<button class="btn-tonal" data-act="resume"${S.busy ? " disabled" : ""}><i data-lucide="play"></i>Resume</button>`
          : `<button class="btn-tonal" data-act="pause"${S.busy ? " disabled" : ""}><i data-lucide="pause"></i>Pause</button>`}
        <button class="btn-ghost-danger" data-act="remove"${S.busy ? " disabled" : ""}>Remove</button></div>`;
    const ends = app.expires_at && !app.expired ? `${endWords(app, now)} (${dateWords(app.expires_at)})` : "";
    return `<div class="itg-detail cn-detail" data-detail="${esc(app.id)}">
      ${top}
      <header class="itg-hero"><span class="itg-icon big" title="${esc(kind.label)}"><i data-lucide="${kind.icon}"></i></span>
        <div class="itg-hero-text"><p>${esc(kind.label)} · ${esc(levelLabel(app.level))} · ${esc(addonTitles(app, S.choices).join(", ") || "No add-ons")}</p>
          <span class="itg-hero-meta"><span class="cn-state ${st.key}">${esc(st.label)}</span><span class="itg-row-meta">${esc([usedLine(app, now), ends].filter(Boolean).join(" · "))}</span></span></div></header>
      ${actions}${appNotes(app, S.cloud, now, S.busy)}
      ${section("Its record", `<div id="cn-calls"></div>`, { meta: countsLine(app), support: cloudApp ? "What it did, newest first, and the address each call came from. Open one to see what it sent." : "What it did, newest first. Open one to see what it sent." })}
      ${toolsHtml(app, S.choices)}${settings}
    </div>`;
  }

  function renderCalls() {
    const el = $("cn-calls");
    if (!el) return;
    const now = Date.now();
    el.innerHTML = (S.callsError ? `<p class="itg-status bad" role="status">${esc(S.callsError)}</p>` : "")
      + callsHtml(S.calls.map((c) => callRow(c, now, isCloud(appOf(S.open)))), S.openCalls)
      + (S.next ? `<button class="btn-text cn-more" data-more-calls>Show older</button>` : "");
    icons();
  }

  // ---------------------------------------------------------------- one app

  function openApp(id) {
    S.open = id;
    S.form = null; S.errors = {}; S.calls = []; S.next = null; S.callsError = ""; S.openCalls = new Set();
    render();
    $("panel-connector")?.querySelector(".dev-scroll")?.scrollTo(0, 0);
    if (id) { loadCalls(false); $("cn-title")?.focus?.(); }
  }

  /** The form as it stands (typed values survive a redraw). */
  function readForm() {
    const f = $("cn-edit") || $("cn-add-form");
    if (!f) return S.form;
    const form = S.form || {};
    form.name = f.querySelector("[name=name]")?.value ?? form.name;
    form.addons = new Set([...f.querySelectorAll("input[name=addons]:checked")].map((i) => i.value));
    form.expires = f.querySelector("[name=expires]")?.value ?? form.expires;
    return form;
  }

  function showErrors(root, err) {
    root.querySelectorAll("[data-error-for]").forEach((e) => { e.textContent = ""; });
    const at = root.querySelector(`[data-error-for="${CSS.escape(err.field)}"]`) || root.querySelector('[data-error-for=""]');
    if (at) at.textContent = err.text;
    const input = err.field && root.querySelector(`[name="${err.field === "expires_at" ? "expires" : err.field}"]`);
    input?.focus?.();
  }

  async function patchApp(app, body, done) {
    S.busy = done || "save";
    render();
    const r = await request("PATCH", `/api/connector/apps/${encodeURIComponent(app.id)}`, body);
    S.busy = "";
    if (r.status === 200) {
      const i = S.apps.findIndex((a) => a.id === app.id);
      if (i >= 0) S.apps[i] = r.body.app;
      S.form = null; S.errors = {};
      render();
      return true;
    }
    const err = errorOf(r.status, r.body);
    if (r.status === 404) { S.open = null; load(); toast(err.text); return false; }
    S.errors = { [err.field]: err.text };
    render();
    const root = $("cn-list");
    if (root) showErrors(root, err);
    return false;
  }

  async function save() {
    const app = appOf(S.open);
    if (!app) return;
    const body = changesBody(app, readForm());
    if (!Object.keys(body).length) { toast("Nothing to save"); return; }
    if (await patchApp(app, body, "save")) toast("Saved");
  }

  async function setAllowed(app, name, on, input) {
    input.disabled = true;
    const r = await request("PATCH", `/api/connector/apps/${encodeURIComponent(app.id)}`, allowBody(app, name, on));
    if (r.status === 200) {
      const i = S.apps.findIndex((a) => a.id === app.id);
      if (i >= 0) S.apps[i] = r.body.app;
      S.form = readForm();
      render();
      return;
    }
    input.checked = !on;
    input.disabled = false;
    toast(errorOf(r.status, r.body).text);
  }

  // ---------------------------------------------------------------- dialogs

  let opener = null;
  let created = null;   // the new app's token: only while its dialog is open
  function openModal(html) {
    opener = document.activeElement;
    const m = $("cn-modal");
    m.innerHTML = html;
    m.classList.remove("hidden");
    icons();
    (m.querySelector("[autofocus]") || m.querySelector("input, button"))?.focus();
  }
  function closeModal() {
    created = null;
    const m = $("cn-modal");
    m.classList.add("hidden");
    m.innerHTML = "";
    opener?.focus?.();
  }

  /** Add: where it runs first (that decides the rest), then its fields; on 201 the key once, with what to do. */
  function addDialog() {
    const form = { kind: "", name: "", addons: new Set(), level: "read", expires: "" };
    openModal(`<div class="ibx-modal-card dev-dialog cn-dialog" role="dialog" aria-modal="true" aria-labelledby="cn-add-title">
      <h3 id="cn-add-title">Add a connected app</h3>
      <form class="dev-form" id="cn-add-form" novalidate>
        <span class="settings-label" id="cn-kind-label">Where does it run?</span>
        <div data-kind-box></div>
        <div class="dev-error" role="alert" data-error-for="kind"></div>
        <div class="cn-add-fields" data-fields></div>
        <div class="dev-error" role="alert" data-error-for=""></div>
        <div class="ibx-btns dev-end"><button type="button" class="btn-text" data-close>Cancel</button>
          <button type="submit" class="btn-primary" disabled>Add</button></div>
      </form></div>`);
    const f = $("cn-add-form");
    const draw = (focusKind) => {
      f.querySelector("[data-kind-box]").innerHTML = kindPick(form.kind, S.cloud, S.admin);
      f.querySelector("[data-fields]").innerHTML = form.kind ? addFieldsHtml(form.kind, S.choices, S.cloud, form, Date.now()) : "";
      f.querySelector("[type=submit]").disabled = !form.kind;
      icons();
      if (focusKind) f.querySelector(`[data-kind="${focusKind}"]`)?.focus();
    };
    const keep = () => {   // what was typed survives a redraw (another kind, another level)
      if (!form.kind) return;
      form.name = f.querySelector("[name=name]")?.value ?? form.name;
      form.addons = new Set([...f.querySelectorAll("input[name=addons]:checked")].map((i) => i.value));
      form.expires = f.querySelector("[name=expires]")?.value ?? form.expires;
    };
    draw("");
    f.querySelector('[data-kind]:not([disabled])')?.focus();
    f.addEventListener("click", (e) => {
      const k = e.target.closest("[data-kind]");
      if (k && !k.disabled) { keep(); form.kind = k.dataset.kind; if (form.kind !== "cloud") form.expires = ""; draw(form.kind); return; }
      const lvl = e.target.closest("[data-level]");
      if (lvl) {
        keep();
        form.level = lvl.dataset.level;
        f.querySelector("[data-level-box]").innerHTML = levelPick(form.level);
        f.querySelector(`[data-level="${form.level}"]`)?.focus();
      }
    });
    f.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!form.kind) return;
      keep();
      const body = createBody({ ...form, addons: [...form.addons] }, S.cloud);
      const btn = f.querySelector("[type=submit]");
      btn.disabled = true;
      const r = await request("POST", "/api/connector/apps", body);
      btn.disabled = false;
      if (r.status !== 201) { showErrors(f, errorOf(r.status, r.body)); return; }
      created = r.body;
      const card = $("cn-modal").querySelector(".cn-dialog");
      card.innerHTML = `<h3 id="cn-add-title">Connect ${esc(created.app.name)}</h3>${tokenHtml(created, location.origin)}`;
      card.querySelector("[data-close]")?.focus();
      load();
    });
  }

  function removeDialog(app) {
    openModal(`<div class="ibx-modal-card dev-dialog" role="alertdialog" aria-modal="true" aria-labelledby="cn-rm-title">
      <h3 id="cn-rm-title">Remove ${esc(app.name)}?</h3>
      <p class="dev-note">Its key stops working at once, its requests still waiting for you are dropped, and its record is deleted. To use Dana from it again, add it again.</p>
      <div class="ibx-btns dev-end"><button type="button" class="btn-text" data-close autofocus>Cancel</button>
        <button type="button" class="btn-primary danger" data-confirm>Remove</button></div></div>`);
    $("cn-modal").querySelector("[data-confirm]").addEventListener("click", async () => {
      const r = await request("DELETE", `/api/connector/apps/${encodeURIComponent(app.id)}`);
      if (r.status !== 200 && r.status !== 404) { $("cn-modal").querySelector(".dev-note").textContent = errorOf(r.status, r.body).text; return; }
      closeModal();
      S.open = null;
      toast(`${app.name} removed`);
      load();
    });
  }

  async function copy(btn) {
    const code = btn.parentElement.querySelector("code");
    if (!code) return;
    try {
      await navigator.clipboard.writeText(code.textContent);
      btn.textContent = "Copied";
      setTimeout(() => { btn.textContent = "Copy"; }, 2000);
    } catch (_) {
      const range = document.createRange();
      range.selectNodeContents(code);
      const sel = getSelection();
      sel.removeAllRanges();
      sel.addRange(range);
    }
  }

  // ---------------------------------------------------------------- held calls

  async function answer(id, approve) {
    S.answers[id] = { busy: true };
    render();
    // Only the card's yes approves, and it acts once the whole text shows (approvalHtml): `read` says so.
    const r = await request("POST", `/api/connector/held/${encodeURIComponent(id)}`,
                            approve ? { action: "approve", read: true } : { action: "deny" });
    S.answers[id] = answerText(r.status, r.body);
    render();
    $("cn-list")?.querySelector(`[data-held-done="${CSS.escape(id)}"], [data-held="${CSS.escape(id)}"] [data-approve="yes"]`)?.focus?.();
  }

  // ---------------------------------------------------------------- the switch (admins)

  async function pauseAll(on, input) {
    if (S.switching) return;
    S.switching = true;
    input.disabled = true;
    const r = await request("PUT", "/api/connector/state", { paused: on });
    S.switching = false;
    if (r.status === 200) {
      S.state = r.body;
      S.paused = Boolean(r.body.paused);
      toast(on ? "Every connected app is paused" : "Connected apps can use Dana again");
      load();
      return;
    }
    input.checked = !on;
    input.disabled = false;
    toast(errorOf(r.status, r.body).text);
  }

  // ---------------------------------------------------------------- wiring

  $("cn-add")?.addEventListener("click", addDialog);
  $("cn-refresh")?.addEventListener("click", () => { load(); if (S.open) loadCalls(false); });
  $("cn-back")?.addEventListener("click", () => { if (S.open) openApp(null); else window.danaSwitchTab?.("settings"); });
  $("cn-list")?.addEventListener("click", (e) => {
    const t = e.target;
    if (t.closest("[data-retry]")) { load(); return; }
    if (t.closest("[data-add-empty]")) { addDialog(); return; }
    const open = t.closest("[data-open]");
    if (open) { openApp(open.dataset.open); return; }
    const yes = t.closest("[data-approve]");
    const card = t.closest("[data-held]");
    if (yes && card) { answer(card.dataset.held, yes.dataset.approve === "yes"); return; }
    const lvl = t.closest("[data-level]");
    if (lvl) { const f = readForm(); f.level = lvl.dataset.level; S.form = f; render(); $("cn-list").querySelector(`[data-level="${lvl.dataset.level}"]`)?.focus(); return; }
    const toggle = t.closest("[data-call-toggle]");
    if (toggle) {
      const id = toggle.dataset.callToggle;
      if (S.openCalls.has(id)) S.openCalls.delete(id); else S.openCalls.add(id);
      renderCalls();
      $("cn-calls")?.querySelector(`[data-call-toggle="${CSS.escape(id)}"]`)?.focus();
      return;
    }
    if (t.closest("[data-more-calls]")) { loadCalls(true); return; }
    if (t.closest("[data-refused]")) { S.refusedOpen = !S.refusedOpen; render(); $("cn-list")?.querySelector("[data-refused]")?.focus(); return; }
    const act = t.closest("[data-act]");
    const app = appOf(S.open);
    if (!act || !app) return;
    if (act.dataset.act === "renew") {
      const r = renewal(app, S.cloud);
      if (r) patchApp(app, r.body, "renew").then((ok) => ok && toast(`${app.name} renewed until ${r.until}`));
    } else if (act.dataset.act === "pause") patchApp(app, { state: "paused" }, "state").then((ok) => ok && toast(`${app.name} paused`));
    else if (act.dataset.act === "resume") patchApp(app, { state: "on" }, "state").then((ok) => ok && toast(`${app.name} resumed`));
    else if (act.dataset.act === "remove") removeDialog(app);
  });
  $("cn-list")?.addEventListener("change", (e) => {
    const all = e.target.closest("[data-pause-all]");
    if (all) { pauseAll(all.checked, all); return; }
    const sw = e.target.closest("[data-allow]");
    const app = appOf(S.open);
    if (sw && app) setAllowed(app, sw.dataset.allow, sw.checked, sw);
  });
  $("cn-list")?.addEventListener("submit", (e) => {
    if (e.target.id !== "cn-edit") return;
    e.preventDefault();
    save();
  });
  $("cn-modal")?.addEventListener("click", (e) => {
    if (e.target.id === "cn-modal" || e.target.closest("[data-close]")) { closeModal(); return; }
    const c = e.target.closest("[data-copy]");
    if (c) copy(c);   // the Add form's own clicks (where it runs, the level) are its own listener's
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !$("cn-modal")?.classList.contains("hidden")) closeModal();
  });

  window.DanaConnector = {
    show() { S.visible = true; load(); },
    hide() { S.visible = false; S.held = []; S.answers = {}; if (!$("cn-modal")?.classList.contains("hidden")) closeModal(); },
  };
  if (location.hash === "#connector") setTimeout(() => window.danaSwitchTab?.("connector"), 0);
})();
