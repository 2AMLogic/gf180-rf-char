# signoff

T1 evidence-tier baseline for **`rf_sel_reg`**, the `CS_N_RF` 16-bit SPI selection
register ([`rtl/rf_sel_reg.sv`](../rtl/rf_sel_reg.sv)), graded with the
repository-pinned `klt signoff` against the design-evidence tiers it ships.

```
block: rf_sel_reg  kind: digital
tier: none
T1: 1/11 items met
```

That is the whole result: T1 item 1 (design sources) is bound and reproducible,
the other ten items are explicitly `unmet`, and **no tier is awarded**. The
verdict of record is the committed machine-readable report
[`rf_sel_reg.tier-report.json`](rf_sel_reg.tier-report.json); this file explains
it, how to reproduce it, and what is still missing.

## Scope: the selector alone

`signoff/block-manifest.json` names one block, `rf_sel_reg`, as a `digital`
partition, and declares its boundary (`top`, `interface`) exactly as the RTL
does: 5 inputs (`clk`, `rst_n`, `spi_sclk`, `spi_mosi`, `spi_cs_n`) and 7 outputs
(`miso_o`, `miso_oe`, `meas_en_o`, `ro3v3_en_o`, `ro6v0_en_o`, `cal_en_o`,
`dut_sel_o[7:0]`). `verification/test_signoff.py` checks that declaration against
the RTL port list and against the synthesized netlist's header, so an interface
edit cannot land unmirrored.

Every other characterization structure of this chip is deliberately **outside**
this first manifest. `RF-INFRA`, `RF-T`, `RF-L`, `RF-V`, `RF-S`, `RF-R`, `RF-M`,
`RF-TL`, `RF-SUB` and the `DEF-MS` / `DEF-MC` / `DEF-GO` / `DEF-MIM` arrays have
their own generators, DRC/LVS records and benches under `layout/` and
`sim/benches/`; the analog `rf_char_block` macro keeps its own verification
reports in `layout/rf_char_mvp/build/`; and the shared `cbcm_drive` /
`freq_counter` instruments belong to `gf180-ws-run3`. None of that evidence is
cited here, and none of it is downgraded by being absent: a block manifest
grades its own block, so **nothing in this directory is a whole-chip
qualification**. A chip-level statement would need one manifest per block and a
`klt signoff --fleet` roll-up over them.

## What is bound: T1 item 1

The first reproducible evidence is the design-source chain, bound to the exact
bytes of every input:

| Artifact | Role | SHA-256 |
|---|---|---|
| [`rtl/rf_sel_reg.sv`](../rtl/rf_sel_reg.sv) | RTL source | `a66b347f…` |
| [`flow/request-synth.json`](../flow/request-synth.json) | `klt synthesize` request (the derivation) | `e64860fc…` |
| [`flow/synth/rf_sel_reg.synth.json`](../flow/synth/rf_sel_reg.synth.json) | synthesis report of record | `c103463c…` |
| [`flow/synth/rf_sel_reg/rf_sel_reg_synth.v`](../flow/synth/rf_sel_reg/rf_sel_reg_synth.v) | derived gate-level netlist | `c23c20c9…` |
| [`item1-design-sources.inventory.json`](item1-design-sources.inventory.json) | the inventory that lists the four above | `fb3eabfa…` |

There was no mapped output to identify: nothing synthesized or placed-and-routed
`rf_sel_reg` before this baseline (only `iverilog` compile checks in
`layout/rf_char_mvp/verify.py`). So the reproducible **derivation** is committed
instead, reusing the pinned flow — the same `gf180mcu_fd_sc_mcu9t5v0` library and
nominal `tt_025C_1v80` corner that `flow/request-par.json` names. The netlist
maps to 216 cells (50 `dffq_1`, matching the RTL's 8 synchronizer and 42 state
flops) over 7,535.8 µm², with `structural.has_critical: false` (no latches,
combinational loops or multiply-driven nets). The mapped output itself — a
placed-and-routed block — does not exist yet; item 2 stays `unmet`.

The chain is bound by [`item1-design-sources.attest.json`](item1-design-sources.attest.json),
the artifact-anchored envelope `klt signoff --attest 1` minted over the
inventory, and pinned in the manifest by its combined set digest
(`sha256:9748ad08…`). Grading re-hashes every member, so editing the RTL, the
request, the report or the netlist without re-attesting turns item 1 `unmet`.
The envelope also records a freshness check that passed: `klt synthesize --check`
re-hashed the RTL and the standard-cell liberty against the report and the
committed netlist against the report's `netlist_sha256`.

What item 1 does **not** say: the netlist is not equivalent-checked against the
RTL (`--verify-equivalence` was not requested), it is not timed by STA
(`sta: null` in the report), and nothing has been through place-and-route.

## Reproduce from a clean checkout

Every command runs from the repository root through the build `layout/toolchain.json`
pins (`klt_install`), here as a throwaway environment so nothing on the host changes.
`uvx` puts that environment first on `PATH`, so the freshness command the
attestation nests (`klt synthesize --check`) resolves to the same pinned build.

```bash
klt() { uvx --from "$(python3 -c "import json; print(json.load(open('layout/toolchain.json'))['klt_install'])")" klt "$@"; }
klt --version    # klt 0.9.3.dev6665+g7ccd86879437, the build that graded the committed report
```

Derive the netlist (`outputs.dir` is claimed exclusively, so clear it first; the
report moves into place only on exit 0):

```bash
rm -rf flow/synth/rf_sel_reg
klt synthesize flow/request-synth.json --pdk gf180mcuD --format json \
  > flow/synth/.rf_sel_reg.synth.json.tmp \
  && mv flow/synth/.rf_sel_reg.synth.json.tmp flow/synth/rf_sel_reg.synth.json
```

Mint the item-1 attestation, then render the verdict of record. Minting an
envelope is an owner's sign-off action, never a step to clear a red gate; its
`manifest_entry.content_hash` is what `evidence["1"]` in the manifest pins.

```bash
klt signoff --attest 1 --inventory signoff/item1-design-sources.inventory.json \
  -o signoff/item1-design-sources.attest.json --format json
klt signoff --manifest signoff/block-manifest.json -o signoff/rf_sel_reg.tier-report.json --format text
# exit 3 is the below-T1 verdict of record: T1: 1/11 items met
```

The three gates each exit `0` with `status: "match"` on an unchanged tree, and
`pytest verification/test_signoff.py` runs all of them plus the drift controls:

```bash
klt synthesize flow/request-synth.json --pdk gf180mcuD --check flow/synth/rf_sel_reg.synth.json --format json
klt signoff --attest 1 --inventory signoff/item1-design-sources.inventory.json \
  --check signoff/item1-design-sources.attest.json --format json
klt signoff --manifest signoff/block-manifest.json --check signoff/rf_sel_reg.tier-report.json --format json
```

Drift is what the last gate exists to catch: in a scratch checkout, removing
`rtl/rf_sel_reg.sv` grades `unverifiable_provenance`, and changing the netlist or
the RTL grades `stale_evidence` — each `drifted` (exit `3`) with `t1_met_count`
`1 -> 0`, while the same scratch reads `match` before the edit.

Two things about the grader that are easy to trip on:

- **It grades against the git index, not the working tree.** A member that was
  never `git add`ed (or is gitignored) reads `unverifiable_provenance`; the
  pinned build's text does not say that is why (newer builds name `untracked`
  and hint the remedy). Stage new evidence before grading it.
- **A newer `klt` verifies this report as `match`** while reporting
  `build_skew: ruleset` and `doc_drift: true`: the checklist was reworded and
  the grading code moved upstream, but no evidence moved. Gate on `status`.

## Unresolved checks

Every T1 item other than #1 reads `unmet` in the committed report. Each row is
what is missing and the command that shows it; the render itself is the
reproducer for every row (`klt signoff --manifest signoff/block-manifest.json --format text`).

| Item | Report says | Missing | Reproducer |
|---|---|---|---|
| #2 Layout | `unmet` / `no_evidence` | No routed GDS: `flow/request-par.json` still carries its 8 `<!-- FILL -->` markers, so no `klt place-and-route` output exists to bind. The netlist it would read now exists at `flow/synth/rf_sel_reg/rf_sel_reg_synth.v`. | `klt place-and-route flow/request-par.json --pdk gf180mcuD --format json` exits 1, `netlist not found: <!-- FILL … -->`, without launching OpenROAD. |
| #3 DRC clean | `unmet` / `no_evidence` | No layout to check, so no `klt drc` report. | Follows #2: the render prints `reason: no_evidence`. |
| #4 LVS clean | `unmet` / `no_evidence` | No layout, so no `klt lvs` compare against the netlist. | Follows #2. |
| #5 Full corner verification vs a ratified spec | `unmet` / `no_evidence` | No `rf_sel_reg` spec row is ratified (the `spec/` records cover the RF structures and name `CS_N_RF` only as a pad), no multi-corner `klt sta`, no `klt functional-verification` report. | `grep -ri rf_sel_reg spec/` finds nothing; `jq .sta flow/synth/rf_sel_reg.synth.json` is `null`. |
| #6 Statistical claims carry Monte Carlo evidence | `unmet` / `no_evidence` | The digital `not_applicable` outcome needs a ratified spec with no statistical row, bound by content hash; there is no such spec. | Same spec grep as #5. |
| #7 Post-layout verification | `unmet` / `no_evidence` | No post-route netlist and no SDF to annotate a functional rerun with. | Follows #2. |
| #8 Characterization report | `unmet` / `no_evidence` | No Fmax / area / power per corner. The synthesis report has one corner's pre-layout area and an ABC delay estimate only. | `jq '.area_um2, .timing.critical_path_ps' flow/synth/rf_sel_reg.synth.json` is a single-corner figure, not a report. |
| #9 Testbenches shipped | `unmet` / `evidence_not_klt_native` | `verification/tb_rf_sel_reg.sv` is committed and passes under Icarus, but it is disclosed, not attested: `--attest 9` needs a cold-start command and an Icarus pin this repo has not decided (the dispatch workers run 13.0, the CI image Ubuntu 24.04's package). | `iverilog -g2012 -o /tmp/tb.vvp rtl/rf_sel_reg.sv verification/tb_rf_sel_reg.sv && vvp /tmp/tb.vvp` prints `PASS: tb_rf_sel_reg verified`; the row still reads `unmet`. |
| #10 Repo hygiene | `unmet` / `no_evidence` | No `--attest 10` inventory of README, license and CI workflow. | The render prints `reason: no_evidence`. |
| #11 Power delivery (structural) | `unmet` / `no_evidence` | Needs the P&R response's `power.pdn`, a `klt erc` supply spec and an LVS `power_connectivity: match`; the PDN geometry is ready in `flow/request-par.json` but has never been routed. | Follows #2. |

Tiers T2–T4 render `tier_not_supported` by construction: they need commercial
tools, silicon and an external user, none of which this repository can check.

## Draft-level observations are not validated claims

Bound and validated here: **only** item 1 — the design sources are committed,
fresh and structurally clean, and the derivation reproduces.

Everything below is a draft-level observation. None of it is bound to a ratified
spec, none of it is cited by the manifest, and none of it says anything about
silicon or about the PDK models being right:

- The Icarus testbench pass (`reset, tri-state, RF_ID, writes, readbacks, R1/R2
  regressions, abort immunity`) is an RTL functional check at one nominal
  condition on one simulator. It is not item-5 evidence.
- The synthesis report's `timing.critical_path_ps` (10,053 ps against the RTL's
  40,000 ps clock target) is ABC's own pre-layout, wire-free estimate, not STA;
  the report's `sta` is `null` and no corner was swept.
- 216 cells and 7,535.8 µm² are one corner's pre-place-and-route figures, not
  an area or power characterization.

The spec, the tool pins and every existing check are untouched by this baseline.
