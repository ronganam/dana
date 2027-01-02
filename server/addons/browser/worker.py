"""Dana's client of the browser worker (docs/browser.md, "The worker"): HTTP on
``BROWSER_WORKER_URL`` with the key from ``<data dir>/browser/worker.key``, which
Dana writes once and the worker reads from the shared folder."""

import os
import secrets
from typing import Any, Dict, Optional

import aiohttp

from core import paths

DEFAULT_URL = "http://127.0.0.1:8093"
KEY_HEADER = "X-Browser-Key"
# Page actions wait for the page to settle (a few seconds); a slow site gets this long in all.
ACT_TIMEOUT = 45.0
READ_TIMEOUT = 30.0

_session: Optional[aiohttp.ClientSession] = None


class WorkerError(RuntimeError):
    """The worker refused or could not be reached: ``code`` (``unreachable``, ``timeout``, ``too_many``,
    ``profile_busy``, ``not_found``…) and a sentence for people."""

    def __init__(self, code: str, message: str, status: int = 0) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


def base_url() -> str:
    return (os.getenv("BROWSER_WORKER_URL") or DEFAULT_URL).rstrip("/")


def key_file():
    return paths.BROWSER_DIR / "worker.key"


def key() -> str:
    """The worker's key, made on first use (32 random bytes, hex, mode 600)."""
    path = key_file()
    try:
        value = path.read_text().strip()
        if value:
            return value
    except FileNotFoundError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    value = secrets.token_hex(32)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(value)
    os.replace(tmp, path)
    return value


def headers() -> Dict[str, str]:
    return {KEY_HEADER: key()}


def _client() -> aiohttp.ClientSession:
    global _session
    if _session is None or _session.closed:
        _session = aiohttp.ClientSession()
    return _session


async def close() -> None:
    global _session
    if _session is not None and not _session.closed:
        await _session.close()
    _session = None


async def request(method: str, path: str, *, body: Optional[Dict[str, Any]] = None,
                  timeout: Optional[float] = None) -> Any:
    """One JSON call to the worker; raises :class:`WorkerError` for an error answer or no answer."""
    try:
        async with _client().request(method, base_url() + path, json=body, headers=headers(),
                                     timeout=aiohttp.ClientTimeout(total=timeout or READ_TIMEOUT)) as r:
            data = await r.json(content_type=None) if r.content_type == "application/json" else None
            if r.status >= 400:
                data = data if isinstance(data, dict) else {}
                raise WorkerError(str(data.get("error") or f"http_{r.status}"),
                                  str(data.get("message") or f"The browser answered {r.status}."), r.status)
            return data
    except WorkerError:
        raise
    except TimeoutError as e:
        raise WorkerError("timeout", "The browser did not answer in time (a page may still be loading).") from e
    except (aiohttp.ClientError, OSError) as e:
        raise WorkerError("unreachable", "The browser worker is not running or did not answer "
                          f"({type(e).__name__}).") from e


async def screenshot(session_id: str) -> bytes:
    """The active tab's viewport as JPEG."""
    try:
        async with _client().get(f"{base_url()}/sessions/{session_id}/screenshot", headers=headers(),
                                 timeout=aiohttp.ClientTimeout(total=READ_TIMEOUT)) as r:
            if r.status >= 400:
                raise WorkerError(f"http_{r.status}", "The browser could not take a screenshot.", r.status)
            return await r.read()
    except WorkerError:
        raise
    except TimeoutError as e:
        raise WorkerError("timeout", "The browser did not answer in time (a page may still be loading).") from e
    except (aiohttp.ClientError, OSError) as e:
        raise WorkerError("unreachable", "The browser worker did not answer.") from e


async def view(session_id: str) -> aiohttp.ClientWebSocketResponse:
    """The worker's live view WebSocket of a session (the caller closes it)."""
    url = base_url().replace("http://", "ws://", 1).replace("https://", "wss://", 1)
    try:
        return await _client().ws_connect(f"{url}/sessions/{session_id}/view", headers=headers(),
                                          heartbeat=30, max_msg_size=16 * 1024 * 1024)
    except aiohttp.WSServerHandshakeError as e:
        if e.status == 404:
            raise WorkerError("not_found", "That browser is no longer open.", 404) from e
        raise WorkerError("unreachable", "The browser worker did not answer.") from e
    except (aiohttp.ClientError, TimeoutError, OSError) as e:
        raise WorkerError("unreachable", "The browser worker did not answer.") from e
