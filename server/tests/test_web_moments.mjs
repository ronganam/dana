/*
 * The morning briefing's pure part (static/moments-core.js, DanaMoments) on the server's fixture (tests/fixtures/moments_web.json): the facts with what each is about, what was dealt with since, the ideas, a quiet day, none made yet, and the route that opens it.
 *
 * Run: bin/test test_web_moments
 */
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const SERVER = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (f) => fs.readFileSync(path.join(SERVER, f), "utf8");
let failed = 0;
function check(name, ok, detail = "") {
  if (!ok) failed++;
  console.log(`[${ok ? "PASS" : "FAIL"}] ${name}${ok || !detail ? "" : ` — ${JSON.stringify(detail)}`}`);
}

const sb = {};
vm.createContext(sb);
vm.runInContext(read("static/moments-core.js"), sb);
const M = sb.DanaMoments;
const FX = JSON.parse(read("tests/fixtures/moments_web.json"));
const at = { today: FX.briefing.date, hour: 8, nowMinutes: 500, handled: new Set() };

const v = M.briefingView(FX.briefing, at);
check("the headline, a row for each fact, the ideas as they came", v.made && v.headline === FX.briefing.headline
  && v.facts.map((f) => f.title).join() === FX.briefing.points.join() && v.ideas.length === FX.briefing.ideas.length, v);
const live = M.briefingView(FX.briefing_live, at);
check("what was dealt with since says so", live.facts.map((f) => Boolean(f.handled)).join() === FX.briefing_live.about.map((a) => Boolean(a.gone)).join(), live.facts);
const quiet = M.briefingView(FX.briefing_quiet, at);
check("a quiet day: no facts, no ideas", quiet.made && !quiet.facts.length && !quiet.ideas.length, quiet);
check("none made yet", !M.briefingView(null, at).made);
check("the route: #briefing, and no page for an old #briefing/evening of its own", M.route("/#briefing").screen === "briefing"
  && M.route("/#briefing/evening").arg === null && M.hashOf("briefing") === "#briefing" && M.route("/") === null);
process.exit(failed ? 1 : 0);
