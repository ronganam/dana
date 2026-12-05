"""Checks for the web-server auth middleware (core/auth.py) and the app publish token's rules (core/app_updates.py).
Run: bin/test test_auth"""

import asyncio
import os

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("auth_test")
os.environ["API_TOKEN"] = "s3cret-token"

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from yarl import URL

from core import app_updates, db, users
from core.auth import SESSION_COOKIE, setup_auth

db.migrate()
users.bootstrap()
import addons  # noqa: E402,F401  (the official addons: their declared webhooks are inbound)

failures = 0


def check(name: str, cond: bool) -> None:
    global failures
    print(f"[{'PASS' if cond else 'FAIL'}] {name}")
    failures += 0 if cond else 1


async def ok(request: web.Request) -> web.Response:
    return web.json_response({"ok": True})


async def main() -> None:
    app = web.Application()
    setup_auth(app)
    for path in ("/", "/dashboard", "/api/tasks", "/api/health", "/api/app/version", "/webhook", "/media/x.mp4"):
        app.router.add_get(path, ok)
    app.router.add_post("/webhook", ok)
    app.router.add_post("/webhook/whatsapp/waha", ok)
    app.router.add_post("/webhook/whatsapp/other", ok)

    async with TestClient(TestServer(app)) as client:
        r = await client.get("/api/tasks")
        check("API without credentials -> 401", r.status == 401)

        r = await client.get("/dashboard?zoom=220&a=b", allow_redirects=False)
        location = URL(r.headers.get("Location", ""))
        check("page without credentials -> login redirect keeps target",
              r.status == 302 and location.path == "/login" and location.query.get("next") == "/dashboard?zoom=220&a=b")

        r = await client.get("/media/x.mp4", allow_redirects=False)
        check("media without credentials -> 401", r.status == 401)

        r = await client.get("/api/tasks", headers={"Authorization": "Bearer wrong"})
        check("wrong bearer -> 401", r.status == 401)

        r = await client.get("/api/tasks", headers={"Authorization": "Bearer s3cret-token"})
        check("correct bearer -> 200", r.status == 200)

        for path in ("/api/health", "/api/app/version"):
            r = await client.get(path)
            check(f"public {path} -> 200", r.status == 200)

        r = await client.get("/api/tasks", headers={"Host": "dana.dana"})
        check("an in-cluster Service host without credentials on an API path -> 401", r.status == 401)

        r = await client.post("/webhook", headers={"Host": "dana.dana"})
        check("an in-cluster Service host on /webhook (the old HA path, not inbound any more) -> 401", r.status == 401)

        r = await client.post("/webhook/whatsapp/waha", headers={"Host": "dana.dana.svc.cluster.local:80"})
        check("a declared webhook (/webhook/whatsapp/waha) without credentials reaches its route, which verifies "
              "the sender", r.status == 200)
        r = await client.post("/webhook/whatsapp/other")
        check("an undeclared /webhook/ path without credentials -> 401", r.status == 401)
        r = await client.post("/webhook/waha")
        check("the old /webhook/waha is not inbound any more -> 401", r.status == 401)

        r = await client.post("/webhook", headers={"Host": "dana.example.com"})
        check("webhook via public host without token -> 401", r.status == 401)

        r = await client.post("/login", data={"token": "nope", "next": "/dashboard"}, allow_redirects=False)
        check("bad login -> back to login with error",
              r.status == 302 and r.headers["Location"].startswith("/login?error=1"))

        r = await client.post("/login", data={"token": "s3cret-token", "next": "//evil.example"}, allow_redirects=False)
        check("open redirect blocked", r.status == 302 and r.headers["Location"] == "/")

        r = await client.post("/login", data={"token": "s3cret-token", "next": "/dashboard"}, allow_redirects=False)
        cookie = r.cookies.get(SESSION_COOKIE)
        check("good login -> redirect + HttpOnly session cookie named dana_session",
              r.status == 302 and r.headers["Location"] == "/dashboard" and SESSION_COOKIE == "dana_session"
              and "dana_session=" in r.headers.get("Set-Cookie", "")
              and cookie is not None and cookie["httponly"] and cookie.value != "s3cret-token")

        r = await client.get("/api/tasks")  # client keeps the cookie
        check("session cookie authenticates API calls", r.status == 200)


def test_publish_token() -> None:
    check("publish token: unset -> publishing disabled", app_updates.publish_token_problem("") is not None)
    check("publish token: the example placeholder is refused",
          app_updates.publish_token_problem("choose_a_random_publish_token") is not None)
    check(f"publish token: shorter than {app_updates.PUBLISH_TOKEN_MIN_LENGTH} characters is refused",
          "24" in (app_updates.publish_token_problem("a" * 23) or ""))
    check("publish token: a long random value is accepted", app_updates.publish_token_problem("ab12" * 8) is None)


asyncio.run(main())
test_publish_token()
if failures:
    raise SystemExit(f"{failures} auth check(s) failed")
print("\nAll auth checks passed")
