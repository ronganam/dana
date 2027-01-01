"""An MCP server's tools as the user's tools (docs/mcp.md).

Each tool of a user's server becomes a tool of the ``mcp`` addon named
``mcp_<key>_<tool>`` (``key``: the server's namespace, unique on the whole
server), offered only to that user (``available``) while the addon is on for
them. Its result is text other people wrote (``untrusted_result``: framed,
and the rest of the turn asks before acting outside); a tool the server does
not annotate ``readOnlyHint: true`` asks first (``confirm``). The list is read
again when the server is added or reconnected (:func:`refresh`) and
registered from the stored list when Dana starts (:func:`register_stored`).

The tools go through the normal registry, one name each; a server is not yet
loadable as its own group of tools.
"""

import json
import logging
import re
from typing import Any, Dict, List, Optional

import mcp_types

from core.addons import Connection
from core.addons.addon import Tool
from core.users import User
from addons.mcp import client, servers
from addons.mcp.addon import addon
from addons.mcp.servers import Server, ToolInfo

logger = logging.getLogger(__name__)

MAX_DESCRIPTION = 1000
MAX_RESULT = 20000


def tool_name(key: str, tool: str, taken: set) -> str:
    """Dana's name for ``tool`` of the server ``key``: ``mcp_<key>_<tool>``, at most 64 characters, unique in ``taken``."""
    base = f"mcp_{key}_{re.sub(r'[^A-Za-z0-9_-]+', '_', tool)}"[:64]
    name, n = base, 2
    while name in taken:
        suffix = f"_{n}"
        name, n = base[:64 - len(suffix)] + suffix, n + 1
    taken.add(name)
    return name


def infos(key: str, listed: List[mcp_types.Tool]) -> List[ToolInfo]:
    """The tools a server listed, with Dana's names."""
    taken: set = set()
    out = []
    for t in listed:
        annotations = t.annotations
        read_only = bool(annotations is not None and annotations.read_only_hint)
        schema = t.input_schema if isinstance(t.input_schema, dict) else {}
        out.append(ToolInfo(tool_name(key, t.name, taken), t.name, (t.description or t.title or t.name)[:MAX_DESCRIPTION],
                            schema, read_only))
    return out


def text_of(result: mcp_types.CallToolResult) -> str:
    """A tool result as the text the model reads (structured content as JSON when there is no text)."""
    parts: List[str] = []
    for block in result.content:
        if isinstance(block, mcp_types.TextContent):
            parts.append(block.text)
        elif getattr(block, "type", "") in ("image", "audio"):
            parts.append(f"[{block.type} from the server, not shown]")
        elif getattr(block, "type", "") == "resource_link":
            parts.append(f"[resource: {getattr(block, 'uri', '')}]")
        elif getattr(block, "type", "") == "resource":
            resource = getattr(block, "resource", None)
            parts.append(str(getattr(resource, "text", "") or f"[resource: {getattr(resource, 'uri', '')}]"))
    if not parts and result.structured_content is not None:
        parts.append(json.dumps(result.structured_content, ensure_ascii=False))
    text = "\n".join(parts).strip() or "(no output)"
    if len(text) > MAX_RESULT:
        text = text[:MAX_RESULT] + "… (cut)"
    return f"Error from the MCP server: {text}" if result.is_error else text


def _owner_rule(user_id: str):
    return lambda user: user.id == user_id


def _caller(server_id: str, tool: str):
    async def call(conn: Connection, /, **arguments: Any) -> str:
        server = servers.get(conn.user, server_id)
        if server is None:
            return "Error: this MCP server was removed."
        try:
            return text_of(await client.call_tool(server, tool, arguments))
        except client.McpError as e:
            return f"Error: the MCP server {server.name} failed: {e}"
    return call


_registered: Dict[str, set] = {}


def register(server: Server) -> List[Tool]:
    """Make ``server``'s stored tools tools of its user (replacing the ones it had)."""
    keep = {t.name for t in server.tools}
    unregister(server, keep=keep)
    out = []
    names = set()
    for info in server.tools:
        out.append(addon.add_tool(
            info.name, _caller(server.id, info.tool),
            description=f"[{server.name}, an MCP server] {info.description}", parameters=info.parameters,
            confirm=not info.read_only, acts_outside=True, untrusted_result=True,
            available=_owner_rule(server.user_id)))
        names.add(info.name)
    _registered[server.id] = names
    return out


def unregister(server: Server, keep: Optional[set] = None) -> None:
    """Take away the tools of ``server`` (all of them, or those not in ``keep``)."""
    owned = _registered.get(server.id, set()) | {t.name for t in server.tools}
    keep_set = keep or set()
    for name in list(owned):
        if name not in keep_set:
            addon.remove_tool(name)
            owned.discard(name)
    if not keep_set:
        _registered.pop(server.id, None)


async def refresh(user: User, server: Server) -> Server:
    """Read ``server``'s tool list again, store it and register its tools (on failure the
    stored list stays registered and the server carries the error)."""
    try:
        listed = await client.list_tools(server)
    except client.McpError as e:
        logger.info(f"Reading the tools of MCP server {server.key} (user {user.id}) failed: {e}")
        updated = servers.save_tools(user, server.id, (), error=str(e))
    else:
        updated = servers.save_tools(user, server.id, infos(server.key, listed))
        logger.info(f"MCP server {server.key} of user {user.id}: {len(listed)} tools")
    assert updated is not None
    register(updated)
    return updated


def register_stored(user: User) -> int:
    """Register the stored tools of every server of ``user``; how many tools."""
    return sum(len(register(s)) for s in servers.list_for(user))


def payload(server: Server, viewer: User) -> Dict[str, Any]:
    """A server for its user's page: never a header value or an env value."""
    return {"id": server.id, "key": server.key, "name": server.name, "transport": server.transport,
            "url": server.url or None,
            "command": list(server.command) if server.command and viewer.level.allows(servers.COMMAND_CAPABILITY)
            else None,
            "headers": sorted(server.headers), "status": server.status, "error": server.error or None,
            "refreshed_at": server.refreshed_at or None,
            "tools": [{"name": t.name, "tool": t.tool, "description": t.description, "read_only": t.read_only}
                      for t in server.tools]}

