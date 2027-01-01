"""The ``browser`` addon (Browser): Dana uses a real web browser for the user, in a
persistent profile or a fresh sandbox, which the user can watch, take over and hand
back (docs/browser.md). The browser itself runs in the worker sidecar
(``worker/``: Playwright + Chromium)."""

from typing import Any, Mapping, Optional

from core.addons import (Addon, Field, InvalidValue, LlmJob, Nav, Need, Page, PromptPart, Touches, Worker)
from core.users import User

ADDON = "browser"
ASK_MODES = ("never", "auto", "always")
DEFAULT_ASK = "auto"


def check_values(user: User, given: Mapping[str, Any], credentials: Mapping[str, Any],
                 settings: Mapping[str, Any], by: Optional[User]) -> None:
    """Refuse an unknown ask mode or a LAN value that is not true / false."""
    if settings.get("ask") not in ASK_MODES:
        raise InvalidValue("ask", "Pick never, auto or always.")
    if not isinstance(settings.get("lan"), bool):
        raise InvalidValue("lan", "LAN access is on (true) or off (false).")
    if not isinstance(settings.get("default_session") or "", str):
        raise InvalidValue("default_session", "A profile's id, fresh, or empty.")


def _connected(user: User) -> None:
    from addons.browser import store
    store.ensure_default_profile(user)


def _prompt(user: User) -> str:
    from addons.browser import agent
    return agent.prompt_lines(user)


def _changed(user: User) -> None:
    from addons.browser import sessions
    sessions.after_change(user)


addon = Addon(
    ADDON, order=185, title="Browser", icon="globe",
    description="Dana uses a web browser for you, and you can watch it, take over and hand back",
    features=("Looks things up, compares and fills in forms on real sites",
              "Stays signed in to your sites in your Personal profile, or browses in a sandbox that keeps nothing",
              "Signs in with your saved logins once you say yes, with a password manager connected (Bitwarden)",
              "Watch it live from the app or the web, take over to sign in, hand it back",
              "You decide when it asks first: never, when it matters, or every step"),
    examples=("Check the opening hours of the city pool on its site",
              "Find the cheapest flight to Athens next Thursday",
              "Renew my library books"),
    setup=("The browser runs in its worker: compose --profile browser, or the worker sidecar in Kubernetes "
           "(docs/operations.md, \"Workers\").",),
    disconnect_warning="Turning it off deletes your browser profiles: you will need to sign in to sites again.",
    needs=(Need("hardware", "the browser worker", "Chromium runs in Dana's browser worker sidecar"),
           Need("env", "BROWSER_WORKER_URL", "Where Dana reaches the worker (default http://127.0.0.1:8093)",
                optional=True)),
    touches=Touches(hosts=("any site you or Dana open",), acts_outside=True, stores_credentials=True),
    settings=(Field("ask", "When Dana asks before a step: never, auto (when it matters) or always",
                    default=DEFAULT_ASK, label="Ask before acting",
                    help="never, auto (before buying, sending, booking, deleting) or always (every step)."),
              Field("lan", "The browser may open addresses on your home network", default=True,
                    label="Home network", help="true lets it open local addresses (a router, Home Assistant)."),
              Field("default_session", "Where browse tasks run when Dana is not told: a profile id or fresh",
                    default="", label="Default session", help="Empty: your first profile.")),
    llm_jobs={"browser_agent": LlmJob("fast", "Browsing for you"),
              "browser_agent_hard": LlmJob("balanced", "Browsing for you (hard pages)")},
    web=(Page("browser", panel="browser.js", style="browser.css", nav=Nav("Browser", icon="globe", order=70),
              watch=("browse", "browser_continue")),),
    worker=Worker(port=8093, url_env="BROWSER_WORKER_URL", image="ghcr.io/ronganam/dana-browser-worker"),
    prompt_parts=(
        PromptPart("tools", "a web browser (sites, forms, sign-ins)", rank=60),
        PromptPart("guides", "BROWSER: use browse for anything that needs a real site: looking something up on a "
                   "given site, comparing on several, filling in a form, buying, booking, signing in, a page "
                   "web search cannot read. Give it the whole task in one sentence with what matters (dates, "
                   "amounts, which account). Leave session empty for anything with an account: the default profile "
                   "stays signed in, and signs in by itself or hands the browser to the user when it must; never ask "
                   "for a password in chat, nor for the user to sign in before you browse. Several pages or sites to check: one browse call with tasks, one "
                   "complete task each, run side by side (never one browse after another). When it returns "
                   "waiting on an approval, call browser_continue with approve=true and its step at once (the user gets the "
                   "approval card; never ask in words first); when it needs the user, tell them what to do in "
                   "the Browser screen. A task still working goes on by itself and the user is told when it "
                   "ends: answer with what you have, never call browser_continue just to wait. Follow-ups in "
                   "the same browser: browser_continue with a note.", rank=55),
    ),
    modules=("sessions", "agent"),
    on_connect=_connected,
    on_change=_changed,
    prompt_section=_prompt,
    validate=check_values,
)
