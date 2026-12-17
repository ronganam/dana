"""Dana as a connector (docs/connector.md, the design; server/docs/connector.md, what is
built): other assistants call Dana over MCP (``POST /mcp``) as one of the user's
connected apps.

- :mod:`.catalog` — the add-ons' tools marked for the connector, their classes and MCP annotations.
- :mod:`.apps` — connected apps: their tokens, add-ons, level, allowed tools, state.
- :mod:`.policy` — what a call may do: run, hold or refuse.
- :mod:`.held` — held calls: waiting for the user's OK, approve / deny / expire.
- :mod:`.record` — the record of every call.
- :mod:`.tools` — core's own connector tools and what a call returns.
- :mod:`.asks` — what each ``ask_dana`` call came to.
- :mod:`.protocol` — MCP's JSON-RPC.
- :mod:`.api` — ``/mcp`` and the ``/api/connector/*`` routes.
"""
