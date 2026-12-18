"""Which connected app wrote a row's text (docs/connector.md, "Whose words").

A connected app's "changes" tools write free text that Dana later reads as the user's own (a task's title, a
shopping item, a knowledge entry, a person's notes). The add-on that owns the row keeps which app wrote its
text last (a column ``written_by_app``: the app's id, ``''`` when the user's): set when the text is written in
an app's work (:func:`writing_app`), cleared when the user changes it (it is theirs then). Dana's own agent
reads such text framed as others' words, naming the app (:func:`framed`); payloads carry the app's name as
``added_by_app`` (:func:`app_name`), which clients show quietly ("added by Claude") and may ignore.
"""

from __future__ import annotations

from typing import Any, Mapping, Optional

from core.text import untrusted


def writing_app() -> str:
    """The connected app the current work writes for (its id), or ``''`` for the user's own work."""
    from core.addons import registry  # read at call time: core.addons imports its neighbours
    found = registry.acting_for()
    return found.app_id if found is not None else ""


def app_name(app_id: Optional[str]) -> Optional[str]:
    """The name of the app ``app_id`` for a payload's ``added_by_app`` (None when the user's own text; "a
    connected app" once the app is removed)."""
    if not app_id:
        return None
    from core.connector import apps  # the connector imports the add-ons' layer
    found = apps.by_id(str(app_id))
    return found.name if found is not None else "a connected app"


def framed(row: Mapping[str, Any], text: Any, what: str) -> str:
    """``text`` of ``row`` as Dana's agent reads it: as it is when the user wrote it; inside a frame of others'
    words naming the app when ``row['written_by_app']`` (an app's id) or ``row['added_by_app']`` (a payload's
    app name) says an app wrote it (``what``: "a task's title")."""
    value = "" if text is None else str(text)
    keys = row.keys() if hasattr(row, "keys") else ()
    name = app_name(row["written_by_app"]) if "written_by_app" in keys and row["written_by_app"] else (
        row["added_by_app"] if "added_by_app" in keys else None)
    if not name or not value:
        return value
    return untrusted(f"{what}, written by the connected app {name}, not by the user", value)
