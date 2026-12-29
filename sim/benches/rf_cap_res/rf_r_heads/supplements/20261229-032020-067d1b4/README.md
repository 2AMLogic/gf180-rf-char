# Replay supplement for the RF-R resistor-spread campaign

[The original record](../../records/20261229-032020-067d1b4.md) covers fleet
job `klt-sim-c7a6a09bd130`. Its logs show six of 256 draws at −40 °C reach
or exceed the 2% head-share limit for `pplus_u` (maximum 2.11574%). At 27 °C
all 256 draws are below the limit (maximum 1.75230%).

[replay.tar.gz](replay.tar.gz) contains the 514 original ngspice wrappers and
a sibling `.dut.cir` for each. Each wrapper matches the worker's
`deck_sha256`. The circuit files were recomposed with the bench at `067d1b4`
from the [frozen manifest and netlist](../../corners/20261229-032020-067d1b4/frozen).
The worker recorded digests for the wrappers only, so the historical report
cannot independently authenticate the staged circuit bytes. The original
measurements remain in the [fleet bundle](../../corners/20261229-032020-067d1b4).

Archive SHA-256 is `746b5cb46fdbaa582a8ddaa451bd80085779031a8089c689dcd43256473fbff0`.
To replay seed 1001 at −40 °C, run these commands from this directory with
ngspice 47 and the pinned GF180MCU-D PDK (`open_pdks f6eeac7`). Point
`PDK_ROOT` at the directory containing `gf180mcuD`.

```sh
mkdir -p replay
tar -xzf replay.tar.gz -C replay
(cd replay && ngspice -b mc_s1001_-40c_3.30v.spice)
```

This single-unit replay reproduced all 11 measurements in the
[archived log](../../corners/20261229-032020-067d1b4/mc_s1001_-40c_3.30v.log)
to every printed digit.
