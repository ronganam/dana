"""What Dana reads of the shopping list when she goes over everything (docs/looks.md): what is on it, in one line."""

from typing import Optional

from core import cards
from core.addons import News, NewsContext
from core.users import User
from addons.shopping import items, lists
from addons.shopping.addon import addon


@addon.news(rank=70)
def news(user: User, ctx: NewsContext) -> Optional[News]:
    lst = lists.active_list(user)
    left = [i for i in items.list_items(lst) if not i["checked"]]
    if not left:
        return None
    what = ", ".join(i["name"] + (f" ({i['quantity']})" if i["quantity"] else "")
                     + (f" (added by {i['added_by_app']})" if i["added_by_app"] else "") for i in left)
    return News(open=[f"To buy, on “{lst.name}” ({len(left)}): {cards.clip(what, 500)}"])
