"""The web_search tool's engine (core/web_search.py, docs/configuration.md "Web search").

Covers: Auto takes the first engine whose key is set (Gemini, then Claude, then OpenAI,
then DuckDuckGo with no key); a chosen engine searches with its provider's model; a
chosen engine whose key is gone counts as Auto; WEB_SEARCH in env wins; a model engine's
answer comes back with numbered sources; a failing one falls back to DuckDuckGo and says
so; one that answered without searching is asked again; DuckDuckGo with nothing found is not an error; GET / PUT /api/llm/search (admins only,
400 for an unknown choice).
Run: bin/test test_web_search
"""

import asyncio
import os

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("web_search_test")

from aiohttp import web  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

import addons  # noqa: E402,F401
from core import db, llm, llm_api, users, web_search  # noqa: E402
from core.auth import setup_auth  # noqa: E402
from addons import bootstrap as addons_bootstrap  # noqa: E402

db.migrate()
users.bootstrap()
addons_bootstrap.bootstrap()
ADMIN = users.first_admin()
GAL = users.create("Gal")
AUTH = {u.id: {"Authorization": f"Bearer {users.issue_token(u.id, 'test')[0]}"} for u in (ADMIN, GAL)}
KEYS = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "WEB_SEARCH", "MODEL_WEB_SEARCH")

failures = 0


def check(name: str, cond: bool, detail: object = "") -> None:
    global failures
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))
    failures += 0 if cond else 1


def keys(*names: str) -> None:
    for k in KEYS:
        os.environ.pop(k, None)
    for k in names:
        os.environ[k] = "test-key-0000"


CALLS = []
DDG = {"results": [{"title": "Workshop A", "body": "Rings made by you", "href": "https://example.com/a"}]}


async def fake_search(prompt, *, purpose, model="", timeout=0, **_):
    CALLS.append((purpose, model, prompt))
    if "explode" in prompt:
        raise RuntimeError("provider down")
    if "lazy" in prompt and sum(1 for c in CALLS if "lazy" in c[2]) == 1:
        raise llm.NoSearch("answered without searching the web")
    return {"text": "Two workshops: A in Tel Aviv [1] and B in Haifa [2].",
            "sources": [{"title": "Workshop A", "url": "https://example.com/a"},
                        {"title": "Workshop B", "url": "https://example.com/b"}]}


def fake_ddg(query):
    if isinstance(DDG["results"], Exception):
        raise DDG["results"]
    return DDG["results"]


llm.search = fake_search
web_search._ddg = fake_ddg


async def main() -> None:
    keys()
    check("auto with no key: DuckDuckGo", web_search.active().id == "duckduckgo")
    out = await web_search.search("ring workshops")
    check("DuckDuckGo: titles, snippets and links", "DuckDuckGo" in out and "https://example.com/a" in out and not CALLS, out)
    DDG["results"] = Exception("No results found.")
    out = await web_search.search("nothing at all")
    check("DuckDuckGo: nothing found is not an error", out.startswith("No search results"), out)
    DDG["results"] = [{"title": "Workshop A", "body": "Rings", "href": "https://example.com/a"}]

    keys("ANTHROPIC_API_KEY", "GEMINI_API_KEY")
    check("auto: Google (Gemini) first when its key is set", web_search.active().id == "gemini")
    out = await web_search.search("ring workshops")
    purpose, model, prompt = CALLS[-1]
    check("Gemini: grounded search with Gemini's model, filed under web_search",
          purpose == "web_search" and model.startswith("gemini/") and "ring workshops" in prompt, CALLS[-1])
    check("a model engine: the answer, then numbered sources",
          "Two workshops" in out and "[1] Workshop A — https://example.com/a" in out
          and "[2] Workshop B — https://example.com/b" in out, out)
    keys("ANTHROPIC_API_KEY")
    check("auto: Claude when only its key is set", web_search.active().id == "claude")
    await web_search.search("ring workshops")
    check("Claude: searches with Claude's fast model", CALLS[-1][1] == "anthropic/claude-haiku-5-5", CALLS[-1])

    out = await web_search.search("lazy question")
    check("a model that answered without searching is asked once more",
          sum(1 for c in CALLS if "lazy" in c[2]) == 2 and "[1] Workshop A" in out, out)
    out = await web_search.search("explode please")
    check("a failing engine falls back to DuckDuckGo and says so",
          "did not answer; DuckDuckGo instead" in out and "https://example.com/a" in out, out)

    keys("ANTHROPIC_API_KEY", "GEMINI_API_KEY")
    web_search.set_choice("claude")
    check("a chosen engine is used although another comes first", web_search.active().id == "claude")
    web_search.set_choice("openai")
    check("a chosen engine without its key counts as auto", web_search.active().id == "gemini")
    os.environ["WEB_SEARCH"] = "duckduckgo"
    check("WEB_SEARCH in env wins", web_search.choice() == "duckduckgo" and web_search.active().id == "duckduckgo")
    keys("GEMINI_API_KEY")
    check("Gemini searches with its fast model by default",
          web_search.model_of(web_search.active()) == "gemini/gemini-3.1-flash-lite")
    os.environ["MODEL_WEB_SEARCH"] = "gemini/gemini-3.5-flash"
    check("MODEL_WEB_SEARCH picks the engine's model", web_search.model_of(web_search.active()) == "gemini/gemini-3.5-flash")
    os.environ["MODEL_WEB_SEARCH"] = "anthropic/claude-sonnet-5-5"
    check("MODEL_WEB_SEARCH of another provider is ignored",
          web_search.model_of(web_search.active()) == "gemini/gemini-3.1-flash-lite")
    keys("GEMINI_API_KEY")

    app = web.Application()
    setup_auth(app)
    llm_api.setup(app)
    async with TestClient(TestServer(app)) as c:
        r = await c.get("/api/llm/search", headers=AUTH[GAL.id])
        check("API: a member may not read it (403)", r.status == 403)
        r = await c.get("/api/llm/search", headers=AUTH[ADMIN.id])
        body = await r.json()
        check("API: the choice, the engine in use and which are ready",
              r.status == 200 and body["choice"] == "openai" and body["active"] == "gemini" and not body["from_env"]
              and [(e["id"], e["ready"]) for e in body["engines"]]
              == [("gemini", True), ("claude", False), ("openai", False), ("duckduckgo", True)], body)
        r = await c.put("/api/llm/search", headers=AUTH[ADMIN.id], json={"choice": "bing"})
        check("API: an unknown choice → 400", r.status == 400 and (await r.json())["field"] == "choice")
        r = await c.put("/api/llm/search", headers=AUTH[GAL.id], json={"choice": "duckduckgo"})
        check("API: a member may not change it (403)", r.status == 403)
        r = await c.put("/api/llm/search", headers=AUTH[ADMIN.id], json={"choice": "gemini"})
        body = await r.json()
        check("API: the admin picks Google", r.status == 200 and body["choice"] == "gemini" and body["active"] == "gemini", body)


if __name__ == "__main__":
    asyncio.run(main())
    raise SystemExit(1 if failures else 0)
