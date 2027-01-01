"""Resolving a contact / group name or a phone number to a WhatsApp chat id
on one user's WhatsApp: the contact they saved under exactly that name, else
the one chat or contact with that name (else with it as whole words of its
name, in either script); a number only to the chat of that number. Nothing is
guessed: several or none is an error that names the candidates, those the chat
model finds close among them."""
import asyncio
import logging
import re
import unicodedata
from typing import Dict, List, Optional, Set

import httpx

from core import clock, llm
from core.addons import Connection
from core.text import transliterate_he_to_en, untrusted
from core.users import User
from addons.whatsapp import contacts as saved_contacts
from addons.whatsapp.client import (api_url, check_number, config, get_chat_id_to_name_map, normalize_to_international,
                                    number_behind, push_name_of)

logger = logging.getLogger(__name__)

# A chat id: digits (a group's may have a dash) at one of WhatsApp's servers.
_CHAT_ID = re.compile(r"^[0-9]+(?:-[0-9]+)?@(?:c\.us|g\.us|lid|s\.whatsapp\.net|newsletter)$")
# A message id: <fromMe>_<chat id>_<message key>[_<participant>] (WAHA's serialized form).
_MESSAGE_ID = re.compile(r"^(?:true|false)_([0-9]+(?:-[0-9]+)?@(?:c\.us|g\.us|lid|s\.whatsapp\.net|newsletter))_[A-Za-z0-9]+(?:_.*)?$")

# A phone number has at least this many digits; fewer are never matched as one.
MIN_NUMBER = 7
LISTED = 10  # candidates an error names at most


def chat_of(value: str) -> Optional[str]:
    """The chat id in ``value`` when it is one, or the chat a message id belongs to (a model sometimes
    passes an event's message_id as the chat); None for anything else (a name, a phone number)."""
    value = value.strip()
    if _CHAT_ID.match(value):
        return value
    m = _MESSAGE_ID.match(value)
    return m.group(1) if m else None

_HE_EN: Dict[str, str] = {
    'א': 'a', 'ב': 'b', 'ג': 'g', 'ד': 'd', 'ה': 'h', 'ו': 'v', 'ז': 'z', 'ח': 'kh',
    'ט': 't', 'י': 'y', 'כ': 'k', 'ל': 'l', 'מ': 'm', 'נ': 'n', 'ס': 's', 'ע': 'a',
    'פ': 'p', 'צ': 'ts', 'ק': 'k', 'ר': 'r', 'ש': 'sh', 'ת': 't',
    'ך': 'k', 'ם': 'm', 'ן': 'n', 'ף': 'p', 'ץ': 'ts',
}
_EN_HE: Dict[str, str] = {v: k for k, v in _HE_EN.items()}


def _transliterate_en_to_he(text: str) -> str:
    """Attempt a rough English-to-Hebrew transliteration."""
    result = []
    text_lower = text.lower()
    # Handle multi-character mappings first (longest match)
    i = 0
    while i < len(text_lower):
        # Try 2-char match
        if i + 1 < len(text_lower) and text_lower[i:i+2] in ('sh', 'ts', 'kh'):
            for en, he in _EN_HE.items():
                if en == text_lower[i:i+2]:
                    result.append(he)
                    break
            i += 2
        else:
            ch = text_lower[i]
            result.append(_EN_HE.get(ch, ch))
            i += 1
    return "".join(result)


def _display_name(candidate: dict) -> str:
    """Build a display name showing both Hebrew and English for a candidate."""
    name = candidate["name"]
    en = transliterate_he_to_en(name)
    if en and en != name.lower() and name != candidate["id"]:
        return f"{name} ({en})"
    return name


def _spoken(text: str) -> str:
    """A name as its words: lower case, no accents, points or punctuation (an apostrophe is part of its word:
    "Dana's" is not "Dana"), single spaces; one of signs only (an emoji) as it is."""
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if unicodedata.category(c) not in ("Mn", "Cf")).casefold()
    return " ".join(re.findall(r"[^\W_]+", re.sub("['’‘`´\"״׳]", "", text))) or text.strip()


def _only_digits(value: str) -> bool:
    """Text with digits and no letter: a number, never a name to guess."""
    return any(c.isdigit() for c in value) and not any(c.isalpha() for c in value)


def _phone_of(value: str) -> str:
    """The international digits of the phone number ``value`` is, "" when it is none."""
    digits = normalize_to_international(value) if _only_digits(value) else ""
    return digits if len(digits) >= MIN_NUMBER else ""


def saved_chat(user: User, value: str) -> Optional[str]:
    """The chat id the user saved under exactly this name (a saved, else a preferred contact); None: nobody, several,
    or ``value`` is a phone number (that is matched by number only)."""
    if _phone_of(value):
        return None
    low = value.lower()
    key = low.replace(" ", "_").replace("-", "_")
    ids = {str(r["value"]).strip() for r in saved_contacts.resolve_rows(user, low, key)
           if r["key"].lower().replace(" ", "_").replace("-", "_") == key}
    if ids:
        return ids.pop() if len(ids) == 1 else None
    return saved_contacts.preferred(user, low)


async def _candidates(conn: Connection) -> list[dict]:
    """The user's WAHA chats and contacts as ``{id, name, last_message_ts?}``, the newest chats first; one without a
    name has its id as its name.

    Raises:
        ValueError: WAHA did not give both lists (a name could then seem to be one person's only).
    """
    _, headers, session = config(conn)
    async with httpx.AsyncClient() as client:
        try:
            chats, contacts = await asyncio.gather(
                client.get(api_url(conn, session, "chats", "overview"), headers=headers, params={"limit": 100}, timeout=20.0),
                client.get(api_url(conn, "contacts", "all"), headers=headers, params={"session": session}, timeout=20.0))
            chats.raise_for_status(), contacts.raise_for_status()
            chat_rows, contact_rows = chats.json(), contacts.json()
        except Exception as e:
            logger.warning(f"Error reading WhatsApp chats and contacts in resolve: {e or type(e).__name__}")
            raise ValueError("WhatsApp did not give its chats and contacts just now, so the name could not be looked up. "
                             "Try again, or pass a chat id.") from e
    saved = {c.get("id"): c.get("name") for c in contact_rows}
    out: Dict[str, dict] = {}
    for chat in chat_rows:
        cid = chat.get("id")
        if cid and cid not in out:
            # A chat WAHA names nothing: the user's contact names it, before what they call themselves.
            name = chat.get("name") or saved.get(cid) or (None if cid.endswith("@g.us") else push_name_of(chat))
            out[cid] = {"id": cid, "name": name or cid,
                        "last_message_ts": (chat.get("lastMessage") or {}).get("timestamp")}
    for cid, name in saved.items():
        if cid:
            out.setdefault(cid, {"id": cid, "name": name or cid})
    return list(out.values())


async def _one_each(conn: Connection, found: List[dict]) -> List[dict]:
    """``found`` without the linked ids (``@lid``) that WhatsApp says are a number also in it: one person listed twice."""
    numbers = {saved_contacts.number_of(c["id"]) for c in found} - {""}
    linked = [c for c in found if c["id"].endswith("@lid")][:LISTED] if numbers else []
    behind = await asyncio.gather(*(number_behind(conn, c["id"]) for c in linked))
    same = {c["id"] for c, number in zip(linked, behind) if number in numbers}
    return [c for c in found if c["id"] not in same]


async def _named(conn: Connection, value: str, candidates: List[dict]) -> List[dict]:
    """The candidates (and contacts the user saved) ``value`` really names: the chat of that phone number; else those
    with exactly this name; else those with it as whole words of theirs."""
    phone = _phone_of(value)
    if phone:
        found = [c for c in candidates if saved_contacts.number_of(c["id"]) == phone]
        return sorted(found, key=lambda c: not c["id"].endswith("@c.us"))[:1]  # one number, in two forms of its id
    low = value.lower()
    rows = saved_contacts.resolve_rows(conn.user, low, low.replace(" ", "_").replace("-", "_"))
    names = [(c, _spoken(c["name"])) for c in
             [*({"id": str(r["value"]).strip(), "name": r["key"].replace("_", " ").title()} for r in rows), *candidates]
             if chat_of(c["name"]) is None]  # an id is not a name
    forms: Set[str] = {_spoken(value), _spoken(transliterate_he_to_en(value)), _spoken(_transliterate_en_to_he(value))} - {""}
    found = [c for c, name in names if name in forms]
    if not found and not _only_digits(value):
        found = [c for c, name in names if any(f" {form} " in f" {name} " for form in forms)]
    return await _one_each(conn, list({c["id"]: c for c in reversed(found)}.values())[::-1])


async def _close(value: str, candidates: List[dict]) -> List[dict]:
    """Those ``value`` may mean though none is called so, for the user to choose from: a number's with the same ending;
    a name's as the chat model finds them (a nickname, another spelling or script), without it those with its letters."""
    phone, spoken = _phone_of(value), _spoken(value)
    if phone:
        return [c for c in candidates if len(n := saved_contacts.number_of(c["id"])) >= MIN_NUMBER
                and n[-MIN_NUMBER:] == phone[-MIN_NUMBER:]]
    named = [c for c in candidates if chat_of(c["name"]) is None]
    found = None if _only_digits(value) else await _ask_model(value, named)
    return found if found is not None else [c for c in named if spoken in _spoken(c["name"])]


async def _ask_model(query: str, candidates: List[dict]) -> Optional[List[dict]]:
    """The candidates the chat model thinks ``query`` may mean, the likeliest first; None when it could not be asked.
    Only ever shown to choose from."""
    if not candidates or not llm.configured("chat"):
        return None
    listed = "".join(f"{i}: {c['name']}{_last(c)}\n" for i, c in enumerate(candidates))
    prompt = (
        "You are an assistant that finds contact names for WhatsApp.\n"
        f"The user is searching for a contact named: '{query}'\n"
        "No contact is called exactly that. The query could be in English or Hebrew, a nickname, or misspelled.\n\n"
        "Here is the list of contacts:\n"
        f"{listed}\n"
        "Instructions:\n"
        "1. Find the contacts the user may mean; they will choose between them.\n"
        "2. Hebrew and English names match phonetically or by translation (e.g. 'ענבל' matches 'Inbal Cohen', "
        "'נוה' matches 'Nave').\n"
        "3. Output only their index numbers, the likeliest first, at most 5. Example: 'Index: 3, 7'.\n"
        "4. If there is no reasonable match, output 'NO_MATCH'.\n\n"
        "Output:"
    )
    try:
        answer = await llm.complete([{"role": "user", "content": prompt}], temperature=0.0, job="chat",
                                    purpose="whatsapp_match")
    except Exception as e:
        logger.warning(f"Error calling LLM for name resolution: {e}")
        return None
    logger.info(f"LLM name resolution response for query '{query}': {answer}")
    picked = [int(i) for i in re.findall(r"\d+", re.sub(r"\([^)]*\)", "", answer)) if len(i) < 6]
    return [candidates[i] for i in dict.fromkeys(picked) if i < len(candidates)][:5]


def _last(candidate: dict) -> str:
    """When a chat had its last message, for the lists; "" when not known."""
    try:
        return f" [last message: {clock.from_timestamp(candidate['last_message_ts']).strftime('%Y-%m-%d %H:%M')}]"
    except Exception:
        return ""


def _list(found: List[dict]) -> str:
    # The names are what people called themselves or their groups: framed, Dana's own sentence outside.
    listed = "\n".join(f"{_display_name(c)} ({c['id']}){_last(c)}" for c in found[:LISTED])
    more = f"\n({len(found) - LISTED} more)" if len(found) > LISTED else ""
    return untrusted("the WhatsApp chats that match", listed + more)


async def exact_chat(conn: Connection, chat_id_or_name: str) -> tuple[str, str]:
    """The one chat ``chat_id_or_name`` names, as ``(chat id, name)``, with no guess (a connected app's
    send is pinned to it before the user approves): a chat id (or a message id: its chat) as it is; a
    name the user saved a contact under; the chat of a phone number; the one chat or contact with exactly this
    name, else with it as whole words of its name (in either script). The chats' names are read (and
    cached for the approval card).

    Raises:
        ValueError: no chat, or several, match (the sentence lists them), or WhatsApp could not be read.
    """
    found, _ = await _exact(conn, chat_id_or_name)
    if found is None:
        raise ValueError(f"No WhatsApp chat matches '{chat_id_or_name}'. Pass a chat id (from list_whatsapp_chats or "
                         "search_whatsapp_chats).")
    return found


async def _exact(conn: Connection, given: str) -> tuple[Optional[tuple[str, str]], List[dict]]:
    """:func:`exact_chat`'s answer, None when no chat matches, and every candidate looked at."""
    value = (given or "").strip().strip("`").strip()
    if not value:
        raise ValueError("Say which chat: a contact or group name, or a chat id.")
    known = chat_of(value) or saved_chat(conn.user, value)
    candidates = [] if known else await _candidates(conn)
    found = [] if known else await _named(conn, value, candidates)
    if len(found) > 1:
        raise ValueError(f"Several WhatsApp chats match '{value}'. Ask the user which one is meant, then pass its chat id. "
                         f"{_list(found)}")
    if not known and not found:
        return None, candidates
    names = await get_chat_id_to_name_map(conn)  # also what the approval card names the chat by
    return ((known, names.get(known, known)) if known else (found[0]["id"], found[0]["name"])), candidates


async def resolve_chat_id_and_name(conn: Connection, chat_id_or_name: str) -> tuple[str, str]:
    """:func:`exact_chat` for Dana's own tools: a phone number in none of the chats is also the chat WhatsApp has for
    it, and when nothing matches the error names the chats that come close, for the user to choose from.

    Raises:
        ValueError: as :func:`exact_chat`.
    """
    value = (chat_id_or_name or "").strip().strip("`").strip()
    found, candidates = await _exact(conn, value)
    if found:
        return found
    phone = _phone_of(value)
    if phone:
        try:
            chat_id = await check_number(conn, phone)
        except Exception as e:
            logger.warning(f"Phone number check failed for '{phone}': {e}")
            raise ValueError(f"No WhatsApp chat has the number {value}, and WhatsApp could not be asked about it just now. "
                             "Try again.") from e
        if chat_id:
            return chat_id, value
    close = await _close(value, candidates)
    what = f"No WhatsApp chat has the number {value}, and it is not on WhatsApp" if phone else \
        f"No WhatsApp chat or contact is called '{value}'"
    if close:
        raise ValueError(f"{what}. These come close: ask the user whether one of them is meant, and pass its chat id only "
                         f"then. {_list(close)}")
    raise ValueError(f"{what}. Check the name with the user, or pass a chat id (e.g. '15550100302@c.us'; "
                     "check_whatsapp_number gives a new number's).")
