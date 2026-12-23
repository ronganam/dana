"""Words on the screen while the user is still talking (docs/configuration.md, "Transcription").

:class:`LiveTranscript` sends one utterance's audio, as it arrives, to a live speech-to-text model
(Gemini's Live API, ``core/llm.py`` :func:`core.llm.live_model`) and hands back the sentence so far.
The text Dana acts on is not this one: once the user stops, the whole recording is transcribed again
(``llm.transcribe``), which is more accurate. This one is shown meanwhile, and used when that call fails.

It never stands in the way: without a connection there are simply no words on the screen.
"""
from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import os
import time
from typing import Any, Awaitable, Callable, Dict, List, Optional, Set

import aiohttp
import litellm

from core import llm, spoken_words, usage
from core.users import User

logger = logging.getLogger(__name__)

URL = ("wss://generativelanguage.googleapis.com/ws/"
       "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent")
URL_ENV = "GEMINI_LIVE_URL"  # another address (the tests' fake)
SAMPLE_RATE = 16000
CHUNK_BYTES = 3200  # 100 ms
CONNECT_SECONDS = 5.0
# How long the last words may take after the end of the audio.
FINAL_SECONDS = 4.0
# What the model counts for a second of audio, for a session that ended without telling its usage.
TOKENS_PER_SECOND = 25

# The sessions running now (a task nobody holds can be collected before it ends).
_running: Set["asyncio.Task[None]"] = set()

OnWords = Callable[[str], Awaitable[None]]


class LiveTranscript:
    """One utterance: :meth:`feed` its 16 kHz mono PCM16, :meth:`end` it, then maybe read :meth:`text`.
    ``on_words`` gets the whole sentence so far each time it changes, until :meth:`end`."""

    def __init__(self, user: User, model: str, on_words: OnWords, *, source: str = "app") -> None:
        self._user, self._model, self._on_words, self._source = user, model, on_words, source
        self._audio: "asyncio.Queue[Optional[bytes]]" = asyncio.Queue()
        self._bytes = 0
        self._ended = False
        self._said: List[str] = []   # finished pieces
        self._interim = ""           # the piece being said
        self._shown = ""
        self._tokens = {"in": 0, "out": 0}
        self._started = time.perf_counter()
        self._task = asyncio.create_task(self._run())
        _running.add(self._task)
        self._task.add_done_callback(_running.discard)

    def feed(self, pcm: bytes) -> None:
        if not self._ended:
            self._bytes += len(pcm)
            self._audio.put_nowait(bytes(pcm))

    def end(self) -> None:
        """The user stopped talking: no more words are shown; the last ones can be read with :meth:`text`."""
        if not self._ended:
            self._ended = True
            self._audio.put_nowait(None)
            # The model says when it is done; one that never does is let go.
            asyncio.get_running_loop().call_later(FINAL_SECONDS + 1, self._task.cancel)

    @property
    def words(self) -> str:
        """What was understood so far."""
        return " ".join(p.strip() for p in (*self._said, self._interim) if p.strip())

    async def text(self, timeout: float = FINAL_SECONDS) -> str:
        """The utterance's text once the model finished it (or what there is after ``timeout``)."""
        self.end()
        await asyncio.wait({self._task}, timeout=timeout)
        return self.words

    async def close(self) -> None:
        """Let go of the connection."""
        self._ended = True
        self._task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self._task

    async def _run(self) -> None:
        connected, error = False, ""
        try:
            words = await spoken_words.for_user(self._user)
            timeout = aiohttp.ClientTimeout(total=None, sock_connect=CONNECT_SECONDS)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.ws_connect(os.getenv(URL_ENV) or URL,
                                              headers={"x-goog-api-key": os.getenv("GEMINI_API_KEY", "")}) as ws:
                    await ws.send_json({"setup": {
                        "model": "models/" + self._model.split("/", 1)[-1],
                        "generationConfig": {"responseModalities": ["TEXT"]},
                        "inputAudioTranscription": llm.speech_config(self._user, words),
                        # The app says when the user starts and stops; a pause to think ends nothing.
                        "realtimeInputConfig": {"automaticActivityDetection": {"disabled": True}},
                    }})
                    first = await asyncio.wait_for(ws.receive(), CONNECT_SECONDS)
                    if "setupComplete" not in _message(first):
                        raise ConnectionError(f"refused ({getattr(ws, 'close_code', None)})")
                    connected = True
                    sender = asyncio.create_task(self._send(ws))
                    try:
                        await self._read(ws)
                    finally:
                        sender.cancel()
                        await asyncio.gather(sender, return_exceptions=True)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            error = type(e).__name__
            logger.warning(f"Live transcript with {self._model} stopped: {error}: {str(e)[:200]}")
        finally:
            if connected:
                self._count(error)

    async def _send(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        await ws.send_json({"realtimeInput": {"activityStart": {}}})
        while (pcm := await self._audio.get()) is not None:
            for i in range(0, len(pcm), CHUNK_BYTES):
                await ws.send_json({"realtimeInput": {"audio": {
                    "data": base64.b64encode(pcm[i:i + CHUNK_BYTES]).decode("ascii"),
                    "mimeType": f"audio/pcm;rate={SAMPLE_RATE}"}}})
        await ws.send_json({"realtimeInput": {"activityEnd": {}}})

    async def _read(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        async for msg in ws:
            data = _message(msg)
            used = data.get("usageMetadata") or {}
            self._tokens["in"] += int(used.get("promptTokenCount") or 0)
            self._tokens["out"] += int(used.get("responseTokenCount") or 0)
            content = data.get("serverContent") or {}
            if "interimInputTranscription" in content:
                self._interim = str(content["interimInputTranscription"].get("text") or "")
            if "inputTranscription" in content:
                self._said.append(str(content["inputTranscription"].get("text") or ""))
                self._interim = ""
            if self.words != self._shown and not self._ended:
                self._shown = self.words
                await self._on_words(self._shown)
            if self._ended and (content.get("generationComplete") or content.get("turnComplete")):
                return

    def _count(self, error: str) -> None:
        seconds = self._bytes / (2 * SAMPLE_RATE)
        tokens_in = self._tokens["in"] or int(seconds * TOKENS_PER_SECOND)
        price: Dict[str, Any] = litellm.model_cost.get(self._model) or {}
        cost = None
        if price:
            per_in = price.get("input_cost_per_audio_token") or price.get("input_cost_per_token") or 0
            cost = tokens_in * per_in + self._tokens["out"] * (price.get("output_cost_per_token") or 0)
        usage.record(kind="transcribe", purpose="voice_transcript", source=self._source, model=self._model.split("/", 1)[-1],
                     provider=self._model.split("/", 1)[0], input_tokens=tokens_in, output_tokens=self._tokens["out"],
                     units=round(seconds, 1), cost=cost, ms=int((time.perf_counter() - self._started) * 1000),
                     ok=not error, error=error, user_id=self._user.id)


def _message(msg: aiohttp.WSMessage) -> Dict[str, Any]:
    if msg.type not in (aiohttp.WSMsgType.TEXT, aiohttp.WSMsgType.BINARY):
        return {}
    data = json.loads(msg.data)
    return data if isinstance(data, dict) else {}


def start(user: User, on_words: OnWords, *, source: str = "app") -> Optional[LiveTranscript]:
    """The live transcript of an utterance that begins now; None when no live model is there to use."""
    model = llm.live_model()
    return LiveTranscript(user, model, on_words, source=source) if model else None
