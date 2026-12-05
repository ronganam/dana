"""HTTP routes of the Google sign-in (docs/access.md, "Google account").

The sign-in itself is the generic OAuth helper's provider ``google``
(core/addons/oauth.py, registered in oauth.py), kept at the paths registered
at Google:

- ``GET /api/google/connect`` — 302 to Google's consent page for the caller
  (503 ``oauth_not_configured`` without the server's OAuth client)
- ``GET /api/google/callback?code=&state=`` — Google comes back here: the
  refresh token is stored on each Google addon whose scopes were granted, then
  302 to the Addons page with ``?oauth=connected|denied|expired|failed&provider=google``

and here:

- ``GET /api/google/status`` → ``{configured, redirect_uri, addons: [{name, connected, account}]}``

All are the caller's own (their login cookie or token); the callback also
needs the one-time ``state`` that ``connect`` gave to the same user.
"""

from aiohttp import web

from core.auth import request_user
from core.addons import oauth as core_oauth, store
from addons.google_account import oauth


async def status_api(request: web.Request) -> web.Response:
    """GET /api/google/status"""
    user = request_user(request)
    rows = []
    for addon in oauth.google_addons():
        conn = store.get(user, addon)
        rows.append({"name": addon, "connected": conn is not None,
                     "account": (conn.account or None) if conn is not None else None})
    return web.json_response({"configured": oauth.configured(),
                              "redirect_uri": core_oauth.redirect_uri(request, oauth.PROVIDER.name), "addons": rows})


APP_KEY = "google_account_routes"


def setup(app: web.Application) -> None:
    """Register the Google status route (once: every Google addon's ``api.py`` calls this)."""
    if app.get(APP_KEY):
        return
    app[APP_KEY] = True
    app.router.add_get("/api/google/status", status_api)
