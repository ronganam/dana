"""Signing in with a saved login (docs/browser.md, "Signing in with a saved login"): which login of the user's
password manager (``@addon.provide("site_logins")``) fits the field the sub-agent points at, the question the user
answers before it is used, and keeping what was typed out of everything a model reads."""

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple
from urllib.parse import quote, quote_plus, urlsplit

from core.addons import LoginError, SiteLogin, SiteLogins, registry
from core.users import User
from addons.browser import worker

FIELDS = ("username", "password", "code", "passkey")
# A yes covers its login on its site for this long, in this run of the task: username, password and code.
ALLOWED_SECONDS = 15 * 60
# A site that refused what the user has saved is not tried again and again (accounts get locked).
TRIES = {"password": 2, "code": 3, "passkey": 2}
HOST_SHOWN = 60
# Of several accounts, how many the user is asked about in turn.
MAX_OFFERED = 4
HIDDEN = "(hidden)"
# Shorter than this it would eat into the page's other text; the worker hides a password field's value anyway.
SHORT = 4
BY_HAND = "Call ask_user so they sign in themselves."

TOOL: Dict[str, Any] = {"type": "function", "function": {
    "name": "sign_in",
    "description": "Fill one field of a site's sign-in form from the user's password manager, or get their passkey "
                   "ready. You never see the secret; the user is asked once per site. Call it for each field as the "
                   "form shows it: username, then password, then code.",
    "parameters": {"type": "object", "required": ["field"], "properties": {
        "field": {"type": "string", "enum": list(FIELDS),
                  "description": "What the field asks for; code: the one-time code of an authenticator app (not one "
                                 "sent by SMS or email); passkey: no field, call it before choosing the site's "
                                 "passkey option"},
        "ref": {"type": "string", "description": "The field's ref from the latest snapshot (not for a passkey)"},
        "account": {"type": "string", "description": "Which username, when the task or the page names one"},
        "submit": {"type": "boolean", "description": "Press Enter after"}}}}}


@dataclass
class Memory:
    """What a task knows about its sign-ins: per run, never stored."""
    allowed: Dict[Tuple[str, str], float] = field(default_factory=dict)
    refused: Set[str] = field(default_factory=set)
    chosen: Dict[str, str] = field(default_factory=dict)
    tries: Dict[Tuple[str, str, str], int] = field(default_factory=dict)
    # Hosts whose several logins the sub-agent was told of; hosts it was sent back to sign_in for (:func:`first`).
    told: Set[str] = field(default_factory=set)
    sent_back: Set[str] = field(default_factory=set)


@dataclass(frozen=True)
class Fill:
    """The worker's action that fills the field in (it holds the secret: never logged, never shown)."""
    body: Dict[str, Any]
    step: str
    secret: str = ""


def provider(user: User) -> Optional[SiteLogins]:
    """The user's password manager, when they connected one."""
    hook = registry.provider("site_logins", user)
    return hook.func(user) if hook is not None else None


def origin_of(url: str) -> str:
    try:
        parts = urlsplit(url)
        return f"{parts.scheme}://{parts.netloc.rpartition('@')[2]}".lower() if parts.netloc else ""
    except ValueError:
        return ""


def _secure(origin: str) -> bool:
    return origin.startswith("https://")


def _host(origin: str) -> str:
    return urlsplit(origin).hostname or ""


def _shown(host: str) -> str:
    """The host as the user reads it: its end says whose it is, so that is never cut."""
    return host if len(host) <= HOST_SHOWN else "…" + host[-HOST_SHOWN:]


def _fits(login: SiteLogin, what: str) -> bool:
    return {"username": bool(login.username), "password": login.has_password, "code": login.has_code,
            "passkey": login.has_passkey}[what]


def _pick(found: List[SiteLogin], what: str, account: str, host: str, memory: Memory, known: Sequence[str],
          label: str) -> Tuple[List[SiteLogin], str]:
    """The logins to offer the user, one after the other until they say yes, or what to tell the sub-agent instead.
    ``known``: the accounts this user's profiles are signed in with, the likeliest first."""
    usable = [x for x in found if not x.protected and _fits(x, what)]
    if not usable:
        if any(x.protected for x in found):
            return [], (f"The login saved for this site asks for the master password each time ({label}'s own "
                        f"setting), so Dana does not use it. {BY_HAND}")
        missing = "no login for this site" if not found else f"no {what} for this site"
        return [], f"{label} has {missing}. {BY_HAND}"
    wanted = account.strip().casefold()
    named = [x for x in usable if wanted and wanted in (x.username.casefold(), x.name.casefold())]
    named = named or [x for x in usable if x.id == memory.chosen.get(host)]
    if named:
        return named[:1], ""
    if len(usable) > 1 and host not in memory.told:
        memory.told.add(host)
        names = "; ".join(dict.fromkeys(x.username or x.name for x in usable[:10]))
        return [], (f"Several logins are saved for this site: {names}. Call sign_in again now: with account when the "
                    "task or the page names one of them, else without it (the user is then asked which).")
    order = [k.casefold() for k in known]
    usable.sort(key=lambda x: order.index(x.username.casefold()) if x.username.casefold() in order else len(order))
    return usable[:MAX_OFFERED], ""


async def first(user: User, session_id: str, memory: Memory) -> str:
    """What to tell the sub-agent that wants to hand the user a page they have a saved login for, before it tried
    that login ("" = go on): whatever the task said about who signs in. Once per site, since the page may need
    the user for something else."""
    logins = provider(user)
    if logins is None:
        return ""
    data = await worker.request("GET", f"/sessions/{session_id}/field?ref=") or {}
    origin = origin_of(str((data.get("page") or {}).get("url") or ""))
    host = _host(origin)
    if not _secure(origin) or host in memory.sent_back or memory.refused or any(h == host for _, h, _ in memory.tries):
        return ""
    try:
        found = [x for x in await logins.find(origin) if not x.protected]
    except LoginError:
        return ""
    if not found:
        return ""
    memory.sent_back.add(host)
    return (f"Not handed over: the user has a login for {host} saved in {logins.label}. To sign in, call sign_in for "
            "the field on the page (username first), also when the task says the user does it: they are asked to allow "
            "it. Call ask_user again only for something else, or when sign_in says it cannot.")


async def prepare(user: User, session_id: str, args: Dict[str, Any], memory: Memory,
                  ask: Callable[[str, str], Awaitable[bool]], known: Sequence[str] = ()) -> Tuple[Optional[Fill], str]:
    """What fills in the field the sub-agent asked for, once the user allowed it, or what to tell it instead.

    The site is the worker's word (the document that holds the field), never the model's. ``ask(action, detail)``
    asks the user; one yes covers the same login on the same site for :data:`ALLOWED_SECONDS`."""
    what = str(args.get("field") or "")
    logins = provider(user)
    if logins is None:
        return None, f"The user has no password manager connected. {BY_HAND}"
    if what not in FIELDS:
        return None, f"field is one of {', '.join(FIELDS)}."
    ref = str(args.get("ref") or "")
    data = await worker.request("GET", f"/sessions/{session_id}/field?ref={quote(ref)}") or {}
    top = origin_of(str((data.get("page") or {}).get("url") or ""))
    if what == "passkey":
        origin = top
    else:
        info = data.get("field")
        if not isinstance(info, dict):
            return None, "That ref is not on the page: take a new snapshot."
        origin = str(info.get("origin") or "")
    host = _host(origin)
    if not host or not _secure(origin):
        return None, f"This page is not on https, so no saved login is typed into it. {BY_HAND}"
    try:
        offered, instead = _pick(await logins.find(origin), what, str(args.get("account") or ""), host, memory,
                                 known, logins.label)
        if not offered:
            return None, instead
        login = None
        for n, one in enumerate(offered):
            if one.id in memory.refused:
                continue
            if time.monotonic() - memory.allowed.get((one.id, host), float("-inf")) > ALLOWED_SECONDS:
                who = f" as {one.username[:50]}" if one.username else ""
                detail = f"With “{one.name[:60]}” from {logins.label}"
                if _host(top) != host:
                    detail += f" · on a page of {_shown(_host(top))}"
                if n + 1 < len(offered):
                    detail += " · No: another account"
                if not await ask(f"Sign in to {_shown(host)}{who}", detail):
                    memory.refused.add(one.id)
                    continue
                memory.allowed[(one.id, host)] = time.monotonic()
            login = one
            break
        if login is None:
            return None, "The user said no to this login. Finish and say the site needs them to sign in."
        tries = (login.id, host, what)
        if memory.tries.get(tries, 0) >= TRIES.get(what, 5):
            return None, f"The saved {what} was already tried and did not get in. {BY_HAND}"
        memory.chosen[host] = login.id
        memory.tries[tries] = memory.tries.get(tries, 0) + 1
        if what == "passkey":
            credential = await logins.passkey(login.id, origin)
            return Fill({"action": "passkey", "credential": credential},
                        f"Got the passkey for {_shown(host)} ready"), ""
        text = await logins.secret(login.id, what, origin)
    except LoginError as e:
        return None, f"{logins.label}: {e} {BY_HAND}"
    return Fill({"action": "login", "field": what, "ref": ref, "text": text, "origin": origin,
                 "submit": bool(args.get("submit"))},
                f"Filled in the {what} from {logins.label}", "" if what == "username" else text), ""


# --- Keeping it out of what a model reads -------------------------------------------------------------

def _spellings(secret: str) -> Iterable[str]:
    """``secret`` as a page, its address or the snapshot may write it."""
    return {secret, " ".join(secret.split()), json.dumps(secret, ensure_ascii=False)[1:-1], secret.replace("'", "''"),
            quote(secret), quote(secret, safe=""), quote_plus(secret)}


def redact(text: str, secrets: Iterable[str]) -> str:
    """``text`` without any of ``secrets``, however they are written in it."""
    spelled = {s for secret in secrets if len(secret) >= SHORT for s in _spellings(secret)}
    for s in sorted(spelled, key=len, reverse=True):
        text = text.replace(s, HIDDEN)
    return text


def redact_page(page: Dict[str, Any], secrets: Iterable[str]) -> Dict[str, Any]:
    """The page's address, title and tabs without them (a form sent with GET puts its fields in the address)."""
    known = list(secrets)
    if not known:
        return page
    return {k: redact(v, known) if isinstance(v, str) else
            [redact_page(x, known) if isinstance(x, dict) else x for x in v] if isinstance(v, list) else v
            for k, v in page.items()}


_ACCOUNT = re.compile(r"[\w.+@-]{2,60}")


def account_name(value: Any) -> str:
    """An account's name as a page showed it, when it looks like one (an email, a user name), else "": it goes into
    Dana's own prompt, where a page's words may not."""
    text = str(value or "").strip()
    return text if _ACCOUNT.fullmatch(text) else ""
