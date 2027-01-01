"""Resolving a contact / group name (Hebrew or English, nickname, partial,
phone number) to a WhatsApp chat id on one user's WhatsApp: their saved
contacts, their preferred contacts, their WAHA chats and contacts, a
transliteration match, recency, the chat model, a number check."""
import datetime
import logging
import re
from typing import Dict, Optional

import httpx

from core import clock, llm
from core.addons import Connection
from core.text import transliterate_he_to_en, untrusted
from addons.whatsapp import contacts as saved_contacts
from addons.whatsapp.client import (api_url, check_number, config, get_chat_id_to_name_map, normalize_to_international,
                                    push_name_of)

logger = logging.getLogger(__name__)

# A chat id: digits (a group's may have a dash) at one of WhatsApp's servers.
_CHAT_ID = re.compile(r"^[0-9]+(?:-[0-9]+)?@(?:c\.us|g\.us|lid|s\.whatsapp\.net|newsletter)$")
# A message id: <fromMe>_<chat id>_<message key>[_<participant>] (WAHA's serialized form).
_MESSAGE_ID = re.compile(r"^(?:true|false)_([0-9]+(?:-[0-9]+)?@(?:c\.us|g\.us|lid|s\.whatsapp\.net|newsletter))_[A-Za-z0-9]+(?:_.*)?$")

# A phone number as people write one, and nothing else.
_PHONE = re.compile(r"^[\d\s+\-()]+$")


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



def _llm_answer(content: str, candidates: list[dict]) -> tuple[Optional[dict], list[dict]]:
    """The model's answer as (the one candidate it picked, the several it could not choose between)."""
    def at(index: str) -> Optional[dict]:
        return candidates[int(index)] if len(index) < 6 and int(index) < len(candidates) else None

    picked = re.findall(r"Index:[\s*`]*(\d+)\b", content)
    if picked:
        return at(picked[-1]), []
    several = re.search(r"AMBIGUOUS:([^\n]*)", content)
    found = [at(i) for i in re.findall(r"\d+", re.sub(r"\([^)]*\)", "", several.group(1)))] if several else []
    return None, [c for c in found if c]


async def _resolve_name_with_llm(query: str, candidates: list[dict]) -> tuple[Optional[dict], list[dict]]:
    """Uses the chat model to match Hebrew/English/nickname searches to actual contacts.

    Returns the best matching candidate (None if ambiguous / no match / no model), and the
    candidates it found ambiguous. Never raises ValueError — ambiguity is handled by the caller.
    """
    if not candidates:
        return None, []

    if not llm.configured("chat"):
        logger.warning("No API key for the chat model; cannot run the LLM name matcher.")
        return None, []

    candidates_str = ""
    for idx, c in enumerate(candidates):
        ts_info = ""
        if c.get("last_message_ts"):
            try:
                dt = clock.from_timestamp(c["last_message_ts"])
                ts_info = f" [last message: {dt.strftime('%Y-%m-%d %H:%M')}]"
            except Exception:
                pass
        candidates_str += f"{idx}: {c['name']} (ID: {c['id']}){ts_info}\n"

    prompt = (
        "You are an assistant that resolves contact names for WhatsApp.\n"
        f"The user is searching for a contact named: '{query}'\n"
        "This query could be in English or Hebrew, a nickname, or a partial name.\n\n"
        "Here is the list of candidates:\n"
        f"{candidates_str}\n"
        "Instructions:\n"
        "1. Identify if one of the candidates is a clear match for the user's query.\n"
        "2. Keep in mind that Hebrew and English names match phonetically or by translation (e.g. 'ענבל' matches 'Inbal Cohen', 'דן' matches 'Dan', 'נוה' matches 'Nave', etc.).\n"
        "3. Nicknames or partial name matches are allowed (e.g. 'Dan' matches 'Dan Levi', 'Yaffa' matches 'יפה כהן').\n"
        "4. If there is a single clear best match, output only the index number of that candidate. Example: 'Index: 3'.\n"
        "5. If there are multiple close matches and you are not absolutely sure which one is correct (ambiguous), output 'AMBIGUOUS: <index1>, <index2>, ...'. Example: 'AMBIGUOUS: 1, 4'.\n"
        "6. If there is absolutely no reasonable match, output 'NO_MATCH'.\n"
        "7. When multiple candidates are equally valid by name, PREFER the one with the most recent message activity — the user typically asks about contacts they recently communicated with.\n\n"
        "Output:"
    )

    try:
        content = await llm.complete([{"role": "user", "content": prompt}], temperature=0.0, job="chat",
                                     purpose="whatsapp_match")
        logger.info(f"LLM name resolution response for query '{query}': {content}")

        return _llm_answer(content, candidates)
    except Exception as e:
        logger.warning(f"Error calling LLM for name resolution: {e}")

    return None, []


async def _pick_best_by_recency(candidates: list[dict]) -> Optional[dict]:
    """Pick the best candidate by recency from a list of candidates.

    Rules:
    - If exactly one candidate has a recent timestamp (< 48h) and no other has one < 7d → pick it
    - If one candidate has a strictly most-recent timestamp → pick it
    - Otherwise returns None (caller should pick first candidate)
    """
    if not candidates:
        return None

    now_ts = datetime.datetime.now().timestamp()

    with_ts = sorted(
        [c for c in candidates if c.get("last_message_ts")],
        key=lambda c: c["last_message_ts"], reverse=True
    )

    if not with_ts:
        return None

    newest = with_ts[0]
    newest_age_hours = (now_ts - newest["last_message_ts"]) / 3600

    # Single candidate with a timestamp — auto-resolve if reasonably recent
    if len(with_ts) < 2:
        if newest_age_hours < 168:  # within 7 days
            logger.info(f"Recency pick: '{newest['name']}' (only contact with activity, {newest_age_hours:.1f}h ago)")
            return newest
        return None

    # Multiple candidates with timestamps — check gap
    second = with_ts[1]
    second_age_hours = (now_ts - second["last_message_ts"]) / 3600

    # Newest is significantly more recent than the second
    if newest_age_hours < 48 and second_age_hours > 168:
        logger.info(f"Recency pick: '{newest['name']}' ({newest_age_hours:.1f}h ago) beats second '{second['name']}' ({second_age_hours:.1f}h ago)")
        return newest

    # Newest is more than 2x more recent than second
    if second_age_hours > 0 and newest_age_hours < second_age_hours / 2 and newest_age_hours < 72:
        logger.info(f"Recency pick: '{newest['name']}' ({newest_age_hours:.1f}h ago) is2x+ more recent than '{second['name']}' ({second_age_hours:.1f}h ago)")
        return newest

    return None


async def _candidates(conn: Connection) -> list[dict]:
    """The user's WAHA chats and contacts as ``{id, name}``."""
    mapping = await get_chat_id_to_name_map(conn)
    out: Dict[str, str] = {}
    for cid, name in mapping.items():
        if "@" in cid:
            out.setdefault(cid, name)
    return [{"id": cid, "name": name} for cid, name in out.items()]


async def exact_chat(conn: Connection, chat_id_or_name: str) -> tuple[str, str]:
    """The one chat ``chat_id_or_name`` names, as ``(chat id, name)``, with no guess (a connected app's
    send is pinned to it before the user approves): a chat id (or a message id: its chat) as it is;
    a name that is exactly one saved or preferred contact, or that matches exactly one chat or
    contact (its whole name first, else a part of it, in either script). The chats' names are read
    (and cached for the approval card).

    Raises:
        ValueError: no chat, or several, match (the sentence lists them).
    """
    value = (chat_id_or_name or "").strip().strip("`")
    if not value:
        raise ValueError("Say which chat: a contact or group name, or a chat id.")
    as_chat = chat_of(value)
    candidates = await _candidates(conn)
    names = {c["id"]: c["name"] for c in candidates}
    if as_chat:
        return as_chat, names.get(as_chat, as_chat)
    low = value.lower()
    key = low.replace(" ", "_").replace("-", "_")
    rows = saved_contacts.resolve_rows(conn.user, low, key)
    exact_rows = [r for r in rows if r["key"] == key]
    if len(exact_rows) == 1 or (len(rows) == 1 and not exact_rows):
        found = str((exact_rows or rows)[0]["value"]).strip()
        return found, names.get(found, found)
    preferred_id = saved_contacts.preferred(conn.user, low)
    if preferred_id:
        return preferred_id, names.get(preferred_id, preferred_id)
    whole = [c for c in candidates if c["name"].lower() == low]
    whole = [c for c in whole if not c["id"].endswith("@lid")] or whole
    if len(whole) == 1:
        return whole[0]["id"], whole[0]["name"]
    en, he = transliterate_he_to_en(value), _transliterate_en_to_he(value)
    partial = whole or [c for c in candidates if low in c["name"].lower() or (en and en in c["name"].lower())
                        or (he and he in c["name"].lower())]
    # One person can be listed under their number and their linked id (@lid): the number is the chat.
    partial = [c for c in partial if not c["id"].endswith("@lid")] or partial
    if len(partial) == 1:
        return partial[0]["id"], partial[0]["name"]
    if partial:
        listed = "\n".join(f"{c['name']} ({c['id']})" for c in partial[:10])
        # The names are what people called themselves or their groups: framed, Dana's own sentence outside.
        raise ValueError(f"Several WhatsApp chats match: pass the chat id of the one meant. "
                         f"{untrusted('the WhatsApp chats that match', listed)}")
    raise ValueError(f"No WhatsApp chat matches '{value}'. Pass a chat id (from list_whatsapp_chats or "
                     "search_whatsapp_chats).")


async def resolve_chat_id_and_name(conn: Connection, chat_id_or_name: str) -> tuple[str, str]:
    """Helper to resolve a chat ID or contact/group name to a valid WhatsApp chat ID and name.

    Supports Hebrew <-> English phonetic matches, nickname resolution, and recency-based auto-resolution.

    Recency only chooses between chats the name matches: a whole name before a part of one, then
    those the model found close. A phone number is never a guess: a chat with that number, else the
    number itself when WhatsApp knows it.

    Raises:
        ValueError: nothing matches, or several do and none is clearly the most recent (the sentence lists them).
    """
    chat_id_or_name = chat_id_or_name.strip()
    if not chat_id_or_name:
        raise ValueError("Recipient chat ID or name cannot be empty.")

    url, headers, session = config(conn)

    # 1. A chat ID (or a message ID, whose chat it is) is sent to exactly as given: look up its name if possible
    as_chat = chat_of(chat_id_or_name)
    if as_chat and as_chat != chat_id_or_name:
        logger.info(f"'{chat_id_or_name}' is a message id; using its chat '{as_chat}'")
    if as_chat:
        chat_name = as_chat
        try:
            mapping = await get_chat_id_to_name_map(conn)
            chat_name = mapping.get(as_chat, as_chat)
        except Exception:
            pass
        return as_chat, chat_name

    # 2. Resolve from the user's saved contacts
    query_lower = chat_id_or_name.lower()
    try:
        query_normalized = query_lower.replace(" ", "_").replace("-", "_")
        rows = saved_contacts.resolve_rows(conn.user, query_lower, query_normalized)
        if rows:
            exact = [row for row in rows if row["key"] == query_normalized]
            best_row = exact[0] if exact else rows[0]
            resolved_val = best_row["value"].strip()
            resolved_key_name = best_row["key"].replace("_", " ").title()
            logger.info(f"Resolved '{chat_id_or_name}' to '{resolved_val}' from saved contact '{best_row['key']}'")
            return resolved_val, resolved_key_name
    except Exception as e:
        logger.error(f"Error querying saved contacts in resolve: {e}")

    # 2b. Check preferred contacts mapping
    preferred_id = saved_contacts.preferred(conn.user, query_lower)
    if preferred_id:
        preferred_name = chat_id_or_name
        try:
            mapping = await get_chat_id_to_name_map(conn)
            if preferred_id in mapping:
                preferred_name = mapping[preferred_id]
        except Exception:
            pass
        logger.info(f"Resolved '{chat_id_or_name}' to preferred contact '{preferred_name}' (ID: {preferred_id})")
        return preferred_id, preferred_name

    # 3. Retrieve candidates from chats overview + contacts
    candidates = []
    seen_ids = set()
    unnamed: Dict[str, dict] = {}  # chats WAHA names nothing: the user's contact names them, before what they call themselves

    async with httpx.AsyncClient() as client:
        # Chats overview (ordered by recent activity)
        try:
            r = await client.get(api_url(conn, session, "chats", "overview"), headers=headers, params={"limit": 100}, timeout=20.0)
            if r.status_code == 200:
                chats = r.json()
                for chat in chats:
                    cid = chat.get("id")
                    cname = chat.get("name")
                    if cid and cid not in seen_ids:
                        last_ts = (chat.get("lastMessage") or {}).get("timestamp")
                        candidates.append({"id": cid, "name": cname or cid, "last_message_ts": last_ts})
                        if not cname:
                            unnamed[cid] = candidates[-1]
                            if not cid.endswith("@g.us"):
                                candidates[-1]["name"] = push_name_of(chat) or cid
                        seen_ids.add(cid)
        except Exception as e:
            logger.warning(f"Error fetching chats overview in resolve: {e}")

        # Contacts
        try:
            r = await client.get(api_url(conn, "contacts", "all"), headers=headers, params={"session": session}, timeout=20.0)
            if r.status_code == 200:
                contacts = r.json()
                for contact in contacts:
                    cid = contact.get("id")
                    cname = contact.get("name")
                    if cname and cid in unnamed:
                        unnamed[cid]["name"] = cname
                    if cid and cid not in seen_ids:
                        cname = cname or cid
                        candidates.append({"id": cid, "name": cname})
                        seen_ids.add(cid)
        except Exception as e:
            logger.warning(f"Error fetching contacts in resolve: {e}")

    if not candidates:
        raise ValueError(f"Could not find any contacts or chats in WhatsApp to match '{chat_id_or_name}'.")

    # 4. Filter matches locally (exact, substring, transliteration)
    query_lower = chat_id_or_name.lower()
    query_he = _transliterate_en_to_he(chat_id_or_name)
    query_en = transliterate_he_to_en(chat_id_or_name)

    matches = []
    for c in candidates:
        name_lower = c["name"].lower()
        if name_lower == query_lower:
            matches.append(c)
            continue
        if query_lower in name_lower:
            matches.append(c)
            continue
        if query_en and query_en in name_lower:
            matches.append(c)
            continue
        if query_he and query_he in name_lower:
            matches.append(c)
            continue

    # A phone number (written any way) against the numbers of the people's chats
    phone = normalize_to_international(chat_id_or_name) if _PHONE.match(chat_id_or_name) else ""
    phone = phone if len(phone) >= 7 else ""
    if not matches and phone:
        matches = [c for c in candidates if (number := saved_contacts.number_of(c["id"]))
                   and (number.endswith(phone) or phone.endswith(number))]

    # Who is called exactly that comes before those it is a part of (their linked id, @lid, is the same person)
    whole = [c for c in matches if c["name"].lower() == query_lower]
    matches = [c for c in whole if not c["id"].endswith("@lid")] or whole or matches

    # Single match — return immediately
    if len(matches) == 1:
        logger.info(f"Resolved '{chat_id_or_name}' to single match: '{matches[0]['name']}' (ID: {matches[0]['id']})")
        return matches[0]["id"], matches[0]["name"]

    # 4b. Recency heuristic on local matches
    if len(matches) > 1:
        recency_pick = await _pick_best_by_recency(matches)
        if recency_pick:
            logger.info(f"Auto-resolved '{chat_id_or_name}' to '{recency_pick['name']}' via recency (ID: {recency_pick['id']})")
            return recency_pick["id"], recency_pick["name"]

    # 5. The chat model, among the matches or (a nickname, another script) every chat; a number is not a name to guess
    if not phone:
        best_match, close = await _resolve_name_with_llm(chat_id_or_name, matches or candidates)
        if best_match:
            logger.info(f"LLM resolved '{chat_id_or_name}' to '{best_match['name']}' (ID: {best_match['id']})")
            return best_match["id"], best_match["name"]
        recency_pick = await _pick_best_by_recency(close)
        if recency_pick:
            logger.info(f"Post-LLM recency resolved '{chat_id_or_name}' to '{recency_pick['name']}' (ID: {recency_pick['id']})")
            return recency_pick["id"], recency_pick["name"]
        matches = close or matches

    # 6. A number in none of the chats: the chat id WhatsApp has for it
    if phone and not matches:
        try:
            chat_id = await check_number(conn, phone)
            if chat_id:
                logger.info(f"Phone number '{chat_id_or_name}' resolved to '{chat_id}'")
                return chat_id, chat_id_or_name
        except Exception as e:
            logger.warning(f"Phone number check failed for '{phone}': {e}")

    # 7. Final fallback: return a list of candidates with Hebrew + English names
    #    Never ask the user blindly — give them the full list to choose from
    if matches:
        list_items = "\n".join(
            f"  {i+1}. {_display_name(m)} (ID: `{m['id']}`)"
            for i, m in enumerate(matches[:10])
        )
        raise ValueError(
            f"Found {len(matches)} contacts matching '{chat_id_or_name}' but couldn't determine which one by recency:\n{list_items}\n"
            f"Please specify which one you mean."
        )

    # 8. Only raise if we truly found nothing at all
    raise ValueError(f"Could not find any WhatsApp chat or contact matching '{chat_id_or_name}'. Please verify the name or provide the chat ID (e.g. '972500000302@c.us'). For a new number not in your chats yet, first use check_whatsapp_number to validate it, then pass the chat ID in the format 'XXXXX@c.us'.")

