"""Regression experiment harness for the sre-app service on GKE.

Replaces scripts/inject-regression.sh from the AWS build. The experiment raises
the application's error rate, watches the SLO burn rate, rolls the change back,
and writes a timeline that the postmortem is filled in from.
"""

__version__ = "0.1.0"
