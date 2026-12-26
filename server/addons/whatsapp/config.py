"""WhatsApp configuration of one user, read from their connection: the addon's
name, WAHA's default session name and the server's webhook settings. Nothing here reads env: the values are set on
the Addons page or with bin/dana (the webhook secret's env override is the
framework's: ``Field(env=)``)."""

ADDON = "whatsapp"

# WAHA's own name for a session nobody named.
DEFAULT_SESSION = "default"

# The webhook WAHA posts its events to (/webhook/whatsapp/waha) and the server
# setting holding WAHA's signing key (env WAHA_WEBHOOK_SECRET overrides it).
WEBHOOK_PATH = "waha"
WEBHOOK_SECRET = "webhook_secret"
WEBHOOK_SECRET_ENV = "WAHA_WEBHOOK_SECRET"
