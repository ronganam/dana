/* The web app — the Debug screen (static/app.js says how the app's scripts fit together).
 *
 * Server logs (polled while the screen is open), the sessions list and one session's history. A dense tool in the
 * design system's tokens (server/docs/web-design.md): the page header back to Settings (refresh, and "⋯" with
 * Clear the log and Delete this session), the sessions as a group of compact rows, Server log | Session as a
 * segmented control; logs and JSON in the code face.
 */

// ── Debug & Logs controller state ──
let debugSessionCache = [];
let selectedDebugSessionId = null;
let activeDebugSessionData = null;
let debugView = "logs";
let debugLogsTimer = null;

function stopDebugPolling() {
    if (debugLogsTimer) {
        clearInterval(debugLogsTimer);
        debugLogsTimer = null;
    }
}

function startDebugPolling() {
    if (debugLogsTimer) return;
    loadDebugLogs();
    debugLogsTimer = setInterval(loadDebugLogs, 2000);
}

function setDebugView(view) {
    debugView = view;
    const toggle = document.getElementById("debug-view-toggle");
    toggle?.querySelectorAll(".dn-seg-btn").forEach(btn => {
        btn.setAttribute("aria-pressed", String(btn.getAttribute("data-view") === view));
    });
    const liveView = document.getElementById("debug-live-logs-view");
    const sessionView = document.getElementById("debug-session-view");
    if (liveView) liveView.classList.toggle("hidden", view !== "logs");
    if (sessionView) sessionView.classList.toggle("hidden", view !== "session");
    refreshIcons();
}

document.querySelectorAll("#debug-view-toggle .dn-seg-btn").forEach(btn => {
    btn.addEventListener("click", () => setDebugView(btn.getAttribute("data-view")));
});

async function loadDebugLogs() {
    const logsEl = document.getElementById("debug-live-logs");
    if (!logsEl) return;
    try {
        const res = await fetch("/api/debug/logs");
        if (!res.ok) return;
        const logs = await res.json();
        const lines = Array.isArray(logs)
            ? logs.map(l => (typeof l === "string" ? l : (l.formatted || l.message || JSON.stringify(l))))
            : [JSON.stringify(logs, null, 2)];
        const nearBottom = logsEl.scrollTop + logsEl.clientHeight >= logsEl.scrollHeight - 60;
        logsEl.textContent = lines.join("\n");
        if (nearBottom) logsEl.scrollTop = logsEl.scrollHeight;
        const indicator = document.getElementById("debug-live-indicator");
        if (indicator) indicator.textContent = `Live · ${lines.length} lines`;
    } catch (e) {
        console.error(e);
    }
}

async function loadDebugData() {
    const sessList = document.getElementById("debug-sessions-list");
    try {
        const res = await fetch("/api/debug/sessions");
        if (res.ok && sessList) {
            const sessions = await res.json();
            debugSessionCache = sessions || [];
            renderDebugSessionsList();
        }
    } catch (e) {
        console.error(e);
    }
    await loadDebugLogs();
}

function renderDebugSessionsList() {
    const sessList = document.getElementById("debug-sessions-list");
    if (!sessList) return;

    if (debugSessionCache.length === 0) {
        sessList.innerHTML = `<p class="dn-empty dbg-empty">No sessions recorded yet.</p>`;
        return;
    }

    sessList.innerHTML = debugSessionCache.map(s => {
        const isActive = s.session_id === selectedDebugSessionId;
        const n = s.history_length ?? 0;
        return `
                <button type="button" class="dn-item dbg-sess${isActive ? " selected" : ""}" data-sid="${escapeHtml(s.session_id)}"${isActive ? ' aria-current="true"' : ""}>
                    <span class="dn-item-text">
                        <span class="dbg-sess-id">${escapeHtml(s.session_id)}</span>
                        <span class="dn-item-sub">${n} message${n === 1 ? "" : "s"}${s.has_pending_approval ? ` · <span class="dbg-warm">waiting for an OK</span>` : ""} · ${escapeHtml(formatTime(s.updated_at))}</span>
                    </span>
                </button>
            `;
    }).join("");

    sessList.querySelectorAll("[data-sid]").forEach(item => {
        item.addEventListener("click", () => selectDebugSession(item.getAttribute("data-sid")));
    });
    refreshIcons();
}

async function selectDebugSession(sid) {
    selectedDebugSessionId = sid;
    setDebugView("session");
    renderDebugSessionsList();

    const detailEl = document.getElementById("debug-session-detail");
    if (!detailEl) return;
    detailEl.innerHTML = `<p class="dn-empty dbg-empty">Loading the session…</p>`;

    try {
        const res = await fetch(`/api/debug/sessions/${encodeURIComponent(sid)}`);
        if (!res.ok) throw new Error("Session not found");
        activeDebugSessionData = await res.json();
        renderDebugSessionDetail();
    } catch (e) {
        activeDebugSessionData = null;
        detailEl.innerHTML = `<p class="dn-empty dbg-empty dbg-bad">Couldn't load this session.</p>`;
    }
    refreshIcons();
}

function extractHistoryText(content) {
    if (content == null) return "";
    if (typeof content === "string") return content;
    if (Array.isArray(content)) {
        return content
            .filter(p => p && typeof p === "object" && p.type === "text" && p.text)
            .map(p => p.text)
            .join("\n");
    }
    return "";
}

function historyEntryHtml(entry, idx) {
    const role = entry.role || entry.sender || "unknown";
    const content = extractHistoryText(entry.content);
    const roleClass = role === "user" ? "role-user" : role === "tool" ? "role-tool" : "role-assistant";
    const roleLabel = role === "tool" ? "tool · " + (entry.name || "") : role;
    let body = "";
    if (content) body += `<div class="dbg-msg-content">${escapeHtml(typeof content === "string" ? content : String(content))}</div>`;
    if (Array.isArray(entry.tool_calls) && entry.tool_calls.length > 0) {
        entry.tool_calls.forEach((tc, ti) => {
            const fn = tc.function || {};
            body += `
                    <div class="dbg-toolcall" data-tc="${idx}_${ti}">
                        <button type="button" class="dbg-toolcall-head" aria-expanded="false">
                            <span>${escapeHtml(fn.name || "tool_call")}</span>
                            <i data-lucide="chevron-down" class="dbg-chevron"></i>
                        </button>
                        <pre class="dbg-toolcall-args hidden">${escapeHtml(JSON.stringify(fn.arguments == null ? tc.arguments : fn.arguments, null, 2))}</pre>
                    </div>
                `;
        });
    }

    return `
            <div class="dbg-msg">
                <div class="dbg-msg-head">
                    <span class="dbg-role ${roleClass}">${escapeHtml(String(roleLabel))}</span>
                    <span class="dbg-msg-idx">#${idx + 1}</span>
                </div>
                ${body}
            </div>
        `;
}

function renderDebugSessionDetail() {
    const detailEl = document.getElementById("debug-session-detail");
    if (!detailEl) return;
    const d = activeDebugSessionData;
    if (!d) return;

    const history = Array.isArray(d.history) ? d.history : [];
    const lastUpdated = d.updated_at || d.timestamp || "";
    const envVars = (typeof d.environment_variables === "object" && d.environment_variables) ? d.environment_variables : null;

    let html = `
            <div class="dbg-session-head">
                <div>
                    <div class="dbg-sid">${escapeHtml(d.session_id || selectedDebugSessionId)}</div>
                    <p class="dbg-meta">${[escapeHtml(d.agent_model || "Unknown model"), `${history.length} message${history.length === 1 ? "" : "s"}`,
                        d.pending_approval ? `<span class="dbg-warm">waiting for an OK</span>` : "", lastUpdated ? escapeHtml(formatTime(lastUpdated)) : ""].filter(Boolean).join(" · ")}</p>
                </div>
            </div>
        `;

    if (d.error_context) {
        html += `
                <div class="dbg-error-box">
                    <h3 class="dbg-h">Error</h3>
                    <pre>${escapeHtml(d.error_context)}</pre>
                </div>
            `;
    }

    if (d.pending_approval) {
        html += `
                <div class="dbg-box">
                    <h3 class="dbg-h">Waiting for an OK</h3>
                    <pre>${escapeHtml(JSON.stringify(d.pending_approval, null, 2))}</pre>
                </div>
            `;
    }

    html += `
            <div class="dbg-box">
                <h3 class="dbg-h">History</h3>
                ${history.length ? history.map(historyEntryHtml).join("") : `<p class="dn-support">No messages in the history.</p>`}
            </div>
        `;

    if (envVars) {
        const envRows = Object.entries(envVars)
            .slice(0, 120)
            .map(([k, v]) => `<tr><td>${escapeHtml(k)}</td><td class="dbg-env-val">${escapeHtml(String(v))}</td></tr>`)
            .join("");
        html += `
                <div class="dbg-box">
                    <h3 class="dbg-h">Environment variables</h3>
                    <table class="dbg-env-table">
                        <tbody>${envRows || "<tr><td>None</td></tr>"}</tbody>
                    </table>
                </div>
            `;
    }

    html += `
            <div class="dbg-box">
                <h3 class="dbg-h">Raw JSON</h3>
                <pre class="dbg-raw-json">${escapeHtml(JSON.stringify(d, null, 2))}</pre>
            </div>
        `;

    detailEl.innerHTML = html;

    // Collapsible tool calls
    detailEl.querySelectorAll(".dbg-toolcall-head").forEach(head => {
        head.addEventListener("click", () => {
            const isOpen = head.parentElement.classList.toggle("open");
            head.setAttribute("aria-expanded", String(isOpen));
            head.querySelector(".dbg-chevron")?.classList.toggle("open", isOpen);
            head.parentElement.querySelector(".dbg-toolcall-args")?.classList.toggle("hidden", !isOpen);
        });
    });
    refreshIcons();
}

document.getElementById("btn-refresh-debug")?.addEventListener("click", loadDebugData);
async function clearDebugLogs() {
    if (!confirm("Clear the server log?")) return;
    await fetch("/api/debug/logs", { method: "DELETE" });
    loadDebugData();
}
async function deleteDebugSession() {
    if (!selectedDebugSessionId) return;
    if (!confirm(`Delete the debug session ${selectedDebugSessionId}?`)) return;
    await fetch(`/api/debug/sessions/${encodeURIComponent(selectedDebugSessionId)}`, { method: "DELETE" });
    selectedDebugSessionId = null;
    activeDebugSessionData = null;
    setDebugView("logs");
    loadDebugData();
}
document.getElementById("btn-debug-more")?.addEventListener("click", (e) => {
    window.Dana?.menu(e.currentTarget, [
        { label: "Clear the server log", icon: "eraser", danger: true, onSelect: clearDebugLogs },
        { label: "Delete this session", icon: "trash-2", danger: true, disabled: !selectedDebugSessionId, onSelect: deleteDebugSession },
    ], { label: "More for Debug" });
});
