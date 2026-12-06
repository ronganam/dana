# MCP

Dana speaks the [Model Context Protocol](https://modelcontextprotocol.io) both ways: the official `mcp` addon makes any MCP server's tools Dana's tools for the user who connected it, and Dana is itself an MCP server other apps (Claude Desktop, Claude Code) can use.

## MCP servers as Dana's tools (the `mcp` addon)

Turn on **MCP servers** on the Addons page; its page (**MCP servers** in the navigation, `addons/mcp/web/panel.js`) has three sections: your servers (a row each: its tool count, its address, an error in the error colour; Reconnect as its action, Remove in "⋯"), the form that adds one (Add, the page's filled action), and "Use Dana from other apps" (the tokens, below). A server can be:

- **A streamable HTTP server**: its address and, optionally, a token (sent as `Authorization: Bearer …`) or headers (`POST /api/mcp/servers {name, url, token?, headers?}`). Anyone may add an `https://` address of a public host, or an origin listed for `mcp` in `MEMBER_ALLOWED_ORIGINS` (docs/configuration.md); an admin (`manage_users`) any `http(s)` address, the server's own network included.
- **A command run on the server** (stdio): admins with `manage_server` only (`{name, command: [program, args…], env?}`), since it runs with the server's access.

Tokens, headers and environment values are stored encrypted with the credentials key (`mcp_servers.secrets`) and never sent back. Everything is per user: another user's servers answer like missing ones, and their tools are not offered to anyone else.

**Tools**: when a server is added and on **Reconnect** (and at every start, from the stored list), Dana reads its tool list (`tools/list`, every page) and registers each tool as `mcp_<key>_<tool>` (`key`: the server's name made unique across the server, so no two users' tools share a name; `addons/mcp/tools.py`, through `Addon.add_tool`), available only to the server's owner. Each tool:

- **asks first** (`confirm`) unless the server annotates it read-only (`readOnlyHint`); those that ask are also `acts_outside`;
- returns **untrusted** text (`untrusted_result`: what it says is framed as written by others, and the turn's later outside actions ask first; docs/agent-actions.md);
- answers with the result's text (structured content as JSON when there is no text; an image or audio as a note; at most 12,000 characters), an error result as `Error from the MCP server: …`, and a server that cannot be reached as `Error: …`.

The prompt lists "your MCP servers' tools" among the user's tools; all of them are in the tool list (no per-server group: when the tool-list diet's groups land, a server's tools become one group).

Sessions (`addons/mcp/client.py`, the `mcp` package's client): one open session per server, held by its own task, closed after 5 idle minutes, on Reconnect or removal; a broken session is reopened once per call. A server that fails to answer shows its error on the page; its old tool list is kept.

Turning the addon off for a user deletes their servers, unregisters their tools and closes their sessions. Removing one server does the same for it (`DELETE /api/mcp/servers/{id}`). Routes: `GET /api/mcp/servers` (`{servers, can_run_commands}`), `POST /api/mcp/servers`, `POST /api/mcp/servers/{id}/reconnect`, `DELETE /api/mcp/servers/{id}`; a user without the addon gets 403 `not_connected`. Tests: `bin/test test_mcp` (a stdio server fake and an HTTP one, two users with the addon and one without).

## Dana as an MCP server (`/mcp`)

`POST /mcp` answers MCP's streamable HTTP transport with plain JSON (stateless: no session id, no server-sent stream; `GET /mcp` is 405), protocol versions 2025-11-25, 2025-06-18, 2025-03-26 and 2024-11-05 (`core/mcp_server.py`). Methods: `initialize`, `ping`, `tools/list`, `tools/call`; notifications get 202.

**Authentication**: a Dana token labelled `mcp`, as `Authorization: Bearer <token>`. Such a token opens only `/mcp` (403 anywhere else, and never a browser session), and `/mcp` takes no other credential (no cookie, no device token): 401. Everything runs as the token's user, with only what they have.

- Make one: the MCP servers page ("Use Dana from other apps"), `POST /api/mcp/tokens` (signed in; the token is shown once), or `bin/dana users tokens issue <user> --label mcp`.
- List and revoke your own: `GET /api/mcp/tokens`, `DELETE /api/mcp/tokens/{id}`.

**Tools** (a curated set; annotations say which only read):

| Tool | What |
|---|---|
| `search` | Search the user's things (tasks, notes, people, messages… from their addons): Dana's search |
| `now` | What is going on now: the Now screen's cards and the day's summary |
| `list_tasks` | Open (or completed) tasks, optionally of one group |
| `add_task` | Add a task (`time_trigger` makes it a reminder) |
| `complete_task` | Mark a task done, by title or id |
| `ask` | A turn of Dana in the user's main thread, as if typed in the app (device `mcp`); waits up to 4 minutes for the reply. A call that needs the user's Approve waits in the app, and the answer says so |
| `live_activities` | The user's live activities (timers, deliveries, agent sessions) |

### Adding Dana to Claude Code

```bash
claude mcp add --transport http dana https://<your dana>/mcp --header "Authorization: Bearer <mcp token>"
```

### Adding Dana to Claude Desktop

Settings → Connectors → Add custom connector, with the address `https://<your dana>/mcp`, or in `claude_desktop_config.json` through the `mcp-remote` bridge:

```json
{
  "mcpServers": {
    "dana": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "https://<your dana>/mcp", "--header", "Authorization: Bearer <mcp token>"]
    }
  }
}
```

Dana must be reachable from the app over HTTPS (docs/access.md). Tests: `bin/test test_mcp` (the server half too: the token rules, every tool, two users).
