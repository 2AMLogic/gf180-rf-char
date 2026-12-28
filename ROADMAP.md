# Roadmap

gf180-rf-char is an RF and process characterization test chip on the gf180mcu
open PDK: a chip of test structures, not a product ([README](README.md)). It is
driving toward one deliverable, the v1 structure list ratified in
[`spec/structure-map.md`](spec/structure-map.md): 122 RF DUTs in 8 families plus
`RF-INFRA`, and the `DEF-*` defect arrays, each instrumented on die with its
matched on-die reference so a packaged die is measured with digital and DC
signals only (no probe station). Done means every structure has a generator
that is `klt drc` clean and `klt lvs` matched, a bench record reporting the
range its readout qualifies, and a macro delivered under
[`spec/0001` R6](spec/0001-rf-structure-list.md); after silicon, per-die raw
sweeps and 95% Poisson upper bounds are published under
[`measurements/`](measurements/README.md). Per
[`spec/0001` R1](spec/0001-rf-structure-list.md), DUTs it declares
expected-unqualifiable (below the CBCM or `K = 1` ring floor) or bias-limited
stay in scope and are reported as unresolved or bias-limited, never as measured
values.

Status as of 2026-12-28, `main` @ `a6d8684`. This file orders the work. It is
not evidence and not specification: the specification is [`spec/`](spec/README.md),
the evidence of record is the committed reports under `layout/*/build*/`,
`sim/benches/*/` and [`signoff/`](signoff/README.md), and `WORK_PLAN.md` is a
generated snapshot of the tracker.

## Where it stands

Done and evidenced on `main`:

- **Spec ratified** (#2, PR #5): the structure map,
  [`0001`](spec/0001-rf-structure-list.md) rows R1-R6,
  [`0002`](spec/0002-reuse.md) reuse and [`0003`](spec/0003-die-plan.md) die
  plan. Numeric circuit and area estimates that depend on #3 simulation stay
  marked proposed (`0001` preamble).
- **Shared-die macro `rf_char_block`** ([`layout/rf_char_mvp/`](layout/rf_char_mvp/README.md)):
  two committed variants on the same 83-pin socket, v2 at `1,400 × 2,200 µm`
  (`3.08 mm²`, 98 RF DUTs) and Slot B v3 at `1,500 × 2,800 µm` (`4.20 mm²`,
  146 RF DUTs), each with a `klt drc` clean, native open_pdks DRC clean (zero
  waivers) and `klt lvs` matched verification report beside its GDS.
- **Standalone generators** ([`layout/`](layout/README.md)): `RF-INFRA` (#8),
  `RF-T` (84 DUTs, 252/252 cells DRC-clean and LVS-matched), `RF-L` / `RF-V`
  (#10) and the `DEF-*` arrays (#12; 13 arrays × 16 sections).
- **Benches with append-only records** ([`sim/`](sim/README.md)): `rf_infra`,
  `rf_t` (first campaign), `rf_lc`, `def_arrays`.
- **Selection register `rf_sel_reg`**: RTL, Icarus testbench, synthesis,
  place-and-route, curated DRC, gate-level LVS and supply ERC. T1 signoff
  credits items 1-4 and 11, `T1: 5/11 items met`, and awards no tier
  ([`signoff/README.md`](signoff/README.md)).
- **CI**: a fast pytest subset per PR and the full suite nightly (#47).

Not done:

- Benches for `RF-M` / `RF-S` / `RF-R`, `RF-TL` and `RF-SUB` are not on `main`
  (#11); nor is the `RF-T` fleet campaign with mismatch floors (#9, PR #24).
- [DR-0001](spec/decision-records/DR-0001-run3-shared-die-v2-scope.md) and
  [DR-0002](spec/decision-records/DR-0002-rf-l-sweep-geometry-divergences.md)
  are `Status: proposed`. The macro's shared-die scope (10 V LDMOS behind an
  opt-in flag, `DEF-*` as monitor windows rather than Poisson qualification
  arrays, `DEF-VIA` omitted) and the `RF-L` geometry divergences are therefore
  recorded, not ratified.
- No delivery under R6 is recorded in this repo, nothing is measured, and
  `measurements/` is empty.
- The README status block still reads `Design stage: spec` and "no layout and
  no testbench yet", which the tree above contradicts (see the open questions).

## Now

- **#3 Harness bootstrap** (`loom:important`): the parent. It closes when its
  children close; #8, #10 and #12 are closed, #9 and #11 remain. It also owns
  two re-derivations recorded on it from PR #33: the built defect-array
  selector overhead (`0.520 mm²` against the `0.05-0.15 mm²` proposed in
  `0003`) and the screening bias.
- **#9 `RF-T` generators and CBCM / gm / ring benches**: generators and first
  records are merged (PR #15); the fleet campaign is PR #24, parked (below).
- **#11 `RF-M/S/R`, `RF-TL`, `RF-SUB` generators and benches**: the CBCM
  cap/resistor part is PR #14, parked (below). `sim/benches/rf_tl/` and
  `sim/benches/rf_sub/` have not been started, and #11 allows landing them as
  separate PRs.
- **`rf_sel_reg` T1 items 5-10**: corner verification against a ratified spec
  row, statistical evidence, post-layout functional rerun, characterization
  report, testbench attestation and repo hygiene, as itemised in
  [`signoff/README.md`](signoff/README.md#unresolved-checks).

## Next

- Split PR #14 as the operator ruled on it (2026-12-19): harness fixes in one
  change, the decision-record ratification in another, before re-running.
- Fold the `0003` cut-order margins and the charge-averaged `ΔI` / pF values
  into `spec/scripts/derive_spec_tables.py --check` (#3, #11); a result that
  disagrees with a ratified row gets a decision record, never a relaxed bound
  ([CLAUDE.md](CLAUDE.md)).

## Later

- A later record citing the #3 simulations, so the estimates `0001` leaves
  proposed can become ratified bounds (`0001` preamble).
- Post-silicon: the per-die dataset `0001` R6 specifies, under `measurements/`.
- Readouts DR-0001 defers "beyond the 83-pin socket": 4-wire Kelvin for
  `RF-TL` and three `RF-R` flavors, and per-device switched `gm,sat`.

## Blocked and waiting

- **PR #24** (`RF-T` fleet campaign, #9): parked by operator ruling
  (2026-12-10) until the swing-bias correction (`3.64 V` vs `3.3 V` CBCM
  denominator / ring attach floor) or the matched-branch reference attach is
  ready; relaxed capacitance floors are not to be ratified. Its open EE
  findings need a fresh campaign, not review fixes.
- **PR #14** (`rf_cap_res`, #11): kept parked by operator ruling (2026-12-19)
  pending the split under Next.
- **Final experiment selection and die count `N`** belong to
  `gf180-ws-run3#6`, and the frame, pad table, routing and precheck to
  `gf180-ws-run3#2` (`0001` R6 and "Not decided here").

## Not planned

Ruled out for v1 by [`spec/structure-map.md` §Out of scope for v1](spec/structure-map.md#out-of-scope-for-v1),
which gives the reason for each:

- Two-port S-parameters, probe pads, de-embedding dummies, broadband model
  fits, direct `fmax`, inductor `Q(f)` / `SRF`, transformers and baluns.
- Power-delivery and package measurements, regulator and oscillator
  calibration blocks, noise parameters, ESD and latch-up, antenna-damage gates,
  thermal pairs (the README leaves these "for a later version").
- Any structure that needs another project's custom cells, until that project
  supplies the layouts.
- The both-side gate-contact split, the `RF-T-10V` `C_gd` / `C_gs` split,
  `05v0` and `*_dss` FETs, BJTs and diodes, salicided (`_s`) and `2k`/`3k`
  high-R poly resistors, the stacked-metal line and 5-site replication.

Also ruled out by [CLAUDE.md](CLAUDE.md): any claim of model accuracy from a
simulation, a structure without its on-die reference, relaxing a ratified row
to make a result pass, and a second design of a block a sibling already builds
without a decision record.

## Open direction questions

1. Was `rf_char_block` delivered to the shared Run 3 die, and if so which variant (v2 at `3.08 mm²` or Slot B v3 at `4.20 mm²`) at which pinned commit? DR-0001 names a GDS freeze and tapeout date that have passed, but this repo records no R6 delivery.
2. Should DR-0001 and DR-0002 now go through ratification, and for DR-0002 which `L4` option (a, b or c) is intended? Both are `Status: proposed` while the layouts they describe are merged.
3. For PR #24, which release route is intended, the swing-bias correction or the matched-branch reference attach, and is that work this repository should start now? No open issue tracks either.
4. What should the README status block say: which `Design stage` token, and which committed area (v2 or Slot B) as `Area (measured, post-layout)`?
5. Once #3 closes, what comes first: finishing `rf_sel_reg` T1 items 5-10, the rated-bias (`> 3.3 V`) follow-on that `0001` says needs its own decision record, or measurement preparation for packaged dies?
