"""OpenAI Realtime API WebSocket relay handler.

Bridges continuous bidirectional audio and tool execution between
the client (Android app) and OpenAI's Realtime WebSocket API.

A relay session belongs to the request's user: tools run with that user
current (the auth middleware binds them; the relay's tasks copy the context),
usage is recorded for them, and the transcript is saved to their session.

**The gate** (docs/agent-actions.md, "Realtime voice"): a voice call is a turn of Dana's own agent like any
other. Before a tool runs, :class:`Call` decides with the same rule as the chat
(``registry.needs_confirmation``), on the trust of what the voice model has read in this call (``trust.read``
over its instructions, the user's transcripts and every tool result): a call that would ask is **not run**;
the voice model is told so in a sentence it can say ("that needs your approval in the app"), and once the
call ends the user's own words of every such request (up to :data:`MAX_HANDOFFS`, in the order asked) go to
the chat of the same session as one message (``start_agent_task``, as the car and the watch hand a request
to the phone), where Dana asks for each with its own approval card and the follow-up push. A request past
the bound is not handed, and the voice model says so ("ask again in the chat"). ``confirm`` tools never run
from voice without that card; a message's send is offered in voice in every add-on for this (Gmail's,
Telegram's, WhatsApp's: ``@addon.tool(realtime=True)`` where the add-on is chat only). What Dana writes in a call that
read others' or an app's words is theirs (``authorship.turn``), and the spoken replies kept in the history
are framed the same way.
"""

import asyncio
import base64
import json
import logging
import os
import urllib.parse
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import aiohttp
from aiohttp import web

from core import action_log, authorship, clock, session_runner, trust
from core.text import untrusted
from core.session import append_history, owned_by_someone_else
from core import usage
from core.agent import limit_tool_output, system_prompt
from core.auth import request_user, still_signed_in
from core.users import User
from core.addons import registry
from core.connector import scope as connector_scope

logger = logging.getLogger(__name__)


# GA defaults per https://developers.openai.com/api/docs/guides/realtime
DEFAULT_REALTIME_MODEL = "gpt-realtime"

# What the voice model reads instead of a result when a call would ask (it is not run).
NEEDS_APPROVAL = ("Not done: this needs the user's approval in the Dana app, and a voice call cannot show it. Tell "
                  "them in one short sentence that it needs their approval in the app{handed}.")
HANDED = ", where Dana will ask them once the call ends"
NOT_HANDED = ", and that they should ask for it again in the chat"
# The most requests one call hands to the chat for approval (the rest: the user asks again in the chat). They go
# as one message, in the order asked: two messages would not do, as a new message declines an open card.
MAX_HANDOFFS = 5


@dataclass
class Handoff:
    """A refused request: the user's own words of it ("" while their text has not come), whether the call had read
    others' words, and the spoken turn it is waiting for the text of."""
    words: str
    others: bool
    item: str = ""


class Call:
    """What one voice call has read, and the gate every tool call passes (module docstring)."""

    def __init__(self, user: User, instructions: str) -> None:
        self.user = user
        self.heard: List[Dict[str, Any]] = [{"role": "system", "content": instructions}]
        self.handoffs: List[Handoff] = []
        self._spoken = ""  # the last spoken turn ("" after a typed one), and the text of each that has come
        self._texts: Dict[str, str] = {}

    def spoke(self, item: str) -> None:
        """The user ended a spoken turn. The voice model answers the audio at once; its text is made apart and may
        come only after the call it led to."""
        self._spoken = item

    def heard_user(self, text: str, item: Optional[str] = None) -> None:
        """What the user typed (``item`` None), or the text of the spoken turn ``item`` ("" when none could be made)."""
        if item is None:
            self._spoken = ""
        else:
            item = item or self._spoken  # a server that does not say which turn: the last one
            self._texts[item] = text
            for waiting in [h for h in self.handoffs if h.item == item and not h.words]:
                if any(h.words == text for h in self.handoffs):
                    self.handoffs.remove(waiting)  # the same words are handed already
                else:
                    waiting.words = text
        if text:
            self.heard.append({"role": "user", "content": text})

    def heard_tool(self, name: str, output: str) -> None:
        self.heard.append({"role": "tool", "name": name, "content": output})

    def reading(self) -> trust.Reading:
        return trust.read(self.heard, self.user.id)

    def asks(self, name: str, args: Dict[str, Any]) -> bool:
        """The chat would ask before this call in a turn that read what this call read (the same rule)."""
        found = self.reading()
        return registry.needs_confirmation(name, args or {}, untrusted=found.untrusted, wary=found.others_before)

    def refuse(self) -> str:
        """The voice model's result for a call that would ask; the user's last words are handed to the chat (once their
        text comes, when it has not yet: never the words of the request before)."""
        found = self.reading()
        item = self._spoken if self._spoken and self._spoken not in self._texts else ""
        words = "" if item else self._texts[self._spoken] if self._spoken else next(
            (m["content"] for m in reversed(self.heard) if m.get("role") == "user"), "")

        def same(h: Handoff) -> bool:
            return h.item == item if item else h.words == words
        if (words or item) and len(self.handoffs) < MAX_HANDOFFS and not any(same(h) for h in self.handoffs):
            self.handoffs.append(Handoff(words, found.untrusted or found.others_before, item))
        # Handed: this request's words are among those the chat gets (a second call of the same request too).
        handed = bool(words or item) and any(same(h) for h in self.handoffs)
        return json.dumps({"status": "needs_approval", "done": False,
                           "message": NEEDS_APPROVAL.format(handed=HANDED if handed else NOT_HANDED)})

    def handed_message(self) -> Tuple[str, bool]:
        """What goes to the chat once the call ends: the words of every handed request, one per line in the
        order asked, and whether any was asked in a call that read others' or an app's words ("" when none)."""
        known = [h for h in self.handoffs if h.words]  # the text of one may never have come
        return "\n".join(h.words for h in known), any(h.others for h in known)

    def replies_for_history(self, replies: List[str]) -> List[str]:
        """Dana's spoken replies as the history keeps them: framed as an app's words when the call read a
        connected app's words (authorship), as others' when it read others' words, else as they are."""
        found = self.reading()
        if found.app:
            apps_read = authorship._Turn(self.heard, True).apps_read()
            app_id = apps_read[0] if apps_read else authorship.UNKNOWN_APP
            return [authorship.frame_as(app_id, "Dana's spoken reply in a voice call that read it", r) for r in replies]
        if found.untrusted or found.others_before:
            return [untrusted("Dana's spoken reply in a voice call that read text other people wrote", r)
                    for r in replies]
        return replies


def build_realtime_session_instructions(user: User) -> str:
    """The instructions of a realtime voice call for ``user``: the agent's system prompt for them
    (core/agent.py ``system_prompt``: instructions, addon sections, the date and time), then voice
    guidelines."""
    system_instruction = session_runner.agent().instructions_for(user)

    voice_guidelines = (
        "\n\n--- Realtime Voice Guidelines ---\n"
        "You are in a live, continuous voice call with the user. "
        "Keep responses extremely concise, direct, and natural. "
        "Get straight to the point: when asked to do something, execute it and confirm briefly (e.g. 'Done.', 'Opened.'). "
        "Do NOT use conversational filler, preamble, or unprompted follow-up offers. "
        "Do NOT use markdown syntax (such as asterisks, bullet points, headers, or brackets) "
        "because your response is synthesized directly into speech."
    )

    return system_prompt(user, system_instruction) + voice_guidelines


def build_session_update_payload(user: User, instructions: str, voice: str = "alloy") -> Dict[str, Any]:
    """Construct the session.update payload for the OpenAI Realtime GA API.

    See https://developers.openai.com/api/docs/guides/realtime-conversations
    and https://developers.openai.com/api/docs/guides/realtime-vad

    ``tools``: the realtime tool list of ``user``.
    """
    tools = registry.realtime_tool_schemas(user)

    return {
        "type": "session.update",
        "session": {
            "type": "realtime",
            "output_modalities": ["audio"],
            "instructions": instructions,
            "audio": {
                "input": {
                    "format": {"type": "audio/pcm", "rate": 24000},
                    "transcription": {
                        "model": "whisper-1"
                    },
                    "turn_detection": {
                        "type": "server_vad",
                        "threshold": 0.5,
                        "prefix_padding_ms": 300,
                        "silence_duration_ms": 500,
                        "create_response": True,
                        "interrupt_response": True
                    }
                },
                "output": {
                    "format": {"type": "audio/pcm", "rate": 24000},
                    "voice": voice
                }
            },
            "tools": tools,
            "tool_choice": "auto"
        }
    }


async def assistant_realtime_ws_api(request: web.Request) -> web.WebSocketResponse:
    """GET /api/assistant/realtime

    Multiplexed bidirectional WebSocket endpoint connecting client to OpenAI Realtime GA API.
    Query parameters:
      - model: Target GA model ('gpt-realtime' [default] or 'gpt-realtime-mini').
      - session_id: Client session UUID
      - voice: Spoken voice (default 'alloy')
    """
    user = request_user(request)
    model = request.query.get("model", DEFAULT_REALTIME_MODEL) or DEFAULT_REALTIME_MODEL
    session_id = request.query.get("session_id", "default")
    voice = request.query.get("voice", "alloy")
    if owned_by_someone_else(user.id, session_id):
        return web.json_response({"error": "Session not found"}, status=404)
    if connector_scope.app_of_run(user, session_id) is not None:
        # Work done for a connected app runs under that app's policy; realtime voice calls tools on its own
        # and would add transcripts the app's next ask reads (docs/connector.md).
        return web.json_response({"error": "Voice is not available in a connected app's chat."}, status=409)

    client_ws = web.WebSocketResponse()
    await client_ws.prepare(request)

    logger.info(f"Realtime WebSocket connected: model={model}, session_id={session_id}")

    # Resolve upstream OpenAI Realtime endpoint and credentials
    openai_url = os.getenv("OPENAI_REALTIME_URL", "wss://api.openai.com/v1/realtime")
    parsed = urllib.parse.urlparse(openai_url)
    query_dict = urllib.parse.parse_qs(parsed.query)
    if "model" not in query_dict:
        sep = "&" if parsed.query else "?"
        upstream_url = f"{openai_url}{sep}model={model}"
    else:
        upstream_url = openai_url

    openai_api_key = os.getenv("OPENAI_API_KEY", "")
    if not openai_api_key and "OPENAI_REALTIME_URL" in os.environ:
        openai_api_key = "mock-key"

    if not openai_api_key:
        logger.error("OPENAI_API_KEY environment variable is not configured.")
        await client_ws.send_json({
            "type": "error",
            "message": "OPENAI_API_KEY is not configured on the server."
        })
        await client_ws.close()
        return client_ws

    headers = {
        "Authorization": f"Bearer {openai_api_key}",
    }

    pending_tool_calls: Dict[str, str] = {}
    call: Call = Call(user, "")
    user_transcripts: List[str] = []
    assistant_transcripts: List[str] = []

    try:
        async with aiohttp.ClientSession() as session:
            async with session.ws_connect(upstream_url, headers=headers) as openai_ws:
                logger.info(f"Connected upstream to OpenAI Realtime API at {upstream_url}")

                # Send GA session.update with nested audio config, VAD, and voice instructions
                instructions = build_realtime_session_instructions(user)
                call = Call(user, instructions)
                session_update = build_session_update_payload(user, instructions, voice=voice)
                await openai_ws.send_json(session_update)

                async def client_to_openai():
                    """Relay client audio and control frames to OpenAI."""
                    try:
                        async for msg in client_ws:
                            if not still_signed_in(request):
                                break
                            if msg.type == aiohttp.WSMsgType.BINARY:
                                b64_audio = base64.b64encode(msg.data).decode("ascii")
                                await openai_ws.send_json({
                                    "type": "input_audio_buffer.append",
                                    "audio": b64_audio
                                })
                            elif msg.type == aiohttp.WSMsgType.TEXT:
                                try:
                                    data = json.loads(msg.data)
                                    event_type = data.get("type")
                                    if event_type == "hangup":
                                        logger.info(f"Client requested hangup for session {session_id}")
                                        break
                                    elif event_type == "text_input":
                                        text = data.get("text", "")
                                        call.heard_user(text)
                                        await openai_ws.send_json({
                                            "type": "conversation.item.create",
                                            "item": {
                                                "type": "message",
                                                "role": "user",
                                                "content": [{"type": "input_text", "text": text}]
                                            }
                                        })
                                        await openai_ws.send_json({"type": "response.create"})
                                    else:
                                        await openai_ws.send_str(msg.data)
                                except json.JSONDecodeError:
                                    logger.warning(f"Invalid JSON received from client: {msg.data}")
                            elif msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSING, aiohttp.WSMsgType.CLOSED):
                                break
                            elif msg.type == aiohttp.WSMsgType.ERROR:
                                logger.error(f"Client WebSocket error: {client_ws.exception()}")
                                break
                    except (ConnectionResetError, asyncio.CancelledError):
                        pass
                    except Exception as e:
                        logger.error(f"Error in client_to_openai relay: {e}", exc_info=True)

                async def openai_to_client():
                    """Relay OpenAI audio deltas, transcripts, and handle tool execution."""
                    try:
                        async for msg in openai_ws:
                            if not still_signed_in(request):
                                break
                            if msg.type == aiohttp.WSMsgType.TEXT:
                                try:
                                    event = json.loads(msg.data)
                                    event_type = event.get("type", "")

                                    if event_type == "response.output_audio.delta":
                                        delta_b64 = event.get("delta", "")
                                        if delta_b64:
                                            pcm_bytes = base64.b64decode(delta_b64)
                                            await client_ws.send_bytes(pcm_bytes)

                                    elif event_type in (
                                        "response.output_audio_transcript.delta",
                                        "response.output_text.delta",
                                    ):
                                        delta = event.get("delta", event.get("text", ""))
                                        await client_ws.send_json({
                                            "type": "transcript_delta",
                                            "delta": delta
                                        })

                                    elif event_type in (
                                        "response.output_audio_transcript.done",
                                        "response.output_text.done",
                                    ):
                                        transcript = event.get("transcript", event.get("text", ""))
                                        await client_ws.send_json({
                                            "type": "transcript_done",
                                            "transcript": transcript,
                                            "text": transcript
                                        })
                                        if transcript:
                                            assistant_transcripts.append(transcript)

                                    elif event_type == "response.done":
                                        # Billing: one usage record per model response (core/usage.py).
                                        usage.record_realtime(model, (event.get("response") or {}).get("usage") or {},
                                                              session_id=session_id)

                                    elif event_type == "conversation.item.input_audio_transcription.completed":
                                        usage.record_realtime(model, event.get("usage") or {}, session_id=session_id,
                                                              transcription=True)
                                        transcript = event.get("transcript", "")
                                        await client_ws.send_json({
                                            "type": "user_transcript_done",
                                            "transcript": transcript,
                                            "text": transcript
                                        })
                                        call.heard_user(transcript, str(event.get("item_id") or ""))
                                        if transcript:
                                            user_transcripts.append(transcript)

                                    elif event_type == "conversation.item.input_audio_transcription.failed":
                                        call.heard_user("", str(event.get("item_id") or ""))

                                    elif event_type == "input_audio_buffer.committed":
                                        call.spoke(str(event.get("item_id") or ""))

                                    elif event_type == "input_audio_buffer.speech_started":
                                        await client_ws.send_json({"type": "interrupted"})

                                    elif event_type in ("response.output_item.added", "conversation.item.created"):
                                        item = event.get("item", {})
                                        if item.get("type") == "function_call":
                                            cid = item.get("call_id")
                                            name = item.get("name")
                                            if cid and name:
                                                pending_tool_calls[cid] = name

                                    elif event_type == "response.function_call_arguments.done":
                                        call_id = event.get("call_id")
                                        args_str = event.get("arguments", "{}")
                                        tool_name = pending_tool_calls.pop(call_id, None) or event.get("name", "")

                                        await client_ws.send_json({
                                            "type": "tool_start",
                                            "name": tool_name,
                                            "call_id": call_id
                                        })

                                        try:
                                            parsed_args = json.loads(args_str) if isinstance(args_str, str) else args_str
                                            if not isinstance(parsed_args, dict):
                                                parsed_args = {}
                                            if not registry.in_realtime(user, tool_name):
                                                raise registry.ToolNotAvailable(tool_name)  # not offered in a voice call
                                            if call.asks(tool_name, parsed_args):
                                                # The chat would ask: not run here (the gate, module docstring).
                                                logger.info(f"Realtime call of '{tool_name}' needs approval: not run")
                                                output_str = call.refuse()
                                                status = "needs_approval"
                                            else:
                                                registry.count_call(user, tool_name)
                                                found = call.reading()
                                                # The user's own voice turn; what it writes after reading others'
                                                # or an app's words is theirs (core/authorship.py).
                                                with action_log.turn(), authorship.turn(
                                                        call.heard, found.untrusted or found.others_before):
                                                    result = await registry.execute(user, tool_name, parsed_args)
                                                output_str = limit_tool_output(json.dumps(result) if not isinstance(result, str) else result)
                                                status = "completed"
                                        except registry.ToolNotAvailable as e:
                                            # Made up, or of an addon this user does not have: the same answer.
                                            logger.warning(f"Refused realtime tool call '{tool_name}': {e}")
                                            output_str = json.dumps({"error": str(e), "status": "failed"})
                                            status = "failed"
                                        except Exception as e:
                                            logger.error(f"Error executing tool '{tool_name}': {e}", exc_info=True)
                                            output_str = json.dumps({"error": str(e), "status": "failed"})
                                            status = "failed"

                                        call.heard_tool(tool_name, output_str)
                                        # Submit function call result back to OpenAI
                                        await openai_ws.send_json({
                                            "type": "conversation.item.create",
                                            "item": {
                                                "type": "function_call_output",
                                                "call_id": call_id,
                                                "output": output_str
                                            }
                                        })
                                        # Command OpenAI to generate spoken continuation
                                        await openai_ws.send_json({"type": "response.create"})

                                        await client_ws.send_json({
                                            "type": "tool_done",
                                            "name": tool_name,
                                            "status": status
                                        })

                                    elif event_type == "session.created":
                                        sess_info = event.get("session", {})
                                        await client_ws.send_json({
                                            "type": "session_ready",
                                            "session_id": sess_info.get("id", session_id),
                                            "model": model
                                        })

                                    elif event_type == "error":
                                        err_obj = event.get("error", {})
                                        err_msg = err_obj.get("message", "OpenAI Realtime Error") if isinstance(err_obj, dict) else str(err_obj)
                                        logger.error(f"OpenAI Realtime error: {err_msg}")
                                        await client_ws.send_json({
                                            "type": "error",
                                            "message": err_msg
                                        })
                                except Exception as ex:
                                    logger.error(f"Error processing upstream frame: {ex}", exc_info=True)
                            elif msg.type == aiohttp.WSMsgType.BINARY:
                                await client_ws.send_bytes(msg.data)
                            elif msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSING, aiohttp.WSMsgType.CLOSED):
                                break
                            elif msg.type == aiohttp.WSMsgType.ERROR:
                                logger.error(f"Upstream WebSocket error: {openai_ws.exception()}")
                                break
                    except (ConnectionResetError, asyncio.CancelledError):
                        pass
                    except Exception as e:
                        logger.error(f"Error in openai_to_client relay: {e}", exc_info=True)

                client_task = asyncio.create_task(client_to_openai())
                openai_task = asyncio.create_task(openai_to_client())

                done, pending = await asyncio.wait(
                    [client_task, openai_task],
                    return_when=asyncio.FIRST_COMPLETED
                )

                for task in pending:
                    task.cancel()
                    try:
                        await task
                    except asyncio.CancelledError:
                        pass

    except Exception as conn_err:
        logger.error(f"Failed to connect to OpenAI Realtime API: {conn_err}", exc_info=True)
        if not client_ws.closed:
            await client_ws.send_json({
                "type": "error",
                "message": f"Failed to connect to OpenAI Realtime API: {str(conn_err)}"
            })
    finally:
        # Record the dialogue in the user's session (the thread: appended to it).
        if session_id and (user_transcripts or assistant_transcripts):
            try:
                handed = {h.words for h in call.handoffs}
                entries = [{"role": "user", "content": ut} for ut in user_transcripts if ut not in handed]
                entries += [{"role": "assistant", "content": at}
                            for at in call.replies_for_history(assistant_transcripts)]
                append_history(user.id, session_id, entries, prune=False)
                logger.info(f"Recorded realtime dialogue to history for session {session_id}")
            except Exception as hist_err:
                logger.warning(f"Could not persist realtime session history: {hist_err}")
        # The requests that need the user's approval go to the chat of this session in the user's own words, as
        # the car and the watch hand one to the phone: Dana asks there for each, with its card and the follow-up
        # push. One message: a second would decline the first one's open card.
        words, others = call.handed_message()
        if words:
            try:
                session_runner.start_agent_task(user, session_id, words, input="spoken", untrusted=others)
                logger.info(f"Realtime: {sum(bool(h.words) for h in call.handoffs)} request(s) that need approval were handed to the chat "
                            f"of {session_id}")
            except Exception as hand_err:
                logger.warning(f"Realtime: could not hand the requests to the chat of {session_id}: {hand_err}")

        if not client_ws.closed:
            try:
                await client_ws.send_json({"type": "call_ended", "reason": "closed"})
                await client_ws.close()
            except Exception:
                pass

        logger.info(f"Realtime WebSocket closed for session {session_id}")

    return client_ws
