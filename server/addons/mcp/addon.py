"""The ``mcp`` addon: the tools of MCP servers a user connects (docs/mcp.md)."""

import asyncio
import logging

from core.addons import Addon, Nav, Need, Page, PromptPart, Touches, store
from core.users import User
from addons.mcp import client, servers

logger = logging.getLogger(__name__)
ADDON = "mcp"


def _turned_off(user: User) -> None:
    """Once the user turned it off: their MCP servers, sessions and tools are gone."""
    if store.is_connected(user, ADDON):
        return
    for server in servers.remove_all(user):
        for t in [t for t in addon.tools if t.name.startswith(f"mcp_{server.key}_")]:
            addon.remove_tool(t.name)
        try:
            asyncio.get_running_loop().create_task(client.close(server.id))
        except RuntimeError:  # no loop (a script): nothing is open
            pass
        logger.info(f"MCP server {server.key} of user {user.id} removed with the addon")


addon = Addon(
    ADDON, order=170, title="MCP servers", icon="plug",
    description="Use the tools of any MCP server you connect",
    needs=(Need("account", "an MCP server: its streamable HTTP address, or a command an admin runs",
                "Its tools become yours"),),
    touches=Touches(hosts=("the MCP servers you add",), acts_outside=True, stores_credentials=True),
    features=("Connect an MCP server by its address and token; its tools become Dana's for you",
              "Asks before any tool the server does not mark read-only",
              "Admins can run an MCP server as a command on the server"),
    setup=("Find your MCP server's streamable HTTP address (it often ends in /mcp) and a token if it needs one.",),
    examples=("What tools do my MCP servers give you?",),
    disconnect_warning="Turning it off removes your MCP servers and their tools from Dana.",
    web=(Page("mcp", panel="panel.js", style="mcp.css", nav=Nav("MCP servers", icon="plug", order=180)),),
    prompt_parts=(PromptPart("tools", "the tools of your MCP servers (named mcp_<server>_<tool>)", rank=90),),
    on_change=_turned_off,
)
