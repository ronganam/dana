"""Each user's MCP servers (table ``mcp_servers``, docs/mcp.md): adding one
(a streamable HTTP URL with headers or a bearer token, or a command run on
the server for admins), its secrets encrypted with the credentials key, the
namespace of its tools (``key``, unique on the whole server so no two users'
tools share a name) and the tool list last read from it. Every query is the
acting user's: another user's server answers like a missing one."""

import datetime
import ipaddress
import json
import re
import socket
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
from urllib.parse import urlsplit

from core.addons import addresses, crypto, store
from core.addons.data import UserTable
from core.db import connection
from core.users import User

HTTP, STDIO = "http", "stdio"
# Who may run a command on the server as an MCP server.
COMMAND_CAPABILITY = "manage_server"
MAX_NAME = 40
MAX_SERVERS = 20
MAX_HEADERS = 10
KEY_LENGTH = 16
# Hosts a member may not point an MCP server at (an admin may): the server's own network.
_INTERNAL_SUFFIXES = (".local", ".internal", ".lan", ".home", ".svc", ".cluster.local", ".localhost")
_HEADER_NAME = re.compile(r"^[A-Za-z0-9-]{1,64}$")

_table = UserTable("mcp_servers")


class Refused(ValueError):
    """A server that cannot be added as given (``field`` names the value)."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field


@dataclass(frozen=True)
class ToolInfo:
    """A tool as the server listed it, and the name Dana gives it (``mcp_<key>_<tool>``)."""
    name: str
    tool: str
    description: str
    parameters: Dict[str, Any]
    read_only: bool

    def to_json(self) -> Dict[str, Any]:
        return {"name": self.name, "tool": self.tool, "description": self.description,
                "parameters": self.parameters, "read_only": self.read_only}


@dataclass(frozen=True)
class Server:
    """One user's MCP server (its secrets decrypted only in :attr:`headers` / :attr:`env`)."""
    id: str
    user_id: str
    key: str
    name: str
    transport: str
    url: str
    command: Tuple[str, ...]
    headers: Mapping[str, str] = field(default_factory=dict)
    env: Mapping[str, str] = field(default_factory=dict)
    tools: Tuple[ToolInfo, ...] = ()
    status: str = "new"
    error: str = ""
    refreshed_at: str = ""


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def _row(row: Mapping[str, Any]) -> Server:
    secrets = crypto.decrypt(row["secrets"]) if row["secrets"] else {}
    headers = json.loads(secrets.get("headers") or "{}")
    env = json.loads(secrets.get("env") or "{}")
    tools = tuple(ToolInfo(t["name"], t["tool"], t.get("description") or "", t.get("parameters") or {},
                           bool(t.get("read_only"))) for t in json.loads(row["tools"] or "[]"))
    return Server(row["id"], row["user_id"], row["key"], row["name"], row["transport"], row["url"] or "",
                  tuple(json.loads(row["command"] or "[]")), headers, env, tools, row["status"],
                  row["error"] or "", row["refreshed_at"] or "")


def list_for(user: User) -> List[Server]:
    """``user``'s servers, oldest first."""
    return [_row(r) for r in _table.list(user, order="created_at, id")]


def get(user: User, server_id: str) -> Optional[Server]:
    """``user``'s server ``server_id`` (None: missing, or someone else's)."""
    row = _table.get(user, server_id)
    return _row(row) if row is not None else None


def every_server() -> List[Server]:
    """Every user's servers (the start registers their tools)."""
    with connection() as conn:
        rows = conn.execute("SELECT * FROM mcp_servers ORDER BY created_at, id").fetchall()  # scoped: every user's servers, registered once at start
    return [_row(r) for r in rows]


_NUMERIC_LABEL = re.compile(r"^(0x[0-9a-f]+|[0-9]+)$")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:KEY_LENGTH].strip("-") or "server"


def _free_key(name: str) -> str:
    base = _slug(name)
    with connection() as conn:
        taken = {r["key"] for r in conn.execute("SELECT key FROM mcp_servers WHERE key LIKE ?",  # scoped: keys are unique across users (the tool namespace)
                                                (base + "%",)).fetchall()}
    if base not in taken:
        return base
    n = 2
    while f"{base}{n}" in taken:
        n += 1
    return f"{base}{n}"


def _member_host_ok(url: str) -> bool:
    """A member's URL by its host's name: a public one (no address of the server's own network)."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower().rstrip(".")
    if not host or "." not in host or host == "localhost" or host.endswith(_INTERNAL_SUFFIXES):
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        if all(_NUMERIC_LABEL.match(p) for p in host.split(".")):
            return False
    else:
        return ip.is_global
    return True


def _leads_outside(url: str) -> bool:
    """Whether the host's addresses are public ones (True when it does not resolve now: connecting looks again)."""
    parts = urlsplit(url)
    try:
        infos = socket.getaddrinfo(parts.hostname or "", parts.port or 443, type=socket.SOCK_STREAM)
    except OSError:
        return True
    return all(ipaddress.ip_address(info[4][0]).is_global for info in infos)


def check_url(user: User, url: str) -> str:
    """``url`` normalised when ``user`` may use it: anyone an https address
    of a public host or an origin listed for ``mcp`` in
    ``MEMBER_ALLOWED_ORIGINS``; an admin (``manage_users``) any http(s) address.
    Looks the host up: call it in a thread.

    Raises:
        Refused: not an address, or not one this user may use.
    """
    try:
        normal = addresses.normalize(url)
    except ValueError as e:
        raise Refused("url", str(e)) from None
    if user.level.allows(store.ADMIN_CAPABILITY):
        return normal
    if addresses.origin(normal) in store.allowed_origins("mcp", "url"):
        return normal
    if not normal.startswith("https://") or not _member_host_ok(normal) or not _leads_outside(normal):
        raise Refused("url", "Use an https address of a public server (an admin can add servers on the "
                             "server's own network).")
    return normal


def _headers(given: Optional[Mapping[str, Any]], token: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for name, value in (given or {}).items():
        if not isinstance(name, str) or not _HEADER_NAME.match(name) or not isinstance(value, str):
            raise Refused("headers", f"Header {name!r}: a name of letters, digits and -, and a text value.")
        if "\n" in value or "\r" in value:
            raise Refused("headers", f"Header {name!r} has a line break.")
        out[name] = value
    if token.strip():
        out["Authorization"] = f"Bearer {token.strip()}"
    if len(out) > MAX_HEADERS:
        raise Refused("headers", f"At most {MAX_HEADERS} headers.")
    return out


def add(user: User, name: str, *, url: str = "", headers: Optional[Mapping[str, Any]] = None, token: str = "",
        command: Sequence[str] = (), env: Optional[Mapping[str, Any]] = None) -> Server:
    """Store a new server of ``user``: a streamable HTTP ``url`` (with
    ``headers`` / a bearer ``token``) or, for an admin, a ``command`` (argv)
    with ``env``. Its tools are read by the caller (``tools.refresh``).
    Looks the URL's host up: call it in a thread.

    Raises:
        Refused: a bad or missing value, a command from a non-admin, too many servers.
        CredentialsKeyError: no usable credentials key.
    """
    name = (name or "").strip()
    if not name or len(name) > MAX_NAME:
        raise Refused("name", f"Give the server a name of up to {MAX_NAME} characters.")
    if len(list_for(user)) >= MAX_SERVERS:
        raise Refused("name", f"At most {MAX_SERVERS} MCP servers per person.")
    if bool(url) == bool(command):
        raise Refused("url", "Give either the server's URL or (admins) the command that runs it.")
    secrets: Dict[str, str] = {}
    if url:
        transport, url = HTTP, check_url(user, url)
        secrets["headers"] = json.dumps(_headers(headers, token))
        argv: List[str] = []
    else:
        if not user.level.allows(COMMAND_CAPABILITY):
            raise Refused("command", "Only an admin can run a command on the server as an MCP server.")
        argv = [str(a) for a in command]
        if not argv or not argv[0].strip() or any("\0" in a for a in argv):
            raise Refused("command", "The command is the program and its arguments, as a list.")
        clean_env = {str(k): str(v) for k, v in (env or {}).items()}
        if any(not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", k) for k in clean_env):
            raise Refused("env", "Environment variable names are letters, digits and _.")
        transport, secrets["env"] = STDIO, json.dumps(clean_env)
    server_id = uuid.uuid4().hex[:12]
    _table.insert(user, {"id": server_id, "key": _free_key(name), "name": name, "transport": transport,
                         "url": url or None, "command": json.dumps(argv) if argv else None,
                         "secrets": crypto.encrypt(secrets) if secrets else None, "created_at": _now()})
    found = get(user, server_id)
    assert found is not None
    return found


def save_tools(user: User, server_id: str, tools: Sequence[ToolInfo], *, error: str = "") -> Optional[Server]:
    """Store the tool list just read (``error``: why reading it failed; the old list is kept)."""
    if error:
        _table.update(user, server_id, {"status": "error", "error": error[:300], "refreshed_at": _now()})
    else:
        _table.update(user, server_id, {"status": "ok", "error": None, "refreshed_at": _now(),
                                        "tools": json.dumps([t.to_json() for t in tools])})
    return get(user, server_id)


def remove(user: User, server_id: str) -> bool:
    """Delete ``user``'s server; False when it is not theirs."""
    return bool(_table.delete(user, server_id))


def remove_all(user: User) -> List[Server]:
    """Delete every server of ``user`` (the addon was turned off); the ones deleted."""
    gone = list_for(user)
    for server in gone:
        _table.delete(user, server.id)
    return gone
