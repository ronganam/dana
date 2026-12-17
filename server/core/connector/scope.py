"""A connected app's own session (``connector-<app id>``, where ``ask_dana`` runs; docs/connector.md,
"ask_dana"): what every run in it may use and how its prompts end.

Whoever starts a run there (the app's ask, the user typing in that chat, an answer to its
approval), the run carries others' text (the app wrote the history it reads) and is offered
exactly the tools the app itself sees (:func:`tool_names`: the marked tools of its add-ons at
its level, plus ``use_tools`` to load them), through ``registry.only``. An app that is gone
leaves its session with no tools at all. An approval or a pick Dana's agent asks for there
expires like a held call (``CONNECTOR_HOLD_MINUTES``: ``asks.prompt_expired``).
"""

import contextlib
from typing import FrozenSet, Iterator, Optional

from core.addons import registry
from core.connector import apps, asks
from core.users import User


def app_id_of(session_id: Optional[str]) -> Optional[str]:
    """The connected app whose session ``session_id`` is (None: not an app's session)."""
    sid = str(session_id or "")
    return sid[len(asks.SESSION_PREFIX):] or None if sid.startswith(asks.SESSION_PREFIX) else None


def owned(session_id: Optional[str]) -> bool:
    """``session_id`` is a connected app's session."""
    return app_id_of(session_id) is not None


def tool_names(user: User, session_id: str) -> FrozenSet[str]:
    """Dana's names of the tools a run in the app's session may use: the tools the app sees and
    ``use_tools`` (none when the app is gone or no longer usable)."""
    app = apps.get(user, app_id_of(session_id) or "")
    if app is None or not app.usable:
        return frozenset()
    return frozenset({t.name for t in apps.tools(app, user)} | {registry.LOAD_TOOL})


@contextlib.contextmanager
def runs_in(user: User, session_id: str) -> Iterator[None]:
    """Start a run inside this: in a connected app's session its tools are the app's
    (:func:`tool_names`); anywhere else nothing changes."""
    if not owned(session_id):
        yield
        return
    with registry.only(tool_names(user, session_id)):
        yield

