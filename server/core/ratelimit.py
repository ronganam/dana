"""Limits on wrong guesses at short secrets (pairing codes, the setup code), the count of wrong
keys on the connector listener (core/connector/door.py, which never refuses a right key for it),
the connector listener's ceiling on requests a second without a cloud app's key (:class:`Ceiling`) and
each cloud app's own bucket (:class:`Bucket`).

A :class:`FailureLimit` counts failures in a sliding window, per client
(:func:`client_key`) and for the whole server: past either limit every
attempt is refused until the window has moved on, the right one included. A
success does not reset the count. The overall limit bounds guessing from many
addresses (or forged ``X-Forwarded-For`` values on a server reached without a
proxy) at the cost of pausing that one action for everybody for a while.

Both are keyed by a value the caller chooses (an address, or an ``X-Forwarded-For`` entry), so
neither grows without bound: a client's entry goes once its failures leave the window (on the
next failure or look of anyone, at most every tenth of the window), there are at most
``max_clients`` entries (past it the oldest go; the overall count still counts every failure),
and each holds at most ``per_client`` times. In memory: a restart clears it.
"""

import time
from collections import OrderedDict, deque
from typing import Callable, Deque, Dict, Optional

from aiohttp import web

Clock = Callable[[], float]


def client_key(request: web.Request) -> str:
    """Who is asking, for counting: the last ``X-Forwarded-For`` entry (the
    address the nearest proxy saw) when there is one, else the peer address."""
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded.strip():
        last = forwarded.split(",")[-1].strip()
        if last:
            return last[:64]
    return request.remote or "unknown"


class FailureLimit:
    """At most ``per_client`` failures per client and ``overall`` failures in
    all within ``window`` seconds, remembering at most ``max_clients`` clients."""

    def __init__(self, per_client: int, overall: int, window: float, *, max_clients: int = 10_000,
                 clock: Clock = time.monotonic) -> None:
        self.per_client = per_client
        self.overall = overall
        self.window = window
        self.max_clients = max_clients
        self._clock = clock
        # Only the newest per_client / overall times matter: "at least N in the window" is "the N-th newest is in it".
        self._by_client: "OrderedDict[str, Deque[float]]" = OrderedDict()
        self._all: Deque[float] = deque(maxlen=overall)
        self._swept = clock()

    def _trim(self, times: Deque[float], now: float) -> None:
        while times and now - times[0] >= self.window:
            times.popleft()

    def _sweep(self, now: float) -> None:
        """Forget the clients whose failures all left the window (at most every tenth of the window)."""
        if now - self._swept < self.window / 10:
            return
        self._swept = now
        for key in [k for k, times in self._by_client.items() if not times or now - times[-1] >= self.window]:
            del self._by_client[key]

    def retry_after(self, key: str) -> Optional[int]:
        """Seconds until ``key`` may try again (None: it may now)."""
        now = self._clock()
        self._sweep(now)
        self._trim(self._all, now)
        mine = self._by_client.get(key)
        if mine is not None:
            self._trim(mine, now)
            if not mine:
                del self._by_client[key]
        waits = []
        if mine and len(mine) >= self.per_client:
            waits.append(self.window - (now - mine[0]))
        if len(self._all) >= self.overall:
            waits.append(self.window - (now - self._all[0]))
        return max(1, int(max(waits)) + 1) if waits else None

    def fail(self, key: str) -> None:
        """Count one failure of ``key``."""
        now = self._clock()
        self._sweep(now)
        mine = self._by_client.get(key)
        if mine is None:
            mine = self._by_client[key] = deque(maxlen=self.per_client)
            while len(self._by_client) > self.max_clients:
                self._by_client.popitem(last=False)
        else:
            self._by_client.move_to_end(key)
        mine.append(now)
        self._all.append(now)

    def overall_count(self) -> int:
        """Failures of every client within the window (counted up to ``overall``)."""
        self._trim(self._all, self._clock())
        return len(self._all)

    def clients(self) -> int:
        """How many clients are remembered now."""
        return len(self._by_client)

    def clear(self) -> None:
        """Forget every failure (tests)."""
        self._by_client.clear()
        self._all.clear()


class Ceiling:
    """At most ``per_client`` requests a second from one client and ``overall`` from all, counted in whole
    seconds of the clock: :meth:`admit` is a few dictionary operations, never I/O. At most ``max_clients``
    clients are counted in one second; a client past that counts only toward the overall ceiling. Each new
    second starts from nothing."""

    def __init__(self, per_client: int, overall: int, *, max_clients: int = 10_000,
                 clock: Clock = time.monotonic) -> None:
        self.per_client = per_client
        self.overall = overall
        self.max_clients = max_clients
        self._clock = clock
        self._second = -1
        self._all = 0
        self._by_client: Dict[str, int] = {}

    def admit(self, key: str) -> bool:
        """Count one request of ``key``; False when it is past a ceiling (it is then not served)."""
        second = int(self._clock())
        if second != self._second:
            self._second, self._all = second, 0
            self._by_client.clear()
        self._all += 1
        mine = self._by_client.get(key)
        if mine is None:
            if len(self._by_client) < self.max_clients:
                self._by_client[key] = 1
            mine = 1
        else:
            mine = self._by_client[key] = mine + 1
        return mine <= self.per_client and self._all <= self.overall

    def clients(self) -> int:
        """How many clients are counted in this second."""
        return len(self._by_client)

    def clear(self) -> None:
        """Forget this second's counts (tests)."""
        self._second, self._all = -1, 0
        self._by_client.clear()


class Bucket:
    """A token bucket: at most ``burst`` requests at once, refilled at ``rate`` a second (so at most ``rate`` a
    second sustained, measured continuously, not in whole seconds). :meth:`take` is arithmetic, never I/O."""

    def __init__(self, rate: float, burst: float, *, clock: Clock = time.monotonic) -> None:
        self.rate = float(rate)
        self.burst = float(burst)
        self._clock = clock
        self._tokens = self.burst
        self._at = clock()

    def take(self) -> bool:
        """Spend one request; False when the bucket is empty (it is then not served, and costs nothing)."""
        now = self._clock()
        self._tokens = min(self.burst, self._tokens + (now - self._at) * self.rate)
        self._at = now
        if self._tokens < 1.0:
            return False
        self._tokens -= 1.0
        return True


def too_many(retry_after: int) -> web.Response:
    """The answer to an attempt past the limit: 429 ``rate_limited``."""
    return web.json_response({"error": "rate_limited", "retry_after": retry_after}, status=429,
                             headers={"Retry-After": str(retry_after)})


# Wrong pairing codes (POST /api/pair, a code typed on /login): 10 per client
# and 200 in all per 10 minutes, against codes of 8 characters from 32 that
# live 5 minutes.
PAIRING_FAILURES = FailureLimit(per_client=10, overall=200, window=600.0)
# Wrong setup codes (POST /api/setup/admin).
SETUP_FAILURES = FailureLimit(per_client=10, overall=100, window=600.0)
