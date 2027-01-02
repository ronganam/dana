# MCP

The official `mcp` addon makes any [Model Context Protocol](https://modelcontextprotocol.io) server's tools Dana's tools for the user who connected it. The other way, Dana as an MCP server that other assistants (Claude, Claude Code) use as a connected app, is the connector: `docs/connector.md`; the MCP servers page links to its Connected apps page.

## MCP servers as Dana's tools (the `mcp` addon)

Turn on **MCP servers** on the Addons page; its page (**MCP servers** in the navigation, `addons/mcp/web/panel.js`) has two sections: your servers (a row each: its tool count, its address, an error in the error colour; Reconnect as its action, Remove in "⋯") and the form that adds one (Add, the page's filled action). A server can be:

- **A streamable HTTP server**: its address and, optionally, a token (sent as `Authorization: Bearer …`) or headers (`POST /api/mcp/servers {name, url, token?, headers?}`). Anyone may add an `https://` address of a public host, or an origin listed for `mcp` in `MEMBER_ALLOWED_ORIGINS` (docs/configuration.md); an admin (`manage_users`) any `http(s)` address, the server's own network included.
- **A command run on the server** (stdio): admins with `manage_server` only (`{name, command: [program, args…], env?}`), since it runs with the server's access; asked at every call, so an admin made a member can no longer use theirs.

Tokens, headers and environment values are stored encrypted with the credentials key (`mcp_servers.secrets`) and never sent back. Everything is per user: another user's servers answer like missing ones, and their tools are not offered to anyone else.

**Tools**: when a server is added and on **Reconnect** (and at every start, from the stored list), Dana reads its tool list (`tools/list`, every page) and registers each tool as `mcp_<key>_<tool>` (`key`: the server's name made unique across the server, so no two users' tools share a name; `addons/mcp/tools.py`, through `Addon.add_tool`), available only to the server's owner. Each tool:

- **asks first** (`confirm`) unless the server annotates it read-only (`readOnlyHint`); those that ask are also `acts_outside`;
- returns **untrusted** text (`untrusted_result`: what it says is framed as written by others, and the turn's later outside actions ask first; docs/agent-actions.md);
- answers with the result's text (structured content as JSON when there is no text; an image or audio as a note; at most 12,000 characters), an error result as `Error from the MCP server: …`, and a server that cannot be reached as `Error: …`.

The prompt lists "your MCP servers' tools" among the user's tools; all of them are in the tool list (no per-server group: when the tool-list diet's groups land, a server's tools become one group).

Sessions (`addons/mcp/client.py`, the `mcp` package's client): one open session per server, held by its own task, closed after 5 idle minutes, on Reconnect or removal; the call running then has 10 seconds to finish, then it and the ones waiting behind it on a removed server answer with an error. When the connection closes (a command that crashed), the next call opens a new session. A call is made again by itself only when that cannot do it twice: it was never sent, or its tool is read-only; any other one answers that it may have run. Calls to one server run one at a time; one whose caller stopped waiting (two minutes passed, the turn was stopped) before its turn came is not made. A server that fails to answer shows its error on the page; its old tool list is kept.

Turning the addon off for a user deletes their servers, unregisters their tools and closes their sessions. Removing one server does the same for it (`DELETE /api/mcp/servers/{id}`). Routes: `GET /api/mcp/servers` (`{servers, can_run_commands}`), `POST /api/mcp/servers`, `POST /api/mcp/servers/{id}/reconnect`, `DELETE /api/mcp/servers/{id}`; a user without the addon gets 403 `not_connected`. Tests: `bin/test test_mcp` (a stdio server fake, and Dana's own `/mcp` as the HTTP one, reached as each user's connected app; two users with the addon and one without).
