/* The web app — the Chat screen (static/app.js says how the app's scripts fit together).
 *
 * Its elements, the header (title "Dana", "Conversation" in the side pane, and its one overflow: new topic
 * or new chat, the model, the realtime voice, a call), image attachment, the composer (the mic is its one
 * filled action while it is empty, Send once something is typed), sending, rendering the messages (bubbles,
 * step lines, the approval card shared with Now: app-cards-core.js, answers with UI under a reply:
 * answer-ui-core.js, receipts with Undo, selections, step-limit prompts), the chats list, and restoring the open chat on page load. Runs stream through
 * app-stream.js. docs/web-design.md, "Chat".
 */

// ══════════════════════════════════════════════════════════════════════
// 4. SCREEN 1: CHAT & ASSISTANT CONTROLLER
// ══════════════════════════════════════════════════════════════════════

const chatMessagesEl = document.getElementById("chat-messages");
const chatTextInput = document.getElementById("chat-text-input");
const chatSendBtn = document.getElementById("btn-chat-send");
const chatImgBtn = document.getElementById("btn-chat-img");
const chatImgInput = document.getElementById("chat-img-input");
const chatAttachedPreview = document.getElementById("chat-attached-preview");
const chatPreviewImg = document.getElementById("chat-preview-img");
const chatPreviewName = document.getElementById("chat-preview-name");
const chatPreviewRemove = document.getElementById("btn-chat-preview-remove");
const chatSessionIdLabel = document.getElementById("chat-session-id-label");
const chatSessionBadge = document.getElementById("chat-session-badge");
const chatInputWrapper = document.getElementById("chat-input-wrapper");
const btnChatNewSession = document.getElementById("btn-chat-new-session");
const btnChatHistory = document.getElementById("btn-chat-history");
const chatLayout = document.querySelector(".chat-layout");
const chatSidebarList = document.getElementById("chat-sessions-list");
const btnChatNewTopic = document.getElementById("btn-chat-new-topic");
const btnChatCall = document.getElementById("btn-chat-call");
const chatCallIcon = document.getElementById("chat-call-icon");
const chatCallBanner = document.getElementById("chat-call-banner");
const callBannerStatus = document.getElementById("call-banner-status");
const callPulseOrb = document.getElementById("call-pulse-orb");
const btnCallHangup = document.getElementById("btn-call-hangup");
const btnCallMute = document.getElementById("btn-call-mute");
const callMuteIcon = document.getElementById("call-mute-icon");
const chatModelBtn = document.getElementById("chat-model-btn");
const chatModelLabel = document.getElementById("chat-model-label");

// The line under the title: which chat is open, in words (never a session id).
let openChatTitle = "";
let openChatContext = null;   // what this chat is about (a call, a task…: the session's `context`), or null
function updateSessionBadge() {
    const shared = currentSessionId === THREAD_ID;
    if (chatSessionIdLabel) {
        chatSessionIdLabel.textContent = shared ? "Shared with your devices" : (openChatTitle || "A separate chat");
        chatSessionIdLabel.setAttribute("dir", "auto");
    }
    if (chatSessionBadge) chatSessionBadge.title = shared ? "The conversation your phone, watch and tablet share" : "";
    markActiveSidebarItem();
    drawChatCost();
}

// What the open conversation has cost (app-thread.js keeps it; the shared one's current topic): a quiet amount
// after the line under the title, the breakdown on hover and in a menu on a tap. From every state (a loaded chat,
// a run's closing frame, New topic) and GET /api/sessions/{id}/cost when the window comes back, when it is
// tapped, and every 30 s for 10 minutes after it last changed (a browsing task the chat started keeps spending).
const chatCostBtn = document.getElementById("chat-cost");
const COST_POLL_MS = 30000;
const COST_POLL_FOR_MS = 10 * 60 * 1000;
let costChangedAt = 0;
function drawChatCost() {
    if (!chatCostBtn) return;
    const shown = costShown(chatCost);
    chatCostBtn.hidden = !shown;
    if (!shown) return;
    const summary = costSummary(chatCost, currentSessionId === THREAD_ID);
    chatCostBtn.textContent = costText(chatCost.total);
    chatCostBtn.title = summary;
    chatCostBtn.setAttribute("aria-label", summary);
}
/** A state's (or the cost endpoint's) cost for the chat `sid`; ignored once another chat is open. `ran`: a run's
 *  closing state (its last step may be counted a moment later, and work it started may go on spending). */
function takeChatCost(cost, sid, ran = false) {
    if (sid && sid !== currentSessionId) return;
    if (applyChatCost(cost) || ran) costChangedAt = Date.now();
    drawChatCost();
}
function forgetChatCost() {
    chatCost = null;
    costChangedAt = 0;
    drawChatCost();
}
async function refreshChatCost() {
    const sid = currentSessionId;
    if (!sid) return;
    try {
        const res = await fetch(`/api/sessions/${encodeURIComponent(sid)}/cost`);
        if (res.ok && sid === currentSessionId) takeChatCost(await res.json(), sid);
    } catch (_) { /* keep what is shown */ }
}
chatCostBtn?.addEventListener("click", async () => {
    await refreshChatCost();
    const items = costLines(chatCost).map(l => ({ label: l.label, hint: l.value, onSelect: () => switchTab("usage") }));
    if (!items.length) return;
    items.push(null, { label: "See all usage", icon: "chart-column", onSelect: () => switchTab("usage") });
    window.Dana.menu(chatCostBtn, items, { label: costSummary(chatCost, currentSessionId === THREAD_ID) });
});
window.addEventListener("focus", () => { if (chatCost) refreshChatCost(); });
setInterval(() => {
    if (!document.hidden && costChangedAt && Date.now() - costChangedAt < COST_POLL_FOR_MS) refreshChatCost();
}, COST_POLL_MS);
updateSessionBadge();

// The header's one overflow: what the conversation can do besides talking.
const btnChatMore = document.getElementById("btn-chat-more");
btnChatMore?.addEventListener("click", () => {
    const shared = currentSessionId === THREAD_ID;
    const items = [];
    if (shared) items.push({ label: "New topic", icon: "rotate-ccw", onSelect: () => btnChatNewTopic?.click() });
    items.push({ label: "New chat", icon: "square-pen", onSelect: () => btnChatNewSession?.click() });
    const models = chatLlmSelect ? [...chatLlmSelect.options] : [];
    if (models.length > 1) {
        items.push(null);
        for (const opt of models) {
            const on = opt.value === selectedLlm;
            items.push({ label: opt.textContent, icon: on ? "check" : "", hint: on ? "In use" : "",
                         onSelect: () => { chatLlmSelect.value = opt.value; chatLlmSelect.dispatchEvent(new Event("change")); } });
        }
    }
    items.push(null);
    const mini = selectedRealtimeModel === "gpt-realtime-mini";
    items.push({ label: mini ? "Calls: quick voice" : "Calls: full voice", icon: "audio-lines",
                 hint: "Switch", onSelect: () => chatModelBtn?.click() });
    items.push({ label: isCallActive ? "End the voice call" : "Start a voice call", icon: isCallActive ? "phone-off" : "phone",
                 onSelect: () => btnChatCall?.click() });
    window.Dana.menu(btnChatMore, items, { label: "Conversation" });
});

btnChatNewSession?.addEventListener("click", () => {
    detachChatStream();
    currentSessionId = "web_" + Math.random().toString(36).substring(2, 10);
    localStorage.setItem("dana_session_id", currentSessionId);
    threadInfo = null;
    openChatContext = null;
    forgetChatCost();
    updateSessionBadge();
    chatMessages = [];
    renderChatMessages();
    closeSidebarOnPhone();
});

// "New topic" in the shared conversation: Dana forgets it so far, the messages stay.
btnChatNewTopic?.addEventListener("click", async () => {
    if (currentSessionId !== THREAD_ID) return;
    btnChatNewTopic.disabled = true;
    try {
        const res = await fetch(`/api/sessions/${THREAD_ID}/clear`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ device: "web" })
        });
        const data = await res.json().catch(() => ({}));
        if (res.status === 409) {
            pushChatNote("Dana is still answering. Try again when she is done.");
        } else if (res.ok) {
            applyThreadInfo(data);
            takeChatCost(data.cost, THREAD_ID);
            // An open approval or choice counts as declined: drop its buttons.
            chatMessages.forEach(m => { if (m.requiresApproval) m.requiresApproval = false; });
            chatMessages = chatMessages.filter(m => m.role !== "selection" && m.role !== "iteration");
        } else {
            pushChatNote("Couldn't start a new topic: " + (data.error || res.status));
        }
    } catch (e) {
        pushChatNote("Couldn't start a new topic: " + e.message);
    } finally {
        btnChatNewTopic.disabled = false;
        renderChatMessages();
    }
});

/** A small note in the chat (not stored). */
function pushChatNote(text) {
    chatMessages.push({ id: uid("note"), role: "assistant", content: text, isNote: true, timestamp: new Date().toISOString() });
    renderChatMessages();
}

// Toggle Realtime Model
chatModelBtn?.addEventListener("click", () => {
    if (selectedRealtimeModel === "gpt-realtime") {
        selectedRealtimeModel = "gpt-realtime-mini";
        chatModelLabel.textContent = "Mini";
    } else {
        selectedRealtimeModel = "gpt-realtime";
        chatModelLabel.textContent = "Realtime";
    }
});

// Image Attachment
chatImgBtn?.addEventListener("click", () => chatImgInput?.click());
chatImgInput?.addEventListener("change", (e) => {
    const file = e.target.files?.[0];
    if (file) {
        pendingImageFile = file;
        chatPreviewName.textContent = file.name;
        const reader = new FileReader();
        reader.onload = (re) => {
            chatPreviewImg.src = re.target.result;
            chatAttachedPreview.classList.remove("hidden");
        };
        reader.readAsDataURL(file);
    }
    updateComposer();
});
chatPreviewRemove?.addEventListener("click", () => {
    pendingImageFile = null;
    chatImgInput.value = "";
    chatAttachedPreview.classList.add("hidden");
    updateComposer();
});

// The composer's one filled action: the mic while it is empty, Send (Stop while Dana answers) once something
// is typed or attached. While listening the mic stays (it shows Stop).
const chatVoiceBtn = document.getElementById("btn-chat-voice");
function updateComposer() {
    if (!chatSendBtn || !chatVoiceBtn) return;
    const listening = isRecording || isCallActive;
    const showSend = !listening && (!!assistantStreamAbort || !!(chatTextInput?.value.trim()) || !!pendingImageFile);
    chatSendBtn.hidden = !showSend;
    chatVoiceBtn.hidden = showSend;
    chatInputWrapper?.classList.toggle("has-text", !!(chatTextInput?.value.trim()));
}
chatTextInput?.addEventListener("input", updateComposer);

// --- Model picker -------------------------------------------------------

const chatLlmSelect = document.getElementById("chat-llm-select");
let selectedLlm = null;
try { selectedLlm = localStorage.getItem("dana_chat_model"); } catch (e) {}

async function loadModelCatalog() {
    if (!chatLlmSelect) return;
    try {
        const res = await fetch("/api/assistant/models");
        if (!res.ok) return;
        const catalog = await res.json();
        const ids = catalog.models.map(m => m.id);
        if (!selectedLlm || !ids.includes(selectedLlm)) selectedLlm = catalog.default;
        chatLlmSelect.innerHTML = catalog.models.map(m =>
            `<option value="${escapeHtml(m.id)}" title="${escapeHtml(m.description || "")}">${escapeHtml(m.label)}</option>`
        ).join("");
        chatLlmSelect.value = selectedLlm;
        chatLlmSelect.classList.remove("hidden");
    } catch (e) {
        console.warn("Could not load the model catalog", e);
    }
}
chatLlmSelect?.addEventListener("change", () => {
    selectedLlm = chatLlmSelect.value;
    try { localStorage.setItem("dana_chat_model", selectedLlm); } catch (e) {}
});
loadModelCatalog();

// ══════════════════════════════════════════════════════════════════════
// SEND MESSAGE
// ══════════════════════════════════════════════════════════════════════
/** A message the server did not accept (the chat is busy with a run started elsewhere): out of the chat and back
 *  in the composer, before whatever was typed meanwhile. */
function takeBack(bubble, image) {
    chatMessages = chatMessages.filter(m => m !== bubble);
    chatTextInput.value = [bubble.content, chatTextInput.value].filter(Boolean).join("\n");
    const replaced = image && pendingImageFile;
    if (image && !replaced) {
        pendingImageFile = image;
        chatPreviewImg.src = bubble.imageUrl;
        chatAttachedPreview.classList.remove("hidden");
    }
    updateComposer();
    return replaced ? "It's back in the message box: attach its picture again, then send it once this is done."
        : "It's back in the message box: send it once this is done.";
}

async function sendChatMessage() {
    const text = chatTextInput.value.trim();
    if (!text && !pendingImageFile) return;

    chatTextInput.value = "";
    const imageToSend = pendingImageFile;
    pendingImageFile = null;
    if (chatAttachedPreview) chatAttachedPreview.classList.add("hidden");
    if (chatImgInput) chatImgInput.value = "";
    updateComposer();

    // Add user message to UI
    const bubble = {
        id: "msg_" + Date.now(),
        role: "user",
        content: text,
        imageUrl: imageToSend ? chatPreviewImg.src : null,
        timestamp: new Date().toISOString()
    };
    chatMessages.push(bubble);

    const ctx = newRunContext();
    ctx.onBusy = () => takeBack(bubble, imageToSend);
    startThinking(ctx, "Sending…");
    flushRender();

    if (imageToSend) {
        const fd = new FormData();
        fd.append("message", text);
        fd.append("image", imageToSend);
        const q = new URLSearchParams({ session_id: currentSessionId, device: "web", input: "typed", surface: "web" });
        if (selectedLlm) q.set("model", selectedLlm);
        await runAssistantStream(`/api/assistant/message_with_image?${q}`, { method: "POST", body: fd }, ctx);
    } else {
        await runAssistantStream("/api/assistant/message", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ message: text, session_id: currentSessionId, device: "web", input: "typed", surface: "web",
                                   model: selectedLlm || undefined })
        }, ctx);
    }
}

chatSendBtn?.addEventListener("click", () => {
    if (assistantStreamAbort) {
        stopCurrentAssistantRun();
        return;
    }
    sendChatMessage();
});
chatTextInput?.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        if (assistantStreamAbort) {
            // Words in the box are meant to be sent, not to stop a run (it may be one started on the phone).
            if (chatTextInput.value.trim() || pendingImageFile) showAppToast("Dana is still working. Send it once this is done.");
            else stopCurrentAssistantRun();
            return;
        }
        sendChatMessage();
    }
});

// How many messages of this session are on screen: only one past them rises in (styles.css .dn-new), so a
// streaming reply that changes its id (thinking → live → saved) rises once; a session's first draw and
// older pages added on top come in quietly.
let drawnCount = 0;
let drawnSession = null;
let drawQuietOnce = false;
function startDrawing() {
    const quiet = drawQuietOnce || drawnSession !== currentSessionId;
    drawnSession = currentSessionId;
    drawQuietOnce = false;
    const from = quiet ? Infinity : drawnCount;
    drawnCount = chatMessages.length;
    return from;
}

// Render Chat Messages
function renderChatMessages() {
    if (!chatMessagesEl) return;
    const newFrom = startDrawing();
    if (chatMessages.length === 0) {
        // One plain line and three things to start with, from what this Dana can do (app-cards-core.js).
        const starters = DanaCards.suggestions(panelHost.addonsOn || [], new Date().getHours(), openChatContext);
        const about = DanaCards.emptyLine(openChatContext);
        chatMessagesEl.innerHTML = `
                <div class="chat-empty">
                    ${about ? `<p class="chat-empty-line" dir="auto">${escapeHtml(about.about)}</p>
                    <p class="chat-empty-about" dir="auto">${escapeHtml(about.sub)}</p>` : '<p class="chat-empty-line">What can I do for you?</p>'}
                    <div class="chat-starters">${starters.map((s, i) =>
                        `<button type="button" class="btn-tonal chat-starter" data-starter="${i}" dir="auto">${escapeHtml(s.label)}</button>`).join("")}</div>
                </div>`;
        chatMessagesEl.querySelectorAll("[data-starter]").forEach(btn => btn.addEventListener("click", () => {
            const s = starters[Number(btn.dataset.starter)];
            if (!s) return;
            chatTextInput.value = s.text;
            updateComposer();
            if (s.fill) { chatTextInput.focus(); chatTextInput.setSelectionRange(s.text.length, s.text.length); }
            else sendChatMessage();
        }));
        return;
    }

    const stickToBottom = isNearBottom();
    chatMessagesEl.innerHTML = "";

    // The shared conversation: "Show earlier" and the line where Dana's memory starts.
    const shared = currentSessionId === THREAD_ID;
    const divider = shared ? threadDivider(chatMessages, threadInfo, Date.now() / 1000) : null;
    if (shared && threadInfo?.hasMore && threadInfo.before != null) {
        const more = document.createElement("button");
        more.className = "chip chat-load-earlier";
        more.textContent = "Show earlier messages";
        more.addEventListener("click", loadEarlierThreadMessages);
        chatMessagesEl.appendChild(more);
    }
    const memoryLine = (text, title) => {
        const line = document.createElement("div");
        line.className = "chat-memory-line";
        line.textContent = text;
        line.title = title;
        chatMessagesEl.appendChild(line);
    };

    chatMessages.forEach((msg, idx) => {
        if (divider && !divider.fresh && idx === divider.index) {
            memoryLine("Dana remembers from here", "Dana doesn't see the messages above. Pausing 20 minutes or tapping New topic starts fresh.");
        }
        const firstChild = chatMessagesEl.children.length;
        renderChatMessage(msg);
        if (idx >= newFrom) {
            for (let i = firstChild; i < chatMessagesEl.children.length; i++) chatMessagesEl.children[i].classList.add("dn-new");
        }
        if (divider && idx < divider.index) {
            for (let i = firstChild; i < chatMessagesEl.children.length; i++) chatMessagesEl.children[i].classList.add("chat-forgotten");
        }
    });
    if (divider && divider.fresh) {
        memoryLine("New topic — Dana starts fresh", "Dana doesn't see the messages above; your next message starts a new conversation.");
    }
    if (shared) scheduleMemoryLineRefresh();

    if (stickToBottom) chatMessagesEl.scrollTop = chatMessagesEl.scrollHeight;
    refreshIcons();
}

/** Append one message's element (bubble, tool card, selection or step-limit prompt). */
function renderChatMessage(msg) {
    if (msg.role === "tool" && msg.requiresApproval) {
        // The approval card, the same as Now's (docs/design.md, "Approval card"): the question, the exact words
        // on a raised surface, a filled yes and a text no.
        const view = DanaCards.approvalView({ card: msg.card, toolName: msg.toolName, args: msg.args, reason: msg.reason });
        const wrap = document.createElement("div");
        wrap.className = "chat-approval";
        wrap.innerHTML = DanaCards.approvalHtml(view, { id: "appr-" + String(msg.id).replace(/[^\w-]/g, "") });
        wrap.querySelector('[data-approve="yes"]')?.addEventListener("click", () => handleToolApproval(msg.id, true));
        wrap.querySelector('[data-approve="no"]')?.addEventListener("click", () => handleToolApproval(msg.id, false));
        chatMessagesEl.appendChild(wrap);
    } else if (msg.role === "tool") {
        // A step line: present tense while it runs, past when done, "Couldn't …" and why when it failed.
        // Steps in a row share one group.
        let group = chatMessagesEl.lastElementChild;
        if (!group || !group.classList.contains("chat-steps")) {
            group = document.createElement("div");
            group.className = "chat-steps";
            chatMessagesEl.appendChild(group);
        }
        const line = DanaCards.stepLine(msg);
        const icon = { running: "", done: "check", failed: "circle-alert", denied: "x", waiting: "hourglass" }[line.state];
        const row = document.createElement("div");
        row.className = `chat-step ${line.state}`;
        const details = !msg.isCollapsed && (msg.parameters || msg.response);
        // A running step that can be watched (the browser) offers Watch: its screen, with the step's tool and args.
        const watch = line.state === "running" ? DanaCards.watchScreen(msg.toolName) : null;
        row.innerHTML = `
                <span class="chat-step-icon" aria-hidden="true">${line.state === "running" ? `<span class="tool-spinner"></span>` : `<i data-lucide="${icon}"></i>`}</span>
                <div class="chat-step-text">
                    <span class="chat-step-line">${escapeHtml(line.text)}</span>
                    ${line.error ? `<span class="chat-step-error" dir="auto">${escapeHtml(line.error)}</span>` : ""}
                    ${line.state === "failed" ? `<span class="chat-step-acts"><button type="button" class="btn-text chat-step-retry">Retry</button></span>` : ""}
                    ${watch ? `<span class="chat-step-acts"><button type="button" class="btn-text chat-step-watch"><i data-lucide="eye" aria-hidden="true"></i>Watch</button></span>` : ""}
                    ${details ? `<div class="chat-step-details">
                        ${msg.parameters ? `<span class="chat-step-label">Asked with</span><pre class="chat-step-code" dir="auto">${escapeHtml(msg.parameters)}</pre>` : ""}
                        ${msg.response ? `<span class="chat-step-label">Answer</span><pre class="chat-step-code" dir="auto">${escapeHtml(msg.response)}</pre>` : ""}
                    </div>` : ""}
                </div>
                ${(msg.parameters || msg.response) && line.state !== "running"
                    ? `<button type="button" class="icon-btn chat-step-more" aria-expanded="${details ? "true" : "false"}" title="${details ? "Hide the details" : "Show the details"}" aria-label="${details ? "Hide the details" : "Show the details"}"><i data-lucide="chevron-down"></i></button>` : ""}`;
        row.querySelector(".chat-step-more")?.addEventListener("click", () => {
            msg.isCollapsed = !msg.isCollapsed;
            renderChatMessages();
        });
        row.querySelector(".chat-step-watch")?.addEventListener("click", () => {
            let args = null;
            try { args = msg.parameters ? JSON.parse(msg.parameters) : null; } catch (_) { args = null; }
            window.danaSwitchTab(watch, { tool: msg.toolName, args });
        });
        row.querySelector(".chat-step-retry")?.addEventListener("click", () => {
            if (assistantStreamAbort) return;
            chatTextInput.value = "Try again.";
            sendChatMessage();
        });
        group.appendChild(row);
    } else if (msg.role === "selection") {
        // Render SelectionCard
        const card = document.createElement("div");
        card.className = "selection-card";
        let selectedIdxs = [];

        card.innerHTML = `
                <div class="selection-prompt" dir="auto">${escapeHtml(msg.prompt)}</div>
                <div class="selection-options">
                    ${msg.options.map((opt, idx) => `
                        <div class="selection-option-row" data-idx="${idx}">
                            <input type="${msg.multiple ? "checkbox" : "radio"}" name="sel_${msg.id}" ${msg.multiple ? "" : "name='opt'"} style="accent-color:var(--accent);">
                            <span dir="auto">${escapeHtml(opt.label || opt)}</span>
                        </div>
                    `).join("")}
                </div>
                <button class="btn-primary btn-submit-selection">Choose</button>
            `;

        const optRows = card.querySelectorAll(".selection-option-row");
        optRows.forEach(row => {
            row.addEventListener("click", (e) => {
                const idx = parseInt(row.getAttribute("data-idx"));
                const inp = row.querySelector("input");
                if (msg.multiple) {
                    if (e.target !== inp) inp.checked = !inp.checked;  // the browser ticked the box itself already
                    row.classList.toggle("selected", inp.checked);
                    if (inp.checked) selectedIdxs.push(idx);
                    else selectedIdxs = selectedIdxs.filter(i => i !== idx);
                } else {
                    optRows.forEach(r => {
                        r.classList.remove("selected");
                        r.querySelector("input").checked = false;
                    });
                    inp.checked = true;
                    row.classList.add("selected");
                    selectedIdxs = [idx];
                }
            });
        });

        card.querySelector(".btn-submit-selection").addEventListener("click", () => {
            if (!selectedIdxs.length) return;
            msg.resolved = true;
            chatMessages = chatMessages.filter(m => m !== msg);
            sendSelectionChoice(msg, selectedIdxs.slice());
        });

        chatMessagesEl.appendChild(card);
    } else if (msg.role === "iteration") {
        // Iteration budget exhausted — offer more steps or stop here.
        const card = document.createElement("div");
        card.className = "selection-card iteration-card";
        card.innerHTML = `
                <div class="selection-prompt">This is taking a lot of steps</div>
                <div class="iteration-summary" dir="auto">${escapeHtml(msg.summary || "Dana reached her step limit before finishing.")}</div>
                <div class="chat-card-acts">
                    <button class="btn-primary btn-iter-extend" data-id="${msg.id}">Give it more steps</button>
                    <button class="btn-text btn-iter-stop" data-id="${msg.id}">Stop here</button>
                </div>
            `;
        card.querySelector(".btn-iter-extend")?.addEventListener("click", () => {
            msg.resolved = true;
            card.remove();
            startIterationDecision("extend_iterations");
        });
        card.querySelector(".btn-iter-stop")?.addEventListener("click", () => {
            msg.resolved = true;
            card.remove();
            startIterationDecision("decline_iterations");
        });
        chatMessagesEl.appendChild(card);
    } else {
        // Regular chat bubble
        const row = document.createElement("div");
        row.className = `chat-bubble-row ${msg.role === "user" ? "user" : "assistant"}`;
        const bubble = document.createElement("div");
        bubble.dataset.msgId = msg.id;
        fillBubble(bubble, msg);
        row.appendChild(bubble);
        const fromDevice = msg.role === "user" && msg.device && msg.device !== "web" && currentSessionId === THREAD_ID;
        if (fromDevice || (msg.role === "user" && msg.ignored)) {
            const wrap = document.createElement("div");
            wrap.style.cssText = "display:flex;flex-direction:column;align-items:flex-end;max-width:85%;";
            bubble.style.maxWidth = "100%";
            wrap.appendChild(bubble);
            if (fromDevice) {
                const tag = document.createElement("div");
                tag.className = "chat-device-tag";
                tag.textContent = "from " + msg.device;
                wrap.appendChild(tag);
            }
            if (msg.ignored) wrap.appendChild(ignoredLine(msg));
            row.appendChild(wrap);
        }
        chatMessagesEl.appendChild(row);
        if (msg.role !== "user" && msg.ui) {
            const ui = answerUiElement(msg.ui);
            if (ui) chatMessagesEl.appendChild(ui);
        }
        if (msg.role !== "user" && Array.isArray(msg.undos) && msg.undos.length) {
            for (const u of msg.undos) chatMessagesEl.appendChild(receiptRow(msg, u));
        }
    }
}

// ── Answers with UI (docs/answer-ui.md): charts, lists, tables, facts and buttons under a reply ──
// What is drawn comes from answer-ui-core.js (DanaAnswerUi); here: the charts at their measured width, their
// tooltips, and the taps.

/** Whether an answer's ask buttons wait: a run is going, or Dana waits for an approval, a choice or more steps. */
function answerUiBusy() {
    return !!assistantStreamAbort || chatMessages.some(m => (m.role === "tool" && m.requiresApproval)
        || ((m.role === "selection" || m.role === "iteration") && !m.resolved));
}

/** A reply's surface as an element (null when there is nothing this client can draw). */
function answerUiElement(ui) {
    const view = DanaAnswerUi.view(ui);
    if (!view) return null;
    const holder = document.createElement("div");
    holder.innerHTML = DanaAnswerUi.surfaceHtml(view, { busy: answerUiBusy() });
    const el = holder.firstElementChild;
    const blocks = new Map(view.blocks.map(b => [b.id, b]));
    el.querySelectorAll(".aui-plot").forEach(plot => drawAnswerChart(plot, blocks.get(plot.dataset.block)));
    el.querySelectorAll("[data-open]").forEach(row => row.addEventListener("click", () => openDanaPath(row.dataset.open)));
    el.querySelectorAll("[data-button]").forEach(btn => {
        const button = view.blocks.flatMap(b => b.buttons || []).find(x => x.id === btn.dataset.button);
        btn.addEventListener("click", () => button.kind === "ask" ? askFromAnswer(view, button) : openDanaPath(button.open));
    });
    return el;
}

/** An `open` path (a Dana path, the live activities' convention): the screen it names, an add-on's
 *  ("/screens/<addon>/<id>") too. Nothing is sent. */
async function openDanaPath(path) {
    const target = window.DanaLive?.openTarget(path);
    if (!target || target.type !== "screen") return;
    const opened = await openScreen(target.id, target.arg);
    if (!opened) showAppToast("That opens in the phone app");
}

/** An `ask` button: its label goes as the user's message, the same way as typing, with the tap's ids. A refusal
 *  (an open prompt, an answer no longer stored) takes the message back and says why. */
async function askFromAnswer(view, button) {
    if (answerUiBusy()) return;
    const said = { id: uid("msg"), role: "user", content: button.label, timestamp: new Date().toISOString() };
    chatMessages.push(said);
    const ctx = newRunContext();
    ctx.onRefused = (status, body) => {
        chatMessages = chatMessages.filter(m => m !== said);
        pushAssistantText(DanaAnswerUi.tapFailure(status, body), { isError: true });
    };
    ctx.onBusy = () => {
        chatMessages = chatMessages.filter(m => m !== said);
        return "Tap it again once this is done.";
    };
    startThinking(ctx, "Sending…");
    flushRender();
    const body = DanaAnswerUi.tapBody(view, button, { sessionId: currentSessionId, device: "web", surface: "web" });
    if (selectedLlm) body.model = selectedLlm;
    await runAssistantStream("/api/assistant/message", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body)
    }, ctx);
}

let labelCanvas = null;
/** A label's width in the page's font (the chart places its labels with it). */
function measureLabel(text, px, family) {
    labelCanvas = labelCanvas || document.createElement("canvas").getContext("2d");
    labelCanvas.font = `500 ${px}px ${family}`;
    return labelCanvas.measureText(String(text)).width;
}

/** Draw a chart into its plot at the plot's width (again whenever that changes), with a tooltip for the point
 *  under the pointer or, from the keyboard, the one picked with the arrow keys. */
function drawAnswerChart(plot, block) {
    if (!block) return;
    const tip = plot.querySelector(".aui-tip");
    let geom = null;
    let shown = -1;
    const show = (i) => {
        if (!geom || i < 0) return hide();
        shown = i;
        plot.querySelectorAll("[data-i]").forEach(m => m.classList.toggle("on", Number(m.dataset.i) === i));
        const p = block.points[i];
        const slot = geom.slots[i];
        tip.innerHTML = `<span class="aui-tip-label" dir="auto">${escapeHtml(p.label)}</span><span class="aui-tip-value" dir="auto">${escapeHtml(p.display)}</span>`;
        tip.hidden = false;
        const half = tip.offsetWidth / 2;
        tip.style.left = `${Math.min(geom.width - half, Math.max(half, slot.cx))}px`;
        tip.style.top = `${slot.cy}px`;
    };
    const hide = () => {
        shown = -1;
        tip.hidden = true;
        plot.querySelectorAll("[data-i].on").forEach(m => m.classList.remove("on"));
    };
    const draw = () => {
        const family = getComputedStyle(plot).fontFamily;
        geom = DanaAnswerUi.chartGeometry(block, { width: plot.clientWidth, height: plot.clientHeight,
                                                  measure: (t, px) => measureLabel(t, px, family) });
        plot.querySelector(".aui-svg")?.remove();
        plot.insertAdjacentHTML("afterbegin", DanaAnswerUi.chartSvg(geom));
        const legend = plot.parentElement.querySelector(".aui-legend");
        if (legend) legend.hidden = !!geom.reference?.label;
        if (shown >= 0) show(shown);
    };
    let drawnWidth = 0;
    const observer = new ResizeObserver(() => {
        if (!plot.isConnected) { observer.disconnect(); return; }   // the list was drawn again
        if (plot.clientWidth && plot.clientWidth !== drawnWidth) { drawnWidth = plot.clientWidth; draw(); }
    });
    observer.observe(plot);
    plot.addEventListener("pointermove", (e) => {
        if (geom) show(DanaAnswerUi.slotAt(geom, e.clientX - plot.getBoundingClientRect().left));
    });
    plot.addEventListener("pointerleave", () => { if (document.activeElement !== plot) hide(); });
    plot.addEventListener("focus", () => {
        const picked = block.points.findIndex(p => p.highlight);
        show(picked >= 0 ? picked : block.points.length - 1);
    });
    plot.addEventListener("blur", hide);
    plot.addEventListener("keydown", (e) => {
        const last = block.points.length - 1;
        const next = { ArrowRight: shown + 1, ArrowLeft: shown - 1, Home: 0, End: last }[e.key];
        if (next === undefined) { if (e.key === "Escape") hide(); return; }
        e.preventDefault();
        show(Math.min(last, Math.max(0, next)));
    });
}

/** A receipt under a reply: what changed, in words, and its Undo (POST /api/undo/{id}). */
function receiptRow(msg, u) {
    const row = document.createElement("div");
    row.className = "chat-receipt" + (u.state ? " " + u.state : "");
    const said = u.state === "undone" ? "Undone" : u.state === "late" ? "Too late to undo that" : "";
    row.innerHTML = `<span class="chat-receipt-icon" aria-hidden="true"><i data-lucide="${u.state === "undone" ? "undo-2" : "check"}"></i></span>`
        + `<span class="chat-receipt-text" dir="auto">${escapeHtml(DanaCards.receiptLabel(u))}${said ? ` · ${said}` : ""}</span>`
        + (u.state ? "" : `<button type="button" class="btn-text chat-receipt-undo">Undo</button>`);
    row.querySelector(".chat-receipt-undo")?.addEventListener("click", async (ev) => {
        ev.currentTarget.disabled = true;
        let ok = false;
        try {
            const r = await fetch(`/api/undo/${encodeURIComponent(u.id)}`, { method: "POST", credentials: "same-origin" });
            ok = r.ok;
        } catch (_) { /* offline: too late reads the same */ }
        u.state = ok ? "undone" : "late";
        showAppToast(ok ? "Undone" : "Too late to undo that");
        renderChatMessages();
    });
    return row;
}

/** Under a spoken message Dana ignored as not meant for her: why, and its one action, "Run it anyway". */
function ignoredLine(msg) {
    const line = document.createElement("div");
    line.className = "chat-ignored-line";
    const why = document.createElement("span");
    why.textContent = "Not run: it didn't sound meant for Dana";
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "chat-ignored-run";
    btn.textContent = "Run it anyway";
    btn.disabled = !!assistantStreamAbort;
    btn.addEventListener("click", () => runIgnoredMessage(msg));
    line.append(why, btn);
    return line;
}

/**
 * "Run it anyway": the shared thread answers its stored message (it moves to the end); an ordinary chat
 * sends the words again, confirmed, so the speech check is skipped.
 */
async function runIgnoredMessage(msg) {
    if (assistantStreamAbort) return;
    const before = chatMessages;
    chatMessages = chatMessages.filter(m => m !== msg);
    chatMessages.push({ id: "msg_" + Date.now(), role: "user", content: msg.content, input: "spoken",
                        device: msg.device || "", timestamp: new Date().toISOString() });
    const ctx = newRunContext();
    ctx.onBusy = () => {
        chatMessages = before.slice();
        return "Run it once this is done.";
    };
    startThinking(ctx, "Sending…");
    flushRender();
    const inThread = currentSessionId === THREAD_ID && typeof msg.seq === "number";
    const body = inThread
        ? { session_id: currentSessionId, seq: msg.seq, model: selectedLlm || undefined }
        : { session_id: currentSessionId, message: msg.content, device: "web", input: "spoken", surface: "web",
            confirmed: true, model: selectedLlm || undefined };
    await runAssistantStream(inThread ? "/api/assistant/run_anyway" : "/api/assistant/message", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body)
    }, ctx);
}

/** True when the user is reading the latest messages (not scrolled up). */
function isNearBottom() {
    if (!chatMessagesEl) return true;
    return chatMessagesEl.scrollHeight - chatMessagesEl.scrollTop - chatMessagesEl.clientHeight < 120;
}

function renderMarkdown(text) {
    if (window.marked && window.DOMPurify) {
        return `<div class="markdown-body">${DOMPurify.sanitize(marked.parse(text || ""))}</div>`;
    }
    return `<p>${escapeHtml(text || "")}</p>`;
}

/** (Re)build one chat bubble's contents from its message. */
function fillBubble(bubble, msg) {
    const role = msg.role === "user" ? "user" : "assistant";
    bubble.className = `chat-bubble ${role}${msg.streaming ? " streaming" : ""}${msg.isError ? " error" : ""}${msg.isNote ? " note" : ""}${msg.ignored ? " ignored" : ""}`;
    bubble.setAttribute("dir", "auto");

    if (msg.isThinking) {
        bubble.innerHTML = `
                <div class="typing-dots">
                    <span class="typing-dot"></span>
                    <span class="typing-dot"></span>
                    <span class="typing-dot"></span>
                </div>
                ${msg.thinkingLabel ? `<div class="thinking-label">${escapeHtml(msg.thinkingLabel)}</div>` : ""}
            `;
        return;
    }

    let html = "";
    if (msg.imageUrl) {
        html += `<img src="${msg.imageUrl}" style="max-width:100%;border-radius:4px;margin-bottom:8px;display:block;">`;
    }
    if (msg.reasoning) {
        html += `
                <details class="reasoning-block" ${msg.reasoningOpen ? "open" : ""}>
                    <summary>${msg.streaming && !msg.content ? "Thinking…" : "Thought process"}</summary>
                    <div class="reasoning-text">${renderMarkdown(msg.reasoning)}</div>
                </details>`;
    }
    if (msg.content) {
        html += renderMarkdown(msg.content);
    }
    if (role === "user" && !msg.streaming && String(msg.imageUrl || "").startsWith("/api/images/")) {
        html += `
                <div class="chat-bubble-actions">
                    <button class="chat-bubble-act-btn btn-keep" title="Keep the photo in a project"><i data-lucide="folder-plus"></i> Keep</button>
                </div>`;
    }
    if (msg.streaming) {
        html += `<span class="stream-caret" aria-hidden="true"></span>`;
    } else if (role === "assistant" && msg.content && !msg.isNote) {
        html += `
                <div class="chat-bubble-actions">
                    <button class="chat-bubble-act-btn btn-copy" title="Copy the text"><i data-lucide="copy"></i> Copy</button>
                    <button class="chat-bubble-act-btn btn-tts" title="Read aloud"><i data-lucide="volume-2"></i> Read aloud</button>
                </div>
            `;
    }
    bubble.innerHTML = html;

    bubble.querySelector(".reasoning-block")?.addEventListener("toggle", (e) => {
        msg.reasoningOpen = e.target.open;
    });
    bubble.querySelector(".btn-keep")?.addEventListener("click", (ev) => keepPhoto(ev.currentTarget, msg.imageUrl));
    bubble.querySelector(".btn-copy")?.addEventListener("click", () => {
        navigator.clipboard.writeText(msg.content);
    });
    bubble.querySelector(".btn-tts")?.addEventListener("click", () => {
        if ("speechSynthesis" in window) {
            window.speechSynthesis.cancel();
            const cleanText = msg.content.replace(/[*#`_\-]/g, "");
            const utter = new SpeechSynthesisUtterance(cleanText);
            // Hebrew / Arabic letters get a voice of their language; other text the browser's own.
            if (/[\u0590-\u05FF]/.test(cleanText)) utter.lang = "he-IL";
            else if (/[\u0600-\u06FF]/.test(cleanText)) utter.lang = "ar";
            window.speechSynthesis.speak(utter);
        }
    });
}

/** "Keep" on a photo the user sent: pick one of their active projects (the knowledge add-on) and
 *  keep it there as a new note (POST /api/knowledge/keep). */
async function keepPhoto(anchor, imageUrl) {
    let list = null;
    try {
        const r = await fetch("/api/projects", { cache: "no-store", credentials: "same-origin" });
        list = r.ok ? await r.json() : null;
    } catch (_) { /* offline */ }
    const active = (Array.isArray(list) ? list : []).filter((p) => p.status === "active" && p.access !== "read");
    if (!active.length) { showAppToast(list ? "No project to keep it in yet" : "Projects aren't available"); return; }
    const keep = async (p) => {
        try {
            const r = await fetch("/api/knowledge/keep", {
                method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ image: imageUrl, project_id: p.id }),
            });
            showAppToast(r.ok ? `Kept in ${p.title}` : "Couldn't keep the photo");
        } catch (_) { showAppToast("Couldn't keep the photo"); }
    };
    window.Dana.menu(anchor, active.slice(0, 12).map((p) => ({ label: `${p.icon || "📁"} ${p.title}`, onSelect: () => keep(p) })),
                     { label: "Keep the photo in" });
}

/** Update a single streaming bubble in place. Returns false if it isn't on screen. */
function patchBubble(id) {
    const msg = chatMessages.find(m => m.id === id);
    const bubble = chatMessagesEl?.querySelector(`[data-msg-id="${CSS.escape(id)}"]`);
    if (!msg || !bubble) return false;
    const stick = isNearBottom();
    fillBubble(bubble, msg);
    if (stick) chatMessagesEl.scrollTop = chatMessagesEl.scrollHeight;
    return true;
}

/**
 * Approve or deny a pending write tool, streaming whatever the agent does
 * next. Note the server expects `action`, not `approved`.
 */
async function handleToolApproval(toolId, approved) {
    const tc = chatMessages.find(m => m.id === toolId);
    if (tc) {
        tc.requiresApproval = false;
        tc.isRunning = approved;
        renderChatMessages();
    }

    const ctx = newRunContext();
    if (tc) ctx.toolCardIds.set(tc.toolCallId || tc.id, tc.id);
    startThinking(ctx, approved ? "Applying your change…" : "Cancelling…");
    flushRender();

    await runAssistantStream("/api/assistant/approve", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        // Only the card's yes calls this with approved, and it acts once the whole text shows (approvalHtml): `read`
        // says so (a connected app's request is refused without it: server/docs/connector.md).
        body: JSON.stringify({
            session_id: currentSessionId,
            device: "web",
            action: approved ? "approve" : "deny",
            ...(approved ? { read: true } : {})
        })
    }, ctx);
}

/** Extend or end an over-budget run. */
async function startIterationDecision(action) {
    const ctx = newRunContext();
    startThinking(ctx, action === "extend_iterations"
        ? "Continuing with more steps…"
        : "Wrapping up…");
    flushRender();

    await runAssistantStream("/api/assistant/approve", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: currentSessionId, device: "web", action })
    }, ctx);
}

/**
 * Answer a selection prompt: the server resumes the paused run with the
 * chosen option indices (an empty list cancels).
 */
async function sendSelectionChoice(card, indices) {
    const labels = indices.map(i => card.options[i]?.label || card.options[i]?.value || String(card.options[i]));
    if (labels.length) {
        chatMessages.push({ id: uid("msg"), role: "user", content: labels.join(", "), timestamp: new Date().toISOString() });
    }
    const ctx = newRunContext();
    startThinking(ctx, "Continuing…");
    flushRender();

    await runAssistantStream("/api/assistant/approve", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        // The card shows the whole prompt and every option: `read` says so (a connected app's pick needs it, as its
        // approve does: server/docs/connector.md, "Approve only on the card").
        body: JSON.stringify({ session_id: currentSessionId, device: "web", action: "select", selection: indices, read: true })
    }, ctx);
}

// ── Chats sidebar: the shared conversation pinned on top, then recent chats ──

const SIDEBAR_HIDDEN_KEY = "dana_chat_sidebar_hidden";
const isPhoneWidth = () => window.matchMedia("(max-width: 900px)").matches || document.body.classList.contains("chat-pane-on");

try {
    if (localStorage.getItem(SIDEBAR_HIDDEN_KEY) === "1") chatLayout?.classList.add("sidebar-hidden");
} catch (e) {}

btnChatHistory?.addEventListener("click", () => {
    if (!chatLayout) return;
    if (isPhoneWidth()) {
        chatLayout.classList.toggle("sidebar-open");
        if (chatLayout.classList.contains("sidebar-open")) refreshChatSidebar();
    } else {
        const hidden = chatLayout.classList.toggle("sidebar-hidden");
        try { localStorage.setItem(SIDEBAR_HIDDEN_KEY, hidden ? "1" : "0"); } catch (e) {}
        if (!hidden) refreshChatSidebar();
    }
});
document.getElementById("chat-sidebar-backdrop")?.addEventListener("click", closeSidebarOnPhone);
document.getElementById("chat-sidebar-shared")?.addEventListener("click", () => {
    loadSession(THREAD_ID);
    closeSidebarOnPhone();
});

function closeSidebarOnPhone() {
    chatLayout?.classList.remove("sidebar-open");
}

function markActiveSidebarItem() {
    document.querySelectorAll(".chat-sidebar-item").forEach(el => {
        el.classList.toggle("active", el.getAttribute("data-session-id") === currentSessionId);
    });
}

function relativeTime(value) {
    if (!value) return "";
    const d = new Date(String(value).includes("T") || String(value).endsWith("Z") ? value : String(value).replace(" ", "T") + "Z");
    if (isNaN(d)) return "";
    const mins = Math.round((Date.now() - d.getTime()) / 60000);
    if (mins < 1) return "just now";
    if (mins < 60) return `${mins} min ago`;
    if (mins < 24 * 60) return `${Math.round(mins / 60)} h ago`;
    return d.toLocaleDateString([], { day: "numeric", month: "short" });
}

/** How many chats the list loads at a time ("Show more" loads the next ones). */
const CHAT_LIST_PAGE = 30;
let chatListShown = CHAT_LIST_PAGE;
const SHARED_LINE = "Shared with your phone, watch and tablet";

/**
 * Reload the chat list: every conversation from any device (GET /api/conversations: the phone's, the
 * watch's, Telegram's, a watch rule's runs…), newest first, each with what it waits for and where it came
 * from (conversationRow, static/app-thread.js). The shared one is pinned above, so its row is skipped here;
 * its line turns warm when it needs you.
 */
async function refreshChatSidebar() {
    if (!chatSidebarList) return;
    try {
        const res = await fetch(`/api/conversations?limit=${chatListShown}`);
        if (!res.ok) throw new Error(res.status);
        const data = (await res.json()) || {};
        const all = data.conversations || [];
        const shared = all.find(c => c.thread);
        const sharedLine = document.querySelector("#chat-sidebar-shared .chat-sidebar-text span");
        if (sharedLine && shared) {
            const row = conversationRow(shared);
            sharedLine.textContent = row.warm ? row.line : SHARED_LINE;
            sharedLine.classList.toggle("warm", row.warm);
        }
        const list = all.filter(c => !c.thread);
        if (!list.length) {
            chatSidebarList.innerHTML = `<span class="chat-sidebar-empty">No other chats yet.</span>`;
            return;
        }
        chatSidebarList.innerHTML = list.map(c => {
            const row = conversationRow(c, relativeTime);
            return `
                <div class="chat-sidebar-item" data-session-id="${escapeHtml(row.id)}" data-title="${escapeHtml(row.title)}" tabindex="0" role="button">
                    <span class="chat-sidebar-lead" aria-hidden="true"><i data-lucide="${escapeHtml(row.icon)}"></i></span>
                    <div class="chat-sidebar-text">
                        <strong dir="auto">${escapeHtml(row.title)}</strong>
                        ${row.line ? `<span dir="auto"${row.warm ? ` class="warm"` : ""}>${escapeHtml(row.line)}</span>` : ""}
                        <span>${escapeHtml(row.meta)}</span>
                    </div>
                    <button class="icon-btn chat-sidebar-del" title="Delete this chat" aria-label="Delete this chat">
                        <i data-lucide="trash-2"></i>
                    </button>
                </div>`;
        }).join("") + (data.has_more ? `<button class="btn-text chat-sidebar-more" id="chat-sidebar-more">Show more</button>` : "");
        document.getElementById("chat-sidebar-more")?.addEventListener("click", () => {
            chatListShown += CHAT_LIST_PAGE;
            refreshChatSidebar();
        });
        chatSidebarList.querySelectorAll(".chat-sidebar-item").forEach(item => {
            const sid = item.getAttribute("data-session-id");
            item.addEventListener("click", () => { loadSession(sid); closeSidebarOnPhone(); });
            item.addEventListener("keydown", (e) => { if (e.key === "Enter") { loadSession(sid); closeSidebarOnPhone(); } });
            item.querySelector(".chat-sidebar-del")?.addEventListener("click", async (e) => {
                e.stopPropagation();
                if (!confirm("Delete this chat?")) return;
                const r = await fetch(`/api/sessions/${encodeURIComponent(sid)}`, { method: "DELETE" });
                if (r.ok && sid === currentSessionId) btnChatNewSession?.click();
                refreshChatSidebar();
            });
        });
        markActiveSidebarItem();
        const open = chatSidebarList.querySelector(".chat-sidebar-item.active");
        if (open && currentSessionId !== THREAD_ID) { openChatTitle = open.dataset.title || ""; updateSessionBadge(); }
        refreshIcons();
    } catch (e) {
        chatSidebarList.innerHTML = `<span class="chat-sidebar-empty">Couldn't load chats.</span>`;
    }
}

/** Stop rendering a stream into the view. The server keeps the run going; its result is stored either way. */
function detachChatStream() {
    if (assistantStreamAbort) {
        try { assistantStreamAbort.abort(); } catch (e) {}
        assistantStreamAbort = null;
    }
}

async function loadSession(sid) {
    detachChatStream();
    currentSessionId = sid;
    localStorage.setItem("dana_session_id", sid);
    threadInfo = null;
    openChatTitle = "";
    openChatContext = null;
    forgetChatCost();
    updateSessionBadge();
    chatMessages = [];
    renderChatMessages();

    try {
        const res = await fetch(`/api/sessions/${encodeURIComponent(sid)}`);
        const sessionData = res.ok ? await res.json() : null;
        if (sessionData && currentSessionId === sid) {  // another chat may have been opened while this one arrived
            applyThreadInfo(sessionData, { page: true });
            takeChatCost(sessionData.cost, sid);
            if (sessionData.title && sessionData.title !== "New Chat") { openChatTitle = sessionData.title; updateSessionBadge(); }
            openChatContext = sessionData.context || null;
            const msgs = sessionData.messages || sessionData.history;
            if (msgs && Array.isArray(msgs)) {
                chatMessages = mapServerMessages(msgs);
                // A waiting approval gets its card's words; the run's changes their receipts.
                const pending = sessionData.pending_approval;
                if (pending && pending.card) {
                    const tc = [...chatMessages].reverse().find(m => m.role === "tool" && m.requiresApproval);
                    if (tc) Object.assign(tc, { card: pending.card, reason: pending.approval_reason || null,
                                                args: pending.tool_args && typeof pending.tool_args === "object" ? pending.tool_args : null });
                }
                if (Array.isArray(sessionData.undos)) attachUndos(sessionData.undos);
                drawQuietOnce = true;   // the session's history comes in at once, not message by message
                renderChatMessages();
                if (chatMessagesEl) chatMessagesEl.scrollTop = chatMessagesEl.scrollHeight;
            }
            if (sessionData.active_run) {
                attachToActiveRun(sessionData.active_run);
            } else if (sessionData.status === "awaiting_selection" || sessionData.status === "iterations_exceeded") {
                const ctx = newRunContext();
                applyAssistantState(ctx, sessionData);
                renderChatMessages();
            }
        }
    } catch (e) {
        console.error(e);
    }
}

/** The shared conversation: prepend the next older page. */
async function loadEarlierThreadMessages() {
    if (currentSessionId !== THREAD_ID || !threadInfo?.before) return;
    const before = threadInfo.before;
    try {
        const res = await fetch(`/api/sessions/${THREAD_ID}?before=${encodeURIComponent(before)}&limit=60`);
        if (!res.ok) return;
        const data = await res.json();
        if (currentSessionId !== THREAD_ID) return;
        const older = mapServerMessages(data.messages);
        const known = new Set(chatMessages.map(m => m.id));
        const height = chatMessagesEl ? chatMessagesEl.scrollHeight : 0;
        chatMessages = older.filter(m => !known.has(m.id)).concat(chatMessages);
        threadInfo.hasMore = !!data.has_more;
        threadInfo.before = data.before ?? null;
        drawQuietOnce = true;
        renderChatMessages();
        // Keep the reader where they were.
        if (chatMessagesEl) chatMessagesEl.scrollTop += chatMessagesEl.scrollHeight - height;
    } catch (e) {
        console.error(e);
    }
}

// Re-draw the memory line when the quiet gap runs out.
let memoryLineTimer = null;
function scheduleMemoryLineRefresh() {
    clearTimeout(memoryLineTimer);
    const at = threadInfo?.expiresAt;
    if (at == null) return;
    const ms = at * 1000 - Date.now();
    if (ms > 0 && ms < 2 ** 31 - 1) memoryLineTimer = setTimeout(renderChatMessages, ms + 500);
}

// Restore the open chat on page load; reattaches if a reply is still running.
if (currentSessionId) loadSession(currentSessionId);
refreshChatSidebar();
updateComposer();

// The starters depend on what this Dana has: draw the empty conversation again once the add-ons are known.
window.addEventListener("load", () => panelHost.ready?.then(() => { if (!chatMessages.length) renderChatMessages(); }));
