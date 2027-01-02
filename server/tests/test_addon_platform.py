"""What an installed add-on can do like an official one (docs/writing-an-addon.md):
server settings (declared, env overrides, stored encrypted, admin-only API,
secret values never returned), inbound webhooks (HMAC / shared secret /
per-connection URL token, unverified → 403, unknown → 404, disabled → 404,
too large → 413, no Dana token needed), the OAuth helper (consent URL with
state and PKCE, callback exchange with the verifier, encrypted storage on
the connection, refresh, a state of another user or a used one refused) and
Telegram buttons (an addon's button reaches its handler for a user who has
it, never for one who has not). Robin (admin) and Gal (member) have the test
addon, Maya has not.
Run: bin/test test_addon_platform
"""

import asyncio
import base64
import hashlib
import json
import os
import sys
import time
from types import SimpleNamespace
from typing import Any, Dict, List, Tuple
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlsplit

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("addon_platform_test")
from cryptography.fernet import Fernet
os.environ["CREDENTIALS_KEY"] = Fernet.generate_key().decode()  # a throwaway key

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from core import db, notify, server_settings, users

db.migrate()
users.bootstrap()
from addons import bootstrap as addons_bootstrap  # noqa: E402  (every official addon loaded before the test's own)
addons_bootstrap.bootstrap()

from core import addons_api  # noqa: E402
from core.auth import setup_auth  # noqa: E402
from core.addons import (ADDRESS, Addon, Field, Touches, credential, hmac_signature, server_setting,  # noqa: E402
                         shared_secret, state, store, url_token)
from core.addons import oauth, webhooks  # noqa: E402
from core.addons.hooks import signature  # noqa: E402
from core.telegram_bot import TelegramBot  # noqa: E402

results: List[Tuple[str, bool]] = []


def check(name: str, cond: bool, detail: Any = "") -> None:
    results.append((name, bool(cond)))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))


ROBIN = users.first_admin()
assert ROBIN is not None
GAL = users.create("Gal")
MAYA = users.create("Maya")
TOKENS = {u.id: users.issue_token(u.id, "app")[0] for u in (ROBIN, GAL, MAYA)}


def h(user: Any) -> Dict[str, str]:
    return {"Authorization": f"Bearer {TOKENS[user.id]}"}


addon = Addon("hooky", title="Hooky", description="Test addon",
              touches=Touches(stores_credentials=True),
              credentials=(Field("signing_key", required=False), Field(oauth.CREDENTIAL, required=False)),
              server_settings=(Field("secret", "The service's signing secret", env="HOOKY_SECRET"),
                               Field("base", "Where the service is", type=ADDRESS, default="https://svc.example")))
calls: List[Tuple[str, Any, bytes]] = []


@addon.webhook("events", verify=hmac_signature("X-Sig", server_setting("secret"), prefix="sha256="))
async def on_events(call: webhooks.WebhookCall) -> Dict[str, Any]:
    calls.append(("events", call.user, call.body))
    return {"got": call.json().get("n")}


@addon.webhook("ping", verify=shared_secret("X-Token", server_setting("secret")))
async def on_ping(call: webhooks.WebhookCall) -> None:
    calls.append(("ping", call.user, call.body))


@addon.webhook("mine", verify=(url_token(), hmac_signature("X-Sig", credential("signing_key"))))
async def on_mine(call: webhooks.WebhookCall) -> Dict[str, Any]:
    calls.append(("mine", call.user, call.body))
    return {"user": users.current().id if users.current() else None}


def test_declarations() -> None:
    cases = [(lambda: addon.webhook("x", verify=()), "no check"),
             (lambda: addon.webhook("y", verify=hmac_signature("X", credential("k"))), "credential without url_token"),
             (lambda: addon.webhook("z", verify=hmac_signature("X", server_setting("nope"))), "unknown server setting"),
             (lambda: addon.webhook("Bad Path", verify=url_token()), "bad path"),
             (lambda: Addon("hooky2", settings=(Field("a", env="A"),)), "env on a user setting")]
    for bad, why in cases:
        try:
            bad()
            check(f"refused at declaration: {why}", False)
        except (ValueError, TypeError):
            check(f"refused at declaration: {why}", True)


def test_server_settings() -> None:
    check("an unset server setting is empty; an address falls back to its default",
          addon.server_value("secret") == "" and addon.server_value("base") == "https://svc.example")
    addon.set_server_value("secret", "s3cret-value", by=ROBIN.id)
    raw = server_settings.get("addon.hooky.secret")
    check("stored encrypted (not the value in the database)", isinstance(raw, str) and "s3cret-value" not in raw)
    check("read back", addon.server_value("secret") == "s3cret-value" and addon.server_value_source("secret") == "stored")
    os.environ["HOOKY_SECRET"] = "from-env"
    check("its env variable overrides the stored value", addon.server_value("secret") == "from-env"
          and addon.server_value_source("secret") == "env")
    del os.environ["HOOKY_SECRET"]
    addon.set_server_value("secret", None)
    check("None removes it", addon.server_value("secret") == "")
    addon.set_server_value("secret", "s3cret-value")


async def test_server_settings_api(client: TestClient) -> None:
    r = await client.put("/api/addons/hooky/server-settings", headers=h(GAL), json={"values": {"secret": "x"}})
    check("a member cannot change server settings (403)", r.status == 403)
    r = await client.put("/api/addons/hooky/server-settings", headers=h(ROBIN), json={"values": {"nope": "x"}})
    check("an unknown server setting: 400 naming it", r.status == 400 and (await r.json())["field"] == "nope")
    r = await client.put("/api/addons/hooky/server-settings", headers=h(ROBIN),
                         json={"values": {"base": "https://other.example/api"}})
    body = await r.json()
    rows = {f["name"]: f for f in body["server_settings"]}
    check("an admin sets an address; the payload says where each value comes from",
          r.status == 200 and rows["base"]["value"] == "https://other.example/api" and rows["base"]["source"] == "stored"
          and rows["secret"]["set"] and rows["secret"]["source"] == "stored", rows)
    check("a secret server setting's value is never returned", "value" not in rows["secret"]
          and "s3cret-value" not in json.dumps(body))
    r = await client.get("/api/addons/hooky", headers=h(GAL))
    check("a member gets no server settings", r.status == 200 and (await r.json())["server_settings"] == [])
    r = await client.put("/api/addons/hooky/server-settings", headers=h(ROBIN), json={"values": {"base": "ftp://x"}})
    check("a bad address: 400 invalid", r.status == 400)


async def test_webhooks(client: TestClient) -> None:
    body = b'{"n": 7}'
    good = {"X-Sig": "sha256=" + signature("s3cret-value", body)}
    r = await client.post("/webhook/hooky/events", data=body, headers=good)
    check("a signed webhook reaches its handler without a Dana token, with no user",
          r.status == 200 and (await r.json()) == {"got": 7} and calls[-1] == ("events", None, body))
    n = len(calls)
    r = await client.post("/webhook/hooky/events", data=body, headers={"X-Sig": "sha256=" + "0" * 64})
    check("a bad signature: 403, not handled", r.status == 403 and len(calls) == n)
    r = await client.post("/webhook/hooky/events", data=body + b" ", headers=good)
    check("a changed body: 403", r.status == 403 and len(calls) == n)
    check("a Dana token does not replace the signature (bad sig + token → 403)",
          (await client.post("/webhook/hooky/events", data=body, headers={"X-Sig": "x", **h(ROBIN)})).status == 403)
    r = await client.post("/webhook/hooky/ping", data=b"", headers={"X-Token": "s3cret-value"})
    check("shared secret: the right header → 200 accepted", r.status == 200 and (await r.json()) == {"status": "accepted"})
    r = await client.post("/webhook/hooky/ping", data=b"", headers={"X-Token": "wrong"})
    check("shared secret: a wrong one → 403", r.status == 403)
    r = await client.post("/webhook/hooky/nothing", data=b"")
    check("an undeclared webhook path: 401 like any other path (not inbound)", r.status == 401)
    r = await client.post("/webhook/hooky/events", data=b"x" * (webhooks.MAX_BODY + 10), headers=good)
    check("a body over the limit: 413", r.status == 413)
    addon.set_server_value("secret", None)
    r = await client.post("/webhook/hooky/events", data=body, headers=good)
    check("no secret set: every webhook refused (403)", r.status == 403)
    addon.set_server_value("secret", "s3cret-value")
    state.set_disabled("hooky", True, by=ROBIN)
    r = await client.post("/webhook/hooky/events", data=body, headers=good)
    check("an addon disabled on the server: 404", r.status == 404)
    state.set_disabled("hooky", False, by=ROBIN)

    # Per connection: the token names the connection; its credential signs.
    store.connect(GAL, "hooky", credentials={"signing_key": "gal-key"})
    store.connect(ROBIN, "hooky", credentials={"signing_key": "robin-key"})
    gal_conn, robin_conn = store.require(GAL, "hooky"), store.require(ROBIN, "hooky")
    gal_url = webhooks.url_for(gal_conn, "mine")
    check("a per-connection URL carries a token and stays the same", gal_url.startswith("/webhook/hooky/mine/")
          and webhooks.url_for(gal_conn, "mine") == gal_url and gal_url != webhooks.url_for(robin_conn, "mine"))
    payload = b'{"hello": 1}'
    r = await client.post(gal_url, data=payload, headers={"X-Sig": signature("gal-key", payload)})
    check("Gal's URL signed with Gal's key: handled as Gal", r.status == 200 and (await r.json()) == {"user": GAL.id}
          and calls[-1][1] == GAL)
    r = await client.post(gal_url, data=payload, headers={"X-Sig": signature("robin-key", payload)})
    check("Gal's URL signed with Robin's key: 403", r.status == 403)
    r = await client.post("/webhook/hooky/mine/not-a-token", data=payload, headers={"X-Sig": signature("gal-key", payload)})
    check("a made-up token: 404", r.status == 404)
    r = await client.get("/api/addons/hooky", headers=h(GAL))
    hooks = {w["path"]: w for w in (await r.json())["webhooks"]}
    check("the Addons payload gives Gal her own URL", hooks["mine"]["url"] == gal_url and hooks["events"]["url"]
          == "/webhook/hooky/events")
    r = await client.get(f"/api/addons/hooky?user={GAL.id}", headers=h(ROBIN))
    check("an admin acting for Gal does not get her token", {w["path"]: w for w in (await r.json())["webhooks"]}
          ["mine"]["url"] is None)
    rotated = webhooks.connection_token(gal_conn, rotate=True)
    r = await client.post(gal_url, data=payload, headers={"X-Sig": signature("gal-key", payload)})
    check("after rotating, the old URL is 404", r.status == 404 and rotated not in gal_url)
    store.disconnect(GAL, "hooky")
    new_url = f"/webhook/hooky/mine/{rotated}"
    r = await client.post(new_url, data=payload, headers={"X-Sig": signature("gal-key", payload)})
    check("once Gal disconnected, her URL is 404", r.status == 404)


# --- OAuth ---------------------------------------------------------------------------------

token_requests: List[Dict[str, str]] = []
rotating = ["rot-1"]


async def fake_token(request: web.Request) -> web.Response:
    form = dict(await request.post())
    token_requests.append(form)
    if form.get("grant_type") == "authorization_code":
        if form.get("code") != "good-code":
            return web.json_response({"error": "invalid_grant"}, status=400)
        return web.json_response({"access_token": "at-1", "refresh_token": "rt-1", "expires_in": 3600,
                                  "scope": "read write"})
    if form.get("refresh_token") == "down":
        return web.json_response({"error": "temporarily_unavailable"}, status=503)
    if form.get("refresh_token") == rotating[-1]:  # a service that replaces the refresh token at each use
        rotating.append(f"rot-{len(rotating) + 1}")
        await asyncio.sleep(0.05)
        return web.json_response({"access_token": f"at-{rotating[-1]}", "refresh_token": rotating[-1], "expires_in": 3600})
    if form.get("grant_type") == "refresh_token" and form.get("refresh_token") == "rt-1":
        return web.json_response({"access_token": "at-2", "expires_in": 3600})
    return web.json_response({"error": "invalid_grant"}, status=400)


async def test_oauth(client: TestClient, base: str) -> None:
    prov = oauth.register(oauth.Provider("hookysvc", addon="hooky", authorize_url="https://svc.example/authorize",
                                         token_url=base + "/fake/token", scopes=("read", "write"),
                                         client=lambda: ("client-1", "client-secret")))
    r = await client.get("/api/oauth/hookysvc/connect", headers=h(GAL), allow_redirects=False)
    check("connect: 302 to the service's consent page", r.status == 302
          and r.headers["Location"].startswith("https://svc.example/authorize?"))
    q = {k: v[0] for k, v in parse_qs(urlsplit(r.headers["Location"]).query).items()}
    check("…with the client id, scopes, a state and an S256 PKCE challenge",
          q["client_id"] == "client-1" and q["scope"] == "read write" and q["state"] and q["code_challenge_method"] == "S256"
          and q["redirect_uri"].endswith("/api/oauth/hookysvc/callback"))
    r = await client.get(f"/api/oauth/hookysvc/callback?state={q['state']}&code=good-code", headers=h(ROBIN),
                         allow_redirects=False)
    check("another user's state: expired, nothing stored", "oauth=expired" in r.headers["Location"]
          and not store.is_connected(GAL, "hooky"))
    r = await client.get("/api/oauth/hookysvc/connect", headers=h(GAL), allow_redirects=False)
    q = {k: v[0] for k, v in parse_qs(urlsplit(r.headers["Location"]).query).items()}
    r = await client.get(f"/api/oauth/hookysvc/callback?state={q['state']}&code=good-code", headers=h(GAL),
                         allow_redirects=False)
    sent = token_requests[-1]
    verifier = sent.get("code_verifier", "")
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    check("callback: connected, the code exchanged with the PKCE verifier and the client secret",
          "oauth=connected" in r.headers["Location"] and challenge == q["code_challenge"]
          and sent["client_secret"] == "client-secret", r.headers.get("Location"))
    conn = store.require(GAL, "hooky")
    grant = oauth.stored(conn)
    check("the tokens are on Gal's connection (encrypted with the credentials)",
          grant is not None and grant.access_token == "at-1" and grant.refresh_token == "rt-1"
          and grant.scopes == ("read", "write"))
    r = await client.get(f"/api/oauth/hookysvc/callback?state={q['state']}&code=good-code", headers=h(GAL),
                         allow_redirects=False)
    check("a used state: expired", "oauth=expired" in r.headers["Location"])
    check("a fresh access token is used as is", await oauth.access_token(conn, "hookysvc") == "at-1")
    store.update(GAL, "hooky", credentials={oauth.CREDENTIAL: json.dumps({**grant.to_json(), "expires_at": time.time()})})
    conn = store.require(GAL, "hooky")
    check("an expiring one is refreshed (and kept the refresh token)", await oauth.access_token(conn, "hookysvc") == "at-2"
          and oauth.stored(store.require(GAL, "hooky")).refresh_token == "rt-1")

    def expired(refresh_token: str) -> Any:
        store.update(GAL, "hooky", credentials={oauth.CREDENTIAL: json.dumps(
            {"access_token": "x", "refresh_token": refresh_token, "expires_at": time.time()})})
        return store.require(GAL, "hooky")

    conn = expired("rot-1")
    before = len(token_requests)
    got = await asyncio.gather(oauth.access_token(conn, "hookysvc"), oauth.access_token(conn, "hookysvc"),
                               return_exceptions=True)
    check("two calls at once refresh once (a refresh token may be good for one use) and both get the token",
          got == ["at-rot-2", "at-rot-2"] and len(token_requests) == before + 1, got)
    check("…nobody is asked to reconnect", not store.reconnects(GAL, "hooky"))
    conn, before = expired(rotating[-1]), len(token_requests)
    stopped, other = (asyncio.create_task(oauth.access_token(conn, "hookysvc")) for _ in range(2))
    while len(token_requests) == before:
        await asyncio.sleep(0.005)
    stopped.cancel()  # its turn was stopped while the service was already replacing the refresh token
    got = (await asyncio.gather(stopped, other, return_exceptions=True))[1]
    check("the caller that refreshes is stopped: the other one still gets the token, from the one refresh",
          got == f"at-{rotating[-1]}" and len(token_requests) == before + 1 and not store.reconnects(GAL, "hooky"), got)
    try:
        await oauth.access_token(expired("down"), "hookysvc")
        check("a 503 while refreshing raises, without asking to reconnect", False)
    except oauth.OAuthError:
        check("a 503 while refreshing raises, without asking to reconnect", not store.reconnects(GAL, "hooky"),
              store.reconnects(GAL, "hooky"))
    store.update(GAL, "hooky", credentials={oauth.CREDENTIAL: json.dumps({"access_token": "x", "refresh_token": "bad",
                                                                          "expires_at": time.time()})})
    try:
        await oauth.access_token(store.require(GAL, "hooky"), "hookysvc")
        check("a refused refresh raises and asks to reconnect", False)
    except oauth.OAuthError:
        check("a refused refresh raises and asks to reconnect", bool(store.reconnects(GAL, "hooky")))
    unconfigured = oauth.register(oauth.Provider("hookyoff", addon="hooky", authorize_url="https://x.example/a",
                                                 token_url="https://x.example/t", client=lambda: ("", "")))
    r = await client.get("/api/oauth/hookyoff/connect", headers=h(GAL), allow_redirects=False)
    check("no client id: 503 oauth_not_configured", r.status == 503 and unconfigured.name == "hookyoff")
    check("connect_path for a provider", oauth.connect_path("hookysvc") == "/api/oauth/hookysvc/connect"
          and prov.configured())


# --- Telegram buttons ----------------------------------------------------------------------

pressed: List[Tuple[str, str]] = []


@addon.telegram_button
async def on_button(user: Any, key: str, press: notify.ButtonPress) -> None:
    pressed.append((user.id, key))
    await press.answer("ok")


async def test_telegram_buttons() -> None:
    button = notify.Button("Do it", "hooky", "k1")
    check("a button's data is a:<addon>:<key>", button.data == "a:hooky:k1"
          and notify.parse_button(button.data) == ("hooky", "k1") and notify.parse_button("undo:1") is None)
    try:
        notify.Button("x", "hooky", "k" * 70).data
        check("a key over Telegram's 64 bytes is refused", False)
    except ValueError:
        check("a key over Telegram's 64 bytes is refused", True)
    bot = TelegramBot.__new__(TelegramBot)
    bot.bot = AsyncMock()
    notify.register_telegram(bot)
    try:
        sent = await notify.telegram_send(4242, "Hello", parse_mode="HTML", buttons=(button,))
        markup = bot.bot.send_message.await_args.kwargs["reply_markup"]
        check("telegram_send: the text and the addon's button", sent
              and markup.inline_keyboard[0][0].callback_data == "a:hooky:k1")
        check("telegram_send without a chat: False", not await notify.telegram_send(None, "x"))
    finally:
        notify.register_telegram(None)
    for who, expect in ((ROBIN, True), (MAYA, False)):
        query = SimpleNamespace(data="a:hooky:k2", answer=AsyncMock(), message=None)
        await bot.handle_addon_button(query, who)
        got = (who.id, "k2") in pressed
        check(f"a press reaches the handler {'for a user who has the addon' if expect else 'never without the addon'}",
              got == expect and (expect or query.answer.await_args.kwargs.get("show_alert")))


async def main() -> None:
    test_declarations()
    test_server_settings()
    app = web.Application()
    setup_auth(app)
    addons_api.setup(app)
    webhooks.setup(app)
    oauth.setup(app)
    app.router.add_post("/fake/token", fake_token)
    server = TestServer(app)
    client = TestClient(server)
    await client.start_server()
    try:
        # The fake token endpoint is this server's: let it through without a Dana token.
        base = str(server.make_url("")).rstrip("/")
        app_public = getattr(sys.modules["core.auth"], "_PUBLIC_PATHS")
        sys.modules["core.auth"]._PUBLIC_PATHS = frozenset({*app_public, "/fake/token"})
        await test_server_settings_api(client)
        await test_webhooks(client)
        await test_oauth(client, base)
        await test_telegram_buttons()
    finally:
        await client.close()


asyncio.run(main())
failed = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(failed)}/{len(results)} passed")
sys.exit(1 if failed else 0)
