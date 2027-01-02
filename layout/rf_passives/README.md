# `rf_passives` — passive-family cell generators (`GF180MCU-D`)

Deterministic KLayout (`klayout.db`) generators for the resistor, capacitor,
folded transmission-line and substrate families of the ratified [structure map](../../spec/structure-map.md), on the
`layout/rf_char_mvp` drawing helpers (Pen, CBCM pseudo-inverter branch, phase
conditioner, density fill, MOSCAP array, option-B MIM and segmented MIM bank).
Every cell is written standalone, bordered and density-filled, so it passes `klt drc`
on its own.

| Cell | Content | On-die reference |
|---|---|---|
| `rf_cap` | `RF-M`: `cap_mim_2f0_m4m5_noshield` 10×10 and 25×25 µm; `RF-S`: `cap_nmos_03v3` and `cap_nmos_06v0`, each 10×10 and 25×25 µm gate area; the 250 pF `V_b` MIM bank (200 × 25×25 µm) | branches 2, 5, 8 (no DUT): one for the MIM pair, one per MOSCAP oxide |
| `rf_r` | `RF-R`: `npolyf_u 20×60`, `ppolyf_u 20×56`, `ppolyf_u_1k 35×35`, `nplus_u 6×95`, `pplus_u 8×43 µm`, each on its CBCM branch | branch 5 (no DUT); `short_a`/`short_b`, a 2 µm `rm2` Kelvin bus short reference |
| `rf_r_lvs` | the same cell with only `ppolyf_u` and `ppolyf_u_1k` | branch 2 (no DUT); the same short reference |
| `rf_tl` | Eight 2 µm-wide folded conductors, 1 and 3 mm on Metal4 and Metal5, with and without shields | One line-omitted Kelvin short, CBCM branch and reference ring between each pair of lengths |
| `rf_sub` | `RF-SUB`: eight aggressor–victim pairs of 10×10 µm `n+` contacts at 50, 100, 200 and 500 µm (centre to centre), baseline and isolated (`p+` ring + deep n-well), with drive, ÷32 divider, detectors and pair selection | Aggressor-off baseline (`meas_en` low), switched calibrator (`cal_en`), dummy-load control (`ctl_en`) |
| `rf_sub_ac` | Alternative RF-SUB bank with an independent DC feed and series MIM at every victim | Same controls as `rf_sub`, with calibration on the detector side of the MIM |
| `rf_sub_quiet` | AC-coupled bank with a separate VDD conductor for all victim pad feeds, isolated wells and victim decouplers | Same controls and calibration as `rf_sub_ac` |

The schematic bank's ÷32 output passed at B50 under nominal conditions.
[Switching readout and controls](../../sim/benches/rf_sub/README.md#standalone-switching-bank-supply-coupling).
Full RF-SUB qualification is open in [#11](https://github.com/2AMLogic/gf180-rf-char/issues/11).

## The RF-SUB cell

`rf_sub` is the sub bay of `layout/rf_char_mvp/rf_tl_sub.py` built with
`standalone=True`; the MVP macro's own bay is unchanged. It adds:

- separate oscillator connections for the aggressor pre-driver and the ÷32
  counter input. The 40 µm NMOS and 80 µm PMOS pre-driver gates load the
  final ring stage at its Metal3 feedback wire. With the oscillator disabled
  the feedback node is high and the pre-driver output is low. The existing
  two output inverters drive the first divider stage on a dedicated wire.
  Foundry LVS detects a cut in that wire.
- the 38:2 `ppolyf_u_1k` calibrator divider that the
  [`rf_sub` bench](../../sim/benches/rf_sub/README.md) simulates;
- a victim return `vss_q`, separate in metal from the aggressor return `vss`,
  for the victim taps, detector sources and bodies, divider foot and victim
  decoupling. The two still meet through the substrate;
- `ctl_en`: when high, the eight pair aggressor drivers are held off and an
  identical driver switches the same coupling capacitor and bias resistor into
  a 6×6 µm MIM instead of a substrate contact, while `s0..s2` still selects the
  victim. The MIM standing in for the contact junction is an assumed value. The
  dummy driver sits one gate pair fewer from the oscillator than a pair driver,
  and its load is placed away from the pairs. `ctl_en` is a plain pin: no
  `dut_sel` code is assigned to it;
- 15×15 µm MIM decoupling from `vdd` to `vss_q` at each isolated victim;
- the `LVPWELL` pocket tie of the isolated victims on its own pin, `v_pw_iso`.
  The ratified row ties it to decoupled `V_DD`, and
  [DR-0004](../../spec/decision-records/DR-0004-rf-sub-well-bias.md) (proposed)
  to the victim return. In the direct-coupled `rf_sub` bank, with it on
  VDD no isolated detector reaches its bias target, and with it on the victim
  return all eight do
  ([bench records](../../sim/benches/rf_sub/README.md#isolated-pockets-on-the-victim-return));
- `i500` on a third row. In the MVP bay the `i200` and `i500` pairs share a row
  and overlap, so each has the other's contact between its own two.

`rf_sub_ac` uses the same pins and outline. It is an alternative to `rf_sub`
for the same allocation. With both wells at local VDD, the isolated pocket
would otherwise forward-bias the victim junction at a detector bias near
0.7 V. A 16 × 2 µm `ppolyf_u_1k` now feeds each `vc_<pair>` from VDD.
An 8 × 8 µm option-B MIM passes the signal to `gate_<pair>`, leaving the
gate bias resistor and switched calibration path on that side. Baseline
and isolated pairs deliberately use the same input circuit, although the
baseline pairs already trim without it. To clear the new routing,
I100 moves 10 µm to the right and I500 moves 6 µm to the left as intact
pairs. The [nominal tests](../../sim/benches/rf_sub/README.md#ac-coupled-victim-inputs)
tie both well pins to VDD.

The cost is supply feedthrough. The pad feed and the isolated wells couple
ripple on the switching VDD through the MIM to the detector gate. At nominal
the switching bank moves the detector 8–16 times further than `rf_sub` on B50,
and 57–195 times further on I50 than `rf_sub` with its pockets on the victim
return ([comparison](../../sim/benches/rf_sub/README.md#supply-feedthrough-against-the-direct-connection)).
Trim and gain pass, but this path dominates the switching readout.

`rf_sub_quiet` keeps the AC input, all eight pair locations and all 504
devices. **Connect `vdd_q` to VDD through a separate lead.** It replaces
the `v_pw_iso` pin at the same location and now powers both wells, the eight
pad feeds and the four 15 × 15 µm MIM decouplers to `vss_q`. A Metal4 spine
at x = 385 µm connects the isolated row to a new Metal3 track between the
two returns in the baseline row. The oscillator, drivers, divider and
aggressor bias resistors stay on `vdd`. Connecting the two supplies at the
cell restores the shared-supply circuit. The return tie of DR-0004 does
not apply to `vdd_q`.

The three layouts are alternatives for one site. Each keeps 15 pins and
a 0.484 mm² outline, above the proposed 0.480 mm². The
[separate supply tests](../../sim/benches/rf_sub/README.md#separate-victim-supply)
assume separate leads from one source and ideal on-die wiring. Shared
package impedance, routing parasitics and integration with the die supply
network remain open.

The extraction decks see one substrate and omit the unmarked contact
junctions. The [bench](../../sim/benches/rf_sub/bias.py) adds those junctions
at `ag_<pair>` and `vc_<pair>`. A cut between a pad and its readout can
therefore leave both ordinary LVS comparisons matched. Two additional
checks bind the bench nodes to the [drawn bank](build/verify.json).

- `rf_sub_geometry` checks address order, exact centre spacing and the
  10 × 10 µm n+ diffusions, contact cuts and Metal1 plates. The contact-wide
  strip must be free of drawn and dummy diffusion and poly, and of wells,
  up to the victim pad or its drawn p+ guard. Each isolated victim needs
  a pocket inside the n-well ring, a deep n-well and a closed guard.
  Metal1 through Metal5 must keep four conductors separate. Eight aggressor
  taps reach `vss`, four baseline taps and four guards reach `vss_q`, four
  pocket taps reach `v_pw_iso` and four deep-well taps reach `vdd`. Each
  15 × 15 µm decoupler connects between `vdd` and `vss_q`. In `rf_sub_quiet`
  all eight well taps and the four decoupler top plates must instead reach
  `vdd_q`, a distinct conductor from `vdd`, `vss` and `vss_q`.
- `rf_sub_contact_lvs` runs `klt lvs` again on temporary copies. It labels
  each pad on Metal1 and promotes its corresponding SPICE node to a pin.
  All 241 nets and 488 devices match for `rf_sub`. The corresponding
  geometry and contact checks for `rf_sub_ac` and `rf_sub_quiet` cover
  249 nets and 504 devices each. All three match all 30 comparison pins. The ordinary
  comparison ties `vss_q` to `vss`, giving 14 pins, and the 16 temporary
  labels bring that count to 30. Removing Via1 at any one of the 16 pads
  must produce a mismatch. Swapping the I50 and I100 victim labels must
  also fail, even with all the metal intact.

The checks trace the pocket taps to their pin. Its external bias and the resulting detector operating point
remain separate [electrical checks](../../sim/benches/rf_sub/README.md#bias-trim).

The core is 1300 × 340 µm and the bordered outline 0.484 mm², against 0.48 mm²
allocated to `rf-sub-near` and `rf-sub-far` together. No parasitics have been
extracted, and the `sim/benches/rf_sub/` records are of the schematic circuit.

## How the RF-CAP cell reads

Each DUT hangs from the drain node of its own CBCM branch. MIM bottom plates
return to `VSS`; MOSCAP source/drain straps go to the swept-bias pin `vb`, which
carries the MIM bank to `VSS`. A MOSCAP of gate area `n×n µm` is `n` fingers of
`n × 1 µm` (`draw_moscap_array`).

The nine drain-to-DUT leads are length-matched. All landings sit on one line, so
the Metal2 run is identical, and each Metal3 channel carries a dead-end spur that
makes its length identical too. A reference branch also draws its DUT's landing
(the MIM top-plate tab, or the MOSCAP gate pad) with the DUT omitted.
`verify.py` measures the lead areas from the GDS and fails on any difference.
That equalizes drawn length, not coupling: neighbours differ from channel to
channel, so `ΔC_route` still needs post-layout extraction.

Two limits of this cell:

- The MOSCAPs are the non-isolated `cap_nmos` devices. `vb` biases their
  source/drain only; their p-substrate body stays at `VSS`. The bench models
  them as two-terminal `C(V_gate − V_b)`, and the structure map words the sweep
  as a bottom-plate/body bias.
- The drawn outline is larger than the structure map's proposed `RF-M` + `RF-S`
  area (0.04 + 0.20 mm²), mostly the bank's unit pitch; `build/manifest.json`
  records it as `outline_nm`.

## How the RF-R cell reads

Terminal `a` of resistor *k* is the drain node of CBCM branch *k*; terminal `b`
is its own pin (`r_<dut>_b`). The CBCM read shorts `a` to `b` through the bus
select switch (both resistor terminals at the CBCM node); the 4-terminal Kelvin
read opens that switch and routes `b` to a second force/sense line. `nplus_u`
sits in the p-substrate with a local `p+` tap tied to `VSS`; `pplus_u` sits in an
n-well whose tap is tied to `VDD`, so the `p+/n-well` junction stays reverse-biased
over the `0 → V_DD` swing. Each body is its `l × w` region under `RES_MK` with the
salicide block running 0.3 µm beyond it on the long sides (`SB.6`/`SB.9`) and the
conductor running on through the model's 1 µm `rt1`/`rt2` heads (`SB.7`/`SB.10`).

## How the RF-TL cell reads

Each line has separate Metal3 force and sense landings at both ends. Each force
lead includes a marked 2 × 0.6 µm Metal3 segment before its own via stack. The
sense via lands 2 µm away, on the line side of this lead. The reference for each
metal and shield keeps both ends and shorts their conductor landings together.
Its single sense pin reads that common potential. Drive only the selected
head's mode and selection pins, tying unused heads to `analog=1, sel=0`.

| Readout | `analog` | `sel` | Connections |
|---|---|---|---|
| Kelvin | 1 | 0 | Apply current between `force_a_*` and `force_b_*`, read between `sense_a_*` and `sense_b_*`. |
| CBCM | 1 | 1 | Integrate `isup_*` under non-overlapping `phi1` and `phi2`, subtract the local blank. Leave Kelvin ports open. |
| Delay ring | 0 | either | Leave Kelvin ports open. Read `count_*`, the twice-buffered ring output divided by 32. |

Change modes with both phase clocks low. The CBCM decoder drives the complement
of `analog` onto the oscillator enable. Disabling the ring holds the loaded
stage's PMOS off and opens its NMOS footer. Enabling it inhibits both CBCM
phase switches. The first receiver is a NAND2 gated by the same enable, so a
released sense node cannot bias it into conduction. One driver drain and its following receiver are hard-wired to
the same Kelvin sense node in every head.
The divider is dynamic, so a 120 µm PMOS header gated by `analog` removes its
supply while the head is parked. VDD and VSS rails are 6 µm Metal3. The reference uses the same readout
cell and attach route with the folded conductor omitted.

Unshielded lines have 18 µm pitch on Metal4 and 22 µm on Metal5. Shielded
lines use 12 µm pitch, 4 µm grounded flanks and a Metal2 plane. Slot marks
lie between legs. Dummy metal fill is excluded over each meander and reference.
The generated outline measures **2.0430 × 0.4130 mm (0.844 mm²)** including
readouts, keepouts, fill and border. Fitting the proposed 0.40 mm² allocation
and connecting the local pins to the shared guarded bus and SPI are integration work.

`verify.py` measures marked length, width and pitch from GDS, checks plane
coverage and probes all 32 line flanks, four line planes and the flanks and planes of both
shielded blanks for continuity to VSS.
The electrical checks and their qualification scope are in the
[RF-TL bench notes](../../sim/benches/rf_tl/README.md).

## Reproduce and verify

```sh
export GF180_PV_ROOT="$PWD/../gf180-foundry-pv"
git clone --filter=blob:none --no-checkout https://github.com/fossi-foundation/globalfoundries-pdk-libs-gf180mcu_fd_pv.git "$GF180_PV_ROOT"
git -C "$GF180_PV_ROOT" sparse-checkout set klayout/lvs/rule_decks
git -C "$GF180_PV_ROOT" checkout --detach "$(jq -r .rf_tl_foundry_pv_commit layout/toolchain.json)"
python3 layout/rf_passives/generate.py     # with the Python that carries klayout.db
python3 layout/rf_passives/verify.py
pytest -q verification/test_rf_passives_layout.py
```

Use the `klt` build CI installs
(`.github/actions/pytest-toolchain/action.yml`). A newer DRC deck can report
resistor-rule violations on `rf_r` that the pinned one does not.

`generate.py` writes `build/cells/*.gds`, the netlists and `build/manifest.json`
(committed: the netlists and manifest; the GDS is regenerated). `verify.py` writes
`build/verify.json`:

- `drc`: `klt drc --deck gf180mcu`, 0 violations on each standalone cell.
- `rf_sub_geometry`, `rf_sub_contact_lvs` and their `rf_sub_ac` and `rf_sub_quiet` counterparts record the
  [contact, isolation and connectivity checks](#the-rf-sub-cell).
- `rf_tl_geometry` records each folded length, pitch, leg count and grounded flank count.
- `lead_match`: the matched Metal2/Metal3 lead areas of `rf_cap`.
- `klt_lvs_parameter_control`: a wrong MIM width in the `rf_cap` netlist is a
  mismatch (capacitor area and perimeter are compared on request only).
- `klt_lvs` compares the subckt-call netlist with the layout, tying the substrate returns in all three RF-SUB banks. `rf_sub_quiet`, `rf_sub_ac`, `rf_sub`, `rf_tl`, `rf_cap`, `rf_r_lvs` and `rf_r`
  match outright, every device class to the last device. This supersedes the earlier
  recorded verdict, where `rf_r` was a mismatch caused only by `klt`'s `gf180mcu`
  extraction deck not declaring `npolyf_u`, `nplus_u` or `pplus_u`
  ([2AMLogic/klayout-tools#9403](https://github.com/2AMLogic/klayout-tools/issues/9403));
  that issue is fixed upstream, so the check is now the strict form.
- `native_lvs`: the foundry `gf180mcu.lvs` runset of the PDK (which declares all
  five) against the flat `M`/`R`/`C` netlist `build/*.lvs.spice`: match on every
  cell, and a shorted or cut CBCM lead (or `vb` shorted to `VSS` on `rf_cap`)
  turns it into a mismatch. A deliberate metal short across I50's series MIM
  produces a mismatch in both AC banks, as does cutting the `vdd_q` spine in
  `rf_sub_quiet`.

For RF-TL, the runset in the pinned open_pdks release disconnects 5LM top-metal
resistor terminals at Via4. CI stages the unmodified foundry revision in
`layout/toolchain.json` with the Via4 fix. The verifier checks the revision,
compares all 96 pins and 1,712 devices in `klt lvs`, and requires foundry LVS
to reject a broken line, a cut Via4 and a bypassed force lead. The other cells
use the open_pdks runset. [Foundry fix](https://github.com/fossi-foundation/globalfoundries-pdk-libs-gf180mcu_fd_pv/pull/63)

The two netlists are rendered from one element list, so the `klt` and the
foundry comparisons describe the same circuit.
