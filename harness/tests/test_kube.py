import json

import pytest

from regress.kube import CommandError, Kube

DEPLOYMENT = {
    "metadata": {"annotations": {"deployment.kubernetes.io/revision": "7"}},
    "spec": {
        "template": {
            "spec": {
                "containers": [
                    {
                        "name": "app",
                        "env": [
                            {"name": "APP_NAME", "value": "sre-app"},
                            {"name": "ERROR_RATE", "value": "0.005"},
                        ],
                    }
                ]
            }
        }
    },
}


class RecordingRunner:
    def __init__(self, stdout=""):
        self.commands = []
        self.stdout = stdout

    def __call__(self, command):
        self.commands.append(list(command))
        return self.stdout


def test_get_env_reads_the_pod_template():
    kube = Kube("sre-app", "sre-app", runner=RecordingRunner(json.dumps(DEPLOYMENT)))
    assert kube.get_env("ERROR_RATE") == "0.005"
    assert kube.get_env("MISSING") is None


def test_revision_comes_from_the_rollout_annotation():
    kube = Kube("sre-app", "sre-app", runner=RecordingRunner(json.dumps(DEPLOYMENT)))
    assert kube.revision() == "7"


def test_set_env_targets_the_deployment_in_its_namespace():
    runner = RecordingRunner()
    Kube("prod", "web", runner=runner).set_env("ERROR_RATE", "0.3")
    assert runner.commands == [
        ["kubectl", "--namespace", "prod", "set", "env", "deployment/web", "ERROR_RATE=0.3"]
    ]


def test_rollout_status_passes_the_timeout():
    runner = RecordingRunner()
    Kube("sre-app", "sre-app", runner=runner).rollout_status(90)
    assert runner.commands[0][-1] == "--timeout=90s"


def test_rollout_undo_is_the_runbook_command():
    runner = RecordingRunner()
    Kube("sre-app", "sre-app", runner=runner).rollout_undo()
    assert runner.commands[0][3:] == ["rollout", "undo", "deployment/sre-app"]


def test_failed_command_surfaces_stderr():
    def failing(command):
        raise CommandError(command, 1, "deployment not found\n")

    with pytest.raises(CommandError, match="deployment not found"):
        Kube("sre-app", "sre-app", runner=failing).rollout_undo()
