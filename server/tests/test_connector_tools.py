"""The add-ons' tools on the connector (docs/connector.md, "First set"): each marked with the name, title and class meant for it, names and titles that read as one surface, words that name only what a connected app has, and Home Assistant's calls that always ask.

Run: bin/test test_connector_tools

One table (add-on, tool, connector name, class) is the first set; nothing else is
marked. Names, core's own tools' too, are ``verb_object`` from one vocabulary (core's
``search`` the one bare verb), at most 64 characters and unique; titles are two to five
words, sentence case, verb first, never "the user's". A tool's words over the connector
(its description, else its docstring, and its parameters, after ``catalog.describe``
puts connector names in) name no tool of Dana's that the connector does not offer, and
none of the Dana-only things Dana's agent reads about (its prompt's lists, the chat
context, ``use_tools``). Home Assistant: with ``control_home_device`` in Robin's app's allowed list, a
light runs, while a lock, an alarm, a garage cover, a cover Dana has not read, a call
aimed at an area and an entity id that is not one are held; without it, all are held.
"""

import os
import re
import sys
from typing import Any, List, Tuple

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("connector_tools_test")
from cryptography.fernet import Fernet  # noqa: E402
os.environ["CREDENTIALS_KEY"] = Fernet.generate_key().decode()

from core import db, users  # noqa: E402

db.migrate()
users.bootstrap()
from addons import bootstrap as addons_bootstrap  # noqa: E402
addons_bootstrap.bootstrap()

from core import access  # noqa: E402
from core.addons import store  # noqa: E402
from core.addons.addon import CONNECTOR_CORE_TOOLS, all_tools, find_tool  # noqa: E402
from core.connector import apps, catalog, policy, tools as core_tools  # noqa: E402
from addons.homeassistant import client as ha_client, states as ha_states  # noqa: E402

results: List[Tuple[str, bool]] = []


def check(name: str, condition: Any, detail: Any = "") -> None:
    results.append((name, bool(condition)))
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f" — {detail}" if detail and not condition else ""))


R, C, O, S = catalog.READ, catalog.CHANGE, catalog.OUTSIDE, catalog.SEND
# The first set: (add-on, Dana's tool, its connector name, its class).
FIRST_SET = [
    ("money", "money_overview", "get_money_overview", R),
    ("money", "money_summary", "get_spending_summary", R),
    ("money", "search_transactions", "search_transactions", R),
    ("money", "recurring_charges", "list_recurring_charges", R),
    ("money", "money_flow", "get_money_flow", R),
    ("money", "money_forecast", "get_balance_forecast", R),
    ("money", "money_over_time", "get_money_over_time", R),
    ("money", "investment_portfolio", "get_investment_portfolio", R),
    ("money", "saving_opportunities", "list_saving_opportunities", R),
    ("money", "meal_card", "get_meal_card", R),
    ("phone", "list_recent_calls", "list_recent_calls", R),
    ("phone", "search_calls", "search_calls", R),
    ("phone", "get_call_transcript", "get_call_transcript", R),
    ("phone", "list_notifications", "list_phone_notifications", R),
    ("phone", "search_notifications", "search_phone_notifications", R),
    ("phone", "list_call_suggestions", "list_call_suggestions", R),
    ("phone", "dismiss_notifications", "dismiss_phone_notifications", C),
    ("phone", "snooze_notifications", "snooze_phone_notifications", C),
    ("phone", "accept_call_suggestion", "accept_call_suggestion", C),
    ("phone", "dismiss_call_suggestion", "dismiss_call_suggestion", C),
    ("whatsapp", "find_last_chats", "list_whatsapp_chats", R),
    ("whatsapp", "get_latest_messages", "read_latest_whatsapp_messages", R),
    ("whatsapp", "read_chat_messages", "read_whatsapp_chat", R),
    ("whatsapp", "search_whatsapp_contact_or_chat", "search_whatsapp_chats", R),
    ("whatsapp", "read_whatsapp_file", "read_whatsapp_file", R),
    ("whatsapp", "send_whatsapp_message", "send_whatsapp_message", S),
    ("telegram_account", "list_telegram_unread", "list_unread_telegram_chats", R),
    ("telegram_account", "read_telegram_chat", "read_telegram_chat", R),
    ("telegram_account", "send_telegram_message", "send_telegram_message", S),
    ("homeassistant", "get_ha_exposed_entities", "list_home_devices", R),
    ("homeassistant", "get_media_players", "list_media_players", R),
    ("homeassistant", "call_ha_service", "control_home_device", O),
    ("homeassistant", "tv_open", "open_on_tv", O),
    ("homeassistant", "tv_volume", "set_tv_volume", O),
    ("people", "list_people", "list_people", R),
    ("people", "get_person", "get_person", R),
    ("people", "update_person", "update_person", C),
    ("tasks", "list_tasks", "list_tasks", R),
    ("tasks", "list_task_groups", "list_task_groups", R),
    ("tasks", "get_zones", "list_places", R),
    ("tasks", "add_task", "add_task", C),
    ("tasks", "update_task", "update_task", C),
    ("tasks", "delete_task", "delete_task", S),
    ("shopping", "get_shopping_list", "get_shopping_list", R),
    ("shopping", "add_shopping_items", "add_shopping_items", C),
    ("shopping", "update_shopping_items", "update_shopping_items", C),
    ("knowledge", "list_projects", "list_knowledge_projects", R),
    ("knowledge", "list_project_entries", "list_knowledge_entries", R),
    ("knowledge", "search_knowledge", "search_knowledge", R),
    ("knowledge", "get_knowledge_item", "get_knowledge_item", R),
    ("knowledge", "save_knowledge_item", "add_knowledge_item", C),
    ("knowledge", "update_knowledge_item", "update_knowledge_item", C),
    ("watches", "list_watches", "list_watch_rules", R),
    ("watches", "pause_watch", "pause_watch_rule", C),
    ("watches", "resume_watch", "resume_watch_rule", C),
    ("watches", "create_watch", "add_watch_rule", O),
    ("essentials", "where_was_i", "list_place_visits", R),
    ("essentials", "get_weather", "get_weather", R),
    ("essentials", "get_current_time", "get_current_time", R),
]
# One vocabulary: list_ a listing, search_ a query, get_ one thing in full, read_ messages and files,
# add_ / update_ / delete_ / send_ changes; the few actions none of those says.
VERBS = ("list", "search", "get", "read", "add", "update", "delete", "send",
         "dismiss", "snooze", "accept", "pause", "resume", "control", "open", "set", "ask")
# Words a title keeps capitalised.
PROPER = {"WhatsApp", "Telegram", "TV", "TVs", "Dana"}
# Things only Dana's own agent has: never named to a connected app.
DANA_ONLY = ("the prompt's", "prompt's player list", "the chat context", "Home Devices list", "use_tools")

marked = [t for t in all_tools() if t.connector is not None]
# Every face on the connector: (connector name, title), core's own first.
FACES = [(t.name, t.title) for t in core_tools.CORE.values()] + [(t.connector.name, t.connector.title) for t in marked]


def test_first_set() -> None:
    got = sorted((t.addon, t.name, t.connector.name, catalog.tool_class(t)) for t in marked)
    check("the first set is marked, each with its connector name and class, and nothing else is",
          got == sorted(FIRST_SET), sorted(set(got) ^ set(FIRST_SET)))


def test_names_and_titles() -> None:
    names = [name for name, _ in FACES]
    bad_names = [n for n in names if len(n) > 64 or n != "search"
                 and not re.fullmatch(rf"({'|'.join(VERBS)})_[a-z0-9]+(_[a-z0-9]+)*", n)]
    check("names (core's and the add-ons'): verb_object from one vocabulary, at most 64 characters", not bad_names,
          bad_names)
    check("names: unique; core's are the reserved ones", len(set(names)) == len(names)
          and list(core_tools.CORE) == list(CONNECTOR_CORE_TOOLS), names)
    bad_titles = []
    for name, title in FACES:
        words = title.split()
        verb = words[0].lower() if words else ""
        if not 2 <= len(words) <= 5 or not title[0].isupper() or "user's" in title \
                or any(w[0].isupper() and w.strip("'s") not in PROPER for w in words[1:]) \
                or not (verb in VERBS or verb in name or verb in ("summarize", "see", "forecast", "track", "check")):
            bad_titles.append(title)
    check("titles: two to five words, sentence case, verb first, never 'the user's'", not bad_titles, bad_titles)


def test_words() -> None:
    """What a connected app reads names only tools it may call, by the names it has for them, and
    nothing only Dana's own agent has."""
    dana_names = {t.name for t in all_tools()}
    offered = {name for name, _ in FACES}
    stray, dana_only = [], []
    faces = [catalog.describe(t) for t in marked] + [t.describe() for t in core_tools.CORE.values()]
    for described in faces:
        texts = [described["description"]] + [str(p.get("description") or "")
                                              for p in described["inputSchema"].get("properties", {}).values()]
        text = " ".join(texts)
        for word in set(re.findall(r"[a-z][a-z0-9]*_[a-z0-9_]+", text)):
            if word in dana_names and word not in offered:
                stray.append(f"{described['name']}: {word}")
        dana_only += [f"{described['name']}: {what}" for what in DANA_ONLY if what in text]
    check("descriptions and parameters name no tool a connected app lacks or calls by another name", not stray,
          sorted(stray))
    check("descriptions and parameters name nothing only Dana's own agent has", not dana_only, dana_only)
    call = next(t for t in marked if t.name == "call_ha_service")
    entity = catalog.describe(call)["inputSchema"]["properties"]["entity_id"]["description"]
    own = call.schema["function"]["parameters"]["properties"]["entity_id"]["description"]
    check("Dana's agent reads its own words; the connector its params and connector names",
          "get_ha_exposed_entities" in own and "Home Devices list" in own and "list_home_devices" in entity, entity)
    tasks_location = catalog.describe(find_tool("add_task"))["inputSchema"]["properties"]["location"]["description"]
    check("a docstring naming a marked tool shows its connector name (whole identifiers only)",
          "list_places" in tasks_location and "get_zones" not in tasks_location, tasks_location)
    short = [t.connector.name for t in marked if t.connector.description is not None
             and not 1 <= len(re.findall(r"(?<!e\.g)[.!?](\s|$)", t.connector.description)) <= 3]
    check("a description of the connector's own is one to three sentences", not short, short)


def test_home_assistant_asks() -> None:
    robin = users.first_admin() or users.create("Robin", access.ADMIN)
    creds = {"host": "http://ha-robin.invalid", "token": "tok-robin"}
    store.connect(robin, "homeassistant", credentials=creds)
    conn = store.get(robin, "homeassistant")
    tracker = ha_states.tracker_for(conn)
    tracker.load([{"entity_id": "light.kitchen", "state": "off", "attributes": {}},
                  {"entity_id": "lock.front_door", "state": "locked", "attributes": {}},
                  {"entity_id": "alarm_control_panel.home", "state": "armed_away", "attributes": {}},
                  {"entity_id": "cover.garage", "state": "closed", "attributes": {"device_class": "garage"}},
                  {"entity_id": "cover.blinds", "state": "open", "attributes": {"device_class": "blind"}}])
    check("the tracker is Robin's", ha_states.known_entities(robin).get("cover.garage") is not None
          and ha_client.signature(conn) == tracker.signature)
    tool = find_tool("call_ha_service")
    _, plain = apps.create(robin, "Claude", ["homeassistant"])
    _, trusted = apps.create(robin, "Claude at home", ["homeassistant"], allowed=["control_home_device"])
    cases = [
        ("a light", {"domain": "light", "service": "turn_on", "entity_id": "light.kitchen"}, "run"),
        ("a blind", {"domain": "cover", "service": "open_cover", "entity_id": "cover.blinds"}, "run"),
        ("a lock", {"domain": "lock", "service": "unlock", "entity_id": "lock.front_door"}, "hold"),
        ("a lock through another domain", {"domain": "homeassistant", "service": "turn_off",
                                           "entity_id": "lock.front_door"}, "hold"),
        ("an alarm", {"domain": "alarm_control_panel", "service": "alarm_disarm",
                      "entity_id": "alarm_control_panel.home"}, "hold"),
        ("a garage cover", {"domain": "cover", "service": "open_cover", "entity_id": "cover.garage"}, "hold"),
        ("a cover Dana has not read", {"domain": "cover", "service": "open_cover", "entity_id": "cover.gate"}, "hold"),
        ("a light and a whole area", {"domain": "light", "service": "turn_on", "entity_id": "light.kitchen",
                                      "service_data": {"area_id": "hall"}}, "hold"),
        ("not an entity id", {"domain": "light", "service": "turn_on", "entity_id": "all"}, "hold"),
    ]
    got = {what: (policy.decide(trusted, robin, tool, args).action, policy.decide(plain, robin, tool, args).action)
           for what, args, _ in cases}
    want = {what: (action, "hold") for what, _, action in cases}
    check("control_home_device allowed: a light and a blind run; a lock, an alarm, a garage, an unknown cover, an "
          "area and a non-entity are held; not allowed: all held", got == want, got)
    store.update(robin, "homeassistant", settings={"connector_ask_cover_classes": "blind"})
    blind = policy.decide(trusted, robin, tool, {"domain": "cover", "service": "open_cover",
                                                 "entity_id": "cover.blinds"}).action
    garage = policy.decide(trusted, robin, tool, {"domain": "cover", "service": "open_cover",
                                                  "entity_id": "cover.garage"}).action
    check("the cover classes are the add-on's setting", (blind, garage) == ("hold", "run"), (blind, garage))
    check("Dana's own agent is not changed: call_ha_service has no confirm rule",
          not tool.confirm and catalog.allowable(tool))


test_first_set()
test_names_and_titles()
test_words()
test_home_assistant_asks()
failed = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(failed)}/{len(results)} passed")
sys.exit(1 if failed else 0)
