/* Profile — the signed-in user's languages and currency, on the Settings screen.
 *
 *   GET /api/profile   {languages, currency, own: {languages, currency}, defaults: {languages, currency}}
 *   PUT /api/profile   {languages: "he, en" | [], currency: "ILS" | ""}  ("" / []: back to the server's)
 * Server side: core/profile_api.py, core/user_locale.py (docs/access.md → User). Self-contained.
 *
 * Codes are shown in words: the languages' names under the field ("English, Hebrew"), and the currency as a list of
 * names with their code (Intl.DisplayNames; the code alone where the browser has no name for it).
 */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);

  async function request(method, body) {
    let r;
    try {
      r = await fetch("/api/profile", { method, cache: "no-store",
        headers: body !== undefined ? { "Content-Type": "application/json" } : {},
        body: body !== undefined ? JSON.stringify(body) : undefined });
    } catch (_) {
      return { status: 0, body: null };
    }
    let data = null;
    try { data = await r.json(); } catch (_) { /* empty */ }
    return { status: r.status, body: data };
  }

  function status(text, bad) {
    const el = $("profile-status");
    if (!el) return;
    el.textContent = text;
    el.classList.toggle("bad", !!bad);
  }

  const names = (type) => { try { return new Intl.DisplayNames([navigator.language || "en", "en"], { type }); } catch (_) { return null; } };
  const LANG = names("language"), CUR = names("currency");
  const langName = (code) => { try { return (LANG && LANG.of(code)) || code; } catch (_) { return code; } };
  const curName = (code) => { try { const n = CUR && CUR.of(code); return n && n !== code ? `${n} · ${code}` : code; } catch (_) { return code; } };
  const COMMON = ["ILS", "USD", "EUR", "GBP", "CAD", "AUD", "CHF", "JPY", "INR", "BRL"];

  /** The currency choices: the server's default first, the common ones, then every other the browser knows. */
  function currencyOptions(p) {
    let all = [];
    try { all = Intl.supportedValuesOf("currency"); } catch (_) { all = []; }
    const own = p.own.currency || "";
    const rest = [...new Set([...all, own].filter((c) => c && !COMMON.includes(c)))].sort((a, b) => curName(a).localeCompare(curName(b)));
    const opt = (c) => `<option value="${c}"${c === own ? " selected" : ""}>${curName(c)}</option>`;
    return `<option value=""${own ? "" : " selected"}>The server's (${curName(p.defaults.currency)})</option>`
      + `<optgroup label="Common">${COMMON.map(opt).join("")}</optgroup>`
      + (rest.length ? `<optgroup label="Every currency">${rest.map(opt).join("")}</optgroup>` : "");
  }

  function fill(p) {
    $("profile-languages").value = (p.own.languages || []).join(", ");
    $("profile-languages").placeholder = `Empty: the server's (${(p.defaults.languages || []).join(", ")})`;
    $("profile-currency").innerHTML = currencyOptions(p);
    const spoken = p.languages.map(langName);
    $("profile-languages-hint").textContent =
      `Dana answers in ${spoken.join(", ")}${spoken.length > 1 ? `; ${spoken[0]} first` : ""}. Language codes, separated by commas (en, he, ar…).`;
    $("profile-currency-hint").textContent = `Money means ${curName(p.currency)} where nothing else says.`;
  }

  async function load() {
    const r = await request("GET");
    if (r.status === 200 && r.body) fill(r.body);
    else status("Couldn't load your profile.", true);
  }

  async function save() {
    status("Saving…");
    const r = await request("PUT", { languages: $("profile-languages").value, currency: $("profile-currency").value });
    if (r.status === 200 && r.body) { fill(r.body); status("Saved."); return; }
    status((r.body && r.body.detail) || "Couldn't save your profile.", true);
  }

  function start() {
    if (!$("profile-card")) return;
    $("btn-save-profile").addEventListener("click", save);
    load();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
