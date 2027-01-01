# SPDX-License-Identifier: Apache-2.0
"""Audit the pytest jobs from the repository root without reading signoff results."""

import re
from pathlib import Path

import yaml


def check_workflow(name: str, event: str, command: str) -> None:
    path = Path(f".github/workflows/pytest-{name}.yml")
    # Keep Actions keys and environment values such as 'on' and '1' as strings.
    workflow = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    if event not in workflow["on"]:
        raise SystemExit(f"{path} must run on {event}")

    job = workflow["jobs"]["pytest"]
    for step in job["steps"]:
        # Accept timing output, but no extra filters or shell commands.
        run = step.get("run", "").strip()
        if not re.fullmatch(re.escape(command) + r"(?: --durations=\d+)?", run):
            continue
        for scope in (job, step):
            if "if" in scope or scope.get("continue-on-error", "false") != "false":
                raise SystemExit(f"{path} must require the pytest job and step")
        env = job.get("env", {}) | step.get("env", {})
        if env.get("PYTEST_FAIL_ON_SKIP") != "1":
            raise SystemExit(f"{path} must fail on skipped tests")
        return
    raise SystemExit(f"{path} must run {command}")


if __name__ == "__main__":
    check_workflow("pr", "pull_request", 'python -m pytest -q -m "not slow"')
    check_workflow("nightly", "schedule", "python -m pytest -q")
