"""Dana's watch tools. Creating or changing a watch asks first in a turn that
carries text others wrote (``acts_outside``: a watch acts later on its own), and when it names
a web address the user did not type (``_address_not_typed``: Dana will open it);
every write runs at once with an Undo. Over the connector (docs/watches.md, "Made by a
connected app"): adding a watch is compiled before it is held (``Connector(pin=)``: the
card shows the compiled watch, approving creates exactly it) and always asks, as resuming
does; pausing asks unless the app made the watch; an app lists and changes only the watches
it may see (``service.app_sees``). A watch made for a connected app is that app's
(``service.save_new``, ``actions.run_all``)."""

import logging
from typing import Any, Callable, Dict, Optional

from core import authorship, undo, web_address
from core.addons import Approval, Connection, Connector, quoted, registry
from core.users import User
from addons.watches import compiler, service, store, words
from addons.watches.addon import addon

logger = logging.getLogger(__name__)


def _understood(row: Dict[str, Any]) -> str:
    return service.describe(row)


async def _compile_first(user: User, args: Dict[str, Any]) -> Dict[str, Any]:
    """A connected app's watch is compiled before it is held (``Connector(pin=)``), in the app's scope (its
    events, its tools): the card shows that spec and approving stores exactly it (``_spec``). A request that
    does not compile, or compiles to something outside the app's add-ons, is refused with the sentence."""
    request = str(args.get("request") or "")
    try:
        compiled = await compiler.compile_request(user, request)
    except compiler.CompileError as e:
        raise ValueError(e.message) from None
    outside = service.outside_app(user, compiled.spec)
    if outside:
        raise ValueError(f"That watch would use what this app may not: {outside[0]}.")
    return {**args, "_spec": compiled.spec}


def _address_not_typed(argument: str) -> Callable[[Dict[str, Any]], bool]:
    """Asks before Dana opens a page the user did not name themselves: an address in ``argument`` that is in none of
    their own messages of this conversation came from others' words, a search or the model."""
    def rule(args: Dict[str, Any]) -> bool:
        named = web_address.find(str(args.get(argument) or ""))
        typed = "\n".join(authorship.typed_texts()) if named else ""
        return any(not web_address.named_in(address, typed) for address in named)
    return rule


@addon.tool(is_write=True, acts_outside=True, wary=True, confirm=_address_not_typed("request"), describe=words.describe, connector=Connector(
    "add_watch_rule", "Add a watch rule", stores={"request": "watches.request"}, gives="making watches that act on your events (messages, calls, places) as this app", ask=True, pin=_compile_first, others_text=True, model=True,
    description=("Set up a watch from the user's own words: a standing instruction Dana follows when something happens "
                 "or by a deadline ('make sure the transfer from Maya arrives by tomorrow', 'when the dishwasher "
                 "finishes ask Gal to empty it', 'remind me at 20:30 or when I get in the car'). A reminder also "
                 "becomes a task. The user approves it in the Dana app every time; the watch then acts only with "
                 "this app's tools and asks before it sends or acts outside Dana.")))
async def create_watch(conn: Connection, request: str, *, _spec: Optional[Dict[str, Any]] = None) -> str:
    """Set up a watch from the user's own words: Dana acts when something happens or by a deadline ('make sure the transfer from Maya arrives by tomorrow', 'when the dishwasher finishes ask Gal to empty it', 'remind me at 20:30, 30 min before, or when I get in the car'). A reminder also becomes a task.

    Args:
        request: What the user asked, in their own words and language (with the times and names they gave).
    """
    user = conn.user
    if registry.acting_for() is not None:  # a connected app's: the spec the user approved, never compiled again
        outside = service.outside_app(user, _spec) if isinstance(_spec, dict) else ["no watch was approved"]
        if outside:
            return f"Error: could not make that watch: {outside[0]}."
        try:
            row = await service.save_new(user, dict(_spec), request)
        except service.Invalid as e:
            return f"Error: could not make that watch: {' '.join(e.errors)}"
    else:
        try:
            row, _ = await service.create_from_text(user, request)
        except (compiler.CompileError, service.Invalid) as e:
            return f"Error: could not build a watch from that: {e}"
    undo.record(f"Added watch “{row['title']}”", lambda: store.delete(user, row["id"]), source="create_watch")
    return "Watching: " + _understood(row) + (f"\n  {row['note']}" if row.get("note") else "")


@addon.tool(connector=Connector(
    "list_watch_rules", "List watch rules", gives="your watches and what each does", others_text=True,
    description=("List the user's watches in Dana, the standing instructions it follows when something happens or by "
                 "a deadline (active and paused; with include_closed also done and expired), each with its ID and its "
                 "triggers in words.")))
async def list_watches(conn: Connection, include_closed: bool = False) -> str:
    """List the user's watches (active and paused; with include_closed also done and expired) with their triggers in words.

    Args:
        include_closed: Also list watches that are done or expired.
    """
    statuses = None if include_closed else [store.ACTIVE, store.PAUSED]
    rows = [r for r in service.visible(store.list_for(conn.user, statuses)) if service.app_sees(conn.user, r)]
    if not rows:
        return "No watches."
    return "\n".join(service.describe(r) for r in rows[:30])


def _named(user: Optional[User], args: Dict[str, Any], verb: str) -> tuple[str, Dict[str, Any]]:
    """("Delete the watch “Mom's call”", the watch's row): a card names the watch, never its id."""
    row = (store.get(user, str(args.get("watch_id") or "")) if user is not None else None) or {}
    return f"{verb} the watch {quoted(row.get('title') or 'this')}" if row else f"{verb} a watch that is not there", row


def _describe_update(user: Optional[User], args: Dict[str, Any]) -> Approval:
    title, row = _named(user, args, "Change")
    return Approval(title, "Watch", "👀", title + "?", yes="Change", no="Don't", body=str(args.get("change") or ""),
                    body_label="Change", facts=[("Now", row.get("request"))])


def _describe_delete(user: Optional[User], args: Dict[str, Any]) -> Approval:
    title, row = _named(user, args, "Delete")
    return Approval(title, "Watch", "👀", title + "?", yes="Delete", no="Keep it", facts=[("Asked", row.get("request"))])


@addon.tool(stores={"change": "watches.request"}, is_write=True, acts_outside=True, wary=True,
            confirm=_address_not_typed("change"), describe=_describe_update)
async def update_watch(conn: Connection, watch_id: str, change: str) -> str:
    """Change a watch in plain words ('until Friday instead', 'also when I leave work', 'send it to Gal too').

    Args:
        watch_id: The watch's ID (from list_watches).
        change: What to change, in the user's words.
    """
    user = conn.user
    row = store.get(user, watch_id)
    if row is None:
        return f"Error: no watch {watch_id}."
    try:
        after = await service.change(user, row, change)
    except (compiler.CompileError, service.Invalid) as e:
        return f"Error: could not change it: {e}"
    undo.record(f"Changed watch “{after['title']}”",
                lambda: store.update(user, watch_id, spec=row["spec"], title=row["title"], kind=row["kind"],
                                     request=row["request"], status=row["status"], next_time=row["next_time"],
                                     say_kind=row["say_kind"]),
                source="update_watch")
    return "Changed: " + _understood(after)


async def _status(conn: Connection, watch_id: str, status: str, verb: str) -> str:
    user = conn.user
    row = store.get(user, watch_id)
    if row is None or not service.app_sees(user, row):  # a connected app changes only the watches it may see
        return f"Error: no watch {watch_id}."
    try:
        after = await service.resume(user, row) if status == store.ACTIVE else service.set_status(user, row, status)
    except service.Invalid as e:
        return f"Error: {' '.join(e.errors)}"
    undo.record(f"{verb} watch “{row['title']}”",
                lambda: store.update(user, watch_id, status=row["status"], closed_at=row["closed_at"], spec=row["spec"],
                                     next_time=row["next_time"], app_id=row.get("app_id")),
                source=f"{verb.lower()}_watch")
    return f"{verb} “{after['title']}” (ID: {watch_id})."


def _not_its_own(user: User, args: Dict[str, Any]) -> bool:
    """A connected app pausing a watch it did not make asks first (``Connector(ask=)``): the user's own watch
    may be one that makes sure something happens."""
    row = store.get(user, str(args.get("watch_id") or ""))
    doing_for = registry.acting_for()
    return row is None or doing_for is None or row.get("app_id") != doing_for.app_id


def _status_card(verb: str, yes: str) -> Any:
    """The card of pausing or resuming a watch: which watch (its title and id) and what it does, as the watch's
    own card says it (when, then, until), so the user knows what stops or starts again."""
    def describe(user: Optional[User], args: Dict[str, Any]) -> Approval:
        watch_id = str(args.get("watch_id") or "")
        row = store.get(user, watch_id) if user is not None else None
        if row is None:
            title = f"{verb} a watch that is not there"
            return Approval(title, "Watch", "👀", title + "?", yes=yes, no="Don't", facts=[("Watch", watch_id)])
        shown = words.card(user, row["spec"]).to_json() if isinstance(row.get("spec"), dict) and row["spec"] else {}
        title = f"{verb} the watch {quoted(row.get('title') or 'this')}"
        return Approval(title, "Watch", "👀", title + "?", yes=yes, no="Don't",
                        facts=[("Watch", watch_id), ("Asked", row.get("request")), *(shown.get("facts") or [])])
    return describe


@addon.tool(is_write=True, describe=_status_card("Pause", "Pause"), connector=Connector("pause_watch_rule", "Pause a watch rule", stores={}, gives="pausing a watch", ask=_not_its_own,
                                               others_text=True))
async def pause_watch(conn: Connection, watch_id: str) -> str:
    """Pause a watch: nothing fires until it is resumed.

    Args:
        watch_id: The watch's ID (from list_watches).
    """
    return await _status(conn, watch_id, store.PAUSED, "Paused")


# Resuming switches a watch back on (the user's own paused watches too): a connected app always asks.
@addon.tool(is_write=True, wary=True, describe=_status_card("Resume", "Resume"), connector=Connector("resume_watch_rule", "Resume a watch rule", stores={}, gives="resuming a watch", ask=True,
                                               others_text=True))
async def resume_watch(conn: Connection, watch_id: str) -> str:
    """Resume a paused (or finished) watch.

    Args:
        watch_id: The watch's ID (from list_watches).
    """
    return await _status(conn, watch_id, store.ACTIVE, "Resumed")


@addon.tool(wary=True, stores={}, is_write=True, describe=_describe_delete)
async def delete_watch(conn: Connection, watch_id: str) -> str:
    """Delete a watch (with Undo).

    Args:
        watch_id: The watch's ID (from list_watches).
    """
    row = store.get(conn.user, watch_id)
    if row is None or service.delete(conn.user, watch_id) is None:
        return f"Error: no watch {watch_id}."
    return f"Deleted watch “{row['title']}”."
