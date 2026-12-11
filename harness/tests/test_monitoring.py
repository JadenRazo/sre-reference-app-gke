from datetime import datetime, timezone
from urllib.parse import parse_qs, urlparse

import pytest

from regress.monitoring import BurnRateClient, MonitoringError

SLO = "projects/123/services/sre-app/serviceLevelObjectives/availability-99"
NOW = datetime(2026, 12, 12, 18, 30, 0, tzinfo=timezone.utc)


def make_client(body, calls=None):
    def http_get(url, headers):
        if calls is not None:
            calls.append((url, headers))
        return body

    return BurnRateClient(
        "my-project", SLO, token_source=lambda: "token-abc", http_get=http_get, now=lambda: NOW
    )


def test_request_uses_the_same_selector_as_the_alert_policy():
    calls = []
    make_client({}, calls).latest()
    url, headers = calls[0]
    query = parse_qs(urlparse(url).query)
    assert urlparse(url).path == "/v3/projects/my-project/timeSeries"
    assert query["filter"] == [f'select_slo_burn_rate("{SLO}", "60m")']
    assert query["interval.endTime"] == ["2026-12-12T18:30:00Z"]
    assert query["interval.startTime"] == ["2026-12-12T18:20:00Z"]
    assert headers == {"Authorization": "Bearer token-abc"}


def test_latest_returns_the_newest_point():
    body = {
        "timeSeries": [
            {
                "points": [
                    {"interval": {"endTime": "2026-12-12T18:29:00Z"}, "value": {"doubleValue": 21.5}},
                    {"interval": {"endTime": "2026-12-12T18:28:00Z"}, "value": {"doubleValue": 9.0}},
                ]
            }
        ]
    }
    assert make_client(body).latest() == pytest.approx(21.5)


def test_latest_is_none_before_monitoring_has_data():
    assert make_client({}).latest() is None
    assert make_client({"timeSeries": [{"points": []}]}).latest() is None


def test_points_without_a_double_value_are_skipped():
    body = {"timeSeries": [{"points": [{"interval": {"endTime": "x"}, "value": {}}]}]}
    assert make_client(body).latest() is None


def test_api_errors_propagate_as_monitoring_errors():
    def http_get(url, headers):
        raise MonitoringError("Monitoring API returned 403: denied")

    client = BurnRateClient("p", SLO, token_source=lambda: "t", http_get=http_get, now=lambda: NOW)
    with pytest.raises(MonitoringError, match="403"):
        client.latest()
