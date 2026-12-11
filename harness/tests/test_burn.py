import pytest

from regress import burn


def test_error_budget_is_one_minus_slo():
    assert burn.error_budget(0.99) == pytest.approx(0.01)


@pytest.mark.parametrize("bad", [0.0, 1.0, 1.5, -0.1])
def test_error_budget_rejects_impossible_slo(bad):
    with pytest.raises(ValueError):
        burn.error_budget(bad)


def test_burn_rate_of_one_spends_budget_exactly():
    assert burn.burn_rate(0.01, 0.99) == pytest.approx(1.0)


def test_fast_burn_threshold_is_14_point_4_percent_errors():
    assert burn.error_rate_at_threshold(14.4, 0.99) == pytest.approx(0.144)


def test_slow_burn_threshold_is_6_percent_errors():
    assert burn.error_rate_at_threshold(6.0, 0.99) == pytest.approx(0.06)


def test_fast_burn_exhausts_a_30_day_budget_in_50_hours():
    assert burn.hours_to_exhaustion(14.4) == pytest.approx(50.0)


def test_slow_burn_exhausts_a_30_day_budget_in_5_days():
    assert burn.hours_to_exhaustion(6.0) == pytest.approx(120.0)


def test_zero_burn_never_exhausts():
    assert burn.hours_to_exhaustion(0.0) is None


def test_one_hour_at_fast_burn_spends_two_percent_of_the_budget():
    assert burn.budget_spent_fraction(14.4, 60) == pytest.approx(0.02)


def test_six_hours_at_slow_burn_spends_five_percent_of_the_budget():
    assert burn.budget_spent_fraction(6.0, 360) == pytest.approx(0.05)


PREDICT = dict(injected_error_rate=0.30, slo=0.99, burn_threshold=14.4, window_minutes=60.0)


def test_prediction_with_short_baseline_is_diluted_by_it():
    minutes = burn.predict_detection_minutes(
        baseline_minutes=10, baseline_error_rate=0.005, **PREDICT
    )
    # (0.005*10 + 0.30*t) / (10 + t) = 0.144
    assert minutes == pytest.approx(8.91, abs=0.01)


def test_prediction_with_full_window_of_baseline_takes_longest():
    minutes = burn.predict_detection_minutes(
        baseline_minutes=60, baseline_error_rate=0.005, **PREDICT
    )
    # (0.005*(60 - t) + 0.30*t) / 60 = 0.144
    assert minutes == pytest.approx(28.27, abs=0.01)


def test_baseline_longer_than_the_window_changes_nothing():
    full = burn.predict_detection_minutes(baseline_minutes=60, baseline_error_rate=0.005, **PREDICT)
    longer = burn.predict_detection_minutes(baseline_minutes=600, baseline_error_rate=0.005, **PREDICT)
    assert longer == pytest.approx(full)


def test_no_baseline_means_immediate_detection():
    minutes = burn.predict_detection_minutes(
        baseline_minutes=0, baseline_error_rate=0.005, **PREDICT
    )
    assert minutes == pytest.approx(0.0)


def test_injection_below_threshold_is_never_detected():
    minutes = burn.predict_detection_minutes(
        baseline_minutes=10,
        baseline_error_rate=0.005,
        injected_error_rate=0.10,
        slo=0.99,
        burn_threshold=14.4,
        window_minutes=60.0,
    )
    assert minutes is None


def test_baseline_already_over_threshold_is_detected_at_once():
    minutes = burn.predict_detection_minutes(
        baseline_minutes=10, baseline_error_rate=0.20, **PREDICT
    )
    assert minutes == 0.0


def test_prediction_is_continuous_where_the_two_cases_meet():
    # The crossover is the baseline length where baseline + answer == window.
    just_under = burn.predict_detection_minutes(baseline_minutes=31.7, baseline_error_rate=0.005, **PREDICT)
    just_over = burn.predict_detection_minutes(baseline_minutes=31.8, baseline_error_rate=0.005, **PREDICT)
    assert just_over == pytest.approx(just_under, abs=0.2)
