/* The web app — how the Day is drawn (static/app.js says how the app's scripts fit together; the data, the cards and
 * the events are static/app-now.js, the rules DanaNow, static/app-now-core.js).
 *
 * The same screen as the phone's (server/docs/day.md, "On screen"): the scene of the moment with its one sentence
 * (dayScene, drawHero), what needs the user in one row, the rest of the day true to scale (drawTrack), a few quiet
 * rows for everything else (drawRest), and beside them, or over them when narrow, one page (dayPaint): what was picked,
 * else what matters now. The tone of the moment colours the whole app (static/tones.css, html[data-tone]).
 */

const DAY_WIDE = 720;         // the screen's own width (without the rail and the conversation) that holds two panes
const dayState = {
    page: null,               // what the user opened ("needs", "wait", "free:<from>", "block:<key>"…); null: nothing
    shown: "",                // the page on screen
    wide: false,
    moment: null,
    width: 0,
};

const dayNow = () => { const d = nowState.data; return Date.parse(d.now) + Date.now() - nowState.fetchedAt; };

// ── The scenes ─────────────────────────────────────────────────────────

/** Dana: the letter d with two eyes, in a box 184 × 214 at scale 1. */
function danaSvg(x, y, k, { asleep = false, body = "#fff", eyes = "var(--tone-eye)" } = {}) {
    const eye = (cx) => asleep
        ? `<path d="M${cx - 17} 130Q${cx} 146 ${cx + 17} 130" fill="none" stroke="${eyes}" stroke-width="9" stroke-linecap="round"/>`
        : `<ellipse class="dana-eye" cx="${cx}" cy="130" rx="13" ry="19" fill="${eyes}"/>`;
    return `<g transform="translate(${x} ${y}) scale(${k})"><rect x="128" y="8" width="48" height="206" rx="24" fill="${body}"/>`
        + `<circle cx="92" cy="138" r="76" fill="${body}"/>${eye(68)}${eye(116)}</g>`;
}

/** The picture behind the sentence, `w` × `h`; everything stands from the right edge, on a ground at the foot. */
function dayScene(name, w, h) {
    const wide = w > 700, narrow = w < 480, g = h - 34;
    const [sun, back, front, on] = ["sun", "back", "front", "on"].map(k => `var(--tone-${k})`);
    const rect = (x, y, rw, rh, r, f) => `<rect x="${x}" y="${y}" width="${rw}" height="${rh}" rx="${r}" fill="${f}"/>`;
    const circle = (x, y, r, f) => `<circle cx="${x}" cy="${y}" r="${r}" fill="${f}"/>`;
    const path = (d, f) => `<path d="${d}" fill="${f}"/>`;
    const city = (list) => list.map(([x, cw, ch]) => rect(x, g - ch, cw, ch + 60, 8, back)).join("");
    const ground = rect(0, g + 2, w, 60, 0, front);
    const hill = path(`M0 ${h - 46}Q${w * .4} ${h - 100} ${w} ${h - 60}V${h + 40}H0Z`, back);
    const house = (o) => {
        const k = wide ? 1 : 0.76, x = (v) => w - v * k, y = (v) => g - v * k;
        return path(`M${x(250)} ${y(58)}L${x(166)} ${y(120)}L${x(82)} ${y(58)}V${h + 18}H${x(250)}Z`, front)
            + rect(x(204), y(62), 76 * k, 58 * k, 10 * k, sun) + danaSvg(x(194), y(57), 0.235 * k, o);
    };
    const street = (narrow ? circle(w - 88, h - 108, 54, sun) : circle(w - 130, h - 118, wide ? 86 : 74, sun))
        + city(wide ? [[w - 460, 60, 60], [w - 390, 46, 96], [w - 130, 66, 110], [w - 58, 80, 72]] : [[w - 130, 66, 104], [w - 58, 80, 72]]) + ground;
    switch (name) {
        case "night": return (narrow ? circle(w - 36, h - 106, 24, sun) + circle(w - 46, h - 112, 22, "var(--tone-sky)")
                : circle(w - 96, 88, 42, sun) + circle(w - 114, 78, 38, "var(--tone-sky)"))
            + [[210, 60, 2.5], [40, 140, 2], [270, wide ? 150 : 48, 2.5], [150, 44, 2], [20, 60, 2]].map(([x, y, r]) => circle(w - x, y, r, "rgb(255 255 255 / .8)")).join("")
            + hill + house({ asleep: true, body: "var(--tone-accent)", eyes: "#fff" }) + ground;
        case "home": return (narrow ? circle(w - 36, h - 104, 24, sun) : circle(w - 84, 84, 40, sun)) + hill + house() + ground;
        case "park": {
            const k = narrow ? 0.7 : 1;
            return (narrow ? circle(w - 40, h - 118, 28, sun) : circle(w - (wide ? 110 : 66), wide ? 90 : 82, wide ? 48 : 38, sun))
                + path(`M0 ${h - 60}Q${w * .3} ${h - 150} ${w * .62} ${h - 78}Q${w * .94} ${h - 6} ${w} ${h - 120}V${h + 40}H0Z`, back)
                + path(`M0 ${h - 14}Q${w * .45} ${h - 60} ${w * .7} ${h - 82}Q${w * .95} ${h - 104} ${w} ${h - 66}V${h + 40}H0Z`, front)
                + rect(w - 79 - 5 * k, h - 50 - 66 * k, 10 * k, 66 * k, 5, on) + circle(w - 79, h - 50 - 78 * k, 34 * k, front)
                + (narrow ? danaSvg(w - 168, h - 122, 0.27) : wide ? danaSvg(w - 250, h - 150, 0.38) : danaSvg(w - 178, h - 128, 0.3));
        }
        case "event": {
            const k = narrow ? 0.68 : 1, cx = w - 104, cy = h - (narrow ? 96 : 148);
            const hand = (dx, dy, sw) => `<path d="M${cx} ${cy}l${dx * k} ${dy * k}" stroke="${front}" stroke-width="${sw * k}" stroke-linecap="round"/>`;
            return circle(w - 280, h - 60, wide ? 70 : 38, sun) + (wide ? city([[w - 420, 80, 56], [w - 336, 56, 92]]) : "")
                + (narrow ? rect(w - 144, h - 130, 80, 220, 12, front) : rect(w - 172, h - 196, 136, 220, 12, front))
                + circle(cx, cy, 38 * k, "#fff") + hand(-11, -17, 7) + hand(-29, -17, 5)
                + (narrow ? "" : [0, 1, 2].flatMap(i => [0, 1].map(j => rect(w - 154 + i * 36, h - 94 + j * 30, 26, 20, 5, (i + j) % 2 ? sun : back))).join(""))
                + ground + danaSvg(w - (narrow ? 216 : 262), h - 92, 0.3);
        }
        case "train": {
            const x = wide ? w - 440 : w - 330, y = g - 50;
            return street + path(`M${x + 8} ${y}H${x + 184}Q${x + 218} ${y} ${x + 218} ${y + 34}V${y + 52}H${x + 8}Q${x} ${y + 52} ${x} ${y + 44}V${y + 8}Q${x} ${y} ${x + 8} ${y}`, "#fff")
                + [0, 1, 2, 3].map(i => rect(x + 18 + i * 42, y + 12, 32, 24, 7, "var(--tone-sky)")).join("")
                + danaSvg(x + 65, y + 12, 0.115, { body: "var(--tone-accent)", eyes: "#fff" })
                + path(`M${x + 190} ${y + 14}h8q14 6 14 22h-22Z`, "var(--tone-sky)") + rect(x, y + 42, 218, 6, 0, sun);
        }
        case "road": return street + danaSvg(w - 150, g - 84, 0.4);
        default: {
            const top = h - (wide ? 150 : 104);
            return (narrow ? circle(w - 46, h - 98, 28, sun) : circle(w - (wide ? 90 : 62), wide ? 86 : 80, wide ? 44 : 34, sun))
                + city(wide ? [[w - 330, 70, 50], [w - 90, 110, 76]] : [[w - 90, 110, 60]]) + rect(w - 232, top, 116, h - top + 20, 10, front)
                + [0, 1, 2].flatMap(i => (wide ? [0, 1, 2] : [0, 1]).map(j => rect(w - 214 + i * 30, top + 18 + j * 34, 20, 20, 5, i || j ? back : sun))).join("")
                + ground + (wide ? danaSvg(w - 196, top - 47, 0.22) : danaSvg(w - 104, g - 66, 0.32));
        }
    }
}

/** The top of the day: the date, the sentence, its scene; the app takes its tone. */
function drawHero() {
    const C = window.DanaNow;
    const d = nowState.data;
    const m = dayState.moment = C.momentOf(d, dayNow(), nowState.pending);
    const tone = m.tone || C.toneAt(Number(C.hm(d.now).slice(0, 2)));
    window.danaTone?.(tone);
    nowEl("now-date").textContent = C.header(d).date;
    if (nowEl("now-greet").textContent !== m.title) window.Dana.text(nowEl("now-greet"), m.title);
    window.Dana.text(nowEl("now-lede"), m.text || "");
    nowEl("now-lede").hidden = !m.text;
    const hero = nowEl("day-hero"), art = nowEl("day-scene");
    const w = Math.round(hero.clientWidth), h = Math.round(hero.clientHeight);
    const key = `${m.scene}|${w}|${h}`;
    if (!w || art.dataset.key === key) return;
    art.dataset.key = key;
    art.setAttribute("viewBox", `0 0 ${w} ${h}`);
    art.innerHTML = dayScene(m.scene, w, h);
}

// ── What needs the user, in one row ────────────────────────────────────

function drawNeedsRow(needs) {
    const C = window.DanaNow;
    const el = nowEl("day-needs");
    el.hidden = !needs.length;
    if (!needs.length) return;
    const { names, letters } = C.waiters(needs);
    nowEl("day-needs-t").textContent = C.needLine(needs.length);
    window.Dana.text(nowEl("day-needs-s"), names.join(", "));
    nowEl("day-needs-who").innerHTML = letters.slice(0, 3).map(l => `<span>${l ? escapeHtml(l) : '<i data-lucide="alert-circle"></i>'}</span>`).join("");
}

/** What Dana suggests, in one row (static/app-ideas.js); with nothing asking (`lead`) it is where the eye starts. */
function drawSuggestsRow(lead) {
    const el = nowEl("day-suggests");
    const r = window.DanaIdeas.row();
    el.hidden = !r;
    if (!r) return;
    el.classList.toggle("lead", lead);
    window.Dana.text(nowEl("day-suggests-t"), r.title);
    nowEl("day-suggests-n").textContent = r.more ? `+${r.more}` : "";
    nowEl("day-suggests-new").hidden = !r.fresh;
}

// ── The day to scale ───────────────────────────────────────────────────

const TRACK_ICONS = { train: "train-front", trip: "car", leave: "car", shopping: "shopping-cart", watch: "eye", event: "calendar-days" };
const trackIcon = (b) => (b.key === "way_home" ? "house" : TRACK_ICONS[b.kind] || "bell");
const TRACK_LINE = 28;

function drawTrack() {
    const C = window.DanaNow;
    const track = nowState.data.line && nowState.data.line.track;
    const el = nowEl("day-track"), head = nowEl("day-track-h");
    el.hidden = !track;
    head.hidden = !track || track.today;
    nowEl("day-cal").hidden = !nowState.line.calendarNote;
    if (!track) return;
    const room = nowEl("now-scroll").clientHeight - (dayState.wide ? 270 : 250) - (nowEl("day-needs").hidden ? 0 : 88) - (nowEl("day-suggests").hidden ? 0 : 72);
    const hour = C.perHour(track, room);
    const v = C.trackLayout(track, hour, TRACK_LINE, dayNow());
    const lead = (v.rows.find(r => r.key === dayState.moment.block) || v.rows[0] || {}).key;
    const px = (n) => `${Math.round(n * 10) / 10}px`;
    const at = (page) => (dayState.shown === page ? ' aria-current="true"' : "");
    const hours = v.hours.map(h => `<i class="dt-tick" style="top:${px(h.y - 1)}"></i>`
        + (h.hour % (hour < 44 ? 2 : 1) === 0 && (v.now === null || Math.abs(h.y - v.now) > 24)
            ? `<span class="dt-hour" style="top:${px(Math.max(0, h.y - 10))}">${h.hour}</span>` : "")).join("");
    const gaps = v.gaps.map(({ free, top, bottom }) => {
        const tall = bottom - top, fits = free.fits || [];
        return `<button type="button" class="dt-free" data-page="free:${escapeHtml(free.from)}" data-k="free:${escapeHtml(free.from)}"${at(`free:${free.from}`)} style="top:${px(top)};height:${px(tall)}" aria-label="${escapeHtml(free.words)}">`
            + (tall >= 26 ? `<span>${escapeHtml(free.words)}</span>` : "")
            + (tall >= 62 && fits.length ? `<small><span dir="auto">${escapeHtml(fits[0].title)}</span>${fits.length > 1 ? `and ${fits.length - 1} more` : ""}</small>` : "") + `</button>`;
    }).join("");
    const rows = v.rows.map(r => {
        const b = r.blocks[0], tall = r.bottom - r.top - 2, more = r.blocks.length - 1;
        const w = 48 / r.lanes, x = r.inside ? 36 : w * r.lane, bw = r.inside ? 12 : w - (r.lanes > 1 ? 2 : 0);
        const mid = r.line + TRACK_LINE / 2, from = Math.min(Math.max(mid, r.top + 3), Math.max(r.bottom - 3, r.top + 3));
        const cls = r.key === lead || r.inside ? "lead" : "";
        const tail = more ? `${more} more` : b.about ? "about" : b.end ? `to ${C.hm(b.end)}` : "";
        const opens = b.ref && b.ref.type !== "event" && !more && C.refTarget(b.ref, panelOpening);
        const go = opens ? `data-ref-type="${escapeHtml(b.ref.type)}" data-ref-id="${escapeHtml(b.ref.id)}"` : `data-page="block:${escapeHtml(r.key)}"`;
        return `<span class="dt-block ${cls}" style="top:${px(r.top)};height:${px(Math.max(tall, 7))};left:${px(40 + x)};width:${px(bw)};border-radius:${px(Math.min(14, Math.max(3, tall / 2)))}">`
            + (tall >= 26 && r.lanes < 3 && !r.inside ? `<i data-lucide="${trackIcon(b)}"></i>` : "") + `</span>`
            + `<svg class="dt-wire ${cls}" aria-hidden="true"><path d="M${40 + w * (r.inside ? r.lanes : r.lane + 1)} ${from}H92L98 ${mid}h4"/></svg>`
            + `<button type="button" class="dt-row" ${go} data-k="block:${escapeHtml(r.key)}"${at(`block:${r.key}`)} style="top:${px(r.line)}">`
            + `<span class="dt-time">${C.hm(b.start)}</span><span class="dt-title" dir="auto">${escapeHtml(b.title)}</span>${tail ? `<span class="dt-tail">${escapeHtml(tail)}</span>` : ""}</button>`;
    }).join("");
    const now = v.now === null ? "" : `<span class="dt-now" style="top:${px(v.now)}">Now</span>`;
    el.style.height = px(v.height);
    nowFill(el, `<span class="dt-rail"></span>${hours}${gaps}${rows}${now}`);
}

// ── The quiet rows ─────────────────────────────────────────────────────

/** What is left of the day in one line each: {page or act, icon, title, text}. */
function dayRest() {
    const C = window.DanaNow;
    const d = nowState.data, v = nowState.line;
    const out = [];
    // One of them asks: they are all on the page of what needs the user.
    const live = liveAsks() ? [] : liveState.items.filter(a => !liveState.gone.has(a.id)).map(a => a.title);
    const jobs = [...document.querySelectorAll("#now-jobs .now-job .dn-item-title")].map(e => e.textContent);
    const going = [...live, ...jobs].filter(Boolean);
    if (going.length) out.push({ page: "going", icon: "zap", title: going.length === 1 ? "Going on" : `${going.length} going on`, text: going.join(", ") });
    const any = C.untimed(v);
    if (any.length) out.push({ page: "anytime", icon: "circle", title: "Any time today", text: any.map(u => u.item.title).join(", ") });
    const brief = C.briefingRow(d);
    if (brief) out.push({ act: "brief", arg: brief.edition, icon: brief.edition === "evening" ? "moon" : "sun", title: brief.title, text: brief.sub });
    const know = C.knowRow(d);
    if (know) out.push({ act: "know", icon: "info", title: know.title, text: know.sub });
    const rest = nowState.items.filter(i => nowState.rest.has(i.id));
    const wait = nowEl("now-wait-n").textContent;
    if (wait) out.push({ page: "wait", icon: "hourglass", title: wait.split(" · ")[0], text: [...rest, ...nowState.quiet].map(i => i.title).join(", ") });
    if (v.tomorrow && (!d.line.track || d.line.track.today)) out.push({ page: "tomorrow", icon: "calendar-days", title: "Tomorrow", text: v.tomorrow.first });
    if (v.earlier) out.push({ page: "earlier", icon: "history", title: "Earlier", text: v.earlier.summary });
    if (v.someday) out.push({ page: "someday", icon: "archive", title: "Without a time", text: v.someday.text.replace(" without a time", "") });
    if (!nowEl("now-home").dataset.off) out.push({ page: "home", icon: "house", title: "Home", text: "" });
    return out;
}

function drawRest() {
    nowFill(nowEl("day-rest"), dayRest().map(r => `<button type="button" class="day-quiet" ${r.page ? `data-page="${r.page}"` : `data-go="${r.act}" data-arg="${r.arg || ""}"`} data-k="rest:${r.page || r.act}"${r.page && dayState.shown === r.page ? ' aria-current="true"' : ""}>`
        + `<i data-lucide="${r.icon}" aria-hidden="true"></i><b>${escapeHtml(r.title)}</b>${r.text ? `<span dir="auto">${escapeHtml(r.text)}</span>` : ""}</button>`).join(""));
}

// ── The page beside the day ────────────────────────────────────────────

const PAGE_TITLES = { ideas: "Dana suggests", going: "Going on", anytime: "Any time today", wait: "Can wait", tomorrow: "Tomorrow", earlier: "Earlier today", someday: "Without a time", home: "Home controls" };
const factHtml = (icon, text) => `<p class="day-fact"><i data-lucide="${icon}" aria-hidden="true"></i><span dir="auto">${escapeHtml(text)}</span></p>`;

/** What could go in the free time `f`, each put there with one tap (only a reminder can). */
function fitsHtml(f, items = f.fits || []) {
    const at = window.DanaNow.placeAt(f, dayNow());
    return items.map(i => {
        const time = at.slice(11);
        const put = at && i.ref && i.ref.type === "task"
            ? `<button type="button" class="btn-text day-place" data-place="${escapeHtml(i.ref.id)}" data-at="${at}" data-title="${escapeHtml(i.title)}" data-k="place:${escapeHtml(i.ref.id)}" aria-label="${escapeHtml(`${i.title}: at ${time}`)}">At ${time}</button>` : "";
        return lineItemHtml({ title: i.title, sub: i.note || "", ref: i.ref }, `fit:${(i.ref || {}).id || i.title}`, put);
    }).join("");
}

/** A page made of the track's own words: a block (an event, a way, the points of one minute) or free time. */
function trackPageHtml(page) {
    const C = window.DanaNow;
    const v = C.pageOf(nowState.data, page);
    if (!v) return null;
    const track = nowState.data.line.track;
    const more = nowState.line.someday && nowState.line.someday.text && panelOpening("task")
        ? `<button type="button" class="btn-text" data-ref-type="task" data-ref-id="">${escapeHtml(nowState.line.someday.text)}</button>` : "";
    if (v.free) {
        const items = (v.free.fits || []).length ? v.free.fits : track.free.flatMap(f => f.fits || []);
        const fits = C.placeAt(v.free, dayNow()) ? fitsHtml(v.free, items) : "";
        return { title: v.free.words[0].toUpperCase() + v.free.words.slice(1), sub: `${C.hm(v.free.from)} to ${C.hm(v.free.to)}`,
                 html: (fits ? `<h3 class="day-sec">Could go here</h3>${fits}` : `<p class="day-none">Nothing planned.</p>`) + more };
    }
    const b = v.blocks[0];
    if (v.blocks.length > 1) return { title: b.label || C.hm(b.start), sub: b.label ? `About ${C.hm(b.start)}` : "",
        html: v.blocks.map((x, i) => lineItemHtml({ title: x.title, sub: x.note || "", ref: x.ref }, `pt:${i}`)).join("") };
    const way = b.kind === "event" && b.ref ? track.blocks.find(x => x.kind === "trip" && x.ref && x.ref.id === b.ref.id) : null;
    const opens = C.refTarget(b.ref, panelOpening);
    return { title: b.title, sub: "", html: factHtml("clock", C.blockWhen(b)) + (b.note ? factHtml(b.kind === "train" ? "train-front" : "map-pin", b.note) : "") + (way ? factHtml("car", `Leave at ${C.hm(way.start)}`) : "")
        + `<div class="day-page-acts">${opens ? `<button type="button" class="btn-text" data-ref-type="${escapeHtml(b.ref.type)}" data-ref-id="${escapeHtml(b.ref.id)}">Open it</button>` : ""}`
        + (/^\/(?!\/)/.test(b.open || "") ? `<a class="btn-text" href="${escapeHtml(b.open)}">${b.kind === "train" ? "Open Trains" : "Open it"}</a>` : "")
        + `<button type="button" class="btn-text" data-ask="${escapeHtml(b.title)}">Ask Dana about it</button></div>` };
}

/** Under a page nobody picked: what could go in the day's free time, and what is good to know. */
function aroundHtml(page) {
    const track = nowState.data.line && nowState.data.line.track;
    const fits = track ? track.free.filter(f => `free:${f.from}` !== page).map(f => fitsHtml(f)).join("") : "";
    const know = nowState.data.line && nowState.data.line.know;
    return (fits ? `<h3 class="day-sec">Could go in your free time</h3>${fits}` : "")
        + (know && know.lines && know.lines.length ? `<h3 class="day-sec">Good to know</h3>` + know.lines.map(k =>
            `<div class="day-item-row"><button type="button" class="day-item" data-go="know"><span class="day-title" dir="auto">${escapeHtml(k.title)}</span></button></div>`).join("") : "");
}

/** Shows the page: what was picked while it has something to say, else (two panes) what matters now. */
function dayPaint() {
    const C = window.DanaNow;
    const root = nowEl("now-root");
    if (!nowState.data || root.dataset.state !== "ready") return;
    const needs = C.needsOf(nowState.data, new Set([...nowState.pending, ...liveState.gone]));
    const asks = needs.length > 0 || nowState.items.some(i => !nowState.rest.has(i.id));
    const rows = new Set(dayRest().map(r => r.page));
    const stands = (p) => (p === "needs" ? asks : p === "ideas" ? true : /^(block|free):/.test(p) ? Boolean(C.pageOf(nowState.data, p)) : rows.has(p));
    if (dayState.page && !stands(dayState.page)) dayState.page = null;
    const page = dayState.page || (dayState.wide ? C.firstPage(nowState.data, dayState.moment, asks, window.DanaIdeas.row()) : "");
    const turned = page !== dayState.shown;
    dayState.shown = page;
    root.dataset.wide = String(dayState.wide);
    root.dataset.page = dayState.wide || page ? "open" : "";
    const own = /^(block|free):/.test(page) ? trackPageHtml(page) : null;
    nowEl("day-page").hidden = !dayState.wide && !page;
    nowEl("day-page-h").textContent = own ? own.title : page === "needs" ? C.needLine(Math.max(1, needs.length)) : PAGE_TITLES[page] || "";
    nowEl("day-page-s").textContent = own ? own.sub : page === "wait" ? "Nothing here is asking now" : page === "earlier" && nowState.line.earlier ? nowState.line.earlier.summary : "";
    nowEl("day-page-head").hidden = dayState.wide && ["needs", "ideas"].includes(page);
    for (const el of nowEl("day-page").querySelectorAll("[data-body]")) el.hidden = !page || el.dataset.body !== (own ? "own" : page);
    nowFill(nowEl("day-own"), own ? own.html : "");
    nowEl("day-own").hidden = !own;
    if (page === "anytime") nowFill(nowEl("day-anytime"), C.untimed(nowState.line).map((u, i) => lineItemHtml({ ...u.item, sub: [u.moment, u.item.sub].filter(Boolean).join(" · ") }, `any:${i}`)).join(""));
    window.DanaIdeas.draw(nowEl("day-ideas"), { shown: page === "ideas", picked: dayState.page === "ideas", now: nowState.data.now });
    nowFill(nowEl("day-around"), dayState.wide && !dayState.page && page !== "needs" ? aroundHtml(page) : "");
    nowEl("day-calm").hidden = Boolean(page);
    if (turned) nowEl("day-page").scrollTop = 0;
    drawNeedsRow(needs);
    drawSuggestsRow(!asks);
    nowEl("day-needs").toggleAttribute("aria-current", page === "needs");
    nowEl("day-suggests").toggleAttribute("aria-current", page === "ideas");
    drawTrack();
    drawRest();
    refreshIcons();
}

/** Opens a page of the day (null: back to the day). */
function dayOpen(page) {
    const back = page === null ? dayState.shown : "";
    dayState.page = page;
    window.DanaIdeas.address(page);
    dayPaint();
    if (dayState.wide) return;
    nowEl("now-scroll").scrollTop = 0;
    if (page) nowEl("day-page-h").focus();
    else document.querySelector(`#day-main [data-page="${CSS.escape(back)}"]`)?.focus();
}

/** Put a reminder without a time into free time (the same change as its own editor's; Undo takes the time off again). */
async function dayPlace(btn) {
    btn.disabled = true;
    const { place: id, at, title } = btn.dataset;
    const put = (triggers) => nowRequest("PUT", `/api/tasks/${encodeURIComponent(id)}`, { triggers });
    const r = await put({ time: at });
    if (r.status === 200) showAppToast(`“${title}” at ${at.slice(11)}`, { label: "Undo", run: async () => { await put({}); refreshNow(); } });
    else nowToast((r.body && r.body.error) || "Couldn't set the time");
    refreshNow();
}

/** Asks Dana about a thing of the day: the conversation, with the words begun. */
function dayAsk(title) {
    openConversation();
    const input = nowEl("chat-text-input");
    if (!input) return;
    input.value = `About “${title}”: `;
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.focus();
}

// Two panes while the screen's own width holds them: beside the conversation it may not.
new ResizeObserver(([e]) => {
    const w = Math.round(e.contentRect.width);
    if (!w || w === dayState.width) return;
    dayState.width = w;
    dayState.wide = w >= DAY_WIDE;
    if (nowState.drawn) { drawHero(); dayPaint(); }
}).observe(nowEl("now-scroll"));
