# Work Log

Chronological record of completed work in this repository, maintained by the Guide role.

Entries are grouped by date, newest first. Each entry references the merged PR or closed issue.

<!-- Maintained automatically by the Guide triage agent. Manual edits are fine but may be overwritten. -->

## Archives

## Entries

### 2026-12-31

- **PR #151**: Fix the standalone RF-SUB divider and qualify its nominal B50 readout
- **PR #150**: test(rf_tl): screen the extracted delay floor at the ring extremes and read CBCM cold fast
- **PR #149**: Measure extracted RF-TL CBCM readback and line-to-blank routing residuals
- **PR #147**: feat(sim): measure nominal RF-TL ring delay floors
- **PR #146**: test(rf_tl): measure the random term of the ring delay floor
- **PR #141**: Share SPICE subcircuit pin extraction across RF-T, RF passives and MVP LVS checks
- **PR #140**: Share the LVS fault-control mismatch check across the layout verifiers
- **PR #139**: Remove unused LADDER_FROM_M2 and L_VIA2 from MVP layout primitives
- **PR #129**: Measure standalone RF-SUB rail feedthrough and trace the failed divided count
- **PR #138**: Share Metal4 tie routing across MVP layout builders
- **PR #137**: test: share the file loader in RF-LC and report redaction tests
- **PR #136**: Remove the Markdown path-rewrite wrapper from the RF fleet recorder
- **PR #135**: refactor: remove unused layout and bench helpers
- **PR #134**: refactor(layout): share the native GF180 DRC command
- **PR #133**: refactor(sim): share PVT log checks and table writing
- **PR #132**: Reuse shared verification helpers for RF passives
- **PR #130**: Share seeded SPICE deck construction across the harness and RF-CAP/RES
- **PR #131**: Remove unused LDMOS layer constant from the RF-T generator
- **PR #128**: test(rf_tl): record the field-loaded bank over 45 PVT points
- **Issue #106** (closed): Share SPICE subcircuit pin extraction across RF-T, RF passives and MVP LVS checks
- **Issue #123** (closed): Share the LVS fault-control mismatch check across the layout verifiers
- **Issue #112** (closed): Remove the unused LADDER_FROM_M2 table and L_VIA2 constant from the MVP layout primitives
- **Issue #105** (closed): Define the tie_m4 routing helper once in the MVP layout Pen instead of seven local copies
- **Issue #121** (closed): Share the repeated file loader in RF-LC and report redaction tests
- **Issue #113** (closed): Remove the Markdown path-rewrite wrapper from the RF fleet recorder
- **Issue #120** (closed): Remove three uncalled leftovers: rm2_lead, the def_arrays instance() helper and the unused gm_rep_by_key parameter
- **Issue #117** (closed): Build native KLayout DRC arguments once for RF-T and the shared-die macro
- **Issue #127** (closed): Share the pinned-log checks and table writing between the RF-TL and RF-SUB PVT tabulators
- **Issue #103** (closed): Use the shared klt runner, LVS request builder and DRC check in the rf_passives verifier
- **Issue #115** (closed): Share seeded SPICE deck construction across the harness and RF-CAP/RES
- **Issue #109** (closed): Remove unused L_LDMOS layer constant from RF-T generator

### 2026-12-30

- **PR #126**: test(rf_sub): record the standalone bias and held-gain PVT matrix
- **PR #124**: test: characterize detector bias in the standalone RF-SUB bank
- **PR #122**: test(rf_tl): record CBCM and ring timing over 45 PVT points
- **PR #119**: feat(rf_passives): standalone RF-SUB cell with DRC, LVS and geometry checks
- **PR #116**: feat(sim): measure RF-TL ring delay against local blanks
- **PR #114**: Measure RF-TL line capacitance against the four local blanks
- **PR #111**: fix(rf_sub): set the detector gate bias by current; detector PVT grid passes
- **PR #110**: test(rf): record RF-TL and RF-SUB fleet grids; fix the RF-TL Kelvin operating point
- **PR #108**: feat: add standalone RF-TL bank with Kelvin, CBCM and ring readouts
- **PR #107**: fix(rf_sub): bring the calibrator level into the detector's transfer range

### 2026-12-29

- **PR #102**: feat(bench): add the RF-SUB detector and supply-coupling benches (no fleet records yet)
- **PR #101**: feat(rf_passives): add the rf_cap cell (RF-M, RF-S and the V_b MIM bank)
- **PR #14**: feat(bench): add RF-M, RF-S and RF-R CBCM benches and fleet evidence

### 2026-12-28

- **PR #59**: fix(ci): reuse the verified KLayout package from the cache
- **PR #57**: docs: write the roadmap
- **Issue #58** (closed): CI flake: KLayout package download timed out before pytest

### 2026-12-26

- **PR #98**: refactor(rf_char_mvp): draw the TSPC /2 stage with the shared logic-cell helpers
- **PR #96**: refactor: hand the verifiers the first build's manifest from check_determinism
- **PR #93**: refactor: build every verifier's LVS request with the shared lvs_request
- **PR #92**: refactor(layout): share the CMOS rail and S/D contact drawing
- **PR #88**: chore(layout): untrack the generated Slot B sub-cell files in build_slot_b/cells
- **PR #89**: fix(layout): isolate RF-INFRA verification outputs during tests
- **PR #86**: fix(layout): pin the RF-T klt build and hold CI and the verifiers to it
- **PR #84**: feat(flow): route rf_sel_reg and bind layout and power evidence
- **Issue #95** (closed): Draw the TSPC /2 divider stage with the shared logic-cell helpers
- **Issue #94** (closed): Reuse the first build manifest in DEF-array and RF-INFRA verification
- **Issue #91** (closed): Reuse the GF180 LVS request builder in the MVP, RF-T and RF-LC verifiers
- **Issue #90** (closed): Share CMOS rail and contact drawing across the RF layout generators
- **Issue #83** (closed): Untrack the generated Slot B sub-cell files in layout/rf_char_mvp/build_slot_b/cells
- **Issue #87** (closed): test(rf_infra): running the suite rewrites the committed verification record
- **Issue #85** (closed): RF-T probe test fails under the layout klt pin but passes under the CI pin
- **Issue #78** (closed): Place and route rf_sel_reg and bind T1 items 2, 3, 4 and 11

### 2026-12-25

- **PR #68**: fix(harness): bind pending fleet jobs to the decks they shipped
- **PR #81**: refactor: drop six uncalled definitions from the RF-LC, DEF-array and fleet modules
- **PR #80**: test(rf_sel_reg): make the SPI testbench fail on injected RTL faults
- **Issue #62** (closed): Preserve submitted deck bytes when reattaching a fleet job
- **Issue #27** (closed): verification/test_harness.py: 2 tests fail on main — installed PDK is not the revision sim/toolchain.json pins
- **Issue #79** (closed): Remove six uncalled definitions from the RF-LC, DEF-array and fleet harness modules
- **Issue #77** (closed): Strengthen the rf_sel_reg testbench: five injected faults currently pass

### 2026-12-22

- **PR #70**: fix(rf_lc): grade the startup verdict against the requested grid
- **Issue #64** (closed): Grade LC startup across the requested corners and report the largest observed onset current

### 2026-12-21

- **PR #76**: refactor(rf_char_mvp): define gate blocks once, drop unused inverter
- **PR #74**: fix(rf_lc): summarize corrections and mark the records they withdraw
- **PR #75**: refactor(sim): drop uncalled RF-T bench analysis and probe helpers
- **PR #67**: refactor(sim): share the fatal diagnostic scan between backends
- **PR #66**: fix(rf_lc): average the RF-V CBCM column over the plate excursion
- **PR #71**: refactor: share drc_cell with rf_lc via an explicit cells directory
- **Issue #72** (closed): Delete the uncalled inverter builder and define the logic gate blocks once in the MVP layout primitives
- **Issue #73** (closed): rf_lc summary skips --supersedes records, reporting the withdrawn id as the live verdict
- **Issue #69** (closed): Remove the uncalled analysis and probe helpers from the RF-T bench module
- **Issue #61** (closed): Share the first fatal ngspice diagnostic scan between local and fleet runs
- **Issue #63** (closed): Correct the RF-V charge-average capacitance across the control-voltage sweep
- **Issue #65** (closed): Share the per-cell DRC policy with the RF-LC verifier

### 2026-12-17

- **PR #55**: refactor: check RF-T's klt gen requirement through one help probe
- **PR #53**: Bump Repo Skills 0.27.11 -> 0.29.20
- **Issue #54** (closed): Check RF-T klt capabilities with one help probe

### 2026-12-15

- **PR #52**: feat(signoff): add rf_sel_reg T1 baseline binding its design inputs
- **Issue #50** (closed): T1 baseline — grade the RF selection register from a clean checkout

### 2026-12-10

- **PR #48**: feat: run a fast pytest subset per PR and the full suite nightly
- **PR #46**: refactor: share klt_python and sha256_hex in layout/toolchain_pin.py
- **PR #45**: fix(rf_char_mvp): assert strict klt lvs match now that klayout-tools#9403 is fixed
- **PR #43**: refactor: share identical verifier helpers in layout/verify_common.py
- **PR #40**: fix(rf-infra): hold the clocking bench to the gf180-ws-run3 spec pin
- **PR #39**: refactor: move subckt_blocks/simulation_form into layout/netlist.py
- **Issue #47** (closed): No CI runs the pytest suite, so a test that breaks on main sits unseen (4 instances: #27, #35, #38, #42)
- **Issue #44** (closed): Dedupe _klt_python across the verification tests
- **Issue #42** (closed): layout/rf_char_mvp/verify.py asserts klayout-tools#9403 is still broken, so test_rf_char_mvp fails on main now that it is fixed
- **Issue #41** (closed): Dedupe identical helpers across def_arrays and rf_infra verify.py
- **Issue #38** (closed): clocking bench tracks the gf180-ws-run3 working tree, so its record now pins RTL spec/0002 does not
- **Issue #37** (closed): Dedupe subckt_blocks / simulation_form helpers copied across render.py and verify.py

### 2026-12-09

- **PR #36**: test(rf-infra): supersede clocking record against current gf180-ws-run3 RTL
- **Issue #35** (closed): test_clocking_bench_replays_and_matches_its_record fails on main: the clocking record is stale against src/cbcm_drive.sv

### 2026-12-08

- **PR #34**: fix(rf_char_mvp): fix TSPC div2 feedback/fmax, AC-couple LC prescalers, and clear Magic PRES/HRES.7
- **PR #33**: feat(def-arrays): DEF-* defect-array generators and screening bench
- **PR #32**: fix(rf-char): resolve Slot B precheck M2.1 dummy-fill necks and DCF.1a active-free gaps
- **PR #31**: feat(rf-char): add 1500x2800 Slot B v3 RF/RCX profile, M3 antenna clamps, and Foundry LVS MOScap fix
- **PR #30**: refactor(layout): import rf_lc run_klt/KLT from toolchain_pin
- **PR #28**: refactor(layout): dedupe run_klt/KLT/klt_version into toolchain_pin
- **PR #26**: fix(harness): redact worker paths from bundled raw klt sim reports
- **PR #25**: fix(rf_lc): make cmd_probe create runs/ before writing the probe file
- **PR #20**: feat(rf-lc): add RF-L spiral and RF-V varactor generators with the LC-oscillator bench
- **PR #19**: fix(layout): make rf_char_block density-fill GDS order independent of db.Region iteration
- **PR #18**: feat: add the RF-INFRA generator, bench and klt sim harness backend
- **PR #16**: feat(layout): scale rf_char_block to v2 3.08 mm^2 full ratified RF macro
- **PR #15**: feat: add RF-T MOSFET structure generators and klt sim measurability benches
- **Issue #12** (closed): DEF-* defect-array generators and screening bench
- **Issue #29** (closed): refactor(layout): switch rf_lc/verify.py to the shared toolchain_pin run_klt/KLT
- **Issue #21** (closed): Dedupe run_klt/KLT across layout verifiers into toolchain_pin
- **Issue #23** (closed): Committed raw klt sim reports embed absolute worker paths (repo-wide, already on main)
- **Issue #22** (closed): sim/benches/rf_lc/run.py probe crashes on a fresh checkout (runs/ is never created)
- **Issue #10** (closed): RF-L/RF-V LC-oscillator generators and benches
- **Issue #17** (closed): rf_char_mvp: committed deterministic GDS hash does not reproduce on the current worker klt/klayout
- **Issue #8** (closed): Harness scaffolding, RF-INFRA bench, toolchain pins

### 2026-12-07

- **PR #13**: fix: hold SPI_MISO low during write frames and on CS_N_RF fall
- **PR #7**: feat: add 0-DRC LVS-clean rf_char_block MVP macro and SPI control
- **PR #5**: spec: ratify v1 on-die structure map, reuse and die plan
- **Issue #2** (closed): Ratify the target spec (structure list)

### 2026-12-06

- **PR #1**: chore: install Repo Skills v0.27.11
