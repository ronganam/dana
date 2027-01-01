"""One call from upload to ready, as its owner.

Flow for an upload (``POST /api/calls/upload``, addons/phone/calls/upload.py):

1. The server stores the audio and inserts a ``phone_calls`` row of the
   request's user with ``status='processing'`` and answers right away (202).
2. :func:`schedule_processing` runs :func:`process_call` in the background,
   as the call's owner (``users.acting_as``: usage rows are theirs):
   transcribe (audio inline; who said what: addons/phone/calls/speakers.py) → ``analysis.analyze_transcript``
   (one structured model call, with the owner's own context) →
   :func:`apply_analysis` (stores it, turns the owner's action items into
   ``call_suggestions`` and the rest into open loops: addons/phone/loops.py)
   → people linking and the pop-up to the owner's phone; the first analysis
   of a call is emitted as ``phone.call.ended`` (addons/phone/event_types.py)
   and closes the owner's open loops with that person (``loops.on_call``).
3. Clients poll ``GET /api/calls/{id}`` until ``status`` is ``ready``/``failed``
   and show the pending suggestions (welcome area, Debrief screen).

``CALL_PROCESSING_CONCURRENCY`` calls are processed at once for the whole
server. Calls left in ``processing`` by a restart resume at startup, per user
with ``phone`` (:func:`resume_unfinished`). A server without a transcription
model fails the call with :data:`NO_TRANSCRIPTION_MODEL`; while the monthly
budget pauses background work, with :data:`BUDGET_PAUSED` (both can be analysed
again later).
"""
from __future__ import annotations

import asyncio
import datetime
import json
import logging
import os
from typing import Any, Dict, List, Optional

from core import budget, clock, llm, users
from core.addons import registry
from core.db import connection
from core.users import User
from addons.people import briefs as people_briefs
from addons.phone import event_types, loops
from addons.phone import known as phone_known, popups as phone_popups
from addons.phone.calls import speakers, store as calls_store
from addons.phone.calls.analysis import analyze_transcript
from addons.phone.calls.suggest import replace_pending_suggestions, suggestions_from_analysis
from addons.phone.calls.transcription import audio_duration_seconds, err_text, transcribe_call_audio
from addons.phone.calls.values import (FAILED_TRANSCRIPT_PREFIX, MIN_SUGGESTION_CONFIDENCE, PROCESSING_CONCURRENCY,
                                     transcript_usable)

logger = logging.getLogger(__name__)

# The error of a call that could not be processed for want of a model or of budget (clients show it).
NO_TRANSCRIPTION_MODEL = "Needs a transcription model: " + llm.UNAVAILABLE_HINT.split(": ", 1)[1]
BUDGET_PAUSED = "Waiting: background work is paused by this month's budget; analyze it again later"

_processing = asyncio.Semaphore(PROCESSING_CONCURRENCY)
_scheduled: set = set()
# call id → the instructions of an analysis asked for while the call was still being worked on: run after it.
_again: Dict[str, str] = {}
_tasks: set = set()


# A recording older than this (a backlog of past calls, one recovered late) makes only suggestions
# for what is still ahead (docs/calls.md, "Suggestions").
CALL_SUGGESTIONS_MAX_AGE_DAYS = float(os.getenv("CALL_SUGGESTIONS_MAX_AGE_DAYS", "3"))


def recent_call(call: Dict[str, Any], hours: float) -> Optional[datetime.datetime]:
    """When a call of the last ``hours`` happened; None for a backfill or a recording recovered days later."""
    when = calls_store.parse_call_time(str(call.get("call_timestamp") or call.get("when") or ""))
    return when if when is not None and clock.now() - when <= datetime.timedelta(hours=hours) else None


def apply_analysis(user: User, call_id: str, analysis: Dict[str, Any], *, replace_text: bool = True,
                   create_suggestions: bool = True, only_future: bool = False) -> int:
    """Store an analysis on ``user``'s call; returns the number of suggestions made (0: not their call)."""
    with connection() as conn:
        row = conn.execute("SELECT * FROM phone_calls WHERE id = ? AND user_id = ?", (call_id, user.id)).fetchone()
        if not row:
            return 0
        call = calls_store.call_dict(row)
        sets = ["analysis = ?", "labels = ?", "importance = ?", "status = 'ready'", "error = NULL"]
        params: List[Any] = [json.dumps(analysis, ensure_ascii=False), json.dumps(analysis.get("labels") or []),
                             analysis.get("importance") or "normal"]
        if analysis.get("project_id"):
            sets.append("project_id = ?")
            params.append(analysis["project_id"])
        if replace_text:
            sets += ["title = ?", "summary = ?"]
            params += [analysis.get("title") or row["title"], analysis.get("summary") or row["summary"]]
        params.append(call_id)
        # scoped: the user's call, checked above (id AND user_id)
        conn.execute(f"UPDATE phone_calls SET {', '.join(sets)} WHERE id = ?", params)
        count = 0
        if create_suggestions:
            count = replace_pending_suggestions(conn, user, call_id, suggestions_from_analysis(
                user, call, analysis, only_future=only_future))
        conn.commit()
    if create_suggestions and not only_future:
        loops.from_call(user, call, analysis, MIN_SUGGESTION_CONFIDENCE)
    return count


async def process_call(call_id: str, *, custom_instructions: Optional[str] = None) -> None:
    """Transcribe (if needed) and analyse one call, as its owner. Never raises."""
    async with _processing:
        try:
            owner = calls_store.owner_of(call_id)
            if owner is None:
                return
            with users.acting_as(owner):
                await _process(owner, call_id, custom_instructions)
        except budget.Paused:
            logger.info(f"Call {call_id} waits: background work is paused by the monthly budget")
            try:
                calls_store.set_status(call_id, "failed", BUDGET_PAUSED)
            except Exception:
                pass
        except Exception as e:
            logger.error(f"Processing call {call_id} failed: {e}", exc_info=True)
            try:
                calls_store.set_status(call_id, "failed", str(e)[:500])
            except Exception:
                pass
        finally:
            _scheduled.discard(call_id)
    if call_id in _again:
        instructions = _again.pop(call_id)
        schedule_processing(call_id, instructions)
        calls_store.set_status(call_id, "processing")


async def _process(owner: User, call_id: str, custom_instructions: Optional[str]) -> None:
    row = calls_store.get_row(owner, call_id)
    if not row:
        return
    call = calls_store.call_dict(row)
    path = calls_store.audio_path(row)
    have_audio = os.path.exists(path)

    if have_audio and not int(row["duration_seconds"] or 0):
        dur = await asyncio.to_thread(audio_duration_seconds, path)
        if dur:
            call["duration_seconds"] = dur
            calls_store.set_status(call_id, "processing", None, duration_seconds=dur)

    transcript = kept = row["transcript"] or ""
    # Asked for again: a transcript from before Dana told the voices apart is made anew while the recording is there.
    unnamed = (custom_instructions is not None and not speakers.is_named(transcript)
               and bool(llm.speaker_model("call_transcript")))
    if have_audio and (unnamed or not transcript_usable(transcript)):
        mime = row["mime_type"] or "audio/mp4"
        if mime in ("audio/*", "application/octet-stream", "audio/m4a", "audio/x-m4a"):
            mime = "audio/mp4"
        try:
            transcript = await transcribe_call_audio(path, mime, int(call.get("duration_seconds") or 0),
                                                     ref=f"call:{call_id}", call=call)
        except llm.TranscriptionUnavailable:
            logger.warning(f"Call {call_id} not transcribed: the server has no transcription model")
            calls_store.set_status(call_id, "failed", NO_TRANSCRIPTION_MODEL,
                                   title=row["title"] if row["title"] and row["title"] != "Processing…"
                                   else f"Call with {call['contact']}")
            return
        except budget.Paused:
            raise
        except Exception as e:
            logger.error(f"Transcription failed for call {call_id}: {err_text(e)}")
            transcript = f"{FAILED_TRANSCRIPT_PREFIX}: {err_text(e)}]"
        if transcript_usable(kept) and not transcript_usable(transcript):
            transcript = kept
        with connection() as conn:
            # scoped: calls_store.get_row(owner, call_id) checked above
            conn.execute("UPDATE phone_calls SET transcript = ? WHERE id = ?", (transcript, call_id))
            conn.commit()

    if not transcript_usable(transcript):
        who = call["contact"]
        calls_store.set_status(call_id, "failed", "No speech in the recording" if not transcript.strip()
                               else transcript[:300],
                               title=row["title"] if row["title"] and row["title"] != "Processing…" else f"Call with {who}",
                               summary="No summary available (audio is silent, empty, or transcription failed).")
        return

    instructions = custom_instructions if custom_instructions is not None else (row["instructions"] or "")
    analysis = await analyze_transcript(owner, transcript, call, custom_instructions=instructions)
    # An old recording (a backlog, one recovered days later) keeps only suggestions still ahead of us:
    # nothing on Now about what was already due back then.
    count = apply_analysis(owner, call_id, analysis,
                           only_future=not recent_call(call, CALL_SUGGESTIONS_MAX_AGE_DAYS * 24))
    if count:
        # Already known (an open task, a pending or just-dismissed suggestion)? (addons/phone/known.py)
        count = await phone_known.screen(owner, call_id)
    logger.info(f"Call {call_id} analysed: labels={analysis['labels']} suggestions={count}")
    if not row["analysis"]:
        event_types.announce_call(owner, call_id)
        if recent_call(call, CALL_SUGGESTIONS_MAX_AGE_DAYS * 24):
            loops.on_call(owner, call)
            # "I'll write to them now": it may be written before the call was understood.
            for hook in registry.providers("recheck_promises", owner):
                await hook.func(owner, call["when"])
    people_briefs.after_call(owner, call_id)
    ended = recent_call(call, phone_popups.SUGGESTION_POPUP_MAX_AGE_HOURS)
    if count and ended:
        await phone_popups.announce_suggestions(owner, call_id, call["contact"], ended)


def schedule_processing(call_id: str, custom_instructions: Optional[str] = None) -> bool:
    """Run :func:`process_call` in the background (once per call at a time)."""
    if call_id in _scheduled:
        return False
    _scheduled.add(call_id)
    task = asyncio.create_task(process_call(call_id, custom_instructions=custom_instructions))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return True


def request_reanalysis(user: User, call_id: str, custom_instructions: str) -> None:
    """Re-run the analysis of ``user``'s call in the background (re-transcribing
    first when the stored transcript is unusable, or does not say who said
    what, and the audio still exists).

    Raises:
        LookupError: not their call.
        ValueError: the call has no transcript or audio to analyze.
    """
    row = calls_store.get_row(user, call_id)
    if not row:
        raise LookupError("Call recording not found")
    if not transcript_usable(row["transcript"]) and not calls_store.audio_available(row):
        raise ValueError("Call has no transcript or audio to analyze.")
    calls_store.update_fields(user, call_id, {"status": "processing", "error": None,
                                              "instructions": custom_instructions})
    if not schedule_processing(call_id, custom_instructions=custom_instructions):
        _again[call_id] = custom_instructions


def resume_unfinished(user: User) -> int:
    """Re-queue ``user``'s calls left in 'processing' by a restart."""
    with connection() as conn:
        ids = [r["id"] for r in conn.execute("SELECT id FROM phone_calls WHERE status = 'processing' AND user_id = ?",
                                             (user.id,)).fetchall()]
    for cid in ids:
        schedule_processing(cid)
    if ids:
        logger.info(f"Resumed processing of {len(ids)} call(s) for user {user.id}")
    return len(ids)
