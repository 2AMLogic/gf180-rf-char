# Work Plan

Backlog snapshot from current GitHub label state, maintained by the Guide role.

The body below is a snapshot of GitHub label state as of the last merged docs-maintenance PR — it may lag live labels until the next one merges. The `_Generated:` stamp at the top of the generated region dates the snapshot; `git log -1 -- WORK_PLAN.md` finds the merge that wrote it.

<!-- Maintained automatically by the Guide triage agent. Manual edits are fine but may be overwritten. -->

<!-- guide:plan-body:start -->
_Generated: 2026-12-31T21:15:56Z (snapshot; compare against live labels)_
## Operator Attention: Merge-Risk-Hold Pileup

Judge-approved PRs under a hold (`loom:blocked` or `loom:operator`) — a human merge decision, or the prerequisite shown, is missing.

_None._

## Very Important

`loom:very-important` (one counts per workspace); every stage takes these first.

_None._

## Important

`loom:important`; taken before unlabelled work.

- **#3**: Harness bootstrap: structure generators, RF de-embedding benches, defect-array checks *(held)*
- **#11**: RF-M/S/R, RF-TL, RF-SUB generators and benches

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

- **#142**: Use the harness publisher for rendered RF fleet records *(hermit)*
- **#143**: Use the checked first-build manifest in the RF passives verifier *(hermit)*
- **#144**: Build RF-LC sweep parameter arrays directly *(hermit)*
- **#145**: Import RF-LC drawing primitives without loading the shared-die macro generator *(hermit)*
- **#148**: Verify the exported RF-T banks with one rebuild each *(hermit)*
- **#152**: Share runset staging and command assembly for shared-die foundry LVS *(hermit)*

## Epics

_None._

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 0 |
| Very important | 0 |
| Important | 2 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 0 |
| In Progress (`loom:building`) | 2 |
| Held, no other bucket | 1 |
| PRs awaiting review | 0 |
| Approved PRs awaiting merge | 0 |
| Curated | 3 |
| Architect / Hermit proposals | 6 |
| Active epics | 0 |
<!-- guide:plan-body:end -->
