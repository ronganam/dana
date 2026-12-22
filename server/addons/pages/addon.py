"""The ``pages`` addon: "tell me when this page changes". Dana looks at the web pages the user's watches name and
tells the watches what is new on them (docs/pages.md). It does nothing until a watch names a page."""

from core.addons import Addon, Need, PromptPart, SayKind, Touches, store as connections
from core.users import User
from addons.pages import store
from addons.pages.event_types import EVENTS


def _turned_off(user: User) -> None:
    if not connections.is_connected(user, store.ADDON):
        store.drop(user, [page.url for page in store.all_of(user)])


addon = Addon(
    store.ADDON, order=180, default_on=True, title="Web pages", icon="globe",
    description="Tells you when a web page you name changes",
    features=("Looks at the page every half hour or so, and tells you only what you asked about",
              "Knows a page's price, so “under 300” is exact when the page names one",
              "Leaves alone pages behind a sign-in, and sites that ask programs not to look"),
    examples=("Tell me when tickets go on sale on example.com/tickets",
              "Tell me when the price on example.com/lamp drops under 300",
              "Tell me when registration opens on example.com/course"),
    needs=(Need("addon", "watches", "What you ask to be told about a page is a watch"),),
    touches=Touches(hosts=("the web pages your watches name",)),
    events=EVENTS,
    says=(SayKind("broken", "A page can't be followed any more", "moment"),),
    on_change=_turned_off,
    prompt_parts=(
        PromptPart("guides", "WEB PAGES: “tell me when this page changes”, tickets on sale, a price drop, registration "
                   "opening: create_watch, its request holding the page's address exactly as the user wrote it. No "
                   "address? Ask for it, or find it with web_search and show it to the user first; never make one up. "
                   "Say until when Dana looks (30 days unless they said).", rank=41, needs=("watches",)),
    ),
)
