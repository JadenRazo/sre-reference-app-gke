"""The regression experiment itself.

Phases:
    1. baseline   drive healthy traffic so the alert window is not empty
    2. inject     raise ERROR_RATE on the Deployment, which rolls out a new revision
    3. observe    poll the burn rate until it crosses the alert threshold
    4. rollback   `kubectl rollout undo`, the same step the runbook prescribes
    5. recover    keep traffic flowing and confirm the error rate comes back down

The rollback always runs once the injection has started, even if the harness
is interrupted or something raises, so the service is never left degraded.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Protocol

from . import burn
from .loadgen import WindowStats


class KubeLike(Protocol):
    def get_env(self, name: str) -> str | None: ...
    def revision(self) -> str: ...
    def set_env(self, name: str, value: str) -> None: ...
    def rollout_status(self, timeout_seconds: int = 300) -> None: ...
    def rollout_undo(self) -> None: ...


class LoadLike(Protocol):
    def start(self) -> None: ...
    def stop(self) -> None: ...
    def window(self, start: float | None = None, end: float | None = None) -> WindowStats: ...


class BurnSource(Protocol):
    def latest(self) -> float | None: ...


@dataclass(frozen=True)
class Config:
    slo: float = 0.99
    burn_threshold: float = 14.4
    window_minutes: float = 60.0
    injected_error_rate: float = 0.30
    env_name: str = "ERROR_RATE"
    baseline_seconds: float = 600.0
    max_observe_seconds: float = 1800.0
    hold_seconds: float = 60.0
    recovery_seconds: float = 300.0
    poll_seconds: float = 30.0
    rollout_timeout_seconds: int = 300


@dataclass
class BurnSample:
    at: str
    seconds_since_inject: float
    monitoring_burn_rate: float | None
    client_error_rate: float


@dataclass
class Timeline:
    """Everything the postmortem needs. Written to JSON at the end of a run."""

    config: dict
    hypothesis_detection_minutes: float | None
    started_at: str = ""
    baseline_env_value: str | None = None
    baseline_revision: str = ""
    injected_revision: str = ""
    t_inject: str = ""
    t_burn_exceeded: str | None = None
    t_rollback_started: str = ""
    t_rollback_complete: str = ""
    seconds_inject_to_burn_exceeded: float | None = None
    seconds_inject_to_rollback_complete: float | None = None
    baseline: dict = field(default_factory=dict)
    during: dict = field(default_factory=dict)
    recovery: dict = field(default_factory=dict)
    samples: list[BurnSample] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    outcome: str = "not started"

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _summarise(stats: WindowStats) -> dict:
    return {"requests": stats.total, "errors": stats.bad, "error_rate": round(stats.error_rate, 4)}


class Experiment:
    def __init__(
        self,
        kube: KubeLike,
        load: LoadLike,
        burn_source: BurnSource | None,
        config: Config = Config(),
        *,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
        log: Callable[[str], None] = print,
    ) -> None:
        self.kube = kube
        self.load = load
        self.burn_source = burn_source
        self.config = config
        self._clock = clock
        self._sleep = sleep
        self._log = log
        # Kept on the instance so a caller can still save it if run() raises.
        self.timeline: Timeline | None = None

    def _wait(self, seconds: float) -> None:
        """Sleep in poll-sized steps so Ctrl-C is handled promptly."""
        deadline = self._clock() + seconds
        while (remaining := deadline - self._clock()) > 0:
            self._sleep(min(remaining, self.config.poll_seconds))

    def _read_burn(self, timeline: Timeline) -> float | None:
        if self.burn_source is None:
            return None
        try:
            return self.burn_source.latest()
        except Exception as err:  # noqa: BLE001 - monitoring must never abort the run
            note = f"burn rate unavailable: {err}"
            if note not in timeline.notes:
                timeline.notes.append(note)
            return None

    def run(self) -> Timeline:
        cfg = self.config
        baseline_value = self.kube.get_env(cfg.env_name)
        baseline_rate = float(baseline_value) if baseline_value is not None else 0.0

        timeline = Timeline(
            config=asdict(cfg),
            hypothesis_detection_minutes=burn.predict_detection_minutes(
                baseline_minutes=cfg.baseline_seconds / 60.0,
                baseline_error_rate=baseline_rate,
                injected_error_rate=cfg.injected_error_rate,
                slo=cfg.slo,
                burn_threshold=cfg.burn_threshold,
                window_minutes=cfg.window_minutes,
            ),
            started_at=_iso(self._clock()),
            baseline_env_value=baseline_value,
            baseline_revision=self.kube.revision(),
        )
        self.timeline = timeline

        injected = False
        inject_at = 0.0
        baseline_start = self._clock()
        self.load.start()
        try:
            self._log(f"baseline: {cfg.baseline_seconds:.0f}s of traffic at {baseline_rate:.3f} error rate")
            self._wait(cfg.baseline_seconds)

            self._log(f"inject: {cfg.env_name}={cfg.injected_error_rate}")
            injected = True
            self.kube.set_env(cfg.env_name, str(cfg.injected_error_rate))
            self.kube.rollout_status(cfg.rollout_timeout_seconds)
            inject_at = self._clock()
            timeline.t_inject = _iso(inject_at)
            timeline.injected_revision = self.kube.revision()
            timeline.baseline = _summarise(self.load.window(baseline_start, inject_at))

            exceeded_at = self._observe(timeline, inject_at)
            if exceeded_at is not None:
                timeline.t_burn_exceeded = _iso(exceeded_at)
                timeline.seconds_inject_to_burn_exceeded = round(exceeded_at - inject_at, 1)
                self._log(f"burn rate crossed {cfg.burn_threshold}; holding {cfg.hold_seconds:.0f}s")
                self._wait(cfg.hold_seconds)
                timeline.outcome = "burn threshold crossed, rolled back"
            else:
                timeline.outcome = "observation window ended without crossing, rolled back"
        except KeyboardInterrupt:
            timeline.outcome = "interrupted, rolled back" if injected else "interrupted before injection"
            timeline.notes.append("run interrupted by operator")
        finally:
            if injected:
                self._rollback(timeline, inject_at)
            self.load.stop()
        return timeline

    def _observe(self, timeline: Timeline, inject_at: float) -> float | None:
        cfg = self.config
        deadline = inject_at + cfg.max_observe_seconds
        while self._clock() < deadline:
            self._sleep(cfg.poll_seconds)
            now = self._clock()
            value = self._read_burn(timeline)
            client = self.load.window(inject_at, now)
            timeline.samples.append(
                BurnSample(
                    at=_iso(now),
                    seconds_since_inject=round(now - inject_at, 1),
                    monitoring_burn_rate=None if value is None else round(value, 2),
                    client_error_rate=round(client.error_rate, 4),
                )
            )
            shown = "n/a" if value is None else f"{value:.1f}"
            self._log(f"  +{now - inject_at:5.0f}s  burn={shown}  client error rate={client.error_rate:.3f}")
            if value is not None and value > cfg.burn_threshold:
                return now
        return None

    def _rollback(self, timeline: Timeline, inject_at: float) -> None:
        cfg = self.config
        started = self._clock()
        timeline.t_rollback_started = _iso(started)
        if inject_at:
            timeline.during = _summarise(self.load.window(inject_at, started))
        self._log("rollback: kubectl rollout undo")
        self.kube.rollout_undo()
        self.kube.rollout_status(cfg.rollout_timeout_seconds)
        done = self._clock()
        timeline.t_rollback_complete = _iso(done)
        if inject_at:
            timeline.seconds_inject_to_rollback_complete = round(done - inject_at, 1)

        restored = self.kube.get_env(cfg.env_name)
        if restored != timeline.baseline_env_value:
            timeline.notes.append(
                f"after rollback {cfg.env_name}={restored!r}, expected {timeline.baseline_env_value!r}"
            )

        self._log(f"recover: {cfg.recovery_seconds:.0f}s of traffic on the restored revision")
        try:
            self._wait(cfg.recovery_seconds)
        except KeyboardInterrupt:
            timeline.notes.append("recovery observation cut short by operator")
        timeline.recovery = _summarise(self.load.window(done, self._clock()))
