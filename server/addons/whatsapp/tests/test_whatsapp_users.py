"""WhatsApp per user (docs/access.md, "Addons", "Inbound"; docs/whatsapp.md).
Run: bin/test test_whatsapp_users

Two in-process fake WAHA instances (aiohttp: sessions with their ``me``,
contacts, chats, messages, files, send / forward / edit / delete), each with its own API
key, session and WhatsApp account. The first admin's addon is connected by
the operator and is then pointed at instance A; Bob has instance B; Carl has
no WhatsApp. Checked: nothing reads the old env names; inbound events only
when WAHA signed them; every tool hits only the user's own WAHA with their own key and
session; name maps / "me" caches / dedupe are per connection; Carl has no
tools; saved contacts and the call pipeline's known people per user; a saved
image is served only to its user; the account is learned at connect,
by the startup loop (WAHA down → retried) and lazily; inbound events routed by
``me.id`` to the right user (the message announced with its transcript as
theirs only, usage row theirs, no direct phone push: the phone add-on puts it in the Inbox), an unknown
account dropped, no ``me`` with one / several candidate connections; reading
shows each message's id and files by name (only voice notes downloaded),
read_whatsapp_file reads a file by id (untrusted; a made-up id refused), the
read tools are untrusted, forwarding by id from the user's own session (a
made-up or unknown id refused) and its approval card; own_chat_id (the
stored account, else WAHA's me.id cached per connection with a TTL) is a
plain helper: a send to the user's own chat id asks first like any other, and
"me" is no special chat id. LiteLLM runs offline
(``mock_response``); phone push is mocked; no network beyond
localhost.
"""

import asyncio
import contextlib
import json
import logging
import os
import pathlib
import re
import sys
import time
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple
from unittest.mock import AsyncMock, patch

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("whatsapp_users_test")
os.environ["API_TOKEN"] = "wa-users-test-env-token"  # a test value: the first admin's token (a headless install)
os.environ["WAHA_WEBHOOK_SECRET"] = "wa-users-test-waha-secret"  # a test value: WAHA's HMAC key
from cryptography.fernet import Fernet
os.environ["CREDENTIALS_KEY"] = Fernet.generate_key().decode()  # a throwaway key for the fake credentials
# The first admin's env values, as production has them (fake).
os.environ["WAHA_URL"] = "http://env-waha.invalid/api/"  # the old env import's names: read by nothing now
os.environ["WHATSAPP_VOICE_TELEGRAM_CHAT_ID"] = "1001"
os.environ["TRANSCRIBE_MODEL"] = "gemini/gemini-3.1-flash-lite"  # a model that hears audio (LiteLLM is mocked)

import litellm
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from core import db, users

db.migrate()
users.bootstrap()
from addons import bootstrap as addons_bootstrap  # noqa: E402
addons_bootstrap.bootstrap()
testenv.connect_admin("whatsapp", credentials={"url": "http://admin-waha.invalid/api/", "api_key": "admin-key",
                                               "session": "default"})

from core import assistant_api  # noqa: E402
from core.addons import webhooks  # noqa: E402
from core.addons.hooks import signature  # noqa: E402
from core import images, notify, usage  # noqa: E402
from addons.phone.calls import context as call_context  # noqa: E402
from core.auth import setup_auth  # noqa: E402
from core.db import get_db_connection  # noqa: E402
from core.agent import for_model  # noqa: E402
from core.text import carries_untrusted  # noqa: E402
from core.addons import registry, scheduler, store  # noqa: E402
from addons.whatsapp import accounts, client as wa_client, events, messages as messages_fmt  # noqa: E402
from testfakes import FakeWAHA  # noqa: E402

results: List[Tuple[str, bool]] = []


def check(name: str, condition: Any, detail: Any = "") -> None:
    results.append((name, bool(condition)))
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f" — {detail}" if detail and not condition else ""))


async def until(cond, timeout: float = 5.0) -> bool:
    for _ in range(int(timeout / 0.02)):
        if cond():
            return True
        await asyncio.sleep(0.02)
    return bool(cond())


# --- LiteLLM offline: transcripts recorded by the real usage callback ---------------------------

_real_acompletion = litellm.acompletion
MODEL_USERS: List[str] = []


async def fake_acompletion(**kwargs):
    current = users.current()
    MODEL_USERS.append(current.id if current else "")
    kwargs["mock_response"] = f"transcript for {current.name if current else 'nobody'}"
    return await _real_acompletion(**kwargs)


litellm.acompletion = fake_acompletion
litellm.suppress_debug_info = True


# --- A fake WAHA ---------------------------------------------------------------------------------

A_ACCOUNT, B_ACCOUNT = "972500000001@c.us", "972500000002@c.us"
WA_A = FakeWAHA("A", "key-a", {"default": {"id": A_ACCOUNT, "lid": "111@lid", "pushName": "Robin"}},
                ("972500000011@c.us", "Noa A"), "Noa chat A")
WA_B = FakeWAHA("B", "key-b", {"bob": {"id": B_ACCOUNT, "lid": "222@lid", "pushName": "Bob"}},
                ("972500000022@c.us", "Dina B"), "Dina chat B")

ADMIN = users.first_admin()
assert ADMIN is not None
BOB = users.create("Bob Levi", "member")
CARL = users.create("Carl Cohen", "member")
BOB_TOKEN, _ = users.issue_token(BOB.id, "test")
CARL_TOKEN, _ = users.issue_token(CARL.id, "test")
ADMIN_AUTH = {"Authorization": f"Bearer {os.environ['API_TOKEN']}"}
BOB_AUTH = {"Authorization": f"Bearer {BOB_TOKEN}"}
CARL_AUTH = {"Authorization": f"Bearer {CARL_TOKEN}"}
SECRET = os.environ["WAHA_WEBHOOK_SECRET"]


def signed(body: bytes) -> Dict[str, str]:
    """WAHA's headers for ``body`` signed with the shared secret."""
    return {"X-Webhook-Hmac": signature(SECRET, body, "sha512"), "X-Webhook-Hmac-Algorithm": "sha512",
            "Content-Type": "application/json"}


# --- 1. No env import: the old env names --------------------------------------------------------

def test_import() -> None:
    wa = store.require(ADMIN, "whatsapp")
    # the address is stored normalised (no trailing slash)
    check("connection: url / key / session as connected, no settings",
          dict(wa.credentials) == {"url": "http://admin-waha.invalid/api", "api_key": "admin-key", "session": "default"}
          and not wa.settings, (dict(wa.credentials), dict(wa.settings)))
    old_names = ("WAHA_URL", "WAHA_API_KEY", "WAHA_TOKEN", "WAHA_SESSION", "WHATSAPP_VOICE_TELEGRAM_CHAT_ID")
    root = testenv.SERVER
    readers = []
    for path in list((root / "core").rglob("*.py")) + [p for p in (root / "addons").rglob("*.py") if "tests" not in p.parts] + [root / "main.py"]:
        text = path.read_text(encoding="utf-8")
        readers += [f"{path.relative_to(root)}: {n}" for n in old_names if re.search(rf'["\']{n}["\']', text)]
    check("old env names: read by nothing", not readers, readers)
    check("no owner-specific defaults in the addon (no default address)",
          all(f.default is None for f in store.get_addon("whatsapp").credentials + store.get_addon("whatsapp").settings)
          and not re.search(r"https?://waha\.", "".join(p.read_text(encoding="utf-8")
                                               for p in (root / "addons" / "whatsapp").glob("*.py"))))
    handler = (root / "addons" / "whatsapp" / "webhook.py").read_text(encoding="utf-8")
    check("webhook handler: no interim owner, routed by the package",
          "owner_of_unscoped_data" not in handler and "whatsapp_events.handle_webhook(data)" in handler)


# --- 2. Connections and the account -------------------------------------------------------------

async def test_connect() -> None:
    store.update(ADMIN, "whatsapp", account=A_ACCOUNT)
    store.update(ADMIN, "whatsapp", credentials={"url": WA_A.url, "api_key": "key-a"})
    check("credentials change: the stored account is forgotten",
          store.require(ADMIN, "whatsapp").account in (None, ""))
    store.connect(BOB, "whatsapp", credentials={"url": WA_B.url, "api_key": "key-b", "session": "bob"})
    for addon in ("tasks", "people"):
        store.connect(BOB, addon)
    learned = await until(lambda: store.require(ADMIN, "whatsapp").account == A_ACCOUNT
                          and store.require(BOB, "whatsapp").account == B_ACCOUNT)
    check("account learned from WAHA at connect / credentials change (each from their own session)", learned,
          (store.require(ADMIN, "whatsapp").account, store.require(BOB, "whatsapp").account))
    check("account: asked with each one's own key", {c[2] for c in WA_A.calls()} == {"key-a"}
          and {c[2] for c in WA_B.calls()} == {"key-b"})

    # The job: WAHA down only delays it; learned on a later pass.
    store.update(BOB, "whatsapp", account="")
    WA_B.down = True
    job = registry.job("whatsapp.learn_account")
    with patch.object(accounts, "RETRY_SECONDS", 0.0):
        await scheduler.run_once(job)
        check("account job: WAHA down → no account yet", store.require(BOB, "whatsapp").account == "" and WA_B.requests)
        WA_B.down = False
        out = await scheduler.run_once(job)
        check("account job: learned once WAHA is back", store.require(BOB, "whatsapp").account == B_ACCOUNT, out)
    check("account job: a connection that has its account is not asked again",
          not [c for c in WA_A.calls() if c[1] == "/api/sessions"])
    WA_B.calls()

    # The address as WAHA's dashboard opens on (no path): the API's /api is added.
    base = lambda url: wa_client.base_url(SimpleNamespace(credentials={"url": url}))
    check("address: a root address gets /api; one with a path is kept",
          base("http://waha.example:3000/") == "http://waha.example:3000/api" and base(WA_B.url) == WA_B.url.rstrip("/")
          and base("http://proxy.example/waha/api") == "http://proxy.example/waha/api", base("http://waha.example:3000/"))
    store.update(BOB, "whatsapp", credentials={"url": WA_B.root, "api_key": "key-b", "session": "bob"})
    await asyncio.sleep(0.1)
    check("address: a root address reaches WAHA's API (account learned)",
          store.require(BOB, "whatsapp").account == B_ACCOUNT and ("GET", "/api/sessions", "key-b", "") in WA_B.calls())

    # WAHA refusing the key: asked again only after the longest wait, the connection marked for reconnecting.
    store.update(BOB, "whatsapp", credentials={"url": WA_B.url, "api_key": "wrong", "session": "bob"})
    await asyncio.sleep(0.1)
    wait = accounts._retry_at.get(BOB.id, 0) - time.monotonic()
    check("refused: no account, the longest wait, a Reconnect",
          store.require(BOB, "whatsapp").account in (None, "") and wait > accounts.MAX_RETRY_SECONDS - 60
          and [r.addon for r in store.reconnects(BOB, "whatsapp")] == ["whatsapp"], (wait, store.reconnects(BOB)))
    WA_B.calls()
    await scheduler.run_once(job)
    check("refused: the job does not ask again before the wait is over", not WA_B.calls())

    # WAHA down: the wait doubles with each failure.
    store.update(BOB, "whatsapp", credentials={"url": WA_B.url, "api_key": "key-b", "session": "bob"})
    await asyncio.sleep(0.1)
    store.update(BOB, "whatsapp", account="")
    WA_B.down = True
    waits = []
    for _ in range(3):
        accounts._retry_at.pop(BOB.id, None)
        await accounts.learn(BOB)
        waits.append(round(accounts._retry_at[BOB.id] - time.monotonic()))
    WA_B.down = False
    check("down: retried after 1, 2, 4 minutes", waits == [60, 120, 240], waits)

    # The session reported working (a session.status event) asks at once, whatever the wait.
    await events.process_event(store.require(BOB, "whatsapp"),
                               {"event": "session.status", "session": "bob", "payload": {"status": "WORKING"}})
    check("session.status WORKING: account learned at once, the wait forgotten",
          store.require(BOB, "whatsapp").account == B_ACCOUNT and BOB.id not in accounts._retry_at
          and not store.reconnects(BOB, "whatsapp"))
    WA_B.calls()


# --- 3. Tools ----------------------------------------------------------------------------------

TOOL_ARGS = {
    "find_last_chats": {},
    "search_whatsapp_contact_or_chat": {"query": "chat"},
    "read_chat_messages": {"chat_id": "CONTACT"},
    "send_whatsapp_message": {"chat_id": "CONTACT", "text": "hi"},
    "check_whatsapp_number": {"phone": "0501234567"},
    "send_whatsapp_file": {"chat_id": "CONTACT", "file": "https://example.invalid/f.pdf",
                           "mimetype": "application/pdf"},
    "edit_whatsapp_message": {"chat_id": "CONTACT", "message_id": "true_x@c.us_1", "new_text": "hey"},
    "delete_whatsapp_message": {"chat_id": "CONTACT", "message_id": "true_x@c.us_1"},
    "forward_whatsapp_message": {"chat_id": "CONTACT", "message_id": "false_CONTACT_m3"},
    "get_latest_messages": {},
}


async def test_tools() -> None:
    wa_names = set(TOOL_ARGS)
    check("tools: Carl (no WhatsApp) is offered none and has none",
          not wa_names & {t["function"]["name"] for t in registry.tool_schemas(CARL)}
          and not any(registry.has_tool(CARL, n) for n in wa_names))
    check("tools: both users have all of them", all(registry.has_tool(u, n) for u in (ADMIN, BOB) for n in wa_names))
    WA_A.calls(), WA_B.calls()
    outputs: Dict[str, Dict[str, str]] = {}
    for user, mine, other, key, sess in ((ADMIN, WA_A, WA_B, "key-a", "default"), (BOB, WA_B, WA_A, "key-b", "bob")):
        for name, args in TOOL_ARGS.items():
            args = {k: v.replace("CONTACT", mine.contact_id) for k, v in args.items()}
            out = await registry.execute(user, name, args)
            outputs.setdefault(user.id, {})[name] = str(out)
            calls = mine.calls()
            leaked = other.calls()
            sessions = {c[3] for c in calls if c[3]}
            check(f"tools: {user.name.split()[0]}'s {name} hits only their WAHA with their key and session",
                  calls and not leaked and {c[2] for c in calls} == {key} and sessions <= {sess},
                  (calls, leaked))
    a, b = outputs[ADMIN.id], outputs[BOB.id]
    check("tools: each sees their own chats and names",
          "Noa chat A" in a["find_last_chats"] and "Dina" not in a["find_last_chats"]
          and "Dina chat B" in b["find_last_chats"] and "Noa" not in b["find_last_chats"], (a["find_last_chats"],))
    check("tools: messages sent from each one's own session",
          [m["session"] for m in WA_A.sent] == ["default", "default"] and [m["session"] for m in WA_B.sent] == ["bob", "bob"],
          (WA_A.sent, WA_B.sent))
    sigs = {s[0] for s in wa_client._name_maps}
    check("caches: name maps per connection",
          sigs == {ADMIN.id, BOB.id}
          and all(("Dina" not in v) for s, (_, m) in wa_client._name_maps.items() if s[0] == ADMIN.id for v in m.values()))
    check("caches: 'me' per connection", {k[0]: v[0] for k, v in wa_client._me_cache.items()}
          == {ADMIN.id: A_ACCOUNT, BOB.id: B_ACCOUNT})

    # A saved image belongs to its user.
    check("images: a chat's photo is listed by type, not downloaded", "[Image (image/jpeg)]" in a["read_chat_messages"],
          a["read_chat_messages"])
    url = images.save_image(b"bytes of A", "image/jpeg", ADMIN)
    app = web.Application()
    setup_auth(app)
    app.router.add_get("/api/images/{filename}", assistant_api.serve_image_api)
    async with TestClient(TestServer(app)) as http:
        r_admin = await http.get(url, headers=ADMIN_AUTH)
        body = await r_admin.read()
        r_bob = await http.get(url, headers=BOB_AUTH)
        r_carl = await http.get(url, headers=CARL_AUTH)
    check("images: served to the user whose WhatsApp produced it", r_admin.status == 200 and body == b"bytes of A")
    check("images: not reachable by another user (404, as a missing file)", r_bob.status == 404 and r_carl.status == 404)
    check("images: another user's image URL is dropped from a message and never reaches the model",
          assistant_api._decode_data_uri_images([url], BOB) == []
          and assistant_api._decode_data_uri_images([url], ADMIN) == [url]
          and images.image_url_to_data_uri(url, BOB) == "" and images.image_url_to_data_uri(url, ADMIN))


async def test_read_and_forward() -> None:
    from core import approval_text
    WA_A.calls(), WA_B.calls()
    WA_A.message_queries.clear()
    out = str(await registry.execute(ADMIN, "read_chat_messages", {"chat_id": WA_A.contact_id}))
    pdf_id = f"false_{WA_A.contact_id}_m3"
    check("read: every message ends with its id",
          all(f"(id: `false_{WA_A.contact_id}_{m}`)" in out for m in ("m1", "m2", "m3")), out)
    check("read: a file by name and type, with its caption",
          "[File: quote-A.pdf (application/pdf)] quote from A" in out, out)
    check("read: the model reads the messages framed as others' text",
          registry.returns_untrusted("read_chat_messages") and carries_untrusted(for_model("read_chat_messages", out)), out)
    check("read: WAHA downloads only voice notes",
          WA_A.message_queries and WA_A.message_queries[-1].get("downloadMediaMimetypes") == ["audio/"]
          and WA_A.message_queries[-1].get("downloadMedia") == ["true"], WA_A.message_queries)
    latest = str(await registry.execute(BOB, "get_latest_messages", {}))
    check("latest: ids and files too, from Bob's own WAHA",
          f"(id: `false_{WA_B.contact_id}_m3`)" in latest and "[File: quote-B.pdf (application/pdf)]" in latest
          and "quote-A" not in latest, latest)
    check("untrusted: the reading tools mark the turn, the writes do not",
          all(registry.returns_untrusted(n) for n in ("read_chat_messages", "get_latest_messages", "find_last_chats"))
          and not registry.returns_untrusted("forward_whatsapp_message"))
    check("forward: asks first", registry.needs_confirmation("forward_whatsapp_message", {}))
    read = str(await registry.execute(ADMIN, "read_whatsapp_file", {"chat_id": WA_A.contact_id, "message_id": pdf_id}))
    check("read file: the file's text, read by the model, from the admin's own WAHA",
          read.startswith("Noa ") and "application/pdf" in read and "transcript for" in read
          and registry.returns_untrusted("read_whatsapp_file") and not registry.needs_confirmation("read_whatsapp_file", {}),
          read)
    read = str(await registry.execute(ADMIN, "read_whatsapp_file", {"chat_id": WA_A.contact_id, "message_id": "the pdf"}))
    check("read file: a made-up id is refused", read.startswith("Error: message_id"), read)

    from addons.whatsapp.resolve import chat_of
    check("chat ids: a chat id is itself; a message id gives its chat; a name or number is not one",
          (chat_of("15550100301@c.us"), chat_of("100000000000001@lid"), chat_of("120363000000000001@g.us"),
           chat_of("false_100000000000001@lid_3AAAAAAAAAAAAAAAAAAA"),
           chat_of("false_120363000000000001@g.us_3AB1_15550100301@c.us"), chat_of("Noa Example"),
           chat_of("0501234567"), chat_of("noa@example.com"))
          == ("15550100301@c.us", "100000000000001@lid", "120363000000000001@g.us", "100000000000001@lid",
              "120363000000000001@g.us", None, None, None))
    WA_A.sent.clear()
    out = str(await registry.execute(ADMIN, "send_whatsapp_message",
                                     {"chat_id": f"false_{WA_A.contact_id}_m1", "text": "On my way"}))
    check("send: an event's message id passed as the chat goes to that message's chat",
          [m.get("chatId") for m in WA_A.sent] == [WA_A.contact_id], (out, WA_A.sent))

    WA_A.forwarded.clear(), WA_B.forwarded.clear(), WA_A.calls(), WA_B.calls()
    res = str(await registry.execute(ADMIN, "forward_whatsapp_message",
                                     {"chat_id": "972509999999@c.us", "message_id": f"`{pdf_id}`"}))
    check("forward: the admin's message forwarded from their session, by id",
          WA_A.forwarded == [{"session": "default", "chatId": "972509999999@c.us", "messageId": pdf_id}]
          and not WA_B.forwarded and "Successfully forwarded" in res and not WA_B.calls(), (res, WA_A.forwarded))
    WA_A.forwarded.clear()
    res = str(await registry.execute(ADMIN, "forward_whatsapp_message",
                                     {"chat_id": "972509999999@c.us", "message_id": f"false_{WA_A.contact_id}_nope"}))
    check("forward: an id WAHA does not have is reported, nothing forwarded",
          "no message with id" in res and not WA_A.forwarded, res)
    WA_A.calls()
    res = str(await registry.execute(ADMIN, "forward_whatsapp_message",
                                     {"chat_id": "972509999999@c.us", "message_id": "the pdf"}))
    check("forward: a made-up id is refused without a WAHA request",
          res.startswith("Error: message_id") and not WA_A.calls(), res)
    try:
        await registry.execute(CARL, "forward_whatsapp_message", {"chat_id": "972509999999@c.us", "message_id": pdf_id})
        refused = False
    except registry.ToolNotAvailable:
        refused = True
    check("forward: Carl (no WhatsApp) cannot", refused and not WA_A.forwarded)

    with users.acting_as(ADMIN):
        card = approval_text.describe("forward_whatsapp_message",
                                      {"chat_id": "Gal", "message_id": "false_972501234567@c.us_3EB0", "what": "the quote PDF"})
        lid_card = approval_text.describe("forward_whatsapp_message",
                                          {"chat_id": "Gal", "message_id": "false_123@lid_3EB0"})
    check("forward: the approval card says to whom, what and from where",
          card["title"] == "Forward a WhatsApp message to \u2068Gal\u2069" and card["body"] == "the quote PDF"
          and card["facts"] == [("Chat", "picked by this name when it is sent"), ("From", "+972501234567")], card)
    check("forward: a LID source is not shown as a number", ("From", "+123") not in lid_card["facts"]
          and len(lid_card["facts"]) == 1, lid_card)


def test_contacts() -> None:
    with get_db_connection() as conn:
        conn.execute("INSERT INTO whatsapp_contacts (user_id, key, value, category, updated_at) VALUES "
                     "(?, 'mom', '972500000077@c.us', 'contact', 'x'), (?, 'gal_contact', '0501112222', 'general', 'x')",
                     (ADMIN.id, ADMIN.id))
        conn.commit()
    check("known people: the admin's contact rows for the call prompt",
          call_context.known_people(ADMIN) == ["mom: 972500000077@c.us", "gal_contact: 0501112222"],
          call_context.known_people(ADMIN))
    check("known people: none for Bob (none saved) or Carl (no WhatsApp / people)",
          call_context.known_people(BOB) == [] and call_context.known_people(CARL) == [])


async def test_saved_contacts_in_tools() -> None:
    WA_A.calls(), WA_B.calls()
    a = await registry.execute(ADMIN, "search_whatsapp_contact_or_chat", {"query": "mom"})
    b = await registry.execute(BOB, "search_whatsapp_contact_or_chat", {"query": "mom"})
    check("saved contacts: the admin's nickname found in their search, not in Bob's",
          "972500000077@c.us" in str(a) and "972500000077@c.us" not in str(b), (a, b))
    await registry.execute(ADMIN, "read_chat_messages", {"chat_id": "mom"})
    await registry.execute(BOB, "read_chat_messages", {"chat_id": "mom"})
    a_paths = [c[1] for c in WA_A.calls()]
    b_paths = [c[1] for c in WA_B.calls()]
    check("saved contacts: 'mom' resolves to the admin's saved chat id only for the admin",
          "/api/default/chats/972500000077@c.us/messages" in a_paths
          and not any("972500000077" in p for p in b_paths), (a_paths, b_paths))


async def test_pin_send() -> None:
    """A connected app's send is pinned to one exact chat before the card is made (Connector(pin=))."""
    from addons.whatsapp import tools as wa_tools
    from core import approval_text
    chats = [chat_row("972501111111@c.us", "Gal Cohen", 1), chat_row("972502222222@c.us", "Gal Levi", 2),
             chat_row("120363000001@g.us", "Family", 3), chat_row("55501@lid", "Noa", 4),
             chat_row("972503333333@c.us", "Noa", 90)]
    pinned: Dict[str, Any] = {}
    refused: Dict[str, str] = {}
    with listing(chats, []):
        WA_A.lids = {"55501@lid": "972503333333@c.us"}
        for given in ("Gal", "Gal Cohen", "Family", "Noa", "Nobody", "972502222222@c.us"):
            try:
                pinned[given] = (await wa_tools._pin_send(ADMIN, {"chat_id": given, "text": "hi"}))["chat_id"]
            except ValueError as e:
                refused[given] = str(e)
        try:
            await wa_tools._pin_send(ADMIN, {"chat_id": "Family", "text": "hi", "reply_to": "false_972501111111@c.us_3EB0"})
            other_reply = True
        except ValueError:
            other_reply = False
    check("attack: an app's loose name is pinned to the one chat it names; two matches or none are refused, "
          "never guessed",
          pinned == {"Gal Cohen": "972501111111@c.us", "Family": "120363000001@g.us", "Noa": "972503333333@c.us",
                     "972502222222@c.us": "972502222222@c.us"}
          and set(refused) == {"Gal", "Nobody"} and "Gal Levi" in refused["Gal"], (pinned, refused))
    check("attack: a reply to a message of another chat is refused", not other_reply)
    with users.acting_as(ADMIN):
        group = approval_text.describe("send_whatsapp_message", {"chat_id": "120363000001@g.us", "text": "hi"})
        person = approval_text.describe("send_whatsapp_message", {"chat_id": "972509876543@c.us", "text": "hi",
                                                                  "reply_to": "false_972509876543@c.us_3EB0"})
    check("the card names a group as a group with its id, a person by number, and what a message replies to",
          "group" in group["title"] and "120363000001@g.us" in group["title"]
          and "+972509876543" in person["title"]
          and any(k == "In reply to" and "3EB0" in v for k, v in person["facts"]), (group, person))
    conn = store.require(ADMIN, "whatsapp")
    saved_map = wa_client._name_maps.get(wa_client.signature(conn))
    wa_client._name_maps[wa_client.signature(conn)] = (0.0, {"972509876543@c.us": "Mom", "972500000077@c.us": "Bank"})
    with users.acting_as(ADMIN):
        stranger = approval_text.describe("send_whatsapp_message", {"chat_id": "972509876543@c.us", "text": "hi"})
        saved = approval_text.describe("send_whatsapp_message", {"chat_id": "972500000077@c.us", "text": "hi"})
    if saved_map is None:
        wa_client._name_maps.pop(wa_client.signature(conn), None)
    else:
        wa_client._name_maps[wa_client.signature(conn)] = saved_map
    check("attack: the card names a person by the user's own saved name only; a name the other side chose follows "
          "the number, marked as theirs",
          stranger["title"].startswith("Send a WhatsApp message to +972509876543 (who calls themselves")
          and "\u2068mom\u2069 (+972500000077)" in saved["title"] and "Bank" not in saved["title"],
          (stranger["title"], saved["title"]))


def chat_row(cid: str, name: Optional[str], hours_ago: float, **last: Any) -> Dict[str, Any]:
    return {"id": cid, "name": name, "lastMessage": {"body": "hi", "fromMe": False,
                                                     "timestamp": int(time.time() - hours_ago * 3600), **last}}


MAYA, DAN, DANA = "15550100001@c.us", "15550100002@c.us", "15550100003@c.us"


@contextlib.contextmanager
def listing(chats: List[Dict[str, Any]], contacts: List[Dict[str, Any]], numbers: List[str] = []):
    """The admin's WAHA lists these chats and contacts and knows these numbers."""
    wa_client._name_maps.clear()
    WA_A.chat_rows, WA_A.contact_rows, WA_A.numbers = chats, contacts, numbers
    WA_A.sent.clear(), WA_A.calls()
    try:
        yield
    finally:
        WA_A.chat_rows = WA_A.contact_rows = WA_A.numbers = None
        WA_A.lids = {}
        WA_A.sent.clear(), WA_A.calls(), wa_client._name_maps.clear()


async def sent_to(name: str, says: Optional[str] = None) -> Tuple[List[str], str]:
    """Where a send to ``name`` went, and the tool's answer; ``says``: the chat model's answer (None: no model)."""
    from addons.whatsapp import resolve
    WA_A.sent.clear()
    with patch.object(resolve.llm, "configured", lambda job: says is not None), \
            patch.object(resolve.llm, "complete", AsyncMock(return_value=says or "")):
        out = str(await registry.execute(ADMIN, "send_whatsapp_message", {"chat_id": name, "text": "hi"}))
    return [m["chatId"] for m in WA_A.sent], out


async def test_recipient() -> None:
    """A send goes to the one chat that is really called so, or to nobody, with the candidates named: nothing is guessed,
    by recency or by the model, whose answer is given here as one that would pick wrongly."""
    group, old_group, lid, system = "120363000000000077@g.us", "15550100002-1600000000@g.us", "88877766655@lid", "0@c.us"
    noa, jo = "15550100004@c.us", "15550100005@c.us"
    dana_levi, dan_cohen = chat_row(DANA, "Dana Levi", 1), chat_row(DAN, "Dan Cohen", 3)
    dan, maya = chat_row(DAN, "Dan", 3), chat_row(MAYA, "Maya Cohen", 1)
    # what is listed: (chats, contacts) -> [(the name given, the model's answer, where it goes | the names its error gives)]
    table = [
        ("one word of a name, and letters inside a newer one", [dana_levi, dan_cohen], [],
         [("Dan", "Index: 0", DAN), ("dan cohen", None, DAN), ("Dana", None, DANA), ("Levi", None, DANA), ("Da", None, ["Dana Levi", "Dan Cohen"])]),
        ("the whole name before a word of another", [chat_row(DANA, "Dan Levi", 1), dan], [], [("Dan", "Index: 0", DAN)]),
        ("… also when that person is only a contact", [chat_row(DANA, "Dan Levi", 1)], [{"id": DAN, "name": "Dan"}], [("Dan", None, DAN)]),
        ("one word of two names", [dan_cohen, chat_row(MAYA, "Dan Levi", 90)], [], [("Dan", "Index: 0", ["Dan Cohen", "Dan Levi"])]),
        ("only letters inside a name", [chat_row(jo, "Sharon Mizrahi", 1), maya], [],
         [("Ron", "NO_MATCH", []), ("Ron", None, ["Sharon Mizrahi"]), ("Ron", "Index: 0", ["Sharon Mizrahi"])]),
        ("… in Hebrew", [chat_row(jo, "שרון מזרחי", 1), chat_row(DAN, "רון לוי", 90)], [],
         [("רון", "Index: 0", DAN), ("רון לוי", None, DAN), ("שרון", None, jo), ("מזרח", None, ["שרון מזרחי"])]),
        ("a possessive or an initial", [chat_row(DANA, "Dana's sister", 1), chat_row(jo, "ג'ורג'", 2)], [],
         [("Dana", None, ["Dana's sister"]), ("ג׳ורג׳", None, jo)]),
        ("a name in the other script is for the user to confirm", [chat_row(DAN, "ענבל", 1), maya], [], [("Inbal", "Index: 0", ["ענבל"])]),
        ("two people of one name, one active under a linked id", [chat_row(lid, "Dan", 1)], [{"id": DAN, "name": "Dan"}],
         [("Dan", "Index: 0", [lid, DAN])]),
        ("two of one name, one newer", [dan, chat_row(MAYA, "Dan", 900)], [], [("Dan", "Index: 0", [DAN, MAYA])]),
        ("a group", [chat_row(group, "Family", 5), chat_row(jo, "Family Doctor", 1)], [],
         [("family", None, group), ("Family Doctor", None, jo), ("Doctor", None, jo)]),
        ("the model's answers only name candidates", [maya, dan_cohen, chat_row(noa, "Noa Example", 90)], [],
         [("Mayah", "Index: 0", ["Maya Cohen"]), ("The neighbour", "AMBIGUOUS: Index: 0, Index: 1", ["Maya Cohen", "Dan Cohen"]),
          ("The neighbour", "Index: 1 (2 matches)", ["Dan Cohen"]), ("The neighbour", "Index: **2**", ["Noa Example"]),
          ("Zoe", "NO_MATCH", []), ("Zoe", None, []), ("Flat 15550109999", "NO_MATCH", []), ("The neighbour", "Index: 99", [])]),
        ("a number only to its own chat", [maya, dan, chat_row(old_group, None, 1), chat_row(system, "WhatsApp", 1),
                                           chat_row(jo, "15550100002", 1), chat_row(group, "Flat 12345", 1)], [],
         [("15550100002", "Index: 0", DAN), ("+1 (555) 010-0002", None, DAN), ("\u202a+1 555 010 0002\u202c", None, DAN),
          ("+1 555 010 9990", "Index: 0", []), ("010-0002", "Index: 0", ["Dan"]), ("0100002", None, ["Dan"]),
          ("12345", "Index: 0", ["Flat 12345"]), ("0", "Index: 0", ["15550100002"]), ("15550100002-1600000000", None, [])]),
        ("a known number that ends in 0", [chat_row(system, "WhatsApp", 1), chat_row("15550109990@c.us", "Maya", 3)], [],
         [("+1 555 010 9990", None, "15550109990@c.us")]),
    ]
    for what, chats, contacts, cases in table:
        with listing(chats, contacts):
            for name, says, want in cases:
                went, out = await sent_to(name, says)
                shown = out.split("<<<", 1)[1] if "<<<" in out else ""
                rows = chats + contacts
                others = [r["name"] for r in rows if r["name"] and r["name"] not in want and not any(r["name"] in w for w in want)
                          and r["id"] not in want]
                good = went == [want] if isinstance(want, str) else (
                    not went and out.startswith("Error") and all(w in shown for w in want) and not any(f"{o} (" in shown for o in others))
                check(f"recipient: {what}: {name!r} (model: {says}) → {want or 'nobody'}", good, (went, out))
    with listing([chat_row(lid, "Dan", 1), maya], [{"id": DAN, "name": "Dan"}]):
        WA_A.lids = {lid: DAN}
        went, out = await sent_to("Dan")
        check("recipient: one person under a linked id and their number is not two", went == [DAN], out)
    for chats in ([maya], []):
        with listing(chats, [], ["15550109999"]):
            went, out = await sent_to("+1 555 010 9999", "Index: 0")
            check(f"recipient: a number on WhatsApp but in no chat gets it ({len(chats)} chats)", went == ["15550109999@c.us"], out)
    with listing([dan], [{"id": DANA, "name": "Dana Levi"}]):
        WA_A.down = True
        try:
            went, out = await sent_to("Dan")
        finally:
            WA_A.down = False
        check("recipient: the lists could not be read: nobody, and it says so", not went and "just now" in out, out)


async def test_saved_contact() -> None:
    """A contact the user saved decides only under exactly its name; otherwise it is one candidate beside the chats."""
    from addons.whatsapp import tools as wa_tools

    def save(**rows: str) -> None:
        with db.connection() as c:
            c.executemany("INSERT INTO whatsapp_contacts (user_id, key, value, category) VALUES (?, ?, ?, 'contact')",
                          [(ADMIN.id, k, v) for k, v in rows.items()])
            c.commit()
    save(dana=DANA, noa_work=MAYA, x15550100002=DANA)
    try:
        with listing([chat_row(DAN, "Dan", 3), chat_row("15550100004@c.us", "Noa", 9)], []):
            for name, want in (("Dan", DAN), ("dana", DANA), ("noa", "15550100004@c.us"), ("Noa-Work", MAYA), ("work", MAYA)):
                went, out = await sent_to(name)
                check(f"saved contact: {name!r} goes to {want}", went == [want], out)
            check("saved contact: the card's rule is the send's", wa_tools._known_chat(ADMIN, "Dan") is None
                  and wa_tools._known_chat(ADMIN, "Dana") == DANA and wa_tools._known_chat(ADMIN, "15550100002") is None)
    finally:
        with db.connection() as c:
            c.execute("DELETE FROM whatsapp_contacts WHERE user_id = ? AND key IN ('dana', 'noa_work', 'x15550100002')", (ADMIN.id,))
            c.commit()


async def test_card_target() -> None:
    """In Dana's own chat the card shows who the message really goes to, and the approved call goes to exactly them."""
    from core import approval_text, tool_failure
    args = {"send_whatsapp_message": {"text": "hi"}, "send_whatsapp_file": {"file": "https://example.invalid/f.pdf"},
            "forward_whatsapp_message": {"message_id": f"false_{MAYA}_m3"},
            "edit_whatsapp_message": {"message_id": f"true_{DAN}_m3", "new_text": "x"},
            "delete_whatsapp_message": {"message_id": f"true_{DAN}_m3"}}
    with listing([chat_row(DANA, "Dana Levi", 1), chat_row(DAN, "Dan Cohen", 3), chat_row(MAYA, "Dana Example", 4)], []):
        for tool, rest in args.items():
            pinned = await registry.pin(ADMIN, tool, {"chat_id": "Dan", **rest})
            with users.acting_as(ADMIN):
                card = approval_text.describe(tool, pinned)
            check(f"card: {tool} to 'Dan' names Dan Cohen and the number", pinned == {"chat_id": DAN, **rest}
                  and "+15550100002" in card["title"] and "Dan Cohen" in card["title"]
                  and approval_text.BY_NAME not in [v for _, v in card["facts"]], card)
            try:
                await registry.pin(ADMIN, tool, {"chat_id": "Dana", **rest})
                said = ""
            except ValueError as e:
                said = str(e)
            check(f"card: {tool} to a name two have: no card, both named", "Dana Levi" in said and "Dana Example" in said, said)
        _, out = await sent_to("Dana")
        check("card: the step that named the candidates reads as failed, in Dana's words, without the names others chose",
              tool_failure.looks_failed(out) and tool_failure.sentence("send_whatsapp_message", out)
              == "Several WhatsApp chats match 'Dana'.", tool_failure.sentence("send_whatsapp_message", out))


async def test_names() -> None:
    """A chat's name is its own: never the user's, nor a group's last sender's; a WAHA that was down for a moment
    does not leave the names empty."""
    from addons.whatsapp import resolve
    group, gal = "120363000000000077@g.us", "15550100009@c.us"
    mine = {"fromMe": True, "_data": {"pushName": "Robin", "key": {"fromMe": True, "remoteJid": MAYA}}}
    theirs = {"_data": {"pushName": "~Gal", "key": {"remoteJid": group, "participant": gal}}}
    chats = [chat_row(MAYA, None, 1, **mine), chat_row(group, None, 2, **theirs),
             chat_row(DAN, None, 3, _data={"pushName": "danny", "key": {"remoteJid": DAN}}),
             chat_row(DANA, None, 4, _data={"pushName": "Dana", "key": {"remoteJid": DANA}})]
    conn = store.require(ADMIN, "whatsapp")
    with listing(chats, [{"id": MAYA, "name": "Maya Cohen"}, {"id": DAN, "name": "Dan Levi"}]):
        names = await wa_client.get_chat_id_to_name_map(conn)
        check("names: a saved contact keeps their name, a stranger has the one they chose, a group is not its last sender",
              [names.get(c) for c in (MAYA, DAN, DANA, gal, group)] == ["Maya Cohen", "Dan Levi", "Dana", "Gal", group], names)
        for name, want in (("Robin", []), ("Gal", []), ("Maya Cohen", [MAYA]), ("Dan Levi", [DAN]), ("Dana", [DANA])):
            went, out = await sent_to(name)
            check(f"names: a send to {name!r} goes to {want or 'nobody'}", went == want, out)
    with listing([chat_row(MAYA, "Maya Cohen", 1), chat_row(DAN, None, 2)], []):
        known = await wa_client.get_chat_id_to_name_map(conn)
        WA_A.down = True
        wa_client._name_maps[wa_client.signature(conn)] = (wa_client.datetime.datetime.min, known)
        try:
            check("names: WAHA down: what was known stays", (await wa_client.get_chat_id_to_name_map(conn)).get(MAYA) == "Maya Cohen")
            WA_A.calls()
            await wa_client.get_chat_id_to_name_map(conn)
            check("names: … and it is not asked for every message meanwhile", not WA_A.calls())
            wa_client._name_maps.clear()
            await wa_client.get_chat_id_to_name_map(conn)
        finally:
            WA_A.down = False
        with patch.object(wa_client, "NAME_MAP_TTL_SECONDS", wa_client.NAME_MAP_TTL_SECONDS - wa_client.NAME_MAP_RETRY_SECONDS):
            check("names: nothing known, then WAHA is back: read again within seconds",
                  await resolve.exact_chat(conn, "Maya Cohen") == (MAYA, "Maya Cohen"))


async def test_maybe_sent() -> None:
    """A send WAHA took and did not confirm is reported as maybe sent, a refused one as not sent."""
    WA_A.sent.clear(), WA_A.forwarded.clear()
    sends = (("send_whatsapp_message", {"text": "hi"}), ("send_whatsapp_file", {"file": "https://example.invalid/f.pdf"}),
             ("forward_whatsapp_message", {"message_id": f"false_{WA_A.contact_id}_m3"}))
    try:
        for name, args in sends:
            for status, maybe in ((504, True), (0, True), (400, False), (503, False)):
                WA_A.after_sending = status
                out = str(await registry.execute(ADMIN, name, {"chat_id": WA_A.contact_id, **args}))
                check(f"{name}: WAHA answers {status or 'nothing'}: {'maybe' if maybe else 'not'} sent",
                      out.startswith("Error") and ("may have been sent" in out) == maybe, out)
    finally:
        WA_A.after_sending = None
    from addons.whatsapp import messages
    with patch.object(messages.waha, "api_url", side_effect=ValueError("bad address")):
        out = str(await registry.execute(ADMIN, "send_whatsapp_message", {"chat_id": WA_A.contact_id, "text": "hi"}))
    check("an invalid WAHA address: not sent, never maybe", out.startswith("Error") and "may have been sent" not in out, out)
    WA_A.sent.clear(), WA_A.forwarded.clear(), WA_A.calls()


async def test_own_chat() -> None:
    """own_chat_id is a plain fact about the connection; no tool treats the user's own chat specially."""
    check("own chat: every send asks first, to the user's own chat id too, and 'me' is not special",
          registry.needs_confirmation("send_whatsapp_message", {"chat_id": B_ACCOUNT, "text": "x"})
          and registry.needs_confirmation("send_whatsapp_message", {"chat_id": "me", "text": "x"})
          and registry.needs_confirmation("send_whatsapp_message", {"chat_id": "Noa", "text": "x"}))
    check("own chat: no 'me' special case in the tool descriptions",
          "chat_id='me'" not in str(registry.tool_schemas(BOB)))
    check("own chat: an account's id as a chat id",
          wa_client.own_jid("972500000002:12@s.whatsapp.net") == B_ACCOUNT and wa_client.own_jid("x@lid") is None
          and wa_client.own_jid("") is None)
    conn = store.require(BOB, "whatsapp")
    WA_B.calls()
    check("own chat: the stored account, no request", await wa_client.own_chat_id(conn) == B_ACCOUNT
          and not [c for c in WA_B.calls() if c[1] == "/api/sessions"])
    store.update(BOB, "whatsapp", account="")
    try:
        wa_client._own_cache.clear()
        conn = store.require(BOB, "whatsapp")
        first = await wa_client.own_chat_id(conn)
        second = await wa_client.own_chat_id(conn)
        asked = [c for c in WA_B.calls() if c[1] == "/api/sessions"]
        check("own chat: without a stored account, the session's me.id from WAHA, cached",
              first == second == B_ACCOUNT and len(asked) == 1, (first, second, asked))
        wa_client._own_cache.clear()
        WA_B.down = True
        try:
            none = await wa_client.own_chat_id(conn)
        finally:
            WA_B.down = False
        check("own chat: WAHA down → unknown, not cached", none is None and not wa_client._own_cache)
    finally:
        store.update(BOB, "whatsapp", account=B_ACCOUNT)
        wa_client._own_cache.clear()
    import dataclasses
    conflicted = dataclasses.replace(conn, account=None, account_conflict=B_ACCOUNT)
    check("own chat: none while another user holds the account", await wa_client.own_chat_id(conflicted) is None)
    WA_B.sent.clear()
    out = str(await registry.execute(BOB, "send_whatsapp_message", {"chat_id": "me", "text": "x"}))
    check("own chat: 'me' is not resolved to the user's own chat", not any(m.get("chatId") == B_ACCOUNT
                                                                          for m in WA_B.sent), (out, WA_B.sent))


# --- 4. Inbound events ---------------------------------------------------------------------------

def voice_event(me: Optional[str], session: str, mid: str, media_root: str) -> Dict[str, Any]:
    body: Dict[str, Any] = {"event": "message", "session": session, "engine": "NOWEB", "payload": {
        "id": f"false_100000000000417@lid_{mid}", "timestamp": 1792271419, "from": "100000000000417@lid",
        "fromMe": False, "body": None, "hasMedia": True,
        "media": {"url": f"{media_root}/api/files/voice.ogg", "mimetype": "audio/ogg; codecs=opus"},
        "_data": {"pushName": "Yaffa", "message": {"audioMessage": {"ptt": True}}}}}
    if me is not None:
        body["me"] = {"id": me, "pushName": "x"}
    return body


def usage_rows() -> List[Tuple[str, str, str]]:
    usage.flush_sync()
    with get_db_connection() as conn:
        return [(r["user_id"], r["source"], r["ref"]) for r in conn.execute(
            "SELECT user_id, source, ref FROM usage_events WHERE purpose = 'voice_transcript' ORDER BY id")]


async def test_inbound() -> None:
    announced: List[str] = []  # the user of each message announced with a transcript
    real_announce = events.event_types.announce_message

    def announce(user, payload, names, transcript=""):
        if transcript:
            assert transcript == f"transcript for {user.name}", transcript
            announced.append(user.id)
        return real_announce(user, payload, names, transcript)

    phone = AsyncMock(return_value=True)
    app = web.Application()
    setup_auth(app)
    webhooks.setup(app)
    with patch.object(events.event_types, "announce_message", announce):
        async with TestClient(TestServer(app)) as http:
            phone_patch = patch.object(notify, "push_notify", phone)
            phone_patch.start()
            async def post(body, dropped: bool = False) -> int:
                n = len(announced)
                raw = json.dumps(body).encode()
                r = await http.post("/webhook/whatsapp/waha", headers=signed(raw), data=raw)
                assert r.status == 200
                await until(lambda: len(announced) > n, timeout=0.3 if dropped else 1.5)
                await asyncio.sleep(0.05)
                return r.status

            WA_A.calls(), WA_B.calls()
            await post(voice_event(A_ACCOUNT, "default", "A1", WA_A.root))
            check("inbound: the admin's account → announced with its transcript as the admin's only",
                  announced == [ADMIN.id], announced)
            check("inbound: no direct phone push from the whatsapp addon (the phone addon's Inbox carries it)",
                  phone.await_count == 0)
            check("inbound: downloaded from the admin's WAHA with their key only",
                  {c[2] for c in WA_A.calls()} == {"key-a"} and not WA_B.calls())
            check("inbound: usage row carries the admin", usage_rows() == [(ADMIN.id, "whatsapp",
                                                                            "whatsapp:false_100000000000417@lid_A1")],
                  usage_rows())

            announced.clear()
            await post(voice_event("972500000002:7@s.whatsapp.net", "bob", "B1", WA_B.root))
            check("inbound: Bob's account (device-suffixed id) → his only", announced == [BOB.id],
                  announced)
            check("inbound: Bob's from his WAHA only", {c[2] for c in WA_B.calls()} == {"key-b"} and not WA_A.calls())
            check("inbound: usage row carries Bob", usage_rows()[-1][0] == BOB.id, usage_rows())

            announced.clear()
            await post(voice_event(A_ACCOUNT, "default", "A1", WA_A.root), dropped=True)
            check("inbound: redelivery deduped (per connection)", announced == [])
            await post(voice_event(B_ACCOUNT, "bob", "A1", WA_B.root))
            check("inbound: the same message id for another connection is not a duplicate", announced == [BOB.id])

            announced.clear()
            WA_A.calls(), WA_B.calls()
            n_usage = len(usage_rows())
            await post(voice_event("972599999999@c.us", "default", "U1", WA_A.root), dropped=True)
            check("inbound: an account nobody has → dropped (nothing announced, nothing transcribed, WAHA not asked)",
                  announced == [] and len(usage_rows()) == n_usage and not WA_A.calls() and not WA_B.calls())

            await post(voice_event(None, "bob", "N1", WA_B.root))
            check("inbound: no me, one connection with that session → that user", announced == [BOB.id],
                  announced)
            announced.clear()
            await post(voice_event(None, "nobody", "N2", WA_B.root), dropped=True)
            check("inbound: no me, no connection with that session → dropped", announced == [])
            store.connect(CARL, "whatsapp", credentials={"url": WA_B.url, "api_key": "key-b", "session": "default"})
            await asyncio.sleep(0.1)
            await post(voice_event(None, "default", "N3", WA_A.root), dropped=True)
            check("inbound: no me, several connections with that session → dropped", announced == [])
            store.disconnect(CARL, "whatsapp")
            WA_A.calls(), WA_B.calls()

            # Lazily: an event for an account no connection has yet.
            store.update(BOB, "whatsapp", account="")
            accounts._retry_at.clear()
            await post(voice_event(B_ACCOUNT, "bob", "L1", WA_B.root))
            check("inbound: account learned lazily, the event then routed to Bob",
                  announced == [BOB.id] and store.require(BOB, "whatsapp").account == B_ACCOUNT, announced)

            # A session WhatsApp signed out: Bob's connection needs reconnecting, nobody else's.
            def status_event(status: str) -> Dict[str, Any]:
                return {"event": "session.status", "session": "bob", "engine": "NOWEB",
                        "me": {"id": B_ACCOUNT, "pushName": "x"}, "payload": {"status": status}}
            await post(status_event("SCAN_QR_CODE"))
            marked = await until(lambda: bool(store.reconnects(BOB)))
            check("session.status: signed out → Bob's WhatsApp needs reconnecting (scan the QR code), the admin's not",
                  marked and [r.addon for r in store.reconnects(BOB)] == ["whatsapp"]
                  and "QR code" in store.reconnects(BOB)[0].reason and store.reconnects(ADMIN) == [],
                  store.reconnects(BOB))
            await post(status_event("WORKING"))
            check("session.status: working again clears it", await until(lambda: store.reconnects(BOB) == []),
                  store.reconnects(BOB))
            phone_patch.stop()


async def main() -> None:
    await WA_A.start()
    await WA_B.start()
    test_import()
    await test_connect()
    await test_tools()
    await test_read_and_forward()
    test_contacts()
    await test_saved_contacts_in_tools()
    await test_pin_send()
    await test_recipient()
    await test_saved_contact()
    await test_card_target()
    await test_names()
    await test_maybe_sent()
    await test_own_chat()
    await test_inbound()
    await WA_A.server.close()
    await WA_B.server.close()


if __name__ == "__main__":
    asyncio.run(main())
    passed = sum(1 for _, ok in results if ok)
    print(f"\n{passed}/{len(results)} passed")
    raise SystemExit(0 if passed == len(results) else 1)
