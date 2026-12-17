/* Connected apps — other assistants (Claude, Claude Code) that use this user's Dana, what each may do and has done.
 *
 *   GET    /api/connector/apps                  {apps, choices, levels, path}: mine, and the add-ons I may give one
 *   POST   /api/connector/apps                  {name, addons, level, expires_at?} → 201 {app, token, path} (token once)
 *   PATCH  /api/connector/apps/{id}             {name?, addons?, level?, allowed?, state?, expires_at?} → {app}
 *   DELETE /api/connector/apps/{id}             its token stops working at once
 *   GET    /api/connector/apps/{id}/calls       {calls, next}: its record, newest first (?before=next)
 *   GET    /api/connector/held                  {held}: the calls waiting for my OK, each with its approval card
 *   POST   /api/connector/held/{id}             {action: approve | deny} → {held}; 409 {error: "decided", held}
 *
 * The page is the Devices page's sibling (both say what can reach my Dana) and follows the Add-ons page for one
 * item: the list (Waiting for you on top when a call waits, then the apps), and opening an app shows its view in
 * place (the header names it, the back arrow returns to the list): its settings, what it may do (core's own tools,
 * then by add-on, each with the server's line on what it touches; the "without asking" switch on the tools whose
 * payload says `allowable`), Pause / Resume, Remove, then its record (the server's tool titles). Add is a dialog
 * that shows the new token once, with the steps for Claude and Claude Code; closing it drops the token. The waiting
 * calls are the shared approval card, the view Now draws for the same call (DanaCards.approvalView of the card,
 * approvalHtml; app-cards-core.js): the card's question names the app that asks.
 * Server side: core/connector/api.py, server/docs/connector.md ("The page").
 *
 * Two parts: DanaConnectorCore (pure: words, view models, request bodies, error and answer text, the HTML of the
 * parts tested by test_web_connector.mjs against tests/fixtures/connector_web.json) and the controller below it
 * (window.DanaConnector = {show, hide}; app-nav.js calls them on tab switches).
 */
(() => {
  "use strict";

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const G = typeof window !== "undefined" ? window : globalThis;

  const LEVELS = [
    { id: "read", label: "Reads only", help: "It can look things up. It cannot change anything." },
    { id: "act", label: "Reads and acts", help: "It can also make changes, each with Undo; anything that reaches outside Dana waits for your OK." },
  ];
  const levelLabel = (id) => (LEVELS.find((l) => l.id === id) || { label: id }).label;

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

  /** An app's state as a word and its tone: on, paused, expired. */
  function stateOf(app) {
    if (app.expired) return { key: "expired", label: "Expired" };
    if (app.state === "paused") return { key: "paused", label: "Paused" };
    return { key: "on", label: "On" };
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

  /** A row of the list: {id, name, state, sees ("Tasks, Lab" or "No add-ons"), level, used ("Used 4 min ago"),
   *  counts ("25 calls today", or "" with none)}. Where from and the week's count are on the app's own view. */
  function appRow(app, choices, now) {
    const titles = addonTitles(app, choices);
    const today = Number(app.calls_today || 0);
    return { id: app.id, name: app.name, state: stateOf(app), sees: titles.length ? titles.join(", ") : "No add-ons",
             level: levelLabel(app.level), used: usedLine(app, now, true),
             counts: today ? `${today} call${today === 1 ? "" : "s"} today` : "" };
  }

  /** What a tool does, in words: reads; changes, with Undo; asks you first (it may be allowed without asking);
   *  always asks you first (it sends, deletes, or must ask every time: never allowed). Core's one tool that acts
   *  (asking Dana) runs Dana with the app's own tools only, and what it would do outside Dana asks you first. */
  function classWords(tool, core) {
    if (tool.class === "read") return "Reads";
    if (tool.class === "change") return "Changes, with Undo";
    if (tool.class === "outside" && core) return "Dana answers with this app's tools only; anything outside Dana asks you first";
    if (tool.class === "outside" && tool.allowable) return "Asks you first";
    return "Always asks you first";
  }

  /** What the app may do: core's own tools, then its add-ons', each [{addon, core, title, about, tools: [{name,
   *  title, words, switch, allowed}]}]. At level `read` only the reading tools exist for it. The switch only on an
   *  allowable tool at level `act`. */
  function toolsView(app, choices) {
    const allowed = new Set(app.allowed || []);
    const groups = [...coreChoices(choices),
                    ...(app.addons || []).map((a) => addonChoices(choices).find((c) => c.addon === a)).filter(Boolean)];
    return groups.map((c) => ({
      addon: c.addon, core: Boolean(c.core), title: c.title, about: c.about || "",
      tools: (c.tools || []).filter((t) => app.level === "act" || t.class === "read").map((t) => ({
        name: t.name, title: t.title, words: classWords(t, c.core),
        switch: !c.core && app.level === "act" && t.class === "outside" && Boolean(t.allowable), allowed: allowed.has(t.name),
      })),
    }));
  }

  /** The PATCH body that lets a tool run without asking (or asks again): the app's whole `allowed` list. */
  function allowBody(app, name, on) {
    const list = (app.allowed || []).filter((n) => n !== name);
    if (on) list.push(name);
    return { allowed: list };
  }

  /** The POST body for a new app from the form: {name, addons, level, expires_at?}; reads only unless chosen. */
  function createBody(form) {
    const f = form || {};
    const body = { name: String(f.name || "").trim(), addons: [...(f.addons || [])], level: f.level === "act" ? "act" : "read" };
    if (f.expires) body.expires_at = String(f.expires);
    return body;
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
    if ((form.expires || "") !== was) out.expires_at = form.expires || null;
    return out;
  }

  /** The two clients people use, for a new app: the address and what to type. */
  function clientSteps(origin, path, token) {
    const address = `${String(origin || "").replace(/\/$/, "")}${path || "/mcp"}`;
    return {
      address,
      claude: ["Open Claude's Settings, then Connectors.", "Choose Add custom connector.",
               `Give it a name and the address ${address}.`,
               'For sign-in choose "API key" and paste the token.'],
      claudeNote: "Claude calls Dana from Anthropic's servers, so this works only where Dana has a public HTTPS address. Claude Code on your own network needs none.",
      claudeCode: `claude mcp add --transport http dana ${address} --header "Authorization: Bearer ${token}"`,
    };
  }

  const FIELD_WORDS = { name: "The name", addons: "The add-ons", level: "The level", allowed: "Without asking",
                        expires_at: "The end date", state: "The state", action: "The answer" };

  /** A failed request in words, and the field it belongs to: {field, text}. 400 invalid: the server's sentence at
   *  its field; 404: the app is gone; anything else: one sentence. */
  function errorOf(status, body) {
    const b = body || {};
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

  /** A row of the record: {id, when, title (the server's; a tool no longer offered by its name), hint (what it was
   *  about: argHint), outcome, tone, args ([label, value] pairs, maybe none)}. */
  function callRow(call, now) {
    const title = call.title || sentenceCase(call.tool);
    const args = argFacts(call.arguments);
    const hint = argHint(call.arguments);
    const tone = call.outcome === "held" ? "needs" : ["failed", "refused"].includes(call.outcome) ? "bad"
      : ["ran", "approved"].includes(call.outcome) ? "ok" : "";
    return { id: call.id, when: timeWords(call.at, now), title, hint, outcome: outcomeWords(call.outcome), tone, args };
  }

  // ---------------------------------------------------------------- HTML (pure)

  const section = (title, body, { meta = "", warm = false, support = "", attrs = "" } = {}) =>
    `<section class="dn-section cn-sec"${attrs}><div class="dn-section-head"><h2 class="dn-section-title">${esc(title)}</h2>${meta ? `<span class="dn-section-meta${warm ? " warm" : ""}">${esc(meta)}</span>` : ""}</div>
      ${support ? `<p class="dn-support cn-support">${support}</p>` : ""}${body}</section>`;

  /** The list: one row per app (name; what it sees · level; last used · counts; its state at the end). */
  function listHtml(apps, choices, now) {
    if (!apps.length) {
      return `<div class="dn-empty"><span>Add Claude or Claude Code here to let it use your Dana.</span>
        <button class="btn-tonal" data-add-empty><i data-lucide="plus"></i>Add a connected app</button></div>`;
    }
    return section("Your connected apps", `<div class="dn-group">${apps.map((a) => {
      const r = appRow(a, choices, now);
      return `<button class="dn-item cn-row${r.state.key === "on" ? "" : " off"}" data-open="${esc(r.id)}">
        <span class="dn-item-lead"><i data-lucide="plug"></i></span>
        <span class="dn-item-text"><span class="dn-item-title" dir="auto">${esc(r.name)}</span>
          <span class="dn-item-sub">${esc(r.level)} · ${esc(r.sees)}</span>
          <span class="dn-item-sub cn-meta">${esc([r.used, r.counts].filter(Boolean).join(" · "))}</span></span>
        <span class="dn-item-trail"><span class="cn-state ${r.state.key}">${esc(r.state.label)}</span><i data-lucide="chevron-right" class="cn-chev"></i></span></button>`;
    }).join("")}</div>`, { meta: String(apps.length) });
  }

  /** What it may do: core's own tools, then by add-on, each with the line on what it touches; a switch on the
   *  tools it may run without asking. */
  function toolsHtml(app, choices) {
    const groups = toolsView(app, choices);
    const any = groups.some((g) => g.tools.some((t) => t.switch));
    const none = !groups.some((g) => !g.core);
    const body = groups.map((g) => `<div class="cn-tools"><h3 class="cn-tools-title">${esc(g.title)}</h3>${g.about ? `<p class="dn-support cn-support">${esc(g.about)}</p>` : ""}<div class="dn-group">${g.tools.map((t) => `
      <div class="dn-item cn-tool"><span class="dn-item-text"><span class="dn-item-title">${esc(t.title)}</span>
        <span class="dn-item-sub">${esc(t.words)}${t.switch && t.allowed ? " · runs without asking" : ""}</span></span>
        ${t.switch ? `<span class="dn-item-trail"><label class="cn-allow"><span>Without asking</span><input type="checkbox" class="nt-switch" role="switch" data-allow="${esc(t.name)}"${t.allowed ? " checked" : ""} aria-label="${esc(t.title)} without asking"></label></span>` : ""}
      </div>`).join("")}</div></div>`).join("");
    const support = none ? "It sees none of your add-ons."
      : any ? "Without asking: the app may do that whenever it wants, without your OK each time. Leave it off and each call waits for you here and on your phone." : "";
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

  /** The waiting calls: the shared approval card each, or the line saying what happened to it. */
  function heldHtml(held, answers) {
    if (!held.length) return "";
    const cards = G.DanaCards;
    const waiting = held.filter((h) => !answers[h.id] || !answers[h.id].done).length;
    return section("Waiting for you", `<div class="cn-held">${held.map((h) => {
      const a = answers[h.id];
      if (a && a.done) return `<p class="itg-status ${esc(a.tone)}" role="status" tabindex="-1" data-held-done="${esc(h.id)}">${esc(a.text)}</p>`;
      return `<div data-held="${esc(h.id)}">${cards.approvalHtml(heldView(h), { id: `cn-held-${String(h.id).replace(/[^\w-]/g, "")}`,
        busy: Boolean(a && a.busy), error: a && !a.busy ? a.text : "" })}</div>`;
    }).join("")}</div>`, { meta: waiting ? String(waiting) : "", warm: true });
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

  /** The level as a segmented control with the chosen one's sentence under it. */
  function levelPick(level) {
    return `<div class="dn-seg cn-level" role="radiogroup" aria-label="Level">${LEVELS.map((l) =>
      `<button type="button" class="dn-seg-btn${l.id === level ? " active" : ""}" role="radio" data-level="${l.id}" aria-checked="${l.id === level}">${esc(l.label)}</button>`).join("")}</div>
      <p class="dev-note cn-level-help">${esc((LEVELS.find((l) => l.id === level) || LEVELS[0]).help)}</p>`;
  }

  /** The new app's token, once, with the steps for Claude and Claude Code. */
  function tokenHtml(created, origin) {
    const s = clientSteps(origin, created.path, created.token);
    return `<p class="dev-note"><strong dir="auto">${esc(created.app.name)}</strong> is ready. Copy its token now: Dana shows it only this once, and a lost token means removing the app and adding it again.</p>
      <div class="cn-code"><code dir="ltr" data-token>${esc(created.token)}</code><button type="button" class="btn-tonal" data-copy="token">Copy</button></div>
      <h4 class="cn-step-title">In Claude</h4>
      <ol class="cn-steps">${s.claude.map((l) => `<li>${esc(l)}</li>`).join("")}</ol>
      <div class="cn-code"><code dir="ltr" data-address>${esc(s.address)}</code><button type="button" class="btn-tonal" data-copy="address">Copy</button></div>
      <p class="dev-note">${esc(s.claudeNote)}</p>
      <h4 class="cn-step-title">In Claude Code</h4>
      <p class="dev-note">Run this in a terminal:</p>
      <div class="cn-code"><code dir="ltr" data-command>${esc(s.claudeCode)}</code><button type="button" class="btn-tonal" data-copy="command">Copy</button></div>
      <div class="ibx-btns dev-end"><button type="button" class="btn-primary" data-close>Done</button></div>`;
  }

  const core = {
    LEVELS, OUTCOMES, levelLabel, outcomeWords, stateOf, addonTitles, usedLine, countsLine, appRow,
    classWords, toolsView, allowBody, argFacts, argHint, createBody, changesBody, clientSteps, errorOf, heldView,
    answerText, callRow, listHtml, toolsHtml, callsHtml, heldHtml, addonPicks, levelPick, tokenHtml, dateWords,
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
    const [apps, held] = await Promise.all([request("GET", "/api/connector/apps"), request("GET", "/api/connector/held")]);
    if (mine !== seq) return;
    if (apps.status !== 200) { S.error = errorOf(apps.status, apps.body).text; render(); return; }
    S.error = "";
    S.apps = apps.body.apps || [];
    S.choices = apps.body.choices || [];
    S.path = apps.body.path || "/mcp";
    if (held.status === 200) {
      // The server's waiting calls; one answered here stays as the line saying what happened while the page shows.
      const fresh = held.body.held || [];
      const answered = S.held.filter((h) => S.answers[h.id] && S.answers[h.id].done && !fresh.some((f) => f.id === h.id));
      S.held = [...fresh, ...answered];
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
      el.innerHTML = heldHtml(S.held, S.answers) + listHtml(S.apps, S.choices, Date.now());
    }
    icons();
  }

  function detailHtml(app) {
    const st = stateOf(app);
    const form = S.form || { name: app.name, addons: new Set(app.addons), level: app.level,
                             expires: app.expires_at ? String(app.expires_at).slice(0, 10) : "" };
    S.form = form;
    const err = (f) => `<div class="dev-error" role="alert" data-error-for="${f}">${esc(S.errors[f] || "")}</div>`;
    const note = app.expired ? `<div class="itg-status bad" role="status">Its end date has passed, so it can no longer use Dana. Set a later date or clear it, then save.</div>`
      : app.state === "paused" ? `<div class="itg-status" role="status">Paused: it cannot use Dana until you resume it.</div>` : "";
    const settings = section("Settings", `<div class="dn-group"><form class="itg-form" id="cn-edit" novalidate>
        <div class="itg-field"><label class="itg-flabel" for="cn-name">Name</label>
          <input class="settings-input" id="cn-name" name="name" maxlength="60" value="${esc(form.name)}" dir="auto" autocomplete="off">${err("name")}</div>
        <div class="itg-field"><span class="itg-flabel">Add-ons it may see</span>${addonPicks(S.choices, form.addons, S.errors.addons)}</div>
        <div class="itg-field"><span class="itg-flabel">Level</span>${levelPick(form.level)}${err("level")}</div>
        <div class="itg-field"><label class="itg-flabel" for="cn-expires">Ends on <span class="itg-set">optional</span></label>
          <input class="settings-input cn-date" id="cn-expires" name="expires" type="date" value="${esc(form.expires)}">
          <span class="itg-help">After this day it stops working, as if paused. Leave it empty to keep it until you remove it.</span>${err("expires_at")}</div>
        ${err("")}
        <div class="itg-actions"><button type="submit" class="btn-primary"${S.busy ? " disabled" : ""}>${S.busy === "save" ? "Saving…" : "Save"}</button></div>
      </form></div>`);
    // An expired app has nothing to pause: its note says how to bring it back.
    const actions = `<div class="itg-actions cn-actions">
        ${app.expired ? "" : app.state === "paused" ? `<button class="btn-tonal" data-act="resume"${S.busy ? " disabled" : ""}><i data-lucide="play"></i>Resume</button>`
          : `<button class="btn-tonal" data-act="pause"${S.busy ? " disabled" : ""}><i data-lucide="pause"></i>Pause</button>`}
        <button class="btn-ghost-danger" data-act="remove"${S.busy ? " disabled" : ""}>Remove</button></div>`;
    return `<div class="itg-detail cn-detail" data-detail="${esc(app.id)}">
      <header class="itg-hero"><span class="itg-icon big"><i data-lucide="plug"></i></span>
        <div class="itg-hero-text"><p>${esc(levelLabel(app.level))} · ${esc(addonTitles(app, S.choices).join(", ") || "No add-ons")}</p>
          <span class="itg-hero-meta"><span class="cn-state ${st.key}">${esc(st.label)}</span><span class="itg-row-meta">${esc(usedLine(app, Date.now()))}${app.expires_at ? ` · ${app.expired ? "ended" : "ends"} ${esc(dateWords(app.expires_at))}` : ""}</span></span></div></header>
      ${actions}${note}
      ${section("Its record", `<div id="cn-calls"></div>`, { meta: countsLine(app), support: "What it did, newest first. Open one to see what it sent." })}
      ${toolsHtml(app, S.choices)}${settings}
    </div>`;
  }

  function renderCalls() {
    const el = $("cn-calls");
    if (!el) return;
    const now = Date.now();
    el.innerHTML = (S.callsError ? `<p class="itg-status bad" role="status">${esc(S.callsError)}</p>` : "")
      + callsHtml(S.calls.map((c) => callRow(c, now)), S.openCalls)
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

  function addDialog() {
    const form = { name: "", addons: new Set(), level: "read", expires: "" };
    openModal(`<div class="ibx-modal-card dev-dialog cn-dialog" role="dialog" aria-modal="true" aria-labelledby="cn-add-title">
      <h3 id="cn-add-title">Add a connected app</h3>
      <form class="dev-form" id="cn-add-form" novalidate>
        <label class="settings-label" for="cn-new-name">Name</label>
        <input class="settings-input" id="cn-new-name" name="name" maxlength="60" placeholder="Claude, or Claude Code on the laptop" dir="auto" autocomplete="off" autofocus>
        <div class="dev-error" role="alert" data-error-for="name"></div>
        <span class="settings-label">Add-ons it may see</span>
        ${addonPicks(S.choices, form.addons, "")}
        <span class="settings-label">Level</span>
        <div data-level-box>${levelPick(form.level)}</div>
        <div class="dev-error" role="alert" data-error-for="level"></div>
        <div class="dev-error" role="alert" data-error-for=""></div>
        <div class="ibx-btns dev-end"><button type="button" class="btn-text" data-close>Cancel</button>
          <button type="submit" class="btn-primary">Add</button></div>
      </form></div>`);
    const f = $("cn-add-form");
    f.dataset.level = "read";
    f.addEventListener("submit", async (e) => {
      e.preventDefault();
      const body = createBody({ name: f.querySelector("[name=name]").value,
                                addons: [...f.querySelectorAll("input[name=addons]:checked")].map((i) => i.value),
                                level: f.dataset.level });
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
      <p class="dev-note">Its token stops working at once, its requests still waiting for you are dropped, and its record is deleted. To use Dana from it again, add it again.</p>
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
    const r = await request("POST", `/api/connector/held/${encodeURIComponent(id)}`, { action: approve ? "approve" : "deny" });
    S.answers[id] = answerText(r.status, r.body);
    render();
    $("cn-list")?.querySelector(`[data-held-done="${CSS.escape(id)}"], [data-held="${CSS.escape(id)}"] [data-approve="yes"]`)?.focus?.();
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
    const act = t.closest("[data-act]");
    const app = appOf(S.open);
    if (!act || !app) return;
    if (act.dataset.act === "pause") patchApp(app, { state: "paused" }, "state").then((ok) => ok && toast(`${app.name} paused`));
    else if (act.dataset.act === "resume") patchApp(app, { state: "on" }, "state").then((ok) => ok && toast(`${app.name} resumed`));
    else if (act.dataset.act === "remove") removeDialog(app);
  });
  $("cn-list")?.addEventListener("change", (e) => {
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
    if (c) { copy(c); return; }
    const lvl = e.target.closest("[data-level]");
    const f = $("cn-add-form");
    if (lvl && f) {
      f.dataset.level = lvl.dataset.level;
      f.querySelector("[data-level-box]").innerHTML = levelPick(lvl.dataset.level);
      f.querySelector(`[data-level="${lvl.dataset.level}"]`)?.focus();
    }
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
