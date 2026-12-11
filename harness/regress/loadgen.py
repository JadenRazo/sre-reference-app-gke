"""A small load generator that also keeps score.

It sends GET requests at a steady rate from a few worker threads and records
the outcome of each one, so the experiment has a client-side view of the error
rate that does not depend on Cloud Monitoring's ingestion delay.
"""

from __future__ import annotations

import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass

Fetch = Callable[[str, float], int]
"""Takes (url, timeout_seconds) and returns an HTTP status code, or 0 if the request failed outright."""


def http_fetch(url: str, timeout: float) -> int:
    """Default Fetch: a plain GET. Connection errors and timeouts count as status 0."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:  # noqa: S310 (fixed lab URL)
            return int(response.status)
    except urllib.error.HTTPError as err:
        return int(err.code)
    except (urllib.error.URLError, TimeoutError, OSError):
        return 0


@dataclass(frozen=True)
class WindowStats:
    """Request outcomes between two timestamps."""

    total: int
    bad: int

    @property
    def error_rate(self) -> float:
        return self.bad / self.total if self.total else 0.0


class Stats:
    """Thread-safe log of (timestamp, was_bad) for every request sent."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._samples: list[tuple[float, bool]] = []

    def record(self, timestamp: float, status: int) -> None:
        bad = status == 0 or status >= 500
        with self._lock:
            self._samples.append((timestamp, bad))

    def window(self, start: float | None = None, end: float | None = None) -> WindowStats:
        """Outcomes with start <= timestamp < end. Open-ended when a bound is None."""
        with self._lock:
            chosen = [
                bad
                for ts, bad in self._samples
                if (start is None or ts >= start) and (end is None or ts < end)
            ]
        return WindowStats(total=len(chosen), bad=sum(chosen))


class LoadGenerator:
    """Drives `rps` requests per second at `url` until stopped."""

    def __init__(
        self,
        url: str,
        rps: float,
        *,
        workers: int = 4,
        timeout: float = 5.0,
        fetch: Fetch = http_fetch,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if rps <= 0:
            raise ValueError("rps must be positive")
        if workers <= 0:
            raise ValueError("workers must be positive")
        self.url = url
        self.rps = rps
        self.stats = Stats()
        self._workers = workers
        self._timeout = timeout
        self._fetch = fetch
        self._clock = clock
        self._sleep = sleep
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []

    def send_one(self) -> int:
        """Send a single request and record it. Exposed for tests."""
        status = self._fetch(self.url, self._timeout)
        self.stats.record(self._clock(), status)
        return status

    def _run(self) -> None:
        # Each worker sends at rps / workers, pacing against a schedule so a
        # slow response does not lower the overall rate.
        interval = self._workers / self.rps
        next_at = self._clock()
        while not self._stop.is_set():
            self.send_one()
            next_at += interval
            delay = next_at - self._clock()
            if delay > 0:
                self._sleep(delay)
            else:
                next_at = self._clock()

    def start(self) -> None:
        if self._threads:
            raise RuntimeError("load generator already started")
        for index in range(self._workers):
            thread = threading.Thread(target=self._run, name=f"loadgen-{index}", daemon=True)
            thread.start()
            self._threads.append(thread)

    def stop(self) -> None:
        self._stop.set()
        for thread in self._threads:
            thread.join(timeout=self._timeout + 1.0)
        self._threads.clear()
