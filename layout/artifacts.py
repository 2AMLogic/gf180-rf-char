# SPDX-License-Identifier: Apache-2.0
"""Record and check layout revisions. Run from the checkout with python -m layout.artifacts."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import importlib.metadata
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.request import urlopen

from layout.toolchain_pin import check_klt_capabilities, run_klt

ROOT = Path(__file__).resolve().parents[1]
SCRATCH = ROOT / "layout/.scratch"
RECORDS = ROOT / "layout/records"
REPO = "2AMLogic/gf180-rf-char"
LIMIT = 5_000_000  # bytes as generated, before any compression
BUILDS = {
    "slot_a": "layout/rf_char_mvp/build",
    "slot_b": "layout/rf_char_mvp/build_slot_b",
    "rf_t": "layout/rf_t/build",
}
MEDIA = {".gds": "application/octet-stream", ".lef": "text/plain"}


def require_scratch(path: Path) -> None:
    """Refuse recorded evidence and any link inside scratch that a write could follow to it."""
    path = path.resolve()
    for protected in (RECORDS, *(ROOT / d for d in BUILDS.values())):
        if path.is_relative_to(protected.resolve()):
            raise ValueError(f"{path} holds recorded evidence. Use a scratch directory.")
    for entry in path.rglob("*") if path.is_dir() else [path] if path.exists() else []:
        info = entry.lstat()
        if stat.S_ISLNK(info.st_mode) or (stat.S_ISREG(info.st_mode) and info.st_nlink > 1):
            raise ValueError(f"{entry} is a link. Use a scratch directory without links.")


def start_build(target: str, build: Path) -> None:
    """Call before generating into `build`. An earlier run's report does not describe the new layouts."""
    require_scratch(build)
    (build / report_name(target)).unlink(missing_ok=True)


def names(target: str) -> list[str]:
    files = (
        [f"rf_t_{bank}.gds" for bank in ("3v", "6v", "10v", "nvt")]
        if target == "rf_t"
        else ["rf_char_block.gds", "rf_char_block.lef"]
    )
    return [f"{BUILDS[target]}/{file}" for file in files]


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def measure(path: Path) -> dict:
    return {"size": path.stat().st_size, "sha256": digest(path)}


def archive_banks(build: Path, hashes: dict[str, str]) -> dict[str, str]:
    """Only Git-eligible banks get an archive, with its own (compressed) digest."""
    require_scratch(build)
    archives = {}
    for bank, sha in hashes.items():
        raw = build / f"{bank}.gds"
        if digest(raw) != sha:
            raise ValueError(f"{raw} changed after verification")
        if raw.stat().st_size <= LIMIT:
            archive = build / f"{bank}.gds.gz"
            with raw.open("rb") as source, gzip.GzipFile(archive, "wb", mtime=0) as sink:
                shutil.copyfileobj(source, sink)
            # An incompressible bank right at the limit can grow. In that
            # case keep the eligible raw file instead of the larger archive.
            if archive.stat().st_size <= LIMIT:
                archives[archive.name] = digest(archive)
    return archives


def design_commit(revision: str) -> str:
    """Also the argparse type, so an empty or short revision is a usage error."""
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("Specify the full design commit")
    return revision


def record_dir(target: str, revision: str) -> Path:
    return RECORDS / target / design_commit(revision)


def current(target: str) -> Path:
    """Use the Git baseline only until a target has its first stored revision."""
    directory = RECORDS / target
    if not directory.exists():
        return ROOT / BUILDS[target]
    return record_dir(target, (directory / "current").read_text().strip())


def report_name(target: str) -> str:
    return "verification.json" if target == "rf_t" else "verification_report.json"


def git_files(target: str, directory: Path, outputs: dict) -> set[str]:
    """Exact top-level file set, excluding scratch, stale archives and stored bytes."""
    files = {"manifest.json", report_name(target)}
    if target == "rf_t":
        archives = json.loads((directory / report_name(target)).read_text())["committed_archives_sha256"]
        for name in names(target):
            files.update({Path(name).stem + ext for ext in (".json", ".spice")})
    else:
        archives = {}
        files.update("rf_char_block" + ext for ext in (".spice", ".socket.json", ".lib", ".v", ".pnl.v"))
    for name, item in outputs.items():
        if item["size"] <= LIMIT:
            raw = Path(name).name
            files.add(raw + ".gz" if raw + ".gz" in archives else raw)
    return files


def check_digests(target: str, directory: Path, outputs: dict, *, fresh: bool = False) -> None:
    """A generator-only rebuild has no verification report. Check every digest present."""
    raw = {Path(name).name: item["sha256"] for name, item in outputs.items()}
    if target == "rf_t":
        expected = {Path(file).stem: sha for file, sha in raw.items()}
        for bank, sha in expected.items():
            path = directory / f"{bank}.json"
            if (not fresh or path.exists()) and json.loads(path.read_text())["gds_sha256"] != sha:
                raise ValueError(f"{bank} generator digest disagrees")
    for filename in ("manifest.json", report_name(target)):
        path = directory / filename
        if fresh and not path.exists():
            continue
        data = json.loads(path.read_text())
        verified = filename == report_name(target)
        if target == "rf_t":
            families = data["families"]
            if len(families) != len(expected) or {f["family"]: f["gds_sha256"] for f in families} != expected:
                raise ValueError("RF-T family hashes disagree")
            if verified and data["deterministic_gds_sha256"] != expected:
                raise ValueError("RF-T determinism hashes disagree")
        else:
            field = "deterministic_gds_sha256" if verified else "gds_sha256"
            if data.get("variant", "slot_a") != target or data[field] != raw["rf_char_block.gds"]:
                raise ValueError(f"{target} GDS report disagrees")
            if data["lef_sha256"] != raw["rf_char_block.lef"]:
                raise ValueError(f"{target} LEF report disagrees")


def summarize_checks(target: str, directory: Path) -> dict:
    report = json.loads((directory / report_name(target)).read_text())
    if target == "rf_t":
        checks = {"cells_checked": report["cells"]["cells_checked"], "clean": report["cells"]["clean"]}
    else:
        checks = {"drc": report["drc"]["top"]["status"], "lvs": report["lvs"]["status"]}
    return {
        "report": report_name(target),
        "sha256": digest(directory / report_name(target)),
        "native_drc": report["native_open_pdks_klayout_drc"]["status"],
        **checks,
    }


def check_git_files(target: str, directory: Path, outputs: dict) -> None:
    expected = git_files(target, directory, outputs) | {"summary.json", "artifacts.json"}
    if expected != {p.name for p in directory.iterdir()} or any(
        not p.is_file() or p.is_symlink() or p.stat().st_size > LIMIT for p in directory.iterdir()
    ):
        raise ValueError(f"Wrong files or oversized payload in {directory}")
    archives = {}
    for name, item in outputs.items():
        path = directory / Path(name).name
        if item["size"] > LIMIT:
            continue
        if path.name + ".gz" in expected:
            path = path.with_suffix(".gds.gz")
            archives[path.name] = digest(path)
            with gzip.open(path, "rb") as stream:
                data = stream.read(LIMIT + 1)
            actual = {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        else:
            actual = measure(path)
        if actual != item:
            raise ValueError(f"Git layout mismatch: {path}")
    if target == "rf_t":
        report = json.loads((directory / report_name(target)).read_text())
        if archives != report["committed_archives_sha256"]:
            raise ValueError("RF-T archive hashes disagree")


def release_tag(target: str, revision: str) -> str:
    return f"layout-{target}-{revision}"


def asset_links(target: str, revision: str, stored: dict) -> dict[str, str]:
    base = f"https://github.com/{REPO}/releases/download/{release_tag(target, revision)}"
    return {name: f"{base}/{Path(name).name}" for name in stored if name.endswith(".gds")}


def validate(directory: Path, target: str, revision: str, build: Path | None = None) -> dict:
    """Offline only. Bind all names to one revision, even when an old Git file exists."""
    from klayout_tools.artifact_verify import load_manifest, target_for_entry

    summary = json.loads((directory / "summary.json").read_text())
    outputs = summary["outputs"]
    if (summary["target"], summary["revision"]) != (target, revision) or set(outputs) != set(names(target)):
        raise ValueError("Wrong layout target, revision or output set")
    if (
        summary["command"] != command(target)
        or not re.fullmatch(r"[0-9a-f]{40}", summary["pins"]["klt"])
        or not re.fullmatch(r"open_pdks [0-9a-f]{40}", summary["pins"]["gf180mcuD"])
        or not summary["pins"]["klayout"]
    ):
        raise ValueError("Incomplete or inconsistent build provenance")
    stored = {name: item for name, item in outputs.items() if item["size"] > LIMIT}
    entries = load_manifest(str(directory / "artifacts.json"))["entries"]
    if not stored or len(entries) != len(stored) or {e["name"] for e in entries} != set(stored):
        raise ValueError("Missing, duplicate or unexpected artifact entry")
    for entry in entries:
        name = entry["name"]
        if (
            entry["producer"]["commit"] != revision
            or entry["producer"]["loom.repo"] != REPO
            or target_for_entry(entry).repo.casefold() != REPO.casefold()
            or entry["media_type"] != MEDIA[Path(name).suffix]
            or any(entry[key] != stored[name][key] for key in ("size", "sha256"))
        ):
            raise ValueError(f"Artifact entry disagrees with revision: {name}")
    if summary["assets"] != asset_links(target, revision, stored):
        raise ValueError("Wrong release assets")
    check_digests(target, directory, outputs)
    if summarize_checks(target, directory) != summary["checks"]:
        raise ValueError("Verification report differs from summary")
    check_git_files(target, directory, outputs)
    if build is not None:
        require_scratch(build)
        for name, item in outputs.items():
            if measure(build / Path(name).name) != item:
                raise ValueError(f"Regenerated layout mismatch: {name}")
        check_digests(target, build, outputs, fresh=True)
    return stored


def custody(directory: Path, stored: dict) -> None:
    """Require a fresh, broker-backed verdict for every expected raw object."""
    manifest = str(directory / "artifacts.json")
    result = run_klt(["artifact", "verify", manifest])
    expected = [{"name": name, **stored[name], "status": "ok"} for name in sorted(stored)]
    if (
        "mode" in result
        or result["status"] != "ok"
        or result["manifest"] != manifest
        or not stored
        or result["failed_count"] != 0
        or result["entry_count"] != len(stored)
        or sorted(result["entries"], key=lambda e: e["name"]) != expected
    ):
        raise ValueError("No broker verification for this revision's raw objects")


def replay(target: str, revision: str, build: Path) -> None:
    """Compare the fresh build, then run physical checks on verified downloads."""
    check_klt_capabilities(extra_required=("artifact",))
    directory = record_dir(target, revision)
    stored = validate(directory, target, revision, build)
    with tempfile.TemporaryDirectory(dir=build) as tmp:
        for name, item in stored.items():
            path = Path(tmp) / Path(name).name
            run_klt(["artifact", "get", f"{directory / 'artifacts.json'}#{name}", "-o", str(path)])
            if measure(path) != item:
                raise ValueError(f"Fetched layout mismatch: {name}")
        for name in stored:
            path = Path(tmp) / Path(name).name
            path.replace(build / path.name)


def publish_assets(target: str, revision: str, build: Path, stored: dict) -> None:
    """Publish raw GDS, and independently check what an anonymous reader downloads."""
    links = asset_links(target, revision, stored)
    if not links:
        return
    tag = release_tag(target, revision)
    notes = "Uncompressed GDS SHA-256\n\n" + "".join(
        f"- `{stored[name]['sha256']}`  `{name}`\n" for name in sorted(links)
    )
    # A retry after a download failure must never replace a published asset.
    existing = subprocess.run(
        ["gh", "release", "view", tag, "--repo", REPO, "--json", "body"],
        capture_output=True,
        text=True,
        check=False,
    )
    if existing.returncode:
        subprocess.run(
            [
                "gh",
                "release",
                "create",
                tag,
                "--repo",
                REPO,
                "--target",
                revision,
                "--latest=false",
                "--title",
                tag,
                "--notes",
                notes,
                *(str(build / Path(name).name) for name in links),
            ],
            check=True,
        )
    elif json.loads(existing.stdout)["body"].strip() != notes.strip():
        raise ValueError(f"Release notes for {tag} disagree with the raw hashes")
    for name, url in links.items():
        with urlopen(url, timeout=120) as response:
            downloaded = hashlib.file_digest(response, "sha256").hexdigest()
            if downloaded != stored[name]["sha256"]:
                raise ValueError(f"Public release asset mismatch: {url}")
            print(f"{downloaded}  {url}")


def command(target: str) -> list[str]:
    script = Path(BUILDS[target]).parent / "verify.py"
    return ["python", str(script)] + ([] if target == "rf_t" else ["--variant", target])


def require_checkout(revision: str) -> None:
    """The record and README links must land on the same clean commit that was built."""
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    if head != revision or subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT):
        raise ValueError(f"The checkout changed while recording {revision}. No record was written.")


def snapshot(revision: str, source: Path) -> None:
    """Extract the commit, so later checkout changes cannot reach the verifier."""
    archive = source.with_suffix(".tar")
    subprocess.run(["git", "archive", "--format=tar", "-o", str(archive), revision], cwd=ROOT, check=True)
    source.mkdir()
    subprocess.run(["tar", "-xf", str(archive), "-C", str(source)], check=True)
    archive.unlink()


def record(target: str, revision: str, build: Path, pins: dict) -> None:
    """Promote one fresh verifier run. Stage outside Git until every check passes."""
    require_scratch(build)
    destination = record_dir(target, revision)
    if destination.exists():
        raise FileExistsError(destination)
    outputs = {name: measure(build / Path(name).name) for name in names(target)}
    check_digests(target, build, outputs)
    checks = summarize_checks(target, build)
    stored = {name: item for name, item in outputs.items() if item["size"] > LIMIT}
    if not stored:
        raise ValueError("No oversized layout to store")
    require_checkout(revision)
    with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
        stage = Path(tmp) / revision
        stage.mkdir()
        for file in git_files(target, build, outputs):
            path = build / file
            if path.stat().st_size > LIMIT:
                raise ValueError(f"Unexpected oversized collateral: {path}")
            shutil.copyfile(path, stage / path.name)
        for name in stored:
            path = build / Path(name).name
            run_klt(
                [
                    "artifact",
                    "put",
                    str(path),
                    "--manifest",
                    str(stage / "artifacts.json"),
                    "--name",
                    name,
                    "--media-type",
                    MEDIA[path.suffix],
                    "--repo",
                    REPO,
                    "--commit",
                    revision,
                ]
            )
        links = asset_links(target, revision, stored)
        summary = {
            "target": target,
            "revision": revision,
            "pins": pins,
            "command": command(target),
            "checks": checks,
            "outputs": outputs,
            "assets": links,
        }
        (stage / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        validated = validate(stage, target, revision, build)
        custody(stage, validated)
        require_checkout(revision)
        publish_assets(target, revision, build, validated)
        require_checkout(revision)
        destination.parent.mkdir(parents=True, exist_ok=True)
        stage.rename(destination)
    (destination.parent / "current").write_text(revision + "\n")
    if links:
        with (ROOT / "README.md").open("a") as readme:
            readme.write(f"\n## Layout downloads for {target} at `{revision}`\n\n")
            for name, url in links.items():
                readme.write(f"- [`{name}`]({url}) · SHA-256 `{stored[name]['sha256']}`\n")


def publish(target: str) -> None:
    if subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT):
        raise ValueError("Commit the design before recording its revision")
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    if record_dir(target, revision).exists():
        raise FileExistsError(record_dir(target, revision))
    klt = run_klt(["version"])
    if not klt["git_commit"] or klt["dirty"] is not False:
        raise ValueError("Use a clean klt build with a known commit")
    pdk = Path(os.environ.get("GF180MCUD_PDK", Path.home() / ".ciel/gf180mcuD"))
    pins = {
        "klt": klt["git_commit"],
        "klayout": importlib.metadata.version("klayout"),
        "gf180mcuD": (pdk / "SOURCES").read_text().splitlines()[0],
    }
    SCRATCH.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
        source, build = Path(tmp) / "source", Path(tmp) / "build"
        snapshot(revision, source)
        build.mkdir()
        subprocess.run([sys.executable, *command(target)[1:], "--build", str(build)], cwd=source, check=True)
        record(target, revision, build, pins)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    publish_parser = actions.add_parser("publish", help="Verify, store and publicly release a new design")
    publish_parser.add_argument("target", choices=BUILDS)
    for action in ("check", "verify"):
        sub = actions.add_parser(
            action, help="Offline rebuild comparison" if action == "check" else "Live custody"
        )
        sub.add_argument("target", choices=BUILDS)
        sub.add_argument("revision", type=design_commit)
        if action == "check":
            sub.add_argument("--build", type=Path, required=True)
    args = parser.parse_args()
    if args.action != "check":
        check_klt_capabilities(extra_required=("artifact",))
    if args.action == "publish":
        publish(args.target)
    else:
        directory = record_dir(args.target, args.revision)
        stored = validate(directory, args.target, args.revision, getattr(args, "build", None))
        if args.action == "verify":
            custody(directory, stored)
            print("Broker verified:", json.dumps(stored, indent=2))
        else:
            print("Offline rebuild matches", directory)


if __name__ == "__main__":
    main()
