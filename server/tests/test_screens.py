"""Add-on screens (core/screens.py, core/screens_api.py): declaring them, validation of what a screen returns, the list per user, drawing one with params, screen actions (Done, message, undo, refusals, next screen), tool actions with Dana's confirmation rule, isolation (an addon the user does not have, another addon's tool) and the wire fixture (tests/fixtures/screens_web.json).

Run: bin/test test_screens  (WRITE_WEB_FIXTURE=1 rewrites the fixture from the code)

An installed addon ``garden`` (a DANA_ADDON_DIRS folder) declares two screens, two actions and
two tools (one asks first); ``shed`` declares a broken screen. Robin and Gal have garden,
Maya does not.
"""

import asyncio
import datetime
import json
import os
import textwrap
import zoneinfo
from pathlib import Path
from typing import Any, Dict, List, Tuple

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("screens_test")
os.environ["TIMEZONE"] = "Asia/Jerusalem"

ROOT = Path(testenv.scratch_path("addon_dirs"))
for name in ("garden", "shed"):
    (ROOT / name).mkdir(parents=True)
(ROOT / "garden" / "addon.py").write_text("from core.addons import Addon\naddon = Addon('garden', title='Garden', "
                                          "description='Screens test')\n")
(ROOT / "garden" / "tools.py").write_text(textwrap.dedent('''\
    from addons.garden.addon import addon

    BEDS = {}   # user id -> list of names

    @addon.tool(is_write=True)
    def garden_weed(conn, bed: str) -> str:
        """Weed a bed.

        Args:
            bed: Its name.
        """
        if bed == "nowhere":
            return "Error: no such bed."
        BEDS.setdefault(conn.user.id, []).append(bed)
        return f"Weeded {bed}."

    @addon.tool(confirm=True)
    def garden_dig_up(conn, bed: str) -> str:
        """Dig up a bed for good.

        Args:
            bed: Its name.
        """
        BEDS.setdefault(conn.user.id, []).append("dug:" + bed)
        return "Dug up."
    '''))
(ROOT / "garden" / "hooks.py").write_text(textwrap.dedent('''\
    from core import screens, undo
    from core.screens import Action, Done, Filters, Input, Open, Option, Row, Screen, Section
    from addons.garden.addon import addon

    CALLS = []
    BED_CHOICES = [Option("north", "North bed", hint="ערוגה צפונית"), Option("south", "South bed")]

    @addon.screen("beds", title="Garden", icon="sprout", description="Your beds", order=20, refresh=60)
    def beds(user, ctx):
        CALLS.append(("beds", user.id, dict(ctx.params)))
        season = ctx.params.get("season", "spring")
        return Screen("Garden", f"Season: {season}", sections=[
            Section("Beds", rows=[
                Row("ערוגת עגבניות", "Tomatoes · watered today", icon="sprout", state="Fine", tone="good",
                    open=Open("bed", {"id": 1})),
                Row("Herbs", "Basil, mint", initials="HB", value="3 plants",
                    menu=[Action("Dig up", tool="garden_dig_up", args={"bed": "Herbs"}, destructive=True)]),
                Row("Back bed", "Weeds coming", icon="flame",
                    action=Action("Weed", tool="garden_weed", args={"bed": "Back bed"})),
            ], empty="No beds yet."),
            Section("Notes", text="Water before nine; the hose is by the shed."),
            Section("Show", inputs=[
                Input("season", "Season", type="choice", value=season,
                      options=[Option("spring", "Spring"), Option("autumn", "Autumn")]),
                Input("count", "How many", type="number", value=2),
                Input("wet", "Only wet beds", type="toggle", value=False),
                Input("day", "Day", type="date", value="2026-12-07"),
                Input("at", "At", type="time", value="08:30", placeholder="HH:MM"),
                Input("name", "Name", required=True, placeholder="A bed"),
            ], submit=Action("Show", open=Open("beds"))),
            Section("Write it down", inputs=[
                Input("bed", "Bed", required=True, placeholder="Which bed"),
                Input("notes", "Notes", type="multiline", value="Stake the tall ones.\\nלהשקות לפני תשע",
                      placeholder="Anything to remember"),
            ], submit=Action("Save", action="note")),
        ], primary=Action("Add a bed", action="add", args={"kind": "raised"}),
           filters=Filters([Input("from_bed", "From", type="choice", value="north", options=BED_CHOICES),
                            Input("to_bed", "To", type="choice", value="south", options=BED_CHOICES),
                            Input("when", "When", type="choice", value="now",
                                  options=[Option("now", "Now"), Option("later", "Later")])],
                           swap=("from_bed", "to_bed")))

    @addon.screen("bed", title="A bed", nav=False, web=False)
    def bed(user, ctx):
        if ctx.params.get("id") != "1":
            raise screens.Refused("No such bed.", 404)
        return Screen("ערוגת עגבניות", "Tomatoes", sections=[Section("", rows=[Row("Water", value="Daily"), Row("What it cost", action=Action("Open", link="/money"))])],
                      primary=Action("Done", action="done", confirm="Mark it done?"))

    @addon.screen("hidden", title="Hidden", nav=False)
    def hidden(user, ctx):
        return Screen("Hidden")

    @addon.screen_action("add")
    async def add(user, args):
        CALLS.append(("add", user.id, dict(args)))
        if not args.get("name"):
            raise screens.Refused("Give the bed a name.")
        if args["name"] == "boom":
            raise ValueError("A bed called boom? No.")
        return Done(f"Added {args['name']}", undo.record("Add a bed", lambda: None, source="garden"),
                    open=Open("bed", {"id": 1}))

    @addon.screen_action("note")
    async def note(user, args):
        CALLS.append(("note", user.id, dict(args)))
        return "Saved"

    @addon.screen_action("done")
    async def done(user, args):
        CALLS.append(("done", user.id, dict(args)))
        return "Marked done"
    '''))
(ROOT / "shed" / "addon.py").write_text("from core.addons import Addon\naddon = Addon('shed', description='Broken')\n")
(ROOT / "shed" / "hooks.py").write_text(textwrap.dedent('''\
    from core.screens import Action, Filters, Input, Open, Row, Screen, Section
    from addons.shed.addon import addon

    MODE = {"m": "two"}

    @addon.screen("tools", title="Shed", web=False)
    async def tools(user, ctx):
        m = MODE["m"]
        if m == "two":   # two trailing things
            return Screen("Shed", sections=[Section("", rows=[Row("Rake", value="1", state="ok")])])
        if m == "icon":
            return Screen("Shed", sections=[Section("", rows=[Row("Rake", icon="not-an-icon")])])
        if m == "tool":  # another addon's tool
            return Screen("Shed", sections=[Section("", rows=[Row("Rake", action=Action("Weed", tool="garden_weed"))])])
        if m == "action":
            return Screen("Shed", sections=[Section("", rows=[Row("Rake", action=Action("Go", action="nope"))])])
        if m == "swap":  # swapping a filter with one that is not there
            return Screen("Shed", filters=Filters([Input("a", "A")], swap=("a", "b")))
        if m in ("long", "long_open", "long_filter"):
            ask = Input("n", "Notes", type="multiline", value="x" * (4001 if m == "long" else 4000))
            if m == "long_filter":
                return Screen("Shed", filters=Filters([ask]))
            return Screen("Shed", sections=[Section("", inputs=[ask], submit=Action(
                "Go", open=Open("tools")) if m == "long_open" else Action("Go", action="go"))])
        if m == "link":  # another site
            return Screen("Shed", primary=Action("Go", link="//evil.example"))
        if m == "link_form":
            return Screen("Shed", sections=[Section("", inputs=[Input("n", "Name")], submit=Action("Go", link="/money"))])
        if m == "dict":
            return {"title": "Shed"}
        return Screen("Shed")

    @addon.screen_action("go")
    async def go(user, args):
        return "Gone"
    '''))
os.environ["DANA_ADDON_DIRS"] = str(ROOT)

from aiohttp import web  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

from core import clock, db, screens, screens_api, undo, users  # noqa: E402
from core.addons import Addon, Nav, Page, store  # noqa: E402
from core.auth import setup_auth  # noqa: E402

db.migrate()
users.bootstrap()
from addons.garden import hooks as garden  # noqa: E402
from addons.garden import tools as garden_tools  # noqa: E402
from addons.shed import hooks as shed  # noqa: E402

FIXTURE = testenv.FIXTURES / "screens_web.json"
TZ = zoneinfo.ZoneInfo("Asia/Jerusalem")
CLOCK = {"t": datetime.datetime(2026, 12, 7, 8, 0, tzinfo=TZ)}
clock.now = lambda: CLOCK["t"]
results: List[Tuple[str, bool]] = []


def check(name: str, cond: Any, detail: Any = "") -> None:
    results.append((name, bool(cond)))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))


ROBIN = users.first_admin()
assert ROBIN is not None
GAL = users.create("Gal")
MAYA = users.create("Maya")
for u in (ROBIN, GAL):
    store.connect(u, "garden")
store.connect(ROBIN, "shed")
AUTH = {u.id: {"Authorization": f"Bearer {users.issue_token(u.id, 'test')[0]}"} for u in (ROBIN, GAL, MAYA)}


def build_app() -> web.Application:
    app = web.Application()
    setup_auth(app)
    screens_api.setup(app)
    return app


def test_declaring() -> None:
    a = Addon("tmp_screens", description="x")

    def refused(**kw: Any) -> str:
        try:
            a.screen(kw.pop("id", "ok"), title=kw.pop("title", "Ok"), **kw)(lambda user, ctx: None)
        except (ValueError, TypeError) as e:
            return str(e)
        return ""

    check("declare: a bad id, an empty or long title, an unknown icon, a short refresh are refused",
          "lower-case" in refused(id="Bad Id") and "title" in refused(title="")
          and "title" in refused(title="x" * 41) and "icon" in refused(icon="nope")
          and "refresh" in refused(refresh=5) and refused(id="fine", icon="sprout", refresh=30) == "")
    a.screen("twice", title="Twice")(lambda user, ctx: None)
    check("declare: the same screen id twice is refused", "twice" in refused(id="twice"))
    try:
        a.screen_action("go")(lambda user, args: None)
        sync_ok = True
    except TypeError:
        sync_ok = False
    check("declare: a screen action must be async", not sync_ok)
    try:
        a.screen_action("Bad-Name")
        bad = False
    except ValueError:
        bad = True
    check("declare: a screen action name is lower-case letters, digits and _", bad)


async def test_list_and_render() -> None:
    check("list: garden's nav screens for Robin (not the nav=False ones), with order, icon and line",
          screens.listed(ROBIN)[0] == {"addon": "garden", "id": "beds", "title": "Garden", "icon": "sprout",
                                       "text": "Your beds", "order": 20, "web": True}
          and [s["id"] for s in screens.listed(ROBIN)] == ["beds", "told", "noticed", "noticed_how", "tools"], screens.listed(ROBIN))
    check("list: a screen whose addon has its own web page for it says so (web=False)",
          {s["id"]: s["web"] for s in screens.listed(ROBIN)} == {"beds": True, "told": True, "noticed": True, "noticed_how": True, "tools": False})
    declared = screens.get_addon("garden")
    declared.web = (Page("garden", panel="garden.js", nav=Nav("garden", icon="sprout")),)
    check("list: a screen with the name of its addon's own web page is left out of the web's Library, unasked",
          {s["id"]: s["web"] for s in screens.listed(ROBIN)}["beds"] is False)
    declared.web = (Page("garden", panel="garden.js", nav=Nav("Plants", icon="sprout")),)
    check("list: a page of another name leaves the screen listed",
          {s["id"]: s["web"] for s in screens.listed(ROBIN)}["beds"] is True)
    declared.web = ()
    check("list: Gal sees garden, Maya only what everybody has (Good to know, What Dana noticed, How Dana tells you)",
          [s["id"] for s in screens.listed(GAL)] == ["beds", "told", "noticed", "noticed_how"]
          and [s["id"] for s in screens.listed(MAYA)] == ["told", "noticed", "noticed_how"])
    wire = await screens.render(ROBIN, "garden", "beds", {"season": "autumn", "junk key": "x", "n": 3})
    check("render: params reach the screen as text, junk keys dropped",
          garden.CALLS[-1] == ("beds", ROBIN.id, {"season": "autumn", "n": "3"}), garden.CALLS[-1])
    check("render: header, version, refresh from the decorator, primary action",
          wire["version"] == screens.VERSION and wire["title"] == "Garden" and wire["subtitle"] == "Season: autumn"
          and wire["refresh"] == 60 and wire["icon"] == "sprout"
          and wire["primary"] == {"label": "Add a bed", "action": "add", "args": {"kind": "raised"}}, wire)
    rows = wire["sections"][0]["rows"]
    check("render: rows with one trailing thing each (state + tone, value, button), open, initials, menu",
          rows[0]["trailing"] == {"state": "Fine", "tone": "good"} and rows[0]["open"] == {"screen": "bed",
                                                                                         "params": {"id": "1"}}
          and rows[1]["initials"] == "HB" and rows[1]["trailing"] == {"value": "3 plants"}
          and rows[2]["trailing"]["action"] == {"label": "Weed", "tool": "garden_weed", "args": {"bed": "Back bed"}},
          rows)
    menu = rows[1]["menu"][0]
    check("render: a tool that asks first carries its approval question as confirm",
          menu["tool"] == "garden_dig_up" and menu["destructive"] is True and menu["confirm"].endswith("Go ahead?"),
          menu)
    form = wire["sections"][2]["form"]
    check("render: a form's inputs typed (choice options, number, toggle, date, time, required) and its submit",
          [i["type"] for i in form["inputs"]] == ["choice", "number", "toggle", "date", "time", "text"]
          and form["inputs"][0]["value"] == "autumn" and form["inputs"][1]["value"] == 2
          and form["inputs"][2]["value"] is False and form["inputs"][5]["required"] is True
          and form["submit"] == {"label": "Show", "open": {"screen": "beds", "params": {}}}, form)
    notes = wire["sections"][3]["form"]["inputs"][1]
    check("render: a multiline input keeps its line breaks (version 3)",
          screens.VERSION == 4 and notes["type"] == "multiline"
          and notes["value"] == "Stake the tall ones.\nלהשקות לפני תשע", notes)
    filters = wire["filters"]
    check("render: the filters: their inputs typed and the pair to swap",
          [i["name"] for i in filters["inputs"]] == ["from_bed", "to_bed", "when"]
          and filters["inputs"][2]["options"][1] == {"value": "later", "label": "Later"}
          and filters["inputs"][0]["options"][0]["hint"] == "ערוגה צפונית"
          and filters["swap"] == ["from_bed", "to_bed"], filters)
    check("render: a text section", wire["sections"][1]["text"].startswith("Water before nine")
          and wire["sections"][1]["rows"] == [])
    try:
        await screens.render(MAYA, "garden", "beds", {})
        isolated = False
    except store.NotConnected:
        isolated = True
    check("render: Maya (no garden) is refused with NotConnected", isolated)
    for kind, args in (("screen", ("garden", "nope")), ("addon", ("nope", "beds"))):
        try:
            await screens.render(ROBIN, *args, {})
            missing = False
        except LookupError:
            missing = True
        check(f"render: an unknown {kind} is a LookupError", missing)


async def test_validation() -> None:
    for mode, words in (("two", "one trailing thing"), ("icon", "icons"), ("tool", "not a tool of the shed"),
                        ("action", "not a @addon.screen_action"), ("dict", "must return a Screen"),
                        ("swap", "swap names two different filters"), ("long", "keep it to 4000"),
                        ("long_open", "not to a screen's params"), ("link", "a path inside Dana"), ("link_form", "can't go to a link"), ("long_filter", "goes in a form")):
        shed.MODE["m"] = mode
        try:
            await screens.render(ROBIN, "shed", "tools", {})
            err = ""
        except screens.ScreenError as e:
            err = str(e)
        check(f"validate: {mode} is refused ({words})", words in err, err)
    shed.MODE["m"] = "fine"


async def test_actions() -> None:
    out = await screens.act(ROBIN, "garden", action="add", args={"name": "Peas", "kind": "raised"})
    check("act: the action gets args + values, answers its message, an undo id and the next screen",
          out["ok"] and out["message"] == "Added Peas" and undo.describe(out["undo_id"], ROBIN.id) is not None
          and out["open"] == {"screen": "bed", "params": {"id": "1"}}
          and garden.CALLS[-1] == ("add", ROBIN.id, {"name": "Peas", "kind": "raised"}), out)
    long = "שורה\n" * 800
    await screens.act(ROBIN, "garden", action="add", args={"name": "Notes", "note": long})
    check("act: a form's long text arrives whole", garden.CALLS[-1][2]["note"] == long)
    out = await screens.act(ROBIN, "garden", action="done")
    check("act: a plain message is the answer", out == {"ok": True, "message": "Marked done"}, out)
    for args, words in (({}, "Give the bed a name."), ({"name": "boom"}, "boom? No.")):
        try:
            await screens.act(ROBIN, "garden", action="add", args=args)
            msg = ""
        except screens.Refused as e:
            msg = str(e)
        check(f"act: refused with its words ({words})", words in msg, msg)
    text = ("שורה\n" * 800)[:4000]   # Hebrew: twice the bytes of its characters
    await screens.act(ROBIN, "garden", action="note", args={"bed": "Herbs", "notes": text})
    check("act: a long text of 4,000 characters arrives whole, line breaks and all",
          garden.CALLS[-1] == ("note", ROBIN.id, {"bed": "Herbs", "notes": text}))
    try:
        await screens.act(ROBIN, "garden", action="note", args={"notes": text + "x"})
        msg = ""
    except screens.Refused as e:
        msg = str(e)
    check("act: one character more is refused, never cut", "4,000" in msg and garden.CALLS[-1][2]["notes"] == text, msg)
    out = await screens.act(ROBIN, "garden", tool="garden_weed", args={"bed": "Front"})
    check("act: a tool runs as the user; its short answer is the message",
          out == {"ok": True, "message": "Weeded Front."} and garden_tools.BEDS[ROBIN.id] == ["Front"], out)
    try:
        await screens.act(ROBIN, "garden", tool="garden_weed", args={"bed": "nowhere"})
        msg = ""
    except screens.Refused as e:
        msg = str(e)
    check("act: a tool's Error: answer is a refusal", msg == "no such bed.", msg)
    try:
        await screens.act(ROBIN, "garden", tool="garden_dig_up", args={"bed": "Herbs"})
        asked = ""
    except screens.NeedsConfirmation as e:
        asked = e.question
    check("act: a confirm tool without confirmed asks (its approval words) and does not run",
          asked.endswith("Go ahead?") and "dug:Herbs" not in garden_tools.BEDS[ROBIN.id], asked)
    out = await screens.act(ROBIN, "garden", tool="garden_dig_up", args={"bed": "Herbs"}, confirmed=True)
    check("act: confirmed, it runs", out["ok"] and "dug:Herbs" in garden_tools.BEDS[ROBIN.id])
    for kw, why in (({"tool": "garden_weed"}, "another addon's tool"), ({"action": "nope"}, "an unknown action")):
        try:
            await screens.act(ROBIN, "shed", **kw)
            missing = False
        except LookupError:
            missing = True
        check(f"act: {why} is a LookupError", missing)
    try:
        await screens.act(MAYA, "garden", action="done")
        isolated = False
    except store.NotConnected:
        isolated = True
    check("act: Maya (no garden) is refused with NotConnected", isolated)


async def test_api() -> None:
    async with TestClient(TestServer(build_app())) as c:
        r = await c.get("/api/screens", headers=AUTH[GAL.id])
        body = await r.json()
        check("GET /api/screens: the version and Gal's screens", r.status == 200 and body == {
            "version": screens.VERSION, "screens": screens.listed(GAL)}, body)
        r = await c.get("/api/screens/garden/beds?season=autumn", headers=AUTH[GAL.id])
        body = await r.json()
        check("GET a screen: its wire form with the query as params", r.status == 200
              and body["subtitle"] == "Season: autumn", body)
        r = await c.get("/api/screens/garden/beds", headers=AUTH[MAYA.id])
        check("GET a screen: 403 not_connected for Maya", r.status == 403
              and (await r.json()) == {"error": "not_connected", "addon": "garden"})
        r = await c.get("/api/screens/garden/bed?id=9", headers=AUTH[GAL.id])
        check("GET a screen: the screen's refusal (404) with its words", r.status == 404
              and (await r.json()) == {"error": "refused", "message": "No such bed."})
        r = await c.get("/api/screens/garden/nope", headers=AUTH[GAL.id])
        check("GET a screen: an unknown one 404 not_found", r.status == 404
              and (await r.json()) == {"error": "not_found"})
        shed.MODE["m"] = "two"
        r = await c.get("/api/screens/shed/tools", headers=AUTH[ROBIN.id])
        check("GET a screen: one Dana cannot draw is 502 screen_invalid", r.status == 502
              and (await r.json()) == {"error": "screen_invalid"})
        shed.MODE["m"] = "fine"
        r = await c.post("/api/screens/garden/act", json={"tool": "garden_dig_up", "args": {"bed": "Roses"}},
                         headers=AUTH[GAL.id])
        body = await r.json()
        check("POST act: a confirm tool → 409 needs_confirmation with the question", r.status == 409
              and body["error"] == "needs_confirmation" and body["confirm"].endswith("Go ahead?"), body)
        r = await c.post("/api/screens/garden/act", json={"tool": "garden_dig_up", "args": {"bed": "Roses"},
                                                         "confirmed": True}, headers=AUTH[GAL.id])
        check("POST act: confirmed → ok, run as Gal", r.status == 200 and "dug:Roses" in garden_tools.BEDS[GAL.id]
              and "dug:Roses" not in garden_tools.BEDS[ROBIN.id])
        r = await c.post("/api/screens/garden/act", json={"action": "add", "args": {}}, headers=AUTH[GAL.id])
        check("POST act: a refusal → 400 with its words", r.status == 400
              and (await r.json()) == {"error": "refused", "message": "Give the bed a name."})
        r = await c.post("/api/screens/garden/act", json=["x"], headers=AUTH[GAL.id])
        check("POST act: not a JSON object → 400 invalid", r.status == 400)
        r = await c.post("/api/screens/garden/act", json={"action": "done"}, headers=AUTH[MAYA.id])
        check("POST act: Maya → 403 not_connected", r.status == 403)


async def fixture_payload() -> Dict[str, Any]:
    return {"list": {"version": screens.VERSION, "screens": screens.listed(ROBIN)},
            "screen": await screens.render(ROBIN, "garden", "beds", {}),
            "detail": await screens.render(ROBIN, "garden", "bed", {"id": "1"}),
            "result": await screens.act(ROBIN, "garden", action="done")}


async def test_fixture() -> None:
    data = await fixture_payload()
    data["list"]["screens"] = [s for s in data["list"]["screens"] if s["addon"] == "garden"]
    if os.environ.get("WRITE_WEB_FIXTURE"):
        FIXTURE.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    on_disk = json.loads(FIXTURE.read_text(encoding="utf-8"))
    check("fixture: tests/fixtures/screens_web.json is what the code gives (WRITE_WEB_FIXTURE=1 rewrites it)",
          on_disk == data)
    check("wire: no nulls but the screen's primary; the detail's confirm question is carried",
          data["detail"]["primary"]["confirm"] == "Mark it done?" and "null" not in json.dumps(data["screen"]))


async def main() -> None:
    test_declaring()
    await test_list_and_render()
    await test_validation()
    await test_actions()
    await test_api()
    await test_fixture()


asyncio.run(main())
failed = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(failed)}/{len(results)} passed")
raise SystemExit(1 if failed else 0)
