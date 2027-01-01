/* The web app — voice (static/app.js says how the app's scripts fit together).
 *
 * The composer's mic (the one filled action while the field is empty: docs/design.md, "Ask bar"), voice
 * messages recorded from the microphone and sent as a run, and the realtime call mode over a WebSocket.
 */

// ══════════════════════════════════════════════════════════════════════
// THE MIC: idle a mic; listening (a voice message or a call) a stop square and a ring that breathes only then
// ══════════════════════════════════════════════════════════════════════

const sphereBtn = document.getElementById("btn-chat-voice");

/** The mic for the current state: listening shows Stop and its ring; nothing animates otherwise. */
function wakeSphere() {
    const listening = isRecording || isCallActive;
    if (!sphereBtn) return;
    sphereBtn.classList.toggle("listening", listening);
    const label = isCallActive ? "End the call" : isRecording ? "Stop and send" : "Talk to Dana";
    sphereBtn.title = label;
    sphereBtn.setAttribute("aria-label", label);
    sphereBtn.setAttribute("aria-pressed", String(listening));
    sphereBtn.innerHTML = `<i data-lucide="${listening ? "square" : "mic"}"></i>`;
    if (typeof refreshIcons === "function") refreshIcons();
    if (typeof updateComposer === "function") updateComposer();
}
wakeSphere();

// The mic: a voice message (or, in a call, hang up)
sphereBtn?.addEventListener("click", () => {
    if (isCallActive) {
        endRealtimeCall();
        return;
    }
    if (isRecording) {
        stopVoiceRecording();
    } else {
        startVoiceRecording();
    }
});

async function startVoiceRecording() {
    try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        isRecording = true; wakeSphere();
        chatInputWrapper?.classList.add("listening");
        chatTextInput.placeholder = "Listening…";
        recordedAudioChunks = [];

        mediaRecorder = new MediaRecorder(stream);
        mediaRecorder.ondataavailable = (e) => {
            if (e.data.size > 0) recordedAudioChunks.push(e.data);
        };
        mediaRecorder.onstop = async () => {
            const audioBlob = new Blob(recordedAudioChunks, { type: "audio/webm" });
            stream.getTracks().forEach(t => t.stop());
            await sendVoiceBlob(audioBlob);
        };
        mediaRecorder.start();
    } catch (e) {
        console.error("Mic access error:", e);
        showAppToast("Couldn't use the microphone. Allow it in the browser and try again.");
        isRecording = false; wakeSphere();
        chatInputWrapper?.classList.remove("listening");
        chatTextInput.placeholder = "Message Dana";
    }
}

function stopVoiceRecording() {
    if (mediaRecorder && mediaRecorder.state !== "inactive") {
        mediaRecorder.stop();
    }
    isRecording = false; wakeSphere();
    chatInputWrapper?.classList.remove("listening");
    chatTextInput.placeholder = "Message Dana";
}

async function sendVoiceBlob(blob) {
    const ctx = newRunContext();
    ctx.onBusy = () => "Say it again once this is done.";
    startThinking(ctx, "Transcribing…");
    flushRender();

    const fd = new FormData();
    fd.append("audio", blob, "voice.webm");
    await runAssistantStream(
        `/api/assistant/voice?${new URLSearchParams(Object.assign({ session_id: currentSessionId, device: "web", surface: "web" }, selectedLlm ? { model: selectedLlm } : {}))}`,
        { method: "POST", body: fd },
        ctx
    );
}

// Realtime Phone Call Mode
btnChatCall?.addEventListener("click", () => {
    if (isCallActive) {
        endRealtimeCall();
    } else {
        startRealtimeCall();
    }
});
btnCallHangup?.addEventListener("click", endRealtimeCall);

function startRealtimeCall() {
    isCallActive = true; wakeSphere();
    callStatus = "connecting";
    chatCallBanner.classList.remove("hidden");
    callBannerStatus.textContent = "Connecting to Realtime server...";
    callPulseOrb.style.background = "var(--connecting-amber)";
    btnChatCall.classList.add("destructive");
    btnChatCall.classList.remove("primary");
    chatCallIcon.setAttribute("data-lucide", "phone-off");
    refreshIcons();

    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const wsUrl = `${proto}//${window.location.host}/api/assistant/realtime?session_id=${encodeURIComponent(currentSessionId)}&model=${encodeURIComponent(selectedRealtimeModel)}`;

    try {
        realtimeWs = new WebSocket(wsUrl);
        realtimeWs.onopen = () => {
            callStatus = "listening";
            callBannerStatus.textContent = "Connected — Assistant is listening";
            callPulseOrb.style.background = "var(--listening-green)";
        };
        realtimeWs.onmessage = (e) => {
            try {
                const data = JSON.parse(e.data);
                if (data.type === "transcript") {
                    const transcriptEl = document.getElementById("call-live-transcript");
                    const textEl = document.getElementById("call-live-text");
                    if (transcriptEl && textEl) {
                        transcriptEl.classList.remove("hidden");
                        textEl.textContent = data.text;
                    }
                } else if (data.type === "status") {
                    callStatus = data.status || "listening";
                    callBannerStatus.textContent = data.message || callStatus;
                    if (callStatus === "speaking") callPulseOrb.style.background = "var(--accent)";
                    else if (callStatus === "tool_running") callPulseOrb.style.background = "var(--amber)";
                    else callPulseOrb.style.background = "var(--listening-green)";
                }
            } catch (err) {
                console.log("Realtime message:", e.data);
            }
        };
        realtimeWs.onerror = () => {
            callBannerStatus.textContent = "Realtime connection error";
            callPulseOrb.style.background = "var(--destructive)";
        };
        realtimeWs.onclose = () => {
            if (isCallActive) endRealtimeCall();
        };
    } catch (e) {
        console.error("WS connection error:", e);
        endRealtimeCall();
    }
}

function endRealtimeCall() {
    isCallActive = false; wakeSphere();
    callStatus = "idle";
    if (realtimeWs) {
        try { realtimeWs.close(); } catch (e) {}
        realtimeWs = null;
    }
    chatCallBanner.classList.add("hidden");
    btnChatCall.classList.remove("destructive");
    btnChatCall.classList.add("primary");
    chatCallIcon.setAttribute("data-lucide", "phone");
    refreshIcons();
}
