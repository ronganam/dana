"""The event the ``pages`` addon emits for the event catalog (../docs/addons.md, "Events"): ``pages.page.changed``,
once per piece of news on a page an active watch names; and how such a watch is set up (``EventType.follow``): its
address must be the user's, and the page must be one Dana can read (docs/pages.md)."""

from typing import Any, Dict, List, Optional

from core import events, web_address
from core.addons import EventType, Follow, NeedsUser
from core.users import User
from addons.pages import fetch, store

EVENT = "pages.page.changed"
# How long a watch on a page lasts unless the user says.
DAYS = 30
ASK = "Which page? Dana needs its web address, as you would open it in a browser."
ONE = "give the page's exact address as ONE condition {field: url, op: eq}; for two pages, one trigger each"
_SAID = {"lt": "less than {0}", "lte": "{0} or less", "gt": "more than {0}", "gte": "{0} or more",
         "between": "between {0} and {1}", "eq": "{0}", "approx": "about {0}"}


def _conditions(trigger: Dict[str, Any], field: str) -> List[Dict[str, Any]]:
    return [c for c in trigger.get("where") or [] if c.get("field") == field]


def check(trigger: Dict[str, Any], words: Optional[str]) -> str:
    """The trigger names one page, by an address that stands in the user's ``words`` (never one the watch builder
    thought of); put right when the words hold just one."""
    given = _conditions(trigger, "url")
    written = web_address.find(words) if words is not None else []
    if words is not None and not written:
        raise NeedsUser(ASK)
    if len(given) != 1 or given[0].get("op") != "eq":
        if len(written) != 1:
            return ONE
        given = [{"field": "url", "op": "eq", "value": written[0]}]
    try:
        url = web_address.clean(str(given[0].get("value") or ""))
    except web_address.NotAnAddress as e:
        if len(written) != 1:
            return str(e)
        url = written[0]
    if words is not None:
        same = next((w for w in written if web_address.same(w, url)), written[0] if len(written) == 1 else None)
        if same is None:
            return f"{url} is not in the request; its addresses: {', '.join(written)}"
        url = same
    trigger["where"] = [{"field": "url", "op": "eq", "value": url},
                        *(c for c in trigger.get("where") or [] if c.get("field") != "url")]
    return ""


def money(price: float, currency: str) -> str:
    """``289 ILS``, ``1,299.90 USD``."""
    return f"{price:,.2f}".removesuffix(".00") + (f" {currency}" if currency else "")


async def start(user: User, trigger: Dict[str, Any]) -> str:
    """Look at the page before the watch starts: it must be one Dana can read. A limit on a price the page does not
    name clearly becomes a question for the watch's own judge."""
    url = _conditions(trigger, "url")[0]["value"]
    followed = events.interest(user.id, EVENT, "url") or frozenset()
    if url not in followed and len(followed) >= store.MAX_PAGES:
        raise ValueError(f"Dana follows at most {store.MAX_PAGES} pages for you: remove or pause a watch on another "
                         "page first.")
    try:
        seen = await fetch.look(url)
    except fetch.Unreadable as e:
        raise ValueError(f"Dana can't follow {url}: {e.words}") from None
    limits = _conditions(trigger, "price")
    if not limits:
        return ""
    if seen.reading is not None and seen.reading.price is not None:
        return f"The price on the page now: {money(seen.reading.price, seen.reading.currency)}."
    trigger["where"] = [c for c in trigger["where"] if c.get("field") != "price"]
    asked = [_SAID[c["op"]].format(c.get("value"), c.get("value2")) for c in limits if c["op"] in _SAID]
    if asked:
        question = f"Does the page now show a price that is {' and '.join(asked)} for what is asked about?"
        trigger["semantic"] = f"{trigger['semantic']} {question}" if trigger.get("semantic") else question
    return "The page doesn't name one clear price, so Dana will judge it from what changes on the page."


EVENTS = (
    EventType(EVENT, "something new on a web page the user named by its address (tickets on sale, a price, registration "
              "opening): Dana looks at it every half hour or so", {
                  "url": "str the page's exact address as the user wrote it; ALWAYS one condition {url eq address}, one "
                         "trigger per page",
                  "title": "str the page's title",
                  "what": "str what is new on the page, in a line (put {what} and {url} in the notify text)",
                  "before": "str that place on the page before the change",
                  "after": "str that place on the page now; what the user waits for (on sale, open, in stock) is a "
                           "semantic question about the page now, never keywords; none when any change will do",
                  "price": "num the page's new price; there only when its price changed ('under 300' → price lt 300, "
                           "with no semantic)"},
              follow=Follow("url", DAYS, check, start, store.looked_at)),
)
