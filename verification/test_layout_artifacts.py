# SPDX-License-Identifier: Apache-2.0
"""Exercise layout publication with disposable bytes. Hosted checks never need the store."""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from layout import artifacts as a
from layout.toolchain_pin import klt_python, run_klt

REV = "a" * 40
PINS = {"klt": "1" * 40, "klayout": "0.30.14", "gf180mcuD": "open_pdks " + "2" * 40}


def read(path):
    return json.loads(path.read_text())


def write(path, data):
    path.write_text(json.dumps(data))


@pytest.mark.parametrize("target", a.BUILDS)
def test_git_baseline(target):
    """The original records and compressed hashes still describe those exact Git files."""
    directory = ROOT / a.BUILDS[target]
    manifest = read(directory / "manifest.json")
    report = read(directory / a.report_name(target))
    with pytest.raises(ValueError, match="scratch"):
        a.require_scratch(directory)
    if target == "rf_t":
        for bank, sha in report["deterministic_gds_sha256"].items():
            path = directory / f"{bank}.gds.gz"
            assert a.digest(path) == report["committed_archives_sha256"][path.name]
            assert hashlib.sha256(gzip.decompress(path.read_bytes())).hexdigest() == sha
            assert sha == read(directory / f"{bank}.json")["gds_sha256"]
        assert manifest["families"] == report["families"]
        assert {f["family"]: f["gds_sha256"] for f in manifest["families"]} == report[
            "deterministic_gds_sha256"
        ]
    else:
        sha = a.digest(directory / "rf_char_block.gds")
        assert sha == manifest["gds_sha256"] == report["deterministic_gds_sha256"]
        assert sha == read(directory / "verification_report_strict_lvs.json")["deterministic_gds_sha256"]


def test_committed_layout_revisions(tmp_path):
    """Check every revision. Rebuild the selected macros and reuse test_rf_t's bank build."""
    for target in a.BUILDS:
        directory = a.current(target)
        if not directory.is_relative_to(a.RECORDS):
            continue
        assert directory.is_dir()
        for record in directory.parent.iterdir():
            if record.name != "current":
                assert record == a.record_dir(target, record.name)
                stored = a.validate(record, target, record.name)
                for url in a.asset_links(target, record.name, stored).values():
                    assert f"]({url})" in (ROOT / "README.md").read_text()
        if target != "rf_t":
            build = tmp_path / target
            subprocess.run(
                [
                    klt_python(),
                    str(ROOT / "layout/rf_char_mvp/generate.py"),
                    "--variant",
                    target,
                    "--out",
                    str(build),
                ],
                check=True,
            )
            a.validate(directory, target, directory.name, build)


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    """Keep the real klt manifest reader. Substitute only the external services."""
    from klayout_tools.artifact_objects import add_entries, load_manifest, select_entry

    monkeypatch.setattr(a, "ROOT", tmp_path)
    monkeypatch.setattr(a, "RECORDS", tmp_path / "records")
    monkeypatch.setattr(a, "SCRATCH", tmp_path / "scratch")
    a.SCRATCH.mkdir()
    (tmp_path / "README.md").write_text("# Fixture\n")
    state = SimpleNamespace(objects={}, releases={}, gets=[], error=None)

    def klt(args):
        def arg(flag):
            return args[args.index(flag) + 1]

        assert args[0] == "artifact" and "--local" not in args
        if args[1] == "put":
            path = Path(args[2])
            item = a.measure(path)
            sha = item["sha256"]
            state.objects[sha] = path.read_bytes()
            add_entries(
                arg("--manifest"),
                [
                    {
                        **item,
                        "name": arg("--name"),
                        "media_type": arg("--media-type"),
                        "kind": "evidence",
                        "uri": f"artifact:evidence/2AMLogic__gf180-rf-char/{sha[:2]}/{sha}",
                        "producer": {
                            "tool": "klt",
                            "version": "1",
                            "commit": arg("--commit"),
                            "loom.repo": arg("--repo"),
                        },
                    }
                ],
            )
        elif args[1] == "verify":
            if state.error == "broker":
                raise RuntimeError("broker refused")
            entries = [
                {key: entry[key] for key in ("name", "sha256", "size")} | {"status": "ok"}
                for entry in load_manifest(args[2])["entries"]
            ]
            if state.error in ("missing", "hash_mismatch"):
                entries[0]["status"] = state.error
            if state.error == "other_digest":
                entries[0]["sha256"] = "0" * 64
            return {
                "status": "ok",
                "manifest": args[2],
                "failed_count": 0,
                "entry_count": len(entries),
                "entries": entries,
            }
        else:
            assert args[1] == "get"
            manifest, name = args[2].split("#")
            state.gets.append(name)
            if state.error == "get":
                raise RuntimeError("get failed")
            entry = select_entry(load_manifest(manifest), name, manifest)
            data = state.objects[entry["sha256"]]
            Path(arg("-o")).write_bytes(b"wrong" if state.error == "bad_get" else data)

    def gh(args, **kwargs):
        assert args[:2] == ["gh", "release"]
        if args[2] == "view":
            return subprocess.CompletedProcess(args, 1)
        assert args[2] == "create"
        notes = args[args.index("--notes") + 1]
        for path in map(Path, args[args.index("--notes") + 2 :]):
            assert path.suffix == ".gds" and a.digest(path) in notes
            state.releases[f"https://github.com/{a.REPO}/releases/download/{args[3]}/{path.name}"] = (
                path.read_bytes()
            )

    def download(url, timeout):
        return io.BytesIO(b"wrong" if state.error == "bad_asset" else state.releases[url])

    monkeypatch.setattr(a, "run_klt", klt)
    monkeypatch.setattr(a, "subprocess", SimpleNamespace(run=gh))
    monkeypatch.setattr(a, "urlopen", download)
    return state


def build_fixture(target, *, byte=b"x", gds_size=5_000_001):
    build = a.SCRATCH / target
    build.mkdir(exist_ok=True)
    if target == "rf_t":
        sizes = {"rf_t_3v": 5_000_000, "rf_t_6v": 5_000_001, "rf_t_10v": 5_000_002}
        for bank, size in sizes.items():
            (build / f"{bank}.gds").write_bytes(byte * size)
        nvt = ROOT / "layout/rf_t/build/rf_t_nvt.gds.gz"
        (build / "rf_t_nvt.gds").write_bytes(gzip.decompress(nvt.read_bytes()))
        hashes = {p.stem: a.digest(p) for p in build.glob("*.gds")}
        for bank, sha in hashes.items():
            write(build / f"{bank}.json", {"gds_sha256": sha})
            (build / f"{bank}.spice").touch()
        manifest = {"families": [{"family": bank, "gds_sha256": sha} for bank, sha in hashes.items()]}
        report = {
            **manifest,
            "deterministic_gds_sha256": hashes,
            "cells": {"cells_checked": 4, "clean": 4},
            "committed_archives_sha256": a.archive_banks(build, hashes),
        }
    else:
        gds, lef = (build / Path(name).name for name in a.names(target))
        gds.write_bytes(byte * gds_size)
        lef.write_bytes(b"L" * (5_000_001 if target == "slot_b" else 5_000_000))
        for ext in (".v", ".pnl.v", ".lib", ".spice", ".socket.json"):
            gds.with_suffix(ext).touch()
        manifest = {"variant": target, "gds_sha256": a.digest(gds), "lef_sha256": a.digest(lef)}
        report = {
            "variant": target,
            "deterministic_gds_sha256": a.digest(gds),
            "lef_sha256": a.digest(lef),
            "drc": {"top": {"status": "clean"}},
            "lvs": {"status": "match"},
        }
    report["native_open_pdks_klayout_drc"] = {"status": "clean"}
    write(build / "manifest.json", manifest)
    write(build / a.report_name(target), report)
    return build


def test_raw_cutoff_and_nvt(sandbox):
    build = build_fixture("rf_t")
    raw = (build / "rf_t_6v.gds").read_bytes()
    assert len(gzip.compress(raw)) < 5_000_000
    assert {p.name for p in build.glob("*.gz")} == {"rf_t_3v.gds.gz", "rf_t_nvt.gds.gz"}
    a.record("rf_t", REV, build, PINS)
    directory = a.current("rf_t")
    stored = a.validate(directory, "rf_t", REV, build)
    assert set(stored) == {"layout/rf_t/build/rf_t_6v.gds", "layout/rf_t/build/rf_t_10v.gds"}
    assert raw in sandbox.objects.values()
    assert len(sandbox.releases) == 2
    assert (directory / "rf_t_3v.gds.gz").exists()
    archive = directory / "rf_t_nvt.gds.gz"
    assert gzip.decompress(archive.read_bytes()) == (build / "rf_t_nvt.gds").read_bytes()
    archive.write_bytes(gzip.compress(gzip.decompress(archive.read_bytes()), mtime=123))
    with pytest.raises(ValueError, match="archive hashes"):
        a.validate(directory, "rf_t", REV)
    archive.write_bytes(gzip.compress(b"changed"))
    with pytest.raises(ValueError, match="Git layout mismatch"):
        a.validate(directory, "rf_t", REV)


def test_slot_paths_and_append_only_revisions(sandbox):
    for target in ("slot_a", "slot_b"):
        build = build_fixture(target)
        a.record(target, REV, build, PINS)
        directory = a.current(target)
        entries = a.validate(directory, target, REV, build)
        assert set(entries) == set(a.names(target)[: 1 if target == "slot_a" else 2])
        assert (directory / "rf_char_block.lef").exists() == (target == "slot_a")
        assert all(url in (a.ROOT / "README.md").read_text() for url in sandbox.releases)
        with pytest.raises(FileExistsError):
            a.record(target, REV, build, PINS)
    assert len(sandbox.releases) == 2
    newer = "b" * 40
    a.record("slot_b", newer, build_fixture("slot_b", gds_size=5_000_000), PINS)
    assert (a.current("slot_b") / "rf_char_block.gds").stat().st_size == 5_000_000
    assert len(a.validate(directory, "slot_b", REV)) == 2
    assert len(a.validate(a.current("slot_b"), "slot_b", newer)) == 1
    a.replay("slot_b", REV, build_fixture("slot_b"))
    assert set(sandbox.gets) == set(a.names("slot_b"))
    with pytest.raises(ValueError, match="revision"):
        a.validate(directory, "slot_b", newer)


@pytest.mark.parametrize("target", ["slot_a", "rf_t"])
def test_rebuilt_manifest_must_agree_even_without_verification_report(sandbox, target):
    build = build_fixture(target)
    a.record(target, REV, build, PINS)
    (build / a.report_name(target)).unlink()
    a.validate(a.current(target), target, REV, build)
    path = build / "manifest.json"
    data = read(path)
    if target == "rf_t":
        data["families"][0]["gds_sha256"] = "0" * 64
    else:
        data["lef_sha256"] = "0" * 64
    write(path, data)
    with pytest.raises(ValueError, match="disagree"):
        a.validate(a.current(target), target, REV, build)


@pytest.mark.parametrize("fault", ["changed_byte", "path", "revision", "missing", "report", "schema"])
def test_offline_fails_closed_with_old_git_file(sandbox, monkeypatch, fault):
    build = build_fixture("slot_a")
    a.record("slot_a", REV, build, PINS)
    directory = a.current("slot_a")
    stale = a.ROOT / a.names("slot_a")[0]
    stale.parent.mkdir(parents=True)
    stale.write_bytes(b"old Git bytes")
    monkeypatch.setattr(a, "run_klt", lambda *_: pytest.fail("offline check called klt"))
    a.validate(directory, "slot_a", REV, build)
    manifest = read(directory / "artifacts.json")
    entry = manifest["entries"][0]
    if fault == "changed_byte":
        with (build / stale.name).open("r+b") as fh:
            fh.write(b"!")
    elif fault == "path":
        entry["name"] = a.names("slot_b")[0]
    elif fault == "revision":
        entry["producer"]["commit"] = "b" * 40
    elif fault == "missing":
        manifest["entries"].clear()
    elif fault == "report":
        path = directory / a.report_name("slot_a")
        write(path, read(path) | {"deterministic_gds_sha256": "0" * 64})
    else:
        manifest["schema_version"] = 99
    write(directory / "artifacts.json", manifest)
    from klayout_tools.artifact_verify import ArtifactError

    with pytest.raises((ValueError, ArtifactError)):
        a.validate(directory, "slot_a", REV, build)


@pytest.mark.parametrize("fault", ["missing", "hash_mismatch", "other_digest", "broker", "bad_asset"])
def test_no_record_without_custody_and_public_digest(sandbox, fault):
    sandbox.error = fault
    with pytest.raises((ValueError, RuntimeError)):
        a.record("slot_a", REV, build_fixture("slot_a"), PINS)
    assert not a.RECORDS.exists()
    assert (a.ROOT / "README.md").read_text() == "# Fixture\n"
    assert bool(sandbox.releases) == (fault == "bad_asset")


def test_successful_local_summary_is_not_custody(sandbox, monkeypatch):
    a.record("slot_a", REV, build_fixture("slot_a"), PINS)
    directory = a.current("slot_a")
    path = directory / "artifacts.json"
    data = read(path)
    summary = a.measure(directory / "summary.json")
    data["entries"].append(
        {
            **data["entries"][0],
            **summary,
            "name": "summary.json",
            "uri": f"artifact:evidence/test/{summary['sha256']}",
        }
    )
    write(path, data)
    local = run_klt(["artifact", "verify", str(path), "--local", "--root", str(directory)])
    assert local["status"] == "ok" and [e["status"] for e in local["entries"]] == ["absent", "ok"]
    monkeypatch.setattr(a, "run_klt", lambda *_: local)
    with pytest.raises(ValueError, match="broker"):
        a.custody(directory, read(directory / "summary.json")["outputs"])


@pytest.mark.parametrize("target", ["slot_b", "rf_t"])
def test_replay_fetches_before_use_and_never_falls_back(sandbox, target):
    build = build_fixture(target)
    a.record(target, REV, build, PINS)
    stored = a.validate(a.current(target), target, REV)
    for name in stored:
        old = a.ROOT / name
        old.parent.mkdir(parents=True, exist_ok=True)
        old.write_bytes(b"old")
    a.replay(target, REV, build)
    assert set(sandbox.gets) == set(stored)
    for fault in ("get", "bad_get"):
        sandbox.error = fault
        with pytest.raises((RuntimeError, ValueError)):
            a.replay(target, REV, build)
        assert old.read_bytes() == b"old"
