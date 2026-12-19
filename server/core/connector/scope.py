"""Work done for a connected app (docs/connector.md, "One rule for every path").

Whatever is done for a connected app, by any path, is decided by the same policy and sees the
same add-ons. The app is carried in the context (``registry.for_app``: :func:`acting_for`) for
the whole of the work:

- a direct call over ``/mcp`` (core/connector/protocol.py) and a held call the user approved
  (core/connector/held.py);
- every run in the app's own session (``connector-<app id>``, where ``ask_dana`` runs): the app's
  ask, the user typing in that chat, an answer to its approval (:func:`runs_in`);
- every run of a watch the app made (addons/watches/actions.py), and the run that resumes it once
  the user answered its approval (the pending payload keeps ``for_app``: :func:`runs_in`).

Inside, the work uses at most the tools the app sees (:func:`tool_names`: the marked tools of its
add-ons at its level, plus ``use_tools`` to load them), add-ons ask ``core.addons.may_see`` before
showing another add-on's data, and Dana's agent decides each call with the connector's own policy
for that app (core/connector/policy.py ``judge_in_run``). An app that is gone, paused or expired
leaves such work with no tools at all. An approval or a pick Dana's agent asks for in work done
for an app (its session, or a watch it made: the prompt's ``for_app``) expires like a held call
(``CONNECTOR_HOLD_MINUTES``: ``asks.prompt_expired``), its card says which app asks
(:func:`pending_card`), and it is approved only on that card, never from a notification, a live activity,
the watch or the car (:func:`asking_app`; docs/connector.md, "Approve only on the card"). The carried value names the user it is for: a run for another user started
inside it is that user's own work (:func:`app_of_run`, :func:`runs_in`).
"""

import contextlib
from typing import Any, Dict, FrozenSet, Iterator, Optional

from core import approval_text
from core.addons import registry
from core.connector import apps, asks
from core.session import app_of_session, get_pending
from core.users import User


def app_id_of(session_id: Optional[str]) -> Optional[str]:
    """The connected app whose session ``session_id`` is (None: not an app's session)."""
    sid = str(session_id or "")
    return sid[len(asks.SESSION_PREFIX):] or None if sid.startswith(asks.SESSION_PREFIX) else None


def owned(session_id: Optional[str]) -> bool:
    """``session_id`` is a connected app's session."""
    return app_id_of(session_id) is not None


def usable_app(user: User, app_id: Optional[str]) -> Optional[apps.App]:
    """``user``'s app ``app_id`` when it is on, not expired and its user still there (else None)."""
    app = apps.get(user, app_id) if app_id else None
    return app if app is not None and app.usable else None


def acting_app(user: User, app_id: Optional[str]) -> Optional[apps.App]:
    """:func:`usable_app` when it may also act now (level ``act`` in effect): what a watch it made needs to run.
    An app over the internet only reads while cloud apps only read (``apps.cloud_acts``)."""
    app = usable_app(user, app_id)
    return app if app is not None and app.acts else None


def tool_names(user: User, app_id: Optional[str]) -> FrozenSet[str]:
    """Dana's names of the tools work for the app may use: the tools the app sees and ``use_tools``
    (none when the app is gone or no longer usable)."""
    app = usable_app(user, app_id)
    if app is None:
        return frozenset()
    return frozenset({t.name for t in apps.tools(app, user)} | {registry.LOAD_TOOL})


@contextlib.contextmanager
def acting_for(user: User, app_id: Optional[str]) -> Iterator[None]:
    """Do the work inside for ``user``'s connected app ``app_id`` (nothing changes for None): its
    tools, its add-ons (``core.addons.may_see``), its policy. An unusable app gets nothing."""
    if not app_id:
        yield
        return
    app = usable_app(user, app_id)
    with registry.for_app(user.id, app_id, app.addons if app is not None else (), tool_names(user, app_id),
                          as_user=app is not None and app.as_user):
        yield


def current_app(user: User) -> Optional[apps.App]:
    """The usable app the current work is done for (None: Dana's own work, or the app is gone)."""
    found = registry.acting_for()
    return usable_app(user, found.app_id) if found is not None and found.user_id == user.id else None


def untrusted_run(user: User, session_id: str) -> bool:
    """A run starting in ``session_id`` carries others' text from its first step because it is done for a connected
    app (:func:`app_of_run`), unless that app acts like Dana (``App.as_user``): such a run is judged as a turn the
    user typed in Dana's own chat, careful only for what it reads itself (docs/connector.md, "Acts like Dana")."""
    app_id = app_of_run(user, session_id)
    if not app_id:
        return False
    app = usable_app(user, app_id)
    return app is None or not app.as_user


def app_of_run(user: User, session_id: str) -> Optional[str]:
    """The app a run starting in ``session_id`` is for, on every path (a typed message, a resume, a retry, a
    follow-up's reply, a scheduled fire): the app whose session it is; else the app the work that starts it is
    for (a watch the app made; only when that work is ``user``'s: another user's run is their own work); else
    the app whose work made or wrote into the session (``sessions.for_app``: a watch's or a job's session,
    never cleared, so the user typing there later is still the app's work); else the app the session's open
    prompt was asked for (a resume)."""
    own = app_id_of(session_id)
    if own:
        return own
    found = registry.acting_for()
    if found is not None and found.user_id == user.id:
        return found.app_id
    marked = app_of_session(user.id, session_id)
    if marked:
        return marked
    pending = get_pending(user.id, session_id) or {}
    return str(pending.get("for_app") or "") or None


def asking_app(session_id: Optional[str], pending: Optional[Dict[str, Any]]) -> Optional[str]:
    """The connected app a session's open prompt was asked for (its session, or ``for_app``: a watch the app
    made), whether or not the app is still there; None for Dana's own prompt. Such a prompt is approved only
    on its card (docs/connector.md, "Approve only on the card")."""
    return app_id_of(session_id) or (str((pending or {}).get("for_app") or "") or None)


def pending_card(user: User, session_id: str, pending: Dict[str, Any]) -> Dict[str, Any]:
    """The approval card of a session's open prompt (``core.approval_text.describe``), saying which connected
    app asks (``approval_text.asked_by``) when it was asked in work done for one (its session, or ``for_app``:
    a watch the app made)."""
    card = approval_text.with_why(approval_text.describe(str(pending.get("tool_name") or ""), pending.get("tool_args"),
                                                         user), pending.get("approval_why"))
    app_id = asking_app(session_id, pending)
    app = apps.get(user, app_id) if app_id else None
    return approval_text.asked_by(card, app.name) if app is not None else card


def asker(user: User, session_id: Optional[str], pending: Optional[Dict[str, Any]]) -> str:
    """The name of the connected app a session's open prompt was asked for (:func:`asking_app`; "A connected app"
    when it is gone), "" for Dana's own: a pick's ``asker`` (``selection_request``, ``selection_required``), so a
    client answers it only on its card, as the approval card's ``asker`` does."""
    app_id = asking_app(session_id, pending)
    if not app_id:
        return ""
    app = apps.get(user, app_id)
    return app.name if app is not None else "A connected app"


def asker_now(user: User) -> str:
    """The name of the connected app the current work is done for ("" for Dana's own work), for a pick asked in it."""
    found = registry.acting_for()
    if found is None or found.user_id != user.id:
        return ""
    app = apps.get(user, found.app_id)
    return app.name if app is not None else "A connected app"


@contextlib.contextmanager
def runs_in(user: User, session_id: str) -> Iterator[None]:
    """Start a run inside this: when it is done for a connected app (:func:`app_of_run`), as that
    app's work (:func:`acting_for`); anything else as Dana's own work for ``user``
    (``registry.own_work``), whatever work started it."""
    app_id = app_of_run(user, session_id)
    with acting_for(user, app_id) if app_id else registry.own_work():
        yield
