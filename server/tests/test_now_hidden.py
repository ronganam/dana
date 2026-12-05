"""Hidden on Now (core/now_hidden.py, core/now.py, core/now_api.py): a hidden card keeps what it was (from the
cards Now last showed), the Hidden list (newest first, "for good" vs a time, rows from before the snapshot with a
generic title), bringing one back (with Undo), "Fewer like this" per kind (one card of the kind at a time, listed,
reversible with Undo, refused for approvals), and the API per user (another user's card is not theirs to bring back).
Writes / compares ``tests/fixtures/now_hidden_web.json`` (WRITE_WEB_FIXTURE=1 rewrites it).

Run: bin/test test_now_hidden

A test addon ``nh`` (a DANA_ADDON_DIRS folder) puts three ``nh`` cards on Now. Robin and Gal have it, Maya does not.
"""
import asyncio
import datetime
import json
import os
import textwrap
from pathlib import Path
from typing import Any, Dict, List, Tuple

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("now_hidden_test")
ROOT = Path(testenv.scratch_path("addon_dirs"))
(ROOT / "nh").mkdir(parents=True)
(ROOT / "nh" / "addon.py").write_text("from core.addons import Addon\naddon = Addon('nh', description='Hidden test')\n")
(ROOT / "nh" / "hooks.py").write_text(textwrap.dedent('''\
    from core.addons import Card
    from addons.nh.addon import addon

    @addon.now_cards
    def cards(user, ctx):
        return [Card(id=f"nh:{n}", kind="nh", source="Plants", title=f"Water plant {n} for {user.name}")
                for n in (1, 2, 3) if f"nh:{n}" not in ctx.hidden]
    '''))
os.environ["DANA_ADDON_DIRS"] = str(ROOT)

from aiohttp import web  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

from core import cards, db, users  # noqa: E402
db.migrate()
users.bootstrap()
import addons  # noqa: E402,F401  (loads every addon, nh included)
from core import now as now_mod, now_api, now_hidden, undo  # noqa: E402
from core.addons import store  # noqa: E402
from core.auth import setup_auth  # noqa: E402
from core.db import get_db_connection  # noqa: E402

results: List[Tuple[str, bool]] = []
FIXTURE = Path(__file__).parent / "fixtures" / "now_hidden_web.json"


def check(name: str, cond: Any, detail: Any = "") -> None:
    results.append((name, bool(cond)))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))


ROBIN = users.first_admin()
GAL = users.create("Gal")
MAYA = users.create("Maya")
for u in (ROBIN, GAL):
    store.connect(u, "nh")
AUTH = {u.id: {"Authorization": f"Bearer {users.issue_token(u.id, 'test')[0]}"} for u in (ROBIN, GAL, MAYA)}


def nh_ids(screen: Dict[str, Any]) -> List[str]:
    return [i["id"] for i in screen["items"] if i.get("kind") == "nh"]


async def test_snapshot_and_list() -> None:
    screen = await now_mod.build(ROBIN)
    check("Now: Robin's three nh cards", nh_ids(screen) == ["nh:1", "nh:2", "nh:3"], nh_ids(screen))
    cards.hide_with_undo(ROBIN, "nh:2", cards.FAR, "Dismissed", reason="dismiss")
    later = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=3)
    now_hidden.hide(ROBIN, "nh:3", later, "snooze")
    with get_db_connection() as conn:   # a row hidden before Dana kept what it was
        conn.execute("INSERT INTO now_hidden (user_id, item_id, until, reason, created_at) VALUES (?, ?, ?, ?, ?)",
                     (ROBIN.id, "check:backups", "9999-12-31T00:00:00+00:00", "ignore", "2026-01-01T00:00:00+00:00"))
        conn.commit()
    listed = now_hidden.listed(ROBIN)
    by_id = {i["id"]: i for i in listed["items"]}
    check("listed: the dismissed card with its title, kind and source, hidden for good",
          by_id.get("nh:2", {}).get("title") == f"Water plant 2 for {ROBIN.name}" and by_id["nh:2"]["kind"] == "nh"
          and by_id["nh:2"]["source"] == "Plants" and by_id["nh:2"]["until"] is None
          and by_id["nh:2"]["reason"] == "dismiss", by_id.get("nh:2"))
    shown_until = by_id.get("nh:3", {}).get("until")
    check("listed: the snoozed one until its time", shown_until is not None
          and abs((datetime.datetime.fromisoformat(shown_until) - later).total_seconds()) < 2, by_id.get("nh:3"))
    check("listed: an old row without a snapshot gets a generic title and its kind from the id",
          by_id.get("check:backups", {}).get("title") == "A card you hid"
          and by_id["check:backups"]["kind"] == "check" and by_id["check:backups"]["source"] == "Check")
    check("listed: newest first", [i["id"] for i in listed["items"]][-1] == "check:backups")
    check("listed: Gal has nothing hidden", now_hidden.listed(GAL) == {"items": [], "fewer": []})
    screen = await now_mod.build(ROBIN)
    check("Now: the hidden cards are gone", nh_ids(screen) == ["nh:1"], nh_ids(screen))

    res = now_mod.restore_hidden(ROBIN, "nh:2")
    check("restore: back on Now, with Undo", res["ok"] and res.get("undo_id")
          and nh_ids(await now_mod.build(ROBIN)) == ["nh:1", "nh:2"])
    await undo.run(res["undo_id"])
    check("restore undone: hidden again, as it was",
          now_hidden.row(ROBIN, "nh:2") is not None
          and now_hidden.row(ROBIN, "nh:2")["title"] == f"Water plant 2 for {ROBIN.name}")
    try:
        now_mod.restore_hidden(GAL, "nh:2")
        refused = 0
    except cards.ActError as e:
        refused = e.status
    check("restore: Gal cannot bring back Robin's card (404)", refused == 404 and now_hidden.row(ROBIN, "nh:2"))


async def test_fewer() -> None:
    res = now_mod.set_fewer(GAL, "nh", True)
    screen = await now_mod.build(GAL)
    check("fewer: Gal sees one nh card at a time", res["ok"] and nh_ids(screen) == ["nh:1"], nh_ids(screen))
    check("fewer: Robin still sees all of his", len(nh_ids(await now_mod.build(ROBIN))) >= 1
          and now_hidden.fewer_kinds(ROBIN) == set())
    listed = now_hidden.listed(GAL)
    check("fewer: listed with its words, not as a card",
          listed["items"] == [] and listed["fewer"] and listed["fewer"][0]["kind"] == "nh"
          and listed["fewer"][0]["label"] == "Nh cards", listed)
    off = now_mod.set_fewer(GAL, "nh", False)
    check("fewer off: all of them again", off["ok"] and nh_ids(await now_mod.build(GAL)) == ["nh:1", "nh:2", "nh:3"])
    await undo.run(off["undo_id"])
    check("fewer off undone: one at a time again", now_hidden.fewer_kinds(GAL) == {"nh"})
    try:
        now_mod.set_fewer(GAL, "approval", True)
        refused = False
    except cards.ActError:
        refused = True
    check("fewer: refused for approvals (Dana waits for those)", refused)
    check("fewer(): never thins approvals", len(now_mod.fewer(
        [{"kind": "approval", "id": "approval:a"}, {"kind": "approval", "id": "approval:b"}], {"approval"})) == 2)


async def test_api() -> None:
    app = web.Application()
    setup_auth(app)
    now_api.setup(app)
    async with TestClient(TestServer(app)) as c:
        r = await c.get("/api/now/hidden", headers=AUTH[ROBIN.id])
        body = await r.json()
        check("GET /api/now/hidden: Robin's", r.status == 200 and {i["id"] for i in body["items"]} >= {"nh:2", "nh:3"})
        if os.environ.get("WRITE_WEB_FIXTURE"):
            sample = {"items": [dict(i, until=i["until"] and "2026-12-05T21:00:00+02:00",
                                     hidden_at="2026-12-05T18:00:00+02:00") for i in body["items"]],
                      "fewer": [{"kind": "nh", "label": "Nh cards", "since": "2026-12-05T18:05:00+02:00"}]}
            FIXTURE.write_text(json.dumps(sample, indent=2, ensure_ascii=False) + "\n")
        fixture = json.loads(FIXTURE.read_text())
        check("fixture now_hidden_web.json: the same fields as the API",
              set(fixture) == set(body) and all(set(i) == set(fixture["items"][0]) for i in body["items"]))
        r = await c.get("/api/now/hidden", headers=AUTH[MAYA.id])
        check("GET /api/now/hidden: Maya's own (empty)", (await r.json()) == {"items": [], "fewer": []})
        r = await c.post("/api/now/hidden/restore", headers=AUTH[MAYA.id], json={"id": "nh:3"})
        check("POST restore by Maya: 404, Robin's stays", r.status == 404 and now_hidden.row(ROBIN, "nh:3"))
        r = await c.post("/api/now/hidden/restore", headers=AUTH[ROBIN.id], json={"id": "nh:3"})
        check("POST restore by Robin", r.status == 200 and (await r.json())["ok"] and not now_hidden.row(ROBIN, "nh:3"))
        r = await c.post("/api/now/fewer", headers=AUTH[ROBIN.id], json={"kind": "nh", "on": True})
        check("POST fewer: Robin's only", r.status == 200 and now_hidden.fewer_kinds(ROBIN) == {"nh"}
              and now_hidden.fewer_kinds(MAYA) == set())
        r = await c.post("/api/now/fewer", headers=AUTH[ROBIN.id], json={"kind": "approval", "on": True})
        check("POST fewer approval: 400", r.status == 400)
        r = await c.get("/api/now/hidden")
        check("GET /api/now/hidden: signed-in only", r.status == 401)


async def main() -> None:
    await test_snapshot_and_list()
    await test_fewer()
    await test_api()


asyncio.run(main())
failed = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(failed)}/{len(results)} passed")
raise SystemExit(1 if failed else 0)
