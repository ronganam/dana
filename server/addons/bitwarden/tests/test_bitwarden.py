"""The Bitwarden add-on (docs/bitwarden.md) against a fake server that answers with a vault Bitwarden's own
client made (``fixtures/vault.json``: a made-up account): signing in once with the master password, which is
not kept; which logins a page gets; passwords, codes and passkeys; two-step login; a refused API key.

Run: bin/test test_bitwarden
"""

import asyncio
import base64
import copy
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("bitwarden_test")
from cryptography.fernet import Fernet
os.environ["CREDENTIALS_KEY"] = Fernet.generate_key().decode()
sys.path.insert(0, str(testenv.SERVER))

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from core import db, users
db.migrate()
users.bootstrap()
from addons import bootstrap as addons_bootstrap
addons_bootstrap.bootstrap()

from core import addons_api
from core.auth import setup_auth
from core.addons import InvalidValue, LoginError, registry, store
from core.db import get_db_connection
from addons.bitwarden import client, crypto, sites

results: List[Tuple[str, bool]] = []


def check(name: str, condition: Any, detail: Any = "") -> None:
    results.append((name, bool(condition)))
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f" — {detail}" if detail and not condition else ""))


SAVED: Dict[str, Any] = json.loads((Path(__file__).parent / "fixtures" / "vault.json").read_text(encoding="utf-8"))
MASTER = SAVED["master_password"]
ROBIN = users.first_admin() or users.create("Robin", access="admin")
store.is_connected(ROBIN, "browser") or store.connect(ROBIN, "browser")


class FakeServer:
    """A Bitwarden server with the saved account."""

    def __init__(self) -> None:
        self.sync = copy.deepcopy(SAVED["sync"])
        self.seen: List[str] = []
        self.synced = 0
        self.two_step = ""
        self.key_works = True

    async def prelogin(self, request: web.Request) -> web.Response:
        return web.json_response(SAVED["prelogin"])

    async def token(self, request: web.Request) -> web.Response:
        form = dict(await request.post())
        self.seen.append(json.dumps(form))
        if form["grant_type"] == "client_credentials":
            good = self.key_works and form["client_secret"] == "made-up-api-key" and form["client_id"] == f"user.{SAVED['sub']}"
            return web.json_response({"access_token": "t"} if good else {"error": "invalid_client"}, status=200 if good else 400)
        if form["password"] != SAVED["proof"] or form["username"] != SAVED["email"]:
            return web.json_response({"errorModel": {"message": "Username or password is incorrect."}}, status=400)
        if self.two_step and form.get("twoFactorToken") != self.two_step:
            if form.get("twoFactorToken"):
                return web.json_response({"errorModel": {"message": "Invalid TOTP code! Server time: x"}}, status=400)
            return web.json_response({"TwoFactorProviders2": {"0": None}, "error": "invalid_grant"}, status=400)
        body = base64.urlsafe_b64encode(json.dumps({"sub": SAVED["sub"]}).encode()).decode().rstrip("=")
        return web.json_response({"access_token": f"h.{body}.s", "Key": SAVED["key"]})

    async def api_key(self, request: web.Request) -> web.Response:
        good = (await request.json())["masterPasswordHash"] == SAVED["proof"]
        return web.json_response({"apiKey": "made-up-api-key"} if good else {}, status=200 if good else 400)

    async def vault(self, request: web.Request) -> web.Response:
        self.synced += 1
        return web.json_response(self.sync)

    def app(self) -> web.Application:
        app = web.Application()
        app.router.add_post("/identity/accounts/prelogin", self.prelogin)
        app.router.add_post("/identity/connect/token", self.token)
        app.router.add_post("/api/accounts/api-key", self.api_key)
        app.router.add_get("/api/sync", self.vault)
        return app


async def refused(work: Any) -> str:
    try:
        await work
    except InvalidValue as e:
        return f"{e.field}: {e}"
    except LoginError as e:
        return str(e)
    return ""


def test_crypto() -> None:
    codes = [crypto.one_time_code("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", t) for t in (59, 1111111109, 20000000000)]
    check("one-time codes: the RFC 6238 vectors", codes == ["287082", "081804", "353130"], codes)
    long = base64.b32encode(b"1234567890" * 6 + b"1234").decode().rstrip("=")
    uri = f"otpauth://totp/x?secret={long}&digits=8&algorithm=SHA512"
    check("one-time codes: an otpauth address with 8 digits and SHA-512", crypto.one_time_code(uri, 59) == "90693936")
    master = crypto.master_key(MASTER, " Robin@Example.com ", {"kind": 0, "rounds": SAVED["prelogin"]["kdfIterations"]})
    check("the master password proves itself as Bitwarden's own client does",
          crypto.password_hash(master, MASTER) == SAVED["proof"])
    weak = []
    for kdf in ({"kind": 0, "rounds": 1}, {"kind": 1, "rounds": 1, "memory": 64, "lanes": 4},
                {"kind": 1, "rounds": 3, "memory": 100_000, "lanes": 4}, {"kind": 7, "rounds": 600_000}):
        try:
            crypto.master_key("x", "y", kdf)
        except crypto.CryptoError:
            weak.append(kdf["kind"])
    check("a server cannot ask for a weak, endless or unknown key derivation", weak == [0, 1, 1, 7], weak)
    key = crypto.Key.of(crypto.decrypt(SAVED["key"], crypto.stretch(master)))
    head, _, mac = SAVED["sync"]["ciphers"][0]["name"].rpartition("|")
    try:
        crypto.text(f"{head}|{base64.b64encode(bytes(32)).decode()}", key)
        opened = True
    except crypto.CryptoError:
        opened = False
    check("a changed item does not open", not opened)


def test_sites() -> None:
    """(saved address, how it matches, the page, does it fit)"""
    cases = [("https://accounts.google.com", None, "https://accounts.google.com", True),
             ("https://google.com", None, "https://accounts.google.com", True),
             ("google.com", 0, "https://accounts.google.com", True),
             ("https://google.com", None, "https://google.com.evil.example", False),
             ("https://google.com", None, "https://notgoogle.com", False),
             ("https://robin.github.io", None, "https://gal.github.io", False),
             ("https://shop.co.uk", None, "https://other.co.uk", False),
             ("https://first.example", None, "https://second.example", True),
             ("https://app.example.org", 1, "https://www.example.org", False),
             ("https://app.example.org", 1, "https://app.example.org", True),
             ("https://bank.example", 5, "https://bank.example", False),
             ("androidapp://com.bank", None, "https://com.bank", False)]
    wrong = [c for c in cases if sites.matches(c[0], c[1], c[2], [frozenset({"first.example", "second.example"})]) != c[3]]
    check("which pages a saved address fits", not wrong, wrong)


async def test_vault() -> None:
    fake = FakeServer()
    server = TestServer(fake.app())
    await server.start_server()
    base = str(server.make_url("")).rstrip("/")

    async def sign_in(**values: str) -> Dict[str, Any]:
        given = {"url": base, "email": "Robin@example.com", "password": MASTER, **values}
        return await store.signed_in(ROBIN, "bitwarden", given)

    said = await refused(sign_in(password="wrong"))
    check("a wrong master password is said on its field", said.startswith("password: Username or password"), said)
    fake.two_step = "123456"
    said = [await refused(sign_in()), await refused(sign_in(code="000000"))]
    check("two-step login: asks for the code, and says when it was wrong", said[0].startswith("code: This account has")
          and said[1].startswith("code: Bitwarden refused"), said)
    kept = {k: v for k, v in (await sign_in(code="123 456")).items() if v}
    store.connect(ROBIN, "bitwarden", credentials=kept)
    with get_db_connection() as conn:
        rows = "\n".join(conn.iterdump())
    check("the master password goes nowhere: not to the server, not kept, not in the database",
          MASTER not in json.dumps(kept) and "123456" not in json.dumps(kept) and MASTER not in "".join(fake.seen)
          and MASTER not in rows and "made-up-api-key" not in rows and set(kept) == {"url", "email", "password"}, kept)

    app = web.Application()
    setup_auth(app)
    addons_api.setup(app)
    async with TestClient(TestServer(app)) as page:
        head = {"Authorization": f"Bearer {users.issue_token(ROBIN.id, 'test')[0]}"}
        bad = await page.put("/api/addons/bitwarden", headers=head, json={"credentials": {"password": "wrong"}})
        good = await page.put("/api/addons/bitwarden", headers=head, json={"credentials": {"password": MASTER, "code": "123456"}})
        body = [await bad.text(), await good.text()]
    check("the Addons page: a refused password is said under its field, a good one replaces the key, neither comes back",
          bad.status == 400 and '"password"' in body[0] and good.status == 200 and MASTER not in body[1]
          and "made-up-api-key" not in body[1], (bad.status, good.status, body[0][:300]))
    conn = store.require(ROBIN, "bitwarden")
    check("the connection check reads the vault", await client.check(conn) is None)
    logins = registry.provider("site_logins", ROBIN).func(ROBIN)
    google = await logins.find("https://accounts.google.com")
    check("a page gets the logins saved for it, by name and username", logins.label == "Bitwarden"
          and [(x.name, x.username, x.has_code, x.protected) for x in google] == [("Google", "robin@example.com", True, False)],
          google)
    one = google[0].id
    check("the username, the password and a code", await logins.secret(one, "username", "https://accounts.google.com") == "robin@example.com"
          and await logins.secret(one, "password", "https://accounts.google.com") == "pässword one"
          and len(await logins.secret(one, "code", "https://accounts.google.com")) == 6)
    said = await refused(logins.secret(one, "password", "https://evil.example"))
    check("a login for another site is refused, whatever the browser asks", "another site" in said, said)
    bank = await logins.find("https://bank.example")
    said = await refused(logins.secret(bank[0].id, "password", "https://bank.example"))
    check("a login that asks for the master password each time is named, never given",
          bank[0].protected and "master password" in said, said)
    shared = await logins.find("https://shared.example")
    check("a login shared through an organization, with a key of its own", shared
          and await logins.secret(shared[0].id, "password", "https://shared.example") == "shared pw", shared)
    app = await logins.find("https://app.example.org")
    passkey = await logins.passkey(app[0].id, "https://app.example.org")
    check("a passkey, as the browser takes it", app[0].has_passkey and passkey["rp_id"] == "app.example.org"
          and base64.b64decode(passkey["user_handle"]) == b"robin" and len(base64.b64decode(passkey["id"])) == 16, passkey)

    before = fake.synced
    await logins.find("https://accounts.google.com")
    known = fake.synced
    await logins.find("https://nowhere.example")
    check("the vault is kept for a few minutes; a page without a login looks once more", known == before
          and fake.synced == before + 1, (before, known, fake.synced))
    fake.sync["ciphers"][0]["name"] = "2.broken"
    client.forget(ROBIN)
    found = [bool(await logins.find(f"https://{h}")) for h in ("accounts.google.com", "bank.example", "app.example.org", "shared.example")]
    check("one unreadable item hides no other", found.count(True) == 3, found)

    fake.sync = {**copy.deepcopy(SAVED["sync"]), "profile": {"privateKey": SAVED["sync"]["ciphers"][0]["name"][:-4] + "AAA=",
                                                             "organizations": []}}
    said = await refused(client._vault(conn, fresh=True))
    check("a vault whose key was changed asks to connect again, not \"no login\"", "key was changed" in said, said)
    fake.key_works = False
    client.forget(ROBIN)
    said = await refused(logins.find("https://accounts.google.com"))
    check("a refused API key asks to connect again", "Connect Bitwarden again" in said, said)
    await server.close()
    said = await refused(client._vault(conn, fresh=True))
    check("a server that is away is a sentence, not a crash", bool(said) and "Traceback" not in said, said)
    store.disconnect(ROBIN, "bitwarden")
    check("turned off, the browser has no saved logins and nothing stays in memory",
          registry.provider("site_logins", ROBIN) is None and ROBIN.id not in client._vaults)


def main() -> int:
    test_crypto()
    test_sites()
    asyncio.run(test_vault())
    passed = sum(ok for _, ok in results)
    print(f"\n{passed}/{len(results)} passed")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
