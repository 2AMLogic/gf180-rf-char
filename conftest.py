# SPDX-License-Identifier: Apache-2.0
"""Shared pytest configuration for the repository root.

``PYTEST_FAIL_ON_SKIP=1`` turns a skipped test into a failure. The CI jobs set it: a
runner that lacks ``klt``, the PDK or a simulator must report red, not pass with the
tool-dependent tests silently skipped. Local runs are unchanged (a skip stays a skip).
"""

from __future__ import annotations

import os

import pytest

FAIL_ON_SKIP = "PYTEST_FAIL_ON_SKIP"


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[None]):
    outcome = yield
    rep = outcome.get_result()
    if rep.outcome != "skipped" or os.environ.get(FAIL_ON_SKIP) != "1":
        return
    if hasattr(rep, "wasxfail"):
        return
    reason = rep.longrepr[2] if isinstance(rep.longrepr, tuple) else str(rep.longrepr)
    rep.outcome = "failed"
    rep.longrepr = f"skipped where every test must run ({FAIL_ON_SKIP}=1): {reason}"
