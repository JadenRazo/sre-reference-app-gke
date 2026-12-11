"""The few kubectl operations the experiment needs.

kubectl is called as a subprocess on purpose: the commands in the timeline are
the same ones the runbook tells an on-call engineer to type, and the harness
needs no Kubernetes client library.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable, Sequence

Runner = Callable[[Sequence[str]], str]
"""Runs a command and returns its stdout. Raises CommandError on a non-zero exit."""


class CommandError(RuntimeError):
    def __init__(self, command: Sequence[str], returncode: int, stderr: str) -> None:
        super().__init__(f"{' '.join(command)} exited {returncode}: {stderr.strip()}")
        self.command = list(command)
        self.returncode = returncode
        self.stderr = stderr


def run_command(command: Sequence[str]) -> str:
    """Default Runner."""
    result = subprocess.run(list(command), capture_output=True, text=True, check=False)  # noqa: S603
    if result.returncode != 0:
        raise CommandError(command, result.returncode, result.stderr)
    return result.stdout


class Kube:
    """One Deployment in one namespace."""

    def __init__(self, namespace: str, deployment: str, *, runner: Runner = run_command) -> None:
        self.namespace = namespace
        self.deployment = deployment
        self._run = runner

    def _kubectl(self, *args: str) -> str:
        return self._run(["kubectl", "--namespace", self.namespace, *args])

    def _deployment_json(self) -> dict:
        return json.loads(self._kubectl("get", "deployment", self.deployment, "-o", "json"))

    def get_env(self, name: str, *, container: str | None = None) -> str | None:
        """Value of an environment variable on the Deployment's pod template."""
        containers = self._deployment_json()["spec"]["template"]["spec"]["containers"]
        for spec in containers:
            if container is not None and spec["name"] != container:
                continue
            for entry in spec.get("env", []):
                if entry["name"] == name:
                    return entry.get("value")
        return None

    def revision(self) -> str:
        """The Deployment's current rollout revision number."""
        annotations = self._deployment_json()["metadata"].get("annotations", {})
        return annotations.get("deployment.kubernetes.io/revision", "unknown")

    def set_env(self, name: str, value: str) -> None:
        """Change an environment variable. This creates a new revision and starts a rollout."""
        self._kubectl("set", "env", f"deployment/{self.deployment}", f"{name}={value}")

    def rollout_status(self, timeout_seconds: int = 300) -> None:
        """Block until the rollout finishes. Raises CommandError if it times out."""
        self._kubectl(
            "rollout", "status", f"deployment/{self.deployment}", f"--timeout={timeout_seconds}s"
        )

    def rollout_undo(self) -> None:
        """Roll back to the previous revision. Same command as the runbook."""
        self._kubectl("rollout", "undo", f"deployment/{self.deployment}")
