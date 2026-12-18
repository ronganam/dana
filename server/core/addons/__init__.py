"""The addons framework: addons that own tools, a user's connections
(encrypted credentials, settings), and tools listed and executed for a user.

- :mod:`.addon` — :class:`Addon` (declare an addon, ``@addon.tool``, ``@addon.job``…), :class:`Field`, :class:`PromptPart`.
- :mod:`.hooks` — what the manifest and the hooks use: :class:`Page`, :class:`Nav`, :class:`Worker`,
  :class:`LlmJob`, :class:`Need`, :class:`Touches`, :func:`minutes`, :class:`Card`, :class:`DayItem`, :class:`Section`, :class:`Hit`, :class:`LearnItem`,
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
from core.addons.hooks import (Approval, BriefingContext, Card, Check, Connector, ContextRequest, DayItem, DemoContext, EventType,
                               Fix, Hit, LearnItem, LlmJob, Nav, Need, NowContext, Page, Section, SessionOwner, Touches, WidgetContext, Worker,
                               credential, hmac_signature, hours, isolate, minutes, quoted, server_setting, shared_secret,
                               url_token)
from core.addons.store import Connection, Forbidden, NotConnected
from core.addons.registry import may_see, shown_to_app

__all__ = ["ADDRESS", "Approval", "BriefingContext", "Card", "Check", "Connection", "Connector", "ContextRequest", "DayItem", "DemoContext",
           "EventType", "Field", "Fix", "Forbidden", "Addon", "Hit", "InvalidValue", "LearnItem", "LlmJob", "NAME", "Nav", "Need", "NotConnected",
           "NowContext", "Page", "PromptPart", "Section", "SessionOwner", "TELEGRAM_CHAT", "TEXT", "Tool", "Touches", "UserTable",
           "WidgetContext", "Worker", "credential", "hmac_signature", "hours", "isolate", "may_see", "shown_to_app", "minutes", "quoted", "server_setting",
           "shared_secret", "url_token"]
