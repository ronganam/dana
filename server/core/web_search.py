"""The engine behind the ``web_search`` tool (docs/configuration.md, "Web search").

A model provider's own search when its key is set — Google Search grounding
through Gemini, Claude's web search tool, OpenAI's search — else DuckDuckGo,
which needs no key. A model engine answers the query from the pages it found,
with numbered sources; DuckDuckGo gives titles and snippets.

Which one: ``WEB_SEARCH`` in env (``auto``, ``gemini``, ``claude``, ``openai``,
``duckduckgo``), else the server setting ``web_search`` chosen in Settings
(:func:`set_choice`), else ``auto``: the first engine whose key is set, in
:data:`ENGINES` order. A chosen engine whose key is gone counts as ``auto``.
``MODEL_WEB_SEARCH`` overrides the model a model engine uses. When a model
engine fails or answers without searching, the search falls back to DuckDuckGo
(the result says so).
"""

import asyncio
import logging
import os
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import litellm

from core import llm, llm_provider, server_settings

logger = logging.getLogger(__name__)

SETTING = "web_search"
PURPOSE = "web_search"
AUTO = "auto"
DUCKDUCKGO = "duckduckgo"
DDG_RESULTS = 5
DDG_TIMEOUT = 20  # seconds for the whole DuckDuckGo search
MODEL_TIMEOUT = 60.0
MAX_SOURCES = 8


@dataclass(frozen=True)
class Engine:
    id: str
    label: str
    provider: str = ""  # core/llm_provider.py id; "" for DuckDuckGo
    slot: str = "fast"  # which of the provider's models answers from the results


# In ``auto`` order: Google's index first (best for local businesses and other
# languages), DuckDuckGo last (no key, snippets only).
ENGINES = (
    Engine("gemini", "Google (Gemini)", "gemini", "fast"),
    Engine("claude", "Claude", "claude", "fast"),
    Engine("openai", "OpenAI", "openai", "fast"),
    Engine(DUCKDUCKGO, "DuckDuckGo"),
)
_BY_ID = {e.id: e for e in ENGINES}
CHOICES = (AUTO,) + tuple(_BY_ID)

PROMPT = (
    "Search the web for: {query}\n\n"
    "Answer from what you find, in the same language as the query. Give the concrete facts a person "
    "would act on: names, addresses, phone numbers, prices, dates, opening hours and the page each "
    "came from. When the query asks for options, list every good match you find, not just one. "
    "Say plainly when the pages do not answer it. No preamble, and no links in the answer: the "
    "sources are listed after it."
)


def model_of(engine: Engine) -> str:
    """The LiteLLM model a model engine answers with ("" for DuckDuckGo)."""
    if not engine.provider:
        return ""
    override = os.getenv("MODEL_WEB_SEARCH", "").strip()
    if override and llm.provider(override) == llm.provider(engine_model_default(engine)):
        return override
    return engine_model_default(engine)


def engine_model_default(engine: Engine) -> str:
    return llm_provider.PROVIDERS[engine.provider].models[engine.slot]


def ready(engine: Engine) -> bool:
    """Whether ``engine`` can search now: DuckDuckGo always; a model engine when its key is set."""
    if not engine.provider:
        return True
    model = model_of(engine)
    try:
        return not llm._missing_keys(model) and bool(litellm.supports_web_search(model=model))
    except Exception:
        return False


def choice() -> str:
    """What was chosen: ``WEB_SEARCH`` in env, else the server setting, else ``auto``."""
    value = os.getenv("WEB_SEARCH", "").strip().lower()
    if value in CHOICES:
        return value
    stored = server_settings.get(SETTING)
    return stored if stored in CHOICES else AUTO


def set_choice(value: str, *, by: Optional[str] = None) -> None:
    """Store the server's choice (``WEB_SEARCH`` in env still wins).

    Raises:
        ValueError: not one of :data:`CHOICES`.
    """
    if value not in CHOICES:
        raise ValueError(f"web_search must be one of {CHOICES}")
    server_settings.put(SETTING, value, by=by)


def active() -> Engine:
    """The engine a search uses now: the chosen one when it is ready, else the first ready one."""
    chosen = _BY_ID.get(choice())
    if chosen is not None and ready(chosen):
        return chosen
    return next(e for e in ENGINES if ready(e))


def status() -> Dict[str, Any]:
    """``{choice, active, from_env, engines: [{id, label, ready}]}`` for Settings."""
    return {"choice": choice(), "active": active().id, "from_env": os.getenv("WEB_SEARCH", "").strip().lower() in CHOICES,
            "engines": [{"id": e.id, "label": e.label, "ready": ready(e)} for e in ENGINES]}


def _ddg(query: str) -> List[Dict[str, Any]]:
    from ddgs import DDGS

    with DDGS(timeout=DDG_TIMEOUT // 2) as ddgs:
        return list(ddgs.text(query, max_results=DDG_RESULTS))


async def _duckduckgo(query: str) -> str:
    try:
        results = await asyncio.wait_for(asyncio.to_thread(_ddg, query), DDG_TIMEOUT)
    except Exception as e:
        if "no results" in str(e).lower():
            return f"No search results for '{query}'."
        logger.warning(f"Web search (DuckDuckGo) failed: {e!r}")
        return f"Error: the web search failed ({str(e)[:200] or type(e).__name__}). Rephrase the query or try later."
    if not results:
        return f"No search results for '{query}'."
    lines = [f"Search results (DuckDuckGo) for '{query}':"]
    for i, res in enumerate(results, 1):
        lines.append(f"{i}. {res.get('title') or 'No title'} - {res.get('body') or ''} (URL: {res.get('href') or '-'})")
    return "\n".join(lines)


REDIRECT = "https://vertexaisearch.cloud.google.com/grounding-api-redirect/"
REDIRECT_TIMEOUT = 3.0


async def _real_urls(sources: List[Dict[str, str]]) -> List[Dict[str, str]]:
    """Gemini's sources point at Google's redirect pages: each one's real address (its
    ``Location``), asked for all at once; a source that does not answer in time keeps its own."""
    import aiohttp

    async def resolve(session: Any, source: Dict[str, str]) -> Dict[str, str]:
        if not source["url"].startswith(REDIRECT):
            return source
        try:
            async with session.head(source["url"], allow_redirects=False) as r:
                where = r.headers.get("Location", "")
        except Exception:
            return source
        return {**source, "url": where} if where.startswith(("http://", "https://")) else source

    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=REDIRECT_TIMEOUT)) as session:
            return list(await asyncio.gather(*(resolve(session, s) for s in sources)))
    except Exception:
        return sources


async def search(query: str) -> str:
    """The ``web_search`` tool's result for ``query``: an answer with numbered sources from the
    active engine, or DuckDuckGo's results (also when the model engine failed). A model that
    answered without searching is asked once more."""
    engine = active()
    if not engine.provider:
        return await _duckduckgo(query)
    found = None
    for attempt in range(2):
        try:
            found = await llm.search(PROMPT.format(query=query), purpose=PURPOSE, model=model_of(engine),
                                     timeout=MODEL_TIMEOUT)
            break
        except asyncio.CancelledError:
            raise
        except llm.NoSearch as e:
            logger.info(f"Web search ({engine.label}) attempt {attempt + 1}: {e}")
        except Exception as e:
            logger.warning(f"Web search ({engine.label}) failed: {e}")
            break
    if found is None:
        return f"({engine.label} search did not answer; DuckDuckGo instead.)\n" + await _duckduckgo(query)
    lines = [f"Web search ({engine.label}) for '{query}':", found["text"].strip(), "", "Sources:"]
    for n, s in enumerate(await _real_urls(found["sources"][:MAX_SOURCES]), 1):
        lines.append(f"[{n}] {s['title']} — {s['url']}")
    return "\n".join(lines)
