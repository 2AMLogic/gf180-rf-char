# gf180-rf-char — agent instructions

Open-source canary block: an RF and process characterization test chip on the gf180mcu PDK,
designed and verified by AI agents — a **mixed-signal** block.

- **PDK**: gf180mcu (open PDK).
  Digital: cocotb + Icarus, Yosys, OpenROAD. Analog: xschem + ngspice.
  Layout, DRC, and LVS go through klayout-tools (`klt`).
- **Friction protocol (the canary's job)**: every time klayout-tools is
  awkward, missing a capability, or wrong for what you need, file an issue at
  `2AMLogic/klayout-tools` describing the tool gap generically — that tracker is
  scoped to the tool, so keep design-specific detail (spec values, this repo's
  content) out of it and describe the gap, not the design.
- **Verification is the product**: no claim without a testbench. Recorded
  results are append-only evidence; a result is not superseded by deletion, it
  is superseded by a later record that says why.
- Spec changes go through `spec/` with a decision record. Agents do not relax
  the ratified spec to make a result pass.
- **Ratification is a merged PR, and the status line merges with it.**
  Open the record's PR with `Status: proposed`. When ready, set
  `Status: RATIFIED` or mark only the ratified rows for a partial ratification.
  Push the status change in the ratifying PR before requesting any review.
  A change to a spec row or bound needs an EE review and a market review; a
  process record (no spec row or bound) needs only the EE review, and a record
  whose classification is unclear gets both. The reviewers must be distinct,
  and neither may have authored the PR or the design. They follow
  centrally pinned instructions and record their reviews against that head.
  Once the operator ratifies and `2am/ratification` turns green, merge that
  head. If you push again, repeat the reviews that apply on the new head
  before the operator ratifies it. Keep reviewer files out of this repo.

- **A structure without its on-die reference is not done.** There is no probe
  station: every RF experiment is instrumented on die (CBCM, ring/LC
  oscillators, on-die aggressors and detectors) and ships with its matched
  on-die reference (CBCM no-device branch, matched `DUT-omitted` attach-path
  reference ring, fixed-C LC reference tank, or detector calibration path), plus
  the question it answers and the readout that answers it. If nobody can say
  what a structure settles, or it lacks its on-die reference, cut it. One
  declared exception: a DUT the ratified spec itself lists as
  expected-unqualifiable (below the CBCM or `K = 1` ring qualification floor) or
  bias-limited is kept, reported as unresolved or bias-limited and never as a
  measured value (`spec/0001` R1 governs). (Replaces the earlier probe-frame
  de-embedding-dummy rule per operator direction 2026-12-06.)
- **Do not claim model accuracy.** This chip exists because the PDK models are
  unverified at these frequencies. A simulation here checks that an on-die
  circuit is measurable (CBCM current above bus/ADC floor, oscillator startup
  margin, detector sensitivity, selector leakage floor); it is never evidence
  that the silicon will match.
- **Reuse before drawing.** Ring-oscillator cells, frequency dividers and the
  selection mux architecture come from `gf180-cryo-char`; large oxide cells and
  the 16-bit SPI frame format from `gf180-antifuse`; low-current integration
  from `gf180-current-adc` where needed; the shared die frame and buses from
  the wafer.space project template (`gf180-ws-run3`). A second design of any of
  them needs a decision record.
- **The source list is another project's document.** Use it as a list of
  questions and link it; do not copy its text. Its custom cells are not
  available to this repo.

## Harness bootstrap

Copy the structure-generator and DC-sweep pattern from `gf180-cryo-char` (one
generator per structure family, each cell passing `klt drc` on its own, one
evidence record per structure). Issue #3 builds the on-die instrumentation
benches (CBCM, ring and LC oscillators, substrate aggressor/detector, and
defect-array screening) rather than two-port S-parameter benches.

## Direction

Where this project is going, and what is next, is in [`ROADMAP.md`](ROADMAP.md).
Read it before proposing or planning work. `WORK_PLAN.md` is a generated
snapshot of the tracker, not direction.

<!-- BEGIN LOOM ORCHESTRATION -->
This repository uses [Loom](https://github.com/2AMLogic/loom) for AI-powered development orchestration — see the Loom repository for the full guide (roles, labels, worktrees, configuration). When installed, Loom also writes a locally-substituted copy of that guide to `.loom/CLAUDE.md`.

Work is coordinated through `loom:` labels on issues and pull requests, and the same roles run either under `loom-daemon` or by hand in an attended session — daemon mode is optional. Create the labels once with `.loom/scripts/sync-labels.sh` (an install ships `.github/labels.yml` but does not create the labels on the forge). A pull request ready for review carries `loom:review-requested`; Judge reviews it and applies `loom:pr` (approved) or `loom:changes-requested`; Doctor fixes a `loom:changes-requested` pull request and returns it to `loom:review-requested`. Only a `loom:pr` pull request gets merged, and always via this repo's merge script (`.loom/scripts/merge-pr.sh`) — never a raw forge merge command such as `gh pr merge`. Full state machine: `.loom/docs/label-state-machine.md`.
<!-- END LOOM ORCHESTRATION -->

<!-- BEGIN REPO-SKILLS -->
This repository has [Repo Skills](https://github.com/2AMLogic/repo) v0.29.20 installed —
general repository hygiene and environment commands invoked as `/repo:<command>`. Run
`/repo:help` for the command list, or see `.claude/skills/repo/SKILL.md` for the full
guide. Hygiene commands apply safe, reversible fixes by default and report each
change; run with `--ask` to review first, and `--prune` to allow irreversible
removals. Managed by `install.sh` — edit outside the markers only.
<!-- END REPO-SKILLS -->
