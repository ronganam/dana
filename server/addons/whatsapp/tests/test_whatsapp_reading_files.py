"""WhatsApp reading by range / text with paging, and sending a file Dana holds (docs/whatsapp.md).
Run: bin/test test_whatsapp_reading_files

A fake WAHA pages a 3-day chat history newest first and honours limit /
offset / filter.timestamp like WAHA. Checked: read_chat_messages shows the
latest messages oldest first with a "call again with before=" pointer that
reads the next older ones without overlap; after / before keep one day; more than
one WAHA page is fetched with offsets; query finds messages containing a
word over several pages without downloading media; a bad date is refused
before WAHA is asked. send_whatsapp_file sends a call recording, a project
entry's file and a chat image by reference as base64 bytes with their
names (the approval card names the file and its size), still sends a public
URL as a URL, and refuses another user's call / image like a missing one;
Bob's tools reach only his WAHA; Carl (no WhatsApp) has none of them. No
network beyond localhost.
"""

import asyncio
import base64
import datetime
import os
import uuid
from typing import Any, Dict, List, Tuple

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("whatsapp_reading_files_test")
from cryptography.fernet import Fernet
os.environ["CREDENTIALS_KEY"] = Fernet.generate_key().decode()  # a throwaway key for the fake credentials

from core import db, users

db.migrate()
users.bootstrap()
from addons import bootstrap as addons_bootstrap  # noqa: E402
addons_bootstrap.bootstrap()

from core import clock, images, paths  # noqa: E402
from core.addons import registry, store  # noqa: E402
from core.db import get_db_connection  # noqa: E402
from addons.knowledge import entries, files as knowledge_files, projects  # noqa: E402
from addons.whatsapp import tools as wa_tools  # noqa: E402
from testfakes import FakeWAHA  # noqa: E402

results: List[Tuple[str, bool]] = []


def check(name: str, condition: Any, detail: Any = "") -> None:
    results.append((name, bool(condition)))
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f" — {detail}" if detail and not condition else ""))


CONTACT = "15550101234@c.us"
WAHA_A = FakeWAHA("A", "key-a", {"default": {"id": "15550000001@c.us"}}, (CONTACT, "Maya"), "Maya")
WAHA_B = FakeWAHA("B", "key-b", {"default": {"id": "15550000002@c.us"}}, ("15550105678@c.us", "Gal"), "Gal")

ROBIN = users.first_admin()
BOB = users.create("Bob Builder")
CARL = users.create("Carl")  # no WhatsApp

TZ = clock.get_timezone()
DAY1 = datetime.datetime(2026, 11, 30, tzinfo=TZ)
# Three days, one message every 15 minutes; every 10th mentions dinner.
HISTORY = [{"id": f"false_{CONTACT}_M{i:03d}", "timestamp": int((DAY1 + datetime.timedelta(minutes=15 * i)).timestamp()),
            "from": CONTACT, "fromMe": False, "body": f"note {i}" + (" about dinner" if i % 10 == 0 else ""),
            "_data": {"pushName": "Maya"}} for i in range(288)]
WAHA_A.history = HISTORY


async def tool(user, name: str, **args) -> Any:
    with users.acting_as(user):
        return await registry.execute(user, name, args)


def ids(text: str) -> List[str]:
    return [line.split("_M")[1][:3] for line in text.splitlines() if f"{CONTACT}_M" in line]


async def test_reading() -> None:
    out = await tool(ROBIN, "read_chat_messages", chat_id=CONTACT)
    shown = ids(out)
    check("read: the latest 20, oldest first", shown == [f"{i:03d}" for i in range(268, 288)], shown)
    pointer = out.split("before='")[1].split("'")[0] if "before='" in out else ""
    check("read: a pointer to the older ones", pointer == (DAY1 + datetime.timedelta(minutes=15 * 268)).strftime(
        "%Y-%m-%d %H:%M:%S"), out[-200:])
    out = await tool(ROBIN, "read_chat_messages", chat_id=CONTACT, before=pointer)
    check("read: before= the pointer → the next 20 older, no overlap",
          ids(out) == [f"{i:03d}" for i in range(248, 268)], ids(out))

    WAHA_A.message_queries.clear()
    out = await tool(ROBIN, "read_chat_messages", chat_id=CONTACT, after="2026-12-01", before="2026-12-02", limit=200)
    shown = ids(out)
    check("read: after / before keep exactly that day", shown == [f"{i:03d}" for i in range(96, 192)]
          and "showing 96" in out and "before=" not in out, (shown[:3], out[-150:]))
    check("read: WAHA asked for the range", all(q.get("filter.timestamp.gte") and q.get("filter.timestamp.lte")
                                                 for q in WAHA_A.message_queries), WAHA_A.message_queries)
    WAHA_A.message_queries.clear()
    out = await tool(ROBIN, "read_chat_messages", chat_id=CONTACT, limit=150)
    check("read: more than one WAHA page → asked again with an offset",
          [q.get("offset") for q in WAHA_A.message_queries] == [["0"], ["100"]]
          and ids(out) == [f"{i:03d}" for i in range(138, 288)], WAHA_A.message_queries)

    WAHA_A.message_queries.clear()
    out = await tool(ROBIN, "read_chat_messages", chat_id=CONTACT, query="DINNER", limit=50)
    shown = ids(out)
    check("read: query finds the messages containing it (any case) across pages",
          shown == [f"{i:03d}" for i in range(0, 288, 10)] and "containing 'DINNER'" in out, shown)
    check("read: a search downloads no media",
          all(q.get("downloadMedia") == ["false"] for q in WAHA_A.message_queries) and len(WAHA_A.message_queries) >= 3,
          WAHA_A.message_queries)

    WAHA_A.message_queries.clear()
    out = await tool(ROBIN, "read_chat_messages", chat_id=CONTACT, after="last tuesday")
    check("read: a date that is not one → an error, WAHA not asked", out.startswith("Error:")
          and not WAHA_A.message_queries, out)


def _call(user, data: bytes) -> str:
    call_id = str(uuid.uuid4())
    name = f"{call_id}.m4a"
    paths.RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)
    (paths.RECORDINGS_DIR / name).write_bytes(data)
    with get_db_connection() as conn:
        conn.execute("INSERT INTO phone_calls (id, filename, caller, receiver, call_timestamp, direction, mime_type, "
                     "user_id) VALUES (?, ?, 'Maya', 'Me', '2026-12-04T10:30:00', 'incoming', 'audio/mp4', ?)",
                     (call_id, name, user.id))
        conn.commit()
    return call_id


async def test_files() -> None:
    audio = b"fake call audio " * 200
    call_id = _call(ROBIN, audio)
    bob_call = _call(BOB, b"bob's call")
    project = projects.create_project(ROBIN, "Kitchen")
    entry_id = await entries.create_entry(ROBIN, project["id"] if isinstance(project, dict) else project, title="Quote")
    saved = knowledge_files.add_file(ROBIN, entry_id, "quote.pdf", "application/pdf", b"%PDF-1.4 quote", transcript="q")
    image_url = images.save_image(b"\x89PNG robin", "image/png", ROBIN)
    bob_image = images.save_image(b"\x89PNG bob", "image/png", BOB)

    card = wa_tools._describe_file(ROBIN, {"chat_id": CONTACT, "file": f"call:{call_id}"})
    shown = dict(card.facts).get("File")
    check("approval: the card names the file and its size", shown == "Call Maya 2026-12-04 10.30.m4a (3 KB)"
          and dict(card.facts).get("Type") == "audio/mp4", card.facts)

    WAHA_A.sent.clear()
    out = await tool(ROBIN, "send_whatsapp_file", chat_id=CONTACT, file=f"call:{call_id}", caption="the call")
    sent = WAHA_A.sent[-1] if WAHA_A.sent else {}
    check("send: a call recording goes as base64 bytes with its name and type",
          base64.b64decode(sent.get("file", {}).get("data", "")) == audio
          and sent["file"]["filename"] == "Call Maya 2026-12-04 10.30.m4a" and sent["file"]["mimetype"] == "audio/mp4"
          and sent["chatId"] == CONTACT and sent["caption"] == "the call" and "3 KB" in out, (out, sent.get("file", {}).keys()))

    await tool(ROBIN, "send_whatsapp_file", chat_id=CONTACT, file=f"file:{saved['id']}")
    sent = WAHA_A.sent[-1]
    check("send: a project entry's file by its id", base64.b64decode(sent["file"]["data"]) == b"%PDF-1.4 quote"
          and sent["file"]["filename"] == "quote.pdf" and sent["file"]["mimetype"] == "application/pdf", sent["file"].keys())

    await tool(ROBIN, "send_whatsapp_file", chat_id=CONTACT, file=image_url)
    sent = WAHA_A.sent[-1]
    check("send: a chat image by its link", base64.b64decode(sent["file"]["data"]) == b"\x89PNG robin"
          and sent["file"]["mimetype"] == "image/png", sent["file"].get("mimetype"))

    await tool(ROBIN, "send_whatsapp_file", chat_id=CONTACT, file="https://example.com/menu.pdf")
    sent = WAHA_A.sent[-1]
    check("send: a public URL still goes as a URL (type from the name)",
          sent["file"] == {"url": "https://example.com/menu.pdf", "mimetype": "application/pdf", "filename": "menu.pdf"},
          sent["file"])

    count = len(WAHA_A.sent)
    for ref in (f"call:{bob_call}", bob_image, "call:nope", f"file:{uuid.uuid4()}"):
        out = await tool(ROBIN, "send_whatsapp_file", chat_id=CONTACT, file=ref)
        check(f"send: another user's or a missing file → no such file ({ref[:12]}…)",
              out.startswith("Error: no file") and len(WAHA_A.sent) == count, out)
    check("approval: someone else's call is not described", wa_tools.held_file_facts(ROBIN, f"call:{bob_call}") is None)


async def test_users() -> None:
    WAHA_A.calls()
    WAHA_B.message_queries.clear()
    await tool(BOB, "read_chat_messages", chat_id="15550105678@c.us", limit=5)
    check("bob: his own WAHA only", WAHA_B.message_queries and not [c for c in WAHA_A.calls() if "messages" in c[1]])
    names = {s["function"]["name"] for s in registry.tool_schemas(CARL)}
    check("carl: no WhatsApp tools", not names & {"read_chat_messages", "send_whatsapp_file"})


async def main() -> None:
    await WAHA_A.start()
    await WAHA_B.start()
    for user, waha in ((ROBIN, WAHA_A), (BOB, WAHA_B)):
        for name in ("phone", "knowledge"):
            if not store.is_connected(user, name):
                store.connect(user, name)
        store.connect(user, "whatsapp", credentials={"url": waha.url, "api_key": waha.key, "session": "default"})
    await test_reading()
    await test_files()
    await test_users()
    failed = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed")
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())
