"""Burn-rate arithmetic.

Everything here is pure math so it can be tested without a cluster and so the
experiment can state its hypothesis before it runs.

Vocabulary:
    SLO            the target fraction of good requests, for example 0.99
    error budget   1 - SLO, the fraction of requests allowed to fail
    burn rate      observed error rate divided by the error budget. A burn
                   rate of 1 spends the budget exactly over the SLO period.
"""

from __future__ import annotations


def error_budget(slo: float) -> float:
    """Fraction of requests that may fail while still meeting the SLO."""
    if not 0.0 < slo < 1.0:
        raise ValueError(f"slo must be between 0 and 1, got {slo}")
    return 1.0 - slo


def burn_rate(error_rate: float, slo: float) -> float:
    """How many times faster than sustainable the budget is being spent."""
    if error_rate < 0.0:
        raise ValueError(f"error_rate cannot be negative, got {error_rate}")
    return error_rate / error_budget(slo)


def error_rate_at_threshold(burn_threshold: float, slo: float) -> float:
    """The error rate at which an alert with this burn-rate threshold fires."""
    return burn_threshold * error_budget(slo)


def hours_to_exhaustion(burn: float, period_days: int = 30) -> float | None:
    """Hours until a full budget is spent at this burn rate. None if never."""
    if burn <= 0.0:
        return None
    return period_days * 24.0 / burn


def budget_spent_fraction(burn: float, window_minutes: float, period_days: int = 30) -> float:
    """Share of the whole period's budget consumed by `window_minutes` at this burn rate."""
    return burn * window_minutes / (period_days * 24.0 * 60.0)


def predict_detection_minutes(
    *,
    baseline_minutes: float,
    baseline_error_rate: float,
    injected_error_rate: float,
    slo: float,
    burn_threshold: float,
    window_minutes: float,
) -> float | None:
    """Minutes after injection until the windowed burn rate crosses the threshold.

    The alert looks at every request in the last `window_minutes`. Healthy
    traffic that is already in the window dilutes the bad traffic, so the more
    baseline traffic there is, the longer the alert takes. Assumes a constant
    request rate. Returns None when the injected rate can never cross.

    Two cases:
      * baseline + answer still fits inside the window: every request since the
        start counts, so solve (b*B + i*t) / (B + t) = e for t.
      * otherwise the window is full and old baseline minutes fall out as bad
        minutes enter: solve (b*(W - t) + i*t) / W = e for t.
    """
    threshold_rate = error_rate_at_threshold(burn_threshold, slo)
    if baseline_error_rate >= threshold_rate:
        return 0.0
    if injected_error_rate <= threshold_rate:
        return None

    in_window_baseline = min(baseline_minutes, window_minutes)
    growing = in_window_baseline * (threshold_rate - baseline_error_rate) / (
        injected_error_rate - threshold_rate
    )
    if in_window_baseline + growing <= window_minutes:
        return growing
    return window_minutes * (threshold_rate - baseline_error_rate) / (
        injected_error_rate - baseline_error_rate
    )
