"""Command line entry point.

    python -m regress predict  --baseline-minutes 10
    python -m regress run      --url http://GATEWAY_IP/ --project PROJECT --slo-name projects/.../serviceLevelObjectives/availability-99
    python -m regress rollback

Run from the harness/ directory, or install it with `pip install -e harness`.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import burn
from .experiment import Config, Experiment
from .kube import Kube
from .loadgen import LoadGenerator
from .monitoring import BurnRateClient


class _Load:
    """Adapts LoadGenerator to the small interface Experiment expects."""

    def __init__(self, generator: LoadGenerator) -> None:
        self._generator = generator

    def start(self) -> None:
        self._generator.start()

    def stop(self) -> None:
        self._generator.stop()

    def window(self, start=None, end=None):
        return self._generator.stats.window(start, end)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="regress", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    def add_slo_args(p: argparse.ArgumentParser) -> None:
        p.add_argument("--slo", type=float, default=0.99, help="SLO target (default 0.99)")
        p.add_argument("--burn-threshold", type=float, default=14.4, help="alert threshold (default 14.4)")
        p.add_argument("--window-minutes", type=float, default=60.0, help="alert lookback (default 60)")
        p.add_argument("--inject", type=float, default=0.30, help="error rate to inject (default 0.30)")

    predict = sub.add_parser("predict", help="state the hypothesis: when should the alert fire?")
    add_slo_args(predict)
    predict.add_argument("--baseline-minutes", type=float, default=10.0)
    predict.add_argument("--baseline-error-rate", type=float, default=0.005)

    run = sub.add_parser("run", help="run the full experiment and write a timeline")
    add_slo_args(run)
    run.add_argument("--url", required=True, help="service URL, for example http://GATEWAY_IP/")
    run.add_argument("--rps", type=float, default=5.0)
    run.add_argument("--namespace", default="sre-app")
    run.add_argument("--deployment", default="sre-app")
    run.add_argument("--project", help="GCP project id; with --slo-name enables burn-rate polling")
    run.add_argument("--slo-name", help="full SLO resource name (terraform output slo_name)")
    run.add_argument("--baseline-seconds", type=float, default=600.0)
    run.add_argument("--max-observe-seconds", type=float, default=1800.0)
    run.add_argument("--hold-seconds", type=float, default=60.0)
    run.add_argument("--recovery-seconds", type=float, default=300.0)
    run.add_argument("--poll-seconds", type=float, default=30.0)
    run.add_argument("--out", type=Path, default=Path("regression-timeline.json"))

    rollback = sub.add_parser("rollback", help="roll the Deployment back and wait; safe to run any time")
    rollback.add_argument("--namespace", default="sre-app")
    rollback.add_argument("--deployment", default="sre-app")
    return parser


def _predict(args: argparse.Namespace) -> int:
    minutes = burn.predict_detection_minutes(
        baseline_minutes=args.baseline_minutes,
        baseline_error_rate=args.baseline_error_rate,
        injected_error_rate=args.inject,
        slo=args.slo,
        burn_threshold=args.burn_threshold,
        window_minutes=args.window_minutes,
    )
    threshold_rate = burn.error_rate_at_threshold(args.burn_threshold, args.slo)
    print(f"alert fires when the {args.window_minutes:.0f}-minute error rate exceeds {threshold_rate:.1%}")
    if minutes is None:
        print(f"an injected error rate of {args.inject:.1%} never crosses it")
    else:
        print(
            f"with {args.baseline_minutes:.0f} min of baseline at {args.baseline_error_rate:.1%}, "
            f"expect the crossing about {minutes:.1f} min after injection, plus metric ingestion delay"
        )
    return 0


def _run(args: argparse.Namespace) -> int:
    config = Config(
        slo=args.slo,
        burn_threshold=args.burn_threshold,
        window_minutes=args.window_minutes,
        injected_error_rate=args.inject,
        baseline_seconds=args.baseline_seconds,
        max_observe_seconds=args.max_observe_seconds,
        hold_seconds=args.hold_seconds,
        recovery_seconds=args.recovery_seconds,
        poll_seconds=args.poll_seconds,
    )
    burn_source = None
    if args.project and args.slo_name:
        burn_source = BurnRateClient(
            args.project, args.slo_name, lookback=f"{args.window_minutes:.0f}m"
        )
    else:
        print("no --project/--slo-name: recording client-side error rate only", file=sys.stderr)

    experiment = Experiment(
        Kube(args.namespace, args.deployment),
        _Load(LoadGenerator(args.url, args.rps)),
        burn_source,
        config,
    )
    try:
        experiment.run()
    finally:
        # Write whatever was recorded on every exit path, including a crash.
        # The Bash version lost its request counters when it was killed.
        if experiment.timeline is not None:
            args.out.write_text(experiment.timeline.to_json() + "\n", encoding="utf-8")
            print(f"outcome: {experiment.timeline.outcome}")
            print(f"timeline written to {args.out}")
    return 0


def _rollback(args: argparse.Namespace) -> int:
    kube = Kube(args.namespace, args.deployment)
    kube.rollout_undo()
    kube.rollout_status()
    print(f"rolled back to revision {kube.revision()}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    handlers = {"predict": _predict, "run": _run, "rollback": _rollback}
    return handlers[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
