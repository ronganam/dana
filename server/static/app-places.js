/* The web app — the navigation's places, pure (static/app.js says how the app's scripts fit together).
 *
 * The web has the phone's places (docs/design.md, "Per surface"): Now, then the addon pages with a Nav (the
 * main places, in Nav order), and the shell's own core places (Settings), drawn at the rail's foot. Up to
 * NAV_MAX_PRIMARY main places are primary: the phone's bottom bar (they plus More) and the rail. By default
 * they are Now and the pages whose Nav asks for it (Reminders, Watching, Inbox). Everything else is "the rest",
 * listed under More, with Settings. The admin screens (Add-ons, Devices, …) are no places: Settings holds them,
 * and a screen that is no place shows the place it belongs to as current (`placeOf`).
 * The saved choice is a list of place ids; ids the user no longer has are skipped, new pages fall into the
 * rest by their Nav order. No DOM here: app-nav.js draws it; tests/test_web_places.mjs tests it.
 */

const NAV_MAX_PRIMARY = 4;   // the phone bar's places (a fifth slot is More)

/** {main, core}: the lead places first (one place or a list: Now), then the pages with a Nav in Nav
 *  order; `core` as given. Each place: {id, label, icon, order, primary, lead, href}. */
function navPlaces(lead, entries, core) {
    const place = (p, isLead) => ({ id: p.id, label: p.label, icon: p.icon, order: Number.isFinite(p.order) ? p.order : 100,
                                    primary: Boolean(p.primary), lead: isLead, href: p.href || null });
    const seen = new Set();
    const main = [];
    const leads = (Array.isArray(lead) ? lead : [lead]).filter(Boolean);
    const pages = (entries || []).filter(e => e && e.nav !== false)
        .sort((x, y) => (x.order ?? 100) - (y.order ?? 100) || String(x.label).localeCompare(String(y.label)));
    for (const [p, isLead] of [...leads.map(p => [p, true]), ...pages.map(p => [p, false])]) {
        if (!p || !p.id || seen.has(p.id)) continue;
        seen.add(p.id);
        main.push(place(p, isLead));
    }
    return { main, core: (core || []).filter(p => p && p.id && !seen.has(p.id)).map(place) };
}

/** The primary places when the user chose none: the lead places (at least the first main place), then the
 *  pages whose Nav asks for it (`primary`), then the first others in Nav order, up to `max`. */
function defaultPrimary(main, max = NAV_MAX_PRIMARY) {
    const out = main.length ? [main[0].id] : [];
    for (const p of main.slice(1)) if (p.lead && out.length < max) out.push(p.id);
    for (const p of main.slice(1)) if (p.primary && !out.includes(p.id) && out.length < max) out.push(p.id);
    for (const p of main) if (out.length < max && !out.includes(p.id)) out.push(p.id);
    return out;
}

/** A saved choice (the stored text) as a list of ids, or null when there is none or it is unreadable. */
function parseChoice(text) {
    if (typeof text !== "string" || !text) return null;
    try {
        const v = JSON.parse(text);
        return Array.isArray(v) ? v.filter(x => typeof x === "string") : null;
    } catch (_) {
        return null;
    }
}

/** The primary ids: the saved choice's ids that are main places, once each, at most `max`; the defaults
 *  when there is no choice or none of its ids is a place any more. */
function applyChoice(main, saved, max = NAV_MAX_PRIMARY) {
    if (Array.isArray(saved)) {
        const ids = new Set(main.map(p => p.id));
        const out = [];
        for (const id of saved) if (ids.has(id) && !out.includes(id) && out.length < max) out.push(id);
        if (out.length) return out;
    }
    return defaultPrimary(main, max);
}

/** {primary, rest, core}: the primary places in the chosen order, the other main places in Nav order. */
function navLayout(places, primaryIds) {
    const byId = new Map(places.main.map(p => [p.id, p]));
    const primary = primaryIds.map(id => byId.get(id)).filter(Boolean);
    const chosen = new Set(primary.map(p => p.id));
    return { primary, rest: places.main.filter(p => !chosen.has(p.id)), core: places.core };
}

/** The places More lists (the bar's More and the rail's): the rest, then the core group (Settings). */
function morePlaces(layout) {
    return [...layout.rest.map(p => p.id), ...layout.core.map(p => p.id)];
}

/** The place a screen shows as current: a place itself; a screen `owners` names (an admin screen → "settings",
 *  a view of a page → its page) that place; else null (the place shown before stays current).
 *  {id, more}: `more` when that place is listed under More on the phone bar (`rail`: on the rail, where the
 *  core group has its own row at the foot). */
function placeOf(screen, layout, owners, rail = false) {
    const own = owners && Object.prototype.hasOwnProperty.call(owners, screen) ? owners[screen] : null;
    const id = own || screen;
    if (id === "more") return { id: "more", more: true };
    if (layout.primary.some(p => p.id === id)) return { id, more: false };
    if (layout.rest.some(p => p.id === id)) return { id, more: true };
    if (layout.core.some(p => p.id === id)) return { id, more: !rail };
    return null;
}

/** The More button's badge from the badges of the places under it (`badges`: id → {text, tone}, the
 *  text a page's badge shows: "3", "99+", or a short word): {text, dot, tone}. Counts add up (99+ past 99);
 *  a word with no count makes a dot; the tone is "quiet" only when every badge under More is quiet. */
function moreBadge(ids, badges) {
    let total = 0, word = false, loud = false, any = false;
    for (const id of ids) {
        const b = badges && (typeof badges.get === "function" ? badges.get(id) : badges[id]);
        const text = b && b.text ? String(b.text) : "";
        if (!text) continue;
        any = true;
        if (b.tone !== "quiet") loud = true;
        const n = /^(\d+)(\+?)$/.exec(text);
        if (n) total += Number(n[1]) + (n[2] ? 1 : 0); else word = true;
    }
    const text = total > 99 ? "99+" : total > 0 ? String(total) : "";
    return { text, dot: !text && word, tone: any && !loud ? "quiet" : "" };
}

/** `ids` with `id` moved `delta` places (−1 up, 1 down), kept inside the list. */
function movePlace(ids, id, delta) {
    const i = ids.indexOf(id);
    const j = i + delta;
    if (i < 0 || j < 0 || j >= ids.length) return ids.slice();
    const out = ids.slice();
    [out[i], out[j]] = [out[j], out[i]];
    return out;
}

/** `ids` with `id` added at the end, when there is room (at most `max`). */
function pinPlace(ids, id, max = NAV_MAX_PRIMARY) {
    return ids.includes(id) || ids.length >= max ? ids.slice() : [...ids, id];
}

/** `ids` without `id`; the last one stays (the bar always has a place besides More). */
function unpinPlace(ids, id) {
    return ids.length <= 1 ? ids.slice() : ids.filter(x => x !== id);
}
