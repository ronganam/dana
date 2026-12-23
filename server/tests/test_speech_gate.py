"""Speech meant for Dana and the input metadata of every message (core/speech.py, core/session_runner.py
``start_agent_task`` / ``start_ignored_message``, core/thread.py's message fields, core/assistant_api.py).

Through the real aiohttp handlers, session runner and agent loop; the model (a scripted LiteLLM
stream), the speech check's fast model (``core.llm.complete_json``) and transcription are faked.

Covers: a typed message is never checked, nor one said into a microphone the user opened (phone, watch,
web); a spoken one from the tablet or the TV, whose microphone opens by itself (sent as text from the device, or audio the
server transcribes) the check doubts runs nothing (no model call, no tool, no write), keeps an open
approval open and stays in the thread marked ignored with its input and surface, out of the model's
view, with an ``ignored`` event naming it; a short follow-up passes with the previous turn in the
check's prompt; a failing check lets the message through; "Run it anyway" answers it at the end of
the thread without a check, filed in Usage under its surface and voice; another user's ignored
message answers 404; an ordinary session does not keep a doubtful message; Telegram voice notes
are not checked; the thread's wire form (tests/fixtures/thread_web.json).

Run: bin/test test_speech_gate  (WRITE_WEB_FIXTURE=1 rewrites the fixture from the code)
"""

import asyncio
import json
import os
import time
from typing import Any, Dict, List

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("speech_gate_test")
os.environ["API_TOKEN"] = "speech-gate-test-env-token"  # a test value: with it set, Bearer tokens decide the user
os.environ.pop("SHORTCUTS", None)

import aiohttp  # noqa: E402
import litellm  # noqa: E402
from aiohttp import web  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402
from litellm.types.utils import (ChatCompletionDeltaToolCall, Delta, Function,  # noqa: E402
                                 ModelResponseStream, StreamingChoices)

from core import db, users  # noqa: E402

db.migrate()
users.bootstrap()

from core import assistant_api, llm, session, session_runner, sessions_api, thread, usage  # noqa: E402
from core.agent import AgentOrchestrator  # noqa: E402
from core.auth import setup_auth  # noqa: E402
from core.runs import runs  # noqa: E402
from addons.essentials.addon import addon as essentials_addon  # noqa: E402

FIXTURE = testenv.FIXTURES / "thread_web.json"
failures = 0


def check(name: str, cond: object, detail: object = "") -> None:
    global failures
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))
    failures += 0 if cond else 1


ROBIN = users.first_admin()
GAL = users.create("Gal Cohen")
ROBIN_TOKEN, _ = users.issue_token(ROBIN.id, "test robin")
GAL_TOKEN, _ = users.issue_token(GAL.id, "test gal")


def auth(token: str) -> Dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# --- Test tools ----------------------------------------------------------------------

SENT: List[str] = []
SOURCES: List[str] = []


@essentials_addon.tool(name="zz_gate_send", is_write=True, confirm=True)
async def zz_gate_send(conn, text: str) -> str:
    """Send a message to someone (asks first).

    Args:
        text: What to send.
    """
    SENT.append(text)
    return "sent"


@essentials_addon.tool(name="zz_gate_source")
async def zz_gate_source(conn) -> str:
    """Say what this run is filed under."""
    SOURCES.append(usage.attribution()["source"])
    return "ok"


# --- Fakes ---------------------------------------------------------------------------

def text_chunk(text: str) -> ModelResponseStream:
    return ModelResponseStream(model="fake", choices=[StreamingChoices(
        index=0, delta=Delta(content=text), finish_reason="stop")])


def tool_chunk(call_id: str, name: str, args: Dict[str, Any]) -> ModelResponseStream:
    return ModelResponseStream(model="fake", choices=[StreamingChoices(index=0, delta=Delta(
        content=None, tool_calls=[ChatCompletionDeltaToolCall(
            id=call_id, index=0, type="function", function=Function(name=name, arguments=json.dumps(args)))]),
        finish_reason="tool_calls")])


class FakeAgentLLM:
    def __init__(self) -> None:
        self.scripts: List[List[Any]] = []
        self.calls: List[Dict[str, Any]] = []

    def load(self, *scripts: List[Any]) -> None:
        self.scripts = list(scripts)

    async def acompletion(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        script = self.scripts.pop(0)

        async def gen():
            for item in script:
                yield item
        return gen()


AGENT = FakeAgentLLM()
litellm.acompletion = AGENT.acompletion
session_runner.set_agent(AgentOrchestrator(model="gemini/server-default"))

CHECKS: List[Dict[str, Any]] = []
VERDICTS: List[Any] = []


async def fake_complete_json(prompt: str, schema: Dict[str, Any], **kwargs: Any) -> Dict[str, Any]:
    assert kwargs.get("purpose") == "speech_check", kwargs
    llm._call(kwargs["purpose"], kwargs.get("job"))  # the real model lookup: an unknown job raises (KeyError)
    CHECKS.append({"prompt": prompt, **kwargs})
    verdict = VERDICTS.pop(0)
    if isinstance(verdict, Exception):
        raise verdict
    return {"for_assistant": verdict, "reason": "sounds like a conversation" if verdict != "yes" else "a command"}


llm.complete_json = fake_complete_json


async def fake_transcribe(audio: bytes, mime: str, **kwargs: Any) -> str:
    return audio.decode()


llm.transcribe = fake_transcribe


# --- Helpers -------------------------------------------------------------------------

async def read_sse(response: Any, max_seconds: float = 15.0) -> List[Dict[str, Any]]:
    frames, buffer = [], ""
    deadline = time.monotonic() + max_seconds
    while time.monotonic() < deadline:
        try:
            chunk = await asyncio.wait_for(response.content.readany(), timeout=deadline - time.monotonic())
        except asyncio.TimeoutError:
            break
        if not chunk:
            break
        buffer += chunk.decode()
        while "\n\n" in buffer:
            block, buffer = buffer.split("\n\n", 1)
            data = [ln[5:].strip() for ln in block.splitlines() if ln.startswith("data:")]
            if data:
                frames.append(json.loads("".join(data)))
    return frames


async def say(client: TestClient, token: str, body: Dict[str, Any], path: str = "/api/assistant/message") -> List[Dict[str, Any]]:
    res = await client.post(path, json=body, headers=auth(token))
    assert res.status == 200, (res.status, await res.text())
    return await read_sse(res)


def kinds(frames: List[Dict[str, Any]]) -> List[str]:
    return [f["type"] for f in frames]


def state_of(frames: List[Dict[str, Any]]) -> Dict[str, Any]:
    return next(f["state"] for f in reversed(frames) if f["type"] == "state")


def user_rows(user: users.User) -> List[Dict[str, Any]]:
    return [e for e in thread.display_page(user.id, limit=300)["entries"] if e.get("role") == "user"]


def model_texts(user: users.User, session_id: str = "main") -> List[str]:
    return [m.get("content") for m in session.get_history(user.id, session_id) if m.get("role") == "user"]


# --- Tests ---------------------------------------------------------------------------

async def test_typed_and_doubtful(client: TestClient) -> None:
    AGENT.load([text_chunk("Done.")])
    frames = await say(client, ROBIN_TOKEN, {"session_id": "main", "message": "turn on the hall light",
                                             "input": "typed", "surface": "app", "device": "phone"})
    rows = user_rows(ROBIN)
    check("typed: never checked; the model answers", not CHECKS and len(AGENT.calls) == 1 and "final" in kinds(frames))
    check("typed: input and surface stored on the thread message, not sent to the model",
          rows[-1].get("input") == "typed" and rows[-1].get("surface") == "app"
          and all("input" not in m and "surface" not in m for m in AGENT.calls[0]["messages"]), rows[-1])

    # An approval waits; then the room's TV is picked up.
    AGENT.load([tool_chunk("c1", "zz_gate_send", {"text": "hi"})])
    await say(client, ROBIN_TOKEN, {"session_id": "main", "message": "text Gal hi", "surface": "app"})
    check("setup: an approval is open", session.get_pending(ROBIN.id, "main") is not None)
    calls = len(AGENT.calls)
    VERDICTS.append("no")
    frames = await say(client, ROBIN_TOKEN, {"session_id": "main", "message": "and the weather tomorrow in the north",
                                             "input": "spoken", "surface": "tv", "device": "tv"})
    ignored = [f for f in frames if f["type"] == "ignored"]
    rows = user_rows(ROBIN)
    check("doubtful speech: checked once, with the fast model's purpose", len(CHECKS) == 1
          and CHECKS[0]["purpose"] == "speech_check" and "and the weather tomorrow" in CHECKS[0]["prompt"])
    check("doubtful speech: no model call, no tool, no write", len(AGENT.calls) == calls and not SENT)
    check("doubtful speech: an ignored event names the stored message", len(ignored) == 1
          and ignored[0]["text"] == "and the weather tomorrow in the north"
          and ignored[0]["message_seq"] == rows[-1]["seq"] and ignored[0]["reason"], ignored)
    check("doubtful speech: kept in the thread, marked ignored, with input and surface",
          rows[-1].get("ignored") is True and rows[-1]["input"] == "spoken" and rows[-1]["surface"] == "tv"
          and rows[-1]["device"] == "tv", rows[-1])
    check("doubtful speech: the model's view leaves it out",
          "and the weather tomorrow in the north" not in model_texts(ROBIN))
    state = state_of(frames)
    last = [m for m in state["messages"] if m.get("isUser")][-1]
    check("doubtful speech: the state payload shows it ignored, with seq / input / surface",
          last.get("ignored") is True and last.get("seq") == rows[-1]["seq"] and last.get("input") == "spoken"
          and last.get("surface") == "tv", last)
    check("doubtful speech: the open approval stays open", session.get_pending(ROBIN.id, "main") is not None
          and state["status"] == "waiting_approval" and state.get("pending_approval"), state["status"])
    global IGNORED_SEQ, FIXTURE_FRAMES
    IGNORED_SEQ = rows[-1]["seq"]
    FIXTURE_FRAMES = frames


IGNORED_SEQ = 0
FIXTURE_FRAMES: List[Dict[str, Any]] = []


async def test_follow_up_and_failure(client: TestClient) -> None:
    AGENT.load([text_chunk("Volume up.")])
    await say(client, ROBIN_TOKEN, {"session_id": "main", "message": "turn the tv volume up", "surface": "app"})
    VERDICTS.append("yes")
    AGENT.load([text_chunk("Again: volume up.")])
    frames = await say(client, ROBIN_TOKEN, {"session_id": "main", "message": "again", "input": "spoken",
                                             "surface": "tablet", "device": "tablet"})
    prompt = CHECKS[-1]["prompt"]
    check("short follow-up: the check sees the previous turn", "turn the tv volume up" in prompt
          and "Volume up." in prompt and "again" in prompt, prompt[-600:])
    check("short follow-up: passes and the model answers", "final" in kinds(frames) and "ignored" not in kinds(frames))
    check("short follow-up: stored spoken from the tablet, not ignored",
          user_rows(ROBIN)[-1].get("input") == "spoken" and user_rows(ROBIN)[-1].get("surface") == "tablet"
          and not user_rows(ROBIN)[-1].get("ignored"))

    VERDICTS.append(RuntimeError("no fast model"))
    AGENT.load([text_chunk("It is 10:00.")])
    frames = await say(client, ROBIN_TOKEN, {"session_id": "main", "message": "what time is it", "input": "spoken",
                                             "device": "tablet"})  # an older app names no surface
    check("a failing check lets the message through", "final" in kinds(frames) and "ignored" not in kinds(frames))

    VERDICTS.append("no")
    res = await client.post("/api/assistant/voice?session_id=main&surface=tablet&device=tablet",
                            data={"audio": b"so I told her we'd see"}, headers=auth(ROBIN_TOKEN))
    frames = await read_sse(res)
    check("server-transcribed voice: checked the same way; ignored, surface tablet",
          kinds(frames)[:2] == ["run_start", "transcription"] and "ignored" in kinds(frames)
          and user_rows(ROBIN)[-1].get("ignored") is True and user_rows(ROBIN)[-1].get("surface") == "tablet",
          kinds(frames))


async def test_run_anyway(client: TestClient) -> None:
    res = await client.post("/api/assistant/run_anyway", json={"session_id": "main", "seq": IGNORED_SEQ},
                            headers=auth(GAL_TOKEN))
    check("run anyway: another user's ignored message answers 404", res.status == 404, res.status)
    checks = len(CHECKS)
    AGENT.load([tool_chunk("c2", "zz_gate_source", {})], [text_chunk("Cloudy in the north.")])
    frames = await say(client, ROBIN_TOKEN, {"session_id": "main", "seq": IGNORED_SEQ}, path="/api/assistant/run_anyway")
    rows = user_rows(ROBIN)
    check("run anyway: no check, the model answers", len(CHECKS) == checks and "final" in kinds(frames), kinds(frames))
    check("run anyway: the message moved to the end, same words / input / surface, no longer ignored",
          rows[-1]["content"] == "and the weather tomorrow in the north" and rows[-1]["seq"] != IGNORED_SEQ
          and rows[-1].get("input") == "spoken" and rows[-1].get("surface") == "tv" and not rows[-1].get("ignored")
          and all(r["seq"] != IGNORED_SEQ for r in rows), rows[-1])
    check("run anyway: the model sees it now", "and the weather tomorrow in the north" in model_texts(ROBIN))
    check("run anyway: filed in Usage under its surface and voice", SOURCES == ["tv/spoken"], SOURCES)
    check("run anyway: the earlier open approval counted as declined (a new message), never sent",
          session.get_pending(ROBIN.id, "main") is None and not SENT)
    res = await client.post("/api/assistant/run_anyway", json={"session_id": "main", "seq": rows[-1]["seq"]},
                            headers=auth(ROBIN_TOKEN))
    check("run anyway: a message that was not ignored answers 404", res.status == 404)
    check("Gal's thread is untouched", user_rows(GAL) == [])


async def test_other_surfaces() -> None:
    VERDICTS.append("no")
    res_frames: List[Dict[str, Any]] = []
    run = session_runner.start_agent_task(GAL, "s_voice", "uh huh sure", input="spoken", surface="tv")
    await run.task
    res_frames = [e for e in run.events if e["type"] == "ignored"]
    check("ordinary session: a doubtful message is not kept; the event has no message_seq",
          len(res_frames) == 1 and res_frames[0]["message_seq"] is None and session.get_history(GAL.id, "s_voice") == [],
          res_frames)
    checks = len(CHECKS)
    AGENT.load([text_chunk("Noted.")])
    run = session_runner.start_agent_task(GAL, "tg_5", "remind me at five", is_voice=True, device="telegram",
                                          surface="telegram")
    await run.task
    check("Telegram voice notes are sent on purpose: not checked", len(CHECKS) == checks
          and model_texts(GAL, "tg_5") == ["remind me at five"])
    for surface, device in (("overlay", "phone"), ("app", "phone"), ("call_card", "phone"), ("watch", "watch"),
                            ("web", "web"), ("", "phone"), ("", "")):
        AGENT.load([text_chunk("Two things.")])
        run = session_runner.start_agent_task(GAL, "s_pressed", "I'm off to bed, anything I should know?",
                                              input="spoken", surface=surface, device=device)
        await run.task
        check(f"a microphone opened by hand ({surface or '-'}, {device or '-'}): runs, not checked",
              len(CHECKS) == checks and "final" in kinds(run.events) and "ignored" not in kinds(run.events))
    check("usage source: surface, else device, else app; /spoken for voice",
          session_runner.usage_source("phone", "overlay", "spoken") == "overlay/spoken"
          and session_runner.usage_source("phone", "", "typed") == "phone"
          and session_runner.usage_source("", "", "typed") == "app")


def _stable(value: Any) -> Any:
    """The fixture without per-run values (times, run ids)."""
    if isinstance(value, dict):
        return {k: (0 if k == "ts" else _stable(v)) for k, v in value.items() if k not in ("run_id", "context_expires_at")}
    if isinstance(value, list):
        return [_stable(v) for v in value]
    return value


def test_fixture() -> None:
    ignored = next(f for f in FIXTURE_FRAMES if f["type"] == "ignored")
    state = state_of(FIXTURE_FRAMES)
    data = _stable({"ignored_event": {k: v for k, v in ignored.items() if k != "seq"},
                    "state_messages": [m for m in state["messages"] if m.get("isUser")]})
    if os.environ.get("WRITE_WEB_FIXTURE"):
        FIXTURE.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    on_disk = json.loads(FIXTURE.read_text(encoding="utf-8"))
    check("fixture: tests/fixtures/thread_web.json is what the server sends (WRITE_WEB_FIXTURE=1 rewrites it)",
          on_disk == data, json.dumps(data)[:400])


async def main() -> None:
    app = web.Application()
    setup_auth(app)
    assistant_api.setup(app)
    sessions_api.setup(app)
    async with TestClient(TestServer(app)) as client:
        await test_typed_and_doubtful(client)
        await test_follow_up_and_failure(client)
        await test_run_anyway(client)
    await test_other_surfaces()
    test_fixture()


asyncio.run(main())
print(f"\n{'All passed' if not failures else f'{failures} FAILED'}")
raise SystemExit(1 if failures else 0)
