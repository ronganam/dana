"""Runs the conversation for a user: messages, approvals, selections, step
limits, learned phrases.

Every entry point (:func:`start_agent_task`, :func:`start_resume_task`,
:func:`start_resume_selection_task`, :func:`cancel_agent_task`) takes the
:class:`core.users.User` the work is for. The run is started for that user
(core/runs.py binds them as the current user inside the run), and the user's
sessions, histories and pending prompts are read and written through
core/session.py. Channels (web handlers in core/assistant_api.py, the Telegram
adapter in core/telegram_bot.py) only call these functions and render results.

This module owns the one :class:`core.agent.AgentOrchestrator` every
conversation runs on (:func:`agent`).
"""
import asyncio
import contextlib
import logging
import time
import traceback
import json
import uuid
from typing import Any, Callable, Dict, Iterator, List, Optional
from core.agent import (NOT_RUN, UNANSWERED_CALL, UNTRUSTED_CONTEXT, AgentOrchestrator, finished, limit_tool_output,
                        may_change, unanswered)
from core.runs import emit, runs, Run, SessionBusyError, add_undos, current_run
from core import context_chats, device_screen as device_screen_mod
from core import action_log, aloud, answer_ui, budget, purposes, shortcuts, speech, thread, tool_failure, undo, usage, user_locale
from core import authorship, trust, user_profile, users
from core.images import image_url_to_data_uri
from core.models import resolve_profile
from core.session import (
    append_history,
    create_new_session_db,
    get_history,
    get_pending,
    get_session_state,
    pop_pending,
    set_pending,
    set_session_status,
    set_session_title,
    save_session_debug,
)
from core.text import carries_untrusted
from core.users import User
from core.addons import registry
from core.connector import asks as connector_asks, policy as connector_policy, scope as connector_scope

logger = logging.getLogger(__name__)

# fn(user, session id, tool, its arguments, "approved" | "denied" | "no_answer"): called each time the user
# answers an approval card, wherever they did (or moves on without answering).
AnswerListener = Callable[[User, str, str, Dict[str, Any], str], None]
_answer_listeners: List[AnswerListener] = []


def on_answer(fn: AnswerListener) -> None:
    """Call ``fn`` after every answer to an approval card (a failure is logged)."""
    _answer_listeners.append(fn)


def _answered(user: User, session_id: str, pending: Dict[str, Any], answer: str) -> None:
    if not pending.get("tool_name"):
        return
    for fn in _answer_listeners:
        try:
            fn(user, session_id, str(pending["tool_name"]), dict(pending.get("tool_args") or {}), answer)
        except Exception:
            logger.exception(f"An answer listener failed for session {session_id}")


_agent: Optional[AgentOrchestrator] = None


def agent() -> AgentOrchestrator:
    """The agent every conversation runs on (created on first use with the
    chat model, ``core.llm.model("chat")``)."""
    global _agent
    if _agent is None:
        _agent = AgentOrchestrator()
    return _agent


def set_agent(orchestrator: AgentOrchestrator) -> None:
    """Use ``orchestrator`` for every conversation from now on."""
    global _agent
    _agent = orchestrator

# Additional iterations granted each time the user extends the budget.
EXTRA_ITERATIONS_PER_EXTENSION = 10

# Kinds a message's `screen` may name ("the user is looking at this").
SCREEN_KINDS = ("suggestion", "call", "task", "person", "notification", "loop", "transaction", "saving", "idea")

def _convert_image_urls_in_content(content):
    """Convert relative image URLs to base64 data URIs in content (only the
    current user's own images: core/images.py)."""
    if not isinstance(content, list):
        return content
    converted = []
    for part in content:
        if isinstance(part, dict) and part.get("type") == "image_url":
            url = part.get("image_url", {}).get("url", "")
            if url and not url.startswith("data:"):
                data_uri = image_url_to_data_uri(url, users.current())
                if data_uri:
                    converted.append({"type": "image_url", "image_url": {"url": data_uri}})
                elif url.startswith("http://") or url.startswith("https://"):
                    converted.append(part)
                else:
                    logger.warning(f"Could not convert relative image URL to data URI: '{url}'. Replacing with placeholder text to prevent LLM error.")
                    converted.append({"type": "text", "text": "[Attached image unavailable]"})
            else:
                converted.append(part)
        else:
            converted.append(part)
    return converted


def _convert_image_urls_in_history(history):
    """Convert all relative image URLs to base64 data URIs in history messages."""
    converted_history = []
    for msg in history:
        if isinstance(msg, dict) and isinstance(msg.get("content"), list):
            msg_copy = dict(msg)
            msg_copy["content"] = _convert_image_urls_in_content(msg["content"])
            converted_history.append(msg_copy)
        else:
            converted_history.append(msg)
    return converted_history


# --- "On screen" context ---------------------------------------------------------

def normalize_screen(screen: Any) -> Optional[Dict[str, str]]:
    """``{kind, id}`` when valid, else None."""
    if not isinstance(screen, dict):
        return None
    kind = str(screen.get("kind") or "").strip().lower()
    ref = str(screen.get("id") or screen.get("ref_id") or "").strip()
    if kind not in SCREEN_KINDS or not ref:
        return None
    return {"kind": kind, "id": ref}


def screen_context_prompt(user: User, screen: Optional[Dict[str, str]]) -> Optional[str]:
    """System context for one turn about the item on ``user``'s screen, built
    with the context-chat prompt builders (core/context_chats.py), only from
    their own items."""
    screen = normalize_screen(screen)
    if not screen:
        return None
    body = context_chats.context_prompt(user, {"kind": screen["kind"], "ref_id": screen["id"]})
    if not body:
        return None
    return (
        "## ON SCREEN NOW (this message only)\n"
        f"{user_profile.for_user(user).first_name} is looking at this {screen['kind']} while sending this message, "
        "so 'this', 'it', 'that' and "
        "'here' mean it. The details below were written for chats opened from an item; they apply to this "
        "message only, not to the rest of the conversation.\n\n" + body
    )


def _untrusted_context(user: User, session_id: str, screen: Optional[Dict[str, str]]) -> bool:
    """The chat's own context or the item on screen carries text other people wrote (its prompt
    holds a ``core.text.untrusted`` frame: a transfer's memo, a call, a notification): the turn runs
    with untrusted content, so its acts_outside tools ask first."""
    return carries_untrusted(context_chats.session_context_prompt(user, session_id) or "") \
        or carries_untrusted(screen_context_prompt(user, screen) or "")


# This turn's context when the message came from the car (surface ``car``: Android Auto).
DRIVING = (
    "## THE USER IS DRIVING: THIS ANSWER IS HEARD, NOT READ\n"
    "These rules come before every other rule on language, form and length.\n"
    "- Language: {language}, all of the answer, also when the message is in another one: the car's buttons write in "
    "English by themselves. Only a user who asks for another language gets it. A name or a title in another language: "
    "as people say it in {language}, in its letters, or what it is; never a code, an id or a channel's name.\n"
    "- Form: one or two short sentences the way people talk, in one paragraph. No lists, bold, links, emoji or markup. Times "
    "and numbers in words, as they are said. Never tell them to look at a screen.\n"
    "- At most one question, as the last sentence: the car listens for the answer right after it.\n"
    "- Asked what's new, what's up or to catch them up: call whats_up. Its `say` is already worded to be heard: your answer "
    "is that text, word for word, and after it one short question offering one thing you can do about it (answer someone, "
    "call them, navigate). Nothing else, nothing twice. Without a `say`: tell the most important of `about` in one "
    "sentence, or that nothing waits for them.\n"
    "- To send a message, call the tool at once with the exact words: they are read "
    "aloud and wait for the user's yes, so don't ask first yourself, and never leave a draft to look at.\n"
    "- 'Take me to …' / 'navigate to …': start_navigation. 'Call …': find the number, then start_call.")


def driving(user: User) -> str:
    return DRIVING.replace("{language}", user_locale.language_name(aloud.language(user), native=False))


def _extra_context(user: User, session_id: str, screen: Optional[Dict[str, str]],
                   device_screen: Optional[Dict[str, Any]] = None, surface: str = "") -> Optional[str]:
    """This turn's extra system context: the chat's own context, the item on
    screen in Dana's app (``screen``), the phone screen the user shared
    (``device_screen``, untrusted) and :func:`driving` for a message from the car.
    The last three are never stored."""
    parts = [context_chats.session_context_prompt(user, session_id), screen_context_prompt(user, screen),
             device_screen_mod.prompt_block(user, device_screen), driving(user) if surface == "car" else None]
    joined = "\n\n".join(p for p in parts if p)
    return joined or None


# --- Runs ------------------------------------------------------------------------

async def run_agent_background(user: User, session_id: str, user_text: str, is_voice: bool,
                               model_id: Optional[str] = None, device: str = "",
                               screen: Optional[Dict[str, str]] = None, has_images: bool = False,
                               device_screen: Optional[Dict[str, Any]] = None, source: str = "",
                               surface: str = "", tap: Optional[Dict[str, Any]] = None, purpose: str = "chat",
                               untrusted_message: bool = False):
    entries: List[Dict[str, Any]] = []  # the turn's messages until they are stored
    try:
        set_session_status(user.id, session_id, "running")
        usage.bind(source or device or "app")

        history = get_history(user.id, session_id)

        # Prepare the user message for the LLM — convert stored image URLs to base64 data URIs
        last_msg = history[-1] if history else None
        user_message_for_llm = user_text
        if last_msg and isinstance(last_msg.get("content"), list):
            user_message_for_llm = _convert_image_urls_in_content(last_msg["content"])
            if not user_message_for_llm:
                user_message_for_llm = user_text

        # Convert all image URLs in history to data URIs before sending to LLM
        history_for_llm = _convert_image_urls_in_history(history[:-1])

        # Run agent loop
        extra_context = _extra_context(user, session_id, screen, device_screen, surface)
        # The shared phone screen, a context others wrote, a message quoting others (a forwarded
        # one), a message another app sent (a connected app's ask) or a tap on a surface made from
        # others' text is untrusted from the turn's first step: its acts_outside tools ask first
        # (the flag rides on the run's suspended state).
        untrusted: Any = True if device_screen else (
            UNTRUSTED_CONTEXT if untrusted_message or carries_untrusted(extra_context or "")
            or carries_untrusted(user_text) or (tap or {}).get("tainted") else False)
        result = await agent().run(user_message_for_llm, history_for_llm, model_id=model_id,
                                   extra_context=extra_context, untrusted_content=untrusted, purpose=purpose,
                                   new_entries=entries)  # run on prior history, run() will append user_text

        entries = []
        await handle_agent_result(user, session_id, result, is_voice, user_text, model_id=model_id, device=device)
        # A phrase is learned only from a turn the user's own words steered (never a tap's).
        if not screen and not has_images and not device_screen and not untrusted and not tap \
                and registry.acting_for() is None and isinstance(result, tuple) \
                and not _carried_others(history_for_llm + list(result[1])):
            _learn_shortcut(user, user_text, result)
        return result

    except asyncio.CancelledError:
        logger.info(f"Agent task cancelled for session {session_id}")
        _store_stopped(user, session_id, entries, device)
        set_session_status(user.id, session_id, "idle")
        try:
            save_session_debug(user.id, session_id, error_context="Task interrupted by user")
        except Exception:
            pass
        raise
    except Exception as e:
        logger.error(f"Error in background agent loop for session {session_id}: {e}", exc_info=True)
        _store_stopped(user, session_id, entries, device)
        set_session_status(user.id, session_id, "error")
        save_session_debug(user.id, session_id, error_context=traceback.format_exc(), agent=agent())
        raise e


def _store_stopped(user: User, session_id: str, entries: List[Dict[str, Any]], device: str) -> None:
    """A run stopped part-way (Stop, a restart, an error) keeps the steps it finished: without them the next
    turn is told they never ran and does them again."""
    append_history(user.id, session_id, finished(entries), device)


def _carried_others(messages: List[Dict[str, Any]]) -> bool:
    """The turn was untrusted (core/trust.py): it read others' words, or a connected app's words are anywhere in
    its history."""
    return trust.read(messages).untrusted


def _learn_shortcut(user: User, user_text: str, result: Any) -> None:
    if not isinstance(result, tuple):
        return
    try:
        shortcuts.learn(user, user_text, result[1], result[0])
    except Exception:
        logger.warning("Learning a shortcut failed", exc_info=True)


async def run_shortcut_background(user: User, session_id: str, user_text: str, is_voice: bool,
                                  model_id: Optional[str], device: str, shortcut: Dict[str, Any], source: str = "",
                                  surface: str = ""):
    """Answer a learned phrase without the model: run its tool, reply with the
    stored confirmation, and store the turn as a normal tool call. Falls back
    to the model (and deactivates the phrase) when the tool fails. A tool the
    user no longer has goes to the model as if no phrase had matched
    (:func:`core.shortcuts.match` already says no; this covers a disconnect
    in between)."""
    tool_name, tool_args = shortcut["tool"], dict(shortcut["args"])
    tc_id = "sc_" + uuid.uuid4().hex[:12]
    call = {"role": "assistant", "content": None, "tool_calls": [{
        "id": tc_id, "type": "function",
        "function": {"name": tool_name, "arguments": json.dumps(tool_args, ensure_ascii=False)},
    }]}
    if not registry.has_tool(user, tool_name):
        logger.info(f"Shortcut '{shortcut['phrase']}': {tool_name} is not available to the user; asking the model")
        return await run_agent_background(user, session_id, user_text, is_voice, model_id, device=device,
                                          source=source, surface=surface)
    try:
        set_session_status(user.id, session_id, "running")
        emit({"type": "step_start", "iteration": 1, "max_iterations": 10, "shortcut": True})
        emit({"type": "tool_call", "id": tc_id, "name": tool_name, "iteration": 1})
        emit({"type": "tool_start", "id": tc_id, "name": tool_name, "args": tool_args, "iteration": 1})
        started = time.monotonic()
        with undo.collect() as undos:
            try:
                registry.count_call(user, tool_name)
                with action_log.because("shortcut", shortcut.get("id") or "", shortcut["phrase"]):
                    result_str = str(await registry.execute(user, tool_name, tool_args))
                ok, raised = not shortcuts.looks_failed(result_str), None
            except asyncio.CancelledError:  # Stop: what may have been done is kept with the turn
                if may_change(tool_name):
                    append_history(user.id, session_id, [call, *unanswered(call["tool_calls"], UNANSWERED_CALL)], device)
                raise
            except Exception as e:
                logger.warning(f"Shortcut tool {tool_name} raised: {e}")
                result_str, ok, raised = f"Error executing tool: {e}", False, e
        add_undos(undos)
        emit({"type": "tool_end", "id": tc_id, "name": tool_name, "ok": ok,
              **({} if ok else {"error": tool_failure.sentence(tool_name, result_str, raised)}), "result": result_str,
              "duration_ms": int((time.monotonic() - started) * 1000), "undos": list(undos), "shortcut": True})

        if not ok:
            shortcuts.deactivate(shortcut["id"], f"tool failed: {result_str[:200]}")
            logger.info(f"Shortcut '{shortcut['phrase']}' failed; asking the model instead")
            return await run_agent_background(user, session_id, user_text, is_voice, model_id, device=device,
                                          source=source, surface=surface)

        reply = shortcut["reply"]
        run = current_run()
        if run is not None:
            run.shortcut = True
        emit({"type": "text_delta", "iteration": 1, "delta": reply})
        emit({"type": "final", "content": reply, "shortcut": True})
        entries = [
            call,
            {"role": "tool", "tool_call_id": tc_id, "name": tool_name, "content": limit_tool_output(result_str)},
            {"role": "assistant", "content": reply},
        ]
        shortcuts.mark_used(shortcut["id"])
        result = (reply, entries)
        await handle_agent_result(user, session_id, result, is_voice, user_text, model_id=model_id, device=device)
        return result
    except asyncio.CancelledError:
        logger.info(f"Shortcut task cancelled for session {session_id}")
        set_session_status(user.id, session_id, "idle")
        raise
    except Exception as e:
        logger.error(f"Error in shortcut run for session {session_id}: {e}", exc_info=True)
        set_session_status(user.id, session_id, "error")
        save_session_debug(user.id, session_id, error_context=traceback.format_exc(), agent=agent())
        raise e


async def resume_agent_background(user: User, session_id: str, action: str, device: str = "", purpose: str = "chat"):
    entries: List[Dict[str, Any]] = []  # the turn's messages until they are stored
    try:
        set_session_status(user.id, session_id, "running")

        pending = pop_pending(user.id, session_id)
        if pending is None:
            logger.warning(f"No pending action found to resume for session {session_id}")
            set_session_status(user.id, session_id, "idle")
            return None

        answer_ui.restore(pending.get("datasets") or ())
        tool_name = pending["tool_name"]
        tool_call_id = pending["tool_call_id"]
        device = device or pending.get("device") or ""
        answer = "approved" if action == "approve" else "denied"
        usage.bind(device or "app")

        # Execute tool or simulate refusal
        started = time.monotonic()
        stopped: Optional[asyncio.CancelledError] = None
        with undo.collect() as undos:
            doing_for = registry.acting_for()
            app_id = doing_for.app_id if doing_for is not None else None
            over = (connector_policy.before_approved_run(user, app_id, tool_name, pending["tool_args"])
                    if action == "approve" and app_id else None)
            if over is not None:  # a send of a connected app's run past its sends a day: nothing runs
                tool_result_str = f"Error: {over}"
                ok = False
            elif action == "approve":
                logger.info(f"User approved action: '{tool_name}' with args: {pending['tool_args']}")
                try:
                    registry.count_call(user, tool_name)
                    with action_log.answering(tool_name), authorship.turn(pending.get("messages"),
                                                                 pending.get("untrusted_content")):
                        tool_result = await registry.execute(user, tool_name, pending["tool_args"])
                    tool_result_str = str(tool_result)
                    ok = True
                except asyncio.CancelledError as e:  # Stop while it runs: recorded below, then the run ends
                    stopped, tool_result_str, ok = e, UNANSWERED_CALL, False
                except registry.ToolNotAvailable as e:
                    # Checked again at resume: the addon was disconnected
                    # since the card was shown. The model gets the same refusal
                    # as for a made-up tool and finishes the turn.
                    logger.info(f"Approved '{tool_name}' is no longer available to user {user.id}: {e}")
                    tool_result_str = f"Error executing tool: {e}"
                    ok = False
                except Exception as e:
                    logger.error(f"Error executing tool '{tool_name}' on resume: {e}", exc_info=True)
                    tool_result_str = f"Error executing tool: {e}"
                    ok = False
            else:
                logger.info(f"User denied action: '{tool_name}'")
                tool_result_str = "Error: User denied/cancelled this action. Do not attempt this action again."
                ok = False
        # Stored now, not with the reply: a run stopped from here on did this.
        results, later = AgentOrchestrator.answered(pending["pending_tool_calls"], tool_call_id, tool_name, tool_result_str)
        append_history(user.id, session_id, results + (unanswered(later, NOT_RUN) if stopped else []), device)
        add_undos(undos)
        if app_id:  # the run's prompt in the app's record: approved (a send counts) or denied
            connector_policy.answered_in_run(user, app_id, tool_name,
                                             "approved" if action == "approve" and over is None else "denied",
                                             tool_result_str if ok else "")
        action_log.approval_answered(user, pending.get("log_id"), answer,
                                     result=tool_result_str if action == "approve" else "",
                                     undos=[u["id"] for u in undos], surface=device or "app")
        _answered(user, session_id, pending, answer)

        # The pre-approval stream already emitted `tool_start` for this id and
        # suspended, so close the card the user is still looking at.
        ok = ok and not tool_failure.looks_failed(tool_result_str)
        emit({
            "type": "tool_end",
            "id": tool_call_id,
            "name": tool_name,
            "ok": ok,
            **({} if ok else {"error": tool_failure.sentence(tool_name, tool_result_str)}),
            "result": tool_result_str,
            "duration_ms": int((time.monotonic() - started) * 1000),
            "approved": action == "approve",
            "undos": list(undos),
        })
        if stopped is not None:
            raise stopped

        # Resume the agent loop
        # NOTE: Use a fresh new_entries list — the previous new_entries were already
        # extended into history during handle_agent_result when the agent suspended,
        # and the call's result just above.
        # Reusing the same list would duplicate every entry, creating consecutive
        # assistant messages without intervening tool responses, which Gemini rejects.
        # Convert any relative image URLs in messages to data URIs
        messages_for_llm = _convert_image_urls_in_history(pending["messages"])
        result = await agent().resume_run(
            messages=messages_for_llm,
            new_entries=entries,
            iteration=pending["iteration"],
            max_iterations=pending.get("max_iterations") or 10,
            tool_result_str=tool_result_str,
            tool_call_id=tool_call_id,
            tool_name=tool_name,
            pending_tool_calls=pending["pending_tool_calls"],
            model_id=pending.get("model_id"),
            untrusted_content=pending.get("untrusted_content") or False,
            purpose=purpose,
        )

        entries = []
        await handle_agent_result(user, session_id, result, pending.get("is_voice", False),
                                  pending.get("user_text", ""), model_id=pending.get("model_id"), device=device)
        return result

    except asyncio.CancelledError:
        logger.info(f"Agent resume task cancelled for session {session_id}")
        _store_stopped(user, session_id, entries, device)
        set_session_status(user.id, session_id, "idle")
        try:
            save_session_debug(user.id, session_id, error_context="Task interrupted by user")
        except Exception:
            pass
        raise
    except Exception as e:
        logger.error(f"Error in background resume agent loop for session {session_id}: {e}", exc_info=True)
        _store_stopped(user, session_id, entries, device)
        set_session_status(user.id, session_id, "error")
        save_session_debug(user.id, session_id, error_context=traceback.format_exc(), agent=agent())
        raise e

async def handle_agent_result(user: User, session_id: str, result, is_voice: bool, user_text: str,
                              model_id: Optional[str] = None, device: str = ""):
    """Store a run's outcome in the user's session: the suspended state (and
    the turn so far) when it waits for the user, else the finished turn."""
    # Capture any error that occurred in the agent (e.g. LLM call failure)
    orchestrator = agent()
    error_context = orchestrator.last_error
    orchestrator.last_error = None

    if isinstance(result, dict) and result.get("status") in ("pending_approval", "tool_call", "iterations_exceeded", "awaiting_selection"):
        status = result["status"]
        # Extract numeric chat_id if session_id has tg_ prefix, or pass session_id as chat_id
        chat_id_val = session_id[3:] if session_id.startswith("tg_") else session_id
        payload = {
            "messages": result["messages"],
            "new_entries": result["new_entries"],
            "iteration": result.get("iteration"),
            "pending_tool_calls": result.get("pending_tool_calls"),
            "tool_name": result.get("tool_name"),
            "tool_args": result.get("tool_args"),
            "tool_call_id": result.get("tool_call_id"),
            "status": status,
            "is_voice": is_voice,
            "user_text": user_text,
            "chat_id": chat_id_val,
            # An Auto turn that handed over resumes on the stronger profile (core/agent.py).
            "model_id": result.get("model_id") or model_id,
            "device": device,
            # The turn carries the shared phone screen (True) or a context others wrote
            # ("untrusted_context"): its resume keeps asking before acts_outside tools.
            "untrusted_content": result.get("untrusted_content") or False,
            # When it was asked (epoch seconds): a connected app's session's prompt expires like a held call.
            "asked_at": time.time(),
        }
        run = current_run()
        if run is not None and run.surface:
            payload["surface"] = run.surface
        doing_for = registry.acting_for()
        if doing_for is not None:  # the run that resumes it is that app's work too (core/connector/scope.py)
            payload["for_app"] = doing_for.app_id
        if result.get("approval_reason"):
            payload["approval_reason"] = result["approval_reason"]
        if result.get("approval_why"):  # the card's "Why" line (core.trust.why_asks)
            payload["approval_why"] = result["approval_why"]
        # What the turn's tools offered show(), for the run that resumes it (core/answer_ui.py).
        datasets = answer_ui.snapshot()
        if datasets:
            payload["datasets"] = datasets
        if status == "pending_approval" and result.get("tool_name"):
            try:  # "What Dana did" lists every approval (core/action_log.py)
                payload["log_id"] = action_log.approval_asked(user, result["tool_name"], result.get("tool_args") or {},
                                                              action_log.chat_why(session_id))
            except Exception:
                logger.exception(f"Action log: could not record the approval in session {session_id}")
        if result.get("max_iterations"):  # the steps granted with Continue hold for the run that resumes it
            payload["max_iterations"] = result["max_iterations"]
        if status == "awaiting_selection":
            payload["prompt"] = result.get("prompt", "")
            payload["options"] = result.get("options", [])
            payload["multiple"] = bool(result.get("multiple", False))
            payload["context"] = result.get("context", "")
        set_pending(user.id, session_id, payload)
        # Append any new entries (e.g. tool messages) to history
        append_history(user.id, session_id, result.get("new_entries", []), device)

        if status == "iterations_exceeded":
            set_session_status(user.id, session_id, "iterations_exceeded")
        elif status in ("pending_approval", "tool_call"):
            set_session_status(user.id, session_id, "waiting_approval")
        else:
            set_session_status(user.id, session_id, status)
        save_session_debug(user.id, session_id, error_context=error_context, agent=orchestrator)
    else:
        response_text, new_entries = result
        append_history(user.id, session_id, new_entries, device)

        # Generate/set a title if session has no title yet or is default
        session_state = get_session_state(user.id, session_id)
        if session_state and not thread.is_thread(session_id) and (not session_state.get("title") or session_state["title"] == "New Chat"):
            # Use the first user message or a shortened assistant response as title
            first_msg = user_text[:30] + ("..." if len(user_text) > 30 else "")
            set_session_title(user.id, session_id, first_msg)

        set_session_status(user.id, session_id, "idle")
        save_session_debug(user.id, session_id, error_context=error_context, agent=orchestrator)

async def resume_iterations_background(user: User, session_id: str, action: str, device: str = "",
                                      purpose: str = "chat"):
    """Resume a session that hit the iteration limit.

    Args:
        action: 'extend_iterations' to continue with a larger budget,
                'decline_iterations' to stop and let the user pivot the session.
    """
    entries: List[Dict[str, Any]] = []  # the turn's messages until they are stored
    try:
        pending = pop_pending(user.id, session_id)
        if pending is None:
            logger.warning(f"No pending iteration-extension found to resume for session {session_id}")
            set_session_status(user.id, session_id, "idle")
            return None

        device = device or pending.get("device") or ""
        usage.bind(device or "app")

        if action == "decline_iterations":
            return await decline_iterations_background(user, session_id, pending, device=device)
        answer_ui.restore(pending.get("datasets") or ())

        set_session_status(user.id, session_id, "running")

        base = pending.get("max_iterations") or pending.get("iteration") or 10
        new_max = base + EXTRA_ITERATIONS_PER_EXTENSION
        logger.info(f"Extending iteration limit for session {session_id}: {base} -> {new_max}")

        # Convert any relative image URLs in messages to data URIs
        messages_for_llm = _convert_image_urls_in_history(pending["messages"])
        result = await agent().resume_iterations(
            messages=messages_for_llm,
            iteration=pending.get("iteration") or 0,
            max_iterations=new_max,
            new_entries=entries,
            model_id=pending.get("model_id"),
            untrusted_content=pending.get("untrusted_content") or False,
            purpose=purpose,
        )

        entries = []
        await handle_agent_result(
            user, session_id, result,
            pending.get("is_voice", False),
            pending.get("user_text", ""),
            model_id=pending.get("model_id"),
            device=device,
        )
        return result

    except asyncio.CancelledError:
        logger.info(f"Agent task cancelled for session {session_id}")
        _store_stopped(user, session_id, entries, device)
        set_session_status(user.id, session_id, "idle")
        raise
    except Exception as e:
        logger.error(f"Error in background extend-iterations loop for session {session_id}: {e}", exc_info=True)
        _store_stopped(user, session_id, entries, device)
        set_session_status(user.id, session_id, "error")
        save_session_debug(user.id, session_id, error_context=traceback.format_exc(), agent=agent())
        raise e


async def decline_iterations_background(user: User, session_id: str, pending: Dict[str, Any], device: str = ""):
    """Stop the agent after it hit the iteration limit so the user can pivot.

    The partial tool trace is already in history (extended by handle_agent_result),
    so a follow-up user message continues the same conversation.
    """
    reply = (
        "Stopped — the task ran out of steps before I could finish. "
        "You can continue this conversation with more details, a correction, or a "
        "rephrased request and I'll pick it up from here."
    )
    append_history(user.id, session_id, [{"role": "assistant", "content": reply}], device)

    set_session_status(user.id, session_id, "idle")
    save_session_debug(user.id, session_id, agent=agent())
    return reply, []


NEW_MESSAGE = "Not done: the user sent a new message instead of answering. Do not do this unless they ask again."
EXPIRED = "Not done: nobody answered in time. Do not do this unless the user asks again."


def decline_prompt(user: User, session_id: str, device: str = "", result: str = NEW_MESSAGE,
                   answer: str = "no_answer") -> Optional[Dict[str, Any]]:
    """Close ``user``'s open approval / selection / step-limit prompt in the session without
    running it: its approval row gets ``answer`` (``no_answer`` / ``denied``), and every tool call
    left without a result gets ``result``, so the history stays valid for the model. Returns the
    prompt that was open (None: nothing was)."""
    pending = pop_pending(user.id, session_id)
    if pending is None:
        return None
    action_log.approval_answered(user, pending.get("log_id"), answer, surface=device or "app")
    if pending.get("status") == "pending_approval":
        _answered(user, session_id, pending, answer)
    if pending.get("status") in ("pending_approval", "tool_call", "awaiting_selection"):
        entries = []
        for tc in pending.get("pending_tool_calls") or []:
            if isinstance(tc, str):
                continue
            tc_id, name, _ = AgentOrchestrator._parse_tool_call(tc)
            if tc_id:
                entries.append({"role": "tool", "tool_call_id": tc_id, "name": name, "content": result})
        append_history(user.id, session_id, entries, device)
    set_session_status(user.id, session_id, "idle")
    return pending


def _drop_unanswered_prompt(user: User, session_id: str, device: str) -> None:
    """The conversation moves on when a new message arrives while an
    approval / selection / step-limit prompt is still open (often on another
    device): the prompt counts as declined (:func:`decline_prompt`)."""
    pending = decline_prompt(user, session_id, device)
    if pending is not None:
        logger.info(f"Session {session_id}: dropped an unanswered '{pending.get('status')}' prompt")


# --- Sessions an addon owns (core/addons/hooks.py SessionOwner) ---------------------

def _owner(user: User, session_id: str):
    return registry.session_owner(user, session_id)


@contextlib.contextmanager
def _run_context(user: User, session_id: str, owner: Any) -> Iterator[None]:
    """Start a run inside this: the owner's why (:func:`_owned_why`) and, when the run is done for a
    connected app (its session, a watch it made, a resume of either), as that app's work: its tools,
    its add-ons, its policy (core/connector/scope.py ``runs_in``)."""
    with _owned_why(user, session_id, owner), connector_scope.runs_in(user, session_id):
        yield


def _refuse_expired(user: User, session_id: str, device: str) -> None:
    """In a connected app's session, an approval or pick asked longer ago than a held call waits
    has expired: it is closed unanswered (nothing runs; the app's ask says ``expired``).

    Raises:
        SessionGone: it expired.
    """
    if not connector_asks.prompt_expired(get_pending(user.id, session_id), session_id):
        return
    decline_prompt(user, session_id, device, result=EXPIRED)
    connector_asks.expire(user, connector_scope.app_id_of(session_id) or "")
    raise SessionGone("Nobody answered in time, so it expired and nothing was done.")


@contextlib.contextmanager
def _owned_why(user: User, session_id: str, owner: Any) -> Iterator[None]:
    """Start the run inside the owner's why (core/action_log.py): its writes and approvals are the owner's item's."""
    why = None
    if owner is not None:
        try:
            why = owner[1].why(user, session_id)
        except Exception:
            logger.exception(f"The {owner[0]} session owner's why failed for {session_id}")
    if why is None:
        yield
        return
    with action_log.because(why.kind, why.ref, why.label):
        yield


class SessionGone(LookupError):
    """The session belongs to an addon's item that no longer exists (a deleted job): nothing may run
    there, or it would come back as an ordinary chat. ``str()`` says so in words."""

    code = "session_gone"


class PromptChanged(SessionGone):
    """The answer is not for what the session waits on by now: that was answered, or a newer prompt took
    its place. Nothing ran and what waits still does."""

    code = "answered"


_ANSWERS = {"select": ("awaiting_selection",), "extend_iterations": ("iterations_exceeded",),
            "decline_iterations": ("iterations_exceeded",)}


def refuse_other(user: User, session_id: str, action: str, call_id: str = "") -> None:
    """An answer fits what waits: the same prompt when it names one (``call_id``, its ``tool_call_id``), and
    always the same kind (a stale Extend never touches an approval).

    Raises:
        PromptChanged: it does not.
    """
    pending = get_pending(user.id, session_id)
    if pending is None:
        if call_id:
            raise PromptChanged("That was already answered.")
        return
    if (pending.get("status") not in _ANSWERS.get(action, ("pending_approval", "tool_call"))
            or (call_id and call_id != str(pending.get("tool_call_id") or ""))):
        logger.warning(f"Refused an answer ({action}) to something that no longer waits ({session_id})")
        raise PromptChanged("That was already answered. Something else waits for you now.")


def _refuse_gone(user: User, session_id: str, owner: Any) -> None:
    """Raise :class:`SessionGone` when the session's owner says its item no longer exists."""
    if owner is None:
        return
    try:
        gone = owner[1].gone(user, session_id)
    except Exception:
        logger.exception(f"The {owner[0]} session owner's gone failed for {session_id}")
        return
    if gone:
        raise SessionGone(str(gone))


def _check_budget(purpose: str) -> None:
    """A background purpose's run waits while the month's budget is spent (core/budget.py).

    Raises:
        budget.Paused: the caller keeps its work for later.
    """
    if purposes.is_background(purpose) and budget.holds(purpose):
        raise budget.Paused(f"Background work ({purpose}) is paused: this month's model budget is spent")


def _owner_finished(run: Run) -> None:
    """Every run's end (a finish listener): tell the owner of its session, if an addon owns it."""
    owner = _owner(run.user, run.session_id)
    if owner is None:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return

    async def tell() -> None:
        try:
            with users.acting_as(run.user):
                await owner[1].finished(run.user, run)
        except Exception:
            logger.exception(f"The {owner[0]} session owner failed after run {run.run_id}")

    task = loop.create_task(tell())
    _owner_tasks.add(task)
    task.add_done_callback(_owner_tasks.discard)


_owner_tasks: set = set()
runs.add_finish_listener(_owner_finished)


async def owners_idle() -> None:
    """Wait until every session owner's ``finished`` call has ended (tests)."""
    while _owner_tasks:
        await asyncio.gather(*list(_owner_tasks), return_exceptions=True)


def clear_thread(user: User, session_id: str, device: str = "") -> None:
    """"New topic" on the shared thread: an open prompt counts as declined
    and the model forgets everything said so far (core/thread.py).

    Raises :class:`core.runs.SessionBusyError` while a run is going.
    """
    busy = runs.active(user.id, session_id)
    if busy is not None:
        raise SessionBusyError(busy)
    create_new_session_db(user.id, session_id)
    _drop_unanswered_prompt(user, session_id, device)
    thread.clear(user.id, session_id)


def _model_info(user: User, model_id: Optional[str]) -> Optional[Dict[str, Any]]:
    if not model_id:
        return None
    return resolve_profile(model_id, user.level).public()


def usage_source(device: str, surface: str, input: str) -> str:
    """What a chat run is filed under in Usage (``source``, docs/usage.md): the surface it came
    from, else the device, else ``app``; ``/spoken`` added for voice (``overlay/spoken``)."""
    base = surface or device or "app"
    return f"{base}/spoken" if input == "spoken" else base


def _previous_turn(user: User, session_id: str) -> Optional[Dict[str, str]]:
    """The exchange just before a new message, for the speech check: none in the thread once
    the quiet gap ran out (core/thread.py, the model would not see it either)."""
    if thread.is_thread(session_id):
        expires = thread.context_info(user.id, session_id)["context_expires_at"]
        if expires is None or expires <= time.time():
            return None
    return speech.previous_turn(get_history(user.id, session_id))


async def _speech_gated(user: User, session_id: str, user_text: str, user_entry: Dict[str, Any], device: str,
                        input: str, surface: str, source: str, prepare: Callable[[], Callable[[], Any]]) -> Any:
    """Answer a spoken message only when it is meant for Dana (core/speech.py). Otherwise
    nothing runs and nothing changes: an open prompt stays open, the message is kept in the
    thread marked ignored (an ordinary session does not keep it) and the run emits ``ignored``
    ``{text, message_seq, reason}`` for clients to offer "Run it anyway"."""
    usage.bind(source)
    before = (get_session_state(user.id, session_id) or {}).get("status") or "idle"
    set_session_status(user.id, session_id, "running")
    verdict = await speech.check(user, user_text, _previous_turn(user, session_id))
    if verdict.meant:
        return await prepare()()
    seq: Optional[int] = None
    if thread.is_thread(session_id):
        seqs = append_history(user.id, session_id, [user_entry], device, prune=False, input=input, surface=surface)
        seq = seqs[0] if seqs else None
        if seq is not None:
            thread.mark_ignored(user.id, seq, session_id)
    logger.info(f"Session {session_id}: spoken message not meant for Dana ({verdict.reason}); not run")
    emit({"type": "ignored", "text": user_text, "message_seq": seq, "reason": verdict.reason})
    set_session_status(user.id, session_id, before if before != "running" else "idle")
    return None


def start_agent_task(
    user: User,
    session_id: str,
    user_text: str,
    is_voice: bool = False,
    images: list = None,
    model_id: Optional[str] = None,
    pre_events: Optional[List[Dict[str, Any]]] = None,
    device: str = "",
    screen: Optional[Dict[str, Any]] = None,
    device_screen: Optional[Dict[str, Any]] = None,
    input: str = "",
    surface: str = "",
    confirmed: bool = False,
    follow_up: bool = True,
    tap: Optional[Dict[str, Any]] = None,
    purpose: str = "chat",
    user_started: Optional[bool] = None,
    untrusted: bool = False,
) -> Run:
    """Append the user's message to their session (created if missing) and
    start a run answering it, for ``user``.

    Args:
        is_voice: The server transcribed it (same as ``input="spoken"``).
        device: Which device sent it (phone|watch|tablet|tv|mac|web); stored
            with the message in the shared thread.
        screen: ``{kind, id}`` of the item the user is looking at; added to
            this turn's system context only.
        device_screen: What is on the phone screen, shared by the user with
            this message (core/device_screen.py). Added to this turn's system
            context only, never stored; untrusted, so this turn's
            ``acts_outside`` tools ask first.
        input: ``spoken`` (voice, transcribed here or on the device) or ``typed``
            (the default); stored on the thread message.
        surface: Where it was sent from (core/thread.py ``SURFACES``: app, overlay,
            call_card, widget, watch, tv, tablet, web, desktop, raycast, telegram,
            car); stored on the thread message.
        confirmed: The user said to run it ("Run it anyway"): no speech check.
        follow_up: Push the answer to the user when no client stream got it
            (core/followup.py); False for a channel that answers by itself.
        tap: ``{ui, button, tainted}`` when the message is the label of an ``ask``
            button of a reply's surface (core/assistant_api.py checked it;
            docs/answer-ui.md, "Taps"): ``{ui, button}`` is stored on the message, it is
            never answered by a learned phrase nor teaches one, and the turn is
            untrusted when the surface was tainted.
        purpose: What the run's model calls are for (core/purposes.py): ``chat`` for the
            user's own message; a background purpose (a job's wake, a watch's run) for work Dana
            starts on its own, which waits while the month's budget is spent.
        user_started: A person started the run, so it supersedes the previous run's follow-up push
            (core/followup.py); default: not a background ``purpose``. A job passes False for a wake
            it drained from its queue.
        untrusted: The message was not written by the user (a connected app's ``ask``,
            core/connector/tools.py): the turn carries others' text from its first step
            (``UNTRUSTED_CONTEXT``: its ``acts_outside`` tools ask first, also after an approval),
            no learned phrase answers it and none is learned from it.

    In a session an addon owns (``@addon.sessions``): the run is pushed when nobody followed it
    (``follow_up`` is always True), its writes and approvals carry the owner's why, a user's
    own message (a ``chat`` purpose) is shown to the owner first (``before_message``, once, after
    the speech check), and a session whose item the owner says is gone is refused
    (:class:`SessionGone`).

    A spoken message from where the microphone opens by itself (``speech.needs_check``)
    is first checked to be meant for Dana (core/speech.py, :func:`_speech_gated`);
    a doubtful one runs nothing and stays shown as ignored.

    A text message matching an active learned phrase (core/shortcuts.py) is
    answered without the model (never one with ``screen``, ``device_screen``
    or images, nor one in a turn that starts with text others wrote: a
    forwarded message, a chat opened from a call or a notification).

    Raises :class:`core.runs.SessionBusyError` if the session is already running,
    :class:`core.budget.Paused` for a background purpose while the month's budget is spent, and
    :class:`SessionGone` when an addon owns the session and its item no longer exists.
    """
    busy = runs.active(user.id, session_id)
    if busy is not None:
        raise SessionBusyError(busy)
    _check_budget(purpose)
    owner = _owner(user, session_id)
    _refuse_gone(user, session_id, owner)
    if owner is not None:
        follow_up = True
    # A connected app's session holds what the app wrote, and a run done for an app (a watch it made)
    # follows the app's words: every such turn carries others' text, whoever typed it, unless the app acts
    # like Dana (its turn is judged as one the user typed: core/connector/scope.py). No learned phrase
    # answers a run done for any app, nor is learned from it.
    for_an_app = connector_scope.app_of_run(user, session_id) is not None
    untrusted = untrusted or connector_scope.untrusted_run(user, session_id)
    if user_started is None:
        user_started = not purposes.is_background(purpose)

    screen = normalize_screen(screen)
    device_screen = device_screen_mod.normalize(device_screen) if device_screen is not None else None
    spoken = is_voice or thread.normalize_input(input) == "spoken"
    input = "spoken" if spoken else "typed"
    surface = thread.normalize_surface(surface)
    source = usage_source(device, surface, input)
    create_new_session_db(user.id, session_id)

    if images:
        content = [{"type": "text", "text": user_text}]
        for img_url in images:
            content.append({"type": "image_url", "image_url": {"url": img_url}})
        user_entry = {"role": "user", "content": content}
    else:
        user_entry = {"role": "user", "content": user_text}
    if tap:
        user_entry["tap"] = {"ui": tap["ui"], "button": tap["button"]}

    def prepare() -> Callable[[], Any]:
        """Store the message (an open prompt counts as declined) and pick what answers it.
        Called once, after the speech check let the message through."""
        if owner is not None and not purposes.is_background(purpose):
            try:  # the owner sees the user's own message only when it runs (never a dropped spoken one)
                owner[1].before_message(user, session_id, user_text)
            except Exception:
                logger.exception(f"The {owner[0]} session owner failed before a message in {session_id}")
        _drop_unanswered_prompt(user, session_id, device)
        append_history(user.id, session_id, [user_entry], device, prune=False, input=input, surface=surface)
        shortcut = None
        if (not images and not screen and not device_screen and not tap and not untrusted and not for_an_app
                and not carries_untrusted(user_text) and not _untrusted_context(user, session_id, None)):
            try:
                shortcut = shortcuts.match(user, user_text)
            except Exception:
                logger.warning("Shortcut lookup failed", exc_info=True)
        if shortcut:
            return lambda: run_shortcut_background(user, session_id, user_text, spoken, model_id, device, shortcut,
                                                   source=source, surface=surface)
        return lambda: run_agent_background(user, session_id, user_text, spoken, model_id,
                                            device=device, screen=screen, has_images=bool(images),
                                            device_screen=device_screen, source=source, surface=surface, tap=tap,
                                            purpose=purpose, untrusted_message=untrusted)

    if spoken and not confirmed and not images and speech.needs_check(surface, device):
        body = lambda: _speech_gated(user, session_id, user_text, user_entry, device, input, surface, source, prepare)
    else:
        body = prepare()
    with _run_context(user, session_id, owner):
        return runs.start(
            user, session_id, "message", body,
            model=_model_info(user, model_id),
            pre_events=pre_events or (),
            follow_up=follow_up,
            user_started=user_started,
            surface=surface,
        )


def start_ignored_message(user: User, session_id: str, seq: int, model_id: Optional[str] = None) -> Optional[Run]:
    """"Run it anyway": answer the thread message ``seq`` that Dana ignored as not meant for her.
    It moves to the end of the thread (same words, input, surface and device) and runs without
    the speech check. None when ``user`` has no such ignored message.

    Raises :class:`core.runs.SessionBusyError` if the session is already running.
    """
    msg = thread.user_message(user.id, seq, session_id)
    if msg is None or not msg.get("ignored"):
        return None
    busy = runs.active(user.id, session_id)
    if busy is not None:
        raise SessionBusyError(busy)
    thread.delete_message(user.id, seq, session_id)
    return start_agent_task(user, session_id, speech.text_of(msg.get("content")), model_id=model_id,
                            device=msg.get("device") or "", input=msg.get("input") or "spoken",
                            surface=msg.get("surface") or "", confirmed=True)


def _pending_model_id(user: User, session_id: str) -> Optional[str]:
    pending = get_pending(user.id, session_id) or {}
    return pending.get("model_id")


def cancel_agent_task(user: User, session_id: str) -> bool:
    """Cancel the user's running run in the session, if any."""
    return runs.cancel(user.id, session_id)


def _pending_surface(user: User, session_id: str) -> str:
    """Where the turn that waits was asked from: its resume goes on there (the car's own tools)."""
    return str((get_pending(user.id, session_id) or {}).get("surface") or "")


def start_resume_task(user: User, session_id: str, action: str, device: str = "", follow_up: bool = True,
                      purpose: str = "chat", pre_events: Optional[List[Dict[str, Any]]] = None,
                      call_id: str = "") -> Run:
    """Start a run resuming the user's session after approve/deny/extend/decline
    (``follow_up`` / ``purpose`` and a session an addon owns: as for :func:`start_agent_task`;
    an answer is the user's, so ``chat`` by default). ``call_id`` and an answer that does not fit what
    waits: :func:`refuse_other`."""
    busy = runs.active(user.id, session_id)
    if busy is not None:
        raise SessionBusyError(busy)
    _check_budget(purpose)
    owner = _owner(user, session_id)
    _refuse_gone(user, session_id, owner)
    _refuse_expired(user, session_id, device)
    refuse_other(user, session_id, action, call_id)
    if action in ("extend_iterations", "decline_iterations"):
        body = lambda: resume_iterations_background(user, session_id, action, device=device, purpose=purpose)
    else:
        body = lambda: resume_agent_background(user, session_id, action, device=device, purpose=purpose)
    with _run_context(user, session_id, owner):
        return runs.start(user, session_id, action, body, model=_model_info(user, _pending_model_id(user, session_id)),
                          pre_events=pre_events or (), surface=_pending_surface(user, session_id),
                          follow_up=follow_up or owner is not None,
                          user_started=not purposes.is_background(purpose))


def start_resume_selection_task(user: User, session_id: str, selection: List[int], device: str = "",
                                follow_up: bool = True, purpose: str = "chat", call_id: str = "") -> Run:
    """Start a run resuming the user's session after they answered a
    ``request_user_selection`` prompt (empty selection = cancelled; the rest as for :func:`start_resume_task`)."""
    busy = runs.active(user.id, session_id)
    if busy is not None:
        raise SessionBusyError(busy)
    _check_budget(purpose)
    owner = _owner(user, session_id)
    _refuse_gone(user, session_id, owner)
    _refuse_expired(user, session_id, device)
    refuse_other(user, session_id, "select", call_id)
    with _run_context(user, session_id, owner):
        return runs.start(
            user, session_id, "select",
            lambda: resume_selection_background(user, session_id, selection, device=device, purpose=purpose),
            model=_model_info(user, _pending_model_id(user, session_id)),
            surface=_pending_surface(user, session_id),
            follow_up=follow_up or owner is not None,
            user_started=not purposes.is_background(purpose),
        )

async def resume_selection_background(user: User, session_id: str, selection: List[int], device: str = "",
                                      purpose: str = "chat"):
    """Resume the agent loop after the user answered an interactive selection prompt.

    Args:
        user: Whose session it is.
        session_id: The session to resume.
        selection: Option indices the user picked; empty list means cancelled.

    Returns:
        The agent ``_run_loop`` result: a ``(text, new_entries)`` tuple on
        completion or a dict on suspend (approval / selection / iteration limit).
    """
    entries: List[Dict[str, Any]] = []  # the turn's messages until they are stored
    try:
        pending = pop_pending(user.id, session_id)
        if pending is None:
            logger.warning(f"No pending selection found to resume for session {session_id}")
            set_session_status(user.id, session_id, "idle")
            return None

        device = device or pending.get("device") or ""
        usage.bind(device or "app")
        answer_ui.restore(pending.get("datasets") or ())

        options = pending.get("options") or []
        selected = [
            options[i]
            for i in selection
            if isinstance(i, int) and 0 <= i < len(options)
        ]

        if not selected:
            logger.info(f"User cancelled selection for session {session_id}")
            tool_result_str = "Error: User denied/cancelled this action. Do not attempt this action again."
        else:
            logger.info(
                f"User answered selection for session {session_id}: "
                f"{json.dumps(selected, ensure_ascii=False)}"
            )
            tool_result_str = (
                "The user chose the following option(s) from your selection prompt "
                f"(label and value included): {json.dumps(selected, ensure_ascii=False)}. "
                "Treat these as the user's answer and continue the task accordingly."
            )

        set_session_status(user.id, session_id, "running")
        append_history(user.id, session_id, AgentOrchestrator.answered(
            pending["pending_tool_calls"], pending["tool_call_id"], pending["tool_name"], tool_result_str)[0], device)

        # Convert any relative image URLs in messages to data URIs
        messages_for_llm = _convert_image_urls_in_history(pending["messages"])
        result = await agent().resume_run(
            messages=messages_for_llm,
            new_entries=entries,
            iteration=pending["iteration"],
            max_iterations=pending.get("max_iterations") or 10,
            tool_result_str=tool_result_str,
            tool_call_id=pending["tool_call_id"],
            tool_name=pending["tool_name"],
            pending_tool_calls=pending["pending_tool_calls"],
            model_id=pending.get("model_id"),
            untrusted_content=pending.get("untrusted_content") or False,
            purpose=purpose,
        )

        entries = []
        await handle_agent_result(
            user, session_id, result,
            pending.get("is_voice", False),
            pending.get("user_text", ""),
            model_id=pending.get("model_id"),
            device=device,
        )
        return result

    except asyncio.CancelledError:
        logger.info(f"Agent task cancelled for session {session_id}")
        _store_stopped(user, session_id, entries, device)
        set_session_status(user.id, session_id, "idle")
        raise
    except Exception as e:
        logger.error(f"Error in background selection resume loop for session {session_id}: {e}", exc_info=True)
        _store_stopped(user, session_id, entries, device)
        set_session_status(user.id, session_id, "error")
        save_session_debug(user.id, session_id, error_context=traceback.format_exc(), agent=agent())
        raise e
