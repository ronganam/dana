/**
 * Unit test for Settings → Usage's pure part (DanaUsageCore in static/usage.js): money, the headline sentence,
 * the bars (weekly past 100 days), the axis's top, the chart's geometry (the height is the value, a gap between
 * bars, about seven dates), the tallest bar in words and the "Where it goes" bar list.
 *
 * Run: bin/test test_web_usage
 */

import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const SERVER = path.join(here, "..");
const sandbox = { console, URL, URLSearchParams, Set, Map, JSON, Object, Array, String, Number, Boolean, RegExp, Math, Date };
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(SERVER, "static/usage.js"), "utf8"), sandbox, { filename: "static/usage.js" });
const U = sandbox.DanaUsageCore;

let pass = 0;
const failures = [];
function check(name, cond, detail = "") {
    if (cond) { pass++; console.log(`[PASS] ${name}`); }
    else { failures.push(name); console.log(`[FAIL] ${name}${detail ? " — " + String(detail).slice(0, 400) : ""}`); }
}

check("money: cents, tiny amounts, whole dollars from $100 (the headline keeps cents)",
      U.money(4.2) === "$4.20" && U.money(0) === "$0.00" && U.money(0.0042) === "$0.0042" && U.money(1234.5) === "$1,235"
      && U.money(1234.5, true) === "$1234.50");

const data = { totals: { cost: 4.2, calls: 312, failures: 3 }, previous: { cost: 3.75 }, by_day: new Array(7).fill({ day: "2026-12-01", cost: 0.6, calls: 40 }) };
const h = U.headline(data, "7d");
check("headline: the amount and the range as one sentence", h.amount === "$4.20" && h.phrase === "in the last 7 days", JSON.stringify(h));
check("headline: about a day · calls · failures · the change in words",
      h.line === "About $0.60 a day · 312 calls · 3 didn't work · 12% more than the 7 days before", h.line);
check("headline: today has no per-day rate; less and the same read as words",
      U.headline({ totals: { cost: 1, calls: 1 }, previous: { cost: 2 } }, "today").line === "1 call · 50% less than yesterday"
      && U.headline({ totals: { cost: 2, calls: 2 }, previous: { cost: 2 } }, "30d").line.endsWith("the same as the 30 days before"));
check("headline: all time compares with nothing; an unknown range falls back to 30 days",
      !U.headline({ totals: { cost: 1, calls: 5 }, previous: { cost: 2 }, by_day: [] }, "all").line.includes("than")
      && U.headline({ totals: { cost: 1, calls: 5 } }, "nope").phrase === "in the last 30 days");

const days = Array.from({ length: 120 }, (_, i) => ({ day: `2026-08-${String((i % 28) + 1).padStart(2, "0")}`, cost: 1, calls: 2 }));
check("bars: a bar a day up to 100 days, a week each past that",
      U.barsFor(days.slice(0, 30)).length === 30 && U.barsFor(days).length === 18 && U.barsFor(days)[0].cost === 7 && U.barsFor(days)[0].calls === 14);

check("axis: the top is 1, 2 or 5 times a power of ten", U.niceMax(1.33) === 2 && U.niceMax(0.42) === 0.5 && U.niceMax(7) === 10 && U.niceMax(0) === 1);

const bars = U.barsFor([{ day: "2026-12-01", cost: 1 }, { day: "2026-12-02", cost: 0 }, { day: "2026-12-03", cost: 0.5 }, { day: "2026-12-04", cost: 0.001 }]);
const g = U.chartGeometry(bars, 600, 200);
check("chart: the height is the value (a zero has no bar, a tiny value still shows)",
      g.max === 1 && Math.abs(g.bars[0].h - g.plotH) < 0.01 && Math.abs(g.bars[2].h - g.plotH / 2) < 0.01 && g.bars[1].h === 0 && g.bars[3].h === 2);
check("chart: bars sit on the baseline with a gap between neighbours",
      g.bars.every((b) => Math.abs(b.y + b.h - (g.T + g.plotH)) < 0.01) && g.bars[1].x - (g.bars[0].x + g.bars[0].w) >= 2);
check("chart: three ticks, zero to the top", g.ticks.length === 3 && g.ticks[0].value === 0 && g.ticks[2].value === 1);
const many = U.chartGeometry(U.barsFor(days.slice(0, 30)), 600, 200);
check("chart: about seven dates under the bars", many.bars.filter((b) => b.labelled).length <= 8 && many.bars[0].labelled);

check("peak: the tallest bar in words", U.peakText(bars, false) === "Most on Tue 1 Dec: $1.00" && U.peakText([{ from: "2026-12-01", cost: 0 }], false) === "");

const bd = U.breakdownRows({ totals: { cost: 10 }, breakdown: { source: [
    { key: "app", label: "app", cost: 6, calls: 10, input_tokens: 12000, output_tokens: 900 },
    { key: "background", label: "background", cost: 3, calls: 1, input_tokens: 10, output_tokens: 1, failures: 2, unpriced: 1 },
    { key: "watch", label: "watch", cost: 0, calls: 1, input_tokens: 0, output_tokens: 0 }] } }, "source");
check("where it goes: the bar's length is the cost against the largest, the share of the total",
      bd[0].width === 100 && bd[1].width === 50 && bd[2].width === 0 && bd[0].share === 60 && bd[1].share === 30, JSON.stringify(bd));
check("where it goes: sources by name, the line in words",
      bd[0].name === "App / web" && bd[0].line === "10 calls · 12k in · 900 out" && bd[1].line === "1 call · 10 in · 1 out · 2 didn't work · 1 without a price");

console.log(`\n${pass}/${pass + failures.length} passed`);
if (failures.length) process.exit(1);
