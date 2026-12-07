# measurements

Silicon characterization (Apache-2.0). Empty until tape-out.

Per [`spec/0001-rf-structure-list.md`](../spec/0001-rf-structure-list.md) row `R6`, post-silicon commits under this directory publish per-die raw measured sweeps in Keysight/IC-CAP `.mdm` format plus UTF-8 CSV and JSON metadata (`schema`, units, bias/temperature conditions, die ID) covering CBCM, 4-terminal DC Kelvin, frequency-counter, and `RF-SUB` detector sweeps, alongside per-die extracted values, measured die count `N`, qualification floors, CBCM scale and `L` uncertainty budgets, `#3`'s `C_gg,sat / C̄_gg` conversion factors, `#3`'s LC tank loss partition and `Q_tank(f_osc) < Q_L(f_osc)` direction bound, and the top-level unanswered-questions list.
