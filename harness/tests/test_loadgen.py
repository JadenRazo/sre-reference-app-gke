import itertools

import pytest

from regress.loadgen import LoadGenerator, Stats


def test_stats_counts_5xx_and_failed_requests_as_bad():
    stats = Stats()
    for ts, status in enumerate([200, 204, 404, 500, 503, 0]):
        stats.record(float(ts), status)
    window = stats.window()
    assert window.total == 6
    assert window.bad == 3
    assert window.error_rate == pytest.approx(0.5)


def test_stats_window_is_half_open():
    stats = Stats()
    for ts in (10.0, 20.0, 30.0):
        stats.record(ts, 500)
    assert stats.window(10.0, 30.0).total == 2
    assert stats.window(start=20.0).total == 2
    assert stats.window(end=20.0).total == 1


def test_empty_window_has_zero_error_rate():
    assert Stats().window().error_rate == 0.0


def test_send_one_records_the_status_it_received():
    statuses = itertools.cycle([200, 500])
    generator = LoadGenerator(
        "http://example.invalid/",
        rps=5,
        fetch=lambda url, timeout: next(statuses),
        clock=lambda: 100.0,
    )
    assert [generator.send_one() for _ in range(4)] == [200, 500, 200, 500]
    assert generator.stats.window().error_rate == pytest.approx(0.5)


def test_generator_sends_until_stopped():
    sent = []
    generator = LoadGenerator(
        "http://example.invalid/",
        rps=400,
        workers=2,
        fetch=lambda url, timeout: sent.append(url) or 200,
    )
    generator.start()
    while len(sent) < 20:
        pass
    generator.stop()
    assert generator.stats.window().total >= 20
    assert generator.stats.window().bad == 0


def test_generator_cannot_be_started_twice():
    generator = LoadGenerator("http://example.invalid/", rps=100, fetch=lambda url, timeout: 200)
    generator.start()
    try:
        with pytest.raises(RuntimeError):
            generator.start()
    finally:
        generator.stop()


@pytest.mark.parametrize("kwargs", [{"rps": 0}, {"rps": -1}, {"rps": 5, "workers": 0}])
def test_generator_rejects_nonsense_settings(kwargs):
    with pytest.raises(ValueError):
        LoadGenerator("http://example.invalid/", **kwargs)
