/**
 * The Calls page's pure part (addons/phone/web/calls-core.js, DanaCallsCore): a call's turns as a chat.
 *
 * Run: bin/test test_web_calls
 */

import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const SERVER = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "..", "..");
const sandbox = { console, JSON, Object, Array, String, Number, Math, Date, Map, Set, isNaN };
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(SERVER, "addons/phone/web/calls-core.js"), "utf8"), sandbox);
const C = sandbox.DanaCallsCore;
const call = JSON.parse(fs.readFileSync(path.join(SERVER, "tests/fixtures/call_web.json"), "utf8"));

const failures = [];
function check(name, cond, detail) {
  if (!cond) failures.push(name);
  console.log(`[${cond ? "PASS" : "FAIL"}] ${name}${cond || detail === undefined ? "" : " — " + JSON.stringify(detail)}`);
}
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);

const chat = C.chatOf(call.turns);
check("the user at the end, the others at the start, a lost part between", eq(chat.map((m) => m.side), ["me", "them", "them", "note", "me"]), chat);
check("with a third voice every bubble of the other side says whose it is", eq(chat.map((m) => m.name), ["", "Maya", "Gal", "", ""]), chat);
check("only the third voice has a hue of its own", eq(chat.map((m) => Boolean(m.hue)), [false, false, true, false, false]), chat);
const two = C.chatOf(call.turns.filter((t) => t.who !== "other"));
check("with two voices no name is repeated, a screen reader still hears who", eq(two.map((m) => m.name).join(""), "") && two[0].speaker === "You" && two[1].speaker === "Maya", two);
check("words with nobody named are not a conversation", C.isChat(call.turns) && !C.isChat([{ who: "", name: "", text: "Hello?" }]) && !C.isChat(undefined));

console.log(`\n${failures.length ? `${failures.length} check(s) failed` : "All checks passed"}`);
process.exit(failures.length ? 1 : 0);
