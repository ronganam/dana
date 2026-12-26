"""The event the ``whatsapp`` addon emits for the event catalog (../docs/addons.md,
"Events"): ``whatsapp.message.received``, once per new message WAHA's webhook
delivers for a user's connection (:func:`announce_message`, called by
:mod:`.events` after routing and the per-connection dedupe of redeliveries).

The data is other people's text: the watches engine frames it as untrusted;
nothing here puts it in a prompt. Dana keeps no copy of WhatsApp messages
(tools read them from WAHA), so the event has no history.
"""
from __future__ import annotations

from typing import Any, Dict, Mapping

from core import clock, events
from core.addons import EventType
from core.users import User
from addons.whatsapp.client import get_message_sender_name

EVENT = "whatsapp.message.received"
# The user reacted to a message (an answer of a kind); inside Dana only, not in the catalog.
REACTED = "whatsapp.message.reacted"
# A chat id's suffix → the kind of chat (anything else, e.g. @c.us, @s.whatsapp.net, @lid, is a person).
CHAT_KINDS = {"@g.us": "group", "@newsletter": "channel", "@broadcast": "broadcast"}


def chat_id(payload: Mapping[str, Any]) -> str:
    """The chat a message is in: the recipient for one the user sent, else its sender (a group's id in a group). WAHA's
    NOWEB engine leaves ``to`` empty in the user's own 1:1 messages: the chat is then in the message's key, and in its
    id (``true_<chat>_<key>``)."""
    if not payload.get("fromMe"):
        return str(payload.get("from") or "").strip()
    key = (payload.get("_data") or {}).get("key")
    mid = payload.get("id")
    parts = mid.split("_") if isinstance(mid, str) else []
    return str(payload.get("to") or (key.get("remoteJid") if isinstance(key, Mapping) else "")
               or (parts[1] if len(parts) > 2 and "@" in parts[1] else "")).strip()


def phone_chat_id(jid: str, payload: Mapping[str, Any]) -> str:
    """A 1:1 chat WhatsApp names by a linked id (``…@lid``) under its phone form (``<number>@c.us``) when the
    payload carries it (NOWEB's ``_data.key.remoteJidAlt``), so a chat has one id whichever form WhatsApp
    used: a watch on ``<number>@c.us`` matches, and WAHA reads and sends with it as well. Any other id as is."""
    if not jid.endswith("@lid"):
        return jid
    key = (payload.get("_data") or {}).get("key")
    alt = str(key.get("remoteJidAlt") or "").strip() if isinstance(key, Mapping) else ""
    number, _, suffix = alt.partition("@")
    if number.isdigit() and suffix in ("c.us", "s.whatsapp.net"):
        return f"{number}@c.us"
    return jid


def chat_kind(jid: str) -> str:
    """person | group | channel | broadcast, from a chat id's suffix (a status update is a broadcast)."""
    return next((kind for suffix, kind in CHAT_KINDS.items() if jid.endswith(suffix)), "person")


def known_values(user: User) -> Dict[str, list]:
    """The closed field of the event: its chat kinds."""
    return {"chat_kind": ["person", "group", "channel", "broadcast"]}


def _name(jid: str, names: Mapping[str, str], *more: str) -> str:
    for j in (jid, *more):
        found = names.get(j) or names.get(j.split("@")[0])
        if found:
            return found
    return ""


def media_type(payload: Mapping[str, Any]) -> str:
    """voice | audio | image | video | sticker | document, or "" without media."""
    if not payload.get("hasMedia"):
        return ""
    kinds = ((payload.get("_data") or {}).get("message") or {})
    if isinstance(kinds, Mapping) and "stickerMessage" in kinds:
        return "sticker"
    mimetype = str((payload.get("media") or {}).get("mimetype") or "").lower()
    major = mimetype.split("/", 1)[0]
    if major == "audio":
        audio = kinds.get("audioMessage") if isinstance(kinds, Mapping) else None
        return "audio" if isinstance(audio, Mapping) and audio.get("ptt") is False else "voice"
    return major if major in ("image", "video") else "document"


def reply_to(payload: Mapping[str, Any]) -> str:
    """The text of the message this one quotes (WAHA's ``replyTo.body``), or ""."""
    quoted = payload.get("replyTo")
    return str(quoted.get("body") or "").strip() if isinstance(quoted, Mapping) else ""


def is_business(payload: Mapping[str, Any]) -> bool:
    """Whether WhatsApp itself names the sender a verified business."""
    return bool(str((payload.get("_data") or {}).get("verifiedBizName") or "").strip())


def sent_at(payload: Mapping[str, Any]) -> str:
    """When the message was sent (ISO, "" when WAHA does not say)."""
    try:
        return clock.from_timestamp(float(payload["timestamp"])).isoformat(timespec="seconds")
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return ""


def message_data(payload: Mapping[str, Any], names: Mapping[str, str], transcript: str = "") -> Dict[str, Any]:
    """``whatsapp.message.received``'s data of one WAHA ``message`` payload;
    ``names``: the connection's chat id → name map (``client.get_chat_id_to_name_map``);
    ``transcript``: the voice note's text when it was transcribed."""
    raw = chat_id(payload)
    jid = phone_chat_id(raw, payload)
    kind = chat_kind(jid)
    from_me = bool(payload.get("fromMe"))
    sender = get_message_sender_name(dict(payload), dict(names)) or ""
    if kind != "person":
        chat = _name(jid, names) or jid.split("@")[0]
    else:
        chat = (_name(jid, names, raw) or jid.split("@")[0]) if from_me else (sender or _name(jid, names, raw))
    mid = payload.get("id")
    if isinstance(mid, Mapping):  # some engines nest it
        mid = mid.get("_serialized") or mid.get("id")
    return {"message_id": str(mid or ""), "chat": chat, "chat_id": jid, "sender": sender, "chat_kind": kind,
            "business": is_business(payload) and not from_me, "at": sent_at(payload),
            "from_me": from_me, "text": str(payload.get("body") or ""), "reply_to": reply_to(payload),
            "transcript": transcript or "",
            "has_media": bool(payload.get("hasMedia")), "media_type": media_type(payload)}


def announce_message(user: User, payload: Mapping[str, Any], names: Mapping[str, str],
                     transcript: str = "") -> Dict[str, Any]:
    """Emit ``whatsapp.message.received`` for ``user``'s new message; returns its data."""
    data = message_data(payload, names, transcript)
    events.emit(EVENT, user, **data)
    return data


def announce_reaction(user: User, payload: Mapping[str, Any]) -> bool:
    """Emit ``whatsapp.message.reacted`` ``{message_id}`` when ``user`` put a reaction on a message; others' reactions
    and one taken back say nothing. Returns whether it did."""
    reaction = payload.get("reaction")
    if not payload.get("fromMe") or not isinstance(reaction, Mapping) or not str(reaction.get("text") or "").strip() \
            or not reaction.get("messageId"):
        return False
    events.emit(REACTED, user, message_id=str(reaction["messageId"]))
    return True


WHATSAPP_EVENTS = (
    EventType(EVENT, "A new WhatsApp message in one of the user's chats, groups or channels (as WAHA "
                     "delivers it).",
              {"message_id": "the message's id (forward_whatsapp_message / read_whatsapp_file take it)",
               "chat_id": "the chat's id (e.g. 15550100301@c.us, 120363…@g.us; a private chat is its phone "
                          "number@c.us, …@lid only when WhatsApp gave no number): pass it as chat_id to "
                          "send_whatsapp_message / read_chat_messages to answer in this chat",
               "chat": "the chat's name: the contact for a 1:1 chat, the group's or channel's name otherwise",
               "sender": "who wrote it (a display name; \"Me\" for the user's own)",
               "chat_kind": "person (a private 1:1 chat) | group | channel (a WhatsApp channel the user follows) | "
                            "broadcast (status updates, broadcast lists); \"a private message\" is chat_kind eq "
                            "person",
               "business": "true when WhatsApp names the sender a verified business",
               "at": "when it was sent (ISO), empty when unknown",
               "from_me": "true when the user sent it (from any of their devices, or Dana for them); a watch gets "
                          "these only with a from_me condition of its own",
               "text": "its text, or a file's caption (empty for a voice note or a file without one)",
               "reply_to": "the text of the message it replies to (quotes), empty when it quotes none",
               "transcript": "a voice note's text: incoming 1:1 voice notes are transcribed (when the "
                             "server has a transcription model), empty otherwise",
               "has_media": "true when it carries a file, photo, video or voice note",
               "media_type": "voice | audio | image | video | sticker | document, empty without media"},
              values=known_values),
)
