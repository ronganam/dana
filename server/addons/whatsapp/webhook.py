"""The WAHA webhook (docs/whatsapp.md): ``POST /webhook/whatsapp/waha``,
acknowledged at once and handled as the user whose WhatsApp account the event
names (events.py). Accepted only when WAHA signed the raw body with the
server setting ``webhook_secret`` (env ``WAHA_WEBHOOK_SECRET`` overrides it):
its HMAC-SHA512 in ``X-Webhook-Hmac`` (core/addons/webhooks.py checks it)."""

import asyncio
import logging
from typing import Any, Dict

from core.addons import hmac_signature, server_setting
from core.addons.webhooks import WebhookCall
from addons.whatsapp import events as whatsapp_events
from addons.whatsapp.addon import addon
from addons.whatsapp.config import WEBHOOK_PATH, WEBHOOK_SECRET

logger = logging.getLogger(__name__)

SIGNATURE_HEADER = "X-Webhook-Hmac"


@addon.webhook(WEBHOOK_PATH, verify=hmac_signature(SIGNATURE_HEADER, server_setting(WEBHOOK_SECRET),
                                                   algorithm="sha512"))
async def waha(call: WebhookCall) -> Dict[str, Any]:
    """One WAHA event: routed by account, incoming voice notes transcribed (in the background:
    WAHA retries on anything but 2xx, and transcribing is slow)."""
    try:
        data = call.json()
    except ValueError:
        data = None
    if not isinstance(data, dict):
        logger.warning("WAHA webhook with a body that is not a JSON object")
        return {"status": "ignored"}
    asyncio.create_task(whatsapp_events.handle_webhook(data))
    return {"status": "accepted"}
