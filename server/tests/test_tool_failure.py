"""A failed tool step in plain words (core/tool_failure.py): what counts as failed (an "Error…" result, framed or not), and the short sentence the step line shows for each kind of failure, never the raw error.
Run: bin/test test_tool_failure
"""

from typing import Any, List, Tuple

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("tool_failure_test")

from core import db, users

db.migrate()
users.bootstrap()
from addons import bootstrap as addons_bootstrap  # noqa: E402
addons_bootstrap.bootstrap()

from core import tool_failure  # noqa: E402
from core.addons.store import NotConnected  # noqa: E402
from core.text import untrusted  # noqa: E402

results: List[Tuple[str, bool]] = []


def check(name: str, condition: Any, detail: Any = "") -> None:
    results.append((name, bool(condition)))
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f" — {detail}" if detail and not condition else ""))


S = tool_failure.sentence
check("failed: an Error… result", tool_failure.looks_failed("Error: no task matches 'x'."))
check("failed: Failed… too", tool_failure.looks_failed("Failed to send."))
check("failed: inside the frame of others' text", tool_failure.looks_failed(
    untrusted("what the read_email tool returned", "Error: Gmail refused the request.")))
check("not failed: a normal result, or one that mentions an error later",
      not tool_failure.looks_failed("Sent.") and not tool_failure.looks_failed("Done. The error light is off."))
cases = [
    ("WhatsApp didn't answer.", "send_whatsapp_message", "Error connecting to WAHA API: ConnectError", None),
    ("WhatsApp isn't connected.", "send_whatsapp_message", "Error sending message via WAHA: session status SCAN_QR_CODE", None),
    ("Home Assistant refused Dana's sign-in.", "call_ha_service", "Error: HA returned HTTP 401 for light.turn_on", None),
    ("Home Assistant didn't answer.", "call_ha_service", "Error: Failed to call Home Assistant service: ReadTimeout", None),
    ("You said no.", "delete_task", "Error: User denied/cancelled this action. Do not attempt this action again.", None),
    ("That isn't available to you.", "zz_made_up", "Error executing tool: Tool 'zz_made_up' is not registered.", None),
    ("No task matches 'milk'.", "update_task", "Error: no task matches 'milk'. Use list_tasks to find it.", None),
    ("Something went wrong.", "send_whatsapp_message", 'Error sending message via WAHA: {"error": "bad"}', None),
    ("Something went wrong.", "update_task", "Error executing tool: KeyError: 'x'", KeyError("x")),
    ("Google Calendar isn't connected.", "add_event", "Error executing tool: not connected", NotConnected(users.first_admin(), "calendar")),
]
for want, tool, content, exc in cases:
    got = S(tool, content, exc)
    check(f"sentence: {want!r} for {content[:60]!r}", got == want, got)
check("sentence: always one short sentence ending in a full stop",
      all(len(S(t, c, e)) <= 141 and S(t, c, e).endswith(".") for _, t, c, e in cases))


if __name__ == "__main__":
    failed = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed")
    if failed:
        print("FAILED:\n  " + "\n  ".join(failed))
        raise SystemExit(1)
