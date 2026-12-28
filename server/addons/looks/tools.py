"""Looks in the chat: what Dana suggests, a look now, and what the user says about her ideas."""

from core.addons import Connection
from core.text import untrusted
from addons.looks import look, steps, store
from addons.looks.addon import addon


@addon.tool(untrusted_result=True, lookup=False)
def get_ideas(conn: Connection) -> str:
    """What Dana suggests the user do now, from going over their messages, mail, calendar and reminders: each with why
    and the step prepared for it. Also what they put off, and the rules they gave about ideas."""
    shown = store.ideas(conn.user, (store.OPEN,))
    out = []
    for i in shown:
        out.append(f"- {i['title']}: {i['why']}" + "".join(f"\n  Prepared ({s['button']}): {steps.shown(steps.fresh(conn.user, s))}" for s in i["steps"]))
    later = store.ideas(conn.user, (store.LATER,))
    if later:
        out.append("Put off: " + "; ".join(i["title"] for i in later))
    told = store.rules(conn.user)
    if told:
        out.append("What the user said about ideas: " + "; ".join(f"[{r['id']}] {r['text']}" for r in told))
    last = store.last_whole(conn.user)
    head = f"Last look: {last:%a %H:%M}." if last else "No look yet."
    if not shown:
        head += " Nothing is suggested now."
    return head + ("\n" + untrusted("ideas", "\n".join(out)) if out else "")


@addon.tool(is_write=True, stores={})
async def look_now(conn: Connection) -> str:
    """Go over everything new and open now, and suggest what is worth doing. Takes a few minutes; the ideas come on the
    day and as a notification."""
    return "Started. It takes a few minutes; what comes of it shows on the day." if look.begin(conn.user, store.ASKED) else "A look is running already."


@addon.tool(is_write=True, stores={"rule": "look_rules.text"})
def add_look_rule(conn: Connection, rule: str) -> str:
    """Keep what the user says about Dana's ideas, followed from the next look on: "nothing about the gym", "always tell
    me when a bill went up".

    Args:
        rule: What they said, in their words, one sentence.
    """
    if not rule.strip():
        return "Error: say what the rule is."
    store.add_rule(conn.user, rule)
    return "Kept."
