"""End-to-end check of live assistant streaming.

Drives the real aiohttp handlers, the real session runner and the real ReAct
loop. Only the LLM is faked: ``litellm.acompletion`` returns a scripted stream
of genuine LiteLLM chunk objects, so ``stream_chunk_builder`` and the agent's
delta handling run for real.

Covers: event order and seq numbering, reasoning/text deltas, tool_call
announcements, parallel read-only tools, model selection (and that resumes keep
the chosen model), reattach after a dropped connection, busy sessions (409),
approval of a confirm tool, a changing tool that runs at once with its undo id
on tool_end and in the closing state (and the Undo endpoint reversing it),
mid-stream retry, cancellation, the voice WebSocket, and the model catalog
endpoint.

Run: bin/test test_run_stream
"""

import asyncio
import json
import os
import sys
import time

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("run_stream_test")
os.environ["DANA_INSECURE_DEV"] = "1"  # no API_TOKEN: local development, a request without credentials is the first admin

import litellm
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from litellm.types.utils import (ChatCompletionDeltaToolCall, Delta, Function,
                                 ModelResponseStream, StreamingChoices)

from core import db, session_runner, users
db.migrate()
users.bootstrap()
from core import assistant_api, sessions_api
from core.agent import AgentOrchestrator
from core.auth import setup_auth
from core.runs import runs as _runs
from core.session import get_history, pop_pending
from addons.essentials.addon import addon as essentials_addon  # every user has it: the test tools go there

OWNER = users.first_admin()  # no API_TOKEN: a request without credentials is the first admin


class _OwnerRuns:
    """The first admin's view of the run manager (runs are per user)."""

    def is_running(self, session_id):
        return _runs.is_running(OWNER.id, session_id)


runs = _OwnerRuns()

results = []


def check(name, condition, detail=""):
    results.append((name, bool(condition)))
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f" — {detail}" if detail and not condition else ""))


# --- Test tools ---------------------------------------------------------------

TOOL_DELAY = 0.3
TOOL_SPANS: list = []   # (start, end) of each zz_slow_lookup call, for the parallelism check


@essentials_addon.tool(name="zz_slow_lookup")
async def zz_slow_lookup(conn, query: str) -> str:
    """Look something up slowly.

    Args:
        query: What to look up.
    """
    start = time.monotonic()
    await asyncio.sleep(TOOL_DELAY)
    TOOL_SPANS.append((start, time.monotonic()))
    return f"result for {query}"


SEND_DELAY = CHANGE_DELAY = 0.0   # how long after acting they answer
SENT: list = []   # what zz_write_thing sent


@essentials_addon.tool(name="zz_write_thing", is_write=True, confirm=True)
async def zz_write_thing(conn, value: str) -> str:
    """Send something to someone (asks first).

    Args:
        value: The value to write.
    """
    SENT.append(value)
    await asyncio.sleep(SEND_DELAY)
    return f"wrote {value}"


CHANGED = {"value": None}


@essentials_addon.tool(name="zz_change_thing", is_write=True)
async def zz_change_thing(conn, value: str) -> str:
    """Change something reversibly (runs at once, registers an undo).

    Args:
        value: The new value.
    """
    from core import undo
    previous = CHANGED["value"]
    CHANGED["value"] = value
    undo.record(f"Set the thing to {value}", lambda: CHANGED.update(value=previous), source="zz_change_thing")
    await asyncio.sleep(CHANGE_DELAY)
    return f"set {value}"


@essentials_addon.tool(name="zz_act_outside", acts_outside=True)
async def zz_act_outside(conn, value: str) -> str:
    """Do something outside Dana (a light).

    Args:
        value: What to do.
    """
    await asyncio.sleep(CHANGE_DELAY)
    return f"did {value}"


# --- Fake LLM -----------------------------------------------------------------

def text_chunk(text=None, reasoning=None, finish=None):
    return ModelResponseStream(model="fake", choices=[StreamingChoices(
        index=0, delta=Delta(content=text, reasoning_content=reasoning), finish_reason=finish)])


def tool_chunk(index, call_id, name, args, finish=None):
    return ModelResponseStream(model="fake", choices=[StreamingChoices(
        index=0,
        delta=Delta(content=None, tool_calls=[ChatCompletionDeltaToolCall(
            id=call_id, index=index, type="function", function=Function(name=name, arguments=json.dumps(args)))]),
        finish_reason=finish)])


class FakeLLM:
    """Each acompletion() call pops the next script: a list of chunks, where a
    float means "sleep this long" and an Exception instance means "raise"."""

    def __init__(self):
        self.scripts = []
        self.calls = []

    def load(self, *scripts):
        self.scripts = list(scripts)
        self.calls = []

    async def acompletion(self, **kwargs):
        self.calls.append(kwargs)
        assert kwargs.get("stream") is True, "agent must stream"
        script = self.scripts.pop(0)

        async def gen():
            for item in script:
                if isinstance(item, (int, float)):
                    await asyncio.sleep(item)
                elif isinstance(item, Exception):
                    raise item
                else:
                    yield item
        return gen()


fake = FakeLLM()
litellm.acompletion = fake.acompletion


def answer_script(text_parts, gap=0.0):
    out = []
    for i, part in enumerate(text_parts):
        if gap:
            out.append(gap)
        out.append(text_chunk(part, finish="stop" if i == len(text_parts) - 1 else None))
    return out


TOOLS_THEN_ANSWER = [
    [
        text_chunk(reasoning="Thinking about "),
        text_chunk(reasoning="which lookups to run."),
        # Claude's signed thinking block: sent back within the turn, never stored.
        ModelResponseStream(model="fake", choices=[StreamingChoices(index=0, delta=Delta(
            content=None, thinking_blocks=[{"type": "thinking", "thinking": "plan", "signature": "sig-turn-1"}]))]),
        tool_chunk(0, "call_a", "zz_slow_lookup", {"query": "a"}),
        tool_chunk(1, "call_b", "zz_slow_lookup", {"query": "b"}, finish="tool_calls"),
    ],
    answer_script(["Both ", "lookups ", "done."]),
]


# --- Harness ------------------------------------------------------------------

class _OwnerHistories:
    def __getitem__(self, session_id):
        return get_history(OWNER.id, session_id)


class StubBot:
    """The core's agent for these runs, and the first admin's stored histories."""

    def __init__(self):
        session_runner.set_agent(AgentOrchestrator(model="gemini/server-default"))
        self.user_histories = _OwnerHistories()


def build_app(bot):
    app = web.Application()
    setup_auth(app)
    app.router.add_get("/api/assistant/models", assistant_api.assistant_models_api)
    app.router.add_post("/api/assistant/message", assistant_api.assistant_message_api)
    app.router.add_post("/api/assistant/approve", assistant_api.assistant_approve_api)
    app.router.add_get("/api/assistant/voice_stream", assistant_api.assistant_voice_stream_api)
    app.router.add_get("/api/sessions/{session_id}", sessions_api.get_session_detail_api)
    app.router.add_get("/api/sessions/{session_id}/stream", sessions_api.session_stream_api)
    from core import actions_api
    actions_api.setup(app)  # POST /api/undo/{id}
    return app


async def read_sse(response, limit=None, max_seconds=20.0, raw_sink=None):
    """Collect SSE payloads; stop after `limit` payloads or at end of stream."""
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
        if raw_sink is not None:
            raw_sink.append(chunk)
        while "\n\n" in buffer:
            block, buffer = buffer.split("\n\n", 1)
            data = [ln[5:].strip() for ln in block.splitlines() if ln.startswith("data:")]
            if data:
                frames.append(json.loads("".join(data)))
                if limit and len(frames) >= limit:
                    return frames
    return frames


def types(frames):
    return [f["type"] for f in frames]


def seqs_ok(frames):
    seqs = [f["seq"] for f in frames if "seq" in f]
    return seqs == list(range(seqs[0], seqs[0] + len(seqs))) if seqs else False


async def wait_idle(session_id, timeout=5.0):
    end = time.monotonic() + timeout
    while runs.is_running(session_id) and time.monotonic() < end:
        await asyncio.sleep(0.02)


# --- Tests --------------------------------------------------------------------

async def test_models(client):
    res = await client.get("/api/assistant/models")
    body = await res.json()
    ids = [m["id"] for m in body["models"]]
    check("models: catalog lists auto/fast/balanced/deep", ids == ["auto", "fast", "balanced", "deep"], str(ids))
    check("models: auto is the default", body["default"] == "auto")


async def test_full_stream(client):
    fake.load(*[list(s) for s in TOOLS_THEN_ANSWER])
    TOOL_SPANS.clear()
    started = time.monotonic()
    res = await client.post("/api/assistant/message",
                            json={"session_id": "s_full", "message": "look up a and b", "model": "balanced"})
    raw = []
    frames = await read_sse(res, raw_sink=raw)
    t = types(frames)
    if os.environ.get("WRITE_GOLDEN"):
        # Fixture for test_web_stream.mjs: real bytes from a real run.
        with open(os.environ["WRITE_GOLDEN"], "wb") as f:
            f.write(b"".join(raw))

    check("stream: starts with run_start", t[0] == "run_start", str(t[:3]))
    check("stream: run_start names the chosen model", frames[0]["model"]["id"] == "balanced")
    check("stream: LLM called with the balanced profile",
          fake.calls[0]["model"] == "anthropic/claude-sonnet-5-5" and fake.calls[0].get("reasoning_effort") == "high",
          str({k: fake.calls[0].get(k) for k in ("model", "reasoning_effort")}))
    check("stream: reasoning streamed as deltas", t.count("reasoning_delta") == 2)
    check("stream: tool_call announced before tool_start",
          t.index("tool_call") < t.index("tool_start"))
    check("stream: both tools announced", t.count("tool_call") == 2 and t.count("tool_start") == 2)
    # The two calls overlap in time when they ran side by side (whatever the
    # request's own overhead on a slow machine).
    overlapped = len(TOOL_SPANS) == 2 and max(s for s, _ in TOOL_SPANS) < min(e for _, e in TOOL_SPANS)
    check("stream: read-only tools ran in parallel", overlapped,
          f"tool spans {[(round(s - started, 2), round(e - started, 2)) for s, e in TOOL_SPANS]}")
    check("stream: answer text streamed in pieces",
          "".join(f["delta"] for f in frames if f["type"] == "text_delta") == "Both lookups done.")
    check("stream: final carries the full reply", any(f["type"] == "final" and f["content"] == "Both lookups done." for f in frames))
    check("stream: run_end then state close the stream", t[-2:] == ["run_end", "state"], str(t[-3:]))
    check("stream: seq numbers are contiguous", seqs_ok(frames))
    state = frames[-1]["state"]
    check("stream: state is idle with no active run", state["status"] == "idle" and state["active_run"] is None)
    msgs = state["messages"]
    check("stream: history has the tool cards and the answer",
          sum(1 for m in msgs if m["toolCall"]) == 2 and msgs[-1]["message"] == "Both lookups done.")
    check("stream: reasoning not stored in history",
          "reasoning_content" not in json.dumps(StubBot().user_histories["s_full"]))
    sent_back = [m for m in fake.calls[1]["messages"] if m.get("role") == "assistant" and m.get("tool_calls")]
    check("stream: the thinking block goes back to the model within the turn",
          bool(sent_back) and "sig-turn-1" in json.dumps(sent_back[-1].get("thinking_blocks")), str(sent_back)[:300])
    from core.agent import TOOLS_KEY_FIELD, _thinking_for
    check("stream: the private tool-list field is never sent",
          TOOLS_KEY_FIELD not in json.dumps([c["messages"] for c in fake.calls], default=str))
    step = {"role": "assistant", "content": None, "thinking_blocks": [{"signature": "s"}], TOOLS_KEY_FIELD: ("a",)}
    check("stream: a step's thinking goes back while the tool list is the same",
          _thinking_for([step], ("a",))[0].get("thinking_blocks") and TOOLS_KEY_FIELD not in _thinking_for([step], ("a",))[0])
    check("stream: and is dropped once the turn loaded more tools (Claude refuses it then)",
          "thinking_blocks" not in _thinking_for([step], ("a", "b"))[0] and step.get("thinking_blocks"))
    check("stream: thinking blocks not stored in history (Claude binds them to this turn's prompt)",
          "sig-turn-1" not in json.dumps(StubBot().user_histories["s_full"]))
    check("stream: read-only tool_end carries an empty undos list",
          all(f.get("undos") == [] for f in frames if f["type"] == "tool_end"))
    check("stream: state carries undos [] and shortcut false",
          state.get("undos") == [] and state.get("shortcut") is False, str({k: state.get(k) for k in ("undos", "shortcut")}))


async def test_reattach(client):
    fake.load([tool_chunk(0, "call_r", "zz_slow_lookup", {"query": "r"}, finish="tool_calls")],
              answer_script(["one ", "two ", "three"], gap=0.15))
    res = await client.post("/api/assistant/message", json={"session_id": "s_re", "message": "go"})
    first = await read_sse(res, limit=3)
    run_id, last = first[0]["run_id"], first[-1]["seq"]
    res.close()  # client drops mid-run
    check("reattach: the run survives the disconnect", runs.is_running("s_re"))

    detail = await (await client.get("/api/sessions/s_re")).json()
    check("reattach: session detail advertises the active run",
          detail["status"] == "running" and detail["active_run"]["run_id"] == run_id)

    res2 = await client.get(f"/api/sessions/s_re/stream?run_id={run_id}&after={last}")
    rest = await read_sse(res2)
    check("reattach: resumes right after the last seen seq", rest[0].get("seq") == last + 1, str(rest[:1]))
    joined = first + rest
    check("reattach: no gaps or duplicates across both connections", seqs_ok(joined))
    check("reattach: ends with run_end + state", types(rest)[-2:] == ["run_end", "state"])

    res3 = await client.get(f"/api/sessions/s_re/stream?run_id={run_id}&after={rest[-2]['seq']}")
    tail = await read_sse(res3)
    check("reattach: a finished run replays only the state frame", types(tail) == ["state"], str(types(tail)))

    res4 = await client.get("/api/sessions/never_ran/stream")
    check("reattach: no run → just the state frame", types(await read_sse(res4)) == ["state"])


async def test_busy(client):
    fake.load(answer_script(["slow ", "answer"], gap=0.4))
    res = await client.post("/api/assistant/message", json={"session_id": "s_busy", "message": "one"})
    await read_sse(res, limit=1)
    res2 = await client.post("/api/assistant/message", json={"session_id": "s_busy", "message": "two"})
    body = await res2.json()
    check("busy: second message while running → 409", res2.status == 409 and body["code"] == "session_busy")
    history = StubBot().user_histories["s_busy"]
    check("busy: rejected message is not added to history",
          [m["content"] for m in history if m["role"] == "user"] == ["one"])
    await read_sse(res)
    await wait_idle("s_busy")


async def test_approval_keeps_model(client):
    fake.load([tool_chunk(0, "call_w", "zz_write_thing", {"value": "x"}, finish="tool_calls")],
              answer_script(["Written."]))
    res = await client.post("/api/assistant/message",
                            json={"session_id": "s_appr", "message": "write x", "model": "deep"})
    frames = await read_sse(res)
    t = types(frames)
    check("approval: suspends with approval_required", "approval_required" in t and "final" not in t)
    run_end = next(f for f in frames if f["type"] == "run_end")
    check("approval: run_end reports waiting_approval", run_end["status"] == "waiting_approval", run_end["status"])

    res2 = await client.post("/api/assistant/approve", json={"session_id": "s_appr", "action": "approve"})
    frames2 = await read_sse(res2)
    t2 = types(frames2)
    check("approval: resume is a new run", frames2[0]["run_id"] != frames[0]["run_id"])
    check("approval: approved tool_end then final",
          "tool_end" in t2 and t2.index("tool_end") < t2.index("final"))
    check("approval: resumed LLM call keeps the deep profile",
          fake.calls[-1]["model"] == "anthropic/claude-opus-5-5", fake.calls[-1]["model"])


def _sent_pairs_ok(kwargs) -> bool:
    """Every tool call in a request is answered in the messages right after it."""
    msgs = kwargs["messages"]
    for i, m in enumerate(msgs):
        ids = [tc["id"] for tc in (m.get("tool_calls") or [])]
        if ids:
            after = []
            for n in msgs[i + 1:]:
                if n.get("role") != "tool":
                    break
                after.append(n["tool_call_id"])
            if sorted(after) != sorted(ids):
                return False
        elif m.get("role") == "tool" and (i == 0 or msgs[i - 1].get("role") not in ("assistant", "tool")):
            return False
    return True


async def test_approval_on_last_step():
    """An approval answered on the step budget's last step still runs the rest of its batch
    (the turn that failed with "tool_use ids were found without tool_result blocks")."""
    agent = AgentOrchestrator(model="gemini/server-default")
    fake.load([tool_chunk(0, "call_w1", "zz_write_thing", {"value": "x"}),
               tool_chunk(1, "call_l1", "zz_slow_lookup", {"query": "q"}, finish="tool_calls")],
              answer_script(["Both done."]))
    with users.acting_as(OWNER):
        r = await agent.run("write x and look up q", [], max_iterations=1)
        check("last step: suspends for the approval", isinstance(r, dict) and r["status"] == "pending_approval")
        r = await agent.resume_run(messages=r["messages"], new_entries=[], iteration=r["iteration"], max_iterations=1,
                                   tool_result_str="wrote x", tool_call_id="call_w1", tool_name="zz_write_thing",
                                   pending_tool_calls=r["pending_tool_calls"])
        check("last step: the rest of the batch ran before the step limit",
              isinstance(r, dict) and r["status"] == "iterations_exceeded"
              and any(m.get("tool_call_id") == "call_l1" for m in r["new_entries"]), str(r)[:300])
        r = await agent.resume_iterations(messages=r["messages"], iteration=r["iteration"], max_iterations=2)
    check("last step: the extended turn finishes", isinstance(r, tuple) and r[0] == "Both done.", str(r)[:200])
    check("last step: every call answered in the request", _sent_pairs_ok(fake.calls[-1]))


async def test_broken_history_repaired():
    """A history stored with a call that never got a result (and a stray result) still works."""
    agent = AgentOrchestrator(model="gemini/server-default")
    history = [
        {"role": "user", "content": "check two pages"},
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": "call_a", "type": "function", "function": {"name": "zz_slow_lookup", "arguments": "{}"}},
            {"id": "call_b", "type": "function", "function": {"name": "zz_slow_lookup", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "call_a", "name": "zz_slow_lookup", "content": "page a"},
        {"role": "assistant", "content": "Sorry, I couldn't get an answer from the AI model. Try again in a moment."},
        {"role": "tool", "tool_call_id": "call_zz", "name": "zz_slow_lookup", "content": "stray"},
    ]
    fake.load(answer_script(["Picking up."]))
    with users.acting_as(OWNER):
        r = await agent.run("go on", history)
    sent = fake.calls[-1]["messages"]
    check("repair: the conversation continues", isinstance(r, tuple) and r[0] == "Picking up.", str(r)[:200])
    check("repair: the call without a result is answered, the stray result left out",
          _sent_pairs_ok(fake.calls[-1]) and not any(m.get("tool_call_id") == "call_zz" for m in sent)
          and any(m.get("tool_call_id") == "call_b" and "may or may not" in m["content"] for m in sent))


async def test_change_runs_at_once_with_undo(client):
    CHANGED["value"] = "old"
    fake.load([tool_chunk(0, "call_c", "zz_change_thing", {"value": "new"}, finish="tool_calls")],
              answer_script(["Set."]))
    res = await client.post("/api/assistant/message", json={"session_id": "s_change", "message": "set it"})
    frames = await read_sse(res)
    t = types(frames)
    check("undo: a changing tool runs without approval", "approval_required" not in t and "final" in t, str(t))
    end = next(f for f in frames if f["type"] == "tool_end")
    check("undo: tool_end carries the undo id and label",
          len(end.get("undos") or []) == 1 and end["undos"][0]["label"] == "Set the thing to new", str(end.get("undos")))
    state = frames[-1]["state"]
    check("undo: closing state lists the run's undo", state.get("undos") == end["undos"], str(state.get("undos")))
    check("undo: the change happened", CHANGED["value"] == "new")
    uid = end["undos"][0]["id"]
    r = await client.post(f"/api/undo/{uid}")
    check("undo: POST /api/undo/{id} reverses it", r.status == 200 and CHANGED["value"] == "old")
    detail = await (await client.get("/api/sessions/s_change")).json()
    check("undo: a used undo is no longer offered in the state", detail.get("undos") == [], str(detail.get("undos")))
    r2 = await client.post(f"/api/undo/{uid}")
    check("undo: a second press is 404", r2.status == 404)


async def test_retry(client):
    fake.load([text_chunk("Partial "), RuntimeError("stream broke")], answer_script(["Recovered."]))
    res = await client.post("/api/assistant/message", json={"session_id": "s_retry", "message": "go"})
    frames = await read_sse(res)
    t = types(frames)
    check("retry: a broken stream emits retry and recovers",
          "retry" in t and t.index("retry") < t.index("final"))
    final = next(f for f in frames if f["type"] == "final")
    check("retry: final has only the recovered text", final["content"] == "Recovered.")


async def test_missing_key(client):
    """An authentication error (no key / a refused key) is not retried: one short
    message saying which variable to set, as the error and the stored answer."""
    from core import llm
    error = litellm.AuthenticationError(message="x-api-key header is required", llm_provider="anthropic",
                                        model="claude-sonnet-5-5")
    fake.load([error], answer_script(["never used"]))
    res = await client.post("/api/assistant/message",
                            json={"session_id": "s_nokey", "message": "hi", "model": "balanced"})
    frames = await read_sse(res)
    t = types(frames)
    errors = [f for f in frames if f["type"] == "error"]
    check("missing key: no retry, one error naming the variable to set",
          "retry" not in t and len(fake.calls) == 1 and len(errors) == 1
          and errors[0]["message"] == "No API key for anthropic: add one in Settings → The model (or set ANTHROPIC_API_KEY)", str(errors or t))
    fake.scripts.clear()
    await wait_idle("s_nokey")
    check("missing key: the message is the stored answer",
          (get_history(OWNER.id, "s_nokey") or [{}])[-1].get("content") == errors[0]["message"] if errors else False)
    os.environ["ANTHROPIC_API_KEY"] = ""
    os.environ["GEMINI_API_KEY"] = "test-gemini-key"
    check("missing key: an empty ANTHROPIC_API_KEY counts as missing (startup warning)",
          llm._missing_keys("anthropic/claude-sonnet-5-5") == ["ANTHROPIC_API_KEY"]
          and llm._missing_keys("gemini/gemini-3.1-flash-lite") == [])
    os.environ["ANTHROPIC_API_KEY"] = "sk-ant-test"
    check("missing key: with a key set, a refusal says to check it",
          llm._missing_keys("anthropic/claude-sonnet-5-5") == []
          and llm.missing_key_message("anthropic/claude-sonnet-5-5")
          == "The anthropic API key was refused: enter it again in Settings → The model (or check ANTHROPIC_API_KEY)")
    os.environ.pop("ANTHROPIC_API_KEY")
    os.environ.pop("GEMINI_API_KEY")


async def test_cancel(client):
    fake.load(answer_script(["never ", "finishes"], gap=2.0))
    res = await client.post("/api/assistant/message", json={"session_id": "s_cancel", "message": "go"})
    await read_sse(res, limit=2)
    cres = await client.post("/api/assistant/approve", json={"session_id": "s_cancel", "action": "cancel"})
    check("cancel: endpoint reports cancelled", (await cres.json())["status"] == "cancelled")
    rest = await read_sse(res)
    t = types(rest)
    check("cancel: stream gets cancelled + run_end", "cancelled" in t and t[-2:] == ["run_end", "state"], str(t))
    check("cancel: session is idle afterwards", rest[-1]["state"]["status"] == "idle")


async def post(client, path, **body):
    """(status, frames or the JSON body) of an assistant POST, read to its end."""
    res = await client.post(path, json=body)
    if res.content_type == "application/json":
        return res.status, await res.json()
    return res.status, await read_sse(res)


def send(client, session_id, message):
    return post(client, "/api/assistant/message", session_id=session_id, message=message)


def answer(client, session_id, action, **more):
    return post(client, "/api/assistant/approve", session_id=session_id, action=action, **more)


def asks(call_id, value, index=0, last=True):
    return tool_chunk(index, call_id, "zz_write_thing", {"value": value}, finish="tool_calls" if last else None)


async def detail(client, session_id):
    return await (await client.get(f"/api/sessions/{session_id}")).json()


def waiting_cards(state):
    return [m["toolCall"]["toolCallId"] for m in state["messages"] if m["toolCall"] and m["toolCall"]["requiresApproval"]]


def told(kwargs, call_id):
    """What the model is told a call gave."""
    return [m["content"] for m in kwargs["messages"] if m.get("role") == "tool" and m["tool_call_id"] == call_id]


async def test_stopped_turn_keeps_what_ran(client):
    """Stop after something ran: the history says it ran, so it is not offered or done again."""
    SENT.clear()
    fake.load([asks("c_gal", "Gal")], answer_script(["Sent ", "it."], gap=10.0))
    await send(client, "s_stop", "write to Gal")
    res = await client.post("/api/assistant/approve", json={"session_id": "s_stop", "action": "approve"})
    await read_sse(res, max_seconds=1.0)
    await answer(client, "s_stop", "cancel")
    await wait_idle("s_stop")
    check("stop after approve: the sent message is not a card that still waits",
          SENT == ["Gal"] and waiting_cards(await detail(client, "s_stop")) == [])
    fake.load(answer_script(["ok"]))
    await send(client, "s_stop", "go on")
    check("stop after approve: the next turn knows it was sent", told(fake.calls[0], "c_gal") == ["wrote Gal"],
          str(told(fake.calls[0], "c_gal")))

    fake.load([tool_chunk(0, "c_milk", "zz_change_thing", {"value": "milk"}, finish="tool_calls")],
              answer_script(["Added ", "it."], gap=10.0))
    res = await client.post("/api/assistant/message", json={"session_id": "s_stop2", "message": "add milk"})
    await read_sse(res, max_seconds=1.0)
    await answer(client, "s_stop2", "cancel")
    await wait_idle("s_stop2")
    fake.load(answer_script(["ok"]))
    await send(client, "s_stop2", "continue")
    check("stop after a change: the next turn knows it was made", told(fake.calls[0], "c_milk") == ["set milk"]
          and _sent_pairs_ok(fake.calls[0]), str(fake.calls[0]["messages"])[-400:])

    fake.load([asks("c_maya", "Maya")], answer_script(["Done."]))
    await send(client, "s_stop3", "write to Maya")
    await answer(client, "s_stop3", "approve")
    stored = [m.get("tool_call_id") for m in get_history(OWNER.id, "s_stop3") if m["role"] == "tool"]
    check("an approved call's result is stored once", stored == ["c_maya"], str(stored))


async def test_stopped_during_a_change(client):
    """Stop while a change runs (it did it, its answer never came): the next turn is told it may have been done."""
    global CHANGE_DELAY
    unsure, never = "may or may not have been done", "never ran"

    def change(index, call_id, name="zz_change_thing"):
        return tool_chunk(index, call_id, name, {"value": call_id}, finish="tool_calls" if call_id[-1] == "2" else None)

    async def stop_in(session_id, path, **body):
        global CHANGE_DELAY
        CHANGE_DELAY = 10.0
        res = await client.post(path, json={"session_id": session_id, **body})
        await read_sse(res, max_seconds=1.0)
        await answer(client, session_id, "cancel")
        await wait_idle(session_id)
        CHANGE_DELAY = 0.0
        fake.load(answer_script(["ok"]))
        await send(client, session_id, "go on")
        return lambda call_id: "".join(told(fake.calls[0], call_id))

    for name in ("zz_change_thing", "zz_act_outside"):
        fake.load([change(0, "u1", name), change(1, "u2")])
        said = await stop_in("s_cut_" + name, "/api/assistant/message", message="change both")
        check(f"{name} cut off by Stop: may have been done; the one after it never ran",
              unsure in said("u1") and never in said("u2") and _sent_pairs_ok(fake.calls[0]), said("u1") + said("u2"))

    for first_runs in (True, False):  # Stop in the change after the approved send, then in the send itself
        session_id = f"s_cut_{first_runs}"
        fake.load([asks("a1", "Gal", last=False), change(1, "a2")])
        await send(client, session_id, "write to Gal and change it")
        global SEND_DELAY
        SEND_DELAY = 0.0 if first_runs else 10.0
        said = await stop_in(session_id, "/api/assistant/approve", action="approve", tool_call_id="a1")
        SEND_DELAY = 0.0
        check(f"approved, then Stop in the {'next change' if first_runs else 'send'}: each call is told as it was",
              (said("a1") == "wrote Gal" and unsure in said("a2")) if first_runs
              else (unsure in said("a1") and never in said("a2")), said("a1") + said("a2"))

    # The process died while the approved send ran: the prompt is gone and no result was stored.
    fake.load([asks("k1", "Noa")])
    await send(client, "s_killed", "write to Noa")
    pop_pending(OWNER.id, "s_killed")
    fake.load(answer_script(["ok"]))
    await send(client, "s_killed", "go on")
    check("a crash during the approved call: it may have been sent, never 'never ran'",
          unsure in told(fake.calls[0], "k1")[0] and never not in told(fake.calls[0], "k1")[0])


async def test_answer_names_its_call(client):
    """An answer that names another call, or is of another kind than what waits, runs nothing and drops nothing."""
    SENT.clear()
    fake.load([asks("n_gal", "Gal")])
    await send(client, "s_named", "write to Gal")
    fake.load([asks("n_maya", "Maya")])
    await send(client, "s_named", "write to Maya")
    for action, more in (("approve", {"tool_call_id": "n_gal"}), ("deny", {"tool_call_id": "n_gal"}),
                         ("extend_iterations", {}), ("decline_iterations", {}), ("select", {"selection": [0]})):
        status, body = await answer(client, "s_named", action, **more)
        state = await detail(client, "s_named")
        check(f"{action} of something else: 409, and the approval still waits",
              status == 409 and body["error"] == "answered" and not SENT and state["status"] == "waiting_approval"
              and waiting_cards(state) == ["n_maya"], f"{status} {body} {SENT}")
    fake.load(answer_script(["Sent."]))
    status, _ = await answer(client, "s_named", "approve", tool_call_id="n_maya")
    check("the card that waits is approved by its id", status == 200 and SENT == ["Maya"], str(SENT))

    fake.load([asks("n_old", "old")], answer_script(["Sent."]))
    await send(client, "s_named", "once more")
    status, _ = await answer(client, "s_named", "approve")
    check("an approve without an id (a client built before) still works", status == 200 and SENT == ["Maya", "old"])

    fake.load([tool_chunk(0, "n_pick", "request_user_selection",
                          {"prompt": "Which?", "options": [{"label": "A", "value": "a"}]}, finish="tool_calls")])
    await send(client, "s_named", "pick")
    for action in ("approve", "deny"):
        status, _ = await answer(client, "s_named", action)
        check(f"{action} while a choice waits: 409, the choice still waits",
              status == 409 and (await detail(client, "s_named"))["status"] == "awaiting_selection")

    fake.load(*[[tool_chunk(0, f"n_s{i}", "zz_slow_lookup", {"query": "x"}, finish="tool_calls")] for i in range(10)])
    global TOOL_DELAY
    TOOL_DELAY = 0.0
    _, frames = await send(client, "s_steps", "a long one")
    TOOL_DELAY = 0.3
    event = [f for f in frames if f["type"] == "iterations_exceeded"][0]
    steps_id = frames[-1]["state"]["pending_approval"]["tool_call_id"]
    check("a step limit has an id too, in its event and in the state", bool(steps_id) and event["id"] == steps_id)
    status, _ = await answer(client, "s_steps", "extend_iterations", tool_call_id="steps_other")
    check("extending another step limit: 409", status == 409)
    status, _ = await answer(client, "s_steps", "decline_iterations", tool_call_id=steps_id)
    check("ending this one by its id works", status == 200)


async def test_message_while_waiting(client):
    """A new message in an ordinary chat closes its open prompt, as in the shared thread."""
    SENT.clear()
    fake.load([asks("w_gal", "Gal")])
    await send(client, "s_wait", "write to Gal")
    fake.load(answer_script(["Noon."]))
    _, frames = await send(client, "s_wait", "what time is it?")
    state = frames[-1]["state"]
    check("a message while an approval waits: the approval is closed, its card too",
          state["pending_approval"] is None and waiting_cards(state) == [] and state["status"] == "idle")
    check("and the model is told the user moved on", told(fake.calls[0], "w_gal") == [session_runner.NEW_MESSAGE],
          str(told(fake.calls[0], "w_gal")))
    status, _ = await answer(client, "s_wait", "approve", tool_call_id="w_gal")
    check("its old card runs nothing", status == 409 and not SENT, str(status))
    status, body = await answer(client, "s_wait", "approve", tool_call_id="w_gal")
    check("a late answer to what was answered: 409 answered, so the client reads the chat again",
          status == 409 and body["error"] == "answered" and body["message"] == "That was already answered.", str(body))
    status, _ = await answer(client, "s_wait", "approve")
    check("with no id and nothing waiting: 400", status == 400)


async def test_deny_one_of_two(client):
    """Denying one of several sends made together closes the others too."""
    SENT.clear()
    fake.load([asks("d_gal", "Gal", last=False), asks("d_maya", "Maya", index=1)], answer_script(["Neither was sent."]))
    _, frames = await send(client, "s_two", "write to Gal and Maya")
    check("two sends together: only the one that waits has a card to answer",
          waiting_cards(frames[-1]["state"]) == ["d_gal"], str(waiting_cards(frames[-1]["state"])))
    _, frames = await answer(client, "s_two", "deny", tool_call_id="d_gal")
    check("deny the first: none waits, nothing was sent", waiting_cards(frames[-1]["state"]) == [] and not SENT)
    check("and the model is told the other never ran", "denied" in str(told(fake.calls[1], "d_maya")),
          str(told(fake.calls[1], "d_maya")))


async def test_voice_ws(client):
    async def fake_transcribe(audio, mime, **_):
        return "what's up"
    assistant_api.llm.transcribe = fake_transcribe
    fake.load(answer_script(["Not ", "much."]))

    ws = await client.ws_connect("/api/assistant/voice_stream?session_id=s_voice&model=fast")
    await ws.send_bytes(b"\x00\x01" * 1600)
    await ws.send_str(json.dumps({"event": "stop", "sample_rate": 16000}))
    frames = []
    while True:
        msg = await asyncio.wait_for(ws.receive(), timeout=10)
        frames.append(json.loads(msg.data))
        if frames[-1]["type"] == "state":
            break
    t = types(frames)
    check("voice ws: run events stream over the socket",
          t[0] == "run_start" and "transcription" in t and "text_delta" in t and "final" in t, str(t))
    check("voice ws: ends with state carrying the transcription",
          frames[-1]["state"].get("transcription") == "what's up")
    check("voice ws: uses the fast profile", fake.calls[-1]["model"] == "anthropic/claude-haiku-5-5")

    async def silent(audio, mime, **_):
        return ""
    assistant_api.llm.transcribe = silent
    await ws.send_bytes(b"\x00" * 100)
    await ws.send_str(json.dumps({"event": "stop"}))
    msg = await asyncio.wait_for(ws.receive(), timeout=5)
    check("voice ws: silence → no_speech on the same socket", json.loads(msg.data)["type"] == "no_speech")
    await ws.close()


async def main():
    client = TestClient(TestServer(build_app(StubBot())))
    await client.start_server()
    try:
        await test_models(client)
        await test_full_stream(client)
        await test_reattach(client)
        await test_busy(client)
        await test_approval_keeps_model(client)
        await test_approval_on_last_step()
        await test_broken_history_repaired()
        await test_change_runs_at_once_with_undo(client)
        await test_retry(client)
        await test_missing_key(client)
        await test_cancel(client)
        await test_stopped_turn_keeps_what_ran(client)
        await test_stopped_during_a_change(client)
        await test_answer_names_its_call(client)
        await test_message_while_waiting(client)
        await test_deny_one_of_two(client)
        await test_voice_ws(client)
    finally:
        await client.close()

    failed = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())
