/* The web app — the shared conversation's memory line and the open conversation's cost (static/app.js says how
 * the app's scripts fit together).
 *
 * The shared thread (session `main`: phone, watch, tablet, web) tells clients where Dana's memory of it
 * starts (`context_from_seq`, `context_expires_at` in its state; docs/agent-actions.md). This file keeps
 * that and works out where the chat draws its "Dana remembers from here" line; at the end, what the open chat
 * has cost. Pure, no DOM: it loads in Node as is (test_web_thread.mjs).
 */

const THREAD_ID = "main";

/** What the open chat knows about the shared thread; null for an ordinary chat. */
let threadInfo = null;

/** The stored `seq` in a thread message id (`msg_user_12`, `msg_assistant_12`, `msg_tool_12_<call>`), or null. */
function threadSeqOf(id) {
    const m = /^msg_(?:user|assistant|tool)_(\d+)(?:_|$)/.exec(String(id || ""));
    return m ? Number(m[1]) : null;
}

/** Keep the memory fields of a thread state payload (GET /api/sessions/main or a run's final state). */
function applyThreadInfo(state, { page = false } = {}) {
    if (!state || state.thread !== true) {
        if (page) threadInfo = null;
        return;
    }
    const prev = threadInfo || {};
    threadInfo = {
        fromSeq: state.context_from_seq ?? null,
        expiresAt: state.context_expires_at ?? null,
        // The paging cursor comes from the page the chat loaded, not from a run's newest-60 state.
        hasMore: page ? !!state.has_more : !!prev.hasMore,
        before: page ? (state.before ?? null) : (prev.before ?? null),
        known: "context_from_seq" in state,
    };
}

/**
 * Where the memory line goes in `messages`, or null for none.
 *
 * Returns `{index, fresh}`: the line goes before `messages[index]`, everything above it is no longer
 * remembered. `fresh` = Dana remembers nothing (just cleared, or the quiet gap ran out): the line goes
 * after the last message. Messages sent in this page view (no stored seq yet) are newer than any stored one.
 */
function threadDivider(messages, info, nowSec) {
    if (!info || !info.known || !messages || !messages.length) return null;
    const expired = info.expiresAt != null && nowSec >= info.expiresAt;
    if (info.fromSeq == null || expired) return { index: messages.length, fresh: true };
    let index = messages.findIndex(m => threadSeqOf(m.id) === info.fromSeq);
    if (index < 0) {
        const maxSeq = Math.max(-1, ...messages.map(m => threadSeqOf(m.id) ?? -1));
        if (info.fromSeq > maxSeq) {
            // It starts at a message sent from this page: the first one without a stored seq.
            index = messages.findIndex(m => m.role === "user" && threadSeqOf(m.id) == null);
            if (index < 0) index = messages.length;
        } else {
            // It starts above the loaded page: everything shown is remembered.
            index = 0;
        }
    }
    return index > 0 ? { index, fresh: false } : null;
}

/* ── What the open conversation has cost ─────────────────────────────────────────────────────────────
 * Every session state carries `cost` ({total, unpriced, since, parts: [{key, label, cost}]}, USD; the shared
 * conversation's from the start of its current topic): the chat's own steps and the work it started (a browsing
 * task) together (server/docs/usage.md, "Per conversation"). app-chat.js draws it in the header. */

/** The open conversation's cost (the last state or refresh), or null before one came. */
let chatCost = null;

/** Keep a state payload's (or GET /api/sessions/{id}/cost's) cost; true when what is shown changed. */
function applyChatCost(cost) {
    if (!cost || typeof cost !== "object" || typeof cost.total !== "number") return false;
    const before = chatCost ? JSON.stringify(chatCost) : "";
    chatCost = { total: cost.total, unpriced: Number(cost.unpriced) || 0, since: cost.since ?? null,
                 parts: Array.isArray(cost.parts) ? cost.parts.filter(p => p && typeof p.cost === "number") : [] };
    return JSON.stringify(chatCost) !== before;
}

/** USD for the header: "$0.84", "<$0.01" for a fraction of a cent, whole dollars from $100. */
function costText(usd) {
    const n = Number(usd) || 0;
    if (n <= 0) return "$0.00";
    if (n < 0.01) return "<$0.01";
    if (n >= 100) return "$" + Math.round(n).toLocaleString("en-US");
    return "$" + n.toFixed(2);
}

/** Whether the header shows a cost at all: once something was spent (a new chat or topic shows nothing). */
function costShown(cost) {
    return !!cost && (cost.total > 0 || cost.unpriced > 0);
}

/** The breakdown as lines [{label, value}], the costliest first, then the calls without a known price. */
function costLines(cost) {
    if (!costShown(cost)) return [];
    const lines = cost.parts.filter(p => p.cost > 0)
        .map(p => ({ label: String(p.label || p.key || "Other"), value: costText(p.cost) }));
    if (cost.unpriced > 0) {
        lines.push({ label: cost.unpriced === 1 ? "1 call without a known price"
                                                : `${cost.unpriced} calls without a known price`, value: "" });
    }
    return lines;
}

/** One sentence for the tooltip and screen readers. */
function costSummary(cost, thread) {
    if (!costShown(cost)) return "";
    const parts = costLines(cost).map(l => (l.value ? `${l.label} ${l.value}` : l.label));
    return `${thread ? "This topic has cost" : "This chat has cost"} ${costText(cost.total)}`
        + (parts.length ? `: ${parts.join(", ")}` : "");
}
