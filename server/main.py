# Dana's own .env, and LiteLLM kept from loading any, before anything else is
# imported: several modules (e.g. core.paths) read their configuration at import
# time, and LiteLLM reads LITELLM_MODE when it is first imported (core/env_file.py).
from core import env_file
env_file.load()

import asyncio  # noqa: E402
import logging  # noqa: E402
import os  # noqa: E402
import sys  # noqa: E402

# The addons first (importing the package loads them all: core/addons/loader.py),
# then the rest of the app.
import addons  # noqa: E402,F401
from core.telegram_bot import TelegramBot  # noqa: E402
from core.server import start_webhook_listener  # noqa: E402
from core.connector import door as connector_door  # noqa: E402
from core import auth, clock, db, lifecycle, llm, llm_provider, public_url, session_runner, setup, users  # noqa: E402
from core.paths import DATA_DIR, ensure_data_dirs  # noqa: E402
from addons import bootstrap as addons_bootstrap  # noqa: E402
from core.addons import loader, registry, store  # noqa: E402
from core.addons.crypto import CredentialsKeyError  # noqa: E402

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger("dana")
# Libraries that log every call at INFO (LiteLLM twice per model call, Google's client a cache notice per
# request): their warnings and errors still show.
for _noisy in ("LiteLLM", "litellm", "LiteLLM Router", "httpx", "googleapiclient.discovery_cache"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)
# The access log: changes, errors and slow requests only, not every poll (core/debug_api.py QuietAccessLog).
from core.debug_api import QuietAccessLog  # noqa: E402
logging.getLogger("aiohttp.access").addFilter(QuietAccessLog())

async def main():
    logger.info("Initializing modular AI assistant...")
    ensure_data_dirs()
    logger.info(f"Data directory: {DATA_DIR}")
    # The schema (core's, then each loaded addon's), then the data every part
    # relies on, before anything reads the database. A database older than
    # Dana 9.0 stops the start here; an installed addon whose migrations fail is
    # taken out and the start goes on (core/addons/loader.py).
    try:
        applied = loader.migrate()
    except db.SchemaError as e:
        logger.error(str(e))
        sys.exit(1)
    if applied:
        logger.info(f"Database migrated: {', '.join(applied)}")
    for name, why in applied.failed.items():
        logger.error(f"Addon {name} not loaded: {why}")
    # The first admin: from env on a headless install (API_TOKEN set) or in
    # local development; otherwise a server without users waits in setup mode
    # for the first admin to be created on the setup page (core/setup.py).
    if not setup.required():
        users.bootstrap()
    # Addons: the credentials key (generated into the data directory when
    # CREDENTIALS_KEY is unset), then the first admin's default addons (once).
    # A wrong key stops the start here.
    try:
        addons_bootstrap.bootstrap()
    except CredentialsKeyError as e:
        logger.error(str(e))
        sys.exit(1)
    # What each addon prepares for its users at start (default lists, prompt
    # blocks…) runs as its at_start jobs once the web server listens.
    # Resolve the server's timezone up front (logs where it came from).
    clock.get_timezone()
    
    # 1. Each user's addons and the first admin's tools (every addon loaded on import: core/addons/loader.py)
    for user in users.list_users():
        logger.info(f"User {user.id} ({user.access}): {', '.join(store.connected_addons(user))}")
    admin = users.first_admin()
    tools = registry.tool_schemas(admin) if admin is not None else []
    logger.info(f"The first admin's tools: {len(tools)} (their descriptions at DEBUG)")
    for t in tools:
        logger.debug(f" - {t['function']['name']}: {t['function']['description']}")
        
    # 2. Telegram is optional: without a bot token Dana runs web / app only
    telegram_token = os.getenv("TELEGRAM_BOT_TOKEN")
    if not telegram_token:
        logger.warning("TELEGRAM_BOT_TOKEN is not set: running without the Telegram bot (web and apps only).")

    # The LLM provider an admin chose in the app (its key, kept encrypted) under the
    # provider's env name, unless env sets one (core/llm_provider.py).
    llm_provider.apply()
    llm.log_configuration()

    # 3. The conversation core: the agent every channel's runs use
    logger.info(f"Configuring ReAct loop with model: {session_runner.agent().model}")

    # 4. The Telegram channel adapter (also core.notify's sender), when configured
    bot = TelegramBot(token=telegram_token) if telegram_token else None
    
    # 5. The web server (with the background loops and the addons' jobs), then Telegram long polling
    webhook_port = int(os.getenv("PORT", "8080"))
    setup_url = setup.begin(public_url.configured() or f"http://localhost:{webhook_port}")
    if setup_url:
        # The one line that carries the one-time setup code: whoever opens it creates the first admin.
        logger.warning(f"Dana is not set up yet. Open {setup_url} to create the first admin.")
    
    runner = connector_runner = None
    lifecycle.stop_on_sigterm()
    try:
        runner = await start_webhook_listener(port=webhook_port, host=auth.bind_host())
        # The connector listener, Dana's public door for cloud connected apps: only when CONNECTOR_PORT is
        # set and its settings hold (core/connector/door.py; server/docs/operations.md).
        connector_runner = await connector_door.start()
        if connector_runner:
            from core.connector import apps as connector_apps
            logger.info("Connector listener: apps over the internet "
                        + ("may read and act (CONNECTOR_CLOUD_ACTS is on)" if connector_apps.cloud_acts()
                           else "only read (CONNECTOR_CLOUD_ACTS is off)"))
        # Serve until stopped, or until an admin asks for a restart (POST /api/server/restart:
        # exit cleanly, the supervisor starts Dana again; core/lifecycle.py).
        serving = asyncio.create_task(bot.start() if bot is not None else asyncio.Event().wait())
        restart = asyncio.create_task(lifecycle.wait_for_restart())
        done, _ = await asyncio.wait({serving, restart}, return_when=asyncio.FIRST_COMPLETED)
        for task in (serving, restart):
            if task not in done:
                task.cancel()
        await asyncio.gather(serving, restart, return_exceptions=True)
        if serving in done:
            serving.result()  # the bot stopped: re-raise what stopped it
    except Exception as e:
        logger.error(f"Critical error running assistant services: {e}", exc_info=True)
        sys.exit(1)
    finally:
        if connector_runner:
            await connector_runner.cleanup()
        if runner:
            logger.info("Stopping webhook listener...")
            await runner.cleanup()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Shutting down personal assistant. Goodbye!")
