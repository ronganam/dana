"""``python -m addons.looks [kind] [--user ID] [--tell]``: one look now, printed. Its ideas are kept, but nobody is told
without ``--tell``. Beside a running server it only shares the database."""

import argparse
import asyncio
import json
import logging

from core import clock, usage, users
from core.addons import loader


async def main() -> None:
    p = argparse.ArgumentParser(prog="python -m addons.looks")
    p.add_argument("kind", nargs="?", default="asked")
    p.add_argument("--user", default="")
    p.add_argument("--tell", action="store_true")
    p.add_argument("--news", action="store_true", help="only print what there is to read; no model")
    a = p.parse_args()
    loader.load()
    usage.install()
    logging.getLogger("addons.looks.look").setLevel(logging.DEBUG)
    logging.getLogger("addons.looks.look").addHandler(logging.StreamHandler())
    from addons.looks import ideas, look, store
    from core.addons import NewsContext
    user = users.get(a.user) if a.user else users.first_admin()
    if user is None:
        raise SystemExit("There is no such user")
    with users.acting_as(user):
        if a.news:
            now = clock.now()
            print(look._listed(await look.gather(user, NewsContext(now=now, since=now - look.FIRST_SINCE, week=a.kind == store.WEEK))))
            return
        look_id = await look.look(user, a.kind, tell=a.tell)
    usage.flush_sync()
    print(json.dumps(store.look(user, look_id), ensure_ascii=False, indent=1))
    for i in store.ideas(user, look_id=look_id):
        print(json.dumps(ideas.to_wire(i), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    asyncio.run(main())
