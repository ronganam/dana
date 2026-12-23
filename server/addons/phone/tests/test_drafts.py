"""Prepared answers (addons/phone/drafts.py): a question that waited two hours gets one, sent with a tap to its own chat only; not when the user answered, they wrote more, it is being sent, or sending fails; groups, no chat, the switch, the budget, the daily limit; two users.

Robin and Gal have phone, whatsapp (each their own fake WAHA) and How you write; Maya has no phone. The writer
is a fake that records what it was asked. Every name and number is made up.

Run: bin/test test_drafts
"""

import asyncio
import datetime
import os
import sys
import time
from typing import Any, Dict, List, Optional
from unittest.mock import patch

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("drafts_test")
from cryptography.fernet import Fernet  # noqa: E402
os.environ["CREDENTIALS_KEY"] = Fernet.generate_key().decode()

from aiohttp import web  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

from core import budget, clock, day, db, events, now_api, users  # noqa: E402
from core.addons import Draft, DraftOption, MaybeSent, NowContext, registry, store  # noqa: E402
from core.auth import setup_auth  # noqa: E402
from core.db import get_db_connection  # noqa: E402
import addons  # noqa: E402,F401 — registers every addon
from addons.people import store as people_store  # noqa: E402
from addons.phone import draft_block, drafts, hooks as phone_hooks, loops, loops_hooks  # noqa: E402,F401
from addons.phone.notifications import processing, whatsapp as notif_whatsapp  # noqa: E402
from addons.whatsapp import client as wa_client  # noqa: E402
from addons.style import compose, store as style_store  # noqa: E402
from testfakes import FakeWAHA  # noqa: E402

db.migrate()
users.bootstrap()
ROBIN = users.first_admin()
GAL = users.create("Gal", telegram_ids=[222])
MAYA = users.create("Maya", telegram_ids=[333])
TOKENS = {u.id: users.issue_token(u.id, "test")[0] for u in (ROBIN, GAL, MAYA)}
NOA, NOA_TOO, GROUP = "972500000011@c.us", "972500000022@c.us", "120363000000000001@g.us"
ASKS = {"bucket": "now", "signals": {"needs_action": 0.95, "from_person": 0.95, "addressed_to_owner": 0.9,
                                     "owner_wrote_it": 0.02, "promotional": 0.02, "tracked_elsewhere": 0.05}}
HOUR = 3600
results: List[bool] = []
CLOSED: List[tuple] = []
asked: List[Any] = []
answer: Dict[str, Any] = {"options": ["Yes, see you there", "Sorry, I can't"], "missing": ()}
sent_told: List[tuple] = []


def check(name: str, cond: Any, detail: Any = "") -> None:
    results.append(bool(cond))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))


async def writer(user, ask) -> Optional[Draft]:
    asked.append((user.id, ask))
    await asyncio.sleep(0)
    if not answer["options"]:
        return None
    labels = ("Yes", "No")
    return Draft(f"d{len(asked)}", tuple(DraftOption(labels[i], t) for i, t in enumerate(answer["options"])), tuple(answer["missing"]))


async def tap(name: str, user, data: Dict[str, Any]) -> None:
    if name == "phone.loop.closed":
        CLOSED.append((user.id, data))


def msg(n: str, body: str, ago: float, me: bool = False, chat: str = NOA) -> Dict[str, Any]:
    return {"id": f"{str(me).lower()}_{chat}_{n}", "timestamp": int(time.time() - ago), "fromMe": me, "body": body,
            "_data": {} if me else {"pushName": "Noa"}}


def ask_loop(user, n: str, text: str, *, chat: str = NOA, who: str = "Noa", hours: float = 3, **more: Any) -> Optional[str]:
    """A question in ``chat`` ``hours`` ago, as the triage hands it over; its loop's id."""
    note = {"id": f"n-{user.id}-{chat}-{n}", "source": "whatsapp", "package": "com.whatsapp", "app_name": "WhatsApp", "sender": who,
            "title": who, "text": text, "is_group": False, "chat_id": chat, "message_id": f"false_{chat}_{n}",
            "posted_at": (clock.now() - datetime.timedelta(hours=hours)).isoformat(), **more}
    return loops.on_notification(user, note, ASKS)


async def show(user) -> int:
    await loops.tick(user)
    return await drafts.prepare(user)


def row(user, loop_id: str) -> Dict[str, Any]:
    with get_db_connection() as conn:
        return loops._row(conn, user, loop_id)


def save_contact(user, chat: str, name: str) -> None:
    with get_db_connection() as conn:
        conn.execute("INSERT INTO whatsapp_contacts (user_id, key, value, category) VALUES (?, ?, ?, 'contact')", (user.id, name, chat))
        conn.commit()


def reset(*fakes: FakeWAHA) -> None:
    with get_db_connection() as conn:
        conn.execute("DELETE FROM phone_loops")
        conn.commit()
    for f in fakes:
        f.sent.clear()
        f.history, f.down = [], False
    asked.clear()
    CLOSED.clear()
    sent_told.clear()
    drafts._unread.clear()
    answer.update(options=["Yes, see you there", "Sorry, I can't"], missing=())


async def main() -> None:
    a = FakeWAHA("A", "key-a", {"default": {"id": "972500000001@c.us", "pushName": "Robin"}}, (NOA, "Noa"), "Noa")
    b = FakeWAHA("B", "key-b", {"default": {"id": "972500000002@c.us", "pushName": "Gal"}}, (NOA, "Noa"), "Noa")
    for user, waha, me in ((ROBIN, a, "972500000001@c.us"), (GAL, b, "972500000002@c.us")):
        await waha.start()
        store.connect(user, "phone")
        store.connect(user, "style")
        store.connect(user, "whatsapp", credentials={"url": waha.url, "api_key": waha.key, "session": "default"})
        store.update(user, "whatsapp", account=me)
        save_contact(user, NOA, "Noa")
    if store.is_connected(MAYA, "phone"):
        store.disconnect(MAYA, "phone")
    app = web.Application()
    setup_auth(app)
    now_api.setup(app)
    events.tap(tap)
    note_sent = style_store.note_sent

    def told(user, draft_id: str, text: str) -> bool:
        sent_told.append((user.id, draft_id, text))
        return note_sent(user, draft_id, text)

    with patch.object(compose, "write", writer), patch.object(style_store, "note_sent", told):
        async with TestClient(TestServer(app)) as client:
            async def act(user, loop_id: str, action: str = "send_draft", card: str = "loops:open", **args: Any):
                """A tap, as a client sends it: with the ``made_at`` of the block on screen (``None``: without one)."""
                shown = (loops.get_loop(user, loop_id) or {}).get("draft")
                if action == "send_draft" and "made_at" not in args and shown:
                    args["made_at"] = shown["made_at"]
                args = {k: v for k, v in args.items() if v is not None}
                r = await client.post("/api/now/act", json={"id": card, "action": action, "args": {"loop_id": loop_id, **args}},
                                      headers={"Authorization": f"Bearer {TOKENS[user.id]}"})
                return r.status, await r.json()

            # --- Written and sent -------------------------------------------------------
            reset(a, b)
            a.history = [msg("1", "hi", 5 * HOUR), msg("2", "hello!", 4.5 * HOUR, me=True), msg("3", "Are you free tomorrow at 5?", 3 * HOUR)]
            b.history = [msg("3", "Are you coming?", 3 * HOUR)]
            loop, theirs = ask_loop(ROBIN, "3", "Are you free tomorrow at 5?"), ask_loop(GAL, "3", "Are you coming?")
            tomorrow = clock.now() - datetime.timedelta(hours=3) + datetime.timedelta(days=1)  # as they meant it
            spans = [(tomorrow.replace(hour=9, minute=0), tomorrow.replace(hour=11, minute=30))]
            busy_asked: List[Any] = []

            async def busy(user, start, end):
                busy_asked.append((start, end))
                return spans
            real_providers = registry.providers

            def with_calendar(key, user):
                if key != "busy_between":
                    return real_providers(key, user)
                h = real_providers("write_as_user", user)[0]
                return [type(h)(**{**h.__dict__, "func": busy, "key": key})]
            check("before it shows, nothing is written", await drafts.prepare(ROBIN) == 0 and not asked)
            with patch.object(registry, "providers", with_calendar):
                made = await show(ROBIN)
            who, ask = asked[-1] if asked else ("", None)
            check("a shown question gets an answer, asked for with the chat, the user's own words and fixed instructions",
                  made == 1 and len(asked) == 1 and who == ROBIN.id and (ask.channel, ask.to, ask.to_key) == ("whatsapp", "Noa", NOA)
                  and ask.intent == drafts.INTENT and ask.thread[-1] == ("Noa", "Are you free tomorrow at 5?")
                  and ask.thread[1] == ("Me", "hello!") and ask.own == ("hello!",), asked)
            check("when they are busy on the day the message names is a fact, times only",
                  ask and len(ask.facts) == 1 and "busy 09:00 to 11:30" in ask.facts[0] and tomorrow.strftime("%A") in ask.facts[0]
                  and len(busy_asked) == 1, ask and ask.facts)
            check("the same question is not written for again", await show(ROBIN) == 0 and len(asked) == 1)
            card = loops_hooks.section_card(ROBIN, clock.now()).to_json()
            option = card["blocks"][0]["options"][0]
            check("the card's option carries the block and the message it answers; the card asks", option["detail"] == "Are you free tomorrow at 5?"
                  and {k: v for k, v in option["draft"].items() if k != "made_at"} == {
                      "type": "draft", "loop_id": loop, "to": "Noa", "app": "WhatsApp", "missing": [],
                      "options": [{"label": "Yes", "text": "Yes, see you there"}, {"label": "No", "text": "Sorry, I can't"}]}
                  and not card.get("can_wait") and loops.get_loop(ROBIN, loop)["draft"] == option["draft"], card)
            check("nothing was sent without a tap", not a.sent)

            status, out = await act(GAL, loop, text="hi")
            check("another user's question: 404, nothing sent", status == 404 and not a.sent and not b.sent, out)
            status, out = await act(ROBIN, loop, text="   ")
            long_status, _ = await act(ROBIN, loop, text="x" * 4001)
            check("an empty or endless text is refused", (status, long_status) == (400, 400) and not a.sent, out)

            taps = await asyncio.gather(*(act(ROBIN, loop, text=" Yes! See you at 5 ", to="Gal", chat_id=GROUP, to_key=NOA_TOO,
                                              made_at=option["draft"]["made_at"]) for _ in range(3)))
            check("three taps at once send one message", sorted(s for s, _ in taps) == [200, 409, 409] and len(a.sent) == 1, taps)
            check("to the question's own chat whatever the request names, in exactly the words tapped",
                  [(s["chatId"], s["text"]) for s in a.sent] == [(NOA, "Yes! See you at 5")] and not b.sent, a.sent)
            good = next(o for s, o in taps if s == 200)
            check("the answer says who got it, with no undo", good["message"] == "Sent to Noa" and "undo_id" not in good, good)
            closed = row(ROBIN, loop)
            check("the question closed as answered", (closed["state"], closed["closed_by"]) == ("done", "reply") and closed["sent_at"], closed)
            await phone_hooks.whatsapp_message(ROBIN, {"from_me": True, "chat": "Noa", "chat_id": NOA, "chat_kind": "private", "text": "Yes! See you at 5"})
            await events.drain()
            check("WhatsApp's own word of it changes nothing more", len(CLOSED) == 1 and len(a.sent) == 1 and row(ROBIN, loop) == closed, CLOSED)
            check("the writer learns what was really sent", sent_told == [(ROBIN.id, "d1", "Yes! See you at 5")], sent_told)
            with get_db_connection() as conn:
                logged = [tuple(r) for r in conn.execute("SELECT kind, why_kind, outcome, title FROM action_log WHERE user_id = ?", (ROBIN.id,))]
            check("it is in What Dana did, once, as what the user did, by the name they know", len(logged) == 1 and logged[0][:3] == ("approval", "tap", "approved")
                  and logged[0][3].startswith("You sent a WhatsApp message to ") and "Noa" in logged[0][3], logged)
            line = day.earlier(ROBIN, clock.now(), [], NowContext(now=clock.now(), hidden={}, since=clock.now() - datetime.timedelta(hours=1)))
            mine = [e for e in line["entries"] if e["title"].startswith("You sent")]
            check("on the day's line it is theirs, not a thing Dana did", len(mine) == 1 and mine[0]["by"] == "you" and mine[0]["kind"] == "action"
                  and "Dana did" not in line["summary"], line)
            status, out = await act(ROBIN, loop, text="again")
            check("a tap after that: already answered", (status, out["code"]) == (409, "answered") and len(a.sent) == 1, out)
            loops.act(ROBIN, loop, "reopen")
            check("opened again, the sent answer is not offered", loops.get_loop(ROBIN, loop)["draft"] is None and await show(ROBIN) == 0)
            check("Gal's question was not touched by any of it", row(GAL, theirs)["state"] == "open" and not row(GAL, theirs)["draft"])

            # --- Two people of one name -------------------------------------------------
            reset(a, b)
            first, second = ask_loop(ROBIN, "1", "Did you eat?"), ask_loop(ROBIN, "2", "Where are the keys?", chat=NOA_TOO)
            a.history = [msg("1", "Did you eat?", 3 * HOUR)]
            check("the same name in two chats is two questions, each with its own chat", first != second
                  and (row(ROBIN, first)["chat_id"], row(ROBIN, second)["chat_id"]) == (NOA, NOA_TOO))
            await show(ROBIN)
            a.history = [msg("2", "Where are the keys?", 3 * HOUR, chat=NOA_TOO)]
            await act(ROBIN, second, text="Under the mat")
            check("each answer goes to its own", [s["chatId"] for s in a.sent] == [NOA_TOO], a.sent)

            # --- Answered elsewhere -----------------------------------------------------
            reset(a)
            loop = ask_loop(ROBIN, "1", "Are you coming?")
            a.history = [msg("1", "Are you coming?", 3 * HOUR), msg("2", "yes, on my way", 2 * HOUR, me=True)]
            await show(ROBIN)
            check("answered in the chat before one is written: the question closes and nothing is written",
                  not asked and (row(ROBIN, loop)["state"], row(ROBIN, loop)["closed_by"]) == ("done", "reply"))
            loops.act(ROBIN, loop, "reopen")
            await show(ROBIN)
            check("… and stays open when the user opens it again", row(ROBIN, loop)["state"] == "open" and not asked)
            loop = ask_loop(ROBIN, "3", "What time?")
            a.history.append(msg("3", "What time?", 1.5 * HOUR))
            await show(ROBIN)
            a.history.append(msg("4", "at six", 10, me=True))
            status, out = await act(ROBIN, loop, text="At five")
            check("answered in the chat before the tap: refused, closed, nothing sent", status == 409 and out["code"] == "answered"
                  and out["error"] == "You already answered Noa." and not a.sent and row(ROBIN, loop)["state"] == "done", out)

            # --- They wrote more --------------------------------------------------------
            reset(a)
            loop = ask_loop(ROBIN, "1", "Are you coming?")
            a.history = [msg("1", "Are you coming?", 3 * HOUR)]
            await show(ROBIN)
            old = loops.get_loop(ROBIN, loop)["draft"]
            a.history.append(msg("2", "Actually, can you bring Gal?", -1))
            answer["options"] = ["We will both come"]
            with patch.object(budget, "paused", lambda: not budget.started_by_user()):
                status, out = await act(ROBIN, loop, text=old["options"][0]["text"])
            check("they wrote more since: nothing sent, a new answer to what they wrote", status == 409 and out["code"] == "moved_on" and not a.sent
                  and out["block"]["options"] == [{"label": "Yes", "text": "We will both come"}] and len(asked) == 2, out)
            got = loops.get_loop(ROBIN, loop)
            check("the question shows all they wrote", got["detail"] == "Are you coming? Actually, can you bring Gal?" and got["draft"] == out["block"], got)
            with get_db_connection() as conn:  # a minute later
                conn.execute("UPDATE phone_loops SET draft_at = ?", (loops._utc(clock.now() + datetime.timedelta(minutes=1)),))
                conn.commit()
            status, out = await act(ROBIN, loop, text="Yes, see you there", made_at=old["made_at"])
            check("a page that still shows the old answer: refused with the one there is", (status, out["code"], len(asked)) == (409, "moved_on", 2)
                  and out["block"]["options"][0]["text"] == "We will both come" and not a.sent, out)
            answer["options"] = []
            a.history.append(msg("5", "?", -90))
            status, out = await act(ROBIN, loop, text="We will both come")
            check("no new one came out: the old one again, to send after reading", status == 409 and out["block"]["options"][0]["text"] == "We will both come"
                  and not a.sent and loops.get_loop(ROBIN, loop)["detail"].endswith("?"), out)
            status, out = await act(ROBIN, loop, text="We will both come", made_at=out["block"]["made_at"])
            check("… and then it goes", status == 200 and len(a.sent) == 1, out)

            reset(a)
            loop = ask_loop(ROBIN, "1", "Are you coming?")
            a.history = [msg("1", "Are you coming?", 3 * HOUR)]
            await show(ROBIN)
            a.history.append(msg("2", "And when?", HOUR))
            same = ask_loop(ROBIN, "2", "And when?", hours=1)
            check("a newer question hides the answer to the old one, and gets its own", same == loop and loops.get_loop(ROBIN, loop)["draft"] is None
                  and await show(ROBIN) == 1 and loops.get_loop(ROBIN, loop)["draft"] is not None and len(asked) == 2)

            # --- It cannot be sent ------------------------------------------------------
            before = loops.get_loop(ROBIN, loop)["draft"]
            a.down = True
            status, out = await act(ROBIN, loop, text="At six")
            check("the chat can't be read: nothing is sent and the answer stays", status == 503 and "Nothing was sent" in out["error"]
                  and loops.get_loop(ROBIN, loop)["draft"] == before and not sent_told, out)
            a.down = False

            async def refuse(user, to_key, text, *, reply_to=""):
                raise ValueError("WhatsApp did not take the message. Nothing was sent.")
            sender = drafts._of_channel
            with patch.object(drafts, "_of_channel", lambda key, user, channel: refuse if key == "send_text" else sender(key, user, channel)):
                status, out = await act(ROBIN, loop, text="At six")
            check("the app refuses it: said plainly, the answer stays, nothing is learned", status == 503 and out["error"].startswith("WhatsApp did not take")
                  and row(ROBIN, loop)["sent_at"] is None and loops.get_loop(ROBIN, loop)["draft"] == before and not sent_told, out)
            for name, bad in (("without the answer that was on screen", None), ("with a time that is none", "yesterday")):
                status, out = await act(ROBIN, loop, text="At six", made_at=bad)
                check(f"{name}: not sent, with the one there is", (status, out["code"], out["block"]) == (409, "moved_on", before) and not a.sent, out)
            status, out = await act(ROBIN, loop, card=f"loop:{loop}", text="At six")
            check("the next tap sends it, on the question's own card too", status == 200 and [s["text"] for s in a.sent] == ["At six"], out)

            # --- Nobody knows whether it left -------------------------------------------------
            for name, end in (("no answer in time", MaybeSent()), ("an error nobody expected", RuntimeError("boom"))):
                reset(a)
                loop = ask_loop(ROBIN, "1", "What time?")
                a.history = [msg("1", "What time?", 3 * HOUR)]
                await show(ROBIN)
                tried: List[str] = []

                async def unclear(user, to_key, text, *, reply_to=""):
                    tried.append(text)
                    raise end
                at = loops.get_loop(ROBIN, loop)["draft"]["made_at"]
                with patch.object(drafts, "_of_channel", lambda key, user, channel: unclear if key == "send_text" else sender(key, user, channel)):
                    status, out = await act(ROBIN, loop, text="At six", made_at=at)
                    again, said = await act(ROBIN, loop, text="At six", made_at=at)
                check(f"{name}: said plainly, and the next tap does not send it again", (status, out["code"], out["error"]) ==
                      (503, "maybe_sent", "It may have been sent. Look in the chat first.") and again == 409 and "may have been" in said["error"]
                      and tried == ["At six"] and row(ROBIN, loop)["state"] == "open", (out, said, tried))
                await drafts.prepare(ROBIN, clock.now() + datetime.timedelta(minutes=9))
                check("… nor nine minutes later", (await act(ROBIN, loop, text="At six", made_at=at))[0] == 409 and not a.sent)
                await drafts.prepare(ROBIN, clock.now() + datetime.timedelta(minutes=11))
                status, _ = await act(ROBIN, loop, text="At six")
                check("after ten it can be sent, the chat read first", status == 200 and len(a.sent) == 1)

            # --- Who they are ---------------------------------------------------------------
            store.connect(ROBIN, "people")
            maya = people_store.create_person(ROBIN, "Maya Levi", relation="sister", phones=["+972 50-000-0033"])["id"]
            maya_chat, stranger, no_number = "972500000033@c.us", "972500000044@c.us", "123456789012345@lid"
            for chat, called, to, known in ((maya_chat, "mayush", "Maya Levi", True), (stranger, "Maya Levi", "Maya Levi (+972500000044)", False),
                                            (no_number, "Maya Levi", "someone who calls themselves Maya Levi", False)):
                reset(a)
                a.chat_name, a.contact_name, a.contact_id = called, called, chat
                wa_client._name_maps.clear()
                a.history = [msg("1", "Are you free tomorrow?", 3 * HOUR, chat=chat)]
                loop = ask_loop(ROBIN, "1", "Are you free tomorrow?", chat=chat, who=called)
                with patch.object(registry, "providers", with_calendar):
                    await show(ROBIN)
                got, ask = loops.get_loop(ROBIN, loop), asked[-1][1]
                check(f"{called} from {chat}: shown as {to}", (got["who"], got["title"], got["draft"]["to"], ask.to) == (to, f"Reply to {to}", to, to), got)
                check("… " + ("a person of theirs: who they are and when the user is busy may be used" if known else "nobody the user knows: nothing of the user goes to the writer"),
                      bool(ask.facts) == known and got["person_id"] == (maya if known else None) and ("sister" in str(ask.facts)) == known, ask.facts)
            a.chat_name, a.contact_name, a.contact_id = "Noa", "Noa", NOA
            wa_client._name_maps.clear()

            # --- The same words from two people -------------------------------------------------
            elsewhere = {"chat": "", "source": "phone", "package": "org.telegram", "app_name": "Telegram"}
            for first in ("chat", "app"):
                reset(a)
                for one in (first, "app" if first == "chat" else "chat"):
                    if one == "chat":
                        ask_loop(ROBIN, "1", "Can you send me the code?", chat=stranger, who="+972500000044")
                    else:
                        ask_loop(ROBIN, "2", "Can you send me the code?", who="Maya Levi", **elsewhere)
                await loops.tick(ROBIN)
                got = {r["who"]: row(ROBIN, r["id"]) for r in loops.list_loops(ROBIN)}
                check(f"a stranger's chat and Maya's message in another app ({first} first): two questions, the chat with nothing of hers",
                      set(got) == {"+972500000044", "Maya Levi"} and (got["+972500000044"]["chat_id"], got["+972500000044"]["person_id"]) == (stranger, "")
                      and (got["Maya Levi"]["chat_id"], got["Maya Levi"]["person_id"]) == ("", maya), got)
            reset(a)
            for n, who in enumerate(("Maya Levi", "Tom Hadad")):
                ask_loop(ROBIN, str(n), "Did you eat?", who=who, **elsewhere)
            await loops.tick(ROBIN)
            check("two named people with the same words are two questions", {(r["who"], r["person_id"]) for r in loops.list_loops(ROBIN)}
                  == {("Maya Levi", maya), ("Tom Hadad", None)}, loops.list_loops(ROBIN))
            reset(a)
            ask_loop(ROBIN, "1", "Did you eat?", who="Maya Levi", **elsewhere)
            ask_loop(ROBIN, "2", "Where are you?", chat=stranger, who="Maya Levi")
            ask_loop(ROBIN, "3", "And now?", chat=maya_chat, who="mayush")
            await loops.tick(ROBIN)
            got = {r["who"]: (row(ROBIN, r["id"])["chat_id"], r["detail"]) for r in loops.list_loops(ROBIN)}
            check("a stranger under Maya's name is not her newer question; her own chat is", got == {
                "Maya Levi": (maya_chat, "And now?"), "Maya Levi (+972500000044)": (stranger, "Where are you?")}, got)
            await phone_hooks.whatsapp_message(ROBIN, {"from_me": True, "chat": "Maya Levi", "chat_id": stranger, "chat_kind": "private", "text": "who is this?"})
            check("what the user writes to the stranger does not answer her", [r["who"] for r in loops.list_loops(ROBIN)] == ["Maya Levi"], loops.list_loops(ROBIN))
            store.disconnect(ROBIN, "people")

            # --- What is shown is where it goes (a mail's address) --------------------------
            reset(a)
            loop = ask_loop(ROBIN, "1", "Can we meet?")
            a.history = [msg("1", "Can we meet?", 3 * HOUR)]
            goes = ["office@noga.example"]

            def with_address(key, user, channel):
                real = sender(key, user, channel)
                if key != "chat_thread":
                    return real

                async def read(user, to, limit):
                    return {**await real(user, to, limit), "name": f"Noga <{goes[0]}>", "address": goes[0]}
                return read
            with patch.object(drafts, "_of_channel", with_address):
                await show(ROBIN)
                block = loops.get_loop(ROBIN, loop)["draft"]
                goes[0] = "someone@else.example"
                status, out = await act(ROBIN, loop, text="Yes", made_at=block["made_at"])
                check("another address than the one shown: nothing is sent, and the new block shows it", block["to"] == "Noga <office@noga.example>"
                      and status == 409 and out["code"] == "moved_on" and out["block"]["to"] == "Noga <someone@else.example>" and not a.sent, out)
                status, _ = await act(ROBIN, loop, text="Yes", made_at=out["block"]["made_at"])
                check("the one shown now: sent", status == 200 and len(a.sent) == 1, status)

            # --- Write another ----------------------------------------------------------
            reset(a)
            loop = ask_loop(ROBIN, "1", "Can you send me the address?")
            a.history = [msg("1", "Can you send me the address?", 3 * HOUR)]
            answer.update(options=["Sure, it is"], missing=("the address",))
            await show(ROBIN)
            check("what the user has to add is said", loops.get_loop(ROBIN, loop)["draft"]["missing"] == ["the address"])
            answer.update(options=["Of course, one moment"], missing=())
            status, out = await act(ROBIN, loop, "redraft")
            check("write another: a new block, nothing sent", status == 200 and out["block"]["options"][0]["text"] == "Of course, one moment"
                  and loops.get_loop(ROBIN, loop)["draft"] == out["block"] and not a.sent, out)
            answer["options"] = []
            status, out = await act(ROBIN, loop, "redraft")
            check("none came out: it says so and the last one stays", status == 503
                  and loops.get_loop(ROBIN, loop)["draft"]["options"][0]["text"] == "Of course, one moment", out)

            # --- When there is none -----------------------------------------------------
            reset(a)
            a.history = [msg("1", "Are you there?", 3 * HOUR)]
            ask_loop(ROBIN, "1", "Are you there?", source="phone", chat_id="")
            made, there = await show(ROBIN), loops.list_loops(ROBIN)
            status, out = await act(ROBIN, there[0]["id"], text="yes")
            check("only the phone's own notification: no chat, so no answer, and none can be sent", made == 0 and not asked and len(there) == 1
                  and there[0]["draft"] is None and status == 409 and not a.sent, out)
            reset(a)
            loop = ask_loop(ROBIN, "1", "Are you there?")
            with get_db_connection() as conn:
                conn.execute("UPDATE phone_loops SET chat_id = ?", (GROUP,))
                conn.commit()
            await show(ROBIN)
            status, _ = await act(ROBIN, loop, text="yes")
            check("a group: none, and nothing is ever sent there", not asked and status == 409 and not a.sent
                  and draft_block.chat_of({"source": "whatsapp", "chat_id": NOA, "is_group": 1})["chat_id"] == "")

            reset(a)
            a.history = [msg("1", "Are you there?", 3 * HOUR)]
            loop = ask_loop(ROBIN, "1", "Are you there?")
            with patch.object(budget, "paused", lambda: True):
                check("the month's budget is spent: it waits", await show(ROBIN) == 0 and not asked and row(ROBIN, loop)["draft_for"] is None)
            store.update(ROBIN, "phone", settings={"prepare_answers": False})
            check("switched off: none", await show(ROBIN) == 0 and not asked)
            store.update(ROBIN, "phone", settings={"prepare_answers": True})
            check("switched on again: it is written", await show(ROBIN) == 1 and loops.get_loop(ROBIN, loop)["draft"])
            store.update(ROBIN, "phone", settings={"prepare_answers": False})
            await show(ROBIN)
            check("switched off: the ones there go", loops.get_loop(ROBIN, loop)["draft"] is None and len(asked) == 1)
            store.update(ROBIN, "phone", settings={"prepare_answers": True})
            await show(ROBIN)
            store.disconnect(ROBIN, "phone")
            check("Phone turned off: the prepared answers go at once", not row(ROBIN, loop)["draft"], row(ROBIN, loop)["draft"])
            store.connect(ROBIN, "phone")
            asked.clear()
            store.disconnect(ROBIN, "style")
            a.message_queries.clear()
            check("without How you write nothing is read or written", await show(ROBIN) == 0 and not asked and not a.message_queries)
            store.connect(ROBIN, "style")

            reset(a)
            loop = ask_loop(ROBIN, "1", "Are you there?")
            a.down = True
            for _ in range(4):
                await show(ROBIN)
            a.down, a.history = False, [msg("1", "Are you there?", 3 * HOUR)]
            check("a chat that can't be read is tried twice", await show(ROBIN) == 0 and not asked and row(ROBIN, loop)["draft_for"] == "1")

            # --- Six a day --------------------------------------------------------------
            reset(a, b)
            many = [f"9725000001{n:02d}@c.us" for n in range(8)]
            a.history = b.history = [msg("1", "Are you there?", 3 * HOUR)]
            for n, chat in enumerate(many):
                ask_loop(ROBIN, "1", f"Are you there number {n}?", chat=chat, who=f"Friend {n}", hours=3 + n)
            ask_loop(GAL, "1", "Are you there?")
            made = [await show(ROBIN), await show(ROBIN)]
            check("six a day, and the day's limit is each user's own", made == [6, 0] and await show(GAL) == 1, made)
            with get_db_connection() as conn:
                conn.execute("UPDATE phone_loops SET draft_at = ? WHERE draft_at IS NOT NULL", (loops._utc(clock.now() - datetime.timedelta(days=1)),))
                conn.commit()
            check("the next day the rest get theirs", await show(ROBIN) == 2)

            # --- The WhatsApp burst names its chat ----------------------------------------
            reset(a)
            with patch.object(notif_whatsapp, "covered", lambda user: True), patch.object(processing, "queue", lambda *x: None):
                nid = await notif_whatsapp.flush(ROBIN, NOA, [{"text": "hey", "message_id": f"false_{NOA}_1", "chat": "Noa", "sender": "Noa", "chat_kind": "private"},
                                                              {"text": "free?", "message_id": f"false_{NOA}_2", "chat": "Noa", "sender": "Noa", "chat_kind": "private"}])
            with get_db_connection() as conn:
                stored = dict(conn.execute("SELECT * FROM notifications WHERE id = ?", (nid,)).fetchone())
            check("a WhatsApp burst keeps its chat and last message for the question it opens",
                  draft_block.chat_of(stored) == {"channel": "whatsapp", "chat_id": NOA, "message_id": "2"}, stored)

    monday = datetime.date(2026, 11, 30)
    for text, days in (("Tomorrow or Friday?", [(12, 1), (12, 4)]), ("פנוי מחר? או ביום חמישי", [(12, 1), (12, 3)]), ("on 25/12 at 17:30", [(12, 25)]),
                       ("the 3rd of January, or Dec 24", [(12, 24), (1, 3)]), ("ב-5 בדצמבר", [(12, 5)]), ("it costs 12.50 and it is 31/31", [])):
        got = [(d.month, d.day) for d in drafts.named_days(text, monday)]
        check(f"days named in {text!r}", got == days, got)
    events.untap(tap)
    await a.server.close()
    await b.server.close()


asyncio.run(main())
print(f"\n{sum(results)}/{len(results)} passed")
if not all(results):
    sys.exit(1)
