# SPDX-License-Identifier: Apache-2.0
"""The CI toolchain's KLayout package contract (issue #58): the pinned Ubuntu package
is checked against its SHA-256 before ``apt-get install`` on both paths, a saved copy
installs with no download, and a copy that fails the pin never reaches ``apt-get``.

The composite action's own package steps run in a harness that stands in for the
runner: ``actions/cache`` is an in-memory store, ``curl`` and ``sudo`` are recording
shims, and the digest the action pins is swapped for the stand-in package's, so
neither the real package nor root is needed. ``yaml`` is a ``klayout-tools``
dependency, and the toolchain installs it beside pytest.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
ACTION = ROOT / ".github" / "actions" / "pytest-toolchain" / "action.yml"
PACKAGE = "klayout.deb"
EXPRESSION = re.compile(r"\$\{\{\s*(.+?)\s*\}\}")
OUTPUT = re.compile(r"steps\.([\w-]+)\.outputs\.([\w-]+)")
CONDITION = re.compile(r"steps\.([\w-]+)\.outputs\.([\w-]+) (!=|==) '([^']*)'")
DIGEST = re.compile(r"\b[0-9a-f]{64}\b")
CURL = """\
#!/bin/sh
echo "curl $*" >> "$HARNESS_LOG"
if [ -z "$HARNESS_SERVED_PACKAGE" ]; then
  echo "curl: (28) Failed to connect to www.klayout.org" >&2
  exit 28
fi
while [ $# -gt 0 ]; do
  [ "$1" = -o ] && cp "$HARNESS_SERVED_PACKAGE" "$2"
  shift
done
"""
SUDO = """\
#!/bin/sh
echo "sudo $*" >> "$HARNESS_LOG"
"""


def _package_steps() -> list[dict]:
    """The action's steps from the package's cache restore through its install."""
    steps = yaml.safe_load(ACTION.read_text(encoding="utf-8"))["runs"]["steps"]
    install = next(i for i, step in enumerate(steps) if f"./{PACKAGE}" in step.get("run", ""))
    restores = [
        i
        for i, step in enumerate(steps[:install])
        if PACKAGE in str(step.get("with", {}).get("path", ""))
    ]
    assert restores, "no step restores a saved copy of the package before it is installed"
    return steps[restores[0] : install + 1]


def _pin() -> str:
    """The one SHA-256 the package steps pin: the download, the install, the cache key."""
    texts = [f"{step.get('run', '')} {step.get('with', '')}" for step in _package_steps()]
    pins = set(DIGEST.findall("\n".join(texts)))
    assert len(pins) == 1, f"the package steps pin {len(pins)} digests, expected one"
    return pins.pop()


class _Job:
    """One run of the package steps as the runner executes them: ``if:`` and ``${{ }}``
    see ``runner.temp`` and the outputs of earlier steps, and a failing step stops the
    run."""

    def __init__(
        self,
        home: Path,
        store: dict[str, bytes],
        *,
        pinned: Path,
        served: Path | None,
    ) -> None:
        self.temp = home / "temp"
        shims = home / "bin"
        calls = home / "calls.log"
        for directory in (self.temp, shims):
            directory.mkdir(parents=True)
        calls.write_text("")
        for name, shim in (("curl", CURL), ("sudo", SUDO)):
            (shims / name).write_text(shim)
            (shims / name).chmod(0o755)
        self.store = store
        self.pin = _pin()
        self.digest = hashlib.sha256(pinned.read_bytes()).hexdigest()
        self.outputs: dict[str, dict[str, str]] = {}
        self.calls: list[str] = []
        self.output = ""
        self.env = {
            **os.environ,
            "PATH": f"{shims}:{os.environ['PATH']}",
            "HARNESS_LOG": str(calls),
            "HARNESS_SERVED_PACKAGE": "" if served is None else str(served),
        }

    def render(self, text: str) -> str:
        def value(match: re.Match[str]) -> str:
            if match[1] == "runner.temp":
                return str(self.temp)
            output = OUTPUT.fullmatch(match[1])
            assert output, f"the harness cannot evaluate {match[0]}"
            return self.outputs.get(output[1], {}).get(output[2], "")

        return EXPRESSION.sub(value, text).replace(self.pin, self.digest)

    def _condition(self, condition: str) -> bool:
        match = CONDITION.fullmatch(condition.strip())
        assert match, f"the harness cannot evaluate if: {condition}"
        value = self.outputs.get(match[1], {}).get(match[2], "")
        return (value == match[4]) if match[3] == "==" else (value != match[4])

    def _cache(self, step: dict) -> None:
        action = step["uses"].split("@")[0]
        assert action in ("actions/cache/restore", "actions/cache/save"), action
        inputs = {key: self.render(str(value)) for key, value in step["with"].items()}
        path, key = Path(inputs["path"]), inputs["key"]
        if action.endswith("restore"):
            self.outputs[step["id"]] = {"cache-primary-key": key}
            if key in self.store:
                path.write_bytes(self.store[key])
                # the action leaves cache-hit unset on a miss
                self.outputs[step["id"]]["cache-hit"] = "true"
        elif path.is_file():
            self.store.setdefault(key, path.read_bytes())

    def _shell(self, step: dict) -> int:
        result = subprocess.run(
            ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", self.render(step["run"])],
            cwd=self.render(step["working-directory"]),
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.output = result.stdout + result.stderr
        return result.returncode

    def run(self) -> int:
        """The run's exit status: 0, or that of the first failing step."""
        status = 0
        for step in _package_steps():
            if "if" in step and not self._condition(step["if"]):
                continue
            if "uses" in step:
                self._cache(step)
                continue
            assert step.get("shell") == "bash", step
            status = self._shell(step)
            if status:
                break
        self.calls = Path(self.env["HARNESS_LOG"]).read_text().splitlines()
        return status


def _downloads(job: _Job) -> list[str]:
    return [call for call in job.calls if call.startswith("curl")]


def _installs(job: _Job) -> list[str]:
    return [call for call in job.calls if call.startswith("sudo apt-get install")]


@pytest.fixture
def package(tmp_path: Path) -> Path:
    """The stand-in for the pinned package: its digest takes the pin's place."""
    path = tmp_path / "pinned.deb"
    path.write_bytes(b"the pinned KLayout package, standing in for the real one")
    return path


def test_an_empty_cache_downloads_verifies_then_installs(tmp_path: Path, package: Path) -> None:
    store: dict[str, bytes] = {}
    job = _Job(tmp_path / "job", store, pinned=package, served=package)

    assert job.run() == 0, job.output

    (download,) = _downloads(job)
    assert "https://www.klayout.org/downloads/" in download
    assert download.endswith(f"-o {PACKAGE}")
    (install,) = _installs(job)
    assert f"./{PACKAGE}" in install
    assert job.calls.index(download) < job.calls.index(install)
    assert list(store.values()) == [package.read_bytes()], "saved for the next run"


def test_a_saved_copy_installs_with_the_download_disabled(tmp_path: Path, package: Path) -> None:
    store: dict[str, bytes] = {}
    first = _Job(tmp_path / "first", store, pinned=package, served=package)
    assert first.run() == 0, first.output

    again = _Job(tmp_path / "again", store, pinned=package, served=None)

    assert again.run() == 0, again.output

    assert _downloads(again) == [], "the saved copy installs without the upstream"
    assert len(_installs(again)) == 1
    restored = hashlib.sha256((again.temp / PACKAGE).read_bytes()).hexdigest()
    assert restored == again.digest, "the copy that was installed is the saved one"


def test_a_corrupted_copy_never_reaches_apt_get_install(tmp_path: Path, package: Path) -> None:
    store: dict[str, bytes] = {}
    job = _Job(tmp_path / "job", store, pinned=package, served=None)
    (restore,) = [s for s in _package_steps() if "restore" in s.get("uses", "")]
    store[job.render(restore["with"]["key"])] = b"a damaged copy of the package"

    assert job.run() != 0, "a saved copy that fails the pin must fail the install step"
    assert "did NOT match" in job.output
    assert not any(call.startswith("sudo") for call in job.calls), job.calls


@pytest.mark.parametrize(
    "upstream", [None, b"a replaced build under the same URL"], ids=["unreachable", "replaced"]
)
def test_an_unverified_download_is_neither_installed_nor_saved(
    tmp_path: Path, package: Path, upstream: bytes | None
) -> None:
    served = None
    if upstream is not None:
        served = tmp_path / "replaced.deb"
        served.write_bytes(upstream)
    store: dict[str, bytes] = {}
    job = _Job(tmp_path / "job", store, pinned=package, served=served)

    assert job.run() != 0
    assert not any(call.startswith("sudo") for call in job.calls), job.calls
    assert store == {}, "only a package that passed the pin is saved"
