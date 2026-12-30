# Work Plan

Backlog snapshot from current GitHub label state, maintained by the Guide role.

The body below is a snapshot of GitHub label state as of the last merged docs-maintenance PR — it may lag live labels until the next one merges. The `_Generated:` stamp at the top of the generated region dates the snapshot; `git log -1 -- WORK_PLAN.md` finds the merge that wrote it.

<!-- Maintained automatically by the Guide triage agent. Manual edits are fine but may be overwritten. -->

<!-- guide:plan-body:start -->
_Generated: 2026-12-30T19:26:47Z (snapshot; compare against live labels)_
## Operator Attention: Merge-Risk-Hold Pileup

Judge-approved PRs under a hold (`loom:blocked` or `loom:operator`) — a human merge decision, or the prerequisite shown, is missing.

_None._

## Very Important

`loom:very-important` (one counts per workspace); every stage takes these first.

_None._

## Important

`loom:important`; taken before unlabelled work.

- **#3**: Harness bootstrap: structure generators, RF de-embedding benches, defect-array checks *(held)*

## Ready

Human-approved issues (`loom:issue`) ready for implementation — excluding held (`loom:blocked`/`loom:operator`/`loom:frozen`), `loom:building`, and issues with an open linked PR (native admission `OPEN_PR`; listed under Issues with Open PRs).

_None._

## Issues with Open PRs (Not Dispatchable)

`loom:issue` issues an open linked PR already holds — native admission would refuse them (`OPEN_PR`); listed with the PR and its stage, not counted above.

_None._

## In Progress

Issues currently being built (`loom:building`).

- **#9**: RF-T MOSFET generators and CBCM/gm/ring benches
- **#11**: RF-M/S/R, RF-TL, RF-SUB generators and benches

## PRs Awaiting Review

PRs waiting on Judge (`loom:review-requested`).

_None._

## Approved (Awaiting Merge)

PRs that passed review (`loom:pr`); unmarked PRs are queued for Champion auto-merge, PRs marked `*(held …)*` are not (the hold decides), and PRs marked `*(draft: not queued)*` are drafts the Champion queue skips.

_None._

## Proposed

Issues carrying `loom:curated`.

- **#9**: RF-T MOSFET generators and CBCM/gm/ring benches *(curated)*
- **#11**: RF-M/S/R, RF-TL, RF-SUB generators and benches *(curated)*
- **#118**: MVP RF-SUB bay: isolated i200 and i500 pairs obstruct each other's line of sight *(curated)* *(held)*

## Proposed (Architect / Hermit)

- **#103**: Use the shared klt runner, LVS request builder and DRC check in the rf_passives verifier *(hermit)*
- **#105**: Define the tie_m4 routing helper once in the MVP layout Pen instead of seven local copies *(hermit)*
- **#106**: Share SPICE subcircuit pin extraction across RF-T, RF passives and MVP LVS checks *(hermit)*
- **#109**: Remove unused L_LDMOS layer constant from RF-T generator *(hermit)*
- **#112**: Remove the unused LADDER_FROM_M2 table and L_VIA2 constant from the MVP layout primitives *(hermit)*
- **#113**: Remove the Markdown path-rewrite wrapper from the RF fleet recorder *(hermit)*
- **#115**: Share seeded SPICE deck construction across the harness and RF-CAP/RES *(hermit)*
- **#117**: Build native KLayout DRC arguments once for RF-T and the shared-die macro *(hermit)*
- **#120**: Remove three uncalled leftovers: rm2_lead, the def_arrays instance() helper and the unused gm_rep_by_key parameter *(hermit)*
- **#121**: Share the repeated file loader in RF-LC and report redaction tests *(hermit)*
- **#123**: Share the LVS fault-control mismatch check across the layout verifiers *(hermit)*

## Epics

_None._

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 0 |
| Very important | 0 |
| Important | 1 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 0 |
| In Progress (`loom:building`) | 2 |
| Held, no other bucket | 1 |
| PRs awaiting review | 0 |
| Approved PRs awaiting merge | 0 |
| Curated | 3 |
| Architect / Hermit proposals | 11 |
| Active epics | 0 |
<!-- guide:plan-body:end -->
