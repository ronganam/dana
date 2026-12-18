"""Cross-site request forgery, refused once for every route (core/same_origin.py, in core/auth.py's middleware):
each client's real request shape still accepted, another origin's page refused (cross-site and same-site),
WebSocket hijacking, login CSRF, and JSON routes that read only JSON.

Run: bin/test test_same_origin

The second security review of the connector's door (N1) approved a held call with only the owner's
session cookie, ``Content-Type: text/plain`` and ``Origin: https://other.example.com``: aiohttp's
``request.json()`` ignores the type, nothing compared the origin, and ``SameSite=Lax`` keeps the cookie
off another *site*'s requests only. The routes here stand in for any of Dana's (the connector's own
held-call route is attacked in tests/test_connector_door.py); the request shapes are the clients' own.
"""

import asyncio
import os
import ssl
from typing import Any, Dict, Optional
from unittest import mock

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("same_origin_test")

import aiohttp  # noqa: E402
from aiohttp import web  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer, make_mocked_request  # noqa: E402

from core import access, auth, db, devices, same_origin, users  # noqa: E402
from core.auth import SESSION_COOKIE, setup_auth  # noqa: E402

db.migrate()
users.bootstrap()
import addons  # noqa: E402,F401  (the official addons: their declared webhooks are inbound)
from core import server  # noqa: E402

ROBIN = users.first_admin() or users.create("Robin", access.ADMIN)
TOKEN = users.issue_token(ROBIN.id, "phone")[0]
COOKIE = {"Cookie": f"{SESSION_COOKIE}={users.session_cookie_value(TOKEN)}"}
BODY = b'{"action": "approve", "read": true}'
DONE: Dict[str, int] = {}
failures = 0


def check(name: str, cond: Any, detail: Any = "") -> None:
    global failures
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))
    failures += 0 if cond else 1


async def approve(request: web.Request) -> web.Response:
    """A JSON route that acts (a held call's approval stands in for every one)."""
    try:
        body = await same_origin.json_body(request)
    except ValueError:
        return web.json_response({"error": "invalid"}, status=400)
    DONE["approve"] = DONE.get("approve", 0) + 1
    return web.json_response({"ok": True, "body": body})


async def upload(request: web.Request) -> web.Response:
    reader = await request.multipart()
    part = await reader.next()
    data = await part.read() if part is not None else b""  # type: ignore[union-attr]
    DONE["upload"] = DONE.get("upload", 0) + 1
    return web.json_response({"bytes": len(data)})


async def ws(request: web.Request) -> web.WebSocketResponse:
    sock = web.WebSocketResponse()
    await sock.prepare(request)
    await sock.send_str(f"hello {request['user'].id}")
    await sock.close()
    return sock


async def webhook(request: web.Request) -> web.Response:
    DONE["webhook"] = DONE.get("webhook", 0) + 1
    return web.json_response({"ok": True})


async def whoami(request: web.Request) -> web.Response:
    return web.json_response({"user": request["user"].id if request.get("user") else None})


def build() -> web.Application:
    app = web.Application()
    setup_auth(app)
    app.router.add_get("/api/whoami", whoami)
    app.router.add_post("/api/connector/held/{id}", approve)
    app.router.add_put("/api/connector/state", approve)
    app.router.add_post("/api/calls/upload", upload)
    app.router.add_get("/api/assistant/realtime", ws)
    app.router.add_post("/api/followup/answer", approve)
    app.router.add_post("/webhook/whatsapp/waha", webhook)
    return app


async def post(c: TestClient, path: str, headers: Dict[str, str], data: Any = BODY, method: str = "POST") -> int:
    r = await c.request(method, path, headers=headers, data=data, allow_redirects=False)
    return r.status


async def main() -> None:
    async with TestClient(TestServer(build())) as c:
        host = f"127.0.0.1:{c.port}"
        mine = f"http://{host}"
        json_type = {"Content-Type": "application/json"}

        # --- The review's reproduction: the cookie, text/plain, another site's origin ---------------------------
        DONE.clear()
        reproduction = {
            "text/plain, Origin of another site": {**COOKIE, "Content-Type": "text/plain",
                                                   "Origin": "https://other.example.com"},
            "form type, Origin of another site": {**COOKIE, "Content-Type": "application/x-www-form-urlencoded",
                                                  "Origin": "https://other.example.com"},
            "same-site (another subdomain): Sec-Fetch-Site same-site": {**COOKIE, **json_type,
                                                                        "Origin": "https://other.example.com",
                                                                        "Sec-Fetch-Site": "same-site"},
            "cross-site, even as JSON": {**COOKIE, **json_type, "Sec-Fetch-Site": "cross-site"},
            "another port on the same address (no fetch metadata)": {**COOKIE, **json_type,
                                                                     "Origin": f"http://127.0.0.1:{c.port + 1}"},
            "another host, same port": {**COOKIE, **json_type, "Origin": f"http://localhost:{c.port}"},
            "Origin null (a sandboxed frame)": {**COOKIE, **json_type, "Origin": "null"},
        }
        seen = {name: await post(c, "/api/connector/held/h1", headers) for name, headers in reproduction.items()}
        seen["PUT the switch, text/plain"] = await post(c, "/api/connector/state", {
            **COOKIE, "Content-Type": "text/plain", "Origin": "https://other.example.com"}, data=b'{"paused":false}',
            method="PUT")
        check("the session cookie on a request another origin's page made (cross-site, same-site, another port, "
              "another host, null): 403, and the route never runs", set(seen.values()) == {403}
              and not DONE.get("approve"), seen)
        r = await c.post("/api/connector/held/h1", headers={**COOKIE, "Content-Type": "text/plain",
                                                            "Origin": "https://other.example.com"}, data=BODY)
        check("…answered with a plain JSON error", (await r.json()) == same_origin.REFUSED)

        # --- Every client's real request shape still passes ----------------------------------------------------
        DONE.clear()
        clients = {
            "the web UI (fetch, same origin: the cookie, Origin, Sec-Fetch-Site, JSON)":
                {**COOKIE, **json_type, "Origin": mine, "Sec-Fetch-Site": "same-origin"},
            "an older browser (the cookie, its own Origin, no fetch metadata)": {**COOKIE, **json_type, "Origin": mine},
            "the phone, the watch, the TV (OkHttp: the Bearer token, JSON, no Origin)":
                {"Authorization": f"Bearer {TOKEN}", **json_type},
            "Raycast, Omarchy, bin/dana, the coding-agent hook (Bearer, JSON)":
                {"Authorization": f"Bearer {TOKEN}", **json_type, "Accept": "application/json"},
            "a Bearer token is not a browser's ambient credential: a foreign Origin beside it changes nothing":
                {"Authorization": f"Bearer {TOKEN}", **json_type, "Origin": "https://other.example.com"},
            "no Origin and no fetch metadata with the cookie (a client that is not a browser: it holds the cookie)":
                {**COOKIE, **json_type},
            "a proxy that ends TLS (Host kept, the request arrives as http, Origin https)":
                {**COOKIE, **json_type, "Host": "dana.example.com", "Origin": "https://dana.example.com"},
            "the user's own navigation (an app's WebView postUrl: Sec-Fetch-Site none, Origin null)":
                {**COOKIE, **json_type, "Sec-Fetch-Site": "none", "Origin": "null"},
        }
        seen = {name: await post(c, "/api/connector/held/h1", headers) for name, headers in clients.items()}
        check("each client's request shape is served as before", set(seen.values()) == {200}
              and DONE.get("approve") == len(clients), seen)
        with mock.patch.dict(os.environ, {"PUBLIC_URL": "https://dana.example.com"}):
            rewritten = await post(c, "/api/connector/held/h1", {**COOKIE, **json_type, "Host": "dana:8080",
                                                                 "Origin": "https://dana.example.com"})
            other = await post(c, "/api/connector/held/h1", {**COOKIE, **json_type, "Host": "dana:8080",
                                                             "Origin": "https://other.example.com"})
        check("a proxy that rewrites Host: PUBLIC_URL's origin is the server's own too (and no other)",
              rewritten == 200 and other == 403, (rewritten, other))
        # The third review's finding 7(b): nginx's default proxy_pass rewrites Host, so without PUBLIC_URL every
        # POST of the web UI on plain HTTP (no fetch metadata there) is refused: the log line says what to set.
        with mock.patch.object(same_origin.logger, "warning") as warned:
            behind_nginx = await post(c, "/api/connector/held/h1", {**COOKIE, **json_type, "Host": "127.0.0.1:8080",
                                                                    "Origin": "http://dana.lan.example.com"})
            unset_line = warned.call_args[0][0] if warned.call_args else ""
            with mock.patch.dict(os.environ, {"PUBLIC_URL": "https://dana.example.com"}):
                await post(c, "/api/connector/held/h1", {**COOKIE, **json_type, "Host": "127.0.0.1:8080",
                                                         "Origin": "http://elsewhere.example.com"})
            set_line = warned.call_args[0][0] if warned.call_args else ""
            await post(c, "/api/connector/held/h1", {**COOKIE, **json_type, "Sec-Fetch-Site": "cross-site"})
            fetch_line = warned.call_args[0][0] if warned.call_args else ""
        check("an Origin refused while PUBLIC_URL is unset: the log line says to set PUBLIC_URL or keep Host (never the "
              "header's value); not when PUBLIC_URL is set, nor for a refusal by fetch metadata",
              behind_nginx == 403 and "set PUBLIC_URL" in unset_line and "proxy_set_header Host $host" in unset_line
              and "dana.lan.example.com" not in unset_line and "PUBLIC_URL" not in set_line
              and "PUBLIC_URL" not in fetch_line, (unset_line, set_line, fetch_line))
        sw = await post(c, "/api/followup/answer", {**json_type, "Sec-Fetch-Site": "same-origin", "Origin": mine})
        sw_foreign = await post(c, "/api/followup/answer", {**json_type, "Sec-Fetch-Site": "cross-site"})
        check("the service worker's push answer (no cookie needed, its action token in the body) is served; another "
              "site's page sending one is refused", sw == 200 and sw_foreign == 403, (sw, sw_foreign))
        form = aiohttp.FormData()
        form.add_field("audio", b"x" * 100, filename="call.m4a", content_type="audio/mp4")
        r = await c.post("/api/calls/upload", data=form, headers={**COOKIE, "Origin": mine,
                                                                  "Sec-Fetch-Site": "same-origin"})
        form2 = aiohttp.FormData()
        form2.add_field("audio", b"x" * 100, filename="call.m4a", content_type="audio/mp4")
        r2 = await c.post("/api/calls/upload", data=form2, headers={"Authorization": f"Bearer {TOKEN}"})
        form3 = aiohttp.FormData()
        form3.add_field("audio", b"x" * 100, filename="call.m4a", content_type="audio/mp4")
        r3 = await c.post("/api/calls/upload", data=form3, headers={**COOKIE, "Origin": "https://other.example.com"})
        check("a file upload (multipart): from the web UI and from the app served; from another site's page 403",
              r.status == 200 and r2.status == 200 and r3.status == 403, (r.status, r2.status, r3.status))
        hook = await post(c, "/webhook/whatsapp/waha", {**json_type, "Origin": "https://waha.example.com"})
        check("an inbound webhook (it proves its sender itself) is not checked", hook == 200, hook)
        got = await c.get("/api/connector/state-nothing", headers={**COOKIE, "Origin": "https://other.example.com",
                                                                   "Sec-Fetch-Site": "cross-site"})
        check("a GET is never refused for its origin (it changes nothing; reading it cross-origin needs CORS)",
              got.status == 404, got.status)

        # --- JSON routes read only JSON ------------------------------------------------------------------------
        seen = {kind: await post(c, "/api/connector/held/h1", {"Authorization": f"Bearer {TOKEN}",
                                                               "Content-Type": kind})
                for kind in ("text/plain", "application/x-www-form-urlencoded", "multipart/form-data; boundary=x")}
        seen["no type"] = (await c.post("/api/connector/held/h1", headers={"Authorization": f"Bearer {TOKEN}"},
                                        data=BODY, skip_auto_headers=("Content-Type",))).status
        plus = await post(c, "/api/connector/held/h1", {"Authorization": f"Bearer {TOKEN}",
                                                        "Content-Type": "application/merge-patch+json"})
        charset = await post(c, "/api/connector/held/h1", {"Authorization": f"Bearer {TOKEN}",
                                                           "Content-Type": "application/json; charset=utf-8"})
        check("a JSON route reads a body only when it says it is JSON: text/plain, a form, multipart or no type is "
              "the route's bad-JSON answer (400); application/json (with a charset) and +json are read",
              set(seen.values()) == {400} and plus == 200 and charset == 200, (seen, plus, charset))

        # --- WebSockets ----------------------------------------------------------------------------------------
        async def socket(headers: Dict[str, str]) -> Optional[str]:
            try:
                async with c.ws_connect("/api/assistant/realtime", headers=headers) as sock:
                    msg = await sock.receive()
                    return str(msg.data)
            except aiohttp.WSServerHandshakeError as e:
                return f"refused {e.status}"
        own = await socket({**COOKIE, "Origin": mine, "Sec-Fetch-Site": "same-origin"})
        hijack = await socket({**COOKIE, "Origin": "https://other.example.com"})
        same_site = await socket({**COOKIE, "Origin": "https://other.example.com", "Sec-Fetch-Site": "same-site"})
        app_ws = await socket({"Authorization": f"Bearer {TOKEN}"})
        check("a WebSocket from Dana's own page opens; another origin's page cannot open one with the cookie "
              "(cross-site WebSocket hijacking); the app's Bearer one opens",
              own == f"hello {ROBIN.id}" and hijack == "refused 403" and same_site == "refused 403"
              and app_ws == f"hello {ROBIN.id}", (own, hijack, same_site, app_ws))

        # --- Login CSRF ----------------------------------------------------------------------------------------
        r = await c.post("/login", data={"token": TOKEN, "next": "/"}, allow_redirects=False,
                         headers={"Origin": "https://other.example.com", "Sec-Fetch-Site": "cross-site"})
        check("login CSRF: another site's page cannot sign the browser in (to anyone's account): 403, no cookie",
              r.status == 403 and "Set-Cookie" not in r.headers, (r.status, dict(r.headers)))
        r = await c.post("/login", data={"token": TOKEN, "next": "/"}, allow_redirects=False,
                         headers={"Origin": "null", "Sec-Fetch-Site": "none"})
        check("…the kiosk's and the TV's WebView signing in (postUrl: Sec-Fetch-Site none) still gets its cookie",
              r.status == 302 and SESSION_COOKIE in r.headers.get("Set-Cookie", ""), r.status)
        r = await c.post("/login", data={"token": TOKEN, "next": "/"}, allow_redirects=False,
                         headers={"Origin": mine, "Sec-Fetch-Site": "same-origin"})
        check("…and the login page's own form", r.status == 302, r.status)

        # --- The tablet's and the TV's WebView (third review, finding 7(a)) -----------------------------------
        # Measured on an Android emulator (WebView 113): postUrl to http://10.0.2.2:PORT/login (not a potentially
        # trustworthy origin) sends Origin: null and no Sec-Fetch-* at all; to http://localhost:PORT it sends
        # Origin: null and Sec-Fetch-Site: none. The first was refused: no wall tablet or TV signed in on a LAN.
        tablet_token, _ = devices.create(ROBIN, "tablet", "Hall tablet")
        tv_token, _ = devices.create(ROBIN, "tv", "Living room TV")
        phone_token, _ = devices.create(ROBIN, "phone", "Robin's phone")
        plain_http = {"Origin": "null", "X-Requested-With": "io.github.ronganam.dana.kiosk"}

        async def legacy(token: str, headers: Dict[str, str]) -> Any:
            return await c.post("/login", data={"token": token, "next": "/dashboard"}, allow_redirects=False,
                                headers=headers)
        r_tab, r_tv = await legacy(tablet_token, plain_http), await legacy(tv_token, plain_http)
        check("an installed tablet's or TV's postUrl on plain HTTP (Origin null, no fetch metadata) with its own "
              "token: signed in", r_tab.status == r_tv.status == 302 and SESSION_COOKIE in r_tab.headers.get(
                  "Set-Cookie", "") and r_tv.headers.get("Location") == "/dashboard", (r_tab.status, r_tv.status))
        refused = {"a phone's token": (await legacy(phone_token, plain_http)).status,
                   "a browser's token (TOKEN)": (await legacy(TOKEN, plain_http)).status,
                   "over HTTPS (behind a proxy)": (await legacy(tablet_token, {**plain_http,
                                                                                "X-Forwarded-Proto": "https"})).status,
                   "with Sec-Fetch-Site cross-site": (await legacy(tablet_token, {**plain_http,
                                                                                  "Sec-Fetch-Site": "cross-site"})).status}
        code = devices.start_pairing(ROBIN, "browser", by=ROBIN).code
        wrong = await legacy("not-a-token", plain_http)
        paired = await legacy(code, plain_http)
        check("…the same shape with anything else (another kind's token, HTTPS, cross-site fetch "
              "metadata) is refused as another origin's: login CSRF from a sandboxed frame needs a tablet's or TV's "
              "own token of this server", set(refused.values()) == {403}, refused)
        check("…and a token that opens nothing, or a pairing code (never redeemed there), gets the usual "
              "/login?error=1 without a cookie (the app reads it as unpaired)",
              all(x.status == 302 and "error=1" in x.headers.get("Location", "") and "Set-Cookie" not in x.headers
                  for x in (wrong, paired)), (wrong.status, paired.status))
        r = await c.get("/login/device?next=%2Fdashboard%3Fzoom%3D98", allow_redirects=False,
                        headers={"Authorization": f"Bearer {tablet_token}", **plain_http})
        bad = await c.get("/login/device?next=/dashboard", allow_redirects=False,
                          headers={"Authorization": "Bearer nope"})
        none = await c.get("/login/device?next=https://other.example.com/", allow_redirects=False)
        evil_next = await c.get("/login/device?next=//other.example.com/", allow_redirects=False,
                                headers={"Authorization": f"Bearer {tablet_token}"})
        check("GET /login/device with the token as a Bearer header (the new apps' WebView): the cookie, then the "
              "page; a wrong or missing token: /login?error=1; never a redirect off the server; never cached",
              r.status == 302 and r.headers.get("Location") == "/dashboard?zoom=98"
              and SESSION_COOKIE in r.headers.get("Set-Cookie", "") and r.headers.get("Cache-Control") == "no-store"
              and bad.status == none.status == 302 and "error=1" in bad.headers.get("Location", "")
              and "Set-Cookie" not in bad.headers and evil_next.headers.get("Location") == "/",
              (r.status, dict(r.headers), bad.status, none.status, evil_next.headers.get("Location")))

        # --- Where a sign-in sends the browser on (the fourth review, finding 2) ------------------------------
        # _safe_next checked the string before yarl dropped a tab, CR or LF: next=/<TAB>/evil.example left as
        # Location: //evil.example. Every target a caller gives now passes same_origin.local_path, the one rule.
        offsite = ["%2F%09%2Fevil.example", "/%09/evil.example", "%2F%0A%2Fevil.example", "%2F%0D%2Fevil.example",
                   "%2F%09%09%2Fevil.example", "%2F%20%2Fevil.example", "%2F%00%2Fevil.example", "/%5Cevil.example",
                   "%2F%5C%2Fevil.example", "%5C%5Cevil.example", "//evil.example", "%2F%2Fevil.example",
                   "///evil.example", "https://evil.example/", "HtTpS://evil.example/", "javascript:alert(1)",
                   "JaVaScRiPt:alert(1)", "//robin@evil.example", "evil.example", "%2F%0B%2Fevil.example",
                   "%2F%0C%2Fevil.example", "%2F%7F%2Fevil.example", "%2F%C2%A0%2Fevil.example",
                   "%2F%E2%80%8B%2Fevil.example", "%2F%E2%80%A8%2Fevil.example", "/..//evil.example",
                   "/%2e%2e//evil.example", "/./%2Fevil.example", "/a/" + "b" * 3000]
        kept = {"/dashboard": "/dashboard", "%2Fdashboard%3Fzoom%3D98": "/dashboard?zoom=98",
                "%2F%252F%2Fevil.example": "/%2F/evil.example", "/%E3%80%82evil.example": "/%E3%80%82evil.example",
                "/%EF%BC%8F%EF%BC%8Fevil.example": "/%EF%BC%8F%EF%BC%8Fevil.example",
                "/chat/abc%3Ax": "/chat/abc:x", "/x%3Fnext%3D%2F%2Fevil.example": "/x?next=//evil.example", "/%2F/evil.example": "/"}
        bearer = {"Authorization": f"Bearer {tablet_token}"}
        went = {}
        for target in offsite + list(kept):
            r = await c.get(f"/login/device?next={target}", allow_redirects=False, headers=bearer)
            went[target] = (r.status, r.headers.get("Location"))
        wrong = {t: w for t, w in went.items() if w != (302, "/" if t in offsite else kept[t])}
        check("/login/device: every next that could leave the server (a tab, CR, LF, NUL, DEL, Unicode spaces, "
              "backslashes, //, schemes in any case, user info, dot segments, too long) sends the browser to /; "
              "a path on the server, percent-encoded slashes and Unicode dots and slashes included, is kept",
              not wrong, wrong)
        form = {}
        for target in ("/\t/evil.example", "/\n/evil.example", "/\r/evil.example", "/\\evil.example",
                       "/\u3000/evil.example", "/dashboard"):
            r = await c.post("/login", data={"token": TOKEN, "next": target}, allow_redirects=False,
                             headers={"Origin": mine, "Sec-Fetch-Site": "same-origin"})
            form[target] = (r.status, r.headers.get("Location"))
        check("…and POST /login's form the same (the reviewer's next=\"/<TAB>/evil.example\")",
              form == {**{t: (302, "/") for t in form if t != "/dashboard"}, "/dashboard": (302, "/dashboard")},
              form)
        table = {"/": "/", "/money": "/money", "/jobs/12?tab=log#x": "/jobs/12?tab=log#x", "": None, "money": None,
                 "/\t/x": None, "/a\\b": None, "//x": None, "/x/../y": None, "/x/%2E/y": None, "/x\u00a0": None,
                 "/x\u200b": None, "/x\ufeff": None, "/שלום": "/שלום", None: None, 7: None, "/" + "a" * 2048: None}
        got = {repr(k): same_origin.local_path(k) for k in table}
        check("same_origin.local_path: the table of paths kept and refused",
              got == {repr(k): v for k, v in table.items()}, got)

        # --- Local development's credential-less admin and DNS rebinding (third review, finding 1) ------------
        # A page at http://evil.example:PORT whose name now resolves to 127.0.0.1: same-origin with itself, so
        # Origin equals Host and a GET's answer is readable by the page.
        evil = {"Host": f"evil.example:{c.port}", "Origin": f"http://evil.example:{c.port}",
                "Sec-Fetch-Site": "same-origin", **json_type}
        DONE.clear()
        with mock.patch.dict(os.environ, {"DANA_INSECURE_DEV": "1"}):
            rebound = {"POST": await post(c, "/api/connector/held/h1", evil),
                       "GET": (await c.get("/api/whoami", headers={"Host": f"evil.example:{c.port}"})).status,
                       "a webhook": await post(c, "/webhook/whatsapp/waha", evil),
                       "no Host": auth.dev_host_refused(make_mocked_request("GET", "/api/whoami")).status}
            body = await (await c.get("/api/whoami", headers={"Host": f"evil.example:{c.port}"})).json()
            local = {h: await (await c.get("/api/whoami", headers={"Host": h})).json()
                     for h in (f"localhost:{c.port}", f"127.0.0.1:{c.port}", f"[::1]:{c.port}", "LOCALHOST")}
            emulator_before = (await c.get("/api/whoami", headers={"Host": f"10.0.2.2:{c.port}"})).status
            with mock.patch.dict(os.environ, {"DANA_DEV_HOSTS": "10.0.2.2"}):
                emulator = await (await c.get("/api/whoami", headers={"Host": f"10.0.2.2:{c.port}"})).json()
                still = (await c.get("/api/whoami", headers={"Host": f"evil.example:{c.port}"})).status
            with mock.patch.dict(os.environ, {"DANA_DEV_HOSTS": "dev.example.com"}):
                try:
                    auth.dev_hosts()
                    named = "taken"
                except ValueError as e:
                    named = str(e)
            try:
                await server.start_webhook_listener(port=0, host="0.0.0.0")
                wide = "listened"
            except RuntimeError as e:
                wide = str(e)
        check("DANA_INSECURE_DEV: a request named for another host (DNS rebinding), any method, a webhook, or with "
              "no Host is refused (421) before anything runs: the page neither acts as the admin nor reads",
              set(rebound.values()) == {421} and not DONE and "user" not in body, (rebound, body, DONE))
        check("…localhost, 127.0.0.1 and [::1] (any port, any case) are still the credential-less admin",
              all(v == {"user": ROBIN.id} for v in local.values()), local)
        check("…the emulator's 10.0.2.2 only when DANA_DEV_HOSTS names it, and DANA_DEV_HOSTS takes addresses only "
              "(a name could be rebound)", emulator_before == 421 and emulator == {"user": ROBIN.id} and still == 421
              and "is not an IP address" in named, (emulator_before, emulator, still, named))
        check("…and the server refuses to listen beyond loopback in that mode", "127.0.0.1 only" in wide, wide)
        outside_dev = (await c.get("/api/whoami", headers={**COOKIE, "Host": f"dana.example.com:{c.port}"})).status
        check("…outside local development, Host is not restricted (a cookie or a token decides)", outside_dev == 200,
              outside_dev)

    # --- The origin as the server sees it -----------------------------------------------------------------
    def own(headers: Dict[str, str], origin: str, secure: bool = False) -> bool:
        req = make_mocked_request("POST", "/x", headers=headers,
                                  sslcontext=ssl.create_default_context() if secure else None)
        return same_origin.own_origin(req, origin)
    check("the origin compared: host and port (the default port left out on both sides), the scheme only on a TLS "
          "socket; IPv6 hosts; never a path, a user or garbage",
          own({"Host": "dana.example.com"}, "https://dana.example.com")
          and own({"Host": "dana.example.com:8443"}, "https://dana.example.com:8443")
          and not own({"Host": "dana.example.com:8443"}, "https://dana.example.com")
          and own({"Host": "DANA.example.com"}, "https://dana.EXAMPLE.com")
          and own({"Host": "[::1]:8080"}, "http://[::1]:8080")
          and not own({"Host": "dana.example.com"}, "http://dana.example.com", secure=True)
          and own({"Host": "dana.example.com"}, "https://dana.example.com", secure=True)
          and not own({"Host": "dana.example.com"}, "https://dana.example.com/x")
          and not own({"Host": "dana.example.com"}, "https://user@dana.example.com")
          and not own({"Host": "dana.example.com"}, "garbage")
          and not own({"Host": "dana.example.com"}, "https://dana.example.com.other.example.com")
          and not own({}, "https://dana.example.com"))


asyncio.run(main())
if failures:
    raise SystemExit(f"{failures} same-origin check(s) failed")
print("\nAll same-origin checks passed")
