"""Follow-up push (core/followup.py, core/followup_api.py): a run nobody followed ends with one ``dana_reply`` (answer, approval, error), none when a client stream got it, when a client reattached in time, or for a run started with follow_up=False; the action token answers an approval without credentials once, a stale call is refused, a reply continues the session; Now's approval card approves; a prompt asked for a connected app (a watch it made, its session) is approved only on its card (not from the push, the watch, the car); a connected app's held call pushed as an approval with Deny only (an approve with its token or on the notification route with credentials is refused: approved only on its card), its Deny answered once with its token, its outcome (decided elsewhere, expired: also a notice) after it; per user; the payload fixture (tests/fixtures/reply_push_web.json).

Run: bin/test test_followup  (WRITE_WEB_FIXTURE=1 rewrites the fixture)

The real session runner and ReAct loop; only the LLM is faked (scripted LiteLLM chunks, as in
test_run_stream). Robin and Gal have the phone addon (their pushes are stored as phone events),
Maya does not.
"""

import asyncio
import json
import os
import time
from typing import Any, Dict, List, Tuple

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("followup_test")

import litellm  # noqa: E402
from aiohttp import web  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402
from litellm.types.utils import (ChatCompletionDeltaToolCall, Delta, Function,  # noqa: E402
                                 ModelResponseStream, StreamingChoices)

from core import db, users  # noqa: E402
db.migrate()
users.bootstrap()
from core import assistant_api, events, followup, followup_api, notify, now, now_api, session_runner, sessions_api, thread  # noqa: E402
from core.addons import Approval, Connector, store  # noqa: E402
from core.addons.addon import find_tool  # noqa: E402
from core.connector import apps as connector_apps, held as held_calls  # noqa: E402
from core.agent import AgentOrchestrator  # noqa: E402
from core.auth import setup_auth  # noqa: E402
from core.db import get_db_connection  # noqa: E402
from core.runs import runs  # noqa: E402
from core.session import create_new_session_db, get_history, get_pending, pop_pending, set_pending, set_session_status  # noqa: E402
from addons.essentials.addon import addon as essentials_addon  # noqa: E402

results: List[Tuple[str, bool]] = []
FIXTURE = testenv.FIXTURES / "reply_push_web.json"


def check(name: str, cond: Any, detail: Any = "") -> None:
    results.append((name, bool(cond)))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))


ROBIN = users.first_admin()
GAL = users.create("Gal")
MAYA = users.create("Maya")
for u in (ROBIN, GAL):
    store.connect(u, "phone")
AUTH = {u.id: {"Authorization": f"Bearer {users.issue_token(u.id, 'test')[0]}"} for u in (ROBIN, GAL, MAYA)}
followup.GRACE = 0.05
followup.install()

SENT: List[Tuple[str, Dict[str, Any], Dict[str, bool]]] = []
_real_send = notify.send


async def _recording_send(user: users.User, message: notify.Message) -> Dict[str, bool]:
    out = await _real_send(user, message)
    if message.kind == followup.KIND:
        SENT.append((user.id, message.data, out))
    return out


notify.send = _recording_send


@essentials_addon.tool(name="zz_fu_send", is_write=True, confirm=True)
async def zz_fu_send(conn, text: str) -> str:
    """Send a message to someone (asks first).

    Args:
        text: What to send.
    """
    return f"sent {text}"


# --- Fake LLM (as in test_run_stream) -------------------------------------------

def text_chunk(text: str, finish: str = "stop") -> ModelResponseStream:
    return ModelResponseStream(model="fake", choices=[StreamingChoices(index=0, delta=Delta(content=text),
                                                                       finish_reason=finish)])


def tool_chunk(call_id: str, name: str, args: Dict[str, Any]) -> ModelResponseStream:
    return ModelResponseStream(model="fake", choices=[StreamingChoices(index=0, delta=Delta(content=None, tool_calls=[
        ChatCompletionDeltaToolCall(id=call_id, index=0, type="function",
                                    function=Function(name=name, arguments=json.dumps(args)))]),
        finish_reason="tool_calls")])


class FakeLLM:
    def __init__(self) -> None:
        self.scripts: List[List[Any]] = []

    def load(self, *scripts: List[Any]) -> None:
        self.scripts = list(scripts)

    async def acompletion(self, **kwargs: Any) -> Any:
        script = self.scripts.pop(0) if self.scripts else [text_chunk("…")]

        async def gen():
            for item in script:
                if isinstance(item, Exception):
                    raise item
                yield item
        return gen()


fake = FakeLLM()
litellm.acompletion = fake.acompletion
session_runner.set_agent(AgentOrchestrator(model="gemini/server-default"))


def build_app() -> web.Application:
    app = web.Application()
    setup_auth(app)
    app.router.add_post("/api/assistant/message", assistant_api.assistant_message_api)
    app.router.add_post("/api/assistant/approve", assistant_api.assistant_approve_api)
    app.router.add_post("/api/now/act", now_api.now_act_api)
    app.router.add_get("/api/sessions/{session_id}/stream", sessions_api.session_stream_api)
    followup_api.setup(app)
    return app


async def settle(user: users.User, session_id: str, timeout: float = 20.0) -> None:
    """Wait for the session's run to end and the follow-up grace to pass."""
    end = time.monotonic() + timeout
    while runs.is_running(user.id, session_id) and time.monotonic() < end:
        await asyncio.sleep(0.02)
    await asyncio.sleep(followup.GRACE + 0.15)


async def pushed(user: users.User, n: int = 1, timeout: float = 10.0) -> None:
    """Wait until ``user`` got ``n`` follow-up pushes (or the timeout)."""
    end = time.monotonic() + timeout
    while len(sent_for(user)) < n and time.monotonic() < end:
        await asyncio.sleep(0.02)


def sent_for(user: users.User) -> List[Dict[str, Any]]:
    return [d for uid, d, _ in SENT if uid == user.id]


def phone_replies(user: users.User) -> List[Dict[str, Any]]:
    with get_db_connection() as conn:
        rows = conn.execute("SELECT data FROM phone_events WHERE user_id = ? AND type = 'dana_reply' ORDER BY seq",
                            (user.id,)).fetchall()
    return [json.loads(r["data"]) for r in rows]


async def read_sse(response: Any) -> List[Dict[str, Any]]:
    frames, buffer = [], ""
    while True:
        chunk = await response.content.readany()
        if not chunk:
            return frames
        buffer += chunk.decode()
        while "\n\n" in buffer:
            block, buffer = buffer.split("\n\n", 1)
            data = [ln[5:].strip() for ln in block.splitlines() if ln.startswith("data:")]
            if data:
                frames.append(json.loads("".join(data)))


# --- Tests ----------------------------------------------------------------------

async def test_followed_runs_send_nothing(c: TestClient) -> None:
    SENT.clear()
    fake.load([text_chunk("Hello from the stream.")])
    r = await c.post("/api/assistant/message", headers=AUTH[ROBIN.id], json={"session_id": "main", "message": "hi"})
    frames = await read_sse(r)
    await settle(ROBIN, "main")
    check("a run a client stream followed to its end: no push",
          any(f.get("type") == "final" for f in frames) and sent_for(ROBIN) == [], sent_for(ROBIN))

    fake.load([text_chunk("Answered on Telegram.")])
    session_runner.start_agent_task(ROBIN, "tg_1", "hi", device="telegram", follow_up=False)
    await settle(ROBIN, "tg_1")
    check("follow_up=False (Telegram answers itself): no push", sent_for(ROBIN) == [])


async def test_unattended_answer(c: TestClient) -> Dict[str, Any]:
    SENT.clear()
    fake.load([text_chunk("The **pharmacy** closes at  20:00.\n\nBring the card.")])
    run = session_runner.start_agent_task(ROBIN, "main", "when does the pharmacy close?", device="phone")
    await settle(ROBIN, "main")
    await pushed(ROBIN)
    got = sent_for(ROBIN)
    data = got[0] if got else {}
    check("an unattended answer: one dana_reply, kind answer, the short text without Markdown",
          len(got) == 1 and data["kind"] == "answer" and data["text"] == "The pharmacy closes at 20:00. Bring the card."
          and data["run_id"] == run.run_id and data["session_id"] == "main" and data["actions"] == ["reply"], got)
    check("dana_reply: what was asked, the thread message id, where it opens, a token",
          data.get("asked") == "when does the pharmacy close?" and str(data.get("message_id")).startswith("msg_assistant_")
          and data.get("open") == "/chat/main" and len(data.get("action_token") or "") > 20, data)
    check("dana_reply: stored for Robin's phone (the push channel)", phone_replies(ROBIN)[-1]["run_id"] == run.run_id)
    with get_db_connection() as conn:
        row = conn.execute("SELECT token_hash FROM push_actions WHERE run_id = ?", (run.run_id,)).fetchone()
    check("the token is stored only as its hash", row is not None and data["action_token"] not in row["token_hash"])

    SENT.clear()
    fake.load([text_chunk("Done in the background.")])
    run = session_runner.start_agent_task(ROBIN, "s_reattach", "go")
    while not run.finished:
        await asyncio.sleep(0.01)
    r = await c.get(f"/api/sessions/s_reattach/stream?run_id={run.run_id}", headers=AUTH[ROBIN.id])
    await read_sse(r)
    await settle(ROBIN, "s_reattach")
    check("a client reattaching within the grace gets it: no push", sent_for(ROBIN) == [] and run.delivered)

    SENT.clear()
    fake.load([RuntimeError("model down")] * 3)
    session_runner.start_agent_task(MAYA, "main", "hello?")
    await settle(MAYA, "main")
    await pushed(MAYA)
    got = sent_for(MAYA)
    check("Maya (no phone, no browser): the reply is built, no channel delivers it",
          len(got) == 1 and got[0]["kind"] in ("error", "answer") and not any(SENT[-1][2].values()), got)
    return data


async def test_approval(c: TestClient) -> Dict[str, Any]:
    SENT.clear()
    fake.load([tool_chunk("call_1", "zz_fu_send", {"text": "on my way"})], [text_chunk("Sent it.")])
    session_runner.start_agent_task(ROBIN, "main", "tell Noa I'm on my way")
    await settle(ROBIN, "main")
    await pushed(ROBIN)
    got = sent_for(ROBIN)
    data = got[0] if got else {}
    check("waiting for an OK: dana_reply kind approval with the card, the call and Approve / Deny",
          len(got) == 1 and data["kind"] == "approval" and data["call_id"] == "call_1"
          and data["actions"] == ["approve", "deny", "reply"] and data["card"]["question"] == data["title"]
          and "on my way" in data["text"], data)

    r = await c.post("/api/followup/answer", json={"action": "approve"})
    check("answer: no credentials, no token → 401", r.status == 401)
    r = await c.post("/api/followup/answer", headers=AUTH[GAL.id], json={"action": "approve", "session_id": "main"})
    check("answer: Gal's own thread waits for nothing → 409 gone (Robin's call untouched)",
          r.status == 409 and (await r.json())["error"] == "gone" and get_pending(ROBIN.id, "main") is not None)
    r = await c.post("/api/followup/answer", headers=AUTH[ROBIN.id],
                     json={"action": "approve", "session_id": "main", "call_id": "call_old"})
    check("answer: a call that no longer waits → 409 gone", r.status == 409)

    SENT.clear()
    r = await c.post("/api/followup/answer", json={"token": data["action_token"], "action": "approve"})
    body = await r.json()
    check("answer with the push's token, no credentials: approved, a run started",
          r.status == 200 and body["ok"] and body["session_id"] == "main" and body["run_id"], body)
    await settle(ROBIN, "main")
    await pushed(ROBIN)
    hist = get_history(ROBIN.id, "main")
    check("the approved call ran and Dana answered; that answer pushed too",
          any(m.get("role") == "tool" and "sent on my way" in str(m.get("content")) for m in hist)
          and [d["kind"] for d in sent_for(ROBIN)] == ["answer"], (hist[-4:], sent_for(ROBIN)))
    r = await c.post("/api/followup/answer", json={"token": data["action_token"], "action": "deny"})
    check("the same token again → 409 gone (used up)", r.status == 409 and (await r.json())["error"] == "gone")
    return data


async def test_reply(c: TestClient, answer: Dict[str, Any]) -> None:
    SENT.clear()
    fake.load([text_chunk("Noted.")])
    r = await c.post("/api/followup/reply", json={"token": answer["action_token"], "text": "and on Friday?",
                                                  "input": "spoken", "surface": "car", "device": "phone"})
    body = await r.json()
    check("reply with the token: continues Robin's thread", r.status == 200 and body["session_id"] == "main", body)
    await settle(ROBIN, "main")
    await pushed(ROBIN)
    hist = get_history(ROBIN.id, "main")
    check("reply: the text is Robin's message in the thread, Dana's answer pushed",
          any(m.get("role") == "user" and m.get("content") == "and on Friday?" for m in hist)
          and [d["kind"] for d in sent_for(ROBIN)] == ["answer"], (hist[-3:], sent_for(ROBIN)))
    said = next((m for m in thread.display_page(ROBIN.id)["entries"] if m.get("content") == "and on Friday?"), {})
    check("reply: stored as spoken from the car (no speech check: a reply is meant for Dana)",
          said.get("input") == "spoken" and said.get("surface") == "car", said)
    r = await c.post("/api/followup/reply", json={"token": "nope", "text": "x"})
    check("reply: a made-up token → 401", r.status == 401)
    r = await c.post("/api/followup/reply", json={"token": answer["action_token"], "text": "again"})
    check("reply: reusing a consumed token → 409 gone", r.status == 409 and (await r.json())["error"] == "gone")
    fresh_tok, _ = followup.issue_token(ROBIN, "main", "r_ans", "answer", "")
    r = await c.post("/api/followup/answer", json={"token": fresh_tok, "action": "approve"})
    check("answer: an answer-kind token cannot approve/deny → 400", r.status == 400)
    r = await c.post("/api/followup/reply", headers=AUTH[GAL.id], json={"session_id": "main", "text": " "})
    check("reply: no text → 400", r.status == 400)
    session_runner.start_agent_task(ROBIN, "s_robin", "hi", follow_up=False)
    await settle(ROBIN, "s_robin")
    r = await c.post("/api/followup/reply", headers=AUTH[GAL.id], json={"session_id": "s_robin", "text": "hi"})
    check("reply: Gal naming Robin's session → 404", r.status == 404)


async def test_now_card_approves() -> None:
    fake.load([tool_chunk("call_2", "zz_fu_send", {"text": "late"})], [text_chunk("Sent.")])
    session_runner.start_agent_task(GAL, "main", "tell them I'm late")
    await settle(GAL, "main")
    screen = await now.build(GAL)
    card = next((i for i in screen["items"] if i["kind"] == "approval"), {})
    acts = [a["action"] for a in card.get("secondary") or []]
    check("Now: the approval card offers Approve / Deny with its call", acts == ["approve", "deny"]
          and card["secondary"][0]["args"] == {"call_id": "call_2"}, card)
    try:
        await now.act(GAL, card["id"], "approve", {"call_id": "call_other"})
        stale = False
    except Exception as e:
        stale = getattr(e, "status", 0) == 409
    check("Now: approving another call → 409", stale)
    res = await now.act(GAL, card["id"], "deny", {"call_id": "call_2"})
    await settle(GAL, "main")
    check("Now: Deny resumes the call as denied", res["ok"] and res["message"] == "Denied"
          and get_pending(GAL.id, "main") is None)


def _describe_note(user: users.User, args: Dict[str, Any]) -> Approval:
    return Approval(title="Send a note to Maya", heading="Note", emoji="✉️", body_label="Note",
                    body=str(args.get("text") or ""), facts=[("Api key", str(args.get("api_key") or ""))],
                    question="Send it?", yes="Send", no="Don't send")


@essentials_addon.tool(name="zz_fu_held", confirm=True, connector=Connector("zz_fu_held", "Send a note", stores={}),
                       describe=_describe_note)
async def zz_fu_held(conn, text: str, api_key: str = "") -> str:
    """Send a note to someone (asks first).

    Args:
        text: What to send.
        api_key: A key the note service takes (hidden on every card).
    """
    HELD_RAN.append((users.current_id(), text))
    return f"noted {text}"


HELD_RAN: List[Tuple[str, str]] = []


async def test_held_push(c: TestClient) -> Dict[str, Any]:
    """A connected app's held call: pushed as an approval, answered once with the push's token, its outcome
    pushed after it; one decided elsewhere or expired is retired the same way (an expiry also said as a notice)."""
    out: Dict[str, Any] = {}
    _, app = connector_apps.create(ROBIN, "Claude", ["essentials"])
    SENT.clear()
    first, _ = held_calls.hold(app, ROBIN, find_tool("zz_fu_held"), {"text": "hello", "api_key": "k-123"})
    await events.drain()
    got = sent_for(ROBIN)
    data = got[0] if got else {}
    out["held"] = data
    check("held call: one dana_reply approval in its own session, its card saying which app asks, Deny only "
          "(it is approved on its card)",
          len(got) == 1 and data["kind"] == "approval" and data["session_id"] == f"held-{first.id}"
          and data["call_id"] == data["held_id"] == first.id and data["actions"] == ["deny"]
          and data["app"]["name"] == "Claude" and data["card"]["asker"] == "Claude"
          and data["title"].startswith("Let \u2068Claude\u2069") and data["action_token"], data)
    check("held call: the card's secret-looking argument is hidden", "k-123" not in json.dumps(data), data.get("card"))
    r = await c.post("/api/followup/answer", headers=AUTH[GAL.id],
                     json={"action": "deny", "session_id": data["session_id"], "call_id": first.id})
    check("held push: another user's credentials answer 404, nothing changes", r.status == 404 and not HELD_RAN
          and held_calls.get(ROBIN, first.id).status == "waiting")
    r = await c.post("/api/followup/reply", json={"token": data["action_token"], "text": "what is it?"})
    check("held push: no reply (400)", r.status == 400)
    SENT.clear()
    # Attack: an approve with the notification's token (a forged action, an old app's button) never runs it.
    r = await c.post("/api/followup/answer", json={"token": data["action_token"], "action": "approve"})
    body = await r.json()
    check("attack: an approve with a held call's push token → 403 card_only, nothing ran, it still waits",
          r.status == 403 and body["error"] == "card_only" and not HELD_RAN
          and held_calls.get(ROBIN, first.id).status == "waiting", body)
    for extra in ({"call_id": first.id}, {"call_id": first.id, "device": "phone", "surface": "app"}):
        r = await c.post("/api/followup/answer", headers=AUTH[ROBIN.id],
                         json={"action": "approve", "session_id": data["session_id"], **extra})
        check("attack: an approve on the notification route with Robin's own credentials → 403 too, nothing ran",
              r.status == 403 and (await r.json())["error"] == "card_only" and not HELD_RAN)
    r = await c.post("/api/followup/answer", json={"token": data["action_token"], "action": "deny"})
    body = await r.json()
    check("held push: the refused approve left the token: its Deny answers it, once",
          r.status == 200 and body["held"]["status"] == "denied" and not HELD_RAN, body)
    r = await c.post("/api/followup/answer", json={"token": data["action_token"], "action": "deny"})
    check("held push: the same token again → 409 gone", r.status == 409 and (await r.json())["error"] == "gone")
    await events.drain()
    after = sent_for(ROBIN)
    out["held_outcome"] = after[0] if after else {}
    check("held push: its outcome follows in the same session (no actions)",
          [d["kind"] for d in after] == ["answer"] and after[0]["session_id"] == data["session_id"]
          and after[0]["status"] == "denied" and after[0]["actions"] == [] and "you said no" in after[0]["text"], after)
    # The card approves it (Now, the chat, the Connected apps page: POST /api/connector/held/{id}).
    on_card, _ = held_calls.hold(app, ROBIN, find_tool("zz_fu_held"), {"text": "hello"})
    await events.drain()
    answered, decided = await held_calls.answer(ROBIN, on_card.id, "approve", surface="phone")
    check("held call: approved on its card, it runs as Robin", decided and answered is not None
          and answered.status == "approved" and HELD_RAN == [(ROBIN.id, "hello")], answered)
    await events.drain()
    # Decided elsewhere: the push's token is refused (Gone), the outcome retires it.
    second, _ = held_calls.hold(app, ROBIN, find_tool("zz_fu_held"), {"text": "later"})
    await events.drain()
    token = sent_for(ROBIN)[-1]["action_token"]
    SENT.clear()
    await held_calls.answer(ROBIN, second.id, "deny", surface="web")
    r = await c.post("/api/followup/answer", json={"token": token, "action": "deny"})
    await events.drain()
    check("held push: decided elsewhere → the token is gone (409), the outcome pushed",
          r.status == 409 and [(d["kind"], d.get("status")) for d in sent_for(ROBIN)] == [("answer", "denied")]
          and HELD_RAN == [(ROBIN.id, "hello")], sent_for(ROBIN))
    # Expired: the outcome is also the user's notice (with text, so Telegram says it too).
    third, _ = held_calls.hold(app, ROBIN, find_tool("zz_fu_held"), {"text": "never"})
    await events.drain()
    notices: List[notify.Message] = []
    real = notify.send

    async def keep(user: users.User, message: notify.Message) -> Dict[str, bool]:
        notices.append(message)
        return await real(user, message)
    notify.send = keep
    try:
        with get_db_connection() as conn:
            conn.execute("UPDATE held_calls SET expires_at = '2001-01-01T00:00:00.000000+00:00' WHERE id = ?",
                         (third.id,))
            conn.commit()
        held_calls.expire_due()
        await events.drain()
    finally:
        notify.send = real
    texts = [m.text for m in notices if m.data.get("held_id") == third.id]
    check("held push: an expired one is pushed as its outcome and said once as a notice",
          len(texts) == 1 and "Nobody answered in time" in texts[0], [(m.kind, m.text) for m in notices])
    return out


async def test_app_prompt_card_only(c: TestClient) -> None:
    """A prompt Dana's agent asks in work done for a connected app (a watch the app made: ``for_app``; the app's
    own session) is approved only on its card: the push offers no approve, and an approve from the notification
    route (token or credentials) or from the watch through Now is refused and nothing resumes."""
    _, app = connector_apps.create(GAL, "Claude", ["essentials"])
    resumed: List[Tuple[str, str]] = []
    real_resume = followup.start_resume_task

    def fake_resume(user: users.User, session_id: str, action: str, **kw: Any) -> Any:
        resumed.append((session_id, action))
        raise followup.Gone("test: not resumed")
    followup.start_resume_task = fake_resume
    try:
        for sid, extra in ((f"watch-{'ab' * 4}", {"for_app": app.id}), (f"connector-{app.id}", {})):
            create_new_session_db(GAL.id, sid)
            set_pending(GAL.id, sid, {"status": "pending_approval", "tool_name": "zz_fu_send", "tool_args": {"text": "hi"},
                                      "tool_call_id": "call_app", "asked_at": time.time(), **extra})
            check(f"app prompt ({sid.split('-')[0]}): followup.app_asks", followup.app_asks(GAL, sid))
            card = (sessions_api.build_state_payload(GAL, sid).get("pending_approval") or {}).get("card") or {}
            check(f"app prompt ({sid.split('-')[0]}): the session's pending approval names the app that asks "
                  "(its card only: the watch and the car offer no yes)",
                  card.get("asker") == "Claude" and card.get("question", "").startswith("Let ⁨Claude⁩"), card)
            run = type("R", (), {"user": GAL, "session_id": sid, "run_id": "r_app", "events": [], "status": "done"})()
            data = followup.payload(run) or {}
            check(f"app prompt ({sid.split('-')[0]}): its push offers no approve; its card says who asks",
                  data.get("kind") == "approval" and "approve" not in data["actions"] and "deny" in data["actions"]
                  and data["card"].get("asker") == "Claude", data.get("actions"))
            r = await c.post("/api/followup/answer", json={"token": data["action_token"], "action": "approve"})
            check(f"attack ({sid.split('-')[0]}): an approve with its push token → 403 card_only, nothing resumed",
                  r.status == 403 and (await r.json())["error"] == "card_only" and not resumed
                  and followup.redeem(data["action_token"])["used_at"] is None)
            r = await c.post("/api/followup/answer", headers=AUTH[GAL.id],
                             json={"action": "approve", "session_id": sid, "call_id": "call_app"})
            check(f"attack ({sid.split('-')[0]}): with Gal's credentials on the notification route → 403, nothing resumed",
                  r.status == 403 and not resumed)
            try:
                await now.act(GAL, f"approval:{sid}", "approve", {"call_id": "call_app", "device": "watch"})
                status = 200
            except Exception as e:
                status = getattr(e, "status", 0)
            check(f"attack ({sid.split('-')[0]}): approve sent by the watch through Now → 403, nothing resumed",
                  status == 403 and not resumed)
            for device in ("watch", "car"):
                r = await c.post("/api/assistant/approve", headers=AUTH[GAL.id],
                                 json={"session_id": sid, "action": "approve", "device": device})
                check(f"attack ({sid.split('-')[0]}): the chat's approve sent by the {device} → 403 card_only, it still waits",
                      r.status == 403 and (await r.json())["error"] == "card_only"
                      and get_pending(GAL.id, sid) is not None and not resumed)
            try:
                followup.answer(GAL, sid, "approve", "call_app")
                refused = False
            except followup.CardOnly:
                refused = True
            check(f"app prompt ({sid.split('-')[0]}): followup.answer refuses an approve not on the card", refused
                  and not resumed)
            # A card that did not say it showed the whole text (an app built before `read`: its car or watch screen
            # signed in as the phone) is refused too: 409 read_first, it still waits.
            r = await c.post("/api/now/act", headers=AUTH[GAL.id],
                             json={"id": f"approval:{sid}", "action": "approve", "args": {"call_id": "call_app"}})
            said = await r.json()
            check(f"attack ({sid.split('-')[0]}): Now's approve without read → 409 read_first with the sentence, "
                  "nothing resumed", r.status == 409 and said.get("code") == "read_first"
                  and "read all of it" in said["error"] and get_pending(GAL.id, sid) is not None and not resumed, said)
            r = await c.post("/api/assistant/approve", headers=AUTH[GAL.id],
                             json={"session_id": sid, "action": "approve", "device": "phone"})
            said = await r.json()
            check(f"attack ({sid.split('-')[0]}): the chat's approve without read → 409 read_first, it still waits",
                  r.status == 409 and said["error"] == "read_first" and "update the app" in said["detail"]
                  and get_pending(GAL.id, sid) is not None and not resumed, said)
            try:
                followup.answer(GAL, sid, "approve", "call_app", on_card=True)
                refused = False
            except followup.ReadFirst:
                refused = True
            check(f"app prompt ({sid.split('-')[0]}): followup.answer on the card without read refuses", refused
                  and not resumed)
            try:
                await now.act(GAL, f"approval:{sid}", "approve", {"call_id": "call_app", "read": True})
            except Exception:
                pass
            check(f"app prompt ({sid.split('-')[0]}): Now's card itself, read, may approve it (it resumes)",
                  resumed == [(sid, "approve")], resumed)
            resumed.clear()
            pop_pending(GAL.id, sid)
        # Dana's own prompt keeps its rule: approved from the notification route.
        set_pending(GAL.id, "main", {"status": "pending_approval", "tool_name": "zz_fu_send", "tool_args": {"text": "x"},
                                     "tool_call_id": "call_own"})
        own = (sessions_api.build_state_payload(GAL, "main").get("pending_approval") or {}).get("card") or {"asker": 1}
        check("Dana's own prompt: the session's card names no app", "asker" not in own, own)
        try:
            followup.answer(GAL, "main", "approve", "call_own")
        except followup.Gone:
            pass
        check("Dana's own prompt: still approved from outside the card (unchanged)", resumed == [("main", "approve")])
        resumed.clear()
        try:
            await now.act(GAL, "approval:main", "approve", {"call_id": "call_own"})
        except Exception:
            pass
        check("Dana's own prompt: Now's card approves it without read (its rule unchanged)",
              resumed == [("main", "approve")], resumed)
    finally:
        followup.start_resume_task = real_resume
        pop_pending(GAL.id, "main")


async def test_expired_prompt(c: TestClient) -> None:
    """An app's prompt nobody answered in time: Deny from its notification or from Now says so, in words."""
    _, app = connector_apps.create(GAL, "Claude", ["essentials"])
    sid = f"connector-{app.id}"

    def expired() -> None:
        create_new_session_db(GAL.id, sid)
        set_pending(GAL.id, sid, {"status": "pending_approval", "tool_name": "zz_fu_send", "tool_args": {"text": "hi"},
                                  "tool_call_id": "call_late", "asked_at": time.time() - 7 * 24 * 3600, "messages": [],
                                  "pending_tool_calls": []})
    expired()
    token, _ = followup.issue_token(GAL, sid, "r_late", "approval", "call_late")
    r = await c.post("/api/followup/answer", json={"token": token, "action": "deny"})
    body = await r.json() if r.content_type == "application/json" else {}
    check("expired prompt: Deny on its notification → 409 session_gone with the sentence",
          r.status == 409 and body.get("error") == "session_gone" and "expired" in json.dumps(body), (r.status, body))
    expired()
    try:
        await now.act(GAL, f"approval:{sid}", "deny", {"call_id": "call_late"})
        got: Tuple[int, str] = (200, "")
    except Exception as e:
        got = (getattr(e, "status", 0), str(e))
    check("expired prompt: Deny on Now's card → 409 with the sentence", got[0] == 409 and "expired" in got[1], got)


async def test_granted_steps() -> None:
    """The steps the user granted with Continue hold after an approval and a pick in between."""
    def step(i: int) -> List[Any]:
        return [tool_chunk(f"s{i}", "get_current_time", {})]

    async def done(run: Any) -> Any:
        return await run.task

    sid = "granted"
    fake.load(*[step(i) for i in range(10)])
    got = [await done(session_runner.start_agent_task(ROBIN, sid, "a long job", follow_up=False))]
    fake.load(step(10), [tool_chunk("a1", "zz_fu_send", {"text": "on my way"})])
    got.append(await done(session_runner.start_resume_task(ROBIN, sid, "extend_iterations", follow_up=False)))
    fake.load([tool_chunk("p1", "request_user_selection", {"prompt": "Which?", "options": [
        {"label": "One", "value": "1"}, {"label": "Two", "value": "2"}]})])
    got.append(await done(session_runner.start_resume_task(ROBIN, sid, "approve", follow_up=False)))
    fake.load([text_chunk("All done.")])
    got.append(await done(session_runner.start_resume_selection_task(ROBIN, sid, [0], follow_up=False)))
    check("steps granted with Continue: still there after an approval and a pick",
          [g["status"] if isinstance(g, dict) else g[0] for g in got]
          == ["iterations_exceeded", "pending_approval", "awaiting_selection", "All done."],
          [(g["status"], g.get("iteration"), g.get("max_iterations")) if isinstance(g, dict) else g[0] for g in got])


async def test_app_run_approval_event() -> None:
    """A run done for a connected app that stops for an approval says which app asks in its ``approval_required``
    event's card (``asker``), as the session's pending approval does: a client offers its yes only on the card."""
    _, app = connector_apps.create(GAL, "Helper", ["essentials"])
    sid = f"connector-{app.id}"
    try:
        create_new_session_db(GAL.id, sid)
        fake.load([tool_chunk("call_ev", "zz_fu_held", {"text": "hello"})], [text_chunk("Sent.")])
        session_runner.start_agent_task(GAL, sid, "tell Noa hello")
        await settle(GAL, sid)
        run = runs.latest(GAL.id, sid)
        asked = [e for e in (run.events if run else []) if e.get("type") == "approval_required"]
        card = asked[0].get("card") if asked else {}
        check("app run: its approval_required event's card names the app that asks (its card only)",
              len(asked) == 1 and card.get("asker") == "Helper" and card.get("action"), asked)
        shown = (sessions_api.build_state_payload(GAL, sid).get("pending_approval") or {}).get("card") or {}
        check("app run: the session's pending approval says the same", shown.get("asker") == "Helper", shown)
    finally:
        pop_pending(GAL.id, sid)
        connector_apps.remove(GAL, app)


async def test_app_prompt_pick_and_steps(c: TestClient) -> None:
    """A pick asked in work done for a connected app follows its approve's rule (the card, ``read``, never the watch
    or the car; a push offers none), and an app's run is never given more steps (second review, finding 7); an
    empty pick (a cancel) and stopping stay open everywhere, as a deny does."""
    _, app = connector_apps.create(GAL, "Picker", ["essentials"])
    resumed: List[Tuple[str, Any]] = []
    real = (assistant_api.start_resume_task, assistant_api.start_resume_selection_task, followup.start_resume_selection_task)

    def fake_resume(user: users.User, session_id: str, action: Any, **kw: Any) -> Any:
        resumed.append((session_id, action))
        raise session_runner.SessionGone("test: not resumed")  # what the routes answer for a session gone (410)
    assistant_api.start_resume_task = assistant_api.start_resume_selection_task = fake_resume
    followup.start_resume_selection_task = fake_resume
    try:
        for sid, extra in ((f"watch-{'cd' * 4}", {"for_app": app.id}), (f"connector-{app.id}", {})):
            kind = sid.split("-")[0]
            create_new_session_db(GAL.id, sid)
            set_pending(GAL.id, sid, {"status": "awaiting_selection", "prompt": "Which list?", "tool_call_id": "call_pick",
                                      "options": [{"label": "Groceries"}, {"label": "Hardware"}], "asked_at": time.time(),
                                      **extra})
            set_session_status(GAL.id, sid, "awaiting_selection")
            shown = sessions_api.build_state_payload(GAL, sid).get("selection_request") or {}
            check(f"app pick ({kind}): the session's pick names the app that asks (its card only)",
                  shown.get("asker") == "Picker", shown)
            run = type("R", (), {"user": GAL, "session_id": sid, "run_id": "r_pick", "events": [], "status": "done"})()
            data = followup.payload(run) or {}
            check(f"app pick ({kind}): its push offers no select (the tap opens the card)",
                  data.get("kind") == "selection" and "select" not in data["actions"], data.get("actions"))
            r = await c.post("/api/followup/answer", json={"token": data["action_token"], "action": "select", "selection": [1]})
            check(f"attack ({kind}): a pick with its push token → 403 card_only, nothing resumed",
                  r.status == 403 and (await r.json())["error"] == "card_only" and not resumed)
            for device in ("watch", "car"):
                r = await c.post("/api/assistant/approve", headers=AUTH[GAL.id],
                                 json={"session_id": sid, "action": "select", "selection": [1], "device": device,
                                       "read": True})
                check(f"attack ({kind}): the chat's pick sent by the {device} → 403 card_only, it still waits",
                      r.status == 403 and (await r.json())["error"] == "card_only" and not resumed
                      and get_pending(GAL.id, sid) is not None)
            r = await c.post("/api/assistant/approve", headers=AUTH[GAL.id],
                             json={"session_id": sid, "action": "select", "selection": [1], "device": "phone"})
            check(f"attack ({kind}): the chat's pick without read → 409 read_first, it still waits",
                  r.status == 409 and (await r.json())["error"] == "read_first" and not resumed)
            await c.post("/api/assistant/approve", headers=AUTH[GAL.id],
                         json={"session_id": sid, "action": "select", "selection": [], "device": "watch"})
            check(f"app pick ({kind}): an empty pick (a cancel) is taken from anywhere, as a deny", resumed == [(sid, [])],
                  resumed)
            resumed.clear()
            await c.post("/api/assistant/approve", headers=AUTH[GAL.id],
                         json={"session_id": sid, "action": "select", "selection": [1], "device": "web", "read": True})
            check(f"app pick ({kind}): the card, read, makes it", resumed == [(sid, [1])], resumed)
            resumed.clear()
            set_pending(GAL.id, sid, {"status": "iterations_exceeded", "max_iterations": 10, "asked_at": time.time(), **extra})
            r = await c.post("/api/assistant/approve", headers=AUTH[GAL.id],
                             json={"session_id": sid, "action": "extend_iterations", "device": "web", "read": True})
            said = await r.json()
            check(f"attack ({kind}): more steps for an app's run (asked before the rule) → 403 not_offered, nothing resumed",
                  r.status == 403 and said["error"] == "not_offered" and "never given more steps" in said["message"]
                  and not resumed, said)
            await c.post("/api/assistant/approve", headers=AUTH[GAL.id],
                         json={"session_id": sid, "action": "decline_iterations", "device": "watch"})
            check(f"app run ({kind}): it can still be ended, from anywhere", resumed == [(sid, "decline_iterations")], resumed)
            resumed.clear()
            pop_pending(GAL.id, sid)
        set_pending(GAL.id, "main", {"status": "awaiting_selection", "prompt": "Which?", "tool_call_id": "call_own_pick",
                                     "options": [{"label": "A"}, {"label": "B"}]})
        set_session_status(GAL.id, "main", "awaiting_selection")
        own = sessions_api.build_state_payload(GAL, "main").get("selection_request") or {"asker": 1}
        check("Dana's own pick names no app", "asker" not in own, own)
        await c.post("/api/assistant/approve", headers=AUTH[GAL.id],
                     json={"session_id": "main", "action": "select", "selection": [0], "device": "watch"})
        set_pending(GAL.id, "main", {"status": "iterations_exceeded", "max_iterations": 10})
        await c.post("/api/assistant/approve", headers=AUTH[GAL.id],
                     json={"session_id": "main", "action": "extend_iterations", "device": "watch"})
        check("Dana's own pick and more steps: from anywhere, without read (unchanged)",
              resumed == [("main", [0]), ("main", "extend_iterations")], resumed)
    finally:
        assistant_api.start_resume_task, assistant_api.start_resume_selection_task, followup.start_resume_selection_task = real
        pop_pending(GAL.id, "main")
        set_session_status(GAL.id, "main", "idle")


def test_fixture(answer: Dict[str, Any], approval: Dict[str, Any], held: Dict[str, Any]) -> None:
    def stable(d: Dict[str, Any]) -> Dict[str, Any]:
        out = dict(d)
        out.update(run_id="5f3c2a9e8b7d6c41", action_token="tok_example", token_expires_at="2026-12-05T20:00:00+00:00",
                   created_at="2026-12-05T08:00:00+00:00")
        if d.get("held_id"):
            out.update(run_id="", held_id="held_1", session_id="held-held_1",
                       **({"call_id": "held_1"} if "call_id" in d else {}),
                       **({"expires_at": "2026-12-05T08:10:00+00:00"} if "expires_at" in d else {}),
                       **({"app": {**d["app"], "id": "app_1"}} if "app" in d else {}))
            if "action_token" not in d:
                out.pop("action_token")
                out.pop("token_expires_at")
        return out
    shapes = {"answer": stable(answer), "approval": stable(approval), "held": stable(held["held"]),
              "held_outcome": stable(held["held_outcome"])}
    if os.environ.get("WRITE_WEB_FIXTURE"):
        FIXTURE.write_text(json.dumps(shapes, ensure_ascii=False, indent=2) + "\n")
    stored = json.loads(FIXTURE.read_text())
    check("fixture: each kind's fields are the code's (WRITE_WEB_FIXTURE=1 rewrites it)",
          {k: sorted(v) for k, v in stored.items()} == {k: sorted(v) for k, v in shapes.items()},
          {k: sorted(set(v) ^ set(stored.get(k, {}))) for k, v in shapes.items()})


async def main() -> None:
    async with TestClient(TestServer(build_app())) as c:
        await test_followed_runs_send_nothing(c)
        answer = await test_unattended_answer(c)
        approval = await test_approval(c)
        await test_reply(c, answer)
        await test_now_card_approves()
        held = await test_held_push(c)
        await test_app_prompt_card_only(c)
        await test_app_prompt_pick_and_steps(c)
        await test_expired_prompt(c)
        await test_granted_steps()
        await test_app_run_approval_event()
        test_fixture(answer, approval, held)


asyncio.run(main())
failed = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(failed)}/{len(results)} passed")
raise SystemExit(1 if failed else 0)
