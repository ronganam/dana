/* A prepared answer (docs/now.md, "The draft block"): a text the user can change and send with one tap, drawn on the
 * day's Open loops card (static/app-now.js) and on the Open loops page (addons/phone/web/loops.js).
 *
 * A host puts DanaDraft.html(block) in its HTML; this file keeps what the user typed, by question, whatever is redrawn
 * around it, and does the rest: the switch between two answers, Send, Write another.
 *
 *   POST /api/now/act {id: "loop:<id>", action: "send_draft", args: {loop_id, text, made_at}}  → {ok, message}
 *                                       action: "redraft",    args: {loop_id}                  → {ok, message, block}
 *   POST /api/chat/context {kind: "loop", id} → {session_id}: "Ask Dana to find it", when something is missing
 *   refused: {ok: false, error, code: "answered" | "moved_on" (block: the answer as it is now) | "maybe_sent", block?}
 *
 * After each answer of the server the document gets a "dana:draft" event {loopId, outcome: "sent" | "answered" |
 * "gone" | "changed", message}: the host reads its data again (and says the message, unless it is "changed").
 * Nothing is sent by a key: Send is a button. */
(() => {
  "use strict";

  const MAX_TEXT = 4000;           // addons/phone/drafts.py, MAX_TEXT
  const FIND = "Find what's missing and write my answer";
  const drafts = new Map();        // loop id → {block, picked, texts: [typed text or undefined], busy, error, reread}
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const optionsOf = (b) => (Array.isArray(b.options) ? b.options.filter((o) => o && typeof o.text === "string") : []);

  /** What is on screen for a block: the answer picked, the text in the field and whether the user changed it. */
  function view(d) {
    const options = optionsOf(d.block);
    const own = options[d.picked] ? options[d.picked].text : "";
    const typed = d.texts[d.picked];
    const text = typed === undefined ? own : typed;
    return { options, text, changed: typed !== undefined && typed !== own, canSend: Boolean(text.trim()) && !d.busy };
  }

  /** The state for a block the server gave: a newer answer takes the place of the one there, except words the user
   *  typed, which stay; an older one (a poll that was on its way) changes nothing. */
  function take(d, block) {
    if (!d) return { block, picked: 0, texts: [], busy: "", error: "" };
    if (d.block.made_at === block.made_at || Date.parse(block.made_at) < Date.parse(d.block.made_at)) return d;
    const now = view(d);
    return { ...d, block, picked: 0, texts: now.changed ? [now.text] : [] };
  }

  /** The state after the server answered `kind` ("send" | "more"), and what the host is told (null: nothing). */
  function outcome(d, kind, status, body) {
    const ok = status === 200 && body && body.ok !== false;
    const said = (body && (body.error || body.message)) || "";
    const idle = { ...d, busy: "", error: "" };
    if (ok && kind === "send") return { state: null, tell: { outcome: "sent", message: said || "Sent" } };
    if (ok) return { state: body.block ? take({ ...idle, texts: [] }, body.block) : idle, tell: { outcome: "changed", message: "" } };
    if (body && body.code === "answered") return { state: null, tell: { outcome: "answered", message: said } };
    if (status === 404) return { state: null, tell: { outcome: "gone", message: said || "This question is gone." } };
    // Without Dana's own word (a connection that broke, a proxy's error) nobody knows whether it left.
    const failed = { ...idle, error: said || (kind !== "send" ? "It didn't work. Try again." : status && status < 500 ? `It could not be sent (${status}).`
      : "Dana did not answer. It may have been sent. Look in the chat first.") };
    if (body && body.code === "moved_on" && body.block) return { state: take(failed, body.block), tell: { outcome: "changed", message: "" } };
    return { state: failed, tell: null };
  }

  function draw(d) {
    const v = view(d);
    const b = d.block;
    const busy = d.busy ? ' aria-disabled="true"' : "";   // not `disabled`: the keyboard stays on the button pressed
    const id = `dn-draft-${String(b.loop_id).replace(/[^a-zA-Z0-9_-]/g, "_")}`;
    const seg = v.options.length > 1 ? `<div class="dn-seg" role="group" aria-label="Which answer">${v.options.map((o, i) =>
      `<button type="button" class="dn-seg-btn" data-draft-pick="${i}" aria-pressed="${i === d.picked}"${busy}><span dir="auto">${esc(o.label || i + 1)}</span></button>`).join("")}</div>` : "";
    const missing = (b.missing || []).filter(Boolean);
    return `<div class="dn-draft" data-draft="${esc(b.loop_id)}"${d.busy ? ' aria-busy="true"' : ""}>
      <div class="dn-draft-head"><label class="dn-draft-to" for="${id}">To <bdi>${esc(b.to)}</bdi> on ${esc(b.app)}</label>${seg}</div>
      <textarea class="form-control" id="${id}" dir="auto" rows="2" maxlength="${MAX_TEXT}" data-draft-text${d.busy ? " readonly" : ""}>${esc(v.text)}</textarea>
      ${b.note ? `<p class="dn-draft-note" dir="auto">${esc(b.note)}</p>` : ""}
      ${missing.length ? `<p class="dn-draft-missing">You need to add: <bdi>${missing.map(esc).join("</bdi>, <bdi>")}</bdi></p>` : ""}
      <p class="dn-draft-err" role="alert"${d.error ? "" : " hidden"}>${esc(d.error)}</p>
      <div class="dn-draft-acts"><button type="button" class="dn-pill solid" data-draft-send${busy || (v.canSend ? "" : " disabled")}>${d.busy === "send" ? "Sending…" : "Send"}</button>
        <button type="button" class="btn-text" data-draft-more${busy}>${d.busy === "more" ? "Writing…" : "Write another"}</button>
        ${missing.length ? `<button type="button" class="btn-text" data-draft-find${busy}>${d.busy === "find" ? "Opening…" : "Ask Dana to find it"}</button>` : ""}</div>
    </div>`;
  }

  /** The HTML of a `draft` block, with what the user typed in it so far. */
  function html(block) {
    if (!block || !block.loop_id || !optionsOf(block).length) return "";
    const d = { ...take(drafts.get(block.loop_id), block), reread: false };
    drafts.set(block.loop_id, d);
    return draw(d);
  }

  const boxOf = (id) => [...document.querySelectorAll("[data-draft]")].filter((el) => el.dataset.draft === id);

  function redraw(id) {
    const d = drafts.get(id);
    for (const el of boxOf(id)) {
      const at = spot(document.activeElement);
      if (d) el.outerHTML = draw(d); else el.remove();
      if (d && at && at.id === id) focus(at);
    }
  }

  /** Where the keyboard is inside a draft: {id, sel, from, to}; null anywhere else. */
  function spot(el) {
    const box = el && el.closest ? el.closest("[data-draft]") : null;
    if (!box) return null;
    const name = ["data-draft-text", "data-draft-send", "data-draft-more", "data-draft-find", "data-draft-pick"].find((a) => el.hasAttribute(a));
    if (!name) return null;
    return { id: box.dataset.draft, sel: name === "data-draft-pick" ? `[${name}="${el.dataset.draftPick}"]` : `[${name}]`,
             from: el.selectionStart, to: el.selectionEnd, top: el.scrollTop };
  }

  /** Puts the keyboard back where `spot` found it, after a redraw. False when that draft is no longer there. */
  function focus(at) {
    const box = boxOf(at.id)[0];
    const el = box && (box.querySelector(`${at.sel}:not(:disabled)`) || box.querySelector("[data-draft-text]"));
    if (!el) return false;
    el.focus({ preventScroll: true });
    if (at.from !== undefined && el.setSelectionRange) { el.setSelectionRange(at.from, at.to); el.scrollTop = at.top; }
    return true;
  }

  /** The user is writing in one of these blocks and none of them changed: a redraw around it can wait (replacing a field
   *  under someone's fingers breaks off what they compose). */
  function typing(root, blocks) {
    const at = document.activeElement;
    if (!root || !at || !root.contains(at) || !at.hasAttribute("data-draft-text")) return false;
    const id = at.closest("[data-draft]").dataset.draft;
    const b = blocks.find((x) => x && x.loop_id === id);
    return Boolean(b && drafts.get(id) && !drafts.get(id).reread && take(drafts.get(id), b) === drafts.get(id));
  }

  async function ask(id, kind) {
    const d = drafts.get(id);
    if (!d || d.busy) return;
    const { text, canSend } = view(d);
    if (kind === "send" && !canSend) return;
    drafts.set(id, { ...d, busy: kind, error: "" });
    redraw(id);
    const args = kind === "send" ? { loop_id: id, text, made_at: d.block.made_at } : { loop_id: id };
    let status = 0;
    let body = null;
    try {
      const r = await fetch("/api/now/act", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: `loop:${id}`, action: kind === "send" ? "send_draft" : "redraft", args }) });
      status = r.status;
      body = await r.json();
    } catch (_) { /* no connection, or no JSON: said by the status */ }
    const out = outcome(drafts.get(id) || d, kind, status, body);
    // What the host reads next has to be drawn (the message they added), also when the user is back in the field.
    if (out.state) drafts.set(id, { ...out.state, reread: Boolean(out.tell) }); else drafts.delete(id);
    if (out.state) redraw(id);
    if (out.tell) document.dispatchEvent(new CustomEvent("dana:draft", { detail: { loopId: id, ...out.tell } }));
  }

  /** The chat about the question, where Dana looks for what is missing. */
  async function find(id) {
    const d = drafts.get(id);
    if (!d || d.busy) return;
    drafts.set(id, { ...d, busy: "find", error: "" });
    redraw(id);
    let sid = "";
    try {
      const r = await fetch("/api/chat/context", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ kind: "loop", id }) });
      sid = r.ok ? (await r.json()).session_id : "";
    } catch (_) { /* said below */ }
    drafts.set(id, { ...(drafts.get(id) || d), busy: "", error: sid ? "" : "The chat didn't open. Try again." });
    redraw(id);
    if (sid) globalThis.danaOpenSession(sid, FIND);
  }

  if (typeof document !== "undefined") {
    document.addEventListener("input", (e) => {
      const field = e.target.closest && e.target.closest("[data-draft-text]");
      if (!field) return;
      const box = field.closest("[data-draft]");
      const d = drafts.get(box.dataset.draft);
      if (!d) return;
      d.texts[d.picked] = field.value;
      box.querySelector("[data-draft-send]").disabled = !view(d).canSend;
    });
    document.addEventListener("click", (e) => {
      const b = e.target.closest && e.target.closest("[data-draft] button");
      if (!b || b.disabled) return;
      const id = b.closest("[data-draft]").dataset.draft;
      if (b.dataset.draftPick !== undefined) {
        const d = drafts.get(id);
        if (d && !d.busy) { d.picked = Number(b.dataset.draftPick); redraw(id); }
      } else if (b.hasAttribute("data-draft-find")) find(id);
      else ask(id, b.hasAttribute("data-draft-send") ? "send" : "more");
    });
  }

  globalThis.DanaDraft = { html, spot, focus, typing, take, view, outcome };
})();
