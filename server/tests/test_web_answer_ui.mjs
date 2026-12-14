/**
 * Answers with UI on the web (static/answer-ui-core.js, DanaAnswerUi) against the shared fixture tests/fixtures/answer_ui_web.json: every block's view, chart geometry (bars inside the plot, 2 px apart, rounded tops, the highlight in the accent and the rest muted; the line's points, area and last dot; gridlines on the ticks; the reference label clear of the value labels, else the legend), unknown blocks skipped, a newer `v` drawn as nothing, Dana paths only, one filled button, the HTML's directions and escaping, the tap's request body and a refused tap's words.
 *
 * Run: bin/test test_web_answer_ui
 */

import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const SERVER = path.join(here, "..");

let pass = 0;
const failures = [];
function check(name, cond, detail = "") {
    if (cond) { pass++; console.log(`[PASS] ${name}`); }
    else { failures.push(name); console.log(`[FAIL] ${name}${detail ? " — " + JSON.stringify(detail) : ""}`); }
}
const plain = (v) => JSON.parse(JSON.stringify(v));
const eq = (a, b) => JSON.stringify(plain(a)) === JSON.stringify(b);
const clone = (v) => JSON.parse(JSON.stringify(v));

const sb = { console };
vm.createContext(sb);
vm.runInContext(fs.readFileSync(path.join(SERVER, "static/answer-ui-core.js"), "utf8"), sb);
const A = sb.DanaAnswerUi;
check("answer-ui-core.js sets globalThis.DanaAnswerUi", Boolean(A && A.view && A.chartGeometry && A.tapBody));

const FX = JSON.parse(fs.readFileSync(path.join(SERVER, "tests/fixtures/answer_ui_web.json"), "utf8"));
const raw = FX.ui;
const v = A.view(raw);

// --- Views -------------------------------------------------------------------------------------------
check("every block of the fixture is drawn, in order, with its id and title",
      v && eq(v.blocks.map((b) => [b.type, b.id, b.title]), raw.blocks.map((b) => [b.type, b.id, b.title])), v && v.blocks.map((b) => b.type));
check("the surface keeps its id and taint", v.id === "ui_0123456789ab" && v.tainted === false && A.view(FX.tainted_ui).tainted === true);
const byType = (t) => v.blocks.find((b) => b.type === t);
const bar = byType("bar_chart");
const line = byType("line_chart");
check("bar chart: the server's points, displays and highlight as sent",
      eq(bar.points.map((p) => [p.label, p.value, p.display, p.highlight]), raw.blocks[0].points.map((p) => [p.label, p.value, p.display, p.highlight])));
check("bar chart: the reference, ticks, unit and summary as sent",
      eq(bar.reference, raw.blocks[0].reference) && eq(bar.ticks, raw.blocks[0].ticks) && bar.unit === "currency" && bar.summary === raw.blocks[0].summary);
check("charts: the axis runs from 0 to the server's top", bar.lo === 0 && bar.hi === 3000 && line.hi === 15000);
check("line chart: no point is highlighted", line.points.every((p) => p.highlight === false) && line.points.length === 7);
const lst = byType("list");
check("list: every item, its value and its open path", eq(lst.items, raw.blocks[2].items));
const tbl = byType("table");
check("table: the columns with their alignment and the rows", eq(tbl.columns, raw.blocks[3].columns) && eq(tbl.rows, raw.blocks[3].rows));
check("facts: label and value pairs", eq(byType("facts").facts, raw.blocks[4].facts));
check("actions: the buttons with their kind, path and style", eq(byType("actions").buttons, raw.blocks[5].buttons));

// --- Tolerance ---------------------------------------------------------------------------------------
{
    const u = clone(raw);
    u.blocks.splice(1, 0, { type: "map", id: "bx", title: "A future block", pins: [] });
    const got = A.view(u);
    check("an unknown block type is skipped, the rest drawn", got.blocks.length === 6 && !got.blocks.some((b) => b.type === "map"));
    check("a newer surface version draws nothing", A.view({ ...clone(raw), v: 2 }) === null);
    check("no surface, no version or no drawable block: nothing",
          A.view(null) === null && A.view({ ...clone(raw), v: undefined }) === null
          && A.view({ v: 1, id: "x", blocks: [{ type: "list", items: [] }, { type: "nope" }] }) === null);
    check("a chart point without a number is left out",
          A.view({ v: 1, id: "x", blocks: [{ type: "bar_chart", points: [{ label: "a", value: "1" }, { label: "b", value: 2, display: "2" }], ticks: [] }] }).blocks[0].points.length === 1);
    const bad = A.view({ v: 1, id: "x", blocks: [{ type: "list", items: [{ title: "a", open: "https://example.com" }, { title: "b", open: "//evil" }, { title: "c", open: "/reminders/r1" }] }] });
    check("an open path is a Dana path only, never a web address", eq(bad.blocks[0].items.map((i) => i.open), ["", "", "/reminders/r1"]));
    const two = A.view({ v: 1, id: "x", blocks: [{ type: "actions", buttons: [
        { id: "a1", label: "One", kind: "ask", style: "filled" }, { id: "a2", label: "Two", kind: "ask", style: "filled" },
        { id: "a3", label: "Web", kind: "open", open: "https://example.com" }, { id: "a4", label: "Odd", kind: "call" }] }] });
    check("at most one filled button; an open without a Dana path and an unknown kind are dropped",
          eq(two.blocks[0].buttons.map((b) => [b.id, b.style]), [["a1", "filled"], ["a2", "tonal"]]));
}

// --- Bar geometry ------------------------------------------------------------------------------------
for (const width of [358, 608]) {
    const g = A.chartGeometry(bar, { width, height: 184 });
    const inPlot = g.bars.every((b) => b.x >= g.plot.x0 - 0.1 && b.x + b.w <= g.plot.x1 + 0.1 && b.y >= g.plot.y0 - 0.1 && b.y + b.h <= g.plot.y1 + 0.1);
    check(`bars (${width}px): inside the plot, on the zero line`, inPlot && g.bars.every((b) => Math.abs(b.y + b.h - g.base) < 0.2), g.bars);
    const gaps = g.bars.slice(1).map((b, i) => Math.round((b.x - (g.bars[i].x + g.bars[i].w)) * 10) / 10);
    check(`bars (${width}px): 2 px apart, filling the plot`, gaps.every((x) => Math.abs(x - 2) <= 0.2)
          && Math.abs(g.bars.at(-1).x + g.bars.at(-1).w - g.plot.x1) < 0.3, gaps);
    check(`bars (${width}px): height follows the value`, Math.abs(g.bars[5].h / g.bars[0].h - 2960 / 2310) < 0.01);
    check(`bars (${width}px): rounded at the top (arcs), square on the axis`, g.bars.every((b) => (b.d.match(/A/g) || []).length === 2 && b.d.startsWith(`M${b.x} ${g.base}`)));
    check(`bars (${width}px): the highlighted bar in the accent, the rest muted`, eq(g.bars.map((b) => b.tone), ["muted", "muted", "muted", "muted", "muted", "hi"]));
    check(`gridlines (${width}px): one per tick, 0 on the axis, the top on the plot's top`,
          g.grid.length === 3 && Math.abs(g.grid[0].y - g.base) < 0.2 && Math.abs(g.grid[2].y - g.plot.y0) < 0.2 && g.grid[2].label === "₪3,000");
    check(`value label (${width}px): the highlighted bar's display, above it`,
          g.valueLabels.length === 1 && g.valueLabels[0].text === "₪2,960" && g.valueLabels[0].y < g.bars[5].y);
    const ref = g.reference;
    check(`reference (${width}px): a line at its value across the plot`, Math.abs(ref.y - (g.plot.y1 - (2480 / 3000) * (g.plot.y1 - g.plot.y0))) < 0.2 && ref.x0 === g.plot.x0);
    check(`reference (${width}px): no clear place on the line among these bars, so the legend`, ref.label === null);
    check(`x labels (${width}px): every month, centred under its bar`, g.xLabels.length === 6 && g.xLabels.every((l) => l.y > g.plot.y1));
    check(`slots (${width}px): the pointer picks the bar under it`, A.slotAt(g, g.slots[3].cx + 3) === 3 && A.slotAt(g, -50) === 0 && A.slotAt(g, 1e5) === 5);
}
{
    // A reference over low bars finds a place on its line, never on a value label.
    const low = { ...bar, points: bar.points.map((p) => ({ ...p, value: 1000, highlight: false })), reference: { value: 2000, display: "₪2,000", label: "Budget" } };
    const g = A.chartGeometry(low, { width: 358, height: 184 });
    check("reference: a clear place on the line when there is one, at the end above it",
          g.reference.label !== null && g.reference.label.text === "Budget · ₪2,000" && g.reference.label.anchor === "end" && g.reference.label.y < g.reference.y);
    const tall = { ...bar, points: bar.points.map((p, i) => ({ ...p, value: i === 5 ? 2960 : 300 })),
                   reference: { value: 2700, display: "₪2,700", label: "Typical" } };
    const t = A.chartGeometry(tall, { width: 358, height: 184 });
    const vb = t.valueLabels[0].box;
    const rb = t.reference.label && t.reference.label.box;
    check("reference: its label never touches the highest bar's value label",
          rb && !(rb.x < vb.x + vb.w && vb.x < rb.x + rb.w && rb.y < vb.y + vb.h && vb.y < rb.y + rb.h), { rb, vb });
    const many = { ...bar, points: Array.from({ length: 24 }, (_, i) => ({ label: `Month ${i + 1}`, value: i * 10, display: String(i * 10), highlight: false })) };
    const m = A.chartGeometry(many, { width: 320, height: 184 });
    const xs = m.xLabels.map((l) => l.x);
    check("x labels thin out so none touch, the last always kept",
          m.xLabels.length < 24 && m.xLabels.at(-1).index === 23 && xs.slice(1).every((x, i) => x - xs[i] >= 50), xs);
    check("no highlight: every bar in the accent, no value written", m.bars.every((b) => b.tone === "hi") && m.valueLabels.length === 0);
    const neg = A.view({ v: 1, id: "x", blocks: [{ type: "bar_chart", points: [{ label: "In", value: 500, display: "500" }, { label: "Out", value: -300, display: "−300" }],
                                                  ticks: [{ value: -500, display: "−500" }, { value: 0, display: "0" }, { value: 500, display: "500" }], max: 500 }] }).blocks[0];
    const ng = A.chartGeometry(neg, { width: 300, height: 184 });
    check("a value below zero hangs down from the zero line", neg.lo === -500 && ng.bars[1].y === ng.base && ng.bars[0].y + ng.bars[0].h === ng.base);
}

// --- Line geometry -----------------------------------------------------------------------------------
{
    const g = A.chartGeometry(line, { width: 358, height: 184 });
    check("line: one point per value, left to right inside the plot",
          g.line.points.length === 7 && g.line.points.every((p, i) => i === 0 || p.x > g.line.points[i - 1].x)
          && g.line.points[0].x >= g.plot.x0 && g.line.points[6].x <= g.plot.x1);
    check("line: the path through every point, the area closed on the axis",
          (g.line.path.match(/[ML]/g) || []).length === 7 && g.line.area.endsWith("Z") && g.line.area.includes(` ${g.base}L`));
    check("line: the dot on the last point, its value written", eq(g.line.dot, plain(g.line.points[6])) && g.valueLabels[0].text === "7,730");
    check("line: the reference label has a clear place on the line", g.reference.label !== null && g.reference.label.text === "Goal · 8,000");
    check("line: the highest point is the highest on screen", Math.min(...g.line.points.map((p) => p.y)) === g.line.points[4].y);
}

// --- SVG and HTML ------------------------------------------------------------------------------------
{
    const svg = A.chartSvg(A.chartGeometry(bar, { width: 358, height: 184 }));
    check("chart SVG: hidden from screen readers (the plot carries the summary), a bar per point",
          svg.includes('aria-hidden="true"') && (svg.match(/class="aui-bar /g) || []).length === 6 && svg.includes('data-i="5"'));
    check("chart SVG: the reference dashed line without an on-line label when the legend shows",
          svg.includes('class="aui-ref"') && !svg.includes("aui-ref-label"));
    const html = A.surfaceHtml(v, {});
    check("plot: focusable, named by the summary", html.includes(`tabindex="0" role="img" aria-label="${raw.blocks[0].summary}"`));
    check("legend: the reference in words, hidden until the page knows it has no place on the line",
          html.includes('<p class="aui-legend" aria-hidden="true" hidden>') && html.includes("Typical month · ₪2,480"));
    check("Hebrew content takes its own direction (dir=auto), the title too",
          html.includes('<span class="dn-item-title" dir="auto">ארוחת ערב אצל ההורים</span>') && html.includes('<p class="aui-title" dir="auto">Groceries by month</p>'));
    const heTitle = A.surfaceHtml(A.view({ v: 1, id: "x", blocks: [{ type: "facts", title: "מאיה", facts: [{ label: "קשר", value: "אחות" }] }] }), {});
    check("a Hebrew block title and facts are each dir=auto", heTitle.includes('<p class="aui-title" dir="auto">מאיה</p>')
          && heTitle.includes('<dt dir="auto">קשר</dt><dd dir="auto">אחות</dd>'));
    check("an item with a path is a button that opens it; one without is a plain row",
          html.includes('<button type="button" class="dn-item aui-item" data-open="/tasks">') && (html.match(/data-open=/g) || []).length === 1);
    check("table cells carry their column for the stacked layout; numbers align to the end",
          html.includes('<td class="end" data-label="Price"><span dir="auto">₪99/mo</span></td>') && html.includes('<th scope="col" class="end">'));
    check("buttons: the server's style as Dana's button, ids for the tap",
          html.includes('class="btn-tonal aui-btn" data-button="a1" dir="auto">Show last year too') && html.includes('class="btn-text aui-btn" data-button="a2"'));
    check("busy: ask buttons wait, open buttons do not",
          A.surfaceHtml(v, { busy: true }).includes('data-button="a1" dir="auto" disabled>') && !A.surfaceHtml(v, { busy: true }).includes('data-button="a2" dir="auto" disabled'));
    const evil = A.surfaceHtml(A.view({ v: 1, id: "x", blocks: [{ type: "list", title: "<b>x</b>", items: [{ title: '<img src=x onerror="1">' }] }] }), {});
    check("every text is escaped", !evil.includes("<img") && !evil.includes("<b>") && evil.includes("&lt;img src=x onerror=&quot;1&quot;&gt;"));
    check("a tainted surface draws the same", A.surfaceHtml(A.view(FX.tainted_ui), {}).includes('class="btn-primary aui-btn" data-button="a1"'));
}

// --- Taps --------------------------------------------------------------------------------------------
{
    const button = byType("actions").buttons[0];
    check("an ask tap's body is the fixture's request (the visible label, the ids)",
          eq(A.tapBody(v, button, { sessionId: "main", device: "phone", surface: "app" }), FX.tap_request));
    check("a refused tap says why, in words",
          A.tapFailure(409, { error: "Answer the open prompt first.", code: "prompt_open" }).startsWith("Couldn't ask that yet: answer")
          && A.tapFailure(404, { error: "That answer is gone.", code: "ui_not_found" }) === "Couldn't ask that: this answer is no longer in the conversation."
          && A.tapFailure(400, { error: "That button doesn't send this message.", code: "tap_mismatch" }).includes("no longer matches")
          && A.tapFailure(0, null) === "Couldn't ask that: no connection.");
    check("a busy session's 409 is not taken for an open prompt; the server's words otherwise",
          A.tapFailure(409, { error: "Already answering.", code: "session_busy" }) === "Couldn't ask that yet: Dana is still answering."
          && A.tapFailure(500, { error: "Something broke." }) === "Couldn't ask that (Something broke.).");
}

console.log("\n" + "=".repeat(60));
console.log(`${pass}/${pass + failures.length} checks passed`);
if (failures.length) {
    console.log("FAILED:");
    failures.forEach((f) => console.log("  - " + f));
    process.exit(1);
}
console.log("Answer UI checks passed.");
