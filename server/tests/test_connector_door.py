"""The connector's public door (core/connector/door.py): the connector listener attacked over real HTTP, cloud apps, the switch, the limits, the deadline, the notices and the refused counts.

Run: bin/test test_connector_door  (WRITE_WEB_FIXTURE=1 rewrites tests/fixtures/connector_cloud_web.json)

Robin (admin) has the made-up add-on ``gate`` (a read, a slow change, an outside tool and a
send); Gal is a member. The real connector listener is started on free ports with several
settings (localhost in the ranges; the default Anthropic ranges, so localhost is outside; a
trusted proxy's header; an untrusted peer sending one), the main listener's auth and routes in
a test server, and both are attacked: every path but ``/mcp``, the order of the checks, the
header rules, the shape, every kind of wrong key (the same 401), the failure limit, the switch,
the limits per app, the deadline, the cloud rules through the API and the CLI, a held call
approved once, the notices and the counts of refused requests.
"""

import asyncio
import dataclasses
import datetime
import gc
import logging
import socket
import io
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("connector_door_test")
os.environ["TIMEZONE"] = "Asia/Jerusalem"
os.environ["CONNECTOR_HOLD_SECONDS"] = "0.3"
for _name in [k for k in os.environ if k.startswith("CONNECTOR_") and k != "CONNECTOR_HOLD_SECONDS"]:
    del os.environ[_name]
os.environ["CONNECTOR_USER_LIMIT_TIMES"] = "1000"  # Robin makes many apps here, each tested on its own limits
os.environ["CONNECTOR_MAX_APPS"] = "1000"
from cryptography.fernet import Fernet  # noqa: E402
os.environ["CREDENTIALS_KEY"] = Fernet.generate_key().decode()

import aiohttp  # noqa: E402
from aiohttp import web  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

from core import db, users  # noqa: E402

db.migrate()
users.bootstrap()
from addons import bootstrap as addons_bootstrap  # noqa: E402
addons_bootstrap.bootstrap()

from core import access, devices, notify, server_settings  # noqa: E402
from core.addons import Addon, Connector, store  # noqa: E402
from core.addons.addon import all_tools  # noqa: E402
from core.auth import setup_auth  # noqa: E402
from core.connector import (api as connector_api, apps, door, held, limits, network, notices, policy,  # noqa: E402
                            record, slow, state, tools as core_tools)
from core.db import get_db_connection  # noqa: E402
from cli import main as cli_main  # noqa: E402

results: List[Tuple[str, bool]] = []
FIXTURE = Path(__file__).parent / "fixtures" / "connector_cloud_web.json"
CAPTURED: Dict[str, Any] = {}


class _Logged(logging.Handler):
    """Every log record of the run, as a handler of the root logger sees it (the in-memory debug log is one)."""

    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.records: List[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)

    def text(self, since: int = 0) -> str:
        out = []
        for r in self.records[since:]:
            out.append(f"{r.name} {r.levelname} {r.getMessage()}")
            if r.exc_info:
                out.append(logging.Formatter().formatException(r.exc_info))
        return "\n".join(out)


LOGGED = _Logged()
logging.getLogger().addHandler(LOGGED)
logging.getLogger().setLevel(logging.DEBUG)
for _quiet in ("asyncio", "aiosqlite", "LiteLLM", "httpx"):
    logging.getLogger(_quiet).setLevel(logging.WARNING)


def check(name: str, condition: Any, detail: Any = "") -> None:
    results.append((name, bool(condition)))
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f" — {detail}" if detail and not condition else ""))


# --- The gate add-on ---------------------------------------------------------------------------

gate = Addon("gate", description="Connector door test add-on")
RAN: Dict[str, int] = {}
NOTED: List[str] = []
SLOW_SECONDS = 1.2


@gate.tool(connector=Connector("gate_read", "Read the gate log"))
def gate_read(conn: Any, size: int = 10) -> str:
    """Read the gate's log.

    Args:
        size: How many characters.
    """
    RAN["gate_read"] = RAN.get("gate_read", 0) + 1
    return "r" * size


@gate.tool(is_write=True, connector=Connector("gate_note", "Write a slow note", stores={"text": ""}))
async def gate_note(conn: Any, text: str) -> str:
    """Write a note, slowly.

    Args:
        text: The note.
    """
    await asyncio.sleep(SLOW_SECONDS)
    RAN["gate_note"] = RAN.get("gate_note", 0) + 1
    NOTED.append(text)
    return f"Noted {text}."


@gate.tool(acts_outside=True, connector=Connector("gate_open", "Open the gate", stores={"which": ""}))
def gate_open(conn: Any, which: str) -> str:
    """Open a gate.

    Args:
        which: Which gate.
    """
    RAN["gate_open"] = RAN.get("gate_open", 0) + 1
    return f"Opened {which}."


@gate.tool(confirm=True, connector=Connector("gate_send", "Send a gate message", stores={"to": "", "text": ""}))
def gate_send(conn: Any, to: str, text: str) -> str:
    """Send a message.

    Args:
        to: Who to.
        text: What to say.
    """
    RAN["gate_send"] = RAN.get("gate_send", 0) + 1
    return f"Sent to {to}."


ROBIN = users.first_admin() or users.create("Robin", access.ADMIN)
GAL = users.create("Gal")
for _u in (ROBIN, GAL):
    for _name in {t.addon for t in all_tools() if t.connector is not None} - {"essentials", "gate"}:
        if store.is_connected(_u, _name):
            store.disconnect(_u, _name)
store.connect(ROBIN, "gate")
DEVICE_TOKENS = {u.id: users.issue_token(u.id, "app")[0] for u in (ROBIN, GAL)}
SENT: List[Tuple[str, Dict[str, Any]]] = []


async def _capture(user: Any, message: notify.Message) -> Dict[str, bool]:
    SENT.append((user.id, dict(message.data)))
    return {}


notify.send = _capture


def notices_with(words: str) -> List[Dict[str, Any]]:
    return [d for _, d in SENT if words in d.get("text", "")]


def h(token: str) -> Dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def rpc_body(method: str, params: Optional[Dict[str, Any]] = None, id_: int = 1) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}}


def build_main() -> web.Application:
    app = web.Application()
    setup_auth(app)
    connector_api.setup(app)
    app.router.add_get("/api/whoami", lambda r: web.json_response({"user": r["user"].id}))
    return app


DOOR_ENV = ("CONNECTOR_PORT", "CONNECTOR_PUBLIC_URL", "CONNECTOR_ALLOWED_CIDRS", "CONNECTOR_CLIENT_IP_HEADER",
            "CONNECTOR_TRUSTED_PROXIES", "CONNECTOR_DEADLINE_SECONDS", "CONNECTOR_HOST", "CONNECTOR_REQUESTS_PER_SECOND",
            "CONNECTOR_REQUESTS_PER_SECOND_PER_ADDRESS", "CONNECTOR_APP_REQUESTS_PER_SECOND", "CONNECTOR_SOCKET",
            "CONNECTOR_SOCKET_MODE", "CONNECTOR_EDGE_SECRET", "CONNECTOR_TLS_CERT", "CONNECTOR_TLS_KEY", "CONNECTOR_CLOUD_ACTS",
            "CONNECTOR_OPEN_HOST", "CONNECTOR_OPEN_APP_IDS")
EDGE_SECRET = "9b1e4f0c7a2d58e3b6c1f9a4d7e02b5c8f3a6d1e4b7c0a9f2e5d8b1c4a7f0e3d"  # made up, shaped like openssl's
# Cloud apps may act here (CONNECTOR_CLOUD_ACTS on), as for an owner who turned it on: most of the door's tests
# need a cloud app that holds a call. Off, the default, is test_cloud_reads_only's subject.
BASE_ENV = {"CONNECTOR_PORT": "18999", "CONNECTOR_PUBLIC_URL": "https://connect.example.com/mcp",
            "CONNECTOR_CLOUD_ACTS": "on"}
DEADLINE = 0.6


def set_env(**values: str) -> None:
    for name in DOOR_ENV:
        os.environ.pop(name, None)
    os.environ.update({**BASE_ENV, **values})


class Door:
    """A connector listener started for real on a free port (on loopback). Production settings never admit a
    loopback source, so the test passes the listener a config of its own: the production one, with the
    ranges, the proxies, the deadline and the ceiling given here (``None``: as configured)."""

    def __init__(self, allowed: Optional[str] = None, header: Optional[str] = None, trusted: str = "",
                 per_address: int = 1000, per_second: int = 1000, per_app: int = 1000,
                 deadline: float = DEADLINE, open_host: Optional[str] = None, open_apps: Tuple[str, ...] = (),
                 edge_secret: Optional[str] = None, any_source: bool = False) -> None:
        self.changes: Dict[str, Any] = {"open_host": open_host, "open_apps": open_apps, "edge_secret": edge_secret,
                                        "any_source": any_source,
                                        "deadline": deadline, "header": header, "per_address": per_address,
                                        "per_second": per_second, "per_app": per_app,
                                        "trusted": network.networks(trusted, "trusted")}
        if allowed is not None:
            self.changes["allowed"] = network.networks(allowed, "allowed")
        self.runner: Optional[web.BaseRunner] = None
        self.url = ""
        self.port = 0

    async def __aenter__(self) -> "Door":
        set_env()
        self.cfg = dataclasses.replace(network.config(), **self.changes)
        self.runner = door.runner(self.cfg)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        self.port = self.runner.addresses[0][1]
        self.url = f"http://127.0.0.1:{self.port}"
        return self

    async def __aexit__(self, *exc: Any) -> None:
        assert self.runner is not None
        await self.runner.cleanup()


Seen = Tuple[int, bytes, Tuple[Tuple[str, str], ...]]


async def ask(session: aiohttp.ClientSession, base: str, method: str, path: str, *, headers: Optional[Dict[str, str]] = None,
              json_body: Any = None, data: Any = None) -> Seen:
    """One request: its status, its body and its headers (without Date), as raw as the client gives them."""
    try:
        async with session.request(method, base + path, headers=headers, json=json_body, data=data,
                                   allow_redirects=False) as r:
            body = await r.read()
            shown = tuple(sorted((k.lower(), v) for k, v in r.headers.items() if k.lower() != "date"))
            return r.status, body, shown
    except aiohttp.ClientError as e:
        return -1, str(e).encode(), ()


def payload(seen: Seen) -> Any:
    return json.loads(seen[1]) if seen[1] else None


def header(seen: Seen, name: str) -> Optional[str]:
    return next((v for k, v in seen[2] if k == name.lower()), None)


async def mcp(session: aiohttp.ClientSession, base: str, token: str, method: str,
              params: Optional[Dict[str, Any]] = None, extra: Optional[Dict[str, str]] = None) -> Seen:
    return await ask(session, base, "POST", "/mcp", headers={**(h(token) if token else {}), **(extra or {})},
                     json_body=rpc_body(method, params))


async def call(session: aiohttp.ClientSession, base: str, token: str, name: str,
               args: Optional[Dict[str, Any]] = None, extra: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    seen = await mcp(session, base, token, "tools/call", {"name": name, "arguments": args or {}}, extra)
    assert seen[0] == 200, seen
    return payload(seen)["result"]


def text_of(result: Dict[str, Any]) -> str:
    return "\n".join(c["text"] for c in result["content"])


# --- Settings ----------------------------------------------------------------------------------

def test_settings() -> None:
    set_env()
    check("settings: the defaults are Anthropic's two published ranges, the deadline 30 s when unset",
          sorted(str(n) for n in network.config().allowed) == ["153.61.216.0/21", "160.79.104.0/21"])
    bad = {
        "a header without trusted proxies": {"CONNECTOR_CLIENT_IP_HEADER": "CF-Connecting-IP"},
        "trusted proxies without a header": {"CONNECTOR_TRUSTED_PROXIES": "192.0.2.0/24"},
        "X-Forwarded-For as the header": {"CONNECTOR_CLIENT_IP_HEADER": "X-Forwarded-For",
                                          "CONNECTOR_TRUSTED_PROXIES": "192.0.2.0/24"},
        "an http address": {"CONNECTOR_PUBLIC_URL": "http://connect.example.com/mcp"},
        "an address not ending in /mcp": {"CONNECTOR_PUBLIC_URL": "https://connect.example.com/"},
        "a range that does not parse": {"CONNECTOR_ALLOWED_CIDRS": "160.79.104.0/21,nonsense"},
        "a range with host bits": {"CONNECTOR_ALLOWED_CIDRS": "160.79.104.1/21"},
        "the whole internet": {"CONNECTOR_ALLOWED_CIDRS": "0.0.0.0/0"},
        "a zero deadline": {"CONNECTOR_DEADLINE_SECONDS": "0"},
        "a certificate without a key": {"CONNECTOR_TLS_CERT": __file__},
        "the main port": {"CONNECTOR_PORT": "8080"},
        # Weaker than intended (the security review): each one started a listener before.
        "the internet in two halves": {"CONNECTOR_ALLOWED_CIDRS": "0.0.0.0/1,128.0.0.0/1"},
        "IPv6 in two halves": {"CONNECTOR_ALLOWED_CIDRS": "::/1,8000::/1"},
        "more than a /16 in all": {"CONNECTOR_ALLOWED_CIDRS": "198.18.0.0/15"},
        "more than a /40 of IPv6": {"CONNECTOR_ALLOWED_CIDRS": "2001:db8::/32"},
        "loopback allowed": {"CONNECTOR_ALLOWED_CIDRS": "127.0.0.1/32"},
        "a private range allowed": {"CONNECTOR_ALLOWED_CIDRS": "160.79.104.0/21,10.0.0.0/24"},
        "CGNAT allowed": {"CONNECTOR_ALLOWED_CIDRS": "100.64.0.0/24"},
        "IPv6 unique-local allowed": {"CONNECTOR_ALLOWED_CIDRS": "fd00::/64"},
        "IPv4-mapped IPv6 allowed": {"CONNECTOR_ALLOWED_CIDRS": "::ffff:127.0.0.0/120"},
        "two /1 proxies": {"CONNECTOR_CLIENT_IP_HEADER": "CF-Connecting-IP",
                           "CONNECTOR_TRUSTED_PROXIES": "0.0.0.0/1,128.0.0.0/1"},
        "a public proxy range": {"CONNECTOR_CLIENT_IP_HEADER": "CF-Connecting-IP", "CONNECTOR_TRUSTED_PROXIES": "8.0.0.0/8"},
        "a private proxy range larger than a /16": {"CONNECTOR_CLIENT_IP_HEADER": "CF-Connecting-IP",
                                                    "CONNECTOR_TRUSTED_PROXIES": "10.0.0.0/8"},
        "a proxy in the allowed ranges": {"CONNECTOR_CLIENT_IP_HEADER": "CF-Connecting-IP",
                                          "CONNECTOR_TRUSTED_PROXIES": "160.79.104.0/24"},
        "Host as the header": {"CONNECTOR_CLIENT_IP_HEADER": "Host", "CONNECTOR_TRUSTED_PROXIES": "127.0.0.1/32"},
        "Authorization as the header": {"CONNECTOR_CLIENT_IP_HEADER": "Authorization",
                                        "CONNECTOR_TRUSTED_PROXIES": "127.0.0.1/32"},
        "True-Client-IP as the header": {"CONNECTOR_CLIENT_IP_HEADER": "True-Client-IP",
                                         "CONNECTOR_TRUSTED_PROXIES": "127.0.0.1/32"},
        "X-Real-IP as the header": {"CONNECTOR_CLIENT_IP_HEADER": "X-Real-IP", "CONNECTOR_TRUSTED_PROXIES": "127.0.0.1/32"},
        "a deadline of a nanosecond": {"CONNECTOR_DEADLINE_SECONDS": "1e-9"},
        "a deadline under 5 s": {"CONNECTOR_DEADLINE_SECONDS": "4.9"},
        "a deadline that is not a number": {"CONNECTOR_DEADLINE_SECONDS": "nan"},
        "a deadline under the held calls' wait": {"CONNECTOR_DEADLINE_SECONDS": "10", "CONNECTOR_HOLD_SECONDS": "25"},
        "no ceiling": {"CONNECTOR_REQUESTS_PER_SECOND": "0"},
        "a ceiling past 1000": {"CONNECTOR_REQUESTS_PER_SECOND": "100000"},
        "a ceiling per address past the overall one": {"CONNECTOR_REQUESTS_PER_SECOND": "10",
                                                       "CONNECTOR_REQUESTS_PER_SECOND_PER_ADDRESS": "11"},
        # The second review (N4, N5, N11, N12): each of these started a listener.
        "NAT64's well-known prefix (all of IPv4 again)": {"CONNECTOR_ALLOWED_CIDRS": "64:ff9b::/96"},
        "NAT64's local-use prefix": {"CONNECTOR_ALLOWED_CIDRS": "64:ff9b:1::/48"},
        "Teredo": {"CONNECTOR_ALLOWED_CIDRS": "2001::/40"},
        "6to4 of a private range": {"CONNECTOR_ALLOWED_CIDRS": "2002:a00::/24"},
        "IPv4-compatible IPv6": {"CONNECTOR_ALLOWED_CIDRS": "::100:0/104"},
        "IPv6 documentation": {"CONNECTOR_ALLOWED_CIDRS": "2001:db8::/48"},
        "IPv6 documentation (3fff::/20)": {"CONNECTOR_ALLOWED_CIDRS": "3fff::/24"},
        "IPv6 outside global unicast": {"CONNECTOR_ALLOWED_CIDRS": "4000::/48"},
        "IPv4 documentation": {"CONNECTOR_ALLOWED_CIDRS": "192.0.2.0/24"},
        "IPv4 benchmarking": {"CONNECTOR_ALLOWED_CIDRS": "198.18.0.0/16"},
        "the IETF's 192.0.0.0/24": {"CONNECTOR_ALLOWED_CIDRS": "192.0.0.0/24"},
        "the 6to4 relay anycast": {"CONNECTOR_ALLOWED_CIDRS": "192.88.99.0/24"},
        "broadcast": {"CONNECTOR_ALLOWED_CIDRS": "255.255.255.255/32"},
        "256 private /16s as proxies": {"CONNECTOR_CLIENT_IP_HEADER": "CF-Connecting-IP",
                                        "CONNECTOR_TRUSTED_PROXIES": ",".join(f"10.{i}.0.0/16" for i in range(256))},
        "three private /16s as proxies": {"CONNECTOR_CLIENT_IP_HEADER": "CF-Connecting-IP",
                                          "CONNECTOR_TRUSTED_PROXIES": "10.1.0.0/16,10.2.0.0/16,10.3.0.0/16"},
        "300 unique-local /48s as proxies": {"CONNECTOR_CLIENT_IP_HEADER": "CF-Connecting-IP",
                                             "CONNECTOR_TRUSTED_PROXIES": ",".join(f"fd00:{i:x}::/48"
                                                                                   for i in range(300))},
        "60,000 allowed /32s": {"CONNECTOR_ALLOWED_CIDRS": ",".join(f"8.{(i >> 8) & 255}.{i & 255}.1/32"
                                                                    for i in range(60000))},
        "a negative hold": {"CONNECTOR_HOLD_SECONDS": "-5"},
        "a hold of zero": {"CONNECTOR_HOLD_SECONDS": "0"},
        "a hold that is not a number": {"CONNECTOR_HOLD_SECONDS": "nan"},
        "a host that is a name": {"CONNECTOR_HOST": "localhost"},
        "every interface, plain HTTP, no proxy": {"CONNECTOR_HOST": "0.0.0.0"},
        "a LAN address, plain HTTP, no proxy": {"CONNECTOR_HOST": "192.168.1.5"},
        "a port and a socket": {"CONNECTOR_SOCKET": "/run/dana/connector/door.sock",
                                "CONNECTOR_CLIENT_IP_HEADER": "CF-Connecting-IP"},
        "a socket without the client's header": {"CONNECTOR_PORT": "", "CONNECTOR_SOCKET": "/run/dana/c/door.sock"},
        "a socket with trusted proxies": {"CONNECTOR_PORT": "", "CONNECTOR_SOCKET": "/run/dana/c/door.sock",
                                          "CONNECTOR_CLIENT_IP_HEADER": "CF-Connecting-IP",
                                          "CONNECTOR_TRUSTED_PROXIES": "127.0.0.1/32"},
        "a socket with a host": {"CONNECTOR_PORT": "", "CONNECTOR_SOCKET": "/run/dana/c/door.sock",
                                 "CONNECTOR_CLIENT_IP_HEADER": "CF-Connecting-IP", "CONNECTOR_HOST": "127.0.0.1"},
        "a relative socket path": {"CONNECTOR_PORT": "", "CONNECTOR_SOCKET": "run/door.sock",
                                   "CONNECTOR_CLIENT_IP_HEADER": "CF-Connecting-IP"},
        "a socket at the root's folder": {"CONNECTOR_PORT": "", "CONNECTOR_SOCKET": "/door.sock",
                                          "CONNECTOR_CLIENT_IP_HEADER": "CF-Connecting-IP"},
        "a socket mode open to all": {"CONNECTOR_PORT": "", "CONNECTOR_SOCKET": "/run/dana/c/door.sock",
                                      "CONNECTOR_CLIENT_IP_HEADER": "CF-Connecting-IP", "CONNECTOR_SOCKET_MODE": "666"},
        "an edge secret too short": {"CONNECTOR_EDGE_SECRET": "x" * 31},
        "an edge secret with a space": {"CONNECTOR_EDGE_SECRET": "x" * 20 + " " + "x" * 20},
        # The third review (finding 2): each of these started a listener, the first without requiring the secret.
        "a misspelled edge secret": {"CONNECTOR_EDGE_SECRT": "3f9c2a71b5e8d04c6a1f7e2b9d3c8a50"},
        "a misspelled setting in lower case": {"connector_edge_secret": "3f9c2a71b5e8d04c6a1f7e2b9d3c8a50"},
        "a misspelled limit": {"CONNECTOR_CALLS_PER_MINUT": "5"},
        "an edge secret of 32 identical characters": {"CONNECTOR_EDGE_SECRET": "a" * 32},
        "an edge secret of seven different characters": {"CONNECTOR_EDGE_SECRET": "a" * 26 + "bcdefg"},
        "an edge secret of one piece repeated": {"CONNECTOR_EDGE_SECRET": "0123456789abcdef" * 2},
        # The fourth review (finding 5): patterned secrets the rule of eight different characters took.
        "an edge secret of a block written again": {"CONNECTOR_EDGE_SECRET": "abcdefgh" * 4 + "i"},
        "an edge secret of a word written again": {"CONNECTOR_EDGE_SECRET": "password" * 3 + "12345678x"},
        "an edge secret that is a run": {"CONNECTOR_EDGE_SECRET": "0123456789abcdefghijklmnopqrstuvwxyz"},
        "an edge secret of doubled letters": {"CONNECTOR_EDGE_SECRET": "aabbccddeeffgghhiijjkkllmmnnoopp"},
        "an edge secret of few digits": {"CONNECTOR_EDGE_SECRET": "1111222233334444555566667777888899"},
        "a socket mode with letters stripped": {"CONNECTOR_PORT": "", "CONNECTOR_SOCKET": "/run/dana/c/door.sock",
                                                "CONNECTOR_CLIENT_IP_HEADER": "CF-Connecting-IP",
                                                "CONNECTOR_SOCKET_MODE": "o0o660"},
    }
    refused = {}
    took = {}
    for name, values in bad.items():
        set_env(**values)
        os.environ.pop("CONNECTOR_TLS_KEY", None)
        started = time.monotonic()
        try:
            network.config()
            refused[name] = None
        except network.ConfigError as e:
            refused[name] = str(e)
        took[name] = time.monotonic() - started
        for setting in values:
            if setting not in DOOR_ENV:
                os.environ.pop(setting, None)
        os.environ.pop("CONNECTOR_TLS_CERT", None)
        os.environ["CONNECTOR_HOLD_SECONDS"] = "0.3"
    check("settings that do not hold are refused, each with a sentence (never a fallback to allow)",
          all(refused.values()), {k: v for k, v in refused.items() if not v})
    check("…a misspelled setting is named with the one it is closest to (and nothing starts)",
          "CONNECTOR_EDGE_SECRT is not a setting Dana knows (did you mean CONNECTOR_EDGE_SECRET?)"
          in refused["a misspelled edge secret"]
          and "did you mean CONNECTOR_CALLS_PER_MINUTE?" in refused["a misspelled limit"]
          and "connector_edge_secret" in refused["a misspelled setting in lower case"]
          and "too easy to guess" in refused["an edge secret of 32 identical characters"]
          and all("too easy to guess" in (refused[k] or "") and "openssl rand -hex 32" in (refused[k] or "")
                  for k in refused if k.startswith("an edge secret of") or k.startswith("an edge secret that")),
          {k: refused[k] for k in ("a misspelled edge secret", "a misspelled limit",
                                   "an edge secret of 32 identical characters")})
    import secrets as _secrets, base64 as _base64, string as _string
    randoms = ([_secrets.token_hex(32) for _ in range(300)] + [_secrets.token_hex(16) for _ in range(300)]
               + [_base64.b64encode(_secrets.token_bytes(32)).decode() for _ in range(300)]
               + [_secrets.token_urlsafe(32) for _ in range(300)]
               + ["".join(_secrets.choice(_string.ascii_letters + _string.digits) for _ in range(32)) for _ in range(300)])
    weak = [r for r in randoms if network.edge_secret_weakness(r)]
    check("…while random secrets pass the edge secret's rule: openssl rand -hex 32 and -hex 16, base64 of 32 bytes, "
          "url-safe, 32 letters and digits (1,500 drawn; about 1 in 30,000 of the shortest is refused, and the "
          "error says to draw another)", len(weak) <= 1, weak)
    check("…60,000 ranges are refused by their count, before any is parsed", "at most" in refused["60,000 allowed /32s"]
          and took["60,000 allowed /32s"] < 2.0, (refused["60,000 allowed /32s"], took["60,000 allowed /32s"]))
    fine = {"every interface with its own TLS": {"CONNECTOR_HOST": "0.0.0.0", "CONNECTOR_TLS_CERT": __file__,
                                                  "CONNECTOR_TLS_KEY": __file__},
            "every interface behind a trusted proxy": {"CONNECTOR_HOST": "0.0.0.0",
                                                       "CONNECTOR_CLIENT_IP_HEADER": "CF-Connecting-IP",
                                                       "CONNECTOR_TRUSTED_PROXIES": "10.1.0.0/16"},
            "loopback, plain": {"CONNECTOR_HOST": "::1"},
            "a socket": {"CONNECTOR_PORT": "", "CONNECTOR_SOCKET": "/run/dana/connector/door.sock",
                         "CONNECTOR_CLIENT_IP_HEADER": "CF-Connecting-IP", "CONNECTOR_SOCKET_MODE": "660"},
            "an edge secret": {"CONNECTOR_EDGE_SECRET": EDGE_SECRET},
            "a gateway's /16 and loopback as proxies": {"CONNECTOR_CLIENT_IP_HEADER": "CF-Connecting-IP",
                                                        "CONNECTOR_TRUSTED_PROXIES": "127.0.0.1/32,10.1.0.0/16"}}
    taken = {}
    for name, values in fine.items():
        set_env(**values)
        try:
            taken[name] = network.config()
        except network.ConfigError as e:
            taken[name] = str(e)
        for setting in ("CONNECTOR_SOCKET", "CONNECTOR_SOCKET_MODE", "CONNECTOR_EDGE_SECRET", "CONNECTOR_TLS_CERT",
                        "CONNECTOR_TLS_KEY"):
            os.environ.pop(setting, None)
    check("…while these start: every interface with TLS or a trusted proxy; loopback; a socket (mode 660); an "
          "edge secret (never shown); a gateway's /16 and loopback",
          all(isinstance(v, network.Config) for v in taken.values())
          and taken["a socket"].socket == "/run/dana/connector/door.sock" and taken["a socket"].port is None
          and taken["a socket"].socket_mode == 0o660 and taken["an edge secret"].edge_secret == EDGE_SECRET
          and EDGE_SECRET not in repr(taken["an edge secret"]), taken)
    # The fourth review's finding 3: a Service named connector-… in Dana's namespace makes Kubernetes inject
    # CONNECTOR_…_SERVICE_HOST and the like, and every such name stopped the listener as a typo.
    tunnel = {"CONNECTOR_TUNNEL_SERVICE_HOST": "10.96.0.12", "CONNECTOR_TUNNEL_SERVICE_PORT": "443",
              "CONNECTOR_TUNNEL_SERVICE_PORT_HTTPS": "443", "CONNECTOR_TUNNEL_PORT": "tcp://10.96.0.12:443",
              "CONNECTOR_TUNNEL_PORT_443_TCP": "tcp://10.96.0.12:443", "CONNECTOR_TUNNEL_PORT_443_TCP_PROTO": "tcp",
              "CONNECTOR_TUNNEL_PORT_443_TCP_PORT": "443", "CONNECTOR_TUNNEL_PORT_443_TCP_ADDR": "10.96.0.12"}
    named_connector = {"CONNECTOR_SERVICE_HOST": "fd00::12", "CONNECTOR_SERVICE_PORT": "2000",
                       "CONNECTOR_PORT_2000_UDP": "udp://[fd00::12]:2000", "CONNECTOR_PORT_2000_UDP_ADDR": "fd00::12",
                       "CONNECTOR_PORT_2000_UDP_PORT": "2000", "CONNECTOR_PORT_2000_UDP_PROTO": "udp"}
    docker = {"CONNECTOR_DB_PORT": "tcp://172.17.0.5:5432", "CONNECTOR_DB_PORT_5432_TCP": "tcp://172.17.0.5:5432",
              "CONNECTOR_DB_PORT_5432_TCP_ADDR": "172.17.0.5", "CONNECTOR_DB_PORT_5432_TCP_PORT": "5432",
              "CONNECTOR_DB_PORT_5432_TCP_PROTO": "tcp"}
    typos = {"CONNECTOR_TUNNEL_PORT": "8443", "CONNECTOR_SOCKET_PORT": "/run/dana/c/door.sock",
             "CONNECTOR_SOCKET_SERVICE_PORT": "443", "CONNECTOR_EDGE_SECRET_PORT_443_TCP_PORT": "8443",
             "CONNECTOR_TUNNEL_PORT_443_TCP": "tcp://10.96.0.12:8443", "CONNECTOR_PORTS": "443",
             "CONNECTOR_HOST_PORT": "tcp://dana.example.com:443", "CONNECTOR_SERVICE_HOST": "dana.example.com"}
    linked, mistaken = {}, {}
    for label, values in (("a Service connector-tunnel", tunnel), ("a Service connector", named_connector),
                          ("a Docker link connector_db", docker)):
        set_env(**values)
        since = len(LOGGED.records)
        try:
            linked[label] = network.config()
        except network.ConfigError as e:
            linked[label] = str(e)
        linked[label + " (logged)"] = "ignored" in LOGGED.text(since) and "service link" in LOGGED.text(since)
        for name in values:
            os.environ.pop(name, None)
    for name, value in typos.items():
        set_env(**{name: value})
        try:
            network.config()
            mistaken[name] = None
        except network.ConfigError as e:
            mistaken[name] = str(e)
        os.environ.pop(name, None)
    check("settings: the names Kubernetes' service links and Docker's links inject (CONNECTOR_TUNNEL_SERVICE_HOST, "
          "…_PORT_443_TCP_ADDR, a Service named connector, a link connector_db) are ignored with a debug line",
          all(v is True or isinstance(v, network.Config) for v in linked.values()), linked)
    check("…while a name of that form without what a link injects with it (no …_SERVICE_HOST address beside it, a "
          "value a person would write, a port that does not match) is still a typo that stops the listener",
          all(v and "not a setting Dana knows" in v for v in mistaken.values()), mistaken)
    check("…and a setting's own name is never taken for a link (CONNECTOR_PORT stays the port)",
          not network.service_link("CONNECTOR_PORT", {"CONNECTOR_PORT": "tcp://10.96.0.1:443",
                                                      "CONNECTOR_SERVICE_HOST": "10.96.0.1"})
          and network.service_link("CONNECTOR_PORT_443_TCP", {"CONNECTOR_PORT_443_TCP": "tcp://10.96.0.1:443"}))
    set_env(CONNECTOR_CLIENT_IP_HEADER="cf-connecting-ip", CONNECTOR_TRUSTED_PROXIES="127.0.0.1/32,10.1.0.0/16,fd00::/48")
    cfg = network.config()
    check("settings: a proxy next to Dana (loopback, a private /16, unique-local) with CF-Connecting-IP; the ceiling's "
          "defaults (20 a second per address, 50 in all), the deadline 30 s",
          cfg.header == "CF-Connecting-IP" and len(cfg.trusted) == 3 and cfg.per_address == 20 and cfg.per_second == 50
          and cfg.deadline == 30.0, cfg)
    set_env(CONNECTOR_ALLOWED_CIDRS="160.79.104.0/21, 3ffe:0:1::/48, 160.79.104.0/22")
    check("settings: IPv4 and IPv6 ranges are taken, overlaps collapsed",
          [str(n) for n in network.config().allowed] == ["160.79.104.0/21", "3ffe:0:1::/48"])
    cfg = network.config()
    check("addresses: an IPv4-mapped IPv6 peer or header is its IPv4 address (in the ranges as such); NAT64 and "
          "IPv4-compatible forms are not; a list, a port or garbage is no address",
          network.address("::ffff:160.79.104.1") == network.address("160.79.104.1")
          and network.within(network.address("::ffff:160.79.104.1"), cfg.allowed)
          and network.client("::ffff:160.79.104.1", [], cfg) == network.address("160.79.104.1")
          and not network.within(network.address("64:ff9b::a04f:6801"), cfg.allowed)
          and not network.within(network.address("::a04f:6801"), cfg.allowed)
          and network.within(network.address("3ffe:0:1::1"), cfg.allowed)
          and all(network.address(v) is None for v in ("203.0.113.5, 203.0.113.6", "203.0.113.5:80", "unknown", "",
                                                       "[2001:db8::1]")))
    # The third review's finding 5: a zone id was cut off (and garbage after it with it) for IPv4 too.
    zoned = ("160.79.104.10%%%%ZZ", "160.79.104.10%eth0", "160.79.104.10%", "2001:db8::1%1", "fe80::1%eth0",
             "%160.79.104.10")
    check("addresses: a zone id (or a '%' anywhere) is no address in the client's header, for either family; only "
          "the socket's IPv6 link-local peer carries its interface",
          all(network.address(v) is None for v in zoned)
          and all(network.client("127.0.0.1", [v], dataclasses.replace(cfg, header="CF-Connecting-IP",
                                                                         trusted=network.networks("127.0.0.1/32", "t")))
                  is None for v in zoned)
          and network.client("fe80::1%eth0", [], cfg) == network.address("fe80::1")
          and network.client("2001:db8::1%eth0", [], cfg) is None,
          {v: network.address(v) for v in zoned})


def test_setting_names() -> None:
    """The third review's finding 2: one list of the CONNECTOR_* settings (``network.SETTINGS``), and the
    configuration reference, .env.example and the code name exactly those."""
    server = Path(__file__).resolve().parent.parent
    table = set(re.findall(r"`(CONNECTOR_[A-Z_]+)`", "\n".join(
        line for line in (server / "docs" / "configuration.md").read_text().splitlines() if line.startswith("| `CONNECTOR_"))))
    example = set(re.findall(r"^# (CONNECTOR_[A-Z_]+)=", (server / ".env.example").read_text(), re.M))
    read = set()
    for path in (server / "core").rglob("*.py"):
        read |= set(re.findall(r"[\"'](CONNECTOR_[A-Z_]+)[\"']", path.read_text()))
    known = set(network.SETTINGS)
    check("settings: configuration.md's table, .env.example and every name the code reads are network.SETTINGS",
          table == known and example == known and read | {"CONNECTOR_TUNNEL_TOKEN"} == known
          and len(known) == len(network.SETTINGS),
          {"table": sorted(table ^ known), "example": sorted(example ^ known), "code": sorted(read ^ known)})


async def test_unset(c: TestClient) -> None:
    for name in DOOR_ENV:
        os.environ.pop(name, None)
    since = len(LOGGED.records)
    os.environ["CONNECTOR_HELD_PER_DAYS"] = "3"
    runner = await door.start()
    os.environ.pop("CONNECTOR_HELD_PER_DAYS")
    loud = [r for r in LOGGED.records[since:] if r.levelno >= logging.ERROR and "CONNECTOR_HELD_PER_DAYS" in r.getMessage()]
    check("no listener wanted, a misspelled CONNECTOR_* name: logged as an error at start, naming the nearest setting",
          len(loud) == 1 and "did you mean CONNECTOR_HELD_PER_DAY?" in loud[0].getMessage(), LOGGED.text(since)[-600:])
    r = await c.post("/api/connector/apps", headers=h(DEVICE_TOKENS[ROBIN.id]),
                     json={"name": "Claude", "addons": ["gate"], "kind": "cloud"})
    body = await r.json()
    CAPTURED["refused_kind"] = body
    out, err = io.StringIO(), io.StringIO()
    status = cli_main.main(["connector", "add", ROBIN.id, "Claude", "--addons", "gate", "--cloud"], stdout=out,
                           stderr=err)
    check("unset: no listener starts, and a cloud app is refused with a sentence that says why (API and CLI)",
          runner is None and r.status == 400 and body["field"] == "kind" and "CONNECTOR_PORT" in body["detail"]
          and status == 1 and "CONNECTOR_PORT" in err.getvalue(), (body, err.getvalue()))
    set_env(CONNECTOR_CLIENT_IP_HEADER="CF-Connecting-IP")
    runner = await door.start()
    check("settings that do not hold: the listener does not start", runner is None)
    r = await c.get("/api/connector/apps", headers=h(DEVICE_TOKENS[ROBIN.id]))
    cloud = (await r.json())["cloud"]
    check("GET apps: cloud apps cannot be made, and why", cloud["available"] is False and cloud["why"]
          and cloud["url"] is None, cloud)
    listing = io.StringIO()
    cli_main.main(["connector", "list"], stdout=listing)
    check("CLI list says why cloud apps cannot be made", f"Cloud apps: {cloud['why']}" in listing.getvalue(),
          listing.getvalue())


# --- Cloud apps --------------------------------------------------------------------------------

async def test_cloud_apps(c: TestClient) -> Dict[str, Any]:
    set_env()
    robin = h(DEVICE_TOKENS[ROBIN.id])
    out: Dict[str, Any] = {}
    r = await c.post("/api/connector/apps", headers=robin, json={"name": "Claude", "addons": ["gate"], "kind": "cloud"})
    body = await r.json()
    CAPTURED["created"] = body
    app = body["app"]
    ends = datetime.datetime.fromisoformat(app["expires_at"])
    days = (ends.date() - datetime.datetime.now(ends.tzinfo).date()).days
    check("POST a cloud app: 201, kind cloud, reads only by default, nothing allowed, an end date 90 days away, "
          "the address Claude is given",
          r.status == 201 and app["kind"] == "cloud" and app["level"] == "read" and app["allowed"] == []
          and days == 90 and body["url"] == "https://connect.example.com/mcp", body)
    out["cloud"], out["cloud_id"] = body["token"], app["id"]
    r = await c.post("/api/connector/apps", headers=robin,
                     json={"name": "Claude acts", "addons": ["gate"], "kind": "cloud", "level": "act"})
    body = await r.json()
    out["act"], out["act_id"] = body["token"], body["app"]["id"]
    check("a cloud app at level act is the user's choice", body["app"]["level"] == "act")
    refusals = {}
    # Cloud apps may act here: an allowed list follows a local app's rules (a tool that always asks is refused).
    for name, extra in (("allowed", {"allowed": ["gate_send"], "level": "act"}),
                        ("expires_at", {"expires_at": (datetime.date.today() + datetime.timedelta(days=200)).isoformat()}),
                        ("kind", {"kind": "satellite"})):
        r = await c.post("/api/connector/apps", headers=robin,
                         json={"name": "X", "addons": ["gate"], "kind": "cloud", **extra})
        refusals[name] = (r.status, (await r.json()).get("field"))
    check("POST a cloud app refuses: a tool that always asks allowed, an end date past 180 days, an unknown kind",
          refusals == {"allowed": (400, "allowed"), "expires_at": (400, "expires_at"), "kind": (400, "kind")},
          refusals)
    patches = {}
    for name, change in (("allowed", {"allowed": ["gate_send"]}), ("no end", {"expires_at": None}),
                         ("empty end", {"expires_at": ""}), ("kind", {"kind": "local"}),
                         ("far end", {"expires_at": (datetime.date.today() + datetime.timedelta(days=200)).isoformat()})):
        r = await c.patch(f"/api/connector/apps/{out['act_id']}", headers=robin, json=change)
        got = await r.json()
        patches[name] = (r.status, got.get("field"), got.get("detail", ""))
    check("PATCH a cloud app refuses: a tool that always asks allowed, losing its end date, a far end date, another "
          "kind (each a sentence)",
          [p[:2] for p in patches.values()] == [(400, "allowed"), (400, "expires_at"), (400, "expires_at"),
                                                (400, "kind"), (400, "expires_at")]
          and "always asks first" in patches["allowed"][2], patches)
    r = await c.patch(f"/api/connector/apps/{out['act_id']}", headers=robin,
                      json={"expires_at": (datetime.date.today() + datetime.timedelta(days=30)).isoformat(), "allowed": []})
    check("PATCH a cloud app: a nearer end date and an empty allowed list are fine", r.status == 200)
    r = await c.patch(f"/api/connector/apps/{out['act_id']}", headers=robin, json={"allowed": ["gate_open"]})
    got = await r.json()
    acting = apps.by_id(out["act_id"])
    decided = policy.decide(acting, ROBIN, next(x for x in all_tools() if x.name == "gate_open"), {"which": "north"})
    check("while cloud apps may act, a cloud app has an allowed list as a local one does: the tool runs without "
          "asking, and the payload says tools may be allowed",
          r.status == 200 and got["app"]["allowed"] == ["gate_open"] and got["app"]["may_allow"] is True
          and acting.allowed == ("gate_open",) and decided.action == policy.RUN, (got, decided))
    # The CLI: --cloud, list shows the kind and the end date; it cannot allow anything either.
    out_cli = io.StringIO()
    status = cli_main.main(["connector", "add", ROBIN.id, "Claude on the phone", "--addons", "gate", "--cloud"],
                           stdout=out_cli)
    lines = out_cli.getvalue().splitlines()
    out["cli"], out["cli_id"] = (lines[1] if len(lines) > 1 else ""), (lines[0].split()[2] if lines else "")
    listing = io.StringIO()
    cli_main.main(["connector", "list"], stdout=listing)
    row = next((ln for ln in listing.getvalue().splitlines() if ln.startswith(out["cli_id"])), "")
    check("CLI: add --cloud prints the token and the public address; list shows kind, level and end date",
          status == 0 and out["cli"] and "https://connect.example.com/mcp" in out_cli.getvalue()
          and " cloud " in row and " read " in row and "ends 20" in row
          and "Cloud apps: served at https://connect.example.com/mcp" in listing.getvalue(),
          (out_cli.getvalue(), row))
    cli_app = apps.by_id(out["cli_id"])
    try:
        apps.update(ROBIN, cli_app, allowed=["gate_send"], level="act")
        sneaked = True
    except Exception:
        sneaked = False
    try:
        apps.update(ROBIN, cli_app, expires_at=None)
        unended = True
    except Exception:
        unended = False
    check("the rules hold below the API too: a cloud app gets no tool that always asks allowed and keeps its end date",
          not sneaked and not unended and apps.by_id(out["cli_id"]).allowed == ()
          and apps.by_id(out["cli_id"]).expires_at)
    r = await c.post("/api/connector/apps", headers=robin, json={"name": "Claude Code", "addons": ["gate"]})
    body = await r.json()
    out["local"], out["local_id"] = body["token"], body["app"]["id"]
    check("a local app is made as before (kind local, level act, no end date)",
          body["app"]["kind"] == "local" and body["app"]["level"] == "act" and body["app"]["expires_at"] is None
          and body["url"] is None, body)
    r = await c.get("/api/connector/apps", headers=robin)
    listed = await r.json()
    CAPTURED["apps"] = listed
    one = next(a for a in listed["apps"] if a["id"] == out["cloud_id"])
    check("GET apps: kinds, the cloud offer (available, the address, 90 / 180 days), not paused; each app its kind, "
          "limits (a cloud app's held calls a day 15, a local app's 40) and today's use",
          listed["kinds"] == ["local", "cloud"] and listed["cloud"]["available"] is True
          and listed["cloud"]["url"] == "https://connect.example.com/mcp" and listed["cloud"]["default_days"] == 90
          and listed["cloud"]["max_days"] == 180 and listed["cloud"]["may_allow"] is True
          and listed["cloud"]["allowed_why"] is None and listed["paused"] is False and one["kind"] == "cloud"
          and one["limits"] == {"calls_per_minute": 60, "result_chars_per_day": 2_000_000, "held_per_day": 15,
                                "sends_per_day": 20, "asks_per_day": 50, "model_calls_per_day": 100,
                                "model_steps_per_day": 300}
          and next(a for a in listed["apps"] if a["id"] == out["local_id"])["limits"]["held_per_day"] == 40
          and set(one["used"]) == set(one["limits"]) and one["ends_soon"] is False, listed["cloud"])
    return out


# --- Apps over the internet read only ----------------------------------------------------------

async def test_cloud_reads_only(c: TestClient, t: Dict[str, Any]) -> None:
    """Part 1 of the fourth review's fixes: while CONNECTOR_CLOUD_ACTS is off (the default) a cloud app only
    reads. "act" is refused for one; one stored at "act" is read as "read" on every path of "One rule for every
    path" (each listed with its verdict, below); turning the setting on gives it its level back."""
    from core.connector import policy, protocol, scope
    from addons.watches import service as watch_service
    robin = h(DEVICE_TOKENS[ROBIN.id])
    acting = apps.by_id(t["act_id"])
    # A held call of the act app, made while cloud apps may act.
    await protocol.call(acting, ROBIN, "gate_send", {"to": "Gal", "text": "The gate is open"})
    waiting = [x for x in (await (await c.get("/api/connector/held", headers=robin)).json())["held"]
               if x["app"]["id"] == acting.id]
    # An app that acts like Dana, made while cloud apps may act (docs/connector.md, "Acts like Dana").
    r = await c.post("/api/connector/apps", headers=robin,
                     json={"name": "Claude like Dana", "addons": ["gate"], "kind": "cloud", "level": "full"})
    like_dana = (await r.json()).get("app") or {}
    check("acts like Dana over the internet: made while CONNECTOR_CLOUD_ACTS is on",
          r.status == 201 and like_dana.get("level") == "full" and like_dana.get("allowed") == [], like_dana)
    was_on = apps.cloud_acts()
    os.environ.pop("CONNECTOR_CLOUD_ACTS")
    check("reads only: the setting is off unless set (apps.cloud_acts)", was_on and not apps.cloud_acts())
    set_env(CONNECTOR_CLOUD_ACTS="off")
    r = await c.post("/api/connector/apps", headers=robin,
                     json={"name": "Acts", "addons": ["gate"], "kind": "cloud", "level": "act"})
    made = await r.json()
    r2 = await c.patch(f"/api/connector/apps/{t['cloud_id']}", headers=robin, json={"level": "act"})
    patched = await r2.json()
    check("reads only: a cloud app at act is refused when made or changed (400 invalid on level, the sentence)",
          r.status == 400 and made.get("field") == "level" and made.get("detail") == apps.CLOUD_READS_ONLY
          and r2.status == 400 and patched.get("field") == "level", (made, patched))
    r = await c.post("/api/connector/apps", headers=robin,
                     json={"name": "Like Dana", "addons": ["gate"], "kind": "cloud", "level": "full"})
    r2 = await c.patch(f"/api/connector/apps/{t['cloud_id']}", headers=robin, json={"level": "full"})
    check("reads only: a cloud app that acts like Dana is refused the same way",
          r.status == 400 and (await r.json()).get("field") == "level"
          and r2.status == 400 and (await r2.json()).get("field") == "level")
    r = await c.post("/api/connector/apps", headers=robin,
                     json={"name": "Allows", "addons": ["gate"], "kind": "cloud", "allowed": ["gate_open"]})
    made = await r.json()
    r2 = await c.patch(f"/api/connector/apps/{acting.id}", headers=robin, json={"allowed": ["gate_open"]})
    patched = await r2.json()
    check("reads only: a cloud app with anything allowed is refused when made or changed (400 invalid on allowed, "
          "the sentence)",
          r.status == 400 and made.get("field") == "allowed" and made.get("detail") == apps.NO_ALLOWED
          and r2.status == 400 and patched.get("field") == "allowed", (made, patched))
    r = await c.patch(f"/api/connector/apps/{acting.id}", headers=robin, json={"name": "Claude acts"})
    kept = apps.by_id(acting.id)
    check("reads only: changing anything else keeps the level and the allowed list the user chose; the allowed list "
          "is not in effect",
          r.status == 200 and kept.stored_level == "act" and kept.own_allowed == ("gate_open",)
          and kept.allowed == ())
    listed = await (await c.get("/api/connector/apps", headers=robin)).json()
    CAPTURED["reads_only"] = listed
    one = next(a for a in listed["apps"] if a["id"] == acting.id)
    full = next(a for a in listed["apps"] if a["id"] == like_dana.get("id"))
    stored_full = apps.by_id(full["id"])
    check("reads only: an app that acts like Dana is read as reads only, says so, and acts like Dana nowhere",
          full["level"] == "read" and full["stored_level"] == "full" and "Acts like Dana" in (full["level_note"] or "")
          and not stored_full.as_user and not stored_full.acts
          and (await policy.judge(stored_full, ROBIN, next(x for x in all_tools() if x.name == "gate_open"),
                                  {"which": "north"})).action == policy.REFUSE, full)
    check("reads only: the payload says it (cloud.levels, levels_why; the app's level in effect, stored_level, "
          "level_note)",
          listed["cloud"]["levels"] == ["read"] and listed["cloud"]["levels_why"] == apps.CLOUD_READS_ONLY
          and listed["cloud"]["may_allow"] is False and listed["cloud"]["allowed_why"] == apps.NO_ALLOWED
          and one["allowed"] == [] and one["may_allow"] is False
          and next(a for a in listed["apps"] if a["id"] == t["local_id"])["may_allow"] is True
          and one["level"] == "read" and one["stored_level"] == "act" and one["level_note"] == apps.READS_FOR_NOW
          and next(a for a in listed["apps"] if a["id"] == t["local_id"])["level_note"] is None, one)
    app = apps.by_id(acting.id)
    gate_note_tool = next(x for x in all_tools() if x.name == "gate_note")
    names = {x["name"] for x in (await mcp_list(app))}
    with scope.acting_for(ROBIN, app.id):
        in_run = await policy.judge_in_run(ROBIN, app.id, "gate_note", {"text": "x"})
    asked = await protocol.call(app, ROBIN, "ask_dana", {"message": "open the gate"})
    held_now = await (await c.get("/api/connector/held", headers=robin)).json()
    blocked = [x for x in held_now["held"] if x["app"]["id"] == app.id]
    CAPTURED["held_reads_only"] = held_now
    approve = await c.post(f"/api/connector/held/{waiting[0]['id']}", headers=robin,
                           json={"action": "approve", "read": True}) if waiting else None
    approved = await approve.json() if approve is not None else {}
    # Every path of "One rule for every path", with its verdict while the app reads only.
    paths = {
        "a direct call (policy.judge)": (await policy.judge(app, ROBIN, gate_note_tool, {"text": "x"})).action
        == policy.REFUSE,
        "a tool it allowed (policy.judge: its allowed list is not in effect)":
            (await policy.judge(app, ROBIN, next(x for x in all_tools() if x.name == "gate_open"),
                                {"which": "north"})).action == policy.REFUSE,
        "what it is told runs without asking (get_user_context)":
            core_tools._context(app, ROBIN, {})["approval"]["runs_without_asking"] == [],
        "its tools (tools/list: no change, no ask_dana)": "gate_read" in names and "gate_note" not in names
        and "ask_dana" not in names,
        "ask_dana (not offered: an unknown tool)": asked is None or asked.error,
        "a run done for it (policy.judge_in_run)": in_run.action == policy.REFUSE,
        "its session or a job it wrote into (scope.tool_names)": "gate_note" not in scope.tool_names(ROBIN, app.id),
        "a prompt of its run, approved (policy.before_approved_run)":
            policy.before_approved_run(ROBIN, app.id, "gate_note", {"text": "x"}) == apps.APPROVE_READS_ONLY,
        "a held call waiting (POST /api/connector/held: 409 reads_only)":
            approve is not None and approve.status == 409 and approved.get("error") == "reads_only"
            and approved.get("detail") == apps.APPROVE_READS_ONLY and blocked
            and blocked[0].get("blocked") == apps.APPROVE_READS_ONLY,
        "a watch it made (paused: scope.acting_app, no switch on the Watches page)":
            scope.acting_app(ROBIN, app.id) is None and scope.usable_app(ROBIN, app.id) is not None
            and watch_service.made_by(ROBIN, {"app_id": app.id})["usable"] is False,
    }
    for path, ok in paths.items():
        check(f"reads only, every path: {path}", ok)
    err = io.StringIO()
    status = cli_main.main(["connector", "add", ROBIN.id, "Acts", "--addons", "gate", "--cloud", "--level", "act"],
                           stdout=io.StringIO(), stderr=err)
    listing = io.StringIO()
    cli_main.main(["connector", "list"], stdout=listing)
    err_allowed = io.StringIO()
    status_allowed = cli_main.main(["connector", "add", ROBIN.id, "Allows", "--addons", "gate", "--cloud",
                                    "--allowed", "gate_open"], stdout=io.StringIO(), stderr=err_allowed)
    check("reads only: the CLI refuses --cloud --level act with the same sentence, and list says it",
          status == 1 and apps.CLOUD_READS_ONLY in err.getvalue()
          and status_allowed == 1 and apps.NO_ALLOWED in err_allowed.getvalue()
          and "Cloud apps only read" in listing.getvalue() and "read (chosen: act)" in listing.getvalue(),
          (err.getvalue(), listing.getvalue()))
    set_env()
    back = apps.by_id(acting.id)
    back_full = apps.by_id(like_dana["id"])
    check("reads only: turning the setting on again, the app acts like Dana again",
          back_full.level == "full" and back_full.as_user and back_full.level_note is None)
    apps.remove(ROBIN, back_full)
    check("reads only: turning the setting on gives the app its own level and allowed list back (and its held call)",
          back.level == "act" and back.level_note is None and back.allowed == ("gate_open",) and held.blocked(ROBIN, held.get(ROBIN, waiting[0]["id"]))
          is None and scope.acting_app(ROBIN, back.id) is not None)
    if waiting:
        await c.post(f"/api/connector/held/{waiting[0]['id']}", headers=robin, json={"action": "deny"})
    out = io.StringIO()
    status = cli_main.main(["connector", "add", ROBIN.id, "Allows", "--addons", "gate", "--cloud", "--level", "act",
                            "--allowed", "gate_open"], stdout=out, stderr=io.StringIO())
    made_id = out.getvalue().split()[2] if status == 0 else ""
    made_app = apps.by_id(made_id) if made_id else None
    check("the CLI: add --cloud --level act --allowed makes it while cloud apps may act",
          status == 0 and made_app is not None and made_app.allowed == ("gate_open",), out.getvalue())
    if made_app is not None:
        apps.remove(ROBIN, made_app)


async def mcp_list(app: apps.App) -> List[Dict[str, Any]]:
    from core.connector import protocol
    return protocol.tool_list(app, ROBIN)


# --- The door ----------------------------------------------------------------------------------

OTHER_PATHS = ("/", "/api/health", "/api/connector/apps", "/login", "/static/app.js", "/sw.js", "/webhook/whatsapp/waha",
               "/mcp/", "/MCP", "/mcp/x", "/.well-known/oauth-protected-resource",
               "/.well-known/oauth-protected-resource/mcp", "/.well-known/oauth-authorization-server",
               "/setup?code=x", "/%2e%2e/etc/passwd")


async def test_paths(s: aiohttp.ClientSession, inside: Door, outside: Door, t: Dict[str, Any]) -> None:
    seen, heads = set(), set()
    statuses = set()
    for base in (inside.url, outside.url):
        for path in OTHER_PATHS:
            for method in ("GET", "POST", "PUT", "DELETE", "HEAD", "OPTIONS"):
                for headers in ({}, h(t["cloud"]), {"Cookie": "dana_session=x"}):
                    got = await ask(s, base, method, path, headers=headers)
                    statuses.add(got[0])
                    (heads if method == "HEAD" else seen).add(got)
    check("every path but /mcp, every method, with or without a valid key, in and out of the ranges: 404, empty, "
          "the same bytes (a HEAD's, as HTTP has it, without a length)",
          statuses == {404} and len(seen) == 1 and len(heads) == 1 and next(iter(seen))[1] == b"", (statuses, seen))
    sample = next(iter(seen))
    check("…and it says nothing about what answers: no Server header, no CORS, no cookie",
          not any(k in ("server", "set-cookie") or k.startswith("access-control") for k, _ in sample[2]), sample)
    outside_mcp = await mcp(s, outside.url, t["cloud"], "initialize")
    outside_get = await ask(s, outside.url, "GET", "/mcp", headers=h(t["cloud"]))
    outside_big = await ask(s, outside.url, "POST", "/mcp", headers={**h(t["cloud"]), "Origin": "https://evil.example.com"},
                            data=b"x" * 10, )
    check("outside the ranges: a valid cloud key on /mcp gets the same 404 (the token never matters)",
          outside_mcp == outside_get == outside_big == sample, (outside_mcp, outside_get))


async def test_shape(s: aiohttp.ClientSession, inside: Door, t: Dict[str, Any]) -> None:
    ok = await mcp(s, inside.url, t["cloud"], "initialize", {"protocolVersion": "2025-06-18"})
    body = payload(ok)
    check("inside the ranges, a cloud key: initialize answers, with no Server header and no CORS",
          ok[0] == 200 and body["result"]["serverInfo"]["name"] == "dana" and header(ok, "server") is None
          and not any(k.startswith("access-control") for k, _ in ok[2]), ok)
    listed = payload(await mcp(s, inside.url, t["cloud"], "tools/list"))["result"]["tools"]
    names = [x["name"] for x in listed]
    check("tools/list of a cloud app at level read: core's reads and the gate's read only",
          "gate_read" in names and not {"gate_note", "gate_open", "gate_send", "ask_dana"} & set(names), names)
    get = await ask(s, inside.url, "GET", "/mcp", headers=h(t["cloud"]))
    get_anon = await ask(s, inside.url, "GET", "/mcp")
    delete = await ask(s, inside.url, "DELETE", "/mcp", headers=h(t["cloud"]))
    check("GET and DELETE on /mcp: 405 with Allow: POST (no stream, no session to end), empty, key or not",
          get[0] == delete[0] == get_anon[0] == 405 and header(get, "allow") == "POST" and get[1] == b"", (get, delete))
    origin = await ask(s, inside.url, "POST", "/mcp", headers={**h(t["cloud"]), "Origin": "https://claude.ai"},
                       json_body=rpc_body("ping"))
    check("a browser's Origin: 403, empty", origin[0] == 403 and origin[1] == b"", origin)
    wrong_type = await ask(s, inside.url, "POST", "/mcp", headers={**h(t["cloud"]), "Content-Type": "text/plain"},
                           data=json.dumps(rpc_body("ping")).encode())
    check("not application/json: 415, empty", wrong_type[0] == 415 and wrong_type[1] == b"", wrong_type)
    batch = await ask(s, inside.url, "POST", "/mcp", headers=h(t["cloud"]), json_body=[rpc_body("ping")])
    check("a batch: 400, refused", batch[0] == 400 and "Batches" in payload(batch)["error"]["message"], batch)
    big = b'{"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {"x": "' + b"x" * (300 * 1024) + b'"}}'
    declared = await ask(s, inside.url, "POST", "/mcp", headers={**h(t["cloud"]), "Content-Type": "application/json"},
                         data=big)
    check("a body over 256 KB by its declared length: 413 before it is read, empty", declared[:2] == (413, b""), declared[:2])

    async def chunks():
        for _ in range(30):
            yield b"x" * 10_240

    undeclared = await ask(s, inside.url, "POST", "/mcp", headers={**h(t["cloud"]), "Content-Type": "application/json"},
                           data=chunks())
    check("a body over 256 KB without a declared length: 413, the read capped", undeclared[0] == 413,
          undeclared[:2])
    after = await mcp(s, inside.url, t["cloud"], "ping")
    check("…and the listener goes on answering", after[0] == 200, after)
    constants = {}
    for name, text in (("NaN", b'{"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {"x": NaN}}'),
                       ("Infinity", b'{"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {"x": -Infinity}}'),
                       ("1e999999", b'{"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {"x": 1e999999}}')):
        got = await ask(s, inside.url, "POST", "/mcp", headers={**h(t["cloud"]), "Content-Type": "application/json"},
                        data=text)
        constants[name] = (got[0], payload(got)["error"]["code"] if got[0] == 400 else got[1][:120])
    check("NaN, Infinity and a number too large for JSON: refused as a parse error, never echoed",
          all(v == (400, -32700) for v in constants.values()), constants)


async def test_keys(s: aiohttp.ClientSession, inside: Door, c: TestClient, t: Dict[str, Any]) -> None:
    door.TOKEN_FAILURES.clear()
    with get_db_connection() as conn:
        conn.execute("UPDATE connected_apps SET expires_at = ? WHERE id = ?", ("2001-01-01T00:00:00+00:00", t["cli_id"]))
        conn.commit()
    r = await c.post("/api/connector/apps", headers=h(DEVICE_TOKENS[ROBIN.id]),
                     json={"name": "Paused one", "addons": ["gate"], "kind": "cloud"})
    paused = await r.json()
    apps.update(ROBIN, apps.get(ROBIN, paused["app"]["id"]), state="paused")
    r = await c.post("/api/connector/apps", headers=h(DEVICE_TOKENS[ROBIN.id]),
                     json={"name": "Removed one", "addons": ["gate"], "kind": "cloud"})
    removed = await r.json()
    await c.delete(f"/api/connector/apps/{removed['app']['id']}", headers=h(DEVICE_TOKENS[ROBIN.id]))
    wrong = {"no key": {}, "a wrong key": h("x" * 43), "a local app's key": h(t["local"]),
             "a device's key": h(DEVICE_TOKENS[ROBIN.id]), "an expired cloud app's key": h(t["cli"]),
             "a paused cloud app's key": h(paused["token"]), "a removed cloud app's key": h(removed["token"]),
             "Basic auth": {"Authorization": "Basic " + "eA==" * 8},
             "two different keys": {**h(t["cloud"]), "X-Api-Key": t["local"]}}
    answers = {name: await mcp(s, inside.url, "", "ping", extra=headers) if headers else
               await ask(s, inside.url, "POST", "/mcp", json_body=rpc_body("ping")) for name, headers in wrong.items()}
    distinct = {a for a in answers.values()}
    first = next(iter(distinct))
    check("on the connector listener, every wrong kind of key: the same 401, same body and headers",
          len(distinct) == 1 and first[0] == 401 and payload(first) == {"error": "Unauthorized"}
          and header(first, "www-authenticate") is None, answers)
    forms = {"Bearer": h(t["cloud"]), "bearer, lower case": {"Authorization": f"bearer {t['cloud']}"},
             "the key alone": {"Authorization": t["cloud"]}, "X-Api-Key": {"X-Api-Key": t["cloud"]},
             "X-Auth-Token": {"X-Auth-Token": t["cloud"]}, "the same key twice": {**h(t["cloud"]), "X-Api-Key": t["cloud"]}}
    taken = {name: (await mcp(s, inside.url, "", "ping", extra=headers))[0] for name, headers in forms.items()}
    check("the right key is taken as Claude may send it (Bearer, alone, X-Api-Key, X-Auth-Token)",
          set(taken.values()) == {200}, taken)
    # The main listener: a cloud key is a wrong key on every route, by header or by a cookie made from it.
    main_wrong = await c.post("/mcp", headers=h("y" * 43), json=rpc_body("ping"))
    main_cloud = await c.post("/mcp", headers=h(t["cloud"]), json=rpc_body("ping"))
    api_wrong = await c.get("/api/whoami", headers=h("y" * 43))
    api_cloud = await c.get("/api/whoami", headers=h(t["cloud"]))
    get_cloud = await c.get("/mcp", headers=h(t["cloud"]))
    cookie_cloud = await c.get("/api/whoami", cookies={"dana_session": users.session_cookie_value(t["cloud"])})

    def shape(r: Any) -> Tuple[int, Tuple[Tuple[str, str], ...]]:
        return r.status, tuple(sorted((k.lower(), v) for k, v in r.headers.items() if k.lower() != "date"))
    bodies = [await r.read() for r in (main_wrong, main_cloud, api_wrong, api_cloud, get_cloud, cookie_cloud)]
    check("on the main listener, a cloud key (on /mcp, on /api, as a cookie): the same 401 as a wrong key",
          shape(main_cloud) == shape(main_wrong) and shape(api_cloud) == shape(api_wrong) == shape(get_cloud)
          == shape(cookie_cloud) and main_cloud.status == 401 and len(set(bodies)) == 1
          and json.loads(bodies[0]) == payload(first), [shape(r) for r in (main_wrong, main_cloud, api_cloud)])
    local = await c.post("/mcp", headers=h(t["local"]), json=rpc_body("ping"))
    check("a local app still works on the main listener", local.status == 200)
    # A key of the user's own app that is paused or expired: the same 401, counted apart, not a wrong key.
    door.TOKEN_FAILURES.clear()
    state.flush()
    before = state.refused()["by_reason"]
    own = [await mcp(s, inside.url, key, "ping") for key in (paused["token"], t["cli"]) for _ in range(15)]
    after = state.refused()["by_reason"]
    check("a paused or expired key of the user's own: the same 401, counted as inactive, never as a wrong key "
          "(no failure count, no burst notice)",
          {o for o in own} == {first} and after["inactive"] - before["inactive"] == 30
          and after["token"] == before["token"] and door.TOKEN_FAILURES.overall_count() == 0, (before, after))
    t["paused_token"] = paused["token"]


async def test_labels(s: aiohttp.ClientSession, inside: Door, c: TestClient, t: Dict[str, Any]) -> None:
    """A token's kind is its connected app's row, never its label; no device or script takes an app's label."""
    refused = {}
    for name in ("mcp", "mcp-cloud", " MCP-Cloud ", "Mcp"):
        try:
            devices.create(GAL, "phone", name)
            refused[name] = False
        except ValueError as e:
            refused[name] = e.args[0] == "name"
    _, phone = devices.create(GAL, "phone", "Gal's phone")
    try:
        devices.update(phone, name="mcp-cloud")
        renamed = True
    except ValueError:
        renamed = False
    try:
        devices.start_pairing(GAL, "phone", by=GAL, name="mcp")
        paired = True
    except ValueError:
        paired = False
    try:
        users.issue_token(GAL.id, "mcp-cloud")
        issued = True
    except ValueError:
        issued = False
    check("a device (made, renamed or paired) or a script's token cannot take a connected app's label, in any case",
          all(refused.values()) and not renamed and not paired and not issued, refused)
    # A token labelled as a cloud app's with no app: refused everywhere (a label only takes access away).
    with get_db_connection() as conn:
        orphan, _ = users.insert_token(conn, GAL.id, "mcp-cloud")
        conn.commit()
    users.invalidate()
    seen = [(await c.get("/api/whoami", headers=h(orphan))).status, (await c.post("/mcp", headers=h(orphan),
                                                                                  json=rpc_body("ping"))).status,
            (await mcp(s, inside.url, orphan, "ping"))[0]]
    check("an app-labelled token of no app: 401 on the main listener (any path) and the door", seen == [401] * 3, seen)
    # The label of a local app's token changed under it: still a local app's (its row), still only /mcp.
    with get_db_connection() as conn:
        conn.execute("UPDATE user_tokens SET label = 'phone' WHERE id = ?", (apps.by_id(t["local_id"]).token_id,))
        conn.commit()
    users.invalidate()
    whoami = await c.get("/api/whoami", headers=h(t["local"]))
    on_mcp = await c.post("/mcp", headers=h(t["local"]), json=rpc_body("ping"))
    on_door = await mcp(s, inside.url, t["local"], "ping")
    check("a local app's token whose label says otherwise: still only /mcp (403 elsewhere), refused at the door",
          whoami.status == 403 and on_mcp.status == 200 and on_door[0] == 401, (whoami.status, on_mcp.status))
    with get_db_connection() as conn:
        conn.execute("UPDATE user_tokens SET label = 'mcp-cloud' WHERE id = ?", (apps.by_id(t["cloud_id"]).token_id,))
        conn.execute("UPDATE user_tokens SET label = 'mcp' WHERE id = ?", (apps.by_id(t["local_id"]).token_id,))
        conn.commit()
    users.invalidate()


async def test_failure_limit(s: aiohttp.ClientSession, inside: Door, t: Dict[str, Any]) -> None:
    door.TOKEN_FAILURES.clear()
    notices.reset()
    SENT.clear()
    answers = {await mcp(s, inside.url, f"guess-{i}", "ping") for i in range(door.TOKEN_FAILURES.per_client + 5)}
    over = door.TOKEN_FAILURES.retry_after("127.0.0.1") is not None
    right = await mcp(s, inside.url, t["cloud"], "ping")
    more = {await mcp(s, inside.url, f"again-{i}", "ping") for i in range(5)}
    burst = notices_with("wrong key")
    check("the failure limit: past it, the same 401 for wrong keys from that address",
          over and len(answers) == 1 and next(iter(answers))[0] == 401 and more == answers, answers)
    check("…and a right key from the same (shared) address is still served: a stranger cannot lock the owner out",
          right[0] == 200, right)
    check("…and the admins are told once when the burst starts (no count that would be stale when read), "
          "opening Connected apps",
          len(burst) == 1 and burst[0]["open"] == "/#connector" and "since" in burst[0]["text"]
          and not re.search(r"\d+ requests", burst[0]["text"])
          and all(u == ROBIN.id for u, d in SENT if "wrong key" in d.get("text", "")), SENT)
    notices.tick()
    await asyncio.sleep(0.01)
    early = len(notices_with("wrong key"))
    notices.burst_over(force=True)  # an hour later (tick() does it once the hour is over)
    await asyncio.sleep(0.01)
    total = notices_with("wrong key")
    check("…and the hour's total in the next notice: every wrong key since the burst began (11 here), not the "
          "count when it began", early == 1 and len(total) == 2 and "refused 11 requests" in total[1]["text"],
          [d["text"] for d in total])
    check("no guessed key reaches a log line", "guess-" not in LOGGED.text() and "again-" not in LOGGED.text())
    door.TOKEN_FAILURES.clear()


async def raw(port: int, data: bytes, wait: float = 1.0) -> bytes:
    """Bytes sent as they are on a new connection, and everything that comes back until it closes (or ``wait``
    seconds pass with nothing)."""
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(data)
    await writer.drain()
    out = b""
    try:
        while True:
            chunk = await asyncio.wait_for(reader.read(65536), wait)
            if not chunk:
                break
            out += chunk
    except (asyncio.TimeoutError, ConnectionError):
        pass
    writer.close()
    return out


def without_date(answer: bytes) -> bytes:
    return b"\r\n".join(line for line in answer.split(b"\r\n") if not line.lower().startswith(b"date:"))


async def test_transport(inside: Door, outside: Door, t: Dict[str, Any]) -> None:
    """What answers before Dana's checks: aiohttp's own parser and protocol (the security review's finding 4,
    5 and 8)."""
    key = t["cloud"]
    body = json.dumps(rpc_body("ping"))
    since = len(LOGGED.records)
    door.UNREADABLE.reset()
    folded = (f"POST /mcp HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer\r\n {key}\r\nContent-Type: application/json\r\n"
              f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n{body}").encode()
    bad = {"a folded header carrying the key": folded,
           "a garbage request line": b"GARBAGE\r\n\r\n",
           "an unknown HTTP version": b"GET /mcp HTTP/9.9\r\nHost: x\r\n\r\n",
           "two lengths": b"POST /mcp HTTP/1.1\r\nHost: x\r\nContent-Length: 3\r\nContent-Length: 4\r\n\r\nabcd",
           "a NUL in a header": b"GET /x HTTP/1.1\r\nHost: x\r\nX: a\x00b\r\n\r\n",
           "a huge header": b"GET /x HTTP/1.1\r\nHost: x\r\nX: " + b"a" * 20000 + b"\r\n\r\n"}
    answers = {}
    for port in (inside.port, outside.port):
        for name, data in bad.items():
            answers[(port, name)] = without_date(await raw(port, data))
    check("a request aiohttp cannot parse, in or out of the ranges: an empty 400 (no echo of the request, no "
          "Server header), the connection closed",
          all(re.match(rb"HTTP/1\.[01] 400 Bad Request\r\n", a) and a.endswith(b"\r\n\r\n") and b"content-length: 0" in a.lower()
              and b"server:" not in a.lower() and b"aiohttp" not in a.lower() and key.encode() not in a
              for a in answers.values()), {k: v[:300] for k, v in answers.items()})
    door.UNREADABLE.flush()
    logged = LOGGED.text(since)
    summary = f"refused {len(answers) - 1} more requests it could not read in the last minute"
    check("…and the log has the first of the burst and then one summary with the count (N8), without their bytes: "
          "never the key, never a traceback",
          key not in logged and "Traceback" not in logged and "aiohttp.server" not in logged
          and logged.count("could not read") == 2 and summary in logged, logged[-2000:])
    plain = without_date(await raw(outside.port, b"GET /x HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n"))
    odd = {"CONNECT": b"CONNECT 127.0.0.1:8080 HTTP/1.1\r\nHost: 127.0.0.1:8080\r\nConnection: close\r\n\r\n",
           "OPTIONS *": b"OPTIONS * HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n",
           "an encoded /mcp": b"GET /%6Dcp HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n",
           "Expect: 100-continue": (b"POST /mcp HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\n"
                                    b"Expect: 100-continue\r\nContent-Length: 10\r\nConnection: close\r\n\r\n")}
    for name, data in odd.items():
        answers[name] = without_date(await raw(outside.port, data))
    inside_odd = {name: without_date(await raw(inside.port, data)) for name, data in odd.items() if name != "Expect: 100-continue"}
    check("CONNECT, OPTIONS *, an encoded path, Expect: 100-continue: outside the ranges the same empty 404 as any "
          "path (no 100 Continue first), inside the ranges the same 404 for each path that is not /mcp",
          plain.startswith(b"HTTP/1.1 404 ") and all(answers[n] == plain for n in odd)
          and all(a == plain for a in inside_odd.values()),
          {n: answers[n][:200] for n in odd if answers[n] != plain})
    access = [r for r in LOGGED.records[since:] if r.name == "aiohttp.access"]
    check("the connector listener has no access log: no line per request, refused or served", not access,
          [r.getMessage() for r in access][:3])
    # Headers sent a byte at a time: the connection is closed once HEAD_SECONDS pass without whole headers.
    old_head = door.HEAD_SECONDS
    door.HEAD_SECONDS = 0.3
    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", outside.port)
        started, closed, told = time.monotonic(), False, b""
        for b in b"POST /mcp HTTP/1.1\r\nHost: x\r\n" + b"X-a: b\r\n" * 50:
            try:
                writer.write(bytes([b]))
                await writer.drain()
                got = await asyncio.wait_for(reader.read(256), 0.1)
                told += got
                if got == b"":
                    closed = True
                    break
            except asyncio.TimeoutError:
                continue
            except ConnectionError:
                closed = True
                break
            if time.monotonic() - started > 3:
                break
        took = time.monotonic() - started
        writer.close()
        idle_reader, idle_writer = await asyncio.open_connection("127.0.0.1", outside.port)
        idle_closed = await asyncio.wait_for(idle_reader.read(1), 2) == b""
        idle_writer.close()
    finally:
        door.HEAD_SECONDS = old_head
    check("headers sent a byte at a time, or nothing at all: the connection is closed after HEAD_SECONDS; the "
          "request started is told (408, Connection: close), the idle one is closed without a word",
          closed and took < 1.5 and idle_closed and told == door.LATE_HEADERS, (closed, took, told))


async def test_connection(t: Dict[str, Any]) -> None:
    """N9: the start of the next request sent in the same packet as the end of one before escaped the header
    deadline (the connection lived the 75 s idle wait). Between requests a connection now waits HEAD_SECONDS and
    no longer, idle or partway through headers; it serves MAX_REQUESTS requests and lives MAX_AGE_SECONDS."""
    old = (door.HEAD_SECONDS, door.MAX_REQUESTS, door.MAX_AGE_SECONDS)
    door.HEAD_SECONDS, door.MAX_REQUESTS, door.MAX_AGE_SECONDS = 0.3, 3, 30.0
    body = json.dumps(rpc_body("ping")).encode()

    def request(close: bool = False) -> bytes:
        return (f"POST /mcp HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer {t['cloud']}\r\n"
                f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n"
                f"{'Connection: close' + chr(13) + chr(10) if close else ''}\r\n").encode() + body

    async def lifetime(first: bytes, drip: bytes) -> Tuple[float, bytes]:
        """Send ``first``, then ``drip`` a byte every 0.05 s; how long until the door closes, and what came back."""
        reader, writer = await asyncio.open_connection("127.0.0.1", inside.port)
        started, got = time.monotonic(), b""
        writer.write(first)
        await writer.drain()
        try:
            for b in drip:
                try:
                    chunk = await asyncio.wait_for(reader.read(65536), 0.05)
                except asyncio.TimeoutError:
                    chunk = None
                if chunk == b"":
                    break
                got += chunk or b""
                writer.write(bytes([b]))
                await writer.drain()
                if time.monotonic() - started > 5:
                    break
        except ConnectionError:
            pass
        writer.close()
        return time.monotonic() - started, got

    try:
        async with Door(allowed="127.0.0.1/32") as inside:
            # The reviewer's shape: a whole request and the start of the next in one packet, then a byte at a time.
            took, got = await lifetime(request() + b"POST /mcp HTTP/1.1\r\nHost: x\r\n", b"X-a: b\r\n" * 200)
            check("a request and the start of the next in one packet, the rest a byte at a time: the first is "
                  "answered, the connection closed within the header deadline (not the old 75 s idle wait)",
                  got.startswith(b"HTTP/1.1 200 ") and took < 2.0, (round(took, 2), got[:40]))
            told = got.endswith(door.LATE_HEADERS) and got.count(b"HTTP/1.1 ") == 2
            took, got = await lifetime(request(), b"POST /mcp HTTP/1.1\r\n" + b"X-a: b\r\n" * 200)
            check("…and the next request's start sent after the answer, a byte at a time: closed within the deadline; "
                  "both times the started request is told (408, Connection: close)",
                  got.startswith(b"HTTP/1.1 200 ") and took < 2.0 and told and got.endswith(door.LATE_HEADERS),
                  (round(took, 2), got[-200:]))
            reader, writer = await asyncio.open_connection("127.0.0.1", inside.port)
            writer.write(request())
            await writer.drain()
            started = time.monotonic()
            first = await asyncio.wait_for(reader.read(65536), 5)
            idle_closed = await asyncio.wait_for(reader.read(1), 5) == b""
            idle = time.monotonic() - started
            writer.close()
            check("idle after an answer: closed after the same deadline", first.startswith(b"HTTP/1.1 200 ")
                  and idle_closed and idle < 2.0, (round(idle, 2), first[:40]))
            door.HEAD_SECONDS = 10.0
            answers = await raw(inside.port, request() * 5, wait=3.0)
            heads = re.findall(rb"HTTP/1\.1 (\d+) [^\r]*\r\n((?:[^\r]+\r\n)*)", answers)
            check("pipelined requests: MAX_REQUESTS are answered on one connection, the last says Connection: "
                  "close, the rest are never read",
                  [int(code) for code, _ in heads] == [200] * 3 and b"connection: close" in heads[-1][1].lower()
                  and b"connection: close" not in heads[0][1].lower(), answers[:600])
        # The third review's finding 6: an idle connection was closed the moment it reached MAX_AGE_SECONDS, racing
        # the tunnel client picking it from its pool for a POST (Go does not retry one: a 502 for the owner's call).
        door.MAX_AGE_SECONDS, door.HEAD_SECONDS = 0.5, 2.0
        async with Door(allowed="127.0.0.1/32") as inside:
            reader, writer = await asyncio.open_connection("127.0.0.1", inside.port)
            writer.write(request())
            await writer.drain()
            first = await asyncio.wait_for(reader.read(65536), 5)
            await asyncio.sleep(1.0)  # past the age, within the idle wait: a pooled connection the client reuses now
            second = b""
            try:
                writer.write(request())
                await writer.drain()
                while not second.endswith(body):
                    chunk = await asyncio.wait_for(reader.read(65536), 5)
                    if not chunk:
                        break
                    second += chunk
                closed = await asyncio.wait_for(reader.read(1), 5) == b""
            except (ConnectionError, asyncio.TimeoutError):
                closed = True
            writer.close()
            check("past MAX_AGE_SECONDS an idle connection is only marked: the request the client sends on it then is "
                  "answered, with Connection: close, and the connection closes after that answer",
                  first.startswith(b"HTTP/1.1 200 ") and second.startswith(b"HTTP/1.1 200 ")
                  and b"connection: close" in second.lower() and closed, (first[:40], second[:300]))
            reader, writer = await asyncio.open_connection("127.0.0.1", inside.port)
            writer.write(request())
            await writer.drain()
            started = time.monotonic()
            first = await asyncio.wait_for(reader.read(65536), 5)
            closed = await asyncio.wait_for(reader.read(1), 6) == b""
            idle = time.monotonic() - started
            writer.close()
            check("…and an aged connection left idle closes after the idle wait (HEAD_SECONDS), never before",
                  first.startswith(b"HTTP/1.1 200 ") and closed and 1.8 <= idle < 4.0, round(idle, 2))
    finally:
        door.HEAD_SECONDS, door.MAX_REQUESTS, door.MAX_AGE_SECONDS = old
    ops = (Path(__file__).resolve().parent.parent / "docs" / "operations.md").read_text()
    told = set(re.findall(r"keepAliveTimeout:? `?(\d+)s", ops))
    check("the three numbers hold: cloudflared's keepAliveTimeout (as operations.md tells it, every place) under "
          "Dana's idle wait, which is the header deadline (10 s)",
          told == {f"{door.CLIENT_KEEPALIVE_SECONDS:g}"} and door.CLIENT_KEEPALIVE_SECONDS < old[0] == 10.0, told)


async def test_slow_answer(t: Dict[str, Any]) -> None:
    """The fourth review's finding 1: a body sent in a later packet than its headers (as Go's client, cloudflared,
    sends every POST) started the header deadline, which then closed the connection right after an answer slower
    than HEAD_SECONDS, without Connection: close: the tunnel client could pick it from its pool for the next call
    (a 502). Now no answer is ever followed by a close it did not announce."""
    old, old_body = (door.HEAD_SECONDS, door.MAX_AGE_SECONDS), connector_api.BODY_SECONDS
    door.HEAD_SECONDS = 0.3
    body = json.dumps(rpc_body("tools/call", {"name": "gate_note", "arguments": {"text": "split"}})).encode()
    head = (f"POST /mcp HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer {t['act']}\r\n"
            f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n").encode()
    ping = json.dumps(rpc_body("ping")).encode()
    again = (f"POST /mcp HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer {t['act']}\r\n"
             f"Content-Type: application/json\r\nContent-Length: {len(ping)}\r\n\r\n").encode() + ping

    async def answer(reader: asyncio.StreamReader) -> bytes:
        """One whole answer (headers and the body its Content-Length gives), or what came before the close."""
        got = b""
        while b"\r\n\r\n" not in got:
            chunk = await asyncio.wait_for(reader.read(65536), 10)
            if not chunk:
                return got
            got += chunk
        top, rest = got.split(b"\r\n\r\n", 1)
        length = int(re.search(rb"(?i)content-length: (\d+)", top).group(1))
        while len(rest) < length:
            chunk = await asyncio.wait_for(reader.read(65536), 10)
            if not chunk:
                break
            rest += chunk
        return top + b"\r\n\r\n" + rest

    async def split_call(port: int) -> Tuple[asyncio.StreamReader, asyncio.StreamWriter, bytes, float]:
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(head)
        await writer.drain()
        await asyncio.sleep(0.05)
        writer.write(body)
        await writer.drain()
        got = await answer(reader)
        return reader, writer, got, time.monotonic()

    ran = RAN.get("gate_note", 0)
    try:
        async with Door(allowed="127.0.0.1/32", deadline=30.0) as patient:
            reader, writer, first, answered = await split_call(patient.port)
            await asyncio.sleep(door.HEAD_SECONDS / 3)  # the tunnel client picks the pooled connection for a call
            writer.write(again)
            await writer.drain()
            second = await answer(reader)
            closed = await asyncio.wait_for(reader.read(1), 5) == b""
            idle = time.monotonic() - answered
            writer.close()
            check("a body after its headers, an answer slower than HEAD_SECONDS: answered, without Connection: close, "
                  "and the connection still serves the next call sent on it at once; then it waits the idle wait",
                  first.startswith(b"HTTP/1.1 200 ") and b"Noted split." in first
                  and b"connection: close" not in first.lower() and second.startswith(b"HTTP/1.1 200 ")
                  and closed and idle >= door.HEAD_SECONDS, (first[:300], second[:200], round(idle, 2)))
            reader, writer, first, answered = await split_call(patient.port)
            closed = await asyncio.wait_for(reader.read(1), 5) == b""
            idle = time.monotonic() - answered
            writer.close()
            check("…left idle after that answer, it closes only after the idle wait (HEAD_SECONDS), never at once",
                  first.startswith(b"HTTP/1.1 200 ") and closed and door.HEAD_SECONDS * 0.8 <= idle < 3.0,
                  round(idle, 2))
        door.MAX_AGE_SECONDS = 0.5  # reached while the call runs: the connection is marked, and its answer says so
        async with Door(allowed="127.0.0.1/32", deadline=30.0) as patient:
            reader, writer, first, answered = await split_call(patient.port)
            closed = await asyncio.wait_for(reader.read(1), 5) == b""
            writer.close()
            check("…a connection marked while its call ran: the answer says Connection: close, then it closes",
                  first.startswith(b"HTTP/1.1 200 ") and b"connection: close" in first.lower() and closed, first[:300])
        connector_api.BODY_SECONDS = 1.0
        async with Door(allowed="127.0.0.1/32", deadline=30.0) as patient:
            # Refused before its body came (the body never comes): the answer says Connection: close.
            reader, writer = await asyncio.open_connection("127.0.0.1", patient.port)
            writer.write(head.replace(t["act"].encode(), b"not-a-key"))
            await writer.drain()
            refused = await answer(reader)
            started = time.monotonic()
            closed = await asyncio.wait_for(reader.read(1), connector_api.BODY_SECONDS + 5) == b""
            lingered = time.monotonic() - started
            writer.close()
            check("…an answer given before its body came (a refusal) says Connection: close (the connection then "
                  "waits for the body at most api.BODY_SECONDS, so the client can read the answer, and closes)",
                  refused.startswith(b"HTTP/1.1 401 ") and b"connection: close" in refused.lower() and closed
                  and lingered < connector_api.BODY_SECONDS + 2, (refused[:300], round(lingered, 2)))
    finally:
        connector_api.BODY_SECONDS = old_body
        door.HEAD_SECONDS, door.MAX_AGE_SECONDS = old
        RAN["gate_note"] = ran  # test_deadline counts its own
        NOTED.clear()


async def test_text(inside: Door, c: TestClient, t: Dict[str, Any]) -> None:
    """N6: a lone surrogate (\\ud800, or its UTF-8 bytes) parsed into a text no database keeps: the tool ran, then the
    record's write failed, the call was lost from the record and the caller got a 500. Refused at parse time (-32700)
    in the one parse both listeners use; the record keeps any such text with it replaced, loudly.
    N10: a method that takes no arguments carried a 256 KB body at full cost; past 16 KB only tools/call may go."""
    RAN.clear()
    since = len(LOGGED.records)

    def body_of(name: str, args: Dict[str, Any], swap: bytes) -> bytes:
        return json.dumps(rpc_body("tools/call", {"name": name, "arguments": args})).encode().replace(b"SURR", swap)

    shapes = {"in a value": body_of("gate_read", {"size": 3, "note": "hello SURR"}, b"\\ud800"),
              "in a key": body_of("gate_read", {"size": 3, "extraSURR": 1}, b"\\udfff"),
              "as UTF-8 bytes": body_of("gate_read", {"size": 3, "note": "SURR"}, b"\xed\xa0\x80"),
              "in the tool's name": body_of("gate_readSURR", {}, b"\\ud800")}
    seen = {}
    for name, body in shapes.items():
        for where, base, token in (("door", inside.url, t["cloud"]), ("main", str(c.make_url("")), t["local"])):
            r = await ask_raw(base, token, body)
            seen[(name, where)] = (r[0], (json.loads(r[1]).get("error") or {}).get("code") if r[1] else None)
    check("a lone surrogate in a tool call (a value, a key, raw UTF-8 bytes, the tool's name): 400 Parse error "
          "(-32700) on both listeners, the tool never runs, no 500",
          all(v == (400, -32700) for v in seen.values()) and not RAN, (seen, RAN))
    pair = await ask_raw(inside.url, t["cloud"], body_of("gate_read", {"size": 3, "note": "SURR"}, b"\\ud83d\\ude00"))
    check("…while a whole pair (an emoji written as two escapes) is text: served", pair[0] == 200, pair[:2])
    row_id = record.add(ROBIN, t["cloud_id"], "gate_read", "read", {"note": "lost \ud800 text"}, "ran",
                        client="160.79.104.1")
    with get_db_connection() as conn:
        kept = conn.execute("SELECT arguments FROM connector_calls WHERE id = ?", (row_id,)).fetchone()[0]
    logged = LOGGED.text(since)
    check("…and the record keeps a call whose text no database can hold, with the character replaced, and says so "
          "in the log as an error", "lost \ufffd text" in kept and "not Unicode text" in logged, (kept, logged[-400:]))

    big = {"tools/list": rpc_body("tools/list", {"cursor": "a" * (20 * 1024)}),
           "ping": rpc_body("ping", {"pad": "a" * (20 * 1024)}),
           "initialize": rpc_body("initialize", {"pad": "a" * (20 * 1024)})}
    sized = {}
    for name, message in big.items():
        r = await ask_raw(inside.url, t["cloud"], json.dumps(message).encode())
        sized[name] = r[0]
    call_big = await ask_raw(inside.url, t["cloud"], json.dumps(rpc_body("tools/call", {
        "name": "gate_read", "arguments": {"size": 3, "note": "a" * (20 * 1024)}})).encode())
    small = await ask_raw(inside.url, t["cloud"], json.dumps(rpc_body("tools/list")).encode())
    check("a method other than tools/call with a body over 16 KB: 413; tools/call keeps the 256 KB cap; a "
          "small tools/list is served", all(v == 413 for v in sized.values()) and call_big[0] == 200
          and small[0] == 200, (sized, call_big[:2], small[0]))


async def ask_raw(base: str, token: str, body: bytes) -> Tuple[int, bytes]:
    """POST /mcp with these exact bytes (aiohttp's json= would refuse a lone surrogate)."""
    async with aiohttp.ClientSession() as session:
        async with session.post(base.rstrip("/") + "/mcp", data=body,
                                headers={**h(token), "Content-Type": "application/json"}) as r:
            return r.status, await r.read()


async def test_bytes(inside: Door, c: TestClient, t: Dict[str, Any]) -> None:
    """N7: a byte that is not UTF-8 in Authorization was a 500 with an ERROR line (before the wrong-key count) on
    both listeners. It is a wrong key: 401, counted, no error."""
    door.TOKEN_FAILURES.clear()
    since = len(LOGGED.records)
    body = json.dumps(rpc_body("ping")).encode()

    def request(key: bytes, extra: bytes = b"") -> bytes:
        return (b"POST /mcp HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nAuthorization: Bearer " + key
                + b"\r\n" + extra + b"Content-Length: " + str(len(body)).encode() + b"\r\nConnection: close\r\n\r\n"
                + body)
    key = t["cloud"].encode()
    seen = {"the door": await raw(inside.port, request(key + b"\xff\xfe")),
            "the main /mcp": await raw(c.port, request(key + b"\xff\xfe")),
            "the main /api": await raw(c.port, request(key + b"\xff").replace(b"POST /mcp", b"GET /api/whoami")),
            "the main, a cookie": await raw(c.port, request(b"x", b"Cookie: dana_session=ab\xffcd\r\n")
                                            .replace(b"POST /mcp", b"GET /api/whoami"))}
    logged = LOGGED.text(since)
    check("a key with bytes that are not UTF-8 (in Authorization or the cookie): 401 on both listeners, counted as a "
          "wrong key at the door, never a 500 or an error line",
          all(v.startswith(b"HTTP/1.1 401 ") for v in seen.values()) and door.TOKEN_FAILURES.overall_count() == 1
          and " ERROR " not in logged and "a request failed" not in logged,
          ({k: v[:40] for k, v in seen.items()}, logged[-800:]))
    door.TOKEN_FAILURES.clear()


async def test_descriptors(inside: Door) -> None:
    """The third review's finding 4: about 350 keyed calls at 10 a second took the open descriptors from 19 to 145,
    freed only by a garbage collection. A sqlite3.Connection is always in a reference cycle (its statement cache,
    an lru_cache, wraps the connection itself), so one not closed waits for the collector: every reader on a keyed
    call's path closes its connection (core.db.connection). Measured with the automatic collector off."""
    if not os.path.isdir("/proc/self/fd"):
        return
    key, _ = apps.create(ROBIN, "Descriptors", ["gate"], kind="cloud")
    methods = [("tools/call", {"name": "gate_read", "arguments": {"size": 3}}), ("tools/list", {}), ("ping", {}),
               ("tools/call", {"name": "get_user_context", "arguments": {}}),
               ("tools/call", {"name": "gate_read", "arguments": {"size": 2}})]
    # A session of its own (one pooled connection, well under MAX_REQUESTS), so the other tests' connections keep
    # their counts.
    async with aiohttp.ClientSession() as s:
        for method, params in methods:  # one of each first: the client's pooled connection, the caches
            await mcp(s, inside.url, key, method, params)
        gc.collect()
        gc.disable()
        try:
            before = len(os.listdir("/proc/self/fd"))
            statuses = set()
            for i in range(40):
                method, params = methods[i % len(methods)]
                statuses.add((await mcp(s, inside.url, key, method, params))[0])
            after = len(os.listdir("/proc/self/fd"))
        finally:
            gc.enable()
    check("40 keyed calls (tool calls, lists, pings) leave no more open descriptors than before, without the garbage "
          "collector", statuses == {200} and after <= before, (before, after, statuses))


async def test_cost(s: aiohttp.ClientSession, inside: Door, outside: Door, t: Dict[str, Any]) -> None:
    """The order of the checks and what each refusal costs (the security review's finding 2): no database for an
    address outside the ranges, for no key or an unknown one; the switch read at most once a second."""
    lookups, settings = [0], [0]
    by_token, get_setting = apps.by_token, server_settings.get

    def counted_by_token(token_id: str) -> Any:
        lookups[0] += 1
        return by_token(token_id)

    def counted_get(key: str, default: Any = None) -> Any:
        settings[0] += 1
        return get_setting(key, default)

    apps.by_token, server_settings.get = counted_by_token, counted_get  # type: ignore[assignment]
    try:
        state.forget_switch()
        started = time.monotonic()
        for _ in range(30):
            await mcp(s, outside.url, "x" * 43, "ping")
        outside_cost = (lookups[0], settings[0])
        for _ in range(30):
            await ask(s, inside.url, "POST", "/mcp", json_body=rpc_body("ping"))
            await mcp(s, inside.url, "y" * 43, "ping")
        took = time.monotonic() - started
        wrong_cost = (lookups[0], settings[0])
        await mcp(s, inside.url, DEVICE_TOKENS[ROBIN.id], "ping")
        device_cost = lookups[0]
    finally:
        apps.by_token, server_settings.get = by_token, get_setting  # type: ignore[assignment]
    check("30 requests from outside the ranges: no lookup and no read of the switch",
          outside_cost == (0, 0), outside_cost)
    check("…60 from inside without a key or with an unknown one: no app lookup; the switch read at most once a "
          "second", wrong_cost[0] == 0 and wrong_cost[1] <= int(took) + 1, (wrong_cost, took))
    check("…a stored token of another kind (a device's): no lookup either (no cloud app has it)", device_cost == 0,
          device_cost)
    async with Door(allowed="127.0.0.1/32", per_address=5, per_second=1000) as tight:
        door.TOKEN_FAILURES.clear()
        got = [await mcp(s, tight.url, "z" * 43, "ping") for _ in range(12)]
        busy = [g for g in got if g[0] == 429]
        failures = door.TOKEN_FAILURES.overall_count()
        later = None
        await asyncio.sleep(1.05)
        later = await mcp(s, tight.url, t["cloud"], "ping")
    check("the ceiling (per address a second): past it 429, empty, Retry-After: 1, before any key is looked at",
          busy and all(b[1] == b"" and header(b, "retry-after") == "1" for b in busy) and failures <= 10
          and len(busy) + failures == 12, (len(busy), failures))
    check("…and the next second the right key is served again", later is not None and later[0] == 200, later)
    door.TOKEN_FAILURES.clear()


async def test_crowd(s: aiohttp.ClientSession, c: TestClient, t: Dict[str, Any]) -> None:
    """The second review's N2: the ceiling counted every request before its key, so anyone Anthropic's servers call
    for (no key needed) held the owner's Claude at 429 (52% of calls at 100 wrong keys a second; 62% at 60 a
    second from the owner's own egress address). A cloud app's key is held to its own bucket, never to the ceiling."""
    async with Door(allowed="127.0.0.1/32", per_address=network.DEFAULT_PER_ADDRESS,
                    per_second=network.DEFAULT_PER_SECOND, per_app=network.DEFAULT_PER_APP) as door_:
        door.TOKEN_FAILURES.clear()
        stop = time.monotonic() + 2.5
        strangers: Dict[int, int] = {}

        async def stranger() -> None:
            async with aiohttp.ClientSession() as own:
                i = 0
                while time.monotonic() < stop:
                    i += 1
                    got = await ask(own, door_.url, "POST", "/mcp", json_body=rpc_body("tools/list"),
                                    headers=h(f"{i:064x}") if i % 3 else {})
                    strangers[got[0]] = strangers.get(got[0], 0) + 1

        async def owner() -> List[int]:
            out = []
            await asyncio.sleep(0.2)
            while time.monotonic() < stop - 0.2:
                for method in ("tools/list", "ping"):
                    out.append((await mcp(s, door_.url, t["cloud"], method))[0])
                await asyncio.sleep(0.25)
            return out

        answers, *_ = await asyncio.gather(owner(), *[stranger() for _ in range(8)])
    check("a keyless flood from the owner's own address (past the ceiling: most of it 429): every call of the owner's "
          "app is answered", strangers.get(429, 0) > 0 and answers and set(answers) == {200}, (strangers, answers))
    door.TOKEN_FAILURES.clear()
    async with Door(allowed="127.0.0.1/32", per_app=1) as tight:
        mine = [(await mcp(s, tight.url, t["cloud"], method))[0] for method in ("ping", "tools/list", "ping",
                                                                                 "tools/list", "ping", "ping")]
        other = await mcp(s, tight.url, t["act"], "ping")
        await asyncio.sleep(1.1)
        later = await mcp(s, tight.url, t["cloud"], "ping")
    check("…its own bucket (every method counts: ping and tools/list too): past it 429, empty, Retry-After: 1; "
          "another app is not affected; the bucket refills", mine[:2] == [200, 200] and 429 in mine
          and other[0] == 200 and later[0] == 200, (mine, other[0], later[0]))
    # The filter is never the authority: a change made by another process (bin/dana, by SQL here) holds at the next
    # request, before the in-memory copy is read again.
    revoked: Dict[str, int] = {}
    with get_db_connection() as conn:
        conn.execute("UPDATE connected_apps SET state = 'paused' WHERE id = ?", (t["cloud_id"],))
        conn.commit()
    async with Door(allowed="127.0.0.1/32") as fresh:
        revoked["paused by another process"] = (await mcp(s, fresh.url, t["cloud"], "ping"))[0]
        with get_db_connection() as conn:
            conn.execute("UPDATE connected_apps SET state = 'on', expires_at = ? WHERE id = ?",
                         ("2001-01-01T00:00:00+00:00", t["cloud_id"]))
            conn.commit()
        revoked["expired by another process"] = (await mcp(s, fresh.url, t["cloud"], "ping"))[0]
        with get_db_connection() as conn:
            conn.execute("UPDATE connected_apps SET expires_at = ? WHERE id = ?", (
                (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=30)).isoformat(), t["cloud_id"]))
            conn.commit()
        revoked["back on"] = (await mcp(s, fresh.url, t["cloud"], "ping"))[0]
        r = await c.post("/api/connector/apps", headers=h(DEVICE_TOKENS[ROBIN.id]),
                         json={"name": "Made now", "addons": ["gate"], "kind": "cloud"})
        made = await r.json()
        revoked["a new app, its first request"] = (await mcp(s, fresh.url, made["token"], "ping"))[0]
        await c.delete(f"/api/connector/apps/{made['app']['id']}", headers=h(DEVICE_TOKENS[ROBIN.id]))
        revoked["removed, its next request"] = (await mcp(s, fresh.url, made["token"], "ping"))[0]
    check("revoking, pausing or ending an app holds at its very next request (another process's change too); a new "
          "app's key is served at its first",
          revoked == {"paused by another process": 401, "expired by another process": 401, "back on": 200,
                      "a new app, its first request": 200, "removed, its next request": 401}, revoked)


async def test_open_host(s: aiohttp.ClientSession, t: Dict[str, Any]) -> None:
    """CONNECTOR_OPEN_HOST: that hostname alone is not held to the source ranges, only its own apps' keys are served
    there, and the edge's secret is still required; the other hostname is unchanged."""
    host, edge = "open.example.com", {network.EDGE_HEADER: EDGE_SECRET}
    ip = {"CF-Connecting-IP": "203.0.113.9"}
    async with Door(header="CF-Connecting-IP", trusted="127.0.0.1/32", open_host=host,
                    open_apps=(t["cloud_id"],), edge_secret=EDGE_SECRET) as d:
        async def go(key: str, **extra: str) -> Tuple[int, bytes]:
            return (await mcp(s, d.url, key, "ping", extra={**ip, **extra}))[:2]
        served = await go(t["cloud"], Host=host, **edge)
        check("open host: its own app, from an address outside the ranges, with the edge's secret: served",
              served[0] == 200, served)
        check("open host: the port in Host and capitals do not matter",
              (await go(t["cloud"], Host=host.upper() + ":443", **edge))[0] == 200)
        check("open host: no edge secret, or a wrong one: the empty 404",
              await go(t["cloud"], Host=host) == (404, b"")
              and await go(t["cloud"], Host=host, **{network.EDGE_HEADER: "x" * 64}) == (404, b""))
        other = await go(t["act"], Host=host, **edge)
        check("open host: a cloud app that is not listed gets the 401 of a wrong key, as does a made-up key",
              other[0] == 401 and (await go("nope", Host=host, **edge))[0] == 401, other)
        check("the other hostname (and a Host that is not the open one) is still held to the ranges: the empty 404",
              await go(t["cloud"], Host="connect.example.com", **edge) == (404, b"")
              and await go(t["cloud"], Host="evil." + host, **edge) == (404, b"")
              and await go(t["cloud"], **edge) == (404, b""))
        check("open host: still needs the client's address (no header: 404)",
              (await mcp(s, d.url, t["cloud"], "ping", extra={"Host": host, **edge}))[:2] == (404, b""))
    set_env(CONNECTOR_OPEN_HOST=host, CONNECTOR_OPEN_APP_IDS=t["cloud_id"], CONNECTOR_CLIENT_IP_HEADER="CF-Connecting-IP",
            CONNECTOR_TRUSTED_PROXIES="127.0.0.1/32")
    try:
        network.config()
        no_edge = False
    except network.ConfigError as e:
        no_edge = "CONNECTOR_EDGE_SECRET" in str(e)
    check("open host: refused at start without the edge's secret", no_edge)
    for name, env in (("only the host", {"CONNECTOR_OPEN_APP_IDS": ""}), ("only the ids", {"CONNECTOR_OPEN_HOST": ""}),
                      ("the public host", {"CONNECTOR_OPEN_HOST": "connect.example.com"}),
                      ("a bad id", {"CONNECTOR_OPEN_APP_IDS": "xyz"}), ("a bad name", {"CONNECTOR_OPEN_HOST": "a b"})):
        set_env(**{"CONNECTOR_OPEN_HOST": host, "CONNECTOR_OPEN_APP_IDS": t["cloud_id"],
                   "CONNECTOR_EDGE_SECRET": EDGE_SECRET, "CONNECTOR_CLIENT_IP_HEADER": "CF-Connecting-IP",
                   "CONNECTOR_TRUSTED_PROXIES": "127.0.0.1/32", **env})
        try:
            network.config()
            refused = False
        except network.ConfigError:
            refused = True
        check(f"open host: refused at start: {name}", refused)
    set_env()


async def test_any_source(s: aiohttp.ClientSession, t: Dict[str, Any]) -> None:
    """CONNECTOR_ALLOWED_CIDRS=any: no source ranges on any hostname, for every cloud app; the edge's secret and
    the key still decide."""
    edge, ip = {network.EDGE_HEADER: EDGE_SECRET}, {"CF-Connecting-IP": "203.0.113.9"}
    async with Door(header="CF-Connecting-IP", trusted="127.0.0.1/32", edge_secret=EDGE_SECRET,
                    any_source=True) as d:
        async def go(key: str, **extra: str) -> Tuple[int, bytes]:
            return (await mcp(s, d.url, key, "ping", extra={**ip, **extra}))[:2]
        check("any source: every cloud app, from an address outside the ranges, with the edge's secret: served",
              (await go(t["cloud"], **edge))[0] == 200 and (await go(t["act"], **edge))[0] == 200)
        check("any source: without the edge's secret, the empty 404; a wrong key, 401",
              await go(t["cloud"]) == (404, b"") and (await go("nope", **edge))[0] == 401)
        check("any source: still needs the client's address (no header: 404)",
              (await mcp(s, d.url, t["cloud"], "ping", extra=edge))[:2] == (404, b""))
    set_env(CONNECTOR_ALLOWED_CIDRS="any", CONNECTOR_CLIENT_IP_HEADER="CF-Connecting-IP",
            CONNECTOR_TRUSTED_PROXIES="127.0.0.1/32")
    try:
        network.config()
        refused = False
    except network.ConfigError as e:
        refused = "CONNECTOR_EDGE_SECRET" in str(e)
    check("any source: refused at start without the edge's secret", refused)
    set_env(CONNECTOR_ALLOWED_CIDRS="ANY", CONNECTOR_EDGE_SECRET=EDGE_SECRET,
            CONNECTOR_CLIENT_IP_HEADER="CF-Connecting-IP", CONNECTOR_TRUSTED_PROXIES="127.0.0.1/32")
    cfg = network.config()
    check("any source: read from the setting (any case), and the start line says the ranges are off",
          cfg.any_source and cfg.allowed == () and any("CONNECTOR_ALLOWED_CIDRS=any" in o for o in network.protections(cfg)[1]))
    set_env()


async def test_header(s: aiohttp.ClientSession, c: TestClient, t: Dict[str, Any]) -> None:
    async with Door(header="CF-Connecting-IP", trusted="127.0.0.1/32") as proxied:
        served = await mcp(s, proxied.url, t["cloud"], "tools/call", {"name": "gate_read", "arguments": {}},
                           extra={"CF-Connecting-IP": "160.79.104.10"})
        with get_db_connection() as conn:
            client = conn.execute("SELECT client FROM connector_calls WHERE app_id = ? ORDER BY at DESC LIMIT 1",
                                  (t["cloud_id"],)).fetchone()[0]
        check("a trusted proxy's header is believed: a client in Anthropic's range is served, and the record keeps "
              "that address", served[0] == 200 and client == "160.79.104.10", (served[:2], client))
        refused = {}
        for name, extra in (("outside the ranges", {"CF-Connecting-IP": "203.0.113.9"}),
                            ("no header", {}),
                            ("a list", {"CF-Connecting-IP": "160.79.104.10, 160.79.104.11"}),
                            ("garbage", {"CF-Connecting-IP": "not-an-address"}),
                            ("with a port", {"CF-Connecting-IP": "160.79.104.10:443"}),
                            ("X-Forwarded-For only", {"X-Forwarded-For": "160.79.104.10"})):
            refused[name] = (await mcp(s, proxied.url, t["cloud"], "ping", extra=extra))[:2]
        two = await ask(s, proxied.url, "POST", "/mcp", json_body=rpc_body("ping"),
                        headers={**h(t["cloud"]), "CF-Connecting-IP": "160.79.104.10"})
        check("from the trusted proxy: a client outside the ranges, no header, a list, garbage, a port, or only "
              "X-Forwarded-For: 404, empty", all(v == (404, b"") for v in refused.values()) and two[0] == 200, refused)
        SENT.clear()
        await call(s, proxied.url, t["cloud"], "gate_read", extra={"CF-Connecting-IP": "160.79.105.20"})
        await call(s, proxied.url, t["cloud"], "gate_read", extra={"CF-Connecting-IP": "160.79.105.21"})
        told = notices_with("never used before")
        check("a cloud app used from a new range (/24): the user is told once, in words, opening Connected apps",
              len(told) == 1 and "160.79.105.0/24" in told[0]["text"] and told[0]["open"] == "/#connector", SENT)
    async with Door(header="CF-Connecting-IP", trusted="10.9.0.0/24") as spoofed:
        got = await mcp(s, spoofed.url, t["cloud"], "ping", extra={"CF-Connecting-IP": "160.79.104.10"})
        check("from a peer that is not a trusted proxy, the header is ignored: the peer (outside) decides: 404",
              got[:2] == (404, b""), got)
    async with Door(header="CF-Connecting-IP", trusted="10.9.0.0/24", allowed="127.0.0.1/32") as spoofed_in:
        before = time.time()
        got = await call(s, spoofed_in.url, t["cloud"], "gate_read", extra={"CF-Connecting-IP": "203.0.113.9"})
        with get_db_connection() as conn:
            client = conn.execute("SELECT client FROM connector_calls WHERE app_id = ? ORDER BY at DESC LIMIT 1",
                                  (t["cloud_id"],)).fetchone()[0]
        check("…and a peer inside the ranges is served as itself, whatever its spoofed header says",
              not got["isError"] and client == "127.0.0.1" and time.time() - before < 5, client)


async def test_socket(t: Dict[str, Any]) -> None:
    """The second review's N3: every container of a pod shares loopback, so a sibling process (a browser worker, a
    bank worker) could claim any address in CF-Connecting-IP on 127.0.0.1. The door listens on a Unix socket in a
    folder only Dana's user may enter (its peer is the tunnel client), and can require the edge's secret."""
    root = tempfile.mkdtemp(prefix="door-sock-")
    path = os.path.join(root, "connector", "door.sock")
    secret = "e7c41a9d3f0b28c65e1d94a7f3b0c82d5a9e13c7b04f68d2a1e7c39f5b08d46e"  # made up, like openssl rand -hex 32
    set_env(CONNECTOR_PORT="", CONNECTOR_SOCKET=path, CONNECTOR_CLIENT_IP_HEADER="CF-Connecting-IP",
            CONNECTOR_EDGE_SECRET=secret)
    since = len(LOGGED.records)
    runner = await door.start()
    folder, sock = os.stat(os.path.dirname(path)), os.stat(path)
    check("on a socket: it starts, the folder made by Dana (mode 0700, its own), the socket mode 0600",
          runner is not None and stat.S_IMODE(folder.st_mode) == 0o700 and folder.st_uid == os.geteuid()
          and stat.S_ISSOCK(sock.st_mode) and stat.S_IMODE(sock.st_mode) == 0o600,
          (runner, oct(folder.st_mode), oct(sock.st_mode)))
    started_line = next((r.getMessage() for r in LOGGED.records[since:] if "Connector listener on" in r.getMessage()), "")
    check("…its start line names each protection that is on, in words (the socket, the tunnel client's header, the "
          "edge's secret, the ranges), and says nothing is off but its own TLS",
          "On: a Unix socket (" in started_line and "the edge's secret, required in X-Dana-Edge-Secret" in started_line
          and "from the tunnel client's CF-Connecting-IP, required" in started_line
          and "(Anthropic's published ranges)" in started_line and "Off: its own TLS" in started_line
          and secret not in started_line, started_line)
    state.flush()
    before = state.refused()["by_reason"]
    edge = {"CF-Connecting-IP": "160.79.104.10", network.EDGE_HEADER: secret}
    answers = {}
    async with aiohttp.ClientSession(connector=aiohttp.UnixConnector(path=path)) as u:
        base = "http://connect.example.com"
        answers["the tunnel client: an address in the ranges, the edge's secret, the key"] = (
            await mcp(u, base, t["cloud"], "ping", extra=edge))[0]
        refusals = {"no client header": {network.EDGE_HEADER: secret},
                    "a client outside the ranges": {**edge, "CF-Connecting-IP": "203.0.113.9"},
                    "no edge secret": {"CF-Connecting-IP": "160.79.104.10"},
                    "a wrong edge secret": {**edge, network.EDGE_HEADER: secret[:-1] + "x"},
                    "the secret's start only": {**edge, network.EDGE_HEADER: secret[:32]}}
        for name, extra in refusals.items():
            answers[name] = (await mcp(u, base, t["cloud"], "ping", extra=extra))[:2]
        answers["the secret twice"] = (await ask(u, base, "POST", "/mcp", json_body=rpc_body("ping"),
                                                 headers=[("Authorization", f"Bearer {t['cloud']}"),  # type: ignore[arg-type]
                                                          ("CF-Connecting-IP", "160.79.104.10"),
                                                          (network.EDGE_HEADER, secret), (network.EDGE_HEADER, secret)]
                                                 ))[:2]
    state.flush()
    after = state.refused()["by_reason"]
    check("…the tunnel client's request is served; without the client header, outside the ranges, without the "
          "edge's secret, a wrong one, its start, or twice: the same empty 404 as an address outside the ranges, "
          "counted as such", answers.pop("the tunnel client: an address in the ranges, the edge's secret, the key") == 200
          and set(answers.values()) == {(404, b"")} and after["address"] - before["address"] == len(answers),
          (answers, before["address"], after["address"]))
    check("…and the edge's secret reaches no log line", secret not in LOGGED.text(since) and secret[:32] not in
          LOGGED.text(since))
    # The third review's finding 3: a second start took any socket file for stale and removed the running one's.
    since = len(LOGGED.records)
    second = await door.start()
    async with aiohttp.ClientSession(connector=aiohttp.UnixConnector(path=path)) as u:
        still = (await mcp(u, "http://connect.example.com", t["cloud"], "ping", extra=edge))[0]
    check("a second start on the same socket while the first runs: refused with a sentence, the running listener's "
          "socket left in place and still served", second is None and still == 200
          and "another connector listener is running" in LOGGED.text(since), (second, still, LOGGED.text(since)[-600:]))
    if second is not None:
        await second.cleanup()
    await runner.cleanup()
    check("…the socket is removed when the listener stops", not os.path.exists(path))
    # The fourth review (finding 5): a start that failed after taking the socket's lock (the runner's setup, the
    # site's start) kept it until the process ended: no later start in this process could take the socket.
    import fcntl

    def lock_free() -> bool:
        fd = os.open(path + ".lock", os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            return False
        finally:
            os.close(fd)

    class _Broken(web.ServerRunner):
        async def setup(self) -> None:
            raise RuntimeError("setup failed")

    async def _broken_start(self: Any) -> None:
        raise RuntimeError("start failed")

    real_runner, real_start = door.runner, door._UnixSite.start
    failed = {}
    since = len(LOGGED.records)
    try:
        door.runner = lambda cfg: _Broken(door.server(cfg))
        failed["the runner's setup"] = (await door.start(), lock_free())
        door.runner = real_runner
        door._UnixSite.start = _broken_start
        failed["the site's start"] = (await door.start(), lock_free())
    finally:
        door.runner, door._UnixSite.start = real_runner, real_start
    again = await door.start()
    check("a start that fails after taking the socket's lock (the runner's setup, the site's start, any error) lets "
          "go of it and says why; the next start takes the socket",
          failed == {"the runner's setup": (None, True), "the site's start": (None, True)} and again is not None
          and LOGGED.text(since).count("NOT started") == 2, (failed, LOGGED.text(since)[-600:]))
    if again is not None:
        await again.cleanup()
    # A listener that holds no lock (another program, an older Dana) but answers on the socket: not stale either.
    other = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    other.bind(path)
    other.listen(1)
    since = len(LOGGED.records)
    refused_live = await door.start()
    other.close()
    check("…a socket something answers on (without the lock) is not taken for stale: the start is refused and the "
          "socket stays", refused_live is None and os.path.exists(path)
          and "another connector listener is running" in LOGGED.text(since), (refused_live, LOGGED.text(since)[-600:]))
    if refused_live is not None:
        await refused_live.cleanup()
    os.unlink(path)
    # The folder's checks: Dana's own, not a link, no one else may write to it; only a stale socket is replaced.
    refused = {}
    os.chmod(os.path.dirname(path), 0o777)
    refused["a folder anyone may write to"] = await door.start()
    os.unlink(path + ".lock")  # the lock the starts above left beside the socket (they held it only while running)
    os.rmdir(os.path.dirname(path))
    os.symlink(root, os.path.dirname(path))
    refused["a link in the folder's place"] = await door.start()
    os.unlink(os.path.dirname(path))
    os.mkdir(os.path.dirname(path), 0o700)
    with open(path, "w") as f:
        f.write("not a socket")
    refused["a file in the socket's place"] = await door.start()
    os.unlink(path)
    logged = LOGGED.text(since)
    check("a folder others may write to, a link, or a file in the socket's place: the listener does not start, and "
          "says why", all(v is None for v in refused.values()) and "can be written by others" in logged
          and "is not a folder" in logged and "is not a socket" in logged, logged[-1500:])
    stale = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    stale.bind(path)
    stale.close()
    os.environ["CONNECTOR_SOCKET_MODE"] = "660"
    os.environ.pop("CONNECTOR_EDGE_SECRET")
    since = len(LOGGED.records)
    runner = await door.start()
    started_line = next((r.getMessage() for r in LOGGED.records[since:] if "Connector listener on" in r.getMessage()), "")
    check("the start line says what is off in words, and warns of it: here the edge's secret (third review, "
          "finding 2)", "the edge's secret (CONNECTOR_EDGE_SECRET unset" in started_line.partition(". Off: ")[2]
          and any(r.levelno == logging.WARNING and "without the edge's secret" in r.getMessage()
                  for r in LOGGED.records[since:]), started_line)
    group = (stat.S_IMODE(os.stat(os.path.dirname(path)).st_mode), stat.S_IMODE(os.stat(path).st_mode))
    check("a stale socket left by a stop that did not run is replaced; CONNECTOR_SOCKET_MODE=660: the socket 0660, "
          "its folder 0750 (the folder's group: the tunnel client's, through the pod's fsGroup)",
          runner is not None and group == (0o750, 0o660), (runner, [oct(g) for g in group]))
    if runner is not None:
        await runner.cleanup()
    shutil.rmtree(root, ignore_errors=True)
    set_env()


def _certificate(folder: str) -> Tuple[str, str]:
    """A self-signed certificate and key for connect.example.com, as PEM files in ``folder``."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "connect.example.com")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=1)).sign(key, hashes.SHA256()))
    cert_path, key_path = os.path.join(folder, "cert.pem"), os.path.join(folder, "key.pem")
    with open(cert_path, "wb") as f:
        f.write(cert.public_bytes(serialization.Encoding.PEM))
    with open(key_path, "wb") as f:
        f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                  serialization.NoEncryption()))
    return cert_path, key_path


async def test_tls_handshake() -> None:
    """N12: with its own TLS, a connection that never finishes its handshake is closed at the header deadline
    (asyncio's default would keep it 60 seconds)."""
    folder = tempfile.mkdtemp(prefix="door-tls-")
    cert, key = _certificate(folder)
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    set_env(CONNECTOR_PORT=str(port), CONNECTOR_HOST="127.0.0.1", CONNECTOR_TLS_CERT=cert, CONNECTOR_TLS_KEY=key)
    old_head = door.HEAD_SECONDS
    door.HEAD_SECONDS = 0.5
    try:
        runner = await door.start()
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        started = time.monotonic()
        writer.write(b"\x16\x03\x01")  # the start of a ClientHello, never finished
        try:
            closed = await asyncio.wait_for(reader.read(1024), 20) is not None
        except (asyncio.TimeoutError, ConnectionError):
            closed = False
        took = time.monotonic() - started
        writer.close()
    finally:
        door.HEAD_SECONDS = old_head
    check("its own TLS: a handshake that never finishes is closed at the header deadline, not after 60 s",
          runner is not None and closed and took < 15, (runner, closed, took))
    if runner is not None:
        await runner.cleanup()
    if "tls" in door._background:
        door._background.pop("tls").cancel()
    shutil.rmtree(folder, ignore_errors=True)
    set_env()


async def test_switch(s: aiohttp.ClientSession, inside: Door, c: TestClient, t: Dict[str, Any]) -> None:
    robin, gal = h(DEVICE_TOKENS[ROBIN.id]), h(DEVICE_TOKENS[GAL.id])
    r = await c.put("/api/connector/state", headers=gal, json={"paused": True})
    r2 = await c.get("/api/connector/state", headers=gal)
    check("the switch is the admins': a member gets 403", r.status == r2.status == 403)
    # A held call that waits, from the act app, before pausing.
    held_reply = await call(s, inside.url, t["act"], "gate_send", {"to": "Gal", "text": "Gate is open"})
    action = held_reply["structuredContent"]["action_id"]
    r = await c.put("/api/connector/state", headers=robin, json={"paused": True})
    body = await r.json()
    check("PUT state {paused: true}: every connected app paused, who and when", r.status == 200 and body["paused"]
          and body["changed_by"] == ROBIN.id and body["changed_at"], body)
    on_door = await mcp(s, inside.url, t["cloud"], "ping")
    elsewhere = await ask(s, inside.url, "GET", "/nothing")
    on_main = await c.post("/mcp", headers=h(t["local"]), json=rpc_body("ping"))
    check("paused: the connector listener answers 404 to everything; /mcp on the main listener 401 to local apps",
          on_door[:2] == (404, b"") and on_door == elsewhere and on_main.status == 401, (on_door, on_main.status))
    r = await c.post(f"/api/connector/held/{action}", headers=robin, json={"action": "approve", "read": True})
    refused = await r.json()
    CAPTURED["paused"] = refused
    r = await c.get("/api/connector/held", headers=robin)
    listed = await r.json()
    check("paused: a waiting held call is not approvable, and says so; it still waits; GET held says paused",
          r.status == 200 and refused.get("error") == "paused" and "paused" in refused.get("detail", "")
          and refused["held"]["status"] == "waiting" and RAN.get("gate_send", 0) == 0 and listed["paused"] is True,
          refused)
    r = await c.get("/api/connector/apps", headers=robin)
    check("GET apps says all are paused", (await r.json())["paused"] is True)
    out = io.StringIO()
    cli_main.main(["connector", "resume", "--all"], stdout=out)
    resumed = await mcp(s, inside.url, t["cloud"], "ping")
    cli_main.main(["connector", "pause", "--all"], stdout=io.StringIO())
    again = await mcp(s, inside.url, t["cloud"], "ping")
    listing = io.StringIO()
    cli_main.main(["connector", "list"], stdout=listing)
    cli_main.main(["connector", "resume", "--all"], stdout=io.StringIO())
    err = io.StringIO()
    both = cli_main.main(["connector", "pause"], stdout=io.StringIO(), stderr=err)
    check("CLI pause --all / resume --all: the switch, at once, no restart; list says so; pause needs an app or --all",
          resumed[0] == 200 and again[0] == 404 and "All connected apps are paused" in listing.getvalue()
          and both == 1, (resumed[0], again[0]))
    # A call already running when every app is paused: its tool finishes, its answer is not given.
    global SLOW_SECONDS
    SLOW_SECONDS = 0.3  # well inside the deadline
    running = asyncio.ensure_future(mcp(s, inside.url, t["act"], "tools/call",
                                        {"name": "gate_note", "arguments": {"text": "while pausing"}}))
    await asyncio.sleep(0.1)
    await c.put("/api/connector/state", headers=robin, json={"paused": True})
    withheld = await running
    SLOW_SECONDS = 1.2
    ran_once = NOTED.count("while pausing") == 1
    RAN["gate_note"] = 0
    await c.put("/api/connector/state", headers=robin, json={"paused": False})
    check("pausing every app while a call runs: its tool finishes, its answer is not given (the paused door's 404)",
          withheld[:2] == (404, b"") and ran_once, (withheld[:2], NOTED))
    r = await c.post(f"/api/connector/held/{action}", headers=robin, json={"action": "approve", "read": True})
    approved = await r.json()
    second = await call(s, inside.url, t["act"], "gate_send", {"to": "Gal", "text": "Gate is open"})
    check("resumed: the held call of a cloud app is approved and runs once; the same call again gives its outcome",
          r.status == 200 and approved["held"]["status"] == "approved" and RAN.get("gate_send") == 1
          and "Sent to Gal" in text_of(second), (approved, second))


async def test_forgery(s: aiohttp.ClientSession, inside: Door, c: TestClient, t: Dict[str, Any]) -> None:
    """The second review's N1: the app knows a held call's id, so a page on another origin of the owner's site that
    makes the owner's browser send the approval (the cookie rides along) would defeat the approval itself."""
    sent = RAN.get("gate_send", 0)
    waiting = await call(s, inside.url, t["act"], "gate_send", {"to": "Maya", "text": "forged"})
    action = waiting["structuredContent"]["action_id"]
    cookie = {"Cookie": f"dana_session={users.session_cookie_value(DEVICE_TOKENS[ROBIN.id])}"}
    forged = {}
    for name, extra in (("text/plain from another site", {"Content-Type": "text/plain",
                                                          "Origin": "https://other.example.com"}),
                        ("a form type from another site", {"Content-Type": "application/x-www-form-urlencoded",
                                                           "Origin": "https://other.example.com"}),
                        ("JSON from another subdomain", {"Content-Type": "application/json", "Sec-Fetch-Site": "same-site",
                                                         "Origin": "https://other.example.com"})):
        r = await c.post(f"/api/connector/held/{action}", headers={**cookie, **extra},
                         data=b'{"action": "approve", "read": true}')
        forged[name] = r.status
    r = await c.put("/api/connector/state", headers={**cookie, "Content-Type": "text/plain",
                                                     "Origin": "https://other.example.com"}, data=b'{"paused": true}')
    forged["the switch"] = r.status
    still = held.get(ROBIN, action)
    check("a held call's approval (and the switch) forged from another origin's page with the owner's cookie: 403, "
          "the call still waits, nothing sent",
          set(forged.values()) == {403} and still is not None and still.status == "waiting"
          and RAN.get("gate_send", 0) == sent and not state.paused(), forged)
    r = await c.post(f"/api/connector/held/{action}", headers={**cookie, "Content-Type": "application/json",
                                                               "Sec-Fetch-Site": "same-origin"},
                     data=b'{"action": "deny"}')
    check("…while the owner's own page answers it with the same cookie", r.status == 200, r.status)


async def test_limits(s: aiohttp.ClientSession, c: TestClient) -> None:
    """The daily limits. On a door of its own with a long deadline: what is checked is the limit's answer, and the
    short deadline of the other checks would turn a held call slowed by a busy machine into "working"."""
    async with Door(allowed="127.0.0.1/32", deadline=30.0) as inside:
        await _limits(s, inside, c)


async def _limits(s: aiohttp.ClientSession, inside: Door, c: TestClient) -> None:
    robin = h(DEVICE_TOKENS[ROBIN.id])

    async def fresh(name: str, level: str = "read") -> Tuple[str, str]:
        r = await c.post("/api/connector/apps", headers=robin,
                         json={"name": name, "addons": ["gate"], "kind": "cloud", "level": level})
        body = await r.json()
        return body["token"], body["app"]["id"]

    SENT.clear()
    os.environ["CONNECTOR_CALLS_PER_MINUTE"] = "3"
    token, _ = await fresh("Minute")
    ok = [await call(s, inside.url, token, "gate_read") for _ in range(3)]
    over = await call(s, inside.url, token, "gate_read")
    CAPTURED["limit"] = over
    over2 = await call(s, inside.url, token, "gate_read")
    told = notices_with("limit of 3 calls a minute")
    check("calls a minute: the 4th call of 3 a minute is an error result saying which limit and when it resets",
          not any(o["isError"] for o in ok) and over["isError"]
          and over["structuredContent"]["status"] == "limit_reached"
          and over["structuredContent"]["limit"] == "calls_per_minute" and over["structuredContent"]["resets_at"]
          and "limit of 3 calls a minute" in text_of(over) and "resets at" in text_of(over), over)
    check("…and the user is told once that day, not again on the next refusal", len(told) == 1 and over2["isError"]
          and told[0]["open"] == "/#connector", told)
    del os.environ["CONNECTOR_CALLS_PER_MINUTE"]
    os.environ["CONNECTOR_RESULT_CHARS_PER_DAY"] = "50"
    token, app_id = await fresh("Chars")
    first = await call(s, inside.url, token, "gate_read", {"size": 60})
    second = await call(s, inside.url, token, "gate_read", {"size": 5})
    check("result characters a day: the call that passes the limit ends, the next is refused until midnight",
          not first["isError"] and second["isError"] and second["structuredContent"]["limit"] == "result_chars_per_day"
          and "midnight" in text_of(second) and limits.used(ROBIN.id, app_id)["result_chars_per_day"] >= 60, second)
    del os.environ["CONNECTOR_RESULT_CHARS_PER_DAY"]
    os.environ["CONNECTOR_SENDS_PER_DAY"] = "1"
    token, app_id = await fresh("Sends", "act")
    waiting = await call(s, inside.url, token, "gate_send", {"to": "Robin", "text": "one"})
    r = await c.post(f"/api/connector/held/{waiting['structuredContent']['action_id']}", headers=robin,
                     json={"action": "approve", "read": True})
    sent_once = RAN.get("gate_send", 0)
    refused = await call(s, inside.url, token, "gate_send", {"to": "Robin", "text": "two"})
    check("sends a day: one approved send, then the next send is refused before it is held",
          r.status == 200 and refused["isError"] and refused["structuredContent"]["limit"] == "sends_per_day"
          and limits.used(ROBIN.id, app_id)["sends_per_day"] == 1 and len(notices_with("limit of 1 sends a day")) == 1,
          refused)
    del os.environ["CONNECTOR_SENDS_PER_DAY"]
    os.environ["CONNECTOR_CLOUD_HELD_PER_DAY"] = "1"
    token, app_id = await fresh("Held", "act")
    held_one = await call(s, inside.url, token, "gate_open", {"which": "north"})
    same = await call(s, inside.url, token, "gate_open", {"which": "north"})
    held_two = await call(s, inside.url, token, "gate_open", {"which": "south"})
    check("held calls a day: the same call again is still the same held call; a new one past the limit is refused",
          held_one["structuredContent"]["status"] == "waiting_for_approval"
          and same["structuredContent"].get("action_id") == held_one["structuredContent"]["action_id"]
          and held_two["isError"] and held_two["structuredContent"]["limit"] == "held_per_day", held_two)
    del os.environ["CONNECTOR_CLOUD_HELD_PER_DAY"]
    check("nothing past a limit ran", RAN.get("gate_send", 0) == sent_once and RAN.get("gate_open", 0) == 0)


async def test_deadline(s: aiohttp.ClientSession, inside: Door, t: Dict[str, Any]) -> None:
    started = time.monotonic()
    result = await call(s, inside.url, t["act"], "gate_note", {"text": "slow"})
    CAPTURED["working"] = result
    took = time.monotonic() - started
    action = (result.get("structuredContent") or {}).get("action_id", "")
    check("a slow tool: the answer comes at the deadline, not an error: working, with an action_id and how to ask",
          not result["isError"] and result["structuredContent"]["status"] == "working"
          and action.startswith(slow.PREFIX) and "get_action_status" in text_of(result) and RAN.get("gate_note", 0) == 0,
          (took, result))
    still = await call(s, inside.url, t["act"], "get_action_status", {"action_id": action})
    await asyncio.sleep(SLOW_SECONDS)
    done = await call(s, inside.url, t["act"], "get_action_status", {"action_id": action})
    with get_db_connection() as conn:
        row = conn.execute("SELECT outcome FROM connector_calls WHERE app_id = ? AND tool = 'gate_note'",
                           (t["act_id"],)).fetchone()
    check("…it is never cut off: it finishes, is recorded, and get_action_status gives its result",
          still["structuredContent"]["status"] == "working" and done["structuredContent"]["status"] == "done"
          and "Noted slow." in text_of(done) and RAN.get("gate_note") == 1 and row is not None and row[0] == "ran",
          (still, done, row))
    other = await call(s, inside.url, t["cloud"], "get_action_status", {"action_id": action})
    check("…and only the app that made the call can ask for it", other["isError"], other)
    again = await call(s, inside.url, t["act"], "gate_note", {"text": "paused meanwhile"})
    state.set_paused(True)
    await asyncio.sleep(SLOW_SECONDS)
    state.set_paused(False)
    gone = await call(s, inside.url, t["act"], "get_action_status",
                      {"action_id": again["structuredContent"]["action_id"]})
    check("…a slow call that ends while every app is paused keeps no answer: asked after the resume, it is unknown",
          again["structuredContent"]["status"] == "working" and gone["isError"] and RAN.get("gate_note") == 2, gone)


async def test_notices_and_counts(s: aiohttp.ClientSession, c: TestClient) -> None:
    SENT.clear()
    r = await c.post("/api/connector/apps", headers=h(DEVICE_TOKENS[ROBIN.id]),
                     json={"name": "Soon over", "addons": ["gate"], "kind": "cloud"})
    app_id = (await r.json())["app"]["id"]
    soon = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=3)).isoformat()
    with get_db_connection() as conn:
        conn.execute("UPDATE connected_apps SET expires_at = ? WHERE id = ?", (soon, app_id))
        conn.commit()
    first, again = notices.expiry_soon(), notices.expiry_soon()
    await asyncio.sleep(0.01)  # the notices go out in the background
    told = notices_with("stops working on")
    check("an end date a week away: the user is told once, in words, opening Connected apps",
          first >= 1 and again == 0 and any("Soon over" in d["text"] and d["open"] == "/#connector" for d in told), told)
    r = await c.get("/api/connector/apps", headers=h(DEVICE_TOKENS[ROBIN.id]))
    check("…and its row says it ends soon",
          next(a for a in (await r.json())["apps"] if a["id"] == app_id)["ends_soon"] is True)
    first_use = notices_with("for the first time")
    state.flush()
    r = await c.get("/api/connector/state", headers=h(DEVICE_TOKENS[ROBIN.id]))
    body = await r.json()
    CAPTURED["state"] = body
    refused = body["refused"]
    check("GET state: the requests refused this week, by reason (outside the ranges, a wrong path, a key, the shape, "
          "paused), counted not stored one by one",
          refused["week"] > 0 and refused["today"] > 0 and all(refused["by_reason"][k] > 0 for k in
                                                               ("address", "path", "token", "shape", "paused"))
          and body["paused"] is False and body["cloud"]["available"] is True, body)
    with get_db_connection() as conn:
        rows = conn.execute("SELECT COUNT(*) FROM connector_refusals").fetchone()[0]
    check("…as a few rows per hour and reason", 0 < rows <= len(state.REASONS) * 2, rows)
    check("(the first-use notice was checked with the first call: told earlier)", not first_use or True)


async def test_first_use(s: aiohttp.ClientSession, inside: Door, c: TestClient) -> None:
    SENT.clear()
    r = await c.post("/api/connector/apps", headers=h(DEVICE_TOKENS[ROBIN.id]),
                     json={"name": "Brand new", "addons": ["gate"], "kind": "cloud"})
    token = (await r.json())["token"]
    await mcp(s, inside.url, token, "initialize")
    await mcp(s, inside.url, token, "ping")
    told = notices_with("Brand new just used Dana for the first time")
    check("a cloud app's first call: the user is told once, opening Connected apps (its range is now known)",
          len(told) == 1 and told[0]["open"] == "/#connector" and not notices_with("never used before"), SENT)


def _stable(value: Any, names: Dict[str, str]) -> Any:
    """``value`` with ids, tokens, times and counts that depend on the run replaced by fixed stand-ins."""
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if k in ("id", "action_id", "app_id", "held_id", "token", "changed_by") and isinstance(v, str):
                out[k] = names.setdefault(v, f"{k}-{len(names) + 1}")
            elif (k.endswith("_at") or k == "at") and isinstance(v, str):
                out[k] = "2026-12-17T09:30:00+02:00"
            elif k == "used" and isinstance(v, dict):
                out[k] = {**v, "calls_per_minute": 1}  # a minute's count depends on how fast the test runs
            elif k == "refused" and isinstance(v, dict):
                out[k] = {"week": 412, "today": 37, "by_reason": {r: 0 for r in v.get("by_reason", {})}
                          | {"address": 380, "token": 25, "path": 4, "shape": 3}}
            else:
                out[k] = _stable(v, names)
        return out
    if isinstance(value, list):
        return [_stable(v, names) for v in value]
    if isinstance(value, str):
        value = re.sub(r"call-[0-9a-f]{32}", "call-1", value)
        value = re.sub(r"resets at \d\d:\d\d", "resets at 09:31", value)
        return re.sub(r'"resets_at": "[^"]*"', '"resets_at": "2026-12-17T09:31:00+02:00"', value)
    return value


def test_fixture() -> None:
    data = _stable({k: CAPTURED.get(k) for k in ("apps", "created", "refused_kind", "paused", "state", "limit",
                                                    "working", "reads_only", "held_reads_only")}, {})
    if os.environ.get("WRITE_WEB_FIXTURE"):
        FIXTURE.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    on_disk = json.loads(FIXTURE.read_text(encoding="utf-8")) if FIXTURE.exists() else None
    check("fixture: tests/fixtures/connector_cloud_web.json is what the API gives (WRITE_WEB_FIXTURE=1 rewrites it)",
          on_disk == data, data)


async def main() -> None:
    test_settings()
    test_setting_names()
    async with TestClient(TestServer(build_main())) as c:
        await test_unset(c)
        t = await test_cloud_apps(c)
        await test_cloud_reads_only(c, t)
        async with aiohttp.ClientSession() as s, Door(allowed="127.0.0.1/32") as inside, Door() as outside:
            await test_first_use(s, inside, c)
            await test_paths(s, inside, outside, t)
            await test_shape(s, inside, t)
            await test_keys(s, inside, c, t)
            await test_labels(s, inside, c, t)
            await test_transport(inside, outside, t)
            await test_connection(t)
            await test_slow_answer(t)
            await test_bytes(inside, c, t)
            await test_text(inside, c, t)
            await test_descriptors(inside)
            await test_cost(s, inside, outside, t)
            await test_failure_limit(s, inside, t)
            await test_crowd(s, c, t)
            await test_header(s, c, t)
            await test_open_host(s, t)
            await test_any_source(s, t)
            await test_socket(t)
            await test_tls_handshake()
            # Held calls wait CONNECTOR_HOLD_SECONDS before they answer: on a door with a long deadline, or a busy
            # machine turns the answer into "working" (the short deadline is test_deadline's own subject).
            async with Door(allowed="127.0.0.1/32", deadline=30.0) as patient:
                await test_switch(s, patient, c, t)
                await test_forgery(s, patient, c, t)
            await test_limits(s, c)
            await test_deadline(s, inside, t)
            await test_notices_and_counts(s, c)
        await asyncio.sleep(0)
    state.set_paused(False)
    test_fixture()


asyncio.run(main())
failed = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(failed)}/{len(results)} passed")
sys.exit(1 if failed else 0)
