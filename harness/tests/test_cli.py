import pytest

from regress.cli import build_parser, main


def test_predict_prints_the_hypothesis(capsys):
    assert main(["predict", "--baseline-minutes", "10"]) == 0
    output = capsys.readouterr().out
    assert "exceeds 14.4%" in output
    assert "about 8.9 min after injection" in output


def test_predict_says_when_the_alert_can_never_fire(capsys):
    main(["predict", "--inject", "0.10"])
    assert "never crosses it" in capsys.readouterr().out


def test_run_requires_a_url():
    with pytest.raises(SystemExit):
        build_parser().parse_args(["run"])


def test_run_defaults_match_the_documented_experiment():
    args = build_parser().parse_args(["run", "--url", "http://203.0.113.10/"])
    assert (args.rps, args.inject, args.burn_threshold) == (5.0, 0.30, 14.4)
    assert (args.namespace, args.deployment) == ("sre-app", "sre-app")
    assert args.baseline_seconds == 600.0


def test_a_command_is_required():
    with pytest.raises(SystemExit):
        build_parser().parse_args([])
