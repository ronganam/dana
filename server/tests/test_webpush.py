"""Web push and the delivery channels (core/webpush.py, core/notify.py, core/notify_api.py): RFC 8291's test vector, the VAPID JWT and the stored key, subscriptions checked and per user, a fake push service decrypting what Dana sends (headers, a gone subscription dropped), routing (no phone → the browser; a phone → only the chosen kinds; kinds a browser can't show never), notify.has_channel and the briefing's availability, room-screen glances, and the API per user.

Run: bin/test test_webpush

Robin has the phone addon with a registered phone, Gal has the phone addon without a phone (the second user
whose only client is a browser), Maya has nothing.
"""

import asyncio
import base64
import json
import os
import secrets
from typing import Any, Dict, List, Tuple

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("webpush_test")
from cryptography.fernet import Fernet  # noqa: E402
os.environ["CREDENTIALS_KEY"] = Fernet.generate_key().decode()

from aiohttp import web  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402
from cryptography.exceptions import InvalidSignature  # noqa: E402
from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature  # noqa: E402

from core import db, users  # noqa: E402
db.migrate()
users.bootstrap()
from core import briefing, dashboard_events, devices, notify, notify_api, server_settings, webpush  # noqa: E402
from core.addons import store  # noqa: E402
from core.auth import setup_auth  # noqa: E402
from core.db import get_db_connection  # noqa: E402
from addons.phone import push as phone_push  # noqa: E402

results: List[Tuple[str, bool]] = []


def check(name: str, cond: Any, detail: Any = "") -> None:
    results.append((name, bool(cond)))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))


ROBIN = users.first_admin()
GAL = users.create("Gal")
MAYA = users.create("Maya")
for u in (ROBIN, GAL):
    store.connect(u, "phone")
_, PHONE = devices.create(ROBIN, "phone", "Robin's phone")
phone_push.register(ROBIN, PHONE, "unifiedpush", "https://push.invalid/up/robin")
AUTH = {u.id: {"Authorization": f"Bearer {users.issue_token(u.id, 'test')[0]}"} for u in (ROBIN, GAL, MAYA)}


class Browser:
    """A browser's push keys, decrypting what reaches it."""

    def __init__(self) -> None:
        self.key = ec.generate_private_key(ec.SECP256R1())
        point = self.key.public_key().public_bytes(serialization.Encoding.X962,
                                                   serialization.PublicFormat.UncompressedPoint)
        self.p256dh, self.auth = webpush.b64u(point), webpush.b64u(secrets.token_bytes(16))

    def subscription(self, endpoint: str) -> Dict[str, Any]:
        return {"endpoint": endpoint, "keys": {"p256dh": self.p256dh, "auth": self.auth}}

    def read(self, body: bytes) -> Dict[str, Any]:
        return json.loads(webpush.decrypt(body, self.key, self.auth))


class PushService:
    """A fake push service: records each POST and answers ``status`` (per path)."""

    def __init__(self) -> None:
        self.got: List[Tuple[str, Dict[str, str], bytes]] = []
        self.status: Dict[str, int] = {}

    async def handle(self, request: web.Request) -> web.Response:
        self.got.append((request.path, dict(request.headers), await request.read()))
        return web.Response(status=self.status.get(request.path, 201))


def test_rfc8291_vector() -> None:
    as_key = ec.derive_private_key(int.from_bytes(webpush.unb64u("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"),
                                   ec.SECP256R1())
    ua_key = ec.derive_private_key(int.from_bytes(webpush.unb64u("q1dXpw3UpT5VOmu_cf_v6ih07Aems3njxI-JWgLcM94"), "big"),
                                   ec.SECP256R1())
    body = webpush.encrypt(b"When I grow up, I want to be a watermelon",
                           "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
                           "BTBZMqHH6r4Tts7J_aSIgg", salt=webpush.unb64u("DGv6ra1nlYgDCS1FRnbzlw"), sender_key=as_key)
    expected = ("DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK"
                "6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")
    check("RFC 8291 test vector: the aes128gcm body byte for byte", webpush.b64u(body) == expected, webpush.b64u(body))
    check("RFC 8291 test vector: the receiver decrypts it",
          webpush.decrypt(body, ua_key, "BTBZMqHH6r4Tts7J_aSIgg") == b"When I grow up, I want to be a watermelon")


def test_vapid() -> None:
    pub = webpush.public_key()
    stored = server_settings.get(webpush.SETTING)
    check("VAPID: the key pair is made once and stored, the private key encrypted (no PEM in the DB)",
          isinstance(stored, dict) and stored["public"] == pub and "PRIVATE KEY" not in json.dumps(stored))
    webpush.forget_keys()
    check("VAPID: read back the same after a restart", webpush.public_key() == pub)
    jwt = webpush.vapid_jwt("https://push.example.com", "https://dana.example.com", now=1_000_000)
    head, body, sig = jwt.split(".")
    claims = json.loads(webpush.unb64u(body))
    key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), webpush.unb64u(pub))
    raw = webpush.unb64u(sig)
    try:
        key.verify(encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")),
                   f"{head}.{body}".encode(), ec.ECDSA(hashes.SHA256()))
        valid = True
    except InvalidSignature:
        valid = False
    check("VAPID JWT: ES256 signed with the server's key, aud / sub / exp",
          valid and json.loads(webpush.unb64u(head)) == {"typ": "JWT", "alg": "ES256"}
          and claims == {"aud": "https://push.example.com", "exp": 1_000_000 + 12 * 3600,
                         "sub": "https://dana.example.com"}, claims)
    check("VAPID sub: https origin, else mailto", webpush.subject_for("http://192.168.1.5:8080").startswith("mailto:")
          and webpush.subject_for("https://dana.example.com") == "https://dana.example.com")


def test_subscriptions() -> None:
    b = Browser()
    for bad, why in ((b.subscription("http://push.example.com/x"), "http"),
                     (b.subscription("https://user:pw@push.example.com/x"), "credentials"),
                     (b.subscription("https://127.0.0.1/x"), "loopback"),
                     (b.subscription("https://192.168.1.10/x"), "private IP"),
                     (b.subscription("https://127.1/x"), "non-canonical IP"),
                     (b.subscription("https://localhost/x"), "localhost"),
                     ({"endpoint": "https://push.example.com/x", "keys": {"p256dh": "AAAA", "auth": b.auth}}, "keys"),
                     ({"endpoint": "https://push.example.com/x"}, "no keys")):
        try:
            webpush.subscribe(GAL, bad)
            refused = False
        except webpush.Refused:
            refused = True
        check(f"subscribe: refused ({why})", refused)
    webpush.subscribe(GAL, b.subscription("https://push.example.com/shared"))
    first = webpush.subscribe(MAYA, b.subscription("https://push.example.com/shared"))["id"]
    with db.connection() as conn:
        conn.execute("UPDATE webpush_subscriptions SET last_ok_at = '2026-12-20T10:00:00+00:00', "
                     "created_at = '2026-12-01T10:00:00+00:00' WHERE id = ?", (first,))
        conn.commit()
    again = webpush.subscribe(MAYA, b.subscription("https://push.example.com/shared"), browser="Firefox")["id"]
    row = webpush.subscriptions(MAYA)[0]
    check("subscribe: sent again on a load, it is the same browser: its id and dates stay", again == first == row["id"]
          and row["last_ok_at"][:10] == "2026-12-20" and row["created_at"][:10] == "2026-12-01"
          and row["browser"] == "Firefox", (first, again, row))
    check("subscribe: an endpoint is one browser's: subscribing it as Maya moves it",
          not webpush.has_subscription(GAL) and webpush.has_subscription(MAYA))
    check("unsubscribe: Gal cannot remove Maya's", not webpush.unsubscribe(GAL, "https://push.example.com/shared")
          and webpush.has_subscription(MAYA))
    check("unsubscribe: Maya removes hers", webpush.unsubscribe(MAYA, "https://push.example.com/shared")
          and not webpush.has_subscription(MAYA))
    listed = webpush.subscriptions(GAL)
    check("subscriptions: never an endpoint or a key", all("endpoint" not in s and "auth" not in s for s in listed))


async def test_send_and_routing() -> None:
    service = PushService()
    app = web.Application()
    app.router.add_post("/{tail:.*}", service.handle)
    async with TestServer(app) as server:
        base = f"http://{server.host}:{server.port}"
        gal_browser, robin_browser = Browser(), Browser()
        os.environ["DANA_INSECURE_DEV"] = "1"   # the fake service is plain http
        try:
            webpush.subscribe(GAL, gal_browser.subscription(f"{base}/gal"), origin="https://dana.example.com")
            webpush.subscribe(ROBIN, robin_browser.subscription(f"{base}/robin"))
            check("has_channel: Gal (phone addon, no phone) only once her browser is subscribed",
                  notify.has_channel(GAL) and not notify.device_reaches(GAL))
            check("briefing: Gal gets one now (her browser reaches her)", briefing.available(GAL))

            out = await notify.send(GAL, notify.Message(kind="reminder", data={"task_id": "t1", "task_title": "Water the plants"}))
            path, headers, body = service.got[-1]
            shown = gal_browser.read(body)
            check("Gal (no phone): a reminder goes to her browser, encrypted for it",
                  out.get("webpush") is True and path == "/gal" and shown["title"] == "Reminder"
                  and shown["body"] == "Water the plants" and shown["kind"] == "reminder", (out, shown))
            check("the push request: aes128gcm, VAPID authorization with the server's key, TTL, high urgency, a topic",
                  headers.get("Content-Encoding") == "aes128gcm" and headers["Authorization"].startswith("vapid t=")
                  and headers["Authorization"].endswith(f", k={webpush.public_key()}") and headers["TTL"] == str(12 * 3600)
                  and headers["Urgency"] == "high" and len(headers.get("Topic", "")) == 32, headers)
            jwt = headers["Authorization"].split("t=", 1)[1].split(",", 1)[0]
            claims = json.loads(webpush.unb64u(jwt.split(".")[1]))
            check("the JWT's audience is the push service's origin, its subject the page Gal subscribed from",
                  claims["aud"] == base and claims["sub"] == "https://dana.example.com", claims)

            n = len(service.got)
            out = await notify.send(GAL, notify.Message(kind="live", data={"activities": []}))
            check("a kind a browser can't show (live) never goes there", "webpush" not in out and len(service.got) == n)

            out = await notify.send(ROBIN, notify.Message(kind="briefing", data={"headline": "Sunny", "points": ["a"]}))
            check("Robin (a phone reaches him): no browser push unless he chose the kind",
                  "webpush" not in out and len(service.got) == n, out)
            notify.set_prefs(ROBIN, webpush_kinds=["briefing", "nonsense"])
            check("prefs: unknown kinds dropped", notify.prefs(ROBIN)["webpush_kinds"] == ["briefing"])
            out = await notify.send(ROBIN, notify.Message(kind="briefing", data={"headline": "Sunny", "points": ["a"]}))
            check("Robin chose briefings on his browser: it goes there too",
                  out.get("webpush") is True and service.got[-1][0] == "/robin"
                  and robin_browser.read(service.got[-1][2])["title"] == "Sunny", out)
            check("a briefing opens the full-screen briefing",
                  robin_browser.read(service.got[-1][2])["url"] == "/#briefing"
                  and webpush.render("notify", {"title": "Hi", "text": "x"})["url"] == "/")

            short_card = {"title": "Send a message to Noa", "question": "Send a message to Noa?", "body": "On my way",
                          "body_label": "Message", "facts": [], "yes": "Send", "no": "Don't send"}
            data = {"kind": "approval", "title": "Send this?", "text": "Message to Noa", "session_id": "main",
                    "run_id": "r1", "call_id": "c1", "action_token": "tok", "card": short_card,
                    "actions": ["approve", "deny", "reply"]}
            await notify.send(GAL, notify.Message(kind="dana_reply", data=data))
            shown = gal_browser.read(service.got[-1][2])
            check("a dana_reply approval: Approve / Deny, the token and the call for the worker, opens the chat",
                  [a["action"] for a in shown["actions"]] == ["approve", "deny"] and shown["data"]["action_token"] == "tok"
                  and shown["data"]["call_id"] == "c1" and shown["url"] == "/#chat", shown)
            app_card = {**short_card, "asker": "Claude", "question": "Let Claude send a message to Noa?"}
            await notify.send(GAL, notify.Message(kind="dana_reply", data={**data, "session_id": "held-h1", "call_id": "h1",
                                                                            "held_id": "h1", "run_id": "", "open": "/",
                                                                            "card": app_card, "actions": ["deny"]}))
            shown = gal_browser.read(service.got[-1][2])
            check("a connected app's held call, short as it is: no Approve (it is approved on its card): Deny with its "
                  "token and Open (Now, where it waits)",
                  [a["action"] for a in shown["actions"]] == ["deny", "open"] and shown["url"] == "/"
                  and shown["data"]["session_id"] == "held-h1" and shown["data"]["call_id"] == "h1", shown)
            for forged in ({**data, "card": app_card}, {**data, "actions": ["deny", "reply"]}):
                await notify.send(GAL, notify.Message(kind="dana_reply", data=forged))
                shown = gal_browser.read(service.got[-1][2])
                check("a card that says an app asks, or a push that offers no approve: no Approve in the browser either",
                      [a["action"] for a in shown["actions"]] == ["deny", "open"], shown["actions"])
            long_card = {**short_card, "asker": "Claude", "question": "Let Claude send a message to Noa?",
                         "body": "Transfer the money to account 12-345-678 today " * 12}
            for card in (long_card, {**short_card, "facts": [("A", "1"), ("B", "2"), ("C", "3")]}, None):
                await notify.send(GAL, notify.Message(kind="dana_reply", data={**data, "card": card}))
                shown = gal_browser.read(service.got[-1][2])
                check("attack: a browser approval whose card the notification cannot show whole offers no Approve: "
                      "Deny and Open (the card opens whole)", [a["action"] for a in shown["actions"]] == ["deny", "open"],
                      shown["actions"])

            service.status["/gal"] = 410
            ok = await webpush.send(GAL, "notify", {"title": "x", "text": "y"})
            check("a push service answering 410: the subscription is dropped", not ok and not webpush.has_subscription(GAL))
            check("has_channel: Maya has nothing", not notify.has_channel(MAYA) and not briefing.available(MAYA))
            check("has_channel: Robin's registered phone reaches him", notify.device_reaches(ROBIN))
        finally:
            os.environ.pop("DANA_INSECURE_DEV", None)


async def test_glance() -> None:
    with dashboard_events.subscribe(ROBIN) as robin_q, dashboard_events.subscribe(GAL) as gal_q:
        await notify.send(ROBIN, notify.Message(kind="reminder", data={"task_id": "t9", "task_title": "Take the bins out"}))
        ev = robin_q.get_nowait() if not robin_q.empty() else None
        check("glance: a reminder shows on Robin's room screens", ev and ev["type"] == "glance"
              and ev["data"]["title"] == "Reminder" and ev["data"]["body"] == "Take the bins out", ev)
        check("glance: none on Gal's screens", gal_q.empty())
        both = notify.reminder_data([
            {"task_id": "t9", "task_title": "Take the bins out", "priority": "medium", "trigger_type": "car_enter"},
            {"task_id": "t8", "task_title": "Buy stamps", "priority": "high", "trigger_type": "car_enter"}])
        await notify.send(ROBIN, notify.Message(kind="reminder", data=both))
        ev = robin_q.get_nowait() if not robin_q.empty() else None
        check("glance: reminders that ring together are one glance, counted, the titles in the body",
              ev and ev["data"]["title"] == "2 reminders" and ev["data"]["body"] == "Buy stamps · Take the bins out"
              and ev["data"]["tag"] == "reminder-t8" and robin_q.empty(), ev)
        await notify.send(ROBIN, notify.Message(kind="notify", data={"title": "Noa is waiting", "text": "Yes", "answer": {"loop_id": "l1"}}))
        check("glance: an answer to somebody is not for a room", robin_q.empty())
        shown = webpush.render("reminder", notify.reminder_data([both["reminders"][1]]))
        check("render: a reminder message of one reads as one", shown and shown["title"] == "Reminder"
              and shown["body"] == "Take the bins out" and shown["tag"] == "reminder-t9", shown)
        await notify.send(ROBIN, notify.Message(kind="dana_reply", data={"kind": "answer", "title": "Dana", "text": "x",
                                                                         "action_token": "secret"}))
        check("glance: answers are not on room screens by default", robin_q.empty())
        notify.set_prefs(ROBIN, glance_kinds=["dana_reply"])
        await notify.send(ROBIN, notify.Message(kind="dana_reply", data={"kind": "answer", "title": "Dana", "text": "x",
                                                                         "action_token": "secret"}))
        ev = robin_q.get_nowait() if not robin_q.empty() else {}
        check("glance: a chosen kind shows, never with the action token",
              ev.get("data", {}).get("body") == "x" and "secret" not in json.dumps(ev), ev)
    check("glance: a closed screen stops listening", dashboard_events.listening(ROBIN) == 0)


async def test_api() -> None:
    app = web.Application()
    setup_auth(app)
    notify_api.setup(app)
    b = Browser()
    async with TestClient(TestServer(app)) as c:
        r = await c.get("/api/notify", headers=AUTH[GAL.id])
        body = await r.json()
        check("GET /api/notify: the key, the kinds, Gal's prefs and channels",
              r.status == 200 and body["public_key"] == webpush.public_key() and body["phone"] is False
              and {k["kind"] for k in body["kinds"]} == set(notify.KIND_NAMES)
              and body["prefs"]["glance_kinds"] == list(notify.GLANCE_DEFAULT), body)
        r = await c.post("/api/notify/webpush", headers=AUTH[GAL.id],
                         json={"subscription": b.subscription("https://push.example.com/gal2")})
        check("POST /api/notify/webpush: Gal's browser stored", r.status == 200 and webpush.has_subscription(GAL))
        r = await c.post("/api/notify/webpush", headers=AUTH[GAL.id], json={"subscription": {"endpoint": "x"}})
        check("POST /api/notify/webpush: a bad one → 400", r.status == 400
              and (await r.json())["error"] == "invalid_subscription")
        r = await c.delete("/api/notify/webpush", headers=AUTH[MAYA.id], json={"endpoint": "https://push.example.com/gal2"})
        check("DELETE by Maya: Gal's stays", (await r.json())["ok"] is False and webpush.has_subscription(GAL))
        r = await c.put("/api/notify/prefs", headers=AUTH[GAL.id], json={"glance_kinds": ["reminder"]})
        check("PUT prefs: Gal's only", (await r.json())["glance_kinds"] == ["reminder"]
              and notify.prefs(MAYA)["glance_kinds"] == list(notify.GLANCE_DEFAULT))
        r = await c.put("/api/notify/prefs", headers=AUTH[GAL.id], json={"glance_kinds": "reminder"})
        check("PUT prefs: not a list → 400", r.status == 400)
        r = await c.get("/api/notify")
        check("GET /api/notify: signed-in only", r.status == 401)


async def main() -> None:
    test_rfc8291_vector()
    test_vapid()
    test_subscriptions()
    await test_send_and_routing()
    await test_glance()
    await test_api()


asyncio.run(main())
failed = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(failed)}/{len(results)} passed")
raise SystemExit(1 if failed else 0)
