"""The base evidence-record extension slot, and where block-specific
evidence-schema fields attach.

GENERIC CORE: :data:`RECORD_KINDS` (a run is either a ``corner-matrix`` PVT
sweep checked against a pass/fail spec, or a ``characterization`` record
that states a measured value plus how it was obtained), and
:class:`BaseExtensions` -- an open, append-only-safe bag for whatever
record-level fields a block's own evidence convention needs beyond the base
fields already on ``testbench.Testbench`` (claim, netlist_provenance,
measure, checks, ...) and ``report.build_record``'s own fields (grid,
summary, sensitivity, environment). ``extra`` and ``notes`` round-trip
through a ``tb.json`` manifest's ``evidence`` block untouched, and render as
plain bullet lines in the Markdown record -- so a fresh block gets a working
evidence path with zero schema fields of its own before it has decided what
those fields are.

EXTENSION POINT -- once a block has ratified its own evidence convention
(the kind of methodology fields a spec doc names, e.g. "every FFT-derived
claim must state N samples, coherent bin, and window"), it should stop
routing that data through ``extra`` and instead subclass or replace
:class:`BaseExtensions` with a dataclass carrying named, *validated* fields
-- an unvalidated free-text field is exactly the footgun a ratified
convention exists to close. See
``gf180-sar-adc/sim/harness/evidence.py`` for a worked example: five
named extension groups (dynamic-test/FFT metadata, linearity methodology,
Monte Carlo convention, noise methodology, characterization provenance),
each with its own required-field and allowed-value validation, is what a
block's evidence.py grows into once its convention is ratified.

gf180-rf-char's convention is :class:`RfCharExtensions`, the class
:func:`from_manifest` builds. It takes the record discipline ``CLAUDE.md``
states for this chip and makes each point a validated field rather than a
promise:

- every record names the ``structure_id`` it evidences (a ``spec/structure-
  map.md`` ID), the ``question`` that structure settles and its matched
  ``on_die_reference`` -- a structure without one "is not done" and is cut;
- ``claim_scope`` is a closed tag set. This chip exists because the PDK
  models are unverified at these frequencies, so a simulated record can
  claim ``measurability`` (an on-die circuit reads out above its floor) or
  ``digital-function`` (RTL behaves as specified) and nothing else:
  ``model-accuracy`` is not a value the set contains, so no record can be
  written that claims it;
- a seeded campaign declares its ``monte_carlo`` shape (samples, base seed,
  varied axis) and the ``convention`` its sigma is read under -- the
  gf180-cryo-char ``measurements.manifest.json`` discipline, in the record;
- ``fleet`` is filled in by the ``klt sim`` transport at record time with
  the batch job identity and the worker's PDK stamp, the way a cryo-char
  manifest records ``fleet_measurements`` job ids. It cannot be declared in
  a manifest: it is provenance a run earns, not something an author states.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

#: A run is either checked against a pass/fail spec (the common case) or
#: states a measured value plus its provenance ("characterization" --
#: sim/harness/report.py's Markdown record renders the two differently).
RECORD_KINDS: tuple[str, ...] = ("corner-matrix", "characterization")

#: What a record of this repo may claim. ``measurability``: a simulated
#: on-die circuit reads out above its floor (CBCM current above the bus
#: floor, startup margin, detector sensitivity, leakage floor).
#: ``digital-function``: RTL behaves as its specification says.
#: ``model-accuracy`` is deliberately absent (CLAUDE.md: "Do not claim model
#: accuracy"); adding it needs a decision record, not an edit here.
CLAIM_SCOPES: tuple[str, ...] = ("measurability", "digital-function")

#: Axes a seeded campaign may vary (``klt sim``'s ``monte_carlo.vary``).
MONTE_CARLO_VARY: tuple[str, ...] = ("mismatch", "process", "both")

#: ``spec/structure-map.md`` IDs: upper-case words joined by single hyphens.
_STRUCTURE_ID_RE = re.compile(r"[A-Z0-9]+(?:-[A-Z0-9]+)*")


class EvidenceFormatError(ValueError):
    """A record would not conform to the (block-ratified) evidence schema."""


@dataclass
class BaseExtensions:
    """Generic-core evidence extension fields for one record.

    Everything beyond ``record_kind`` is deliberately unstructured: ``extra``
    is a flat string-keyed bag for whatever a block wants to record before
    it has ratified a schema for it, and ``notes`` is free-text. Neither is
    validated beyond the checks below -- once a block's evidence convention
    is ratified, replace this class (see the module docstring) rather than
    growing ``extra`` into an ad hoc schema no validator enforces.
    """

    record_kind: str = "corner-matrix"
    #: Required on a "characterization" record: how the measured value was
    #: obtained (e.g. "simulated", "foundry-documentation"). Left as free
    #: text here; a block's ratified convention should constrain this to a
    #: named tag set the way gf180-sar-adc's DATA_PROVENANCE_TAGS does.
    data_provenance: str = ""
    extra: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    @property
    def is_characterization(self) -> bool:
        return self.record_kind == "characterization"

    def validate(self) -> None:
        """Raise :class:`EvidenceFormatError` if the record would not conform."""
        problems: list[str] = []
        if self.record_kind not in RECORD_KINDS:
            problems.append(
                f"record kind {self.record_kind!r} is not one of {', '.join(RECORD_KINDS)}"
            )
        if self.is_characterization and not self.data_provenance:
            problems.append(
                "a characterization record must state data_provenance "
                "(sim/harness/evidence.py: how the measured value was obtained)"
            )
        if problems:
            raise EvidenceFormatError(
                "record would not conform to the evidence schema:\n  - " + "\n  - ".join(problems)
            )

    def as_dict(self) -> dict:
        return asdict(self)

    def render_lines(self) -> list[str]:
        """Extension fields, as Markdown record bullets.

        Ordered to sit between the base fields (claim, statistical
        convention) and the result. A block replacing this class controls
        this ordering itself; see the module docstring.
        """
        lines: list[str] = []
        if self.data_provenance:
            lines.append(f"- **Data provenance**: {self.data_provenance}")
        for key, value in self.extra.items():
            lines.append(f"- **{key}**: {value}")
        for note in self.notes:
            lines.append(f"- **Note**: {note}")
        return lines


@dataclass
class RfCharExtensions(BaseExtensions):
    """gf180-rf-char's evidence fields (see the module docstring)."""

    record_kind: str = "corner-matrix"
    data_provenance: str = ""
    structure_id: str = ""
    question: str = ""
    on_die_reference: str = ""
    claim_scope: str = "measurability"
    monte_carlo: dict | None = None
    #: Set by the ``klt sim`` transport once a grid has run on the batch
    #: fleet: ``{"job_ids": [...], "request_sha256": ..., "worker_pdk_stamp": ...,
    #: "engine_version": ..., "runner_klt_version": ...}``. Never read from a
    #: manifest (``from_manifest`` refuses it there).
    fleet: dict | None = None
    extra: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def validate(self) -> None:
        where = "the manifest's 'evidence' block"
        problems: list[str] = []
        for key in ("structure_id", "question", "on_die_reference"):
            value = getattr(self, key)
            if not isinstance(value, str) or not value.strip():
                problems.append(f"'{key}' must be a non-blank string, got {value!r}")
        if isinstance(self.structure_id, str) and self.structure_id.strip():
            if not _STRUCTURE_ID_RE.fullmatch(self.structure_id.strip()):
                problems.append(
                    f"'structure_id' {self.structure_id!r} is not a spec/structure-map.md ID "
                    "(upper-case words joined by single hyphens, e.g. RF-INFRA)"
                )
        if self.claim_scope not in CLAIM_SCOPES:
            problems.append(
                f"'claim_scope' {self.claim_scope!r} is not one of {', '.join(CLAIM_SCOPES)}; "
                "a simulated record here claims measurability or digital function, "
                "never model accuracy"
            )
        if self.monte_carlo is not None:
            problems.extend(_check_monte_carlo(self.monte_carlo, where))
        if problems:
            raise EvidenceFormatError(
                "record would not conform to the evidence schema:\n  - "
                + "\n  - ".join(problems)
            )
        super().validate()

    def render_lines(self) -> list[str]:
        lines = [
            f"- **Structure**: `{self.structure_id}`",
            f"- **Question**: {self.question}",
            f"- **On-die reference**: {self.on_die_reference}",
            f"- **Claim scope**: {self.claim_scope} (simulated; not a model-accuracy claim)",
        ]
        if self.monte_carlo is not None:
            mc = self.monte_carlo
            lines.append(
                f"- **Monte Carlo**: {mc['n']} samples (+{mc.get('controls', 0)} mismatch-off "
                f"controls) per grid point, base seed {mc['seed']}, varying {mc['vary']}; "
                f"{mc['convention']}"
            )
        if self.fleet:
            remote = self.fleet
            lines.append(
                f"- **Fleet**: batch job(s) {', '.join(remote.get('job_ids') or ['?'])}, "
                f"worker PDK stamp `{remote.get('worker_pdk_stamp') or 'not reported'}`, "
                f"ngspice {remote.get('engine_version') or '?'} on klt "
                f"{remote.get('runner_klt_version') or '?'}"
            )
        if self.data_provenance:
            lines.append(f"- **Data provenance**: {self.data_provenance}")
        for key, value in self.extra.items():
            lines.append(f"- **{key}**: {value}")
        for note in self.notes:
            lines.append(f"- **Note**: {note}")
        return lines


def _check_monte_carlo(block: object, where: str) -> list[str]:
    if not isinstance(block, dict):
        return [f"{where}: 'monte_carlo' must be an object, got {type(block).__name__}"]
    unknown = sorted(set(block) - {"n", "seed", "vary", "convention", "controls", "measurement"})
    problems = [
        f"{where}: unknown key(s) in 'monte_carlo': {', '.join(unknown)}; "
        "known: convention, controls, measurement, n, seed, vary"
    ] * bool(unknown)
    n = block.get("n")
    if isinstance(n, bool) or not isinstance(n, int) or n < 1:
        problems.append(f"{where}: 'monte_carlo.n' must be a positive integer, got {n!r}")
    controls = block.get("controls", 0)
    if isinstance(controls, bool) or not isinstance(controls, int) or controls < 0:
        problems.append(
            f"{where}: 'monte_carlo.controls' must be a non-negative integer, got {controls!r}"
        )
    seed = block.get("seed")
    if isinstance(seed, bool) or not isinstance(seed, int) or seed < 1:
        problems.append(f"{where}: 'monte_carlo.seed' must be a positive integer, got {seed!r}")
    if block.get("vary") not in MONTE_CARLO_VARY:
        problems.append(
            f"{where}: 'monte_carlo.vary' must be one of {', '.join(MONTE_CARLO_VARY)}, "
            f"got {block.get('vary')!r}"
        )
    convention = block.get("convention")
    if not isinstance(convention, str) or not convention.strip():
        problems.append(
            f"{where}: 'monte_carlo.convention' must state how the samples were drawn and "
            f"what a quoted sigma means, got {convention!r}"
        )
    measurement = block.get("measurement")
    if measurement is not None and (not isinstance(measurement, str) or not measurement.strip()):
        problems.append(
            f"{where}: 'monte_carlo.measurement', when given, must name the measurement the "
            f"samples are reduced over, got {measurement!r}"
        )
    return problems


#: Manifest (``tb.json``) key -> :class:`RfCharExtensions` attribute.
MANIFEST_KEYS: dict[str, str] = {
    "record_kind": "record_kind",
    "data_provenance": "data_provenance",
    "structure_id": "structure_id",
    "question": "question",
    "on_die_reference": "on_die_reference",
    "claim_scope": "claim_scope",
    "monte_carlo": "monte_carlo",
    "extra": "extra",
    "notes": "notes",
}


def from_manifest(block: dict) -> RfCharExtensions:
    """Build :class:`RfCharExtensions` from a ``tb.json`` ``evidence`` block.

    An omitted block is the caller's ``{}`` (and fails validation on the
    fields this block requires); an explicit non-object (including null) is
    rejected. ``fleet`` is refused here: it is recorded by the transport.
    """
    if not isinstance(block, dict):
        raise EvidenceFormatError(
            f"the manifest's 'evidence' block must be an object, got {type(block).__name__}"
        )
    block = dict(block)
    if "fleet" in block:
        raise EvidenceFormatError(
            "the manifest's 'evidence' block must not declare 'fleet': it is recorded by the "
            "klt sim transport when a grid runs on the batch fleet, never stated by an author"
        )
    unknown = sorted(set(block) - set(MANIFEST_KEYS))
    if unknown:
        raise EvidenceFormatError(
            f"unknown key(s) in the manifest's 'evidence' block: {', '.join(unknown)}; "
            f"known: {', '.join(sorted(MANIFEST_KEYS))}"
        )
    kwargs = {MANIFEST_KEYS[key]: value for key, value in block.items()}
    if "notes" in kwargs and isinstance(kwargs["notes"], str):
        kwargs["notes"] = [kwargs["notes"]]
    _check_types(kwargs)
    return RfCharExtensions(**kwargs)


def _check_types(kwargs: dict) -> None:
    """Reject wrongly-typed base evidence values at manifest load."""
    where = "the manifest's 'evidence' block"
    for key in ("record_kind", "data_provenance", "structure_id", "question",
                "on_die_reference", "claim_scope"):
        if key in kwargs and not isinstance(kwargs[key], str):
            raise EvidenceFormatError(
                f"{where}: '{key}' must be a string, got {type(kwargs[key]).__name__}"
            )
    if kwargs.get("record_kind") == "characterization" and "data_provenance" in kwargs:
        if not kwargs["data_provenance"].strip():
            raise EvidenceFormatError(
                f"{where}: 'data_provenance' must not be blank for a characterization record"
            )
    if "monte_carlo" in kwargs and kwargs["monte_carlo"] is not None:
        problems = _check_monte_carlo(kwargs["monte_carlo"], where)
        if problems:
            raise EvidenceFormatError(
                "record would not conform to the evidence schema:\n  - " + "\n  - ".join(problems)
            )
    if "extra" in kwargs:
        extra = kwargs["extra"]
        if not isinstance(extra, dict):
            raise EvidenceFormatError(
                f"{where}: 'extra' must be an object of string values, got {type(extra).__name__}"
            )
        for k, v in extra.items():
            if not isinstance(v, str):
                raise EvidenceFormatError(
                    f"{where}: 'extra' value for key {k!r} must be a string, "
                    f"got {type(v).__name__}"
                )
    if "notes" in kwargs:
        notes = kwargs["notes"]
        if not isinstance(notes, list):
            raise EvidenceFormatError(
                f"{where}: 'notes' must be a string or an array of strings, "
                f"got {type(notes).__name__}"
            )
        for i, n in enumerate(notes):
            if not isinstance(n, str):
                raise EvidenceFormatError(
                    f"{where}: 'notes[{i}]' must be a string, got {type(n).__name__}"
                )
