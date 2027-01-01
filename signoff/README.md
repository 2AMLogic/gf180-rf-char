# signoff

T1 evidence-tier baseline for **`rf_sel_reg`**, the `CS_N_RF` 16-bit SPI selection
register ([`rtl/rf_sel_reg.sv`](../rtl/rf_sel_reg.sv)), graded with the
repository-pinned `klt signoff` against the design-evidence tiers it ships.

```
block: rf_sel_reg  kind: digital
tier: none
T1: 8/11 items met
```

The [tier report](rf_sel_reg.tier-report.json) credits design sources (#1),
layout (#2), curated DRC (#3), gate-level LVS (#4), post-layout verification
(#7), characterization (#8), repository hygiene (#10) and structural power
delivery (#11). **No tier is awarded.** Items 5, 6 and 9 remain unmet.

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

Synthesis maps the selector to the `gf180mcu_fd_sc_mcu9t5v0` library at
`tt_025C_1v80`. The 216 cells include 50 `dffq_1` (8 synchronizer and 42
state flops) over 7,535.8 µm². The synthesis report records
`structural.has_critical: false`. RTL equivalence and STA are outside this
source check.

The chain is bound by [`item1-design-sources.attest.json`](item1-design-sources.attest.json),
the artifact-anchored envelope `klt signoff --attest 1` minted over the
inventory, and pinned in the manifest by its combined set digest
(`sha256:9748ad08…`). Grading re-hashes every member, so editing the RTL, the
request, the report or the netlist without re-attesting turns item 1 `unmet`.
The envelope also records a freshness check that passed: `klt synthesize --check`
re-hashed the RTL and the standard-cell liberty against the report and the
committed netlist against the report's `netlist_sha256`.

## Physical evidence

**#2 Layout.** The [route](../flow/par/rf_sel_reg.par.json) reads the item-1
netlist and produces the [GDS](../flow/par/rf_sel_reg/rf_sel_reg.gds),
[DEF](../flow/par/rf_sel_reg/rf_sel_reg.def) and
[as-built Verilog](../flow/par/rf_sel_reg/rf_sel_reg.v). Its input hash
identifies the netlist. The [layout attestation](item2-layout.attest.json)
binds the actual stream bytes (`sha256:8deeb91e…`), checks readability,
a nonempty top and grid resolution. All three physical reports below
record that same stream digest.

**#3 DRC.** The [curated gf180mcu deck](../flow/par/rf_sel_reg.drc.json)
found **0 violations** in 72 checks. It classified 55 other rules as
inapplicable. Seven drawn layers have no rules (`0/0`, `21/10`, `34/10`,
`46/10`, `63/63`, `81/10`, `204/10`). The report lists **210 unmodeled
rules** in `coverage.unmodeled_rules`, including Dualgate and medium-voltage
exceptions, metal and via spacing variants, slotting and pad rules.
The two tap-distance checks approximate reach by whole polygons and have
voltage selection limits. Zero findings cannot establish every-point tap
reach, metal density or full foundry compliance.

**#4 LVS.** [Gate-level LVS](../flow/par/rf_sel_reg.lvs.json) matches
the as-built reference with all 19 signal pins anchored and separate
`power_connectivity.status: "match"` for VDD and VSS. The standard cells
are pin abstractions. Device bodies and RTL equivalence are outside this
comparison. The negative control removes the Metal4 path from `spi_mosi`
to Via3 in a scratch GDS. LVS reports `net.split` and exits 3 while power
still matches.

**#11 Structural power.** The manifest cites the route, LVS and
[supply ERC](../flow/par/rf_sel_reg.erc.json) together. OpenROAD reports
`power.pdn: true`, 150 `gf180mcu_fd_sc_mcu9t5v0__filltie` taps, and VDD
and VSS special nets. ERC finds one labelled island per supply, checks
`erc.missing_tie` for both Nwell and substrate, and reports zero findings.
The [spec](../flow/request-erc.json) covers the Metal1, Metal4 and Metal5
straps and all intervening levels. It defines substrate as the complement
of Nwell, disclosed in `checked_by_well_assertion`. With the `gf180mcu`
deck, `erc_coverage.layers_in_stream_without_declaration` lists `21/10`,
`63/63` and `204/10`. Shared routing layers have no exclusive supply owner,
so ERC does not count unlabelled orphan conductors. This connectivity
check excludes antenna ratios, IR drop and electromigration.

## Post-route verification and characterization

**#7 Post-layout verification is met.** Five SDF-annotated
`klt functional-verification` runs passed on the same routed logic with
the original 1 ns MISO release checks. Simulated release took 216–737 ps.
A 2 ns fault planted in a scratch SDF failed the first release check.
A 100 ns fault in either of a mux's two select entries failed the
`DUT_SEL` pin check. The runs use scratch SDFs that regroup those entries
by select edge, because Icarus would otherwise drop the first.
Icarus omits conditional delays and timing checks. See the
[delay coverage and fault control](rf_sel_reg.characterization.md#delay-coverage-and-fault-control)
for the exact omissions, build-copy changes and observed net and gate delays.

**#8 Characterization is met.** The [report](rf_sel_reg.characterization.md)
gives register Fmax, shared routed cell area, estimated power and worst
40 ns clock slacks at all five nominal 1.8 V Liberty corners. The tightest
setup and hold margins are 0.397 ns and 1.239 ns. The three unloaded
clock-tree outputs have minimum-capacitance violations at every corner.
The [generic attestation](item8-characterization.attest.json) passed 20/20
checks, including 15 metric bindings. The [inventory](item8-characterization.inventory.json)
names the 40 ns experiment as its row. The estimates come from OpenROAD
and are declared as an external record. No operating limit is ratified.

The tier grader records `input_verified: null` on the five item-7
citations. Their common digest covers the source set. Each native envelope
separately hashes its own SDF. Item 8's tier citation verifies the inventory.
Run the freshness checks below to verify the underlying files, including
the [result table](../flow/postroute/results.json), SPEF and corner reports.

## Repository hygiene (item 10)

The [inventory](item10-hygiene.inventory.json) lists the
[selector documentation](../README.md#rf-selection-register), [license](../LICENSE),
[PR](../.github/workflows/pytest-pr.yml) and
[nightly](../.github/workflows/pytest-nightly.yml) workflows and the
[audit script](check_hygiene.py). The [attestation](item10-hygiene.attest.json)
records each file's SHA-256 and the audit result. The manifest pins the
inventory's digest from `provenance.input.content_hash`.

Run `python3 signoff/check_hygiene.py` from the repository root to audit the
workflow definitions independently. The script rejects duplicate YAML keys at
any depth. It requires the fast pytest subset on every pull request and a
daily cron schedule for the full suite. Each `pytest` job must specify a
nonempty `runs-on`, check out the triggering commit, install the toolchain and
end with the test step. `PYTEST_FAIL_ON_SKIP=1` must be the only environment
variable the workflow sets. The runner choice, names, permissions, concurrency
and timeout are left open. `actions/checkout` needs a version. The local
toolchain action's path must match exactly. The audit rejects every other
setting on the workflow, this job or its steps, including other checkout
inputs, shell overrides, conditions and `continue-on-error`. Extra triggers and
jobs are allowed.

The audit reads only the two workflow files. It does not validate the full
Actions schema, look up runners or checkout versions, inspect the toolchain
action, `pytest.ini` or `conftest.py`, run pytest or consult the tier report.
It makes no claim about a particular CI run.

## Reproduce from a clean checkout

Run from the repository root with GF180MCU-D at the
[`open_pdks` pin](../sim/toolchain.json) and the
[layout tool pin](../layout/toolchain.json). The reports use KLayout
0.30.14 as in CI. The pinned klt flags a version difference from its own
0.30.13 test environment in the DRC and LVS provenance. The item 10
audit runs the `python3` on `PATH` and needs PyYAML, installed below.

```bash
export PDK_ROOT="$HOME/.ciel"
uv venv --python 3.12 .venv
source .venv/bin/activate
uv pip install "$(jq -r .klt_install layout/toolchain.json)" klayout==0.30.14 pytest pyyaml
klt --version    # klt 0.9.3.dev6665+g7ccd86879437
```

### Check existing evidence

These checks return `status: "match"` with the pinned build. None needs
OpenROAD. The CI build (`72edc8f`) also matches the tier report with
`build_skew: ruleset` and `doc_drift: true`. Its curated deck hash differs,
so use the layout pin for the individual DRC, LVS and ERC report checks.

```bash
klt synthesize flow/request-synth.json --pdk gf180mcuD --check flow/synth/rf_sel_reg.synth.json --format json
klt signoff --attest 1 --inventory signoff/item1-design-sources.inventory.json \
  --check signoff/item1-design-sources.attest.json --format json
klt place-and-route flow/request-par.json --pdk gf180mcuD --check flow/par/rf_sel_reg.par.json --format json
klt signoff --attest 2 --input flow/par/rf_sel_reg/rf_sel_reg.gds \
  --check signoff/item2-layout.attest.json --format json
klt drc --check flow/par/rf_sel_reg.drc.json --format json
klt lvs --check flow/par/rf_sel_reg.lvs.json --format json
klt erc --check flow/par/rf_sel_reg.erc.json --format json
python flow/postroute.py --check-fv
klt signoff --attest 8 --inventory signoff/item8-characterization.inventory.json \
  --check signoff/item8-characterization.attest.json --format json
klt signoff --attest 10 --inventory signoff/item10-hygiene.inventory.json \
  --check signoff/item10-hygiene.attest.json --format json
klt signoff --manifest signoff/block-manifest.json --check signoff/rf_sel_reg.tier-report.json --format json
python -m pytest -q verification/test_signoff.py verification/test_rf_sel_reg_faults.py
```

`--check-fv` reconstructs the scratch sources and SDFs
and runs all eight native `functional-verification --check` comparisons.
Use the layout pin for these comparisons. The CI build computes a different
aggregate FV source digest. The item-8 check runs `python3 flow/postroute.py --check`,
which re-reads the raw reports, checks the transcripts, hashes the inputs
and compares the derived metrics without running OpenROAD or Icarus.

`verification/test_signoff.py` verifies the tier verdict and compares the
recorded input hashes with the checkout. After a matching scratch run,
removing the RTL makes item 1 `unverifiable_provenance`. Editing the RTL
or mapped netlist makes it `stale_evidence`. Changing one GDS timestamp
byte makes item 2 `stale_evidence` and sets `input_verified: false` on
items 3, 4 and 11. Those three retain their recorded verdicts. Removing
`LICENSE` makes only item 10 `unverifiable_provenance`. Removing the SDF
annotation from one gate rerun makes item 7 `not_post_layout`. In these
controls the tier check exits 3 (`drifted`) and the met count drops from
eight to seven. Changing the characterization inventory also produces drift,
with item 8 still met and `input_verified: false`. Substituting one
corner's SDF for another fails the separate item-8 attestation check.
A fresh item 10 audit also fails, even without comparing hashes, when a
workflow repeats a YAML key, omits the runner, disables the pytest command,
allows skips, injects pytest options, overrides the shell, changes a setup
step or its action reference, replaces or filters the `pull_request` trigger
or lacks a daily schedule.

### Generate new evidence

For changes to the hygiene inventory or any listed file, review the
changes and mint item 10 again with the layout pin. Stage the inputs
and attestation, update manifest entry `10` from the printed
`manifest_entry`, then render the tier report below and repeat both
item 10 and manifest checks. A hygiene-only change needs no new physical run.

```bash
klt signoff --attest 10 --inventory signoff/item10-hygiene.inventory.json \
  -o signoff/item10-hygiene.attest.json --format json
```

For an RTL change, regenerate synthesis in a disposable checkout with
Yosys. The output directory must be absent or empty.

```bash
mv flow/synth/rf_sel_reg "$(mktemp -d)/"
klt synthesize flow/request-synth.json --pdk gf180mcuD --format json \
  > flow/synth/.rf_sel_reg.synth.json.tmp \
  && mv flow/synth/.rf_sel_reg.synth.json.tmp flow/synth/rf_sel_reg.synth.json
```

Follow the [route and verification recipe](../flow/README.md#reproduce-the-route-and-checks).
To rerun just the extracted checks, start with the committed DEF and
as-built Verilog in a disposable checkout. Put OpenROAD
`26Q4-5157-gb9ea992711` (embedded OpenSTA 3.2.0) and Icarus Verilog
`13.0 (stable) (v13_0)` including `vvp` on `PATH` alongside the pin above.
The Linux x86-64 OpenROAD archive used here has SHA-256
`bf53a8cfaa36f407a0121297b350be7b331ccd3063eb0dbc6ed93b6f8395a01d`.

```bash
python flow/postroute.py --run
python flow/postroute.py --check-fv
```

Use `--run-fv` instead of `--run` to rerun only the gate simulations from
the committed STA files. It needs Icarus and klt but not OpenROAD. The
committed [mux select report](../flow/postroute/mux_select.rpt) came from
OpenROAD `26Q3-1510-g6cb3f2b704` as a cross-check on the pinned build's SDF.

The [runner](../flow/postroute.py) writes [postroute/](../flow/postroute/)
and scratch files under `flow/build/`. It normalizes the SPEF date and
OpenROAD report paths and whitespace. Compare the measured table,
SDFs and simulation excerpts. Full Icarus logs include checkout paths,
so their hashes in the FV envelopes and downstream file digests can
change in another checkout. Update the [characterization](rf_sel_reg.characterization.md)
and its inventory if the experiment or measured rows change.

Review the results before minting attestations. Reissue item 1 only when
its inputs change. The grader requires tracked evidence, so stage all
new files before rendering.

```bash
klt signoff --attest 1 --inventory signoff/item1-design-sources.inventory.json \
  -o signoff/item1-design-sources.attest.json --format json
klt signoff --attest 2 --input flow/par/rf_sel_reg/rf_sel_reg.gds \
  -o signoff/item2-layout.attest.json --format json
klt signoff --attest 8 --inventory signoff/item8-characterization.inventory.json \
  -o signoff/item8-characterization.attest.json --format json
```

Update the [manifest](block-manifest.json) with the printed
`manifest_entry` digests and the physical and passing functional reports'
respective `provenance.input.content_hash` values. Render the tier report and repeat
the checks above. Exit 3 on this render is the expected below-T1 verdict.

```bash
klt signoff --manifest signoff/block-manifest.json -o signoff/rf_sel_reg.tier-report.json --format text
```

## Unresolved checks

The three remaining items can be inspected with
`klt signoff --manifest signoff/block-manifest.json --format text`.

| Item | Report says | Missing | Reproducer |
|---|---|---|---|
| #5 Full corner verification vs a ratified spec | `unmet` / `no_evidence` | The [selector requirements](../spec/decision-records/DR-0005-rf-sel-reg.md) await ratification. The OpenSTA setup and hold reports and the gate reruns are not bound to its rows, and there is no multi-corner `klt sta` report. | `grep '^Status:' spec/decision-records/DR-0005-*.md` shows `Status: proposed`. `jq '.evidence["5"]' signoff/block-manifest.json` returns `null`. |
| #6 Statistical claims carry Monte Carlo evidence | `unmet` / `no_evidence` | [DR-0005 accounts for every proposed row](../spec/decision-records/DR-0005-rf-sel-reg.md#t1-disposition) as nonstatistical. A digital `not_applicable` verdict still needs ratification and content hashes binding both the spec and the rationale. | Check the proposed status as in #5. `jq '.evidence["6"]' signoff/block-manifest.json` returns `null`. |
| #9 Testbenches shipped | `unmet` / `evidence_not_klt_native` | `verification/tb_rf_sel_reg.sv` is committed and passes under Icarus, but it is disclosed, not attested: `--attest 9` needs a cold-start command and an Icarus pin this repo has not decided (the dispatch workers run 13.0, the CI image Ubuntu 24.04's package). | `iverilog -g2012 -o /tmp/tb.vvp rtl/rf_sel_reg.sv verification/tb_rf_sel_reg.sv && vvp /tmp/tb.vvp` prints `PASS: tb_rf_sel_reg verified`; the row still reads `unmet`. |

Tiers T2–T4 render `tier_not_supported` by construction: they need commercial
tools, silicon and an external user, none of which this repository can check.

## Draft-level observations are not validated claims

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
