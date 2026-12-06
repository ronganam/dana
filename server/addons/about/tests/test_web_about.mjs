/**
 * The About you page's pure part (addons/about/web/about-core.js, DanaAboutCore): a fact's line (only when Dana
 * learned it), what an inline edit saves, a learned phrase's line, the space line, a past conversation's title and
 * line, and the keep choices.
 *
 * Run: bin/test test_web_about
 */

import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const SERVER = path.join(here, "..", "..", "..");
const sandbox = { console, JSON, Object, Array, String, Number, Math, isNaN, Date, Set };
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(SERVER, "addons/about/web/about-core.js"), "utf8"), sandbox);
const A = sandbox.DanaAboutCore;

let pass = 0;
const failures = [];
function check(name, cond, detail) {
  if (cond) { pass++; console.log(`[PASS] ${name}`); }
  else { failures.push(name); console.log(`[FAIL] ${name}${detail !== undefined ? " — " + JSON.stringify(detail) : ""}`); }
}
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const now = new Date(2026, 11, 6, 15, 0);
const at = new Date(2026, 11, 3, 9, 10).toISOString();

check("fact line: none for what the user added, edited or imported",
  ["owner", "edited", "imported"].every((k) => A.factLine({ source_kind: k, source: "you added this", learned_at: at }, now) === ""));
check("fact line: learned from a chat, with the day", A.factLine({ source_kind: "chat", source: "a chat", learned_at: at }, now) === "Learned from a chat · 3 Dec",
  A.factLine({ source_kind: "chat", source: "a chat", learned_at: at }, now));
check("fact line: a source already saying learned is not doubled", A.factLine({ source_kind: "call", source: "learned from a call with Gal", learned_at: at }, now) === "Learned from a call with Gal · 3 Dec");
check("fact line: told", A.factLine({ source_kind: "told", source: "chat", learned_at: at }, now) === "Saved when you asked · 3 Dec");
check("fact line: another year shows it", A.factLine({ source_kind: "chat", source: "a chat", learned_at: new Date(2025, 4, 1).toISOString() }, now) === "Learned from a chat · 1 May 2025");

check("inline edit: saves a changed, trimmed text", A.changedText("Gal is my sister", "  Gal is my  older sister ") === "Gal is my older sister");
check("inline edit: nothing for unchanged or empty", A.changedText("Gal is my sister", "Gal is my sister ") === "" && A.changedText("x", "   ") === "");

check("phrase line: active and used", A.phraseLine({ does: "Turn on the office light", active: true, times_used: 4 }) === "Turn on the office light · ran 4 times");
check("phrase line: active, unused", A.phraseLine({ does: "Open the gate", active: true, times_used: 0 }) === "Open the gate · learned, not used yet");
check("phrase line: learning", A.phraseLine({ does: "Open the gate", active: false, seen: 2, learn_after: 3 }) === "Open the gate · learning: seen 2 of 3");

const u = A.usage(1240, 4000);
check("usage: words and share", u.text === "Using 1,240 of 4,000 characters" && u.share === 0.31, u);
check("usage: capped at 1, zero max is 0", A.usage(5000, 4000).share === 1 && A.usage(10, 0).share === 0);

const c = { started_at: new Date(2026, 11, 3, 9, 10).getTime() / 1000, ended_at: new Date(2026, 11, 3, 9, 42).getTime() / 1000, messages: 6, summary: "" };
check("conversation title: day and span", A.convTitle(c, now) === "Thu 3 Dec, 09:10–09:42", A.convTitle(c, now));
check("conversation line: summary, a match, or a count", A.convLine({ ...c, summary: "Planned the trip" }) === "Planned the trip"
  && A.convLine({ ...c, summary: "S", match: "message", snippet: "the gate code" }) === "the gate code"
  && A.convLine(c) === "6 messages · summary coming");

check("keep options: labels, current kept", eq(A.keepOptions(["forever", "90"], 45), { keep: "45", options: [{ value: "forever", label: "Forever" }, { value: "90", label: "90 days" }, { value: "45", label: "45 days" }] }));
check("keep options: forever by default", A.keepOptions(null, null).keep === "forever");

console.log(`\n${pass} passed, ${failures.length} failed`);
if (failures.length) process.exit(1);
