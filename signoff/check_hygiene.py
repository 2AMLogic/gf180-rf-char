# SPDX-License-Identifier: Apache-2.0
"""Audit the pytest jobs from the repository root without reading signoff results."""

import re
from pathlib import Path

import yaml

# Settings that neither change what the test step runs nor hide its failure.
# Anything else (env, shell, if, continue-on-error, ...) fails until reviewed here.
WORKFLOW_KEYS = {"name", "on", "permissions", "concurrency", "defaults", "jobs"}
JOB_KEYS = {"name", "runs-on", "timeout-minutes", "env", "steps"}
STEP_KEYS = {"name", "run"}
SETUP_ACTIONS = ["actions/checkout", "./.github/actions/pytest-toolchain"]


def check_workflow(name: str, event: str, command: str) -> None:
    path = Path(f".github/workflows/pytest-{name}.yml")

    def require(condition: bool, message: str) -> None:
        if not condition:
            raise SystemExit(f"{path} {message}")

    # Keep Actions keys and environment values such as 'on' and '1' as strings.
    workflow = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    triggers = workflow["on"]
    if isinstance(triggers, str):
        triggers = [triggers]
    require(event in triggers, f"must run on {event}")
    if event == "pull_request" and isinstance(triggers, dict):
        require(not triggers[event], "must run on every pull request")

    job = workflow["jobs"]["pytest"]
    *setup, test = job["steps"]
    for scope, allowed in ((workflow, WORKFLOW_KEYS), (job, JOB_KEYS), (test, STEP_KEYS)):
        extra = sorted(scope.keys() - allowed)
        require(not extra, f"has unsupported settings: {', '.join(extra)}")
    shell = {"run": {"shell": "bash"}}
    require(workflow.get("defaults", shell) == shell, "must use the plain bash shell")
    require(
        job.get("env") == {"PYTEST_FAIL_ON_SKIP": "1"},
        "must set PYTEST_FAIL_ON_SKIP=1 and no other job environment",
    )
    # An inline setup step could export pytest options through GITHUB_ENV.
    require(
        [step.get("uses", "").split("@")[0] for step in setup] == SETUP_ACTIONS,
        "must only check out and install the toolchain before testing",
    )
    # Accept timing output, but no extra filters or shell commands.
    run = test.get("run", "").strip()
    require(
        re.fullmatch(re.escape(command) + r"(?: --durations=\d+)?", run) is not None,
        f"must end by running {command}",
    )


if __name__ == "__main__":
    check_workflow("pr", "pull_request", 'python -m pytest -q -m "not slow"')
    check_workflow("nightly", "schedule", "python -m pytest -q")
