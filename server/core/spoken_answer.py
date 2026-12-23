"""A spoken yes or no to the approval Dana just read aloud in the car (docs/agent-actions.md, "Answering by voice").

The client names the call it read (``answering``: its tool call id). A yes counts only for that call, while it still
waits, and only when the whole utterance is a yes: words of :data:`YES` with nothing else but fillers. Anything more
("yes, but at eight", "no, tell her eight") is an ordinary message, which closes the question unanswered like any
message does. The action's own word counts only for that action: "delete it" answers a card whose button says
Delete, and is just a message under one that sends. No model takes part.

The car also listens by itself right after it asked, and then a passenger or the radio may be what it hears. There
only a plain yes counts: a word people say to each other all the time (:data:`LOOSE`: "ok", "sure", "right"), or the
button's word alone, leaves the question open, as does a yes to a card that is approved only where it is read.
"""
from __future__ import annotations

import re
import unicodedata
from typing import List, Optional

from core import approval_text
from core.connector import scope as connector_scope
from core.session import get_pending
from core.users import User

YES = frozenset((
    "yes yeah yep yup sure ok okay correct right confirm confirmed approve approved go ahead "
    "כן בטח ברור אוקיי אוקי סבבה יאללה נכון אישור מאשר מאשרת תאשר תאשרי").split())
# Not a yes to Dana unless the user tapped the microphone to say it.
LOOSE = frozenset("sure ok okay correct right go ahead בטח ברור אוקיי אוקי סבבה יאללה נכון".split())
LEFT_OPEN = "open"
ANSWERED = "answered"
# The button's word (core/approval_text.py ``yes``) → the ways it is said.
ACTIONS = {
    "send": frozenset("send שלח שלחי תשלח תשלחי לשלוח".split()),
    "delete": frozenset("delete remove מחק מחקי תמחק תמחקי למחוק".split()),
    "remove": frozenset("delete remove הסר הסירי תוריד תורידי למחוק".split()),
}
NO = frozenset((
    "no nope not don't dont cancel stop nevermind never "
    "לא אל בטל בטלי תבטל תבטלי ביטול לבטל עצור עצרי עזוב עזבי").split())
FILLERS = frozenset((
    "please it that this do them him her the message now thanks thank you dana mind "
    "בבקשה את זה אותו אותה לו לה להם ההודעה עכשיו תודה דנה").split())
MAX_WORDS = 6
_NOT_WORD = re.compile(r"[^\w'\s]+", re.UNICODE)


def words(text: str) -> List[str]:
    """``text`` as plain lower-case words: no punctuation, marks (niqqud, bidi) or curly apostrophes."""
    plain = unicodedata.normalize("NFKD", str(text or "").replace("’", "'"))
    plain = "".join(c for c in plain if not unicodedata.combining(c) and unicodedata.category(c) != "Cf")
    return _NOT_WORD.sub(" ", plain).casefold().split()


def read(text: str, button: str = "Send", tapped: bool = True) -> Optional[str]:
    """``approve``, ``deny`` or None (anything that is not only a yes or only a no) to a card whose yes button says
    ``button``; :data:`LEFT_OPEN` for a yes too loose for words nobody tapped to say (not ``tapped``)."""
    yes = YES | ACTIONS.get(button.casefold(), frozenset(words(button)))
    said = words(text)
    if not said or len(said) > MAX_WORDS or not all(w in yes or w in NO or w in FILLERS for w in said):
        return None
    if any(w in NO for w in said):  # "don't send it" has a yes word too
        return "deny"
    if not any(w in yes for w in said):
        return None
    plain = (tapped or any(w in YES and w not in LOOSE for w in said) or "go ahead" in " ".join(said)
             or any(w in yes and w not in YES for w in said) and not set(said) <= set(words(button)))
    return "approve" if plain else LEFT_OPEN


def answer(user: User, session_id: str, text: str, call_id: str, tapped: bool) -> Optional[str]:
    """What ``text`` answers to the approval ``call_id`` of ``user``'s session: ``approve``, ``deny``,
    :data:`LEFT_OPEN` (a yes that may not approve: too loose, or the card is approved only where it is read,
    ``approval_text.approve_by_voice``; nothing changes), None (the words
    are not an answer), or :data:`ANSWERED` (a yes or no to a call that no longer waits: answered from another device).
    ``tapped``: the user tapped the microphone to say it."""
    if not call_id:
        return None
    pending = get_pending(user.id, session_id)
    if not pending or pending.get("status") != "pending_approval" or str(pending.get("tool_call_id") or "") != call_id:
        # Said to that call and to nothing else: neither a message nor an answer to whatever waits by now.
        return ANSWERED if any(read(text, button) for button in ACTIONS) else None
    card = connector_scope.pending_card(user, session_id, pending)
    said = read(text, str(card.get("yes") or ""), tapped)
    by_app = connector_scope.asking_app(session_id, pending) is not None
    return LEFT_OPEN if said == "approve" and (by_app or not approval_text.approve_by_voice(card)) else said
