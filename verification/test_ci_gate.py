# SPDX-License-Identifier: Apache-2.0
"""The CI gate's own contract (issue #47): with ``PYTEST_FAIL_ON_SKIP=1`` a test that
skips fails the run, so a runner missing ``klt``, the PDK or a simulator reports red
instead of green with a skip. Runs the repository's root ``conftest.py`` in a child
pytest, on tests written to skip."""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

pytest_plugins = ["pytester"]

SKIPPING_TESTS = """\
import pytest


@pytest.mark.skipif(True, reason="klt binary not on PATH")
def test_skipped_at_setup() -> None:
    pass


def test_skipped_in_the_call() -> None:
    pytest.skip("GF180MCU-D not installed")


@pytest.mark.xfail(reason="an expected failure is not a missing tool")
def test_xfail() -> None:
    assert False


def test_passes() -> None:
    pass
"""


def _run(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, *, fail_on_skip: bool
) -> pytest.RunResult:
    pytester.makeconftest((ROOT / "conftest.py").read_text(encoding="utf-8"))
    pytester.makepyfile(SKIPPING_TESTS)
    if fail_on_skip:
        monkeypatch.setenv("PYTEST_FAIL_ON_SKIP", "1")
    else:
        monkeypatch.delenv("PYTEST_FAIL_ON_SKIP", raising=False)
    return pytester.runpytest_subprocess("-q", "-rxs")


def test_a_skip_fails_the_run_when_fail_on_skip_is_set(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = _run(pytester, monkeypatch, fail_on_skip=True)
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    result.assert_outcomes(passed=1, xfailed=1, failed=1, errors=1, skipped=0)
    result.stdout.fnmatch_lines(
        ["*skipped where every test must run*klt binary not on PATH*"]
    )
    result.stdout.fnmatch_lines(
        ["*skipped where every test must run*GF180MCU-D not installed*"]
    )


def test_a_skip_stays_a_skip_by_default(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = _run(pytester, monkeypatch, fail_on_skip=False)
    result.assert_outcomes(passed=1, xfailed=1, failed=0, skipped=2)
