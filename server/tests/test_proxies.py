"""The proxy in front of the main listener (core/proxies.py): whose X-Forwarded-For and X-Forwarded-Proto are believed, who is asking for the counts of wrong codes, and whether the browser used HTTPS (the cookie's Secure flag, the same-origin scheme check, the older tablet's sign-in exception).

Run: bin/test test_proxies

The fourth review of the connector's door (finding 4): ``ratelimit.client_key`` believed the last
``X-Forwarded-For`` entry from anyone, so a client reaching Dana directly picked its own name for each
wrong pairing code (only the overall limit held), while behind the nginx example (no ``X-Forwarded-For``)
every browser was ``127.0.0.1``: ten wrong codes from anyone stopped code sign-in for all. And
``X-Forwarded-Proto`` was read two ways (finding 5): a chained ``https, http`` counted as plain HTTP.
"""

import asyncio
import logging
import os
import ssl
from typing import Any, Dict, Optional
from unittest import mock

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("proxies_test")

from aiohttp import web  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer, make_mocked_request  # noqa: E402

from core import access, db, devices, proxies, ratelimit, users  # noqa: E402
from core.auth import SESSION_COOKIE, setup_auth  # noqa: E402

db.migrate()
users.bootstrap()
from core import devices_api  # noqa: E402

ROBIN = users.first_admin() or users.create("Robin", access.ADMIN)
TOKEN = users.issue_token(ROBIN.id, "phone")[0]
failures = 0


def check(name: str, cond: Any, detail: Any = "") -> None:
    global failures
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))
    failures += 0 if cond else 1


def req(peer: str, headers: Optional[Dict[str, str]] = None, tls: bool = False) -> web.BaseRequest:
    transport = mock.Mock()
    transport.get_extra_info = lambda name, default=None: {
        "peername": (peer, 40000), "sslcontext": ssl.create_default_context() if tls else None}.get(name, default)
    return make_mocked_request("GET", "/x", headers=headers or {}, transport=transport,
                               sslcontext=ssl.create_default_context() if tls else None)


def with_env(**values: Optional[str]) -> Any:
    clean = {k: v for k, v in values.items() if v is not None}
    patch = mock.patch.dict(os.environ, clean)
    patch.start()
    for k, v in values.items():
        if v is None:
            os.environ.pop(k, None)
    return patch


def test_client() -> None:
    xff = {"X-Forwarded-For": "198.51.100.7"}
    table = [
        ("a public peer's header is not believed", "203.0.113.9", xff, None, "203.0.113.9"),
        ("a peer on loopback (a proxy on this machine)", "127.0.0.1", xff, None, "198.51.100.7"),
        ("a peer in Compose's network", "172.18.0.4", xff, None, "198.51.100.7"),
        ("a peer in a cluster's pod range", "10.42.0.9", xff, None, "198.51.100.7"),
        ("an IPv4-mapped loopback peer", "::ffff:127.0.0.1", xff, None, "198.51.100.7"),
        ("a chain: the last entry, what the proxy saw (the left is anyone's to write)",
         "127.0.0.1", {"X-Forwarded-For": "6.6.6.6, 198.51.100.7"}, None, "198.51.100.7"),
        ("…even when the proxy saw a LAN client: its own forged entries further left are never read",
         "127.0.0.1", {"X-Forwarded-For": "6.6.6.6, 192.168.1.20"}, None, "192.168.1.20"),
        ("garbage in the header: the peer", "127.0.0.1", {"X-Forwarded-For": "not-an-address"}, None, "127.0.0.1"),
        ("an address with a port: the peer", "127.0.0.1", {"X-Forwarded-For": "198.51.100.7:443"}, None,
         "127.0.0.1"),
        ("no header: the peer", "127.0.0.1", {}, None, "127.0.0.1"),
        ("TRUSTED_PROXIES=none: no one's header", "127.0.0.1", xff, "none", "127.0.0.1"),
        ("TRUSTED_PROXIES names the proxy: only its header", "10.1.2.3", xff, "10.1.0.0/16", "198.51.100.7"),
        ("…and not loopback's then", "127.0.0.1", xff, "10.1.0.0/16", "127.0.0.1"),
        ("a public load balancer named on purpose", "203.0.113.9", xff, "203.0.113.9", "198.51.100.7"),
        ("a value that does not parse: no one's header", "127.0.0.1", xff, "10.1.0.0/16,nonsense", "127.0.0.1"),
    ]
    wrong = {}
    for name, peer, headers, trusted, want in table:
        patch = with_env(TRUSTED_PROXIES=trusted)
        try:
            got = ratelimit.client_key(req(peer, headers))
        finally:
            patch.stop()
        if got != want:
            wrong[name] = got
    check("ratelimit.client_key: X-Forwarded-For only from a trusted proxy (loopback and the private ranges unless "
          "TRUSTED_PROXIES says), its last entry", not wrong, wrong)


def test_https() -> None:
    # (what, peer, headers, TLS, PUBLIC_URL, https, plain_http): proxies.https's table, row by row.
    rows = [
        ("Caddy / Traefik / nginx / Envoy on loopback say https", "127.0.0.1",
         {"Host": "dana.example.com", "X-Forwarded-Proto": "https"}, False, "https://dana.example.com", True, False),
        ("…from Compose's network", "172.18.0.3", {"Host": "dana.example.com", "X-Forwarded-Proto": "https"}, False,
         "https://dana.example.com", True, False),
        ("…with no PUBLIC_URL", "10.0.0.7", {"Host": "dana.example.com", "X-Forwarded-Proto": "https"}, False, None,
         True, False),
        ("a tunnel client on loopback that sets no header, PUBLIC_URL https: HTTPS, no tablet exception",
         "127.0.0.1", {"Host": "dana.example.com"}, False, "https://dana.example.com", True, False),
        ("…over IPv6 loopback", "::1", {"Host": "dana.example.com"}, False, "https://dana.example.com", True, False),
        ("…with TRUSTED_PROXIES=none (the socket's loopback, not a header)", "127.0.0.1", {"Host": "dana.example.com"},
         False, "https://dana.example.com", True, False),
        ("a LAN browser, plain HTTP to Dana's port by the public name (split DNS)", "192.168.1.20",
         {"Host": "dana.example.com:8080"}, False, "https://dana.example.com", False, True),
        ("…by the public name on port 80, which a tunnel container also sends: not HTTPS, and in doubt no exception",
         "192.168.1.20", {"Host": "dana.example.com"}, False, "https://dana.example.com", False, False),
        ("…by its address", "192.168.1.20", {"Host": "192.168.1.5:8080"}, False, "https://dana.example.com", False,
         True),
        ("…by another name", "192.168.1.20", {"Host": "dana.lan:8080"}, False, "https://dana.example.com", False, True),
        ("…from loopback by another port", "127.0.0.1", {"Host": "dana.example.com:8080"}, False,
         "https://dana.example.com", False, True),
        ("…from a public address naming the public host (no proxy)", "203.0.113.9", {"Host": "dana.example.com"},
         False, "https://dana.example.com", False, False),
        ("…from a LAN browser that writes X-Forwarded-Proto itself (a trusted range by default) over :8080",
         "192.168.1.20", {"Host": "dana.example.com:8080", "X-Forwarded-Proto": "http"}, False,
         "https://dana.example.com", False, True),
        ("no PUBLIC_URL, no header: plain HTTP", "192.168.1.20", {"Host": "dana.example.com"}, False, None, False,
         True),
    ]
    wrong = {}
    for name, peer, headers, tls, public, want, plain in rows:
        patch = with_env(PUBLIC_URL=public, TRUSTED_PROXIES="none" if "TRUSTED_PROXIES=none" in name else None)
        try:
            got = (proxies.https(req(peer, headers, tls)), proxies.plain_http(req(peer, headers, tls)))
        finally:
            patch.stop()
        if got != (want, plain):
            wrong[name] = got
    check("release review 4: proxies.https's table: behind a proxy its X-Forwarded-Proto; a tunnel on loopback for "
          "PUBLIC_URL's host and port is HTTPS; a LAN browser straight to Dana's port is not, whatever name; the "
          "tablet exception (plain_http) only when certainly plain HTTP", not wrong, wrong)
    table = [
        ("this socket's TLS", "203.0.113.9", {}, True, None, True),
        ("a trusted proxy's https", "127.0.0.1", {"X-Forwarded-Proto": "https"}, False, None, True),
        ("…in any case, with spaces", "127.0.0.1", {"X-Forwarded-Proto": " HTTPS "}, False, None, True),
        ("…a chain: its first value is the browser's hop", "127.0.0.1", {"X-Forwarded-Proto": "https, http"}, False,
         None, True),
        ("…a chain whose first hop is http", "127.0.0.1", {"X-Forwarded-Proto": "http, https"}, False, None, False),
        ("…http", "127.0.0.1", {"X-Forwarded-Proto": "http"}, False, None, False),
        ("an untrusted peer's https is not believed", "203.0.113.9", {"X-Forwarded-Proto": "https"}, False, None,
         False),
        ("no header, no PUBLIC_URL: plain HTTP", "127.0.0.1", {"Host": "dana.example.com"}, False, None, False),
        ("PUBLIC_URL https, the request addressed its host from loopback (a tunnel that does not say)", "127.0.0.1",
         {"Host": "dana.example.com"}, False, "https://dana.example.com", True),
        ("…the same host with a port, in another case", "127.0.0.1", {"Host": "DANA.example.com:443"}, False,
         "https://dana.example.com", True),
        ("…a LAN address over plain HTTP is not that host", "192.168.1.20", {"Host": "192.168.1.5:8080"}, False,
         "https://dana.example.com", False),
        ("…a trusted proxy's http wins over PUBLIC_URL", "127.0.0.1",
         {"Host": "dana.example.com", "X-Forwarded-Proto": "http"}, False, "https://dana.example.com", False),
        ("PUBLIC_URL http", "127.0.0.1", {"Host": "dana.example.com"}, False, "http://dana.example.com", False),
    ]
    wrong = {}
    for name, peer, headers, tls, public, want in table:
        patch = with_env(PUBLIC_URL=public, TRUSTED_PROXIES=None)
        try:
            got = proxies.https(req(peer, headers, tls))
        finally:
            patch.stop()
        if got != want:
            wrong[name] = got
    check("proxies.https: the socket's TLS, else a trusted proxy's X-Forwarded-Proto (its first value), else "
          "PUBLIC_URL's scheme for its own host", not wrong, wrong)


async def test_app() -> None:
    app = web.Application()
    setup_auth(app)
    devices_api.setup(app)
    app.router.add_get("/api/whoami", lambda r: web.json_response({"user": r["user"].id}))
    tablet, _ = devices.create(ROBIN, "tablet", "Hall tablet")
    async with TestClient(TestServer(app)) as c:
        # A client reaching Dana directly (TRUSTED_PROXIES=none here, as loopback is the test's own peer) names
        # itself anew in X-Forwarded-For for each wrong code: before, each was a new client and never limited.
        ratelimit.PAIRING_FAILURES.clear()
        patch = with_env(TRUSTED_PROXIES="none")
        statuses = []
        try:
            for i in range(11):
                r = await c.post("/api/pair", json={"code": "ABCD-EFGH", "kind": "phone"},
                                 headers={"X-Forwarded-For": f"198.51.100.{i + 1}"})
                statuses.append(r.status)
        finally:
            patch.stop()
        check("wrong pairing codes from a client reaching Dana directly: limited by its own address whatever "
              "X-Forwarded-For it sends (10, then 429)", statuses[:10].count(429) == 0 and statuses[10] == 429,
              statuses)
        ratelimit.PAIRING_FAILURES.clear()
        statuses = []
        for i in range(11):
            r = await c.post("/api/pair", json={"code": "ABCD-EFGH", "kind": "phone"},
                             headers={"X-Forwarded-For": "198.51.100.200" if i < 10 else "198.51.100.201"})
            statuses.append(r.status)
        check("…behind a proxy that sets X-Forwarded-For (a trusted peer), each browser is counted on its own: "
              "another browser's code is still taken after ten wrong ones", statuses[9] != 429
              and statuses[10] != 429 and 429 not in statuses[:10], statuses)
        ratelimit.PAIRING_FAILURES.clear()

        async def login(headers: Dict[str, str], token: str = TOKEN) -> Any:
            c.session.cookie_jar.clear()
            return await c.post("/login", data={"token": token, "next": "/"}, allow_redirects=False,
                                headers=headers)
        mine = f"http://127.0.0.1:{c.port}"
        chained = await login({"Origin": mine, "Sec-Fetch-Site": "same-origin", "X-Forwarded-Proto": "https, http"})
        plain = await login({"Origin": mine, "Sec-Fetch-Site": "same-origin"})
        check("the session cookie is Secure when the browser used HTTPS (a chained X-Forwarded-Proto 'https, http' "
              "included), not on plain HTTP",
              "secure" in chained.headers.get("Set-Cookie", "").lower()
              and "secure" not in plain.headers.get("Set-Cookie", "").lower(),
              (chained.headers.get("Set-Cookie"), plain.headers.get("Set-Cookie")))
        old_app = {"Origin": "null", "X-Requested-With": "io.github.ronganam.dana.kiosk"}
        on_http = await login(old_app, tablet)
        on_https = await login({**old_app, "X-Forwarded-Proto": "https, http"}, tablet)
        check("the older tablet's sign-in exception (Origin null, no fetch metadata) holds on plain HTTP only: a "
              "chained 'https, http' is HTTPS, where the WebView sends Sec-Fetch-Site",
              on_http.status == 302 and on_https.status == 403,
              (on_http.status, on_https.status))
        foreign = await c.post("/login", data={"token": TOKEN, "next": "/"}, allow_redirects=False,
                               headers={"Origin": mine, "X-Forwarded-Proto": "https"})
        own = await c.post("/login", data={"token": TOKEN, "next": "/"}, allow_redirects=False,
                           headers={"Origin": f"https://127.0.0.1:{c.port}", "X-Forwarded-Proto": "https"})
        check("the same-origin scheme check: behind a trusted proxy that says https, an http Origin of the same host "
              "is another origin's (403), the https one passes",
              foreign.status == 403 and own.status == 302, (foreign.status, own.status))


async def main() -> None:
    test_client()
    test_https()
    await test_app()


asyncio.run(main())
if failures:
    raise SystemExit(f"{failures} proxy check(s) failed")
print("\nAll proxy checks passed")
