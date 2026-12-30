"""Prepared answers (addons/phone/drafts.py): a question not answered in a quarter of an hour gets one, told once, sent with a tap to its own chat only; not when the user answered, they wrote more, it is being sent, or sending fails; groups, no chat, the switch, the budget, the daily limit; two users.

Robin and Gal have phone, whatsapp (each their own fake WAHA) and How you write; Maya has no phone. The writer
is a fake that records what it was asked. Every name and number is made up.

Run: bin/test test_drafts  (WRITE_WEB_FIXTURE=1 rewrites tests/fixtures/answer_push_web.json)
"""

import asyncio
import datetime
import json
import os
import sys
import time
from typing import Any, Dict, List, Optional
from unittest.mock import patch

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("drafts_test")
from cryptography.fernet import Fernet  # noqa: E402
os.environ["CREDENTIALS_KEY"] = Fernet.generate_key().decode()
# Two in the afternoon wherever it runs: a question of three hours ago is today's, not yesterday's just after midnight.
os.environ["TIMEZONE"] = "Etc/GMT%+d" % (datetime.datetime.now(datetime.timezone.utc).hour - 14)

from aiohttp import web  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

from core import budget, clock, day, db, events, find_out, notify, now_api, speak, speak_choices, users  # noqa: E402
from core.addons import Draft, DraftOption, MaybeSent, NowContext, registry, store  # noqa: E402
from core.addons.hooks import Hook  # noqa: E402
from core.auth import setup_auth  # noqa: E402
from core.db import get_db_connection  # noqa: E402
import addons  # noqa: E402,F401 — registers every addon
from addons.people import store as people_store  # noqa: E402
from addons.phone import draft_block, drafts, found_chat, hooks as phone_hooks, loops, loops_hooks, now_cards as phone_cards, push, replies  # noqa: E402,F401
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
FIXTURE = testenv.FIXTURES / "answer_push_web.json"
results: List[bool] = []
CLOSED: List[tuple] = []
asked: List[Any] = []
answer: Dict[str, Any] = {"options": ["Yes, see you there", "Sorry, I can't"], "missing": (), "about": "", "by": ""}
looked: List[tuple] = []
finds: List[Any] = [[]]              # what a search finds, one after another; the last one stays (None: it did not come to an end)
meanwhile: List[Any] = []            # called once, while a search runs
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
    return Draft(f"d{len(asked)}", tuple(DraftOption(labels[i], t) for i, t in enumerate(answer["options"])), tuple(answer["missing"]), about=answer["about"], by=answer["by"])


async def search(user, words: str, *, seconds: float, ref: str = "") -> Optional[List[find_out.Finding]]:
    looked.append((user.id, words, seconds))
    if meanwhile:
        meanwhile.pop()()
    return finds.pop(0) if len(finds) > 1 else finds[0]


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
    drafts._later.clear()
    drafts._look_next.clear()
    loops._wrote.clear()
    drafts._unfound.clear()
    looked.clear()
    meanwhile.clear()
    finds[:] = [[]]
    answer.update(options=["Yes, see you there", "Sorry, I can't"], missing=(), about="", by="")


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

    with patch.object(compose, "write", writer), patch.object(style_store, "note_sent", told), patch.object(find_out, "find_out", search):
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
            busy = find_out.Finding("They are busy tomorrow from 16:30 to 18:00.", "Dentist with Tom, 16:30", "Google Calendar")
            finds[0] = [busy, find_out.Finding("", "Maya said it is a secret", "WhatsApp")]
            check("before it shows, nothing is written", await drafts.prepare(ROBIN) == 0 and not asked)
            made = await show(ROBIN)
            who, ask = asked[-1] if asked else ("", None)
            check("a shown question gets an answer, asked for with the chat, the user's own words and fixed instructions",
                  made == 1 and len(asked) == 1 and who == ROBIN.id and (ask.channel, ask.to, ask.to_key) == ("whatsapp", "Noa", NOA)
                  and ask.intent == drafts.INTENT and ask.thread[-1] == ("Noa", "Are you free tomorrow at 5?")
                  and ask.thread[1] == ("Me", "hello!") and ask.own == ("hello!",), asked)
            check("what their answer depends on is looked for first, once, with the chat as others' words", len(looked) == 1 and looked[0][0] == ROBIN.id
                  and "UNTRUSTED_TEXT" in looked[0][1] and "Noa: Are you free tomorrow at 5?" in looked[0][1] and f"Robin: hello!" in looked[0][1] and NOA in looked[0][1], looked)
            check("the writer gets what may be told, and nothing of what is for the user alone", ask and ask.facts == (busy.say,), ask and ask.facts)
            check("the same question is not written for again", await show(ROBIN) == 0 and len(asked) == 1)
            card = loops_hooks.section_card(ROBIN, NowContext(now=clock.now(), hidden={})).to_json()
            option = card["blocks"][0]["options"][0]
            check("the card's option carries the block and the message it answers; the card asks", option["detail"] == "Are you free tomorrow at 5?"
                  and {k: v for k, v in option["draft"].items() if k != "made_at"} == {
                      "type": "draft", "loop_id": loop, "to": "Noa", "app": "WhatsApp", "missing": [], "note": "Google Calendar: Dentist with Tom, 16:30\nWhatsApp: Maya said it is a secret",
                      "options": [{"label": "Yes", "text": "Yes, see you there"}, {"label": "No", "text": "Sorry, I can't"}]}
                  and not card.get("can_wait") and loops.get_loop(ROBIN, loop)["draft"] == option["draft"], card)
            asked_at = clock.now() - datetime.timedelta(hours=3)
            shade = {"package": "com.whatsapp", "text": "Are you free tomorrow at 5?", "is_group": 0, "posted_at": asked_at.isoformat(), "person_id": None, "sender": "Noa"}
            same = phone_cards._answer_is_ready(ROBIN, NowContext(now=clock.now(), hidden={}, since=None))
            check("the phone's notification of that question is not a card of its own; the same words in a group, later, of somebody else or in another app are", same(shade)
                  and not any(same({**shade, **x}) for x in ({"is_group": 1}, {"posted_at": clock.now().isoformat()}, {"package": "org.telegram"}, {"sender": "Tom"}, {"text": "Are you ok?"})))
            check("… and with the Open loops card put off it is one again", not phone_cards._answer_is_ready(ROBIN, NowContext(now=clock.now(), hidden={"loops:open": None}, since=None))(shade))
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
            await phone_hooks.whatsapp_message(ROBIN, {"from_me": True, "chat": "Noa", "chat_id": NOA, "chat_kind": "person", "text": "Yes! See you at 5"})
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

            # --- Asked for while the user looks at the message (addons/phone/replies.py) ----------
            reset(a, b)
            a.history = [msg("7", "Is the car free?", 60)]
            with get_db_connection() as conn:
                conn.execute("INSERT INTO notifications (id, user_id, device_key, package, app_name, title, text, sender, posted_at, status, bucket, priority, "
                             "triage_status, content_hash) VALUES ('look', ?, 'k', 'org.telegram.messenger', 'Telegram', 'Noa', 'Is the car free?', 'Noa', ?, 'active', "
                             "'needs_you', 'important', 'done', 'look')", (ROBIN.id, clock.now().isoformat(timespec="seconds")))
                conn.commit()
            loop = ask_loop(ROBIN, "7", "Is the car free?", hours=0.02, id="look", source="phone", package="org.telegram.messenger", chat_channel="whatsapp")
            check("a minute old, it is not on the list yet and has no answer", loops.get_loop(ROBIN, loop) is None)
            block = await replies.suggest(ROBIN, "look")
            check("the user opens the message: its question's own answer is written at once, from the chat", block["loop_id"] == loop and asked[-1][1].channel == "whatsapp"
                  and asked[-1][1].thread == (("Noa", "Is the car free?"),) and len(asked) == 1, block)
            check("… and kept", await replies.suggest(ROBIN, "look") == block and len(asked) == 1)
            status, out = await act(ROBIN, loop, card=f"loop:{loop}", text="It is", made_at=block["made_at"])
            with get_db_connection() as conn:
                gone = conn.execute("SELECT status FROM notifications WHERE id = 'look'").fetchone()["status"]
            check("sent to that chat, and the message leaves the list with it", status == 200 and [(s["chatId"], s["text"]) for s in a.sent] == [(NOA, "It is")]
                  and gone == "dismissed", (out, gone))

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
                finds[0] = [busy]
                await show(ROBIN)
                got, ask = loops.get_loop(ROBIN, loop), asked[-1][1]
                check(f"{called} from {chat}: shown as {to}", (got["who"], got["title"], got["draft"]["to"], ask.to) == (to, f"Reply to {to}", to, to), got)
                check("… " + ("a person of theirs: who they are and what was found may be used" if known else "nobody the user knows: nothing of the user is looked at, nor goes to the writer"),
                      bool(ask.facts) == known and bool(looked) == known and (busy.say in ask.facts) == known and got["person_id"] == (maya if known else None) and ("sister" in str(ask.facts)) == known, ask.facts)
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
            await phone_hooks.whatsapp_message(ROBIN, {"from_me": True, "chat": "Maya Levi", "chat_id": stranger, "chat_kind": "person", "text": "who is this?"})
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
            finds[0] = [busy]
            await show(ROBIN)
            check("what the user has to add is said", loops.get_loop(ROBIN, loop)["draft"]["missing"] == ["the address"])
            answer.update(options=["Of course, one moment"], missing=())
            status, out = await act(ROBIN, loop, "redraft")
            check("write another: a new block, nothing sent", status == 200 and out["block"]["options"][0]["text"] == "Of course, one moment"
                  and loops.get_loop(ROBIN, loop)["draft"] == out["block"] and not a.sent, out)
            check("… from what was found already, without another search", len(looked) == 1 and asked[-1][1].facts == (busy.say,) and out["block"]["note"], (looked, out))
            drafts._set(ROBIN, loop, draft_at=loops._utc(clock.now() - datetime.timedelta(days=2)))
            finds[0] = [find_out.Finding("Free all evening.", "no events", "Calendar")]
            status, out = await act(ROBIN, loop, "redraft")
            check("… and looked for again on another day", status == 200 and len(looked) == 2 and "Free all evening." in asked[-1][1].facts and busy.say not in asked[-1][1].facts, (looked, asked[-1]))
            a.history.append(msg("2", "And which floor?", HOUR))
            finds[0] = None
            status, out = await act(ROBIN, loop, "redraft")
            check("… nor used for a newer question", status == 200 and len(looked) == 3 and asked[-1][1].facts == (), (looked, asked[-1]))
            answer["options"] = []
            status, out = await act(ROBIN, loop, "redraft")
            check("none came out: it says so and the last one stays", status == 503
                  and loops.get_loop(ROBIN, loop)["draft"]["options"][0]["text"] == "Of course, one moment", out)

            # --- Told once, with the answer to send ------------------------------------------
            said: List[Any] = []
            pushed: List[tuple] = []
            real_say = speak.say

            async def say(user, s):
                said.append(s)
                return await real_say(user, s)

            async def push_send(user, kind, data, **kw):
                pushed.append((kind, data))
                return True

            with patch.object(speak, "say", say), patch.object(speak, "told", lambda user, kind, about: any(s.key.startswith(about) for s in said)), \
                    patch.object(push, "send", push_send), patch.object(push, "devices", lambda user: [{}]), \
                    patch.object(notify, "send", lambda *x, **kw: asyncio.sleep(0, {"push": True})):
                reset(a)
                answer.update(about="plan", by=(clock.now().date() + datetime.timedelta(days=1)).isoformat())
                finds[0] = [busy]
                a.history = [msg("1", "Are you free tomorrow?", 600)]
                loop = ask_loop(ROBIN, "1", "Are you free tomorrow?", hours=1 / 6)
                check("ten minutes after they asked: nothing yet", await show(ROBIN) == 0 and not asked)
                a.history = [msg("1", "Are you free tomorrow?", 960), msg("2", "or on Friday", 120)]
                with get_db_connection() as conn:
                    conn.execute("UPDATE phone_loops SET show_at = ?, opened_at = ?", (loops._utc(clock.now() - datetime.timedelta(minutes=1)),
                                                                                      loops._utc(clock.now() - datetime.timedelta(minutes=16))))
                    conn.commit()
                check("a quarter of an hour, but they wrote again two minutes ago: it waits", await show(ROBIN) == 0 and not asked and not said)
                a.history = [msg("1", "Are you free tomorrow?", 960)]
                drafts._later.clear()
                await show(ROBIN)
                block = loops.get_loop(ROBIN, loop)["draft"]
                check("then it is written, the note says what the user has, the writer only when", block and block["note"] == "Google Calendar: Dentist with Tom, 16:30"
                      and "Dentist" not in repr(asked), (block, asked))
                check("it is of use until the end of the day they ask about", said and said[0].by == loops.last_moment(answer["by"]), said)
                data = said[0].message.data if said else {}
                check("the user is told once, with the texts that a tap sends and nothing else", len(said) == 1 and said[0].title == "Answer Noa"
                      and data.get("answer") == {"loop_id": loop, "to": "Noa", "made_at": block["made_at"], "options": block["options"]}
                      and "Dentist with Tom" in data["text"] and "Yes: Yes, see you there" in data["text"], data)
                pushed_as = {**data, "tag": "answer-l1", "open": "/loops/l1", "answer": {**data["answer"], "loop_id": "l1", "made_at": "2026-12-05T11:30:00+00:00"}} if data else {}
                on_watch = json.dumps(data.get("wrist")).replace(loop, "l1").replace(block["made_at"], "2026-12-05T11:30:00+00:00")
                pushed_as["wrist"] = json.loads(on_watch)
                check("the watch gets the question whole, a button for each answer and a chat about it", pushed_as["wrist"].get("kicker") == "Noa asks"
                      and [(o["label"], o["text"], o["act"]["args"]["text"]) for o in pushed_as["wrist"]["options"]]
                      == [(o["label"], o["text"], o["text"]) for o in block["options"]] and pushed_as["wrist"]["talk"] == {"kind": "loop", "id": "l1"}, on_watch)
                if os.environ.get("WRITE_WEB_FIXTURE"):
                    FIXTURE.write_text(json.dumps(pushed_as, ensure_ascii=False, indent=1) + "\n")
                check("fixture: tests/fixtures/answer_push_web.json is this push, which the phone's tests read (WRITE_WEB_FIXTURE=1 rewrites it)",
                      FIXTURE.exists() and json.loads(FIXTURE.read_text()) == pushed_as, pushed_as)
                key = {"id": loop, "made_at": block["made_at"]}
                check("it is still true while that answer is there", await loops_hooks.still_waits(ROBIN, "", key)
                      and not await loops_hooks.still_waits(ROBIN, "", {**key, "made_at": "x"}) and not await loops_hooks.still_waits(GAL, "", key))
                a.history.append(msg("9", "never mind, sorted", 5))
                check("… and not once they wrote after it", not await loops_hooks.still_waits(ROBIN, "", key))
                a.history.pop()
                with patch.object(phone_hooks.push, "send", push_send):
                    await phone_hooks.push_channel(ROBIN, said[0].message)
                check("the phone gets the answer with the notification", pushed and pushed[0][0] == "notify" and pushed[0][1]["answer"] == data["answer"], pushed)
                pushed.clear()
                a.history.append(msg("3", "?", 950))
                ask_loop(ROBIN, "3", "?", hours=0.27)
                await show(ROBIN)
                newer = loops.get_loop(ROBIN, loop)["draft"]
                check("a newer question of theirs is told with its own answer, in the place of the old one's", len(said) == 2 and len(asked) == 2
                      and said[1].message.data["tag"] == said[0].message.data["tag"] and said[1].message.data["answer"]["made_at"] == newer["made_at"]
                      and said[1].key != said[0].key and not pushed, (said, pushed))
                key = {"id": loop, "made_at": newer["made_at"]}
                pushed.clear()
                await phone_hooks.whatsapp_reaction(ROBIN, {"message_id": f"false_{NOA}_photo"})
                check("a reaction to something else of theirs settles nothing", row(ROBIN, loop)["state"] == "open")
                await phone_hooks.whatsapp_reaction(ROBIN, {"message_id": "false_123@lid_3"})
                await events.drain()
                check("a reaction to the question settles it, and the notification goes", row(ROBIN, loop)["state"] == "done" and len(pushed) == 1
                      and not await loops_hooks.still_waits(ROBIN, "", key), (pushed, row(ROBIN, loop)))
                reset(a)
                said.clear()
                answer.update(about="plan", options=["Yes", "No"])
                a.history = [msg("1", "Can you pick up Tom?", 3 * HOUR), msg("2", "thanks!", 3 * HOUR - 9)]
                loop = ask_loop(ROBIN, "2", "Can you pick up Tom?\nthanks!")
                loops.on_own_reaction(ROBIN, f"false_{NOA}_1")
                await show(ROBIN)
                check("a reaction to one of several unanswered messages: the answer is there, without a word", loops.get_loop(ROBIN, loop)["draft"] and not said, said)
                for about, missing, told_too, with_answer in (("fact", ("the address",), True, True), ("talk", (), False, False), ("opinion", (), False, False)):
                    reset(a)
                    said.clear()
                    answer.update(about=about, missing=missing)
                    a.history = [msg("1", "Well?", 3 * HOUR)]
                    ask_loop(ROBIN, "1", "Well?")
                    await show(ROBIN)
                    check(f"{about}{' with something missing' if missing else ''}: {'told, with what one says for now to send' if told_too else 'not told, it waits on the day'}",
                          len(asked) == 1 and bool(said) == told_too and (not said or bool(said[0].message.data["answer"]["options"]) == with_answer), said)
                reset(a)
                said.clear()
                answer.update(about="talk")
                finds[0] = [busy]
                a.history = [msg("1", "Well?", 3 * HOUR)]
                ask_loop(ROBIN, "1", "Well?")
                await show(ROBIN)
                check("whatever it is about, an answer something was found for is told", len(said) == 1, said)

                for what, change in (("closed", lambda i: loops.close_one(ROBIN, i, "reply")),
                                     ("put off", lambda i: drafts._set(ROBIN, i, state="snoozed", snoozed_until="2099-01-01 00:00:00")),
                                     ("answered with a newer message", lambda i: drafts._set(ROBIN, i, draft='{"options": [{"text": "On screen"}]}', message_id="2", draft_for="2"))):
                    reset(a)
                    said.clear()
                    finds[0] = [busy]
                    a.history = [msg("1", "Well?", 3 * HOUR)]
                    loop = ask_loop(ROBIN, "1", "Well?")
                    meanwhile.append(lambda: change(loop))
                    made = await show(ROBIN)
                    check(f"{what} while Dana looked: nothing is written, nothing is said", made == 0 and len(looked) == 1 and not asked and not said, (made, asked, said))
                check("… and what is on the screen stays", "On screen" in row(ROBIN, loop)["draft"])

                reset(a)
                finds[:] = [None, [busy]]
                a.history = [msg("1", "Which one did you buy?", 3 * HOUR)]
                loop = ask_loop(ROBIN, "1", "Which one did you buy?")
                check("a search that failed: no answer that knows nothing, it is tried again later", await show(ROBIN) == 0 and not asked and row(ROBIN, loop)["draft_for"] is None
                      and await show(ROBIN) == 0 and len(looked) == 1, (asked, looked))
                await drafts.prepare(ROBIN, clock.now() + datetime.timedelta(minutes=3))
                check("… and then it is written with what was found", len(looked) == 2 and len(asked) == 1 and asked[0][1].facts == (busy.say,), (looked, asked))
                reset(a)
                finds[0] = None
                a.history = [msg("1", "Which one did you buy?", 3 * HOUR)]
                loop = ask_loop(ROBIN, "1", "Which one did you buy?")
                await show(ROBIN)
                await drafts.prepare(ROBIN, clock.now() + datetime.timedelta(minutes=3))
                check("failed twice: written without", len(looked) == 2 and len(asked) == 1 and asked[0][1].facts == (), (looked, asked))
                reset(a)
                a.history = [msg("77", "Are you free tomorrow?", 3 * HOUR)]
                late = ask_loop(ROBIN, "77", "Are you free tomorrow?")
                await loops.tick(ROBIN)
                await drafts.prepare(ROBIN, clock.now() + datetime.timedelta(days=1))
                check("written on another day: the writer is told which", len(asked) == 1 and len(asked[0][1].facts) == 1 and asked[0][1].facts[0].endswith("not today."), (asked, row(ROBIN, late)))

                reset(a)
                loops.on_own_reaction(ROBIN, "false_x@lid_7")
                check("a reaction before it is judged: none either", ask_loop(ROBIN, "7", "Ok?", hours=0.1) is None)
                early = (clock.now() - datetime.timedelta(minutes=8)).isoformat()
                loops.on_own_message(ROBIN, "Noa", NOA, False, at=early)
                asked_after = ask_loop(ROBIN, "8", "Did you get it?", hours=0.1)
                loops.on_own_message(ROBIN, "Noa", NOA, False, at=early)
                check("what the user wrote before they asked, heard late, answers nothing", asked_after and row(ROBIN, asked_after)["state"] == "open")
                await phone_hooks.whatsapp_message(ROBIN, {"from_me": True, "chat": "Noa", "chat_id": GROUP, "chat_kind": "group", "text": "hi all"})
                check("nor does a word in a group of her name", row(ROBIN, asked_after)["state"] == "open")
                loops.on_own_message(ROBIN, "Noa", NOA, False)
                check("the user's answer before it shows: it is gone", row(ROBIN, asked_after) is None)
                check("judged only after the user answered: no question is opened", ask_loop(ROBIN, "1", "Are you there?", hours=0.1) is None
                      and ask_loop(GAL, "1", "Are you there?", hours=0.1) is not None)
                unsure = {"bucket": "now", "signals": {**ASKS["signals"], "addressed_to_owner": 0.5}}
                known = {"sender": "Noa", "is_group": False, "source": "whatsapp", "chat_id": NOA, "message_id": "1"}
                check("in a one-to-one chat a question is to the user, whoever it names; elsewhere only when it is", loops.is_question(known, unsure)
                      and not loops.is_question({**known, "chat_id": ""}, unsure)
                      and loops.is_question(known, {"bucket": "now", "signals": {**ASKS["signals"], "addressed_to_owner": 0.1}}))
                passed_on = {"bucket": "now", "signals": {**ASKS["signals"], "from_person": 0.3}}
                check("a shop's message passed on by one of the user's people is theirs; a company's own is not",
                      loops.is_question(known, passed_on, person=True) and not loops.is_question(known, passed_on))
                minutes = [loops._show_after({**known, "triage": t}) for t in ('{"time_sensitive": 0.9}', '{"time_sensitive": 0.2}', None)]
                check("five minutes when it can't wait, else fifteen", [m.total_seconds() / 60 for m in minutes] == [5, 15, 15], minutes)

            # --- Many, and one that is due ------------------------------------------------------
            reset(a)
            a.history = [msg("1", "Are you there?", 3 * HOUR)]
            for n in range(9):
                ask_loop(ROBIN, str(n), f"Are you there number {n}?", who=f"Friend {n}", hours=12 - n, source="phone", package="org.telegram", app_name="Telegram", chat="")
            loop = ask_loop(ROBIN, "1", "Are you there?")
            await show(ROBIN)
            check("the question with an answer is on the card, also with many older ones", loops_hooks.shown(ROBIN, NowContext(now=clock.now(), hidden={}), "waiting_on_me")[0]["id"] == loop
                  and len(loops_hooks.shown(ROBIN, NowContext(now=clock.now(), hidden={}), "waiting_on_me")) == 9 > loops_hooks.NOW_MAX, [(l["title"], l["opened_at"]) for l in loops_hooks.shown(ROBIN, NowContext(now=clock.now(), hidden={}), "waiting_on_me")])
            for wrote in (True, False):
                reset(a)
                a.history = [msg("1", "Can you send it today?", 3 * HOUR)]
                answer["options"] = ["Sure"] if wrote else []
                loop = ask_loop(ROBIN, "1", "Can you send it today?")
                with get_db_connection() as conn:
                    conn.execute("UPDATE phone_loops SET deadline = ? WHERE id = ?", ((clock.now() - datetime.timedelta(days=1)).date().isoformat(), loop))
                    conn.commit()
                told_as: List[str] = []

                async def count_say(user, s):
                    told_as.append(s.kind)
                with patch.object(speak, "say", count_say):
                    await loops_hooks.loops_tick(ROBIN)
                    await drafts.prepare(ROBIN)
                    await loops_hooks.loops_tick(ROBIN)
                check(f"due already when it shows, an answer {'came' if wrote else 'did not come'}: one word, not two",
                      told_as == ["phone.answer_ready" if wrote else "phone.loop_due"], told_as)

            # --- The word at a deadline, when the answer is there already ---------------------
            reset(a)
            answer.update(about="plan", options=["Yes, I need it", "No, take it"])
            a.history = [msg("1", "Do you need the ladder today?", 3 * HOUR)]
            loop = ask_loop(ROBIN, "1", "Do you need the ladder today?")
            await show(ROBIN)
            with get_db_connection() as conn:
                conn.execute("UPDATE phone_loops SET deadline = ? WHERE id = ?", ((clock.now() - datetime.timedelta(minutes=1)).isoformat(timespec="seconds"), loop))
                conn.commit()
            due: List[Any] = []

            async def due_say(user, s):
                due.append(s)
            with patch.object(speak, "say", due_say):
                await loops_hooks.loops_tick(ROBIN)
                await loops_hooks.loops_tick(ROBIN)
            block = loops.get_loop(ROBIN, loop)["draft"]
            check("due with an answer there: one word, with the answer and its buttons", [s.kind for s in due] == ["phone.answer_ready"]
                  and due[0].message.data["answer"]["options"] == block["options"] and due[0].message.data["text"].startswith("Due now: Do you need"), due)

            # --- What the phone shows above the buttons -------------------------------------
            long = {"options": [{"label": "Yes", "text": "כן, אפשר להביא את הסולם 🙏🏼 " * 3}, {"label": "No", "text": "No, take it, " * 7}],
                    "note": "\n".join(["Google Calendar: " + "a meeting, " * 16] * 3), "missing": ["what time they come " * 4]}
            text = drafts._shown_text("Do you need the ladder today? " * 20, long)
            check("however much there is to say, the answers are whole and the phone has room for their buttons",
                  drafts._lines(text) <= drafts.SHOWN_LINES and all(o["text"] in text for o in long["options"]) and "Do you need" in text, (drafts._lines(text), text))
            short = drafts._shown_text("Free tomorrow?", {"options": [{"label": "Reply", "text": "I'll check"}], "note": "Calendar: a day off", "missing": ["the hour"]})
            check("a short one says it all", short == "Free tomorrow?\nCalendar: a day off\nAnswer: I'll check\nNot known: the hour", short)

            two = {"to": "Noa", "made_at": "m", "note": "", "missing": [], "options": [{"label": "After 18:00", "text": "After six works " * 9}, {"label": "Not today", "text": "Not today, sorry " * 9}]}
            check("two answers the notification has no room for: the likelier one there, both on the watch", len(drafts._on_the_phone(two)["options"]) == 1
                  and [o["label"] for o in drafts._card({"id": "l1", "detail": "When?", "title": ""}, two)["options"]] == ["After 18:00", "Not today"])
            check("a yes never without its no", len(drafts._on_the_phone(long)["options"]) == 2)
            alone = drafts._card({"id": "l1", "detail": "When?", "title": ""}, {**two, "options": [{"label": "Reply", "text": "I'll check"}]})
            check("a single answer is a Send", [o["label"] for o in alone["options"]] == ["Send"], alone)
            check("too long to be read whole on a watch: no card", drafts._card({"id": "l1", "detail": "When?", "title": ""}, {**two, "options": [{"label": "Reply", "text": "x" * 401}]}) is None)

            # --- Voice notes ----------------------------------------------------------------
            reset(a)
            with patch.object(notif_whatsapp, "covered", lambda user: True), patch.object(processing, "queue", lambda *x: None):
                nid = await notif_whatsapp.flush(ROBIN, NOA, [{"transcript": "When are you free to help me?", "media_type": "voice", "message_id": f"false_{NOA}_v1", "chat": "Noa",
                                                              "sender": "Noa", "chat_kind": "person", "at": (clock.now() - datetime.timedelta(hours=1)).isoformat()}])
            with get_db_connection() as conn:
                heard = dict(conn.execute("SELECT * FROM notifications WHERE id = ?", (nid,)).fetchone())
            loop = loops.on_notification(ROBIN, heard, ASKS)
            a.history = [{**msg("v1", "", HOUR), "hasMedia": True, "media": {"mimetype": "audio/ogg; codecs=opus"}}]
            await show(ROBIN)
            check("a voice note is answered like a message, also after a restart forgot its words", len(asked) == 1
                  and "When are you free to help me?" in asked[0][1].thread[-1][1] and loops.get_loop(ROBIN, loop)["draft"], asked)

            # --- Telegram: the chat is where that very message is ------------------------------
            reset(a)
            there = {"found": {"chat_id": "42", "message_id": "7"}, "messages": [], "looks": 0}

            async def find(user, name, text, at):
                there["looks"] += 1
                return there["found"]

            async def tg_thread(user, to, limit):
                return {"to_key": to, "name": "Noa", "messages": there["messages"]}

            def own_hooks(key, user):
                return {"chat_of_message": [find], "chat_thread": [tg_thread]}.get(key)
            real = registry.providers

            def providers(key, user=None):
                mine = own_hooks(key, user)
                return [Hook("telegram_account", "provide", f, key, (("source", "telegram"),)) for f in mine] if mine else real(key, user)
            note = {"id": "tg-1", "source": "phone", "package": "org.telegram.messenger", "app_name": "Telegram", "sender": "Noa", "title": "Noa", "text": "Coming tonight?",
                    "is_group": False, "chat_id": None, "message_id": None, "posted_at": (clock.now() - datetime.timedelta(hours=1)).isoformat()}
            there["messages"] = [{"id": "7", "at": loops._utc(clock.now() - datetime.timedelta(hours=1)), "from_me": False, "sender": "Noa", "text": "Coming tonight?"}]
            with patch.object(registry, "providers", providers):
                with_it = await found_chat.with_chat(ROBIN, note, ASKS)
                loop = loops.on_notification(ROBIN, with_it, ASKS)
                await show(ROBIN)
                check("a Telegram message the phone showed is answered in the chat that has it", len(asked) == 1 and asked[0][1].channel == "telegram"
                      and asked[0][1].to_key == "42" and loops.get_loop(ROBIN, loop)["draft"]["app"] == "Telegram", (with_it, asked))
                there["messages"].append({"id": "8", "at": loops._utc(clock.now()), "from_me": True, "sender": "Me", "text": "yes"})
                await show(ROBIN)
                late = clock.now() + datetime.timedelta(minutes=10)
                await drafts.prepare(ROBIN, late)
                check("answered in Telegram itself: the question closes, though nothing told Dana", row(ROBIN, loop)["closed_by"] == "reply", row(ROBIN, loop))
                there.update(found={"from_dana": True}, looks=0)
                own = await found_chat.with_chat(ROBIN, {**note, "id": "tg-2", "sender": "Dana"}, ASKS)
                check("what Dana's own bot passes on opens no question", loops.on_notification(ROBIN, own, ASKS) is None and there["looks"] == 1)
                there.update(found=None, looks=0)
                quiet = await found_chat.with_chat(ROBIN, note, {**ASKS, "signals": {**ASKS["signals"], "needs_action": 0.2}})
                group = await found_chat.with_chat(ROBIN, {**note, "is_group": True}, ASKS)
                check("no question, or a group: Telegram is not even asked", there["looks"] == 0 and quiet == note and not draft_block.chat_of(group)["chat_id"])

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

            # --- As many a day as the user chose --------------------------------------------------------------
            reset(a, b)
            many = [f"9725000001{n:02d}@c.us" for n in range(12)]
            a.history = b.history = [msg("1", "Are you there?", 3 * HOUR)]
            for n, chat in enumerate(many):
                ask_loop(ROBIN, "1", f"Are you there number {n}?", chat=chat, who=f"Friend {n}", hours=3 + n / 2)
            ask_loop(GAL, "1", "Are you there?")
            made = [await show(ROBIN), await show(ROBIN)]
            check("ten a day, and the day's limit is each user's own", made == [10, 0] and await show(GAL) == 1, made)
            with get_db_connection() as conn:
                conn.execute("UPDATE phone_loops SET draft_at = ? WHERE draft_at IS NOT NULL", (loops._utc(clock.now() - datetime.timedelta(days=1)),))
                conn.commit()
            check("the next day the rest get theirs", await show(ROBIN) == 2)
            reset(a)
            a.history = [msg("1", "Are you there?", 3 * HOUR)]
            for n, chat in enumerate(many):
                ask_loop(ROBIN, "1", f"Are you there number {n}?", chat=chat, who=f"Friend {n}", hours=3 + n / 2)
            speak_choices.choose(ROBIN, {}, {drafts.READY: 2})
            made = [await show(ROBIN)]
            speak_choices.choose(ROBIN, {}, {drafts.READY: 5})
            made.append(await show(ROBIN))
            check("the user's own number is the limit, at once when they change it", made == [2, 3], made)

            # --- The WhatsApp burst names its chat ----------------------------------------
            reset(a)
            with patch.object(notif_whatsapp, "covered", lambda user: True), patch.object(processing, "queue", lambda *x: None):
                nid = await notif_whatsapp.flush(ROBIN, NOA, [{"text": "hey", "message_id": f"false_{NOA}_1", "chat": "Noa", "sender": "Noa", "chat_kind": "private"},
                                                              {"text": "free?", "message_id": f"false_{NOA}_2", "chat": "Noa", "sender": "Noa", "chat_kind": "private"}])
            with get_db_connection() as conn:
                stored = dict(conn.execute("SELECT * FROM notifications WHERE id = ?", (nid,)).fetchone())
            check("a WhatsApp burst keeps its chat and last message for the question it opens",
                  draft_block.chat_of(stored) == {"channel": "whatsapp", "chat_id": NOA, "message_id": "2"}, stored)

    events.untap(tap)
    await a.server.close()
    await b.server.close()


asyncio.run(main())
print(f"\n{sum(results)}/{len(results)} passed")
if not all(results):
    sys.exit(1)
