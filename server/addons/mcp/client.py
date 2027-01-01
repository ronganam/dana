"""Talking to an MCP server (docs/mcp.md) with the ``mcp`` package's client:
streamable HTTP (the stored headers on every request) or a command started
on the server (stdio).

A server's session is kept open between calls (:class:`_Link`: one task holds
the client, because its transport must be entered and left in one task) and
closed after :data:`IDLE_SECONDS` without a call, when the server is removed
or refreshed, or when it broke (the call is tried once more on a new session).
"""

import asyncio
import ipaddress
import logging
import socket
from typing import Any, Awaitable, Callable, Dict, List, Mapping, Optional, Tuple
from urllib.parse import urlsplit

import mcp_types
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client

from core import users
from core.addons import addresses, store
from addons.mcp.servers import COMMAND_CAPABILITY, HTTP, Server, _member_host_ok

logger = logging.getLogger(__name__)

IDLE_SECONDS = 300.0
CONNECT_TIMEOUT_SECONDS = 30.0
CALL_TIMEOUT_SECONDS = 120.0
CLIENT_INFO = mcp_types.Implementation(name="dana", version="1")


class McpError(Exception):
    """Talking to the server failed (the message names no secret)."""


Job = Callable[[Client], Awaitable[Any]]


class _Link:
    """One open session with a server, held by its own task (:func:`_run_link`)."""

    def __init__(self, server: Server) -> None:
        self.server = server
        self.queue: "asyncio.Queue[Optional[Tuple[Job, asyncio.Future]]]" = asyncio.Queue()
        self.ready: asyncio.Future = asyncio.get_running_loop().create_future()
        self.closed = False
        self.task = asyncio.create_task(_run_link(self), name=f"mcp:{server.key}")

    async def call(self, work: Job, timeout: float) -> Any:
        await asyncio.wait_for(asyncio.shield(self.ready), CONNECT_TIMEOUT_SECONDS)
        if self.closed:
            raise McpError("The MCP session closed.")
        done: asyncio.Future = asyncio.get_running_loop().create_future()
        await self.queue.put((work, done))
        return await asyncio.wait_for(done, timeout)

    async def close(self) -> None:
        if not self.closed:
            await self.queue.put(None)
        try:
            await asyncio.wait_for(self.task, 10)
        except (asyncio.TimeoutError, asyncio.CancelledError, Exception):
            self.task.cancel()


def _reason(error: BaseException) -> str:
    """A short reason for a failure, without secrets (exception groups unwrapped)."""
    while isinstance(error, BaseExceptionGroup) and error.exceptions:
        error = error.exceptions[0]
    text = str(error).strip().splitlines()[0][:200] if str(error).strip() else ""
    return f"{type(error).__name__}: {text}" if text else type(error).__name__


_links: Dict[str, _Link] = {}


async def _check_connect_url(server: Server) -> None:
    """Re-verify non-admin HTTP URLs right before connecting (blocks DNS rebinding)."""
    owner = users.get(server.user_id)
    if owner is not None and owner.level.allows(store.ADMIN_CAPABILITY):
        return
    if addresses.origin(server.url) in store.allowed_origins("mcp", "url"):
        return
    parts = urlsplit(server.url)
    host = (parts.hostname or "").lower().rstrip(".")
    if not server.url.startswith("https://") or not _member_host_ok(server.url, require_resolve=False):
        raise McpError("Only public https MCP servers are allowed.")
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, parts.port or 443, type=socket.SOCK_STREAM)
    except OSError:
        raise McpError("MCP server host could not be resolved.") from None
    if not infos or any(not ipaddress.ip_address(info[4][0]).is_global for info in infos):
        raise McpError("MCP server resolves to a non-public address.")


async def _run_link(link: _Link) -> None:
    """Hold ``link``'s session (HTTP: its own client with the stored headers)."""
    server = link.server
    try:
        if server.transport == HTTP:
            await _check_connect_url(server)
            async with create_mcp_http_client(headers=dict(server.headers)) as http:
                async with Client(streamable_http_client(server.url, http_client=http), client_info=CLIENT_INFO,
                                  read_timeout_seconds=CALL_TIMEOUT_SECONDS) as client:
                    await _serve(link, client)
        else:
            params = StdioServerParameters(command=server.command[0], args=list(server.command[1:]),
                                           env=dict(server.env))
            async with Client(params, client_info=CLIENT_INFO, read_timeout_seconds=CALL_TIMEOUT_SECONDS) as client:
                await _serve(link, client)
    except BaseException as e:
        if not link.ready.done():
            link.ready.set_exception(McpError(_reason(e)))
        if isinstance(e, asyncio.CancelledError):
            raise
        logger.info(f"MCP session {server.key} ended: {_reason(e)}")
    finally:
        link.closed = True
        while not link.queue.empty():
            job = link.queue.get_nowait()
            if job is not None and not job[1].done():
                job[1].set_exception(McpError("The MCP session closed."))


async def _serve(link: _Link, client: Client) -> None:
    if not link.ready.done():
        link.ready.set_result(True)
    while True:
        try:
            job = await asyncio.wait_for(link.queue.get(), IDLE_SECONDS)
        except asyncio.TimeoutError:
            return
        if job is None:
            return
        work, done = job
        try:
            result = await work(client)
        except Exception as e:
            if not done.done():
                done.set_exception(e)
        else:
            if not done.done():
                done.set_result(result)


async def _run(server: Server, work: Job, timeout: float = CALL_TIMEOUT_SECONDS) -> Any:
    """Run ``work`` on ``server``'s session (opened when needed), once more on a new one when it broke.
    A command runs only while its owner may run commands on the server: not after they stopped being an admin."""
    if server.transport != HTTP:
        owner = users.get(server.user_id)
        if owner is None or not owner.level.allows(COMMAND_CAPABILITY):
            await close(server.id)
            raise McpError("Only an admin can run a command on the server as an MCP server.")
    for attempt in range(2):
        link = _links.get(server.id)
        if link is None or link.closed or link.server != server:
            if link is not None:
                await link.close()
            link = _links[server.id] = _Link(server)
        try:
            return await link.call(work, timeout)
        except McpError:
            _links.pop(server.id, None)
            if attempt:
                raise
        except asyncio.TimeoutError:
            raise McpError(f"The MCP server {server.name} did not answer in time.") from None
        except Exception as e:
            if not link.closed:
                raise McpError(_reason(e)) from None
            _links.pop(server.id, None)
            if attempt:
                raise McpError(_reason(e)) from None
    raise McpError("Unreachable")


async def close(server_id: str) -> None:
    """Close the session of a server (removed, refreshed)."""
    link = _links.pop(server_id, None)
    if link is not None:
        await link.close()


async def list_tools(server: Server) -> List[mcp_types.Tool]:
    """Every tool ``server`` lists (all pages), on a fresh session.

    Raises:
        McpError: it could not be reached or answered with an error.
    """
    await close(server.id)

    async def work(client: Client) -> List[mcp_types.Tool]:
        found: List[mcp_types.Tool] = []
        cursor: Optional[str] = None
        for _ in range(20):
            page = await client.list_tools(cursor=cursor)
            found.extend(page.tools)
            cursor = page.next_cursor
            if not cursor:
                break
        return found
    return await _run(server, work)


async def call_tool(server: Server, tool: str, arguments: Mapping[str, Any]) -> mcp_types.CallToolResult:
    """Call ``tool`` on ``server`` with ``arguments``.

    Raises:
        McpError: it could not be reached, or the call failed at the protocol level.
    """
    async def work(client: Client) -> mcp_types.CallToolResult:
        return await client.call_tool(tool, dict(arguments))
    return await _run(server, work)
