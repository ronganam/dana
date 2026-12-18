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
- :mod:`.door` — the connector listener: the public door for cloud apps (``CONNECTOR_SOCKET`` or
  ``CONNECTOR_PORT``).
- :mod:`.network` — its settings and the source-address rules.
- :mod:`.limits` — each app's limits.
- :mod:`.slow` — the listener's deadline: slow calls answer ``working`` and finish on their own.
- :mod:`.state` — the switch (every app paused) and the counts of refused requests.
- :mod:`.notices` — what the user is told (first use, a new range, a limit, an end date, a burst of wrong keys).
"""
