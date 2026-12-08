# SPDX-License-Identifier: Apache-2.0
"""Pytest checks for the path redaction of raw `klt sim` reports (issue #23):
`harness.report.bundle_report` rewrites the generating worker's absolute
paths before gzipping and hashing, so a committed bundle names no home
directory or checkout layout, the digest a record cites is reproducible
across checkouts, and both bench drivers still re-derive their verdicts from
a redacted report. Nothing here launches a simulator; the committed-record
cases read bundles already on the branch and skip without one.
"""

from __future__ import annotations

import gzip
import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SIM_DIR = ROOT / "sim"
sys.path.insert(0, str(SIM_DIR))

from harness import report as report_mod  # noqa: E402

CHECKOUT = Path("/home/ubuntu/GitHub/gf180-rf-char/.loom/worktrees/issue-9")
UNIT_DIR = "sim/benches/rf_t/runs/rf_t_measurability_v1/nominal/cbcm_nfet_10v0_asym"
GZIP_WRITERS = re.compile(r"gzip\.(?:compress|GzipFile|open)\(")


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod  # dataclasses resolve annotations through sys.modules
    spec.loader.exec_module(mod)
    return mod


def _report(checkout: Path = CHECKOUT, binary: str = "/home/ubuntu/.local/bin/ngspice") -> dict:
    """A report in the shape `klt sim` writes: per-unit artifacts and the
    simulator binary by absolute path, the netlist already repo-relative."""

    def artifacts(unit: str) -> dict:
        return {
            "log": f"{checkout}/{UNIT_DIR}/{unit}/ngspice.log",
            "raw": None,
            "deck": f"{checkout}/{UNIT_DIR}/{unit}/corner.cir",
        }

    return {
        "schema_version": 4,
        "netlist": {"path": "sim/benches/rf_t/nominal/netlists/cbcm_nfet_10v0_asym.spice", "scope": "repo"},
        "status": "pass",
        "environment": {"engine": "ngspice", "engine_version": "47", "ngspice_binary": binary},
        "corners": [
            {
                "corner_id": "typical_27C",
                "status": "pass",
                "process": "typical",
                "temperature_c": 27,
                "params": {"wf": 1e-06, "l": 1.5e-07, "m": 1},
                "measurements": [{"name": "c_bar", "value": 1.234e-16}],
                "diagnostics": [],
                "artifacts": artifacts("typical_27C"),
            },
            {
                "corner_id": "ff_-40C",
                "status": "error",
                "process": "ff",
                "temperature_c": -40,
                "params": {"wf": 1e-06, "l": 1.5e-07, "m": 1},
                "measurements": [],
                "diagnostics": [{"code": "ngspice_error", "message": "no such vector"}],
                "artifacts": artifacts("ff_-40C"),
            },
        ],
    }


def _raw(report: dict) -> bytes:
    return (json.dumps(report, indent=2) + "\n").encode()


def _redacted(report: dict) -> dict:
    """`report` as the helper rewrites it: only the path strings differ."""
    out = json.loads(json.dumps(report))
    out["environment"]["ngspice_binary"] = "ngspice"
    for corner in out["corners"]:
        for kind, leaf in (("log", "ngspice.log"), ("deck", "corner.cir")):
            corner["artifacts"][kind] = f"{UNIT_DIR}/{corner['corner_id']}/{leaf}"
    return out


def _checkout_of(report: dict) -> Path | None:
    """The checkout a committed report was produced in: the prefix its first
    absolute artifact path carries in front of the tree, None once the
    report is already tree-relative."""
    for corner in report.get("corners", []):
        log = (corner.get("artifacts") or {}).get("log")
        if isinstance(log, str) and log.startswith("/") and "/sim/benches/" in log:
            return Path(log[: log.index("/sim/benches/")])
    return None


def test_bundled_report_carries_no_worker_path(tmp_path: Path) -> None:
    report = _report()
    digest = report_mod.bundle_report(tmp_path, "cbcm_nfet_10v0_asym", _raw(report), CHECKOUT)
    archived = (tmp_path / "cbcm_nfet_10v0_asym.report.json.gz").read_bytes()
    out = gzip.decompress(archived)
    assert b"/home/" not in out
    assert b"GitHub/gf180-rf-char" not in out and b".loom/worktrees" not in out
    assert json.loads(out) == _redacted(report)
    assert digest == hashlib.sha256(out).hexdigest()


def test_bundled_report_is_deterministic_across_checkouts(tmp_path: Path) -> None:
    here = report_mod.bundle_report(tmp_path / "a", "r", _raw(_report()), CHECKOUT)
    again = report_mod.bundle_report(tmp_path / "b", "r", _raw(_report()), CHECKOUT)
    assert again == here
    assert (tmp_path / "a" / "r.report.json.gz").read_bytes() == (tmp_path / "b" / "r.report.json.gz").read_bytes()

    other_checkout = Path("/home/alice/work/gf180-rf-char")
    other = _report(other_checkout, binary="/opt/tools/bin/ngspice")
    there = report_mod.bundle_report(tmp_path / "c", "r", _raw(other), other_checkout)
    assert there == here
    assert (tmp_path / "c" / "r.report.json.gz").read_bytes() == (tmp_path / "a" / "r.report.json.gz").read_bytes()


def test_path_outside_the_checkout_keeps_only_its_name(tmp_path: Path) -> None:
    report = _report()
    report["environment"]["models_lib"] = {
        "path": "/home/ubuntu/.ciel/pdks/gf180mcuD/libs.tech/ngspice/sm141064.ngspice"
    }
    out = json.loads(report_mod.redact_report(_raw(report), CHECKOUT))
    assert out["environment"]["ngspice_binary"] == "ngspice"
    assert out["environment"]["models_lib"]["path"] == "sm141064.ngspice"


def test_redaction_refuses_an_embedded_worker_path(tmp_path: Path) -> None:
    report = _report()
    report["corners"][1]["diagnostics"][0]["message"] = f"see {CHECKOUT}/{UNIT_DIR}/ff_-40C/ngspice.log"
    with pytest.raises(report_mod.ReportPathLeak, match=r"/corners\[1\]/diagnostics\[\d+\]/message"):
        report_mod.bundle_report(tmp_path, "r", _raw(report), CHECKOUT)
    assert not (tmp_path / "r.report.json.gz").exists()


def test_rf_lc_summary_verdicts_survive_redaction() -> None:
    run = _load("rf_lc_run_redaction", SIM_DIR / "benches" / "rf_lc" / "run.py")
    records = sorted((SIM_DIR / "benches" / "rf_lc" / "records").glob("*.report.json.gz"))
    if not records:
        pytest.skip("no committed rf_lc raw report on this branch")
    for gz in records:
        raw = gzip.decompress(gz.read_bytes())
        name = gz.name[: -len(".report.json.gz")].split("-")[-1]
        original = json.loads(raw)
        redacted = report_mod.redact_report(raw, _checkout_of(original) or Path("/no-such-checkout"))
        assert b"/home/" not in redacted, gz.name
        expected = run._verdict(name, run.ANALYSERS[name](original))[0]
        actual = run._verdict(name, run.ANALYSERS[name](json.loads(redacted)))[0]
        assert actual == expected, gz.name


def test_rf_t_rows_survive_redaction() -> None:
    sys.path.insert(0, str(SIM_DIR / "benches" / "rf_t"))
    import bench  # noqa: E402

    run = _load("rf_t_run_redaction", SIM_DIR / "benches" / "rf_t" / "run.py")
    bundles = sorted((SIM_DIR / "benches" / "rf_t" / "evidence" / "corners").glob("*/reports/*.report.json.gz"))
    if not bundles:
        pytest.skip("no committed rf_t raw report on this branch")
    checked = 0
    plans = {**bench.nominal_plans(), **bench.plans()}
    for gz in bundles:
        raw = gzip.decompress(gz.read_bytes())
        original = json.loads(raw)
        redacted_bytes = report_mod.redact_report(raw, _checkout_of(original) or Path("/no-such-checkout"))
        assert b"/home/" not in redacted_bytes, gz.name
        redacted = json.loads(redacted_bytes)
        stripped = json.loads(json.dumps(original))
        stripped["environment"]["ngspice_binary"] = redacted["environment"]["ngspice_binary"]
        for corner, red in zip(stripped["corners"], redacted["corners"], strict=True):
            corner["artifacts"] = red["artifacts"]
        assert stripped == redacted, gz.name
        plan = plans.get(gz.name[: -len(".report.json.gz")])
        if plan is None:
            continue
        bench_name, model, _, mc_on = plan
        rows = run._mc_rows if mc_on else run._rows
        assert rows(redacted, bench_name, model, gz.name) == rows(original, bench_name, model, gz.name), gz.name
        checked += 1
    assert checked


def test_only_the_harness_gzips_raw_reports() -> None:
    writers = {
        path.relative_to(ROOT).as_posix()
        for path in SIM_DIR.rglob("*.py")
        if "runs" not in path.relative_to(SIM_DIR).parts and GZIP_WRITERS.search(path.read_text())
    }
    assert writers == {"sim/harness/report.py"}
