"""Where How you write learns from, at the messaging add-ons (docs/style.md): their ``style_source`` and
``chat_thread`` providers against fakes (WAHA over HTTP, a Telethon client, a Gmail service).

Covers: WhatsApp gives only what the user typed (not passed on, not sent by a program, not a file's name),
per person and group, at most 40 a chat, without downloading, skipping left-out chats and their own chat,
and keeps going when one chat fails; their own voice notes, never others'; Telegram without channels, bots
and forwards; sent mail without the quoted chain, forwards, calendar answers and the signature; the chat a
name means, or a sentence when none does; only the asking user's account; ``send_text``: to the id
``chat_thread`` gives and nothing else, once, never to a name.

Run: bin/test test_style_sources
"""

import asyncio
import base64
import datetime as dt
import os
import sys
import time
from types import SimpleNamespace
from typing import Any, Dict, List
from unittest.mock import AsyncMock, patch

import httpx

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("style_sources_test")
from cryptography.fernet import Fernet
os.environ["CREDENTIALS_KEY"] = Fernet.generate_key().decode()
os.environ["GOOGLE_CLIENT_ID"] = "fake-id"
os.environ["GOOGLE_CLIENT_SECRET"] = "fake-secret"
sys.path.insert(0, str(testenv.SERVER))

from core import action_log, day, db, users
db.migrate()
users.bootstrap()
import addons  # noqa: F401 — registers every addon

from core.addons import MaybeSent, registry, store
from addons.gmail import client as gmail_client, style as gmail_style
from addons.telegram_account import client as tg
from addons.whatsapp import messages as wa_messages, style as wa_style
from testfakes import FakeWAHA

ROBIN = users.first_admin()
GAL = users.create("Gal", telegram_ids=[222])
MAYA = users.create("Maya", telegram_ids=[333])
results: List[tuple] = []


def check(name: str, cond: Any, detail: Any = "") -> None:
    results.append((name, bool(cond)))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))


def registry_contact(user, channel: str):
    return next(h.func for h in registry.providers("chat_contact", user) if registry.source_of(h) == channel)


def source(user, key: str):
    return next((s for h in registry.providers("style_source", user) if h.addon != "style" for s in h.func(user) if s.key == key), None)


async def thread(user, channel: str, to: str):
    hook = next((h for h in registry.providers("chat_thread", user) if registry.source_of(h) == channel), None)
    return await hook.func(user, to, 40) if hook else None


async def send(user, channel: str, to_key: str, text: str) -> str:
    """What the channel's ``send_text`` answers, or why it did not send."""
    hook = next(h for h in registry.providers("send_text", user) if registry.source_of(h) == channel)
    try:
        return await hook.func(user, to_key, text, reply_to="")
    except MaybeSent as e:
        return f"maybe: {e}"
    except ValueError as e:
        return f"refused: {e}"


NOA, FAMILY = "972500000011@c.us", "120363000000000001@g.us"
ME = "972500000001@c.us"


async def test_whatsapp() -> None:
    waha = FakeWAHA("A", "key-a", {"default": {"id": ME, "pushName": "Robin"}}, (NOA, "Noa"), "Noa",
                    {FAMILY: "Family", "120363000000000009@newsletter": "News", ME: "Robin"})
    await waha.start()
    store.connect(ROBIN, "whatsapp", credentials={"url": waha.url, "api_key": "key-a", "session": "default"})
    store.update(ROBIN, "whatsapp", account=ME)
    now = int(time.time())

    def m(n: int, body: str, me: bool = True, **more) -> Dict[str, Any]:
        return {"id": f"{str(me).lower()}_x_{n}", "timestamp": now - 1000 + n, "fromMe": me, "body": body, "source": "app", **more}
    waha.history = [m(1, "are you coming?", False), m(2, "yep"), m(3, "news from someone", _data={"message": {"contextInfo": {"isForwarded": True}}}),
                    m(4, "sent by a program", source="api"), m(5, "plan.pdf", hasMedia=True, media={"filename": "plan.pdf"}),
                    m(6, "look at this view", hasMedia=True, media={"mimetype": "image/jpeg"}),
                    {**m(7, "from two years ago"), "timestamp": now - 800 * 86400}] + [m(10 + n, f"line number {n}") for n in range(60)]
    s = source(ROBIN, "whatsapp")
    waha.message_queries.clear()
    got = await s.items(set(), 400)
    chat = [i for i in got if i.to_key == NOA]
    check("whatsapp: at most 40 a chat, newest first; people and groups apart; no channel, no chat with oneself",
          len(chat) == 40 and chat[0].text == "line number 59" and {i.to_key: i.register for i in got} == {NOA: "chat", FAMILY: "group"},
          [(i.to_key, i.text) for i in got][:3])
    check("whatsapp: nothing is downloaded", all(q["downloadMedia"] == ["false"] for q in waha.message_queries))
    waha.history = waha.history[:7]
    got = await s.items({FAMILY}, 400)
    check("whatsapp: only what the user wrote, with what it answers; a left-out chat is not read",
          [(i.text, i.answers) for i in got] == [("look at this view", "are you coming?"), ("yep", "are you coming?")], got)
    read = wa_messages.history

    async def flaky(conn, chat_id, **kw):
        if chat_id == NOA:
            raise RuntimeError("slow")
        return await read(conn, chat_id, **kw)
    wa_style.messages.history = flaky
    check("whatsapp: a chat that fails is skipped", {i.to_key for i in await s.items(set(), 400)} == {FAMILY})
    try:
        await s.items({FAMILY}, 400)
        failed = False
    except RuntimeError:
        failed = True
    wa_style.messages.history = read
    check("whatsapp: when none can be read it says so", failed)

    conn = store.require(ROBIN, "whatsapp")
    wa_messages.remember_transcript(conn, f"true_{NOA}_V1", "I said this out loud")
    wa_messages.remember_transcript(conn, f"false_{NOA}_V2", "Noa said this")
    voice = await source(ROBIN, "whatsapp_voice").items(set(), 400)
    check("whatsapp voice notes: the user's own only", [(i.text, i.to_key, i.to) for i in voice] == [("I said this out loud", NOA, "Noa")], voice)
    found = await thread(ROBIN, "whatsapp", "Noa")
    check("whatsapp: the chat a name means, with both sides", found["to_key"] == NOA and found["messages"][0]["text"] == "from two years ago"
          and any(not x["from_me"] and x["text"] == "are you coming?" for x in found["messages"]), found)
    by_id = await thread(ROBIN, "whatsapp", NOA)
    check("whatsapp: the same chat by its id, each message with its id and time", by_id["to_key"] == NOA and by_id["messages"] == found["messages"]
          and found["messages"][-1]["id"] == "true_x_6" and dt.datetime.fromisoformat(found["messages"][-1]["at"]).timestamp() == now - 994, by_id)
    said = await send(ROBIN, "whatsapp", NOA, "On my way")
    check("whatsapp: a text goes to the chat with that id", said == "true_A_MSG" and waha.sent == [{"session": "default", "chatId": NOA, "text": "On my way"}], (said, waha.sent))
    said = await send(ROBIN, "whatsapp", "Noa", "On my way")
    waha.down = True
    failed_send = await send(ROBIN, "whatsapp", NOA, "On my way")
    waha.down = False
    check("whatsapp: never to a name, and a failure is a sentence", said.startswith("refused: That is not") and len(waha.sent) == 1
          and failed_send == "refused: WhatsApp did not take the message. Nothing was sent.", (said, failed_send))
    line = day._logged(ROBIN, dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=1))
    check("whatsapp: on the day's line the one that left is theirs by the chat's name, and one that failed didn't work",
          [(x["by"], x["kind"], x["title"].startswith("You sent")) for x in line] == [("you", "failed", False), ("you", "action", True)]
          and "Noa" in line[1]["title"], line)
    for name, end in (("no answer in time", httpx.ReadTimeout("slow")), ("an error on its side", httpx.Response(500, text="boom"))):
        with patch.object(httpx.AsyncClient, "post", AsyncMock(side_effect=[end])):
            said = await send(ROBIN, "whatsapp", NOA, "On my way")
        line = day._logged(ROBIN, dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=1))[0]
        check(f"whatsapp: {name}: it may have been sent, also on the day's line", said == "maybe: It may have been sent. Look in the chat first."
              and (line["by"], line["kind"], line["note"]) == ("you", "action", "It may have been sent"), (said, line))
    with patch.object(httpx.AsyncClient, "post", AsyncMock(side_effect=httpx.ConnectError("no"))):
        said = await send(ROBIN, "whatsapp", NOA, "On my way")
    check("whatsapp: one that was never reached sent nothing", said == "refused: WhatsApp could not be reached. Nothing was sent.", said)
    known = registry_contact(ROBIN, "whatsapp")
    check("whatsapp: whose a chat is: its number, and a name only when the user saved one", known(ROBIN, NOA) == {"own": "", "number": "972500000011"}
          and known(ROBIN, "123456789012345@lid") == {"own": "", "number": ""}, known(ROBIN, NOA))
    try:
        await thread(ROBIN, "whatsapp", "Nobody Here")
        said = ""
    except ValueError as e:
        said = str(e)
    check("whatsapp: a name nobody has is a sentence, not a guess", bool(said))
    check("whatsapp: not there for a user without it", source(GAL, "whatsapp") is None and await thread(GAL, "whatsapp", "Noa") is None)
    await waha.server.close()


async def test_telegram() -> None:
    now = dt.datetime.now(dt.timezone.utc)

    def m(n: int, text: str, out: bool = True, **more) -> SimpleNamespace:
        return SimpleNamespace(id=n, date=now - dt.timedelta(minutes=100 - n), message=text, out=out, sender=SimpleNamespace(first_name="Noa"),
                               **{"fwd_from": None, **more})

    def d(cid: int, name: str, kind: str, msgs: List[Any], bot: bool = False) -> SimpleNamespace:
        return SimpleNamespace(id=cid, name=name, is_user=kind == "private", is_group=kind == "group",
                               entity=SimpleNamespace(title=name, bot=bot, msgs=msgs), dialog=None)
    chats = [d(42, "Noa", "private", [m(1, "coming?", False), m(2, "omw"), m(3, "passed on", fwd_from=object())]),
             d(-7, "Book Club", "group", [m(4, "I liked the ending")]), d(-8, "My channel", "channel", [m(5, "a post")]),
             d(99, "Some bot", "private", [m(6, "/start now")], bot=True), d(777000, "Telegram", "private", [m(7, "hm")])]

    class Client:
        async def connect(self): ...
        async def disconnect(self): ...
        async def is_user_authorized(self): return True

        async def iter_dialogs(self):
            for c in chats:
                yield c

        async def get_messages(self, entity, limit=20, **kw):
            return list(reversed(entity.msgs))[:limit]

        async def send_message(self, entity, text, **kw):
            if broken and (e := broken.pop(0)):
                raise e
            sent.append((entity.title, text, kw))
            return SimpleNamespace(id=70 + len(sent))
    sent: List[tuple] = []
    broken: List[Any] = []
    tg.make_client = lambda session, **kw: Client()
    store.connect(ROBIN, "telegram_account", credentials={"session": "S-ROBIN"})
    got = await source(ROBIN, "telegram").items(set(), 400)
    check("telegram: the user's own words to people and groups, not channels, bots or forwards",
          [(i.text, i.to_key, i.register, i.answers) for i in got] == [("I liked the ending", "-7", "group", ""), ("omw", "42", "chat", "coming?")], got)
    check("telegram: a left-out chat is not read", [i.to for i in await source(ROBIN, "telegram").items({"42"}, 400)] == ["Book Club"])
    found = await thread(ROBIN, "telegram", "Noa")
    check("telegram: the chat a name means", found["to_key"] == "42" and [x["from_me"] for x in found["messages"]] == [False, True, True], found)
    check("telegram: each message has its id and time; the chat's id means the same chat", [x["id"] for x in found["messages"]] == ["1", "2", "3"]
          and all(dt.datetime.fromisoformat(x["at"]).tzinfo for x in found["messages"]) and (await thread(ROBIN, "telegram", "42"))["to_key"] == "42", found)
    said = [await send(ROBIN, "telegram", key, "omw") for key in ("42", "Noa", "43")]
    check("telegram: a text goes to the chat with that id, never to a name", said[0] == "71" and [x[:2] for x in sent] == [("Noa", "omw")]
          and all(x.startswith("refused: ") and "Nothing was sent" in x for x in said[1:]), (said, sent))
    title = action_log.entries(ROBIN, limit=1)[0][0]["title"]
    check("telegram: What Dana did says who sent it, and to whom", title.startswith("You sent a Telegram message to ") and "calls themselves Noa" in title, title)
    chats[0].entity.contact, chats[0].entity.phone = True, "15550107"
    await thread(ROBIN, "telegram", "42")
    known = registry_contact(ROBIN, "telegram")
    check("telegram: whose a chat is: the user's own contact, and nothing for a chat that is not there", known(ROBIN, "42") == {"own": "Noa", "number": "15550107"}
          and known(ROBIN, "43") == {"own": "", "number": ""}, known(ROBIN, "42"))
    no = RuntimeError("too long")
    no.code = 400
    long = "a" * (tg.MAX_SEND + 10)
    for name, ends, text, want in (("no answer in time", [asyncio.TimeoutError()], "omw", "maybe: It may have been sent. Look in the chat first."),
                                   ("a broken connection", [ConnectionError()], "omw", "maybe: It may have been sent. Look in the chat first."),
                                   ("the second half refused", [None, no], long, "maybe: Only a part of it was sent. Look in the chat first."),
                                   ("refused", [no], "omw", "refused: ")):
        broken[:] = ends
        said = await send(ROBIN, "telegram", "42", text)
        check(f"telegram: {name}: {want[:28]}", said.startswith(want) and (not want.startswith("refused") or "Nothing was sent" in said), said)


def mail(n: int, to: str, subject: str, body: str, frm: str = "Robin <robin@example.com>", mime: str = "text/plain", thread_id: str = "") -> Dict[str, Any]:
    data = base64.urlsafe_b64encode(body.encode()).decode()
    return {"id": f"g{n}", "threadId": thread_id or f"t{n}", "internalDate": str(int((time.time() - 1000 + n) * 1000)),
            "payload": {"mimeType": mime, "filename": "", "body": {"data": data},
                        "headers": [{"name": "From", "value": frm}, {"name": "To", "value": to}, {"name": "Subject", "value": subject}]}}


class GmailError(Exception):
    def __init__(self, status: int) -> None:
        super().__init__(f"HTTP {status}")
        self.resp = SimpleNamespace(status=status)


async def test_gmail() -> None:
    signature = "\n\nThanks,\nRobin\nRobin Levi, Example Ltd\n+1 555 010 0100\nwww.example.com"
    sent = [mail(1, "Noa <noa@example.com>", "Re: lunch", f"Friday works for me.{signature}\n\nOn Mon, 2 Nov 2026 at 10:00, Noa <noa@example.com> wrote:\n> Friday?"),
            mail(2, "gal@example.com", "Trip", f"I booked nothing yet.{signature}"),
            mail(3, "gal@example.com", "Fwd: offer", "see below\n---------- Forwarded message ---------\nbuy"),
            mail(4, "maya@example.com", "Accepted: Sync", "Robin has accepted"),
            mail(5, "maya@example.com", "Keys", f"They are under the mat.{signature}"),
            mail(6, "maya@example.com", "Late", "Running late, sorry\n\nSent from my phone")]
    theirs = mail(0, "robin@example.com", "lunch", "Friday?", frm="Noa <noa@example.com>", thread_id="t1")
    every = {x["id"]: x for x in [*sent, theirs]}
    asked: List[str] = []
    out: List[Dict[str, Any]] = []
    broken: List[Exception] = []

    def call(fn):
        return SimpleNamespace(execute=fn)

    class Service:
        def users(self): return self
        def messages(self): return SimpleNamespace(list=self.list, send=self.send, get=lambda userId, id, **kw: call(lambda: every[id]))

        def list(self, userId, q="", maxResults=100):
            asked.append(q)
            rows = sent if "in:sent" in q else [x for x in every.values() if q.split('"')[1].lower() in str(x["payload"]["headers"]).lower()]
            return call(lambda: {"messages": [{"id": x["id"], "threadId": x["threadId"]} for x in sorted(rows, key=lambda x: -int(x["internalDate"]))]})

        def send(self, userId, body):
            out.append(body)

            def go():
                if broken:
                    raise broken.pop()
                return {"id": "sent1"}
            return call(go)

        def threads(self): return SimpleNamespace(get=lambda userId, id, **kw: call(lambda: {"messages": [x for x in every.values() if x["threadId"] == id]}))

        def new_batch_http_request(self, callback):
            queue: List[tuple] = []
            return SimpleNamespace(add=lambda r, request_id: queue.append((request_id, r)),
                                   execute=lambda: [callback(k, r.execute(), None) for k, r in queue])
    gmail_client.service = lambda conn: Service()
    gmail_style.PAUSE_SECONDS = 0
    store.connect(ROBIN, "gmail", credentials={"refresh_token": "r"}, account="robin@example.com")
    s = source(ROBIN, "gmail")
    got = {i.to_key + "/" + i.id: i for i in await s.items(set(), 400)}
    check("gmail: what the user wrote, without the quoted chain, forwards, calendar answers and the signature; how they close stays",
          {k: i.text for k, i in got.items()} == {
              "noa@example.com/g1": "Friday works for me.\n\nThanks,\nRobin", "gal@example.com/g2": "I booked nothing yet.\n\nThanks,\nRobin",
              "maya@example.com/g5": "They are under the mat.\n\nThanks,\nRobin", "maya@example.com/g6": "Running late, sorry"}
          and {i.register for i in got.values()} == {"mail"}, {k: i.text for k, i in got.items()})
    check("gmail: a left-out address is not learned from", "maya@example.com" not in {i.to_key for i in await s.items({"maya@example.com"}, 400)})
    check("gmail: how many are read is told by one request", await s.count() == 6)
    found = await thread(ROBIN, "gmail", "Noa")
    check("gmail: a name that means one address, with the conversation", found["to_key"] == "noa@example.com"
          and [(x["from_me"], x["text"].split("\n")[0]) for x in found["messages"]] == [(False, "Friday?"), (True, "Friday works for me.")], found)
    question = "19a0b1c2d3e4f5a6"
    every[question] = {**mail(7, "robin@example.com", "dinner", "Eight o'clock?", frm="Maya <maya@example.com>", thread_id="t7"), "id": question}
    found = await thread(ROBIN, "gmail", question)
    check("gmail: a mail's id means its conversation, and whom an answer goes to", (found["to_key"], found["name"]) == (question, "Maya <maya@example.com>")
          and [(x["id"], x["from_me"], x["text"]) for x in found["messages"]] == [(question, False, "Eight o'clock?")], found)
    said = [await send(ROBIN, "gmail", key, "Eight is fine") for key in (question, "maya@example.com")]
    raw = base64.urlsafe_b64decode(out[0]["raw"]).decode() if out else ""
    check("gmail: a text answers that mail in its conversation, to who wrote it; never a new mail to an address", said[0] == "sent1" and len(out) == 1
          and out[0]["threadId"] == "t7" and "maya@example.com" in raw and "Eight is fine" in raw and said[1].startswith("refused: "), (said, out))
    logged = action_log.entries(ROBIN, limit=1)[0][0]
    check("gmail: What Dana did says who sent it, and to whom", logged["title"] == "You sent a mail to Maya <maya@example.com>" and "Eight is fine" in logged["detail"], logged)
    for name, e, want in (("no answer", TimeoutError(), "maybe: It may have been sent. Look in your sent mail first."),
                          ("an error on its side", GmailError(500), "maybe: "), ("refused", GmailError(400), "refused: ")):
        broken[:] = [e]
        answer = await send(ROBIN, "gmail", question, "Eight is fine")
        check(f"gmail: {name}: {want[:8]}", answer.startswith(want) and answer.endswith("Nothing was sent.") == (want == "refused: "), answer)
    # (from, Reply-To) → the one address a tapped answer goes to, "" for nobody
    noga, mine = "Noga <office@noga.example>", "Robin <robin@example.com>"
    for n, (frm, reply_to, to, want) in enumerate((
            (noga, "", "", "office@noga.example"), (noga, "bookings@noga.example", "", "bookings@noga.example"),
            (noga, "Noga <help@mail.noga.example>", "", "help@mail.noga.example"),
            (noga, "someone@else.example", "", "office@noga.example"), (noga, "bookings@noga.example, someone@else.example", "", "office@noga.example"),
            ("Maya <maya@gmail.com>", "gal@gmail.com", "", "maya@gmail.com"), ("no-reply@noga.example", "office@noga.example", "", "office@noga.example"),
            ("no-reply@noga.example", "", "", ""), ("no-reply@noga.example", "someone@else.example", "", ""),
            ("a@noga.example, b@else.example", "", "", ""), (mine, "", "maya@example.com", "maya@example.com"), (mine, "", "maya@example.com, gal@example.com", ""))):
        key = f"19a0b1c2d3e4{n:04x}"
        every[key] = {**mail(20 + n, to or "robin@example.com", "q", "Is it still so?", frm=frm, thread_id=key), "id": key}
        every[key]["payload"]["headers"] += [{"name": "Reply-To", "value": reply_to}] if reply_to else []
        out.clear()
        address = await registry.provider("answer_address", ROBIN).func(ROBIN, key)
        said = await send(ROBIN, "gmail", key, "Yes")
        to_line = [x for x in base64.urlsafe_b64decode(out[0]["raw"]).decode().split("\r\n") if x.lower().startswith(("to:", "cc:"))] if out else []
        try:
            shown = (await thread(ROBIN, "gmail", key))["name"]
        except ValueError:
            shown = ""
        check(f"gmail: from {frm}, answers to {reply_to or 'nothing else'}: {want or 'nobody'}, as shown", address == want
              and (len(to_line) == 1 and want in to_line[0] and "," not in to_line[0] and want in shown if want
                   else not out and not shown and said.startswith("refused: ")), (address, to_line, shown, said))
    try:
        await thread(ROBIN, "gmail", 'x" in:anywhere "')
    except ValueError:
        pass
    check("gmail: search words in a name are not search words", all("in:anywhere" not in q for q in asked), asked)


def test_maya() -> None:
    check("a user with none of them has no source", not [h for h in registry.providers("style_source", MAYA) if h.addon != "style"])


async def main() -> None:
    await test_whatsapp()
    await test_telegram()
    await test_gmail()
    test_maya()


asyncio.run(main())
failed = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(failed)}/{len(results)} passed")
sys.exit(1 if failed else 0)
