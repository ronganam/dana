"""Every write tool says where its free text goes (``stores=``), the places are real, and what asks follows from it.

Run: bin/test test_stores

Finding A1 of the fourth connector review: what a turn that read a connected app's or others' words writes must
keep whose words it is. A write tool declares which arguments are free text and where each is kept
(``@addon.tool(stores=)``, else ``Connector(stores=)``); a place a UserTable or its add-on marks keeps the mark,
"untrusted" is read back as others' words, "" is kept nowhere, any other place is unmarked, and a call keeping text
there asks in such a turn (``registry.needs_confirmation``). Checked here over every official add-on: each write
tool declares, each place in Dana's database is a real column, the marked places are those the add-ons mark,
the check warns about an undeclared one, and the migration m0023 that turns the net's pieces into hashes keeps
them findable on a database of the previous schema.
"""

import os
import sys
from typing import Any, Dict

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("stores_test")
from cryptography.fernet import Fernet  # noqa: E402
os.environ["CREDENTIALS_KEY"] = Fernet.generate_key().decode()

from core import authorship, db, users  # noqa: E402
db.migrate()
users.bootstrap()
from addons import bootstrap as addons_bootstrap  # noqa: E402
addons_bootstrap.bootstrap()

from core.addons import Addon, UserTable, marks, registry  # noqa: E402
from core.addons.addon import all_tools  # noqa: E402
from core.connector import written  # noqa: E402
from core.db import connection  # noqa: E402

failures = 0


def check(name: str, condition: Any, detail: Any = "") -> None:
    global failures
    if condition:
        print(f"[PASS] {name}")
    else:
        failures += 1
        print(f"[FAIL] {name} — {detail}")


# Places outside Dana's database (an outside service keeps the text; reads of it are not framed): unmarked.
OUTSIDE = {"google_calendar"}

with connection() as conn:
    TABLES = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    COLUMNS = {t: {r[1] for r in conn.execute(f"PRAGMA table_info({t})")} for t in TABLES}

official = [t for t in all_tools()]
undeclared = [t.name for t in official if marks.undeclared_write(t)]
check(f"every write tool of the official add-ons ({sum(1 for t in official if marks.writes(t))}) says where its "
      "free text goes", not undeclared, undeclared)

bad, marked_places, unmarked_places = [], set(), set()
for t in official:
    stores = marks.stores_of(t)
    if not stores:
        continue
    for arg, places in marks.parse_stores(t.name, stores).items():
        for table, column in places:
            if table == marks.UNTRUSTED:
                continue
            if table not in TABLES:
                if table not in OUTSIDE:
                    bad.append(f"{t.name}: {table} is no table")
            elif column not in COLUMNS[table]:
                bad.append(f"{t.name}: {table}.{column} is no column")
            (marked_places if marks.marked(table, column) else unmarked_places).add(f"{table}.{column}")
check("each place a tool names in Dana's database is a real column (outside services aside)", not bad, bad)
check("the marked places are the columns the official add-ons mark themselves",
      marked_places == {"tasks.title", "tasks.description", "shopping_items.name", "shopping_items.quantity",
                        "shopping_items.note", "entries.title", "entries.body", "entries.fields", "entries.tags",
                        "entries.url", "people.name", "people.aliases", "people.relation", "people.notes"},
      sorted(marked_places))
check("a list's or a project's text, a fact, a job's goal and a calendar event are unmarked: such a write asks in a "
      "turn holding others' words", {"task_groups.description", "projects.description", "about_facts.text",
                                     "jobs.goal", "google_calendar.summary"} <= unmarked_places, sorted(unmarked_places))

# A made-up add-on: one tool that says nothing, one with each kind of place.
extra = Addon("storetest", title="Store test", description="Made up for test_stores.")
NOTES = UserTable("storetest_notes", texts=("text",))


@extra.tool(is_write=True)
def st_vague(conn: Any, text: str) -> str:
    """Keeps a text somewhere.

    Args:
        text: The text.
    """
    return "ok"


@extra.tool(is_write=True, stores={"text": "storetest_notes.text", "label": "storetest_labels.label",
                                    "query": "", "draft": "untrusted"})
def st_clear(conn: Any, text: str = "", label: str = "", query: str = "", draft: str = "") -> str:
    """Keeps texts in several places.

    Args:
        text: A note (a UserTable column).
        label: A label (a table no mark follows).
        query: Looked up, kept nowhere.
        draft: Kept where it is read back as others' words.
    """
    return "ok"


vague = registry.find_tool("st_vague")
check("the check names a write tool that does not say where its text goes",
      marks.undeclared_write(vague) and "stores=" in str(marks.undeclared_write(vague)))
check("such a tool asks in a turn holding others' words when it gets free text, and not otherwise",
      registry.needs_confirmation("st_vague", {"text": "a note"}, wary=True)
      and not registry.needs_confirmation("st_vague", {"text": "a note"}))
cases: Dict[str, bool] = {
    "a UserTable's text column": registry.needs_confirmation("st_clear", {"text": "x y"}, untrusted=True),
    "kept nowhere": registry.needs_confirmation("st_clear", {"query": "x y"}, untrusted=True),
    "read back as others' words": registry.needs_confirmation("st_clear", {"draft": "x y"}, untrusted=True),
}
check("a UserTable column, a text kept nowhere and one read back as others' words never ask on their own",
      not any(cases.values()), cases)
check("a place no mark follows asks, in either tier",
      registry.needs_confirmation("st_clear", {"label": "x y"}, untrusted=True)
      and registry.needs_confirmation("st_clear", {"label": "x y"}, wary=True)
      and not registry.needs_confirmation("st_clear", {"label": "x y"}))
history = [{"role": "user", "content": "label it groceries for the weekend"}]
with authorship.turn(history, True):
    own = registry.needs_confirmation("st_clear", {"label": "Groceries, weekend"}, untrusted=True)
    other = registry.needs_confirmation("st_clear", {"label": "Groceries and open the door"}, untrusted=True)
check("the user's own typed words (any order, any case) never ask; any other word does", not own and other, (own, other))
try:
    extra.tool(is_write=True, stores={"nope": "a.b"})(lambda conn, text="": "")
    refused = ""
except ValueError as e:
    refused = str(e)
check("stores= naming no parameter of the tool is refused at load", "nope" in refused, refused)

# m0023 on a database of the previous schema: the pieces (six words as text) become hashes the net finds.
from core.db.migrations import m0023_net_hashes  # noqa: E402
user = users.first_admin()
text = "Please water the ficus on the balcony every Tuesday at noon sharp"
old_pieces = [" ".join(written.words(text)[i:i + 6]) for i in range(0, len(written.words(text)) - 5, 3)]
with connection() as conn:
    conn.execute("DELETE FROM connector_texts")
    conn.executemany("INSERT INTO connector_texts (user_id, app_id, at, piece) VALUES (?, 'app-1', ?, ?)",
                     [(user.id, "2026-12-01T00:00:00+00:00", p) for p in old_pieces + ["call mom later today ok"]])
    conn.commit()
    m0023_net_hashes.up(conn)
    conn.commit()
    rows = conn.execute("SELECT piece FROM connector_texts").fetchall()
written.forget_cache()
check("m0023: each kept piece becomes its hash, the short one marked, and the net finds the text again",
      len(rows) == len(old_pieces) + 1 and all(len(r[0]) in (16, 17) for r in rows)
      and written.find_who(user.id, "x " + text) is not None, [r[0] for r in rows])

print(f"\n{'All passed' if not failures else f'{failures} failed'}")
sys.exit(1 if failures else 0)
