"""Reads the SLO burn rate from Cloud Monitoring.

This asks the Monitoring API for the same time series the alert policy
evaluates (the `select_slo_burn_rate` selector), so the timeline records what
the alert saw, not only what the load generator saw.

The value lags reality: load balancer metrics are sampled every 60 seconds and
can take a few more minutes to appear. That lag is part of what the experiment
measures.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from .kube import Runner, run_command

HttpGet = Callable[[str, dict[str, str]], dict]
"""Takes (url, headers) and returns the decoded JSON body."""

API = "https://monitoring.googleapis.com/v3"


class MonitoringError(RuntimeError):
    pass


def http_get_json(url: str, headers: dict[str, str]) -> dict:
    """Default HttpGet."""
    request = urllib.request.Request(url, headers=headers)  # noqa: S310 (fixed Google API host)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:  # noqa: S310
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", errors="replace")[:300]
        raise MonitoringError(f"Monitoring API returned {err.code}: {detail}") from err
    except (urllib.error.URLError, TimeoutError, OSError) as err:
        raise MonitoringError(f"Monitoring API unreachable: {err}") from err


def gcloud_access_token(runner: Runner = run_command) -> str:
    """Short-lived token for whoever is logged in to gcloud. Nothing is stored."""
    return runner(["gcloud", "auth", "print-access-token"]).strip()


def _rfc3339(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class BurnRateClient:
    """Latest burn rate for one SLO over one lookback window."""

    def __init__(
        self,
        project: str,
        slo_name: str,
        *,
        lookback: str = "60m",
        token_source: Callable[[], str] = gcloud_access_token,
        http_get: HttpGet = http_get_json,
        now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self.project = project
        self.slo_name = slo_name
        self.lookback = lookback
        self._token_source = token_source
        self._http_get = http_get
        self._now = now

    def build_url(self) -> str:
        end = self._now()
        start = end - timedelta(minutes=10)
        query = urllib.parse.urlencode(
            {
                "filter": f'select_slo_burn_rate("{self.slo_name}", "{self.lookback}")',
                "interval.startTime": _rfc3339(start),
                "interval.endTime": _rfc3339(end),
            }
        )
        return f"{API}/projects/{self.project}/timeSeries?{query}"

    def latest(self) -> float | None:
        """Most recent burn rate, or None when Monitoring has no point yet."""
        body = self._http_get(
            self.build_url(), {"Authorization": f"Bearer {self._token_source()}"}
        )
        newest: tuple[str, float] | None = None
        for series in body.get("timeSeries", []):
            for point in series.get("points", []):
                end_time = point.get("interval", {}).get("endTime", "")
                value = point.get("value", {}).get("doubleValue")
                if value is None:
                    continue
                if newest is None or end_time > newest[0]:
                    newest = (end_time, float(value))
        return newest[1] if newest else None
