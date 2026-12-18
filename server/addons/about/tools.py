import logging
from typing import Any, Dict, Literal, Optional

from core.undoable import safe_record
from core.text import escape_markdown
from core.users import User
from addons.about import facts, legacy, recall as recall_mod
from addons.about.addon import addon
from addons.about.values import FACT_MAX_CHARS, clean_text, looks_sensitive, section_for_category
from core.addons import Approval, Connection, quoted

logger = logging.getLogger(__name__)

# --- The model's memory tools ---------------------------------------------------
# remember_info / forget_info write the connection's user's own facts
# (addons/about/facts.py, always in their system prompt); recall searches
# everything remembered for them (addons/about/recall.py). They act at once and register an undo
# (core/undo.py); nothing waits for approval.
# Registered without is_write on purpose: then no registry version ever asks
# for approval, and they are safe to run alongside read tools (no await inside,
# so each call is atomic on the event loop).
# ``**kwargs`` keeps the old key/value/category arguments working (Telegram
# /memory, old history) without showing them to the model.

Section = Literal["people", "home", "habits", "other"]


def _fmt_fact(f: dict) -> str:
    return f"- {f['text']} ({f['section']}, from {f['source']}; id {f['id']})"


# acts_outside: a remembered fact is put into every later prompt, so in a turn
# that carries untrusted content (a shared phone screen) saving one asks first;
# text on a page must not be able to plant something Dana then "knows".
def _describe_remember(user: Optional[User], a: Dict[str, Any]) -> Approval:
    what = a.get("fact") or a.get("key")
    title = f"Remember {quoted(what)}"
    return Approval(title, "Memory", "🧠", title + "?", yes="Remember", no="Don't",
                    body_label="Value", body=a.get("value"))


def _describe_forget(user: Optional[User], a: Dict[str, Any]) -> Approval:
    what = a.get("fact") or a.get("key")
    title = f"Forget {quoted(what)}"
    return Approval(title, "Memory", "🧠", title + "?", yes="Forget", no="Keep it")


def _wary_remember(a: Dict[str, Any]) -> bool:
    """In a conversation that read others' or a connected app's words, even earlier: a fact that is not made of the
    user's own typed words asks first, and is kept as noted from others' messages (framed in the prompt,
    addons/about/prompt.py) until the user edits it."""
    from core import authorship
    return not authorship.owners_words(a.get("fact") or a.get("value"))


@addon.tool(acts_outside=True, describe=_describe_remember, wary=_wary_remember,
            stores={"fact": "about_facts.text", "replaces": ""})
async def remember_info(conn: Connection, fact: str = "", section: Optional[Section] = None, replaces: Optional[str] = None,
                        **kwargs) -> str:
    """Save a durable fact about the owner in "About you" (kept at once, with an Undo button).

    Call it without being asked for what will still be true and useful in a month (who a person is to the owner, what a nickname, place or device name means, a standing preference or routine), and when told "remember ...". Never save passwords, codes, account or card numbers, health or money details, plans, one-time events or unconfirmed guesses. Don't re-save what your instructions already list; reply briefly ("Noted.") after saving.

    Args:
        fact: One short plain sentence in the owner's language, e.g. "Dan is Maya's brother" or "'The gate' means the front gate". Required.
        section: people, home, habits or other. Guessed when omitted.
        replaces: When this corrects or sharpens a fact you already have, that fact's id or text; it is rewritten instead of adding a second one.
    """
    user = conn.user
    text = fact
    if not (text or "").strip() and kwargs.get("value"):
        text = legacy.legacy_text(str(kwargs.get("key") or ""), str(kwargs["value"]))
    if section is None and kwargs.get("category"):
        section = section_for_category(str(kwargs["category"]), str(text or ""))
    text = clean_text(text)
    if not text:
        return "Error: say the fact in one short sentence (the 'fact' argument)."
    if len(text) > FACT_MAX_CHARS:
        return f"Error: too long ({len(text)} characters). Keep a fact to one short sentence."
    if looks_sensitive(text):
        return "Not saved: it looks like a password, code or account number, and About you never keeps those."
    from core import authorship
    kind = "told_others" if authorship.taint() and not authorship.owners_words(text) else "told"
    try:
        if replaces:
            old, cands = facts.resolve(user, replaces)
            if old:
                snapshot = facts.snapshot(user, old["id"])
                new = facts.update_fact(user, old["id"], text=text, section=section, source_kind=kind)
                safe_record(f"Changed back: {old['text']}", lambda: facts.restore_snapshot(user, snapshot),
                             "remember_info")
                return f"Updated in About you: {escape_markdown(new['text'])}"
            if cands:
                return "Which fact does it replace? Call again with its id:\n" + \
                    escape_markdown("\n".join(_fmt_fact(c) for c in cands))
        if facts.is_forgotten(user, text):
            return ("Not saved: the owner removed this from About you before. Don't save it again; if they want it "
                    "back they can add it on the About you page.")
        new, created = facts.add_fact(user, text, section, source_kind=kind)
        if not created:
            return f"Already known: {escape_markdown(new['text'])}"
        fid = new["id"]
        safe_record(f"Saved: {new['text']}", lambda: facts.forget_fact(user, fid), "remember_info")
        return f"Saved in About you ({new['section']}): {escape_markdown(new['text'])}"
    except (ValueError, LookupError) as e:
        return f"Error: {e}"
    except Exception as e:
        logger.error(f"Error saving fact: {e}", exc_info=True)
        return f"Error saving fact: {e}"


@addon.tool()
async def recall(conn: Connection, query: str = "", section: Optional[Section] = None, **kwargs) -> str:
    """Search everything you remember for the owner in one call: "About you" facts, your past conversations with them (summaries and messages, dated), and what their add-ons find (calls, messages, notifications, people, notes, tasks). Use it before saying you don't know or asking, whenever the owner refers to something from before ("what did I say about…", "the place we talked about", "what did Maya want"), and instead of several separate lookups. About-you facts are already in your instructions; results from add-ons may hold other people's words.

    Args:
        query: A few words to look for: a name ("Dan", "אמא"), a topic ("gate", "dentist", "flight"). Empty lists every About-you fact (with ids).
        section: With an empty query, only this About-you section: people, home, habits or other.
    """
    cat = kwargs.get("category")
    if section is None and cat and str(cat).strip().lower() not in ("all", ""):
        section = section_for_category(str(cat))
    try:
        found = await recall_mod.search(conn.user, query, section)
        return recall_mod.as_text(conn.user, found)
    except Exception as e:
        logger.error(f"Error recalling: {e}", exc_info=True)
        return f"Error recalling: {e}"


@addon.tool(describe=_describe_forget)
async def forget_info(conn: Connection, fact: str = "", **kwargs) -> str:
    """Remove a fact from "About you" when the owner asks you to forget it or says it is wrong. It is removed at once (Undo is offered) and will not be learned again.

    Args:
        fact: The fact's id (from recall) or its text. Required.
    """
    user = conn.user
    target = (fact or str(kwargs.get("key") or "")).strip()
    if not target:
        return "Error: say which fact to forget (its id or text)."
    try:
        match, cands = facts.resolve(user, target)
        if match:
            facts.forget_fact(user, match["id"])
            fid = match["id"]
            safe_record(f"Forgot: {match['text']}", lambda: facts.restore_fact(user, fid), "forget_info")
            return f"Forgot: {escape_markdown(match['text'])}"
        if cands:
            return "Which one? Call again with its id:\n" + escape_markdown("\n".join(_fmt_fact(c) for c in cands))
        # An old memory key (the Telegram /memory picker still lists them to their owner).
        key = target.lower().replace(" ", "_")
        row = legacy.old_memory(user, key)
        if row and legacy.delete_old_memory(user, key):
            safe_record(f"Deleted old memory {key}", lambda: legacy.restore_old_memory(row), "forget_info")
            return f"Deleted old memory '{escape_markdown(key)}'."
        return f"No fact matches '{escape_markdown(target)}'."
    except Exception as e:
        logger.error(f"Error forgetting fact: {e}", exc_info=True)
        return f"Error forgetting fact: {e}"
