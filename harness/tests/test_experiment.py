import json

import pytest

from regress.experiment import Config, Experiment
from regress.loadgen import WindowStats


class FakeClock:
    """Time only moves when something sleeps."""

    def __init__(self, start=1_000_000.0):
        self.now = start

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class FakeKube:
    """Models a Deployment's revision history closely enough to test rollback."""

    def __init__(self, clock, error_rate="0.005", fail_rollout_at=None):
        self.clock = clock
        self.history = [error_rate]
        self.changes = [(0.0, float(error_rate))]
        self.calls = []
        self._fail_rollout_at = fail_rollout_at
        self._rollouts = 0

    def _apply(self, value):
        self.history.append(value)
        self.changes.append((self.clock.time(), float(value)))

    def get_env(self, name):
        return self.history[-1]

    def revision(self):
        return str(len(self.history))

    def set_env(self, name, value):
        self.calls.append(("set_env", name, value))
        self._apply(value)

    def rollout_status(self, timeout_seconds=300):
        self._rollouts += 1
        self.calls.append(("rollout_status", timeout_seconds))
        if self._fail_rollout_at == self._rollouts:
            raise RuntimeError("rollout timed out")

    def rollout_undo(self):
        self.calls.append(("rollout_undo",))
        self._apply(self.history[-2])


class FakeLoad:
    """Sends a steady rate and fails requests at whatever rate was configured at the time."""

    def __init__(self, kube, clock, rps=5):
        self.kube, self.clock, self.rps = kube, clock, rps
        self.started = self.stopped = False

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True

    def window(self, start=None, end=None):
        end = self.clock.time() if end is None else end
        if start is None or end <= start:
            return WindowStats(total=0, bad=0)
        changes = self.kube.changes + [(float("inf"), 0.0)]
        total = bad = 0.0
        for (began, rate), (ended, _) in zip(changes, changes[1:]):
            seconds = max(min(end, ended) - max(start, began), 0.0)
            total += seconds * self.rps
            bad += seconds * self.rps * rate
        return WindowStats(total=round(total), bad=round(bad))


class ScriptedBurn:
    def __init__(self, values):
        self.values = list(values)

    def latest(self):
        value = self.values.pop(0) if self.values else None
        if isinstance(value, Exception):
            raise value
        return value


FAST = Config(
    baseline_seconds=120,
    max_observe_seconds=300,
    hold_seconds=30,
    recovery_seconds=60,
    poll_seconds=30,
)


def build(burn_values, kube_class=FakeKube, config=FAST, **kube_args):
    clock = FakeClock()
    kube = kube_class(clock, **kube_args)
    load = FakeLoad(kube, clock)
    burn = ScriptedBurn(burn_values) if burn_values is not None else None
    experiment = Experiment(
        kube, load, burn, config, clock=clock.time, sleep=clock.sleep, log=lambda message: None
    )
    return experiment, kube, load, clock


def test_happy_path_injects_detects_and_rolls_back():
    experiment, kube, load, _ = build([2.0, 9.5, 16.1])
    timeline = experiment.run()

    assert timeline.outcome == "burn threshold crossed, rolled back"
    assert [call[0] for call in kube.calls] == [
        "set_env", "rollout_status", "rollout_undo", "rollout_status"
    ]
    assert kube.calls[0] == ("set_env", "ERROR_RATE", "0.3")
    assert kube.get_env("ERROR_RATE") == "0.005"
    assert timeline.seconds_inject_to_burn_exceeded == 90.0
    # detection at 90s, hold 30s, rollback is instant in the fake
    assert timeline.seconds_inject_to_rollback_complete == 120.0
    assert [s.monitoring_burn_rate for s in timeline.samples] == [2.0, 9.5, 16.1]
    assert load.started and load.stopped
    assert timeline.notes == []


def test_timeline_states_its_hypothesis_before_the_result():
    experiment, *_ = build([20.0])
    timeline = experiment.run()
    # 2 minutes of baseline at 0.5%, 30% injected: 2 * 0.139 / 0.156
    assert timeline.hypothesis_detection_minutes == pytest.approx(1.78, abs=0.01)


def test_phases_report_their_own_error_rates():
    experiment, *_ = build([20.0])
    timeline = experiment.run()
    assert timeline.baseline == {"requests": 600, "errors": 3, "error_rate": 0.005}
    assert timeline.during["error_rate"] == pytest.approx(0.30)
    assert timeline.recovery["error_rate"] == pytest.approx(0.005, abs=0.002)


def test_never_crossing_still_rolls_back():
    experiment, kube, _, _ = build([1.0] * 20)
    timeline = experiment.run()
    assert timeline.outcome == "observation window ended without crossing, rolled back"
    assert timeline.t_burn_exceeded is None
    assert ("rollout_undo",) in kube.calls
    assert kube.get_env("ERROR_RATE") == "0.005"
    assert len(timeline.samples) == 10


def test_runs_without_monitoring_access():
    experiment, kube, _, _ = build(None)
    timeline = experiment.run()
    assert all(sample.monitoring_burn_rate is None for sample in timeline.samples)
    assert all(sample.client_error_rate > 0.25 for sample in timeline.samples)
    assert kube.get_env("ERROR_RATE") == "0.005"


def test_monitoring_failure_is_noted_once_and_does_not_abort():
    experiment, kube, _, _ = build([RuntimeError("403 denied"), RuntimeError("403 denied"), 15.0])
    timeline = experiment.run()
    assert timeline.notes == ["burn rate unavailable: 403 denied"]
    assert timeline.outcome == "burn threshold crossed, rolled back"


def test_failed_injection_rollout_is_rolled_back_before_the_error_surfaces():
    experiment, kube, load, _ = build([20.0], fail_rollout_at=1)
    with pytest.raises(RuntimeError, match="rollout timed out"):
        experiment.run()
    assert ("rollout_undo",) in kube.calls
    assert kube.get_env("ERROR_RATE") == "0.005"
    assert load.stopped
    # The partial timeline survives the crash so the caller can still save it.
    assert experiment.timeline.t_rollback_complete.endswith("Z")
    assert experiment.timeline.baseline_revision == "1"


def test_interrupt_during_observation_rolls_back():
    class InterruptingBurn:
        def latest(self):
            raise KeyboardInterrupt

    clock = FakeClock()
    kube = FakeKube(clock)
    experiment = Experiment(
        kube, FakeLoad(kube, clock), InterruptingBurn(), FAST,
        clock=clock.time, sleep=clock.sleep, log=lambda message: None,
    )
    timeline = experiment.run()
    assert timeline.outcome == "interrupted, rolled back"
    assert kube.get_env("ERROR_RATE") == "0.005"


def test_interrupt_during_baseline_changes_nothing():
    clock = FakeClock()
    kube = FakeKube(clock)

    def interrupted_sleep(seconds):
        raise KeyboardInterrupt

    experiment = Experiment(
        kube, FakeLoad(kube, clock), None, FAST,
        clock=clock.time, sleep=interrupted_sleep, log=lambda message: None,
    )
    timeline = experiment.run()
    assert timeline.outcome == "interrupted before injection"
    assert kube.calls == []


def test_rollback_that_lands_on_the_wrong_value_is_flagged():
    class DriftingKube(FakeKube):
        def rollout_undo(self):
            self.calls.append(("rollout_undo",))
            self._apply("0.05")

    experiment, *_ = build([20.0], kube_class=DriftingKube)
    timeline = experiment.run()
    assert any("expected '0.005'" in note for note in timeline.notes)


def test_timeline_serialises_to_json():
    experiment, *_ = build([20.0])
    document = json.loads(experiment.run().to_json())
    assert document["config"]["burn_threshold"] == 14.4
    assert document["samples"][0]["seconds_since_inject"] == 30.0
    assert document["t_inject"].endswith("Z")
