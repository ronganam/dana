"""The ``bitwarden`` addon (Bitwarden): the user's saved logins for Dana's browser, each used only after they
say yes (docs/bitwarden.md). It has no tools: nothing Dana's models can call reads the vault."""

from core.addons import ADDRESS, Addon, Field, Need, SiteLogins, Touches
from core.addons import store
from core.users import User
from addons.bitwarden import client
from addons.bitwarden.config import ADDON, CODE, EMAIL, PASSWORD, URL

addon = Addon(
    ADDON, order=190, title="Bitwarden", icon="key-round",
    description="Dana signs in to sites in her browser with your saved logins, each time you say yes",
    features=("Fills in your username, password and one-time code on the site they are saved for",
              "Signs in with a passkey you keep in Bitwarden",
              "Asks you before every sign-in, whatever the browser's ask mode",
              "Never shows a password to a model, in a log or in what she did"),
    examples=("Raise my API budget in the Claude console", "Check when my library books are due"),
    credentials=(
        Field(URL, "Where your vault is: your own Vaultwarden, or Bitwarden's", type=ADDRESS, label="Address",
              help="The address you open your vault at. Bitwarden's own: https://vault.bitwarden.com (or .eu).",
              placeholder="https://vault.bitwarden.com"),
        Field(EMAIL, "The email of your Bitwarden account", label="Email",
              help="For less to lose, use a second account you share only some logins with (docs/bitwarden.md)."),
        Field(PASSWORD, "The account's master password, used once to sign in", label="Master password",
              help="Used once and not kept. Dana keeps an API key and the vault's key, encrypted."),
        Field(CODE, "The two-step code your authenticator app shows now", label="Two-step code", required=False,
              help="Only when the account has two-step login with an authenticator app."),
    ),
    needs=(Need("addon", "browser", "Your logins are used in Dana's browser"),
           Need("account", "a Bitwarden or Vaultwarden account", "Your saved logins come from it")),
    touches=Touches(hosts=("your Bitwarden server",), stores_credentials=True),
    disconnect_warning="Dana forgets her key to your vault. Your vault itself does not change.",
    test=client.check,
    on_change=client.forget,
    sign_in=client.sign_in,
)


@addon.provide("site_logins")
def site_logins(user: User) -> SiteLogins:
    """The user's vault for the browser (docs/browser.md, "Signing in with a saved login")."""
    async def find(origin: str) -> object:
        return await client.find(store.require(user, ADDON), origin)

    async def secret(login_id: str, what: str, origin: str) -> str:
        return await client.secret(store.require(user, ADDON), login_id, what, origin)

    async def passkey(login_id: str, origin: str) -> object:
        return await client.passkey(store.require(user, ADDON), login_id, origin)
    return SiteLogins(addon.title, find, secret, passkey)
