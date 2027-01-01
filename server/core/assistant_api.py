"""The assistant routes: a message (text, images, voice) starts a run and is
answered as SSE (core/sessions_api.py relays it), plus approvals, the model
picker and the chat's images (docs/agent-actions.md, the stream contract in
core/runs.py).

- ``GET /api/assistant/models`` — the model picker catalog for the caller's level
- ``POST /api/assistant/message``, ``POST /api/assistant/message_with_image`` (multipart),
  ``POST /api/assistant/voice`` (multipart) → SSE; a message with ``tap: {ui, button}`` is the
  label of an ``ask`` button of a reply's surface (docs/answer-ui.md, "Taps")
- ``GET /api/assistant/voice_stream`` (WebSocket), ``GET /api/assistant/realtime`` (WebSocket, core/realtime.py)
- ``POST /api/assistant/approve {session_id, action, selection?, device?, read?}`` → SSE (``cancel`` → JSON); an
  approve of a connected app's request: 403 ``card_only`` from the watch or the car, 409 ``read_first`` without
  ``read`` (the card says it showed the whole text)
- ``POST /api/assistant/run_anyway {session_id: "main", seq, model?}`` → SSE: a spoken message
  Dana ignored as not meant for her (core/speech.py), answered after all

Every message carries how it was said and where: ``input`` (``spoken`` | ``typed``; the voice
routes are always ``spoken``) and ``surface`` (app, overlay, call_card, widget, watch, tv, tablet,
web, desktop, raycast, telegram, car: core/thread.py ``SURFACES``), in the JSON body, the form or
the query string; both are stored on the thread message and file the run's usage
(docs/agent-actions.md, "Input and surface").
- ``GET /api/images/{filename}`` — an image saved for the caller
"""

import base64
import json
import logging
from typing import Any, Dict, List, Optional, Union

import aiohttp
from aiohttp import web

from core import answer_ui, device_screen, followup, live_transcript, llm, served_files, spoken_answer
from core.connector import scope as connector_scope
from core.auth import request_user, still_signed_in
from core.images import get_image_path, save_image
from core.models import catalog_payload, resolve_profile
from core.realtime import assistant_realtime_ws_api
from core.runs import Run, SessionBusyError, runs
from core.session import find_ui, get_pending, set_session_status
from core.session_runner import (
    cancel_agent_task,
    normalize_screen,
    PromptChanged,
    SessionGone,
    refuse_other,
    start_agent_task,
    start_ignored_message,
    start_resume_selection_task,
    start_resume_task,
)
from core.sessions_api import SSE_HEARTBEAT_SECONDS, build_state_payload, not_found, relay_run, session_of
from core.users import User
from core.voice import create_wav_header
from core.same_origin import json_body

logger = logging.getLogger(__name__)


def _gone_response(gone: Exception) -> web.Response:
    """409 ``session_gone``: the session's item was deleted (an addon's session: a job's); ``answered``: the
    answer is not for what waits now (:class:`core.session_runner.PromptChanged`)."""
    if isinstance(gone, PromptChanged):
        return web.json_response({"error": gone.code, "message": str(gone), "detail": str(gone)}, status=409)
    return web.json_response({"error": str(gone), "code": "session_gone"}, status=409)


def _busy_response(err: SessionBusyError) -> web.Response:
    """409 for a message sent while the session's previous run is still going."""
    return web.json_response({
        "error": "This chat is still working on the previous request.",
        "code": "session_busy",
        "active_run": err.run.info(),
    }, status=409)


def _requested_model_id(user: User, value: Optional[str]) -> str:
    """Resolve the client's model choice to a catalog id the user's access
    level may use (unknown, not allowed or empty → the level's default)."""
    return resolve_profile((value or "").strip() or None, user.level).id


# A multipart device_screen field is read up to this size (then ignored as invalid JSON).
DEVICE_SCREEN_FIELD_MAX_BYTES = 512 * 1024


def _requested_screen(data: Any = None, query: Any = None) -> Optional[Dict[str, str]]:
    """The item on the user's screen: ``screen: {kind, id}`` in a JSON body
    (or a JSON string in a form field), or ``screen_kind`` + ``screen_id`` in
    the query string. None when absent or invalid."""
    screen = (data or {}).get("screen") if isinstance(data, dict) else None
    if isinstance(screen, str):
        try:
            screen = json.loads(screen)
        except ValueError:
            screen = None
    if not screen and query is not None and query.get("screen_kind"):
        screen = {"kind": query.get("screen_kind"), "id": query.get("screen_id")}
    return normalize_screen(screen)


class _NothingRan(Exception):
    """A spoken yes or no that changes nothing (core/spoken_answer.py): ``left_open`` (a yes that may not approve; the
    approval still waits) or ``answered`` (that call was answered already). ``event``: what the client gets instead of
    a run."""

    def __init__(self, said: str, reason: str) -> None:
        super().__init__(reason)
        self.event = {"type": "ignored", "text": said, "message_seq": None, "reason": reason}


def _spoken_answer(user: User, session_id: str, said: str, data: Dict[str, Any], device: str) -> Optional[Run]:
    """The run of a spoken yes / no to the approval ``data["answering"]`` names (the car read it aloud just before:
    core/spoken_answer.py); None when it is an ordinary message.

    Raises:
        _NothingRan: a yes that may not approve this one, or an answer to one that no longer waits."""
    action = spoken_answer.answer(user, session_id, said, str(data.get("answering") or ""),
                                  tapped=data.get("confirmed") is True)
    if action is None:
        return None
    if action in (spoken_answer.LEFT_OPEN, spoken_answer.ANSWERED):
        raise _NothingRan(said, "left_open" if action == spoken_answer.LEFT_OPEN else "answered")
    return start_resume_task(user, session_id, action, device=device,
                             pre_events=[{"type": "transcription", "text": said}])


def _requested_device_screen(data: Any = None, query: Any = None) -> Optional[Dict[str, Any]]:
    """What is on the phone screen, shared with this message:
    ``device_screen: {app?, package?, title?, url?, text?}`` as an object in a
    JSON body / WebSocket frame, or its JSON string in a form field or the
    query string. Validated and capped by core/device_screen.py; None when
    absent or unusable (never fails the message)."""
    value = data.get("device_screen") if isinstance(data, dict) else None
    if value is None and query is not None:
        value = query.get("device_screen")
    return device_screen.normalize(value) if value is not None else None


async def _read_text_part(field: Any, limit: int) -> str:
    """A multipart text field, read up to ``limit`` bytes (the rest is
    drained and dropped; an over-long JSON then fails to parse and is ignored)."""
    buf = bytearray()
    while True:
        chunk = await field.read_chunk()
        if not chunk:
            break
        if len(buf) < limit:
            buf.extend(chunk[: limit - len(buf)])
    return buf.decode("utf-8", errors="replace").strip()


def _decode_data_uri_images(items, user: User) -> List[str]:
    """Images of a message: data URIs saved for ``user``, and ``/api/images/``
    URLs kept only when they are ``user``'s own."""
    images = []
    for img_data in items or []:
        if not isinstance(img_data, str):
            continue
        if img_data.startswith("data:"):
            header, b64 = img_data.split(",", 1)
            mime = header.split(";")[0].split(":")[1] if ":" in header else "image/jpeg"
            images.append(save_image(base64.b64decode(b64), mime, user))
        elif img_data.startswith("/api/images/") and get_image_path(img_data, user) is not None:
            images.append(img_data)
    return images


def _requested_tap(user: User, session_id: str, message: str, tap: Any) -> Union[Dict[str, Any], web.Response]:
    """``{ui, button, tainted}`` for a message sent from an ``ask`` button of a reply's surface
    (``tap: {ui, button}``): the surface is looked up in the user's session, the button must be
    an ``ask`` button whose label is ``message``, and no prompt may be open. Otherwise the error
    response: 404 ``ui_not_found`` (no such surface in the session, or it went to the archive),
    400 ``tap_mismatch`` (no such ask button, or another label), 409 ``prompt_open`` (an
    approval, choice or step-limit prompt waits)."""
    ui_id = tap.get("ui") if isinstance(tap, dict) else None
    ui = find_ui(user.id, session_id, ui_id) if isinstance(ui_id, str) else None
    if ui is None:
        return web.json_response({"error": "That answer is gone.", "code": "ui_not_found"}, status=404)
    button = answer_ui.ask_button(ui, tap.get("button"))
    if button is None or button.get("label") != message:
        return web.json_response({"error": "That button doesn't send this message.", "code": "tap_mismatch"},
                                 status=400)
    if get_pending(user.id, session_id) is not None:
        return web.json_response({"error": "Answer the open prompt first.", "code": "prompt_open"}, status=409)
    return {"ui": ui["id"], "button": button["id"], "tainted": bool(ui.get("tainted"))}


async def assistant_models_api(request: web.Request) -> web.Response:
    """GET /api/assistant/models — the model picker catalog and the default
    id: the profiles the caller's access level may use."""
    return web.json_response(catalog_payload(request_user(request).level))


async def assistant_message_api(request: web.Request) -> web.StreamResponse:
    """POST /api/assistant/message {session_id, message, model?, images?, device?, input?, surface?, confirmed?,
    screen?, device_screen?, tap?} → SSE

    ``session_id: "main"`` is the shared thread; ``device`` (phone|watch|tablet|tv|mac|desktop|web),
    ``input`` (spoken: transcribed on the device | typed) and ``surface`` are stored with the
    message there; a spoken message is checked to be meant for Dana first, unless
    ``confirmed: true`` (the user said to run it); ``answering: id``: it may be the spoken yes / no to that
    approval (core/spoken_answer.py); ``screen: {kind, id}`` is the item on screen
    (this turn only); ``device_screen: {app, package, title, url, text}`` is the
    phone screen the user shared with this message (this turn only, untrusted);
    ``tap: {ui, button}``: the message is the label of that ``ask`` button of a reply's
    surface (:func:`_requested_tap`: 404 ``ui_not_found``, 400 ``tap_mismatch``, 409
    ``prompt_open``; docs/answer-ui.md). See docs/agent-actions.md.
    """
    request_user(request)
    try:
        data = await json_body(request)
        message = (data.get("message") or "").strip()
        session_id = data.get("session_id") or "0"
        user = session_of(request, session_id)
        if user is None:
            return not_found()
        if not message:
            return web.json_response({"error": "Message is required"}, status=400)
        model_id = _requested_model_id(user, data.get("model"))
        tap = _requested_tap(user, session_id, message, data["tap"]) if data.get("tap") is not None else None
        if isinstance(tap, web.Response):
            return tap

        images = _decode_data_uri_images(data.get("images"), user)
        device = data.get("device") or ""
        try:
            run = _spoken_answer(user, session_id, message, data, device) or start_agent_task(
                                   user, session_id, message, is_voice=False,
                                   images=images or None, model_id=model_id,
                                   device=device, screen=_requested_screen(data),
                                   device_screen=_requested_device_screen(data),
                                   input=str(data.get("input") or ""), surface=str(data.get("surface") or ""),
                                   confirmed=data.get("confirmed") is True, tap=tap)
        except _NothingRan as nothing:
            return await relay_run(request, user, session_id, None, first=nothing.event)
        except SessionBusyError as busy:
            return _busy_response(busy)
        except SessionGone as gone:
            return _gone_response(gone)
        return await relay_run(request, user, session_id, run)
    except Exception as e:
        logger.error(f"API assistant message error: {e}", exc_info=True)
        return web.json_response({"error": str(e)}, status=500)


async def assistant_voice_api(request: web.Request) -> web.StreamResponse:
    """POST /api/assistant/voice?session_id=&model=&device=&surface=&screen_kind=&screen_id=&device_screen= (multipart) → SSE

    Multipart parts: ``audio`` (required), optional ``device_screen`` (JSON
    string, the shared phone screen; the query parameter of the same name
    works too, for short content only). A server that cannot transcribe answers
    503 ``{"error", "code": "no_transcription_model"}``.
    """
    session_id = request.query.get("session_id") or "0"
    user = session_of(request, session_id)
    if user is None:
        return not_found()
    try:
        reader = await request.multipart()
        mime_type = "audio/webm"
        audio_bytes = bytearray()
        got_audio = False
        form: Dict[str, Any] = {}
        while True:
            field = await reader.next()
            if field is None:
                break
            if not isinstance(field, aiohttp.BodyPartReader):
                continue
            if field.name == "audio" and not got_audio:
                got_audio = True
                mime_type = field.headers.get("Content-Type", "audio/webm")
                while True:
                    chunk = await field.read_chunk()
                    if not chunk:
                        break
                    audio_bytes.extend(chunk)
            elif field.name == "device_screen":
                form["device_screen"] = await _read_text_part(field, DEVICE_SCREEN_FIELD_MAX_BYTES)
            else:
                await field.release()
        if not got_audio:
            return web.json_response({"error": "Audio file field 'audio' is required"}, status=400)
        if not audio_bytes:
            return web.json_response({"error": "Received empty audio file"}, status=400)

        busy = runs.active(user.id, session_id)
        if busy is not None:
            return _busy_response(SessionBusyError(busy))

        logger.info(f"Transcribing audio upload with MIME type: {mime_type}...")
        try:
            transcript = await llm.transcribe(bytes(audio_bytes), mime_type, source="app")
        except llm.TranscriptionUnavailable as te:
            logger.warning(f"Web audio not transcribed: {te}")
            return web.json_response({"error": str(te), "code": te.code}, status=503)
        except Exception as te:
            logger.error(f"Failed to transcribe web audio: {te}", exc_info=True)
            return web.json_response({"error": f"Transcription failed: {str(te)}"}, status=500)

        logger.info(f"Transcribed web audio ({len(transcript)} characters, session {session_id})")
        if not transcript:
            return web.json_response({"error": "No speech detected", "code": "no_speech"}, status=422)

        try:
            run = start_agent_task(
                user, session_id, transcript, is_voice=True,
                model_id=_requested_model_id(user, request.query.get("model")),
                pre_events=[{"type": "transcription", "text": transcript}],
                device=request.query.get("device") or "",
                surface=request.query.get("surface") or "",
                screen=_requested_screen(query=request.query),
                device_screen=_requested_device_screen(form, query=request.query),
            )
        except SessionBusyError as busy:
            return _busy_response(busy)
        except SessionGone as gone:
            return _gone_response(gone)
        return await relay_run(request, user, session_id, run, transcription=transcript)
    except Exception as e:
        logger.error(f"API assistant voice error: {e}", exc_info=True)
        return web.json_response({"error": str(e)}, status=500)


# With the live words at hand, how long the more accurate transcription may take before they are used instead.
FINAL_TRANSCRIPT_SECONDS = 8.0


async def _utterance_text(wav: bytes, live: Optional[live_transcript.LiveTranscript]) -> str:
    """The text of a finished utterance: the whole recording transcribed again, which is more accurate than
    the ``live`` words shown meanwhile. Those stand in when that call fails, is slow or hears nothing.

    Raises:
        llm.TranscriptionUnavailable: no model can transcribe.
        Exception: the provider's error, with no live words either."""
    if live is None:
        return await llm.transcribe(wav, "audio/wav", source="app")
    live.end()
    try:
        said = await llm.transcribe(wav, "audio/wav", source="app", timeout=FINAL_TRANSCRIPT_SECONDS)
    except Exception as e:
        words = await live.text()
        if not words:
            raise
        logger.warning(f"Transcription failed ({type(e).__name__}); using the live words")
        return words
    # Silence for both: nothing to wait for.
    return said or (await live.text() if live.words else "")


async def assistant_voice_stream_api(request: web.Request) -> web.StreamResponse:
    """GET /api/assistant/voice_stream?session_id=&model=&device=&surface=&partial= (WebSocket)

    Client → server: binary 16-bit mono PCM frames, then a text
    ``{"event": "stop", "sample_rate": 16000, "screen"?: {kind, id},
    "device_screen"?: {app, package, title, url, text}, "confirmed"?: true, "answering"?: id}`` (all per
    utterance; ``confirmed``: the user pressed the button to say it, so no speech check; ``answering``: the
    approval read aloud just before it, core/spoken_answer.py).

    Server → client, while the user talks and only with ``partial=1`` (16 kHz audio):
    ``{"type": "transcription_partial", "text"}``, the whole sentence so far, each time it changes
    (none when the server has no live model: core/live_transcript.py); never after the ``stop``.

    Then JSON text frames with the same schema as the SSE
    stream — ``transcription``, then the run's events, then a closing
    ``{"type": "state", ...}``. ``{"type": "no_speech"}`` replaces all of that
    when nothing intelligible was said; ``{"type": "error", "code":
    "no_transcription_model", "message"}`` when the server cannot transcribe.
    The socket stays open for another utterance.
    """
    session_id = request.query.get("session_id", "0")
    user = session_of(request, session_id)
    if user is None:
        return not_found()

    # Server pings keep the client's read timeout satisfied while the run works.
    ws = web.WebSocketResponse(heartbeat=SSE_HEARTBEAT_SECONDS)
    await ws.prepare(request)

    audio_buffer = bytearray()
    partial = request.query.get("partial") == "1"
    live: Optional[live_transcript.LiveTranscript] = None
    model_id = _requested_model_id(user, request.query.get("model"))
    device = request.query.get("device") or ""
    surface = request.query.get("surface") or ""
    logger.info(f"WebSocket voice stream started for session {session_id}")

    async def show_words(text: str):
        if not ws.closed:
            await ws.send_json({"type": "transcription_partial", "text": text})

    async def send_state(transcription: Optional[str] = None):
        await ws.send_json({"type": "state", "state": build_state_payload(user, session_id, transcription)})

    try:
        async for msg in ws:
            if not still_signed_in(request):
                break
            if msg.type == aiohttp.WSMsgType.BINARY:
                if partial and not audio_buffer:
                    live = live_transcript.start(user, show_words)
                audio_buffer.extend(msg.data)
                if live is not None:
                    live.feed(msg.data)
                continue
            if msg.type == aiohttp.WSMsgType.ERROR:
                logger.error(f"WebSocket error: {ws.exception()}")
                continue
            if msg.type != aiohttp.WSMsgType.TEXT:
                continue

            try:
                data = json.loads(msg.data)
            except json.JSONDecodeError:
                logger.error("Invalid JSON received over WebSocket")
                continue
            if data.get("event") != "stop":
                continue

            logger.info(f"Received stop signal. Processing {len(audio_buffer)} bytes of audio.")
            if not audio_buffer:
                await ws.send_json({"type": "no_speech"})
                continue

            sample_rate = data.get("sample_rate", 16000)
            wav_data = create_wav_header(sample_rate, 16, 1, len(audio_buffer)) + audio_buffer
            audio_buffer.clear()
            spoken, live = live, None
            if spoken is not None:
                spoken.end()

            if runs.is_running(user.id, session_id):
                if spoken is not None:
                    await spoken.close()
                await ws.send_json({"type": "error", "code": "session_busy",
                                    "message": "This chat is still working on the previous request."})
                await send_state()
                continue

            try:
                transcript = await _utterance_text(bytes(wav_data), spoken)
            except llm.TranscriptionUnavailable as te:
                logger.warning(f"Voice stream not transcribed: {te}")
                await ws.send_json({"type": "error", "code": te.code, "message": str(te)})
                await send_state()
                continue
            except Exception as te:
                logger.error(f"Transcription failed: {te}", exc_info=True)
                await ws.send_json({"type": "error", "message": f"Transcription failed: {te}"})
                await send_state()
                continue

            logger.info(f"Stream transcribed ({len(transcript)} characters, session {session_id})")
            if not transcript:
                await ws.send_json({"type": "no_speech"})
                continue

            try:
                run = _spoken_answer(user, session_id, transcript, data, device) or start_agent_task(
                    user, session_id, transcript, is_voice=True, model_id=model_id,
                    pre_events=[{"type": "transcription", "text": transcript}],
                    confirmed=data.get("confirmed") is True,
                    device=device, surface=surface,
                    # Per utterance: the stop frame may name what is on screen now.
                    screen=_requested_screen(data, query=request.query),
                    # Per utterance, stop frame only: the phone screen shared with it.
                    device_screen=_requested_device_screen(data),
                )
            except _NothingRan as nothing:
                await ws.send_json(nothing.event)
                await send_state()
                continue
            except SessionBusyError:
                await ws.send_json({"type": "error", "code": "session_busy",
                                    "message": "This chat is still working on the previous request."})
                await send_state()
                continue
            except SessionGone as gone:
                await ws.send_json({"type": "error", "message": str(gone)})
                await send_state()
                continue

            seq = 0
            with run.attach():
                while not ws.closed:
                    events = await run.wait_for_events(seq, SSE_HEARTBEAT_SECONDS)
                    if not still_signed_in(request):
                        await ws.close()
                        break
                    if not events:
                        if run.finished:
                            break
                        continue
                    for event in events:
                        await ws.send_json(event, dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))
                    seq = events[-1]["seq"]
            if not ws.closed:
                await send_state(transcript)

    except Exception as e:
        logger.error(f"WebSocket voice stream exception: {e}", exc_info=True)
    finally:
        if live is not None:
            await live.close()
        logger.info(f"WebSocket voice stream closed for session {session_id}")

    return ws


async def assistant_approve_api(request: web.Request) -> web.StreamResponse:
    """POST /api/assistant/approve {session_id, action, selection?, device?, read?, tool_call_id?} → SSE

    ``action``: approve | deny | extend_iterations | decline_iterations | select
    | cancel (aliases: stop, interrupt — returns JSON, not a stream). ``tool_call_id``: what the user
    answered (the prompt's own id: a step limit has one too), optional for clients built before. 409 ``answered``
    when it no longer waits (answered elsewhere, or the card on the screen was an old one), or this action does not
    answer it.
    """
    request_user(request)
    try:
        data = await json_body(request)
        session_id = data.get("session_id") or "0"
        action = data.get("action")
        user = session_of(request, session_id)
        if user is None:
            return not_found()

        if action in ("cancel", "stop", "interrupt"):
            cancelled = cancel_agent_task(user, session_id)
            if cancelled:
                set_session_status(user.id, session_id, "idle")
            return web.json_response({"status": "cancelled" if cancelled else "idle", "session_id": session_id})

        if action not in ("approve", "deny", "extend_iterations", "decline_iterations", "select"):
            return web.json_response({"error": "Action must be 'approve', 'deny', 'extend_iterations', 'decline_iterations', 'select', 'cancel', 'stop', or 'interrupt'"}, status=400)

        answered = str(data.get("tool_call_id") or "")
        try:
            refuse_other(user, session_id, action, answered)
        except PromptChanged as changed:
            return _gone_response(changed)
        pending = get_pending(user.id, session_id)
        if pending is None:
            return web.json_response({"error": "No pending actions found or expired"}, status=400)

        device = data.get("device") or ""
        by_app = connector_scope.asking_app(session_id, pending) is not None
        # A connected app's run is never given more steps (it ends at the limit: core/agent.py); one asked before
        # that rule is refused, and can still be ended (decline_iterations).
        if action == "extend_iterations" and by_app:
            logger.warning(f"Refused more steps for a connected app's run ({session_id})")
            return web.json_response({"error": "not_offered", "message": followup.NO_MORE_STEPS}, status=403)
        # A connected app's request is approved, and its pick made, only on its card: never from the watch or the
        # car, which show only its start (docs/connector.md, "Approve only on the card").
        says_yes = followup.says_yes(action, data.get("selection"))
        if says_yes and by_app and str(device) in followup.NOT_THE_CARD:
            logger.warning(f"Refused an answer ({action}) to a connected app's request from the {device} ({session_id})")
            return web.json_response({"error": "card_only", "message": followup.CARD_ONLY}, status=403)
        # And only from a card that showed it whole: the web's and the app's cards say so (``read``); an app built
        # before that could approve from another of its screens.
        if says_yes and by_app and data.get("read") is not True:
            logger.warning(f"Refused an answer ({action}) to a connected app's request without read ({session_id})")
            return web.json_response({"error": "read_first", "message": followup.READ_FIRST,
                                      "detail": followup.READ_FIRST}, status=409)
        try:
            if action == "select":
                selection = data.get("selection") or []
                if not isinstance(selection, list):
                    return web.json_response({"error": "Selection must be a list of option indices"}, status=400)
                run = start_resume_selection_task(user, session_id, selection, device=device, call_id=answered)
            else:
                run = start_resume_task(user, session_id, action, device=device, call_id=answered)
        except SessionBusyError as busy:
            return _busy_response(busy)
        except SessionGone as gone:
            return _gone_response(gone)

        return await relay_run(request, user, session_id, run)
    except Exception as e:
        logger.error(f"API assistant approve error: {e}", exc_info=True)
        return web.json_response({"error": str(e)}, status=500)


async def assistant_run_anyway_api(request: web.Request) -> web.StreamResponse:
    """POST /api/assistant/run_anyway {session_id: "main", seq, model?} → SSE

    Answer the thread's spoken message ``seq`` that Dana ignored as not meant for her
    (``ignored: true`` on it; the run's ``ignored`` event names it as ``message_seq``): it moves to the end
    of the thread and runs like any message, without the speech check. 404 when the caller has no
    such ignored message, 409 ``session_busy`` while a run is going.
    """
    request_user(request)
    try:
        data = await json_body(request)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        return web.json_response({"error": "A JSON body {session_id, seq} is required"}, status=400)
    session_id = data.get("session_id") or "main"
    user = session_of(request, session_id)
    seq = data.get("seq")
    if user is None or not isinstance(seq, int) or isinstance(seq, bool):
        return not_found()
    try:
        run = start_ignored_message(user, session_id, seq, _requested_model_id(user, data.get("model")))
    except SessionBusyError as busy:
        return _busy_response(busy)
    except SessionGone as gone:
        return _gone_response(gone)
    if run is None:
        return not_found()
    return await relay_run(request, user, session_id, run)


async def serve_image_api(request: web.Request) -> web.Response:
    """GET /api/images/{filename} — an image saved for the caller (else 404)."""
    path = get_image_path(request.match_info.get("filename", ""), request_user(request))
    if not path:
        return web.Response(status=404)
    ext = path.suffix.lower()
    content_type = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
                    ".webp": "image/webp", ".gif": "image/gif"}.get(ext, "application/octet-stream")
    # NOTE: web.FileResponse takes no content_type kwarg (TypeError on aiohttp 3.13+)
    return web.FileResponse(path, headers=served_files.headers(content_type))


async def assistant_message_with_image_api(request: web.Request) -> web.StreamResponse:
    """POST /api/assistant/message_with_image?session_id=&model=&device=&screen_kind=&screen_id= (multipart) → SSE

    Form fields: ``message``, ``image`` (repeatable), optional ``device``, ``input``, ``surface``,
    ``screen`` (JSON ``{kind, id}``),
    optional ``device_screen`` (JSON ``{app, package, title, url, text}``: the phone screen
    the user shared with this message; the screenshot goes in ``image``).
    """
    session_id = request.query.get("session_id") or "0"
    user = session_of(request, session_id)
    if user is None:
        return not_found()
    try:
        reader = await request.multipart()
        message = ""
        images = []
        form: Dict[str, Any] = {}

        while True:
            field = await reader.next()
            if field is None:
                break
            if field.name == "message":
                message = (await field.read()).decode().strip()
            elif field.name in ("screen", "device", "input", "surface"):
                form[field.name] = (await field.read()).decode().strip()
            elif field.name == "device_screen":
                form[field.name] = await _read_text_part(field, DEVICE_SCREEN_FIELD_MAX_BYTES)
            elif field.name == "image":
                mime_type = field.headers.get("Content-Type", "image/jpeg")
                image_bytes = bytearray()
                while True:
                    chunk = await field.read_chunk()
                    if not chunk:
                        break
                    image_bytes.extend(chunk)
                if image_bytes:
                    images.append(save_image(bytes(image_bytes), mime_type, user))

        if not message:
            message = "Please analyze this image."

        try:
            run = start_agent_task(user, session_id, message, is_voice=False, images=images or None,
                                   model_id=_requested_model_id(user, request.query.get("model")),
                                   device=form.get("device") or request.query.get("device") or "",
                                   input=form.get("input") or request.query.get("input") or "",
                                   surface=form.get("surface") or request.query.get("surface") or "",
                                   screen=_requested_screen(form, query=request.query),
                                   device_screen=_requested_device_screen(form))
        except SessionBusyError as busy:
            return _busy_response(busy)
        except SessionGone as gone:
            return _gone_response(gone)
        return await relay_run(request, user, session_id, run)
    except Exception as e:
        logger.error(f"API assistant message with image error: {e}", exc_info=True)
        return web.json_response({"error": str(e)}, status=500)


def setup(app: web.Application) -> None:
    """Register the assistant and image routes."""
    app.router.add_get("/api/assistant/models", assistant_models_api)
    app.router.add_post("/api/assistant/message", assistant_message_api)
    app.router.add_post("/api/assistant/message_with_image", assistant_message_with_image_api)
    app.router.add_post("/api/assistant/voice", assistant_voice_api)
    app.router.add_get("/api/assistant/voice_stream", assistant_voice_stream_api)
    app.router.add_get("/api/assistant/realtime", assistant_realtime_ws_api)
    app.router.add_post("/api/assistant/approve", assistant_approve_api)
    app.router.add_post("/api/assistant/run_anyway", assistant_run_anyway_api)
    app.router.add_get("/api/images/{filename}", serve_image_api)
