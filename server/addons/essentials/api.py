"""POST /api/car/start: Android Auto connected (docs/speak.md, "Said aloud"). ``{say, aloud}``: one short text in the user's
language, made to be heard ("" for nothing), and whether to say it or only show it (tests/fixtures/car_start_web.json)."""

from aiohttp import web

from core.auth import request_user
from addons.essentials import drive_brief


async def start(request: web.Request) -> web.Response:
    return web.json_response(await drive_brief.at_start(request_user(request)))


def setup(app: web.Application) -> None:
    app.router.add_post("/api/car/start", start)
