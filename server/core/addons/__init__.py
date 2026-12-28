"""The addons framework: addons that own tools, a user's connections
(encrypted credentials, settings), and tools listed and executed for a user.

- :mod:`.addon` — :class:`Addon` (declare an addon, ``@addon.tool``, ``@addon.job``…), :class:`Field`, :class:`PromptPart`.
- :mod:`.hooks` — what the manifest and the hooks use: :class:`Page`, :class:`Nav`, :class:`Worker`,
  :class:`LlmJob`, :class:`Need`, :class:`Touches`, :func:`minutes`, :class:`Card`, :class:`DayItem`, :class:`Glance`, :class:`Section`, :class:`Soon`, :class:`Hit`, :class:`LearnItem`, :class:`StyleSource`, :class:`DraftAsk`,
  :class:`Check`, :class:`Fix`, :class:`Approval`, :class:`Connector`, :class:`WidgetContext`, :class:`EventType`…
- :mod:`.loader` — finding and importing every addon (official, site, image, installed).
- :mod:`.scheduler` — running jobs and services.
- :mod:`.store` — connect / update / disconnect / get a user's addon; :class:`Connection`.
- :mod:`.registry` — a user's tool schemas, execute a tool for a user, approval flags; :func:`may_see`
  (may the current work see an add-on's data: no for one outside a connected app's add-ons).
- :mod:`.webhooks` — inbound webhooks (``@addon.webhook``): verification, per-connection URL tokens, dispatch.
- :mod:`.oauth` — sign-in at a service for a connection (authorization code + PKCE, refresh, encrypted tokens).
- :mod:`.crypto` — Fernet encryption with ``CREDENTIALS_KEY``.
- :mod:`.addresses` — validate / normalise a service address, build request URLs that cannot leave it.
- :mod:`.data` — :class:`UserTable`, user-scoped SQLite CRUD helpers for addon tables.
- :mod:`.sharing` — items shared between users (task lists, shopping lists, projects).
"""

from core.addons.addon import (ADDRESS, NAME, TELEGRAM_CHAT, TEXT, Field, Addon, InvalidValue,
                               PromptPart, Tool)
from core.addons.data import UserTable
from core.addons.hooks import (Approval, BriefingContext, Card, Check, Connector, ContextRequest, DayItem, DemoContext, Draft, DraftAsk, News, NewsContext,
                               DraftOption, EventType, Fix, Follow, Glance, Hit, LearnItem, LlmJob, LoginError, MaybeSent, Nav, Need, NeedsUser, NowContext, Page, SayKind, Section, SessionOwner, SiteLogin, SiteLogins, Soon, StyleItem, StyleSource, Touches, Unread, WidgetContext, Worker,
                               credential, hmac_signature, hours, isolate, minutes, quoted, server_setting, shared_secret,
                               url_token)
from core.addons.store import Connection, Forbidden, NotConnected
from core.addons.shapes import Color, Emoji
from core.addons.registry import may_see, shown_to_app


def framed(row, column: str, what: str, text=None) -> str:
    """The text of ``row``'s ``column`` (a row a ``UserTable`` returned; or ``text``, a form of it) as a prompt
    reads it: as it is when the user wrote it, inside a frame of others' words naming the connected app when an
    app wrote it (``what``: "a plant's name"). Use it wherever an add-on puts stored text into a prompt (its
    prompt section, a context, a tool's result): docs/writing-an-addon.md, "Text a connected app writes"."""
    from core.authorship import for_prompt
    return for_prompt(row, column, what, text)

__all__ = ["ADDRESS", "Approval", "BriefingContext", "Card", "Check", "Color", "Connection", "Connector", "ContextRequest", "DayItem", "DemoContext", "News", "NewsContext",
           "Draft", "DraftAsk", "DraftOption",
           "Emoji", "EventType", "Field", "Fix", "Follow", "Forbidden", "Addon", "Glance", "Hit", "InvalidValue", "LearnItem", "LlmJob", "LoginError", "MaybeSent", "NAME", "Nav", "Need", "NeedsUser", "NotConnected",
           "NowContext", "Page", "PromptPart", "SayKind", "Section", "SessionOwner", "SiteLogin", "SiteLogins", "Soon", "StyleItem", "StyleSource", "TELEGRAM_CHAT", "TEXT", "Tool", "Touches", "Unread", "UserTable",
           "WidgetContext", "Worker", "credential", "framed", "hmac_signature", "hours", "isolate", "may_see", "shown_to_app", "minutes", "quoted", "server_setting",
           "shared_secret", "url_token"]
