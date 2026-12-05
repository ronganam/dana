"""The mcp addon's background work (docs/mcp.md): at start, each user's
servers' stored tools are registered (no server is contacted)."""

import logging

from core.users import User
from addons.mcp import tools
from addons.mcp.addon import addon

logger = logging.getLogger(__name__)


@addon.job(at_start=True)
async def register_tools(user: User) -> None:
    count = tools.register_stored(user)
    if count:
        logger.info(f"Registered {count} MCP tools of user {user.id}")
