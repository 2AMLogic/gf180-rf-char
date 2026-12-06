# 0002 — Reuse from sibling designs

Status: proposed

Reuse is recorded, not redesigned. A second design of any item below needs its own decision record.

| Item | Source | Taken | Use here |
|---|---|---|---|
| Selection mux and address | `2AMLogic/gf180-cryo-char` at `5a0110748456ebd79516f4cd17369ececae6cdc3`: `rtl/selector.v`, `rtl/cryo_char_ctrl.v`, `layout/selection/` | The selector and its layout cells | Section selection and force/sense routing of the defect arrays. The reused decode table covers cryo-char's own `primary` ranges over a 10-bit address, so rf-char's sections (up to 208 at one site, 624 at three) need either their own decode table or codes allocated in the shared Run 3 space. Section count and address width are set by #3; **proposed**. |
| Large oxide cells | `2AMLogic/gf180-antifuse` at `869669f648a1fb55a8c9a243510b382194d06d0d`: moscap devices `cap_nmos_03v3` and `cap_nmos_06v0`; geometry in `spec/capacitor-geometry-decision.md` | The device choice and legal minimum geometry for MOS capacitors (width at least 1 µm per that record's DF.1c finding) | Gate-oxide arrays DEF-GO. Whether its array generator or only its devices are reused is for #3 to confirm; **proposed**. |
| Die frame | wafer.space project template, commit `d99f6e1ba14e549e80d5d83e113fbd82ed37ed5c` as pinned by cryo-char | Seal ring, pad ring, slot configurations | See [0003](0003-die-plan.md). The run's die is assembled in `2AMLogic/gf180-ws-run3`. |
| DC device arrays, ring oscillators | `gf180-cryo-char` | Not taken | Sections 1 and 3 of the wish-list do not need them. The shared Run 3 die already carries them from cryo-char. |
| MIM defect array | None | New generator | No sibling supplies it. |
| RF benches and de-embedding | None | New, issue #3 | No sibling supplies the RF half. |

The wish-list is linked in the map and not copied. Its custom cells are not available to this repo.
